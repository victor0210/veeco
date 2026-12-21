"""Veeco Bot Group — Multi-Bot Rail, P0 Private Context & P1 Shared Context Layer.

Strict compliance with:
- VEECO-COLLAB-003: Additive CREATE TABLE IF NOT EXISTS only (zero breaking changes).
- VEECO-PROD-002: Explicit `line` organization isolation across members and shared memories.
- VEECO-PROD-001: Never auto-confirms external actions or tasks; context writeback is metadata/memory only.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .bot_avatar_assets import CLOSEUP_SHAPES
from .store import Problem, meta_prefix_rows, now, one, pack, rows, uid

BOT_TASK_OWNER_META_PREFIX = "bot:task_owner:"
BOT_GOAL_OWNER_META_PREFIX = "bot:goal_owner:"
BOT_MATTER_OWNER_META_PREFIX = "bot:matter_owner:"

SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_group_members(
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT '',
  shape TEXT NOT NULL DEFAULT 'circle',
  color TEXT NOT NULL DEFAULT 'ink',
  line TEXT NOT NULL DEFAULT '',
  ctx_mode TEXT NOT NULL DEFAULT 'rw',
  focus_title TEXT NOT NULL DEFAULT '',
  private_context_json TEXT NOT NULL DEFAULT '[]',
  thread_id TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'idle',
  status_label TEXT NOT NULL DEFAULT '',
  is_master INTEGER NOT NULL DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0,
  sort_order INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_group_members_active
  ON bot_group_members(archived, is_master DESC, sort_order ASC, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_bot_group_members_thread
  ON bot_group_members(thread_id);

CREATE TABLE IF NOT EXISTS bot_shared_memories(
  id TEXT PRIMARY KEY,
  bot_id TEXT NOT NULL DEFAULT 'master',
  bot_name TEXT NOT NULL DEFAULT '',
  line TEXT NOT NULL DEFAULT '',
  line_binding TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'auto_turn',
  source_thread_id TEXT NOT NULL DEFAULT '',
  source_turn_id TEXT NOT NULL DEFAULT '',
  pinned INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_shared_memories_scope
  ON bot_shared_memories(line, pinned DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_bot_shared_memories_bot
  ON bot_shared_memories(bot_id, created_at DESC);
"""


def ensure_schema_columns(db) -> None:
    """Additive column migration for existing SQLite databases (`VEECO-COLLAB-003`)."""
    cols = {str(r[1]) for r in db.execute("PRAGMA table_info(bot_shared_memories)").fetchall()}
    if cols and "line_binding" not in cols:
        db.execute("ALTER TABLE bot_shared_memories ADD COLUMN line_binding TEXT NOT NULL DEFAULT ''")

VALID_SHAPES = (
    "circle", "cloud", "cushion", "star4", "clover",
    "heart", "puff", "drop", "bean", "tri",
    "house", "splash", "hex", "astronaut", "bear", "sprout", "jellyfish",
    "flat-rabbit", "flat-ufo", "flat-persimmon",
    "sketch-boat", "sketch-bird", "sketch-moon",
    *CLOSEUP_SHAPES,
)
VALID_SHAPE_SET = frozenset(VALID_SHAPES)

COLOR_TOKENS: tuple[tuple[str, str], ...] = (
    ("ink", "#18181B"),
    ("brown", "#8B5E3C"),
    ("red", "#EF2B42"),
    ("orange", "#F9571F"),
    ("amber", "#F58E0B"),
    ("yellow", "#FCD307"),
    ("green", "#10B969"),
    ("teal", "#0FA996"),
    ("blue", "#1E82FF"),
    ("purple", "#8B5CF6"),
    ("pink", "#F42487"),
    ("gray", "#9A9AA3"),
    ("mist", "#88A9D5"),
    ("mint", "#76BC9D"),
    ("coral", "#E98B78"),
    ("berry", "#A783C8"),
    ("honey", "#DCB16E"),
    ("rose", "#D68EA7"),
)
VALID_COLOR_SET = frozenset(tok for tok, _ in COLOR_TOKENS)
HEX_TO_COLOR_TOKEN = {hx.lower(): tok for tok, hx in COLOR_TOKENS}
VALID_CTX_MODES = frozenset({"rw", "ro"})
VALID_STATUSES = frozenset({"running", "urgent", "done", "idle"})

MAX_PRIVATE_CONTEXT_ITEMS = 16
MAX_SHARED_MEMORIES_RETENTION = 80

_TRIVIAL_TURN_RE = re.compile(
    r"^(?:hi|hello|hey|ok|okay|thanks|thx|test|ping|你好|您好|哈喽|嗨|在吗|收到|好的|好|嗯|谢谢|测试|测试测试|1|11|123)[\s!！。.,，?？~～]*$",
    re.IGNORECASE,
)
_MD_STRIP_RE = re.compile(r"```[\s\S]*?```|`([^`]*)`|\*\*([^*]+)\*\*|__([^_]+)__|#+\s*")


def _clean_text(val: Any, max_len: int = 200) -> str:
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
        parsed = json.loads(raw)
        if type(parsed) is type(fallback):
            return parsed
        return parsed if parsed is not None else fallback
    except Exception:
        return fallback


def normalize_shape(val: Any, fallback: str = "cloud") -> str:
    s = str(val or "").strip().lower()
    return s if s in VALID_SHAPE_SET else fallback


def normalize_color(val: Any, fallback: str = "blue") -> str:
    s = str(val or "").strip().lower()
    if s in VALID_COLOR_SET:
        return s
    if s in HEX_TO_COLOR_TOKEN:
        return HEX_TO_COLOR_TOKEN[s]
    if re.fullmatch(r"#[0-9a-f]{3}", s):
        s = "#" + "".join(c * 2 for c in s[1:])
    return s if re.fullmatch(r"#[0-9a-f]{6}", s) else fallback


def normalize_ctx_mode(val: Any, fallback: str = "rw") -> str:
    s = str(val or "").strip().lower()
    return s if s in VALID_CTX_MODES else fallback


def _line_name_map(db) -> dict[str, str]:
    return {str(r["id"]): str(r["name"] or r["id"]) for r in rows(db, "SELECT id, name FROM lines")}


def _unshared_lines_set(db) -> set[str]:
    return {
        str(r["id"])
        for r in rows(db, "SELECT id FROM lines WHERE id<>'personal' AND COALESCE(share, 0)=0")
        if r.get("id")
    }


def _line_bindings_map(db) -> dict[str, tuple[str, int]]:
    """Return `{line_id: (binding_fingerprint, epoch_generation)}` matching `secretary_scope`."""
    from . import secretary_scope as _ss_bg

    proj_map = _ss_bg._projects(db, "")
    out: dict[str, tuple[str, int]] = {}
    for lid, (name, root_path, gen) in proj_map.items():
        fp = _ss_bg._fingerprint(lid, name, root_path, gen, _ss_bg._directory(root_path))
        out[str(lid)] = (fp, int(gen or 0))
    return out


def _is_line_binding_valid(
    line_id: str,
    stored_binding: str,
    bindings_map: dict[str, tuple[str, int]],
) -> bool:
    clean_lid = str(line_id or "").strip()
    if not clean_lid or clean_lid == "personal":
        return True
    entry = bindings_map.get(clean_lid)
    if not entry:
        return False
    cur_fp, gen = entry
    clean_stored = str(stored_binding or "").strip()
    if clean_stored:
        return clean_stored == cur_fp
    return gen == 0


def _normalize_private_items(raw: Any) -> list[dict[str, Any]]:
    items = _json_loads(raw, [])
    if not isinstance(items, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, it in enumerate(items[:MAX_PRIVATE_CONTEXT_ITEMS]):
        if isinstance(it, str):
            txt = _clean_text(it, 240)
            if txt:
                out.append({"id": f"pc_{idx}", "text": txt, "kind": "note", "created_at": 0})
        elif isinstance(it, dict):
            txt = _clean_text(it.get("text") or "", 240)
            if txt:
                entry: dict[str, Any] = {
                    "id": str(it.get("id") or f"pc_{idx}")[:40],
                    "text": txt,
                    "kind": str(it.get("kind") or "note")[:24],
                    "created_at": int(it.get("created_at") or 0),
                }
                if it.get("line"):
                    entry["line"] = str(it.get("line") or "").strip()[:80]
                if it.get("line_binding"):
                    entry["line_binding"] = str(it.get("line_binding") or "").strip()[:80]
                out.append(entry)
    return out


def _is_default_master_focus(text: str) -> bool:
    s = str(text or "").strip()
    return not s or s in (_DEFAULT_MASTER_FOCUS, _LEGACY_MASTER_FOCUS)


def _is_default_system_ctx(text: str) -> bool:
    s = str(text or "").strip()
    return not s or s in (_DEFAULT_MASTER_SYSTEM_CTX, _LEGACY_MASTER_SYSTEM_CTX)


def _format_matter_tag(bucket: str, sub_bucket: str) -> tuple[str, str]:
    bkt = str(bucket or "").strip().lower()
    sub = str(sub_bucket or "").strip().lower()
    if sub == "urgent":
        return ("急件", "urgent")
    if sub == "blocked":
        return ("阻塞", "urgent")
    if bkt == "tracking":
        return ("推进中", "running")
    if sub == "verify":
        return ("待验收", "todo")
    return ("待处理", "todo")


def _build_member_summary_panel(
    out: dict[str, Any],
    *,
    stats: dict[str, int],
    top_matters: list[dict[str, Any]],
    thread_act: dict[str, Any],
    bot_memories: list[dict[str, Any]],
    global_memories: list[dict[str, Any]],
) -> tuple[dict[str, Any], int]:
    is_master = bool(out.get("is_master"))
    focus_raw = str(out.get("focus_title") or "").strip()
    role_raw = str(out.get("role") or "").strip()
    priv_items = [
        it for it in (out.get("private_context") or [])
        if str(it.get("kind") or "") != "system" and not _is_default_system_ctx(it.get("text") or "")
    ]
    latest_snippet = str(thread_act.get("latest_snippet") or "").strip()
    latest_msg_ts = int(thread_act.get("last_active_at") or 0)
    latest_matter_ts = int(stats.get("latest_at") or 0)
    own_mem_ts = int(bot_memories[0].get("created_at") or 0) if bot_memories else 0
    glob_mem_ts = int(global_memories[0].get("created_at") or 0) if (is_master and global_memories) else 0
    priv_ts = int(priv_items[0].get("created_at") or 0) if priv_items else 0
    last_active_at = max(
        int(out.get("updated_at") or 0),
        latest_msg_ts,
        latest_matter_ts,
        own_mem_ts,
        glob_mem_ts,
        priv_ts,
    )

    todo_n = int(stats.get("todo") or 0)
    urgent_n = int(stats.get("urgent") or 0)
    tracking_n = int(stats.get("tracking") or 0)
    blocked_n = int(stats.get("blocked") or 0)

    def _ops_headline() -> str:
        top_title = _clean_text(top_matters[0].get("title") or "", 28) if top_matters else ""
        focus_n = urgent_n + blocked_n
        if focus_n > 0 and top_title:
            head = f"优先关注「{top_title}」" + (f"等 {focus_n} 项重点" if focus_n > 1 else "")
            tail_parts: list[str] = []
            if todo_n > 0:
                tail_parts.append(f"待处理 {todo_n}")
            if tracking_n > 0:
                tail_parts.append(f"推进中 {tracking_n}")
            return f"{head}（{' · '.join(tail_parts)}）" if tail_parts else head
        if tracking_n > 0 and top_title:
            head = f"正在推进「{top_title}」" + (f"等 {tracking_n} 项任务" if tracking_n > 1 else "")
            return f"{head}，另有 {todo_n} 项待处理" if todo_n > 0 else head
        if todo_n > 0 and top_title:
            return f"待处理「{top_title}」" + (f"等 {todo_n} 项事项" if todo_n > 1 else "")
        parts: list[str] = []
        if todo_n > 0:
            parts.append(f"待处理 {todo_n} 项（含 {urgent_n} 项急件）" if urgent_n > 0 else f"待处理 {todo_n} 项")
        if tracking_n > 0:
            parts.append(f"推进中 {tracking_n} 项（{blocked_n} 项阻塞）" if blocked_n > 0 else f"推进中 {tracking_n} 项")
        return " · ".join(parts)

    headline = ""
    if is_master:
        if not _is_default_master_focus(focus_raw):
            headline = _clean_text(focus_raw, 110)
        else:
            ops = _ops_headline()
            if ops:
                headline = ops
            elif global_memories:
                headline = _clean_text(global_memories[0].get("summary") or "", 110)
            elif latest_snippet:
                headline = _clean_text(latest_snippet, 110)
            else:
                headline = "各工作线暂无积压事项，随时待命"
    else:
        has_custom_focus = bool(focus_raw) and focus_raw != role_raw
        if has_custom_focus:
            headline = _clean_text(focus_raw, 110)
        elif priv_items:
            headline = _clean_text(priv_items[0].get("text") or "", 110)
        elif bot_memories:
            headline = _clean_text(bot_memories[0].get("summary") or "", 110)
        elif latest_snippet:
            headline = _clean_text(latest_snippet, 110)
        else:
            ops = _ops_headline()
            if ops:
                headline = f"本线当前 {ops}"
            elif role_raw:
                headline = _clean_text(role_raw, 110)
            else:
                headline = "当前待命，点击进入独立单线会话"

    highlights: list[dict[str, Any]] = []
    seen_texts: set[str] = {headline.strip().lower()} if headline else set()

    def _push(kind: str, tag: str, tone: str, text: str, ts: int = 0) -> None:
        if len(highlights) >= 3:
            return
        clean = _clean_text(text, 92)
        if not clean:
            return
        norm = clean.lower()
        if norm in seen_texts:
            return
        seen_texts.add(norm)
        highlights.append({
            "kind": kind,
            "tag": tag,
            "tone": tone,
            "text": clean,
            "ts": int(ts or 0),
        })

    # Reserve at least 1 slot for distilled memory/context when both matters and memories exist
    has_mem_or_ctx = bool(priv_items or bot_memories or (is_master and global_memories))
    matter_cap = 2 if has_mem_or_ctx else 3
    for mt in top_matters[:matter_cap]:
        tag, tone = _format_matter_tag(mt.get("bucket") or "", mt.get("sub_bucket") or "")
        _push("matter", tag, tone, str(mt.get("title") or ""), int(mt.get("updated_at") or 0))

    if priv_items:
        p0 = priv_items[0]
        p_tag = "最新结论" if str(p0.get("kind") or "") == "turn" else "P0 记忆"
        _push("context", p_tag, "info", str(p0.get("text") or ""), int(p0.get("created_at") or 0))

    mem_pool = bot_memories if bot_memories else (global_memories if is_master else [])
    for sm in mem_pool[:2]:
        prefix = ""
        if is_master and str(sm.get("bot_id") or "") not in ("", "master") and sm.get("bot_name"):
            prefix = f"{sm['bot_name']}："
        _push("memory", "共享进展", "info", f"{prefix}{sm.get('summary') or ''}", int(sm.get("created_at") or 0))

    if len(highlights) < 2 and latest_snippet:
        _push("turn", "最近对话", "info", latest_snippet, latest_msg_ts)

    return {
        "headline": headline,
        "highlights": highlights,
        "updated_at": last_active_at,
    }, last_active_at


def _empty_matter_stats() -> dict[str, int]:
    return {"todo": 0, "urgent": 0, "tracking": 0, "blocked": 0, "latest_at": 0}


def _record_matter_into_bucket(
    stats: dict[str, dict[str, int]],
    top_matters: dict[str, list[dict[str, Any]]],
    key: str,
    item: dict[str, Any],
    *,
    seen_ids: dict[str, set[str]] | None = None,
) -> None:
    mid = str(item.get("id") or "")
    if seen_ids is not None and mid:
        seen = seen_ids.setdefault(key, set())
        if mid in seen:
            return
        seen.add(mid)
    slot = stats.setdefault(key, _empty_matter_stats())
    upd = int(item.get("updated_at") or 0)
    if upd > slot["latest_at"]:
        slot["latest_at"] = upd
    bkt = str(item.get("bucket") or "")
    sub = str(item.get("sub_bucket") or "")
    if bkt == "todo":
        slot["todo"] += 1
        if sub == "urgent":
            slot["urgent"] += 1
    elif bkt == "tracking":
        slot["tracking"] += 1
        if sub == "blocked":
            slot["blocked"] += 1
    t_list = top_matters.setdefault(key, [])
    if len(t_list) < 4 and item.get("title"):
        t_list.append(item)


def _hydrate_member(
    row: dict[str, Any] | None,
    *,
    line_names: dict[str, str] | None = None,
    matter_stats: dict[str, dict[str, int]] | None = None,
    top_matters_map: dict[str, list[dict[str, Any]]] | None = None,
    member_matter_stats: dict[str, dict[str, int]] | None = None,
    member_top_matters: dict[str, list[dict[str, Any]]] | None = None,
    member_owned_matter_ids: dict[str, list[str]] | None = None,
    member_owned_task_ids: dict[str, list[str]] | None = None,
    msg_counts: dict[str, int] | None = None,
    thread_activity: dict[str, dict[str, Any]] | None = None,
    memories_by_bot: dict[str, list[dict[str, Any]]] | None = None,
    line_bindings: dict[str, tuple[str, int]] | None = None,
    unshared_lines: set[str] | None = None,
) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    mid = str(out.get("id") or "")
    is_master = bool(out.get("is_master"))
    out["is_master"] = is_master
    out["archived"] = bool(out.get("archived"))
    out["shape"] = normalize_shape(out.get("shape"), _DEFAULT_MASTER_SHAPE if is_master else "cloud")
    out["color"] = normalize_color(out.get("color"), _DEFAULT_MASTER_COLOR if is_master else "blue")
    out["ctx_mode"] = normalize_ctx_mode(out.get("ctx_mode"), "rw")
    out["line"] = str(out.get("line") or "").strip()
    ln_map = line_names or {}
    out["line_name"] = ln_map.get(out["line"], out["line"]) if out["line"] else "全部工作线"
    p_items = _normalize_private_items(out.pop("private_context_json", "[]"))
    if line_bindings is not None or unshared_lines is not None or out["line"]:
        def _private_item_in_scope(it: dict[str, Any]) -> bool:
            if str(it.get("kind") or "") == "system" or _is_default_system_ctx(it.get("text") or ""):
                return True
            it_line = str(it.get("line") or "").strip()
            cur_line = out["line"]
            if cur_line:
                if it_line and it_line != cur_line:
                    return False
            elif it_line and unshared_lines is not None and it_line in unshared_lines:
                return False
            if line_bindings is not None:
                return _is_line_binding_valid(
                    it_line or cur_line,
                    str(it.get("line_binding") or ""),
                    line_bindings,
                )
            return True

        p_items = [it for it in p_items if _private_item_in_scope(it)]
    out["private_context"] = p_items
    out["private_count"] = len(p_items)
    out["sort_order"] = int(out.get("sort_order") or 0)
    out["created_at"] = int(out.get("created_at") or 0)
    out["updated_at"] = int(out.get("updated_at") or 0)

    # Derive live operational stats & top matters strictly per Bot's single-track ownership:
    # - Every Bot (`master` and sub-bots, whether line-bound or unbound) tracks ONLY matters/tasks
    #   whose `effective_owner_bot_id == mid` (unowned external/workbench items default to `"master"`).
    # - A sub-bot's `line` defines its default working project when chatting/dispatching inside that Bot,
    #   never a shared view of tasks initiated in other Bots.
    st = dict((member_matter_stats or {}).get(mid) or _empty_matter_stats())
    top_m = list((member_top_matters or {}).get(mid) or [])
    owned_matter_list = list((member_owned_matter_ids or {}).get(mid) or [])
    owned_task_list = list((member_owned_task_ids or {}).get(mid) or [])
    owned_task_cnt = len(owned_task_list)

    if st["urgent"] > 0 or st["blocked"] > 0:
        live_status = "urgent"
        live_label = f"待关注 · {st['urgent'] + st['blocked']}"
    elif st["tracking"] > 0 or owned_task_cnt > 0:
        run_cnt = max(int(st["tracking"] or 0), owned_task_cnt)
        live_status = "running"
        live_label = f"推进中 · {run_cnt}"
    elif st["todo"] > 0:
        live_status = "running"
        live_label = f"待处理 · {st['todo']}"
    elif is_master:
        live_status = "done"
        live_label = "主 Bot 在线"
    else:
        live_status = "idle"
        live_label = "就绪"

    out["status"] = live_status
    out["status_label"] = live_label
    out["progress_text"] = live_label
    out["matter_stats"] = {
        "todo": int(st.get("todo") or 0),
        "urgent": int(st.get("urgent") or 0),
        "tracking": int(st.get("tracking") or 0),
        "blocked": int(st.get("blocked") or 0),
    }
    out["owned_matter_ids"] = owned_matter_list
    out["owned_task_ids"] = owned_task_list
    tid = str(out.get("thread_id") or "")
    t_act = (thread_activity or {}).get(tid) or {}
    out["message_count"] = int(t_act.get("count") if "count" in t_act else (msg_counts or {}).get(tid, 0))
    mem_map = memories_by_bot or {}
    summary_panel, last_active_at = _build_member_summary_panel(
        out,
        stats=st,
        top_matters=top_m,
        thread_act=t_act,
        bot_memories=mem_map.get(mid) or [],
        global_memories=mem_map.get("") or [],
    )
    out["last_active_at"] = last_active_at
    out["summary_panel"] = summary_panel
    return out


def normalize_valid_owner_bot_id(db, raw_bot_id: Any) -> str:
    """Validate `raw_bot_id` against active `bot_group_members`, returning `'master'`, `'bot_...'`, or `''`."""
    clean = str(raw_bot_id or "").strip()
    if not clean:
        return ""
    if clean == "master":
        return "master"
    try:
        r = db.execute(
            "SELECT id, is_master, archived FROM bot_group_members WHERE id=? LIMIT 1",
            (clean,),
        ).fetchone()
    except Exception:
        return ""
    if not r or int(r["archived"] or 0) != 0:
        return ""
    return "master" if bool(r["is_master"]) else str(r["id"] or "").strip()


def resolve_thread_owner_bot_id(db, thread_id: str) -> str:
    """Resolve a Bot chat thread (or matter detail thread) to its active owning Bot ID (`'master'`, `'bot_...'`, or `''`)."""
    from . import bot_hub

    tid = str(thread_id or "").strip()
    if not tid:
        return ""

    # 1. Explicit thread owner meta (`bot:thread_member:<tid>`)
    try:
        m_row = db.execute(
            "SELECT value FROM meta WHERE key=?",
            (bot_hub.BOT_THREAD_OWNER_META_PREFIX + tid,),
        ).fetchone()
        if m_row and m_row["value"]:
            raw_mid = str(m_row["value"] or "").strip()
            if raw_mid == "master":
                return "master"
            valid_mid = normalize_valid_owner_bot_id(db, raw_mid)
            return valid_mid or "master"
    except Exception:
        pass

    # 2. Active/archived `bot_group_members.thread_id`
    try:
        b_row = db.execute(
            "SELECT id, is_master, archived FROM bot_group_members WHERE thread_id=? LIMIT 1",
            (tid,),
        ).fetchone()
        if b_row:
            if bool(b_row["is_master"]) or int(b_row["archived"] or 0) != 0:
                return "master"
            return str(b_row["id"] or "").strip()
    except Exception:
        pass

    # 3. Global active master Bot thread key
    try:
        act = db.execute("SELECT value FROM meta WHERE key=?", (bot_hub.BOT_ACTIVE_THREAD_KEY,)).fetchone()
        if act and str(act["value"] or "").strip() == tid:
            return "master"
    except Exception:
        pass

    # 4. Matter detail thread (`bot_matters.thread_id == tid`) -> inherit parent matter's Bot owner
    try:
        has_matters = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'"
        ).fetchone()
        if has_matters:
            mat = db.execute(
                "SELECT id, source_fingerprint FROM bot_matters WHERE thread_id=? LIMIT 1",
                (tid,),
            ).fetchone()
            if mat:
                mat_id = str(mat["id"] or "").strip()
                mat_meta = db.execute(
                    "SELECT value FROM meta WHERE key=?",
                    (BOT_MATTER_OWNER_META_PREFIX + mat_id,),
                ).fetchone()
                if mat_meta and mat_meta["value"]:
                    return normalize_valid_owner_bot_id(db, mat_meta["value"]) or "master"
                ownership = collect_bot_source_ownership(db)
                links = [
                    (str(lr["source_kind"] or ""), str(lr["source_id"] or ""))
                    for lr in rows(
                        db,
                        "SELECT source_kind, source_id FROM bot_matter_links WHERE matter_id=? AND source_kind IN ('task','candidate','research_task','research_candidate')",
                        (mat_id,),
                    )
                ]
                _raw_o, eff_o = resolve_matter_owner_from_ownership(
                    {"id": mat_id, "thread_id": "", "source_fingerprint": str(mat["source_fingerprint"] or "")},
                    links,
                    ownership,
                )
                return eff_o or "master"
    except Exception:
        pass

    # 5. Legacy historical Bot thread (`bot:thread:<tid>`) title fallback
    try:
        is_bot_th = db.execute(
            "SELECT 1 FROM meta WHERE key=?",
            (bot_hub.BOT_THREAD_META_PREFIX + tid,),
        ).fetchone()
        if is_bot_th:
            th_row = db.execute("SELECT title FROM agent_threads WHERE id=?", (tid,)).fetchone()
            title = str((th_row["title"] if th_row else "") or "").strip()
            if title.startswith("Bot · "):
                sub_name = title[len("Bot · "):].strip()
                if sub_name:
                    m_by_name = db.execute(
                        "SELECT id, archived FROM bot_group_members WHERE is_master=0 AND name=? ORDER BY archived ASC, created_at ASC LIMIT 1",
                        (sub_name,),
                    ).fetchone()
                    if m_by_name and int(m_by_name["archived"] or 0) == 0:
                        return str(m_by_name["id"] or "").strip()
            return "master"
    except Exception:
        pass

    return ""


def resolve_active_thread_for_bot(db, bot_id: str) -> str:
    """Return the live active chat `thread_id` for `bot_id` (falling back to master if sub-bot was archived)."""
    from . import bot_hub

    valid_bid = normalize_valid_owner_bot_id(db, bot_id) or "master"
    if valid_bid != "master":
        try:
            r = db.execute(
                "SELECT thread_id FROM bot_group_members WHERE id=? AND archived=0 LIMIT 1",
                (valid_bid,),
            ).fetchone()
            sub_tid = str((r["thread_id"] if r else "") or "").strip()
            if sub_tid and db.execute("SELECT 1 FROM agent_threads WHERE id=?", (sub_tid,)).fetchone():
                return sub_tid
        except Exception:
            pass

    try:
        act = db.execute("SELECT value FROM meta WHERE key=?", (bot_hub.BOT_ACTIVE_THREAD_KEY,)).fetchone()
        act_tid = str((act["value"] if act else "") or "").strip()
        if act_tid and db.execute("SELECT 1 FROM agent_threads WHERE id=?", (act_tid,)).fetchone():
            return act_tid
    except Exception:
        pass

    try:
        m_row = db.execute(
            "SELECT thread_id FROM bot_group_members WHERE (id='master' OR is_master=1) LIMIT 1"
        ).fetchone()
        m_tid = str((m_row["thread_id"] if m_row else "") or "").strip()
        if m_tid and db.execute("SELECT 1 FROM agent_threads WHERE id=?", (m_tid,)).fetchone():
            return m_tid
    except Exception:
        pass
    return ""


def stamp_task_owner_bot(db, item_id: str, bot_id: Any, *, overwrite: bool = False) -> str:
    """Persist originating Bot ID (`bot:task_owner:<item_id>`) without schema migration."""
    clean_item = str(item_id or "").strip()
    valid_bot = normalize_valid_owner_bot_id(db, bot_id)
    if not clean_item or not valid_bot:
        return ""
    sql = (
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)"
        if overwrite
        else "INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)"
    )
    db.execute(sql, (BOT_TASK_OWNER_META_PREFIX + clean_item, valid_bot))
    row = db.execute("SELECT value FROM meta WHERE key=?", (BOT_TASK_OWNER_META_PREFIX + clean_item,)).fetchone()
    return str((row["value"] if row else valid_bot) or valid_bot).strip()


def stamp_task_owner_from_thread(
    db,
    item_id: str,
    thread_id: str = "",
    *,
    explicit_bot_id: Any = "",
    overwrite: bool = False,
) -> str:
    """Resolve owning Bot from `explicit_bot_id` or `thread_id` and stamp `bot:task_owner:<item_id>`."""
    owner = normalize_valid_owner_bot_id(db, explicit_bot_id) or resolve_thread_owner_bot_id(db, thread_id)
    if not owner:
        return ""
    return stamp_task_owner_bot(db, item_id, owner, overwrite=overwrite)


def stamp_goal_owner_bot(
    db,
    goal_id: str,
    bot_id: Any = "",
    *,
    thread_id: str = "",
    overwrite: bool = False,
) -> str:
    """Persist originating Bot ID (`bot:goal_owner:<goal_id>`) for single-track Goal directory & milestone inheritance."""
    clean_gid = str(goal_id or "").strip()
    owner = normalize_valid_owner_bot_id(db, bot_id) or resolve_thread_owner_bot_id(db, thread_id)
    if not clean_gid or not owner:
        return ""
    sql = (
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)"
        if overwrite
        else "INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)"
    )
    db.execute(sql, (BOT_GOAL_OWNER_META_PREFIX + clean_gid, owner))
    row = db.execute("SELECT value FROM meta WHERE key=?", (BOT_GOAL_OWNER_META_PREFIX + clean_gid,)).fetchone()
    return str((row["value"] if row else owner) or owner).strip()


def stamp_matter_owner_bot(db, matter_id: str, bot_id: Any, *, overwrite: bool = False) -> str:
    """Persist explicit Bot ownership (`bot:matter_owner:<matter_id>`) for non-task matters when needed."""
    clean_mid = str(matter_id or "").strip()
    valid_bot = normalize_valid_owner_bot_id(db, bot_id)
    if not clean_mid or not valid_bot:
        return ""
    sql = (
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)"
        if overwrite
        else "INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)"
    )
    db.execute(sql, (BOT_MATTER_OWNER_META_PREFIX + clean_mid, valid_bot))
    row = db.execute("SELECT value FROM meta WHERE key=?", (BOT_MATTER_OWNER_META_PREFIX + clean_mid,)).fetchone()
    return str((row["value"] if row else valid_bot) or valid_bot).strip()


def collect_bot_source_ownership(db) -> dict[str, Any]:
    """Batch-resolve originating & effective Bot ownership for all threads, tasks, candidates, goals, and matters."""
    from . import bot_hub

    active_member_ids: set[str] = {"master"}
    member_names: dict[str, str] = {"master": _DEFAULT_MASTER_NAME}
    name_to_sub_id: dict[str, str] = {}
    thread_to_raw_member: dict[str, str] = {}

    try:
        for r in rows(
            db,
            "SELECT id, name, thread_id, is_master, archived FROM bot_group_members ORDER BY is_master DESC, archived ASC, created_at ASC",
        ):
            rid = "master" if bool(r["is_master"]) else str(r["id"] or "").strip()
            if not rid:
                continue
            rname = str(r["name"] or "").strip()
            is_arch = int(r["archived"] or 0) != 0
            if not is_arch:
                active_member_ids.add(rid)
                if rname:
                    member_names[rid] = rname
                    if rid != "master":
                        name_to_sub_id.setdefault(rname, rid)
            elif rid not in member_names and rname:
                member_names[rid] = rname
            tid = str(r["thread_id"] or "").strip()
            if tid:
                thread_to_raw_member[tid] = rid
    except Exception:
        pass

    try:
        for r in meta_prefix_rows(db, bot_hub.BOT_THREAD_OWNER_META_PREFIX):
            k = str(r["key"] or "")
            tid = k[len(bot_hub.BOT_THREAD_OWNER_META_PREFIX):].strip()
            mid = str(r["value"] or "").strip()
            if tid and mid:
                thread_to_raw_member.setdefault(tid, mid)
        act = db.execute("SELECT value FROM meta WHERE key=?", (bot_hub.BOT_ACTIVE_THREAD_KEY,)).fetchone()
        if act and act["value"]:
            thread_to_raw_member.setdefault(str(act["value"]).strip(), "master")
    except Exception:
        pass

    # Exclude matter detail threads from legacy `bot:thread:*` chat-thread title fallback
    matter_thread_ids: set[str] = set()
    try:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone():
            for mr in rows(db, "SELECT thread_id FROM bot_matters WHERE thread_id != ''"):
                mtid = str(mr["thread_id"] or "").strip()
                if mtid:
                    matter_thread_ids.add(mtid)
    except Exception:
        pass

    try:
        legacy_bot_tids = [
            str(r["key"] or "")[len(bot_hub.BOT_THREAD_META_PREFIX):].strip()
            for r in meta_prefix_rows(db, bot_hub.BOT_THREAD_META_PREFIX)
        ]
        unresolved_tids = [
            t for t in legacy_bot_tids
            if t and t not in thread_to_raw_member and t not in matter_thread_ids
        ]
        for idx in range(0, len(unresolved_tids), 400):
            chunk = unresolved_tids[idx : idx + 400]
            ph = ",".join("?" for _ in chunk)
            for tr in rows(db, f"SELECT id, title FROM agent_threads WHERE id IN ({ph})", tuple(chunk)):
                tid = str(tr["id"] or "").strip()
                title = str(tr["title"] or "").strip()
                if title.startswith("Bot · "):
                    sname = title[len("Bot · "):].strip()
                    thread_to_raw_member[tid] = name_to_sub_id.get(sname, "master")
                else:
                    thread_to_raw_member[tid] = "master"
    except Exception:
        pass

    def _to_effective(raw_bid: str) -> str:
        clean = str(raw_bid or "").strip()
        return clean if (clean and clean in active_member_ids) else "master"

    thread_to_effective_member = {
        tid: _to_effective(raw_mid) for tid, raw_mid in thread_to_raw_member.items()
    }

    raw_task_owners: dict[str, str] = {}
    raw_goal_owners: dict[str, str] = {}
    raw_matter_owners: dict[str, str] = {}

    try:
        for r in meta_prefix_rows(db, BOT_TASK_OWNER_META_PREFIX):
            iid = str(r["key"] or "")[len(BOT_TASK_OWNER_META_PREFIX):].strip()
            bid = str(r["value"] or "").strip()
            if iid and bid:
                raw_task_owners[iid] = bid
        for r in meta_prefix_rows(db, BOT_GOAL_OWNER_META_PREFIX):
            gid = str(r["key"] or "")[len(BOT_GOAL_OWNER_META_PREFIX):].strip()
            bid = str(r["value"] or "").strip()
            if gid and bid:
                raw_goal_owners[gid] = bid
        for r in meta_prefix_rows(db, BOT_MATTER_OWNER_META_PREFIX):
            mid_k = str(r["key"] or "")[len(BOT_MATTER_OWNER_META_PREFIX):].strip()
            bid = str(r["value"] or "").strip()
            if mid_k and bid:
                raw_matter_owners[mid_k] = bid
    except Exception:
        pass

    # Historical backfill A: `candidates.external = 'agent-' || user_msg_id` (`Draft.persist`) + goal linkage
    cand_goals: list[tuple[str, str]] = []
    try:
        for cr in rows(
            db,
            """SELECT c.id, COALESCE(c.goal, '') AS goal, COALESCE(m.thread, '') AS msg_thread
               FROM candidates c
               LEFT JOIN agent_messages m ON (c.external LIKE 'agent-%' AND m.id = substr(c.external, 7))
               WHERE (c.external LIKE 'agent-%') OR (c.goal IS NOT NULL AND c.goal != '')""",
        ):
            cid = str(cr["id"] or "").strip()
            gid = str(cr["goal"] or "").strip()
            m_th = str(cr["msg_thread"] or "").strip()
            if cid and m_th and m_th in thread_to_raw_member:
                raw_task_owners.setdefault(cid, thread_to_raw_member[m_th])
            if cid and gid:
                cand_goals.append((cid, gid))
    except Exception:
        pass

    # Historical backfill B: earliest Bot chat message card (`bot_task` or `candidate`; NEVER passive `task` status cards)
    bot_tids = [t for t in thread_to_raw_member if t not in matter_thread_ids]
    if bot_tids:
        try:
            for idx in range(0, len(bot_tids), 400):
                chunk = bot_tids[idx : idx + 400]
                ph = ",".join("?" for _ in chunk)
                msg_rows = rows(
                    db,
                    f"""SELECT thread, cards
                        FROM agent_messages
                        WHERE thread IN ({ph})
                          AND role='assistant'
                          AND cards != ''
                          AND cards != '[]'
                          AND (cards LIKE '%bot_task%' OR cards LIKE '%candidate%')
                        ORDER BY created ASC, rowid ASC""",
                    tuple(chunk),
                )
                for mr in msg_rows:
                    mid_owner = thread_to_raw_member.get(str(mr["thread"] or "").strip(), "")
                    if not mid_owner:
                        continue
                    cards = _json_loads(mr["cards"], [])
                    if not isinstance(cards, list):
                        continue
                    for c in cards:
                        if not isinstance(c, dict):
                            continue
                        kind = str(c.get("kind") or "").strip()
                        cid = str(c.get("id") or "").strip()
                        if cid and kind in ("bot_task", "candidate"):
                            raw_task_owners.setdefault(cid, mid_owner)
        except Exception:
            pass

    # Historical backfill C: Goal <-> Milestone task owner propagation
    if cand_goals:
        goal_inferred_owners: dict[str, set[str]] = {}
        for cid, gid in cand_goals:
            if cid in raw_task_owners and gid not in raw_goal_owners:
                goal_inferred_owners.setdefault(gid, set()).add(raw_task_owners[cid])
        for gid, owners_set in goal_inferred_owners.items():
            if len(owners_set) == 1:
                raw_goal_owners.setdefault(gid, next(iter(owners_set)))
        for cid, gid in cand_goals:
            if cid not in raw_task_owners and gid in raw_goal_owners:
                raw_task_owners[cid] = raw_goal_owners[gid]

    effective_task_owners = {cid: _to_effective(bid) for cid, bid in raw_task_owners.items()}
    effective_goal_owners = {gid: _to_effective(bid) for gid, bid in raw_goal_owners.items()}
    effective_matter_owners = {mid_k: _to_effective(bid) for mid_k, bid in raw_matter_owners.items()}

    # Active non-archived tasks bucketed strictly by single-track `effective_owner_bot_id` (no 999-param IN list!)
    active_tasks_by_member: dict[str, list[str]] = {}
    try:
        for tr in rows(
            db,
            """SELECT id FROM tasks
               WHERE status IN ('running','queued','publishing','remote','waiting','blocked')
                 AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:' || tasks.id)""",
        ):
            tid = str(tr["id"] or "").strip()
            if not tid:
                continue
            eff_owner = effective_task_owners.get(tid, "master")
            lst = active_tasks_by_member.setdefault(eff_owner, [])
            if tid not in lst:
                lst.append(tid)
    except Exception:
        pass

    return {
        "active_member_ids": active_member_ids,
        "member_names": member_names,
        "thread_to_raw_member": thread_to_raw_member,
        "thread_to_effective_member": thread_to_effective_member,
        "raw_task_owners": raw_task_owners,
        "effective_task_owners": effective_task_owners,
        "raw_goal_owners": raw_goal_owners,
        "effective_goal_owners": effective_goal_owners,
        "raw_matter_owners": raw_matter_owners,
        "effective_matter_owners": effective_matter_owners,
        "active_tasks_by_member": active_tasks_by_member,
    }


def resolve_matter_owner_from_ownership(
    matter_row: dict[str, Any],
    links_for_matter: list[tuple[str, str]] | None,
    ownership: dict[str, Any],
) -> tuple[str, str]:
    """Return `(raw_owner_bot_id, effective_owner_bot_id)` for a `bot_matters` row.

    - `raw_owner_bot_id`: `''` if external/non-Bot signal, or `'master'` / `'bot_...'` if Bot-initiated.
    - `effective_owner_bot_id`: always an active member ID (`'master'` or active `'bot_...'`).
    """
    active_ids: set[str] = ownership.get("active_member_ids") or {"master"}
    raw_task_owners: dict[str, str] = ownership.get("raw_task_owners") or {}
    raw_matter_owners: dict[str, str] = ownership.get("raw_matter_owners") or {}
    thread_to_raw: dict[str, str] = ownership.get("thread_to_raw_member") or {}

    mat_id = str(matter_row.get("id") or "").strip()
    raw_owner = ""
    if mat_id and mat_id in raw_matter_owners:
        raw_owner = raw_matter_owners[mat_id]

    if not raw_owner:
        fp = str(matter_row.get("source_fingerprint") or "").strip()
        if fp.startswith(("task:", "cand:")):
            sid = fp[5:].strip()
            if sid and sid in raw_task_owners:
                raw_owner = raw_task_owners[sid]

    if not raw_owner and links_for_matter:
        for _sk, sid in links_for_matter:
            if sid and sid in raw_task_owners:
                raw_owner = raw_task_owners[sid]
                break

    if not raw_owner:
        m_tid = str(matter_row.get("thread_id") or "").strip()
        if m_tid and m_tid in thread_to_raw:
            raw_owner = thread_to_raw[m_tid]

    eff_owner = raw_owner if (raw_owner and raw_owner in active_ids) else "master"
    return raw_owner, eff_owner


def _collect_matter_overview(
    db,
) -> tuple[
    dict[str, dict[str, int]],
    dict[str, list[dict[str, Any]]],
    dict[str, dict[str, int]],
    dict[str, list[dict[str, Any]]],
    dict[str, list[str]],
    dict[str, list[str]],
]:
    stats: dict[str, dict[str, int]] = {"": _empty_matter_stats()}
    top_matters: dict[str, list[dict[str, Any]]] = {"": []}
    member_stats: dict[str, dict[str, int]] = {}
    member_top_matters: dict[str, list[dict[str, Any]]] = {}
    member_matter_ids: dict[str, list[str]] = {}
    ownership = collect_bot_source_ownership(db)
    active_tasks_by_member: dict[str, list[str]] = ownership["active_tasks_by_member"]
    try:
        m_rows = rows(
            db,
            """SELECT id, line, bucket, sub_bucket, title, one_line_meta, priority_score, updated_at,
                      thread_id, source_fingerprint
               FROM bot_matters
               WHERE bucket IN ('todo', 'tracking')
               ORDER BY
                 CASE WHEN sub_bucket IN ('urgent', 'blocked') THEN 0
                      WHEN bucket='tracking' THEN 1
                      ELSE 2 END ASC,
                 priority_score DESC,
                 updated_at DESC""",
        )
    except Exception:
        return stats, top_matters, member_stats, member_top_matters, member_matter_ids, active_tasks_by_member

    links_by_matter: dict[str, list[tuple[str, str]]] = {}
    if m_rows:
        try:
            mids = [str(r["id"] or "") for r in m_rows if r["id"]]
            for idx in range(0, len(mids), 400):
                chunk = mids[idx : idx + 400]
                ph = ",".join("?" for _ in chunk)
                for lr in rows(
                    db,
                    f"SELECT matter_id, source_kind, source_id FROM bot_matter_links WHERE source_kind IN ('task', 'candidate', 'research_task', 'research_candidate') AND matter_id IN ({ph})",
                    tuple(chunk),
                ):
                    mid_k = str(lr["matter_id"] or "")
                    sk = str(lr["source_kind"] or "")
                    sid = str(lr["source_id"] or "")
                    if mid_k and sk and sid:
                        links_by_matter.setdefault(mid_k, []).append((sk, sid))
        except Exception:
            pass

    member_seen_ids: dict[str, set[str]] = {}
    for r in m_rows:
        mat_id = str(r["id"] or "")
        ln = str(r["line"] or "").strip()
        bkt = str(r["bucket"] or "")
        sub = str(r["sub_bucket"] or "")
        upd = int(r["updated_at"] or 0)
        _raw_owner, eff_owner = resolve_matter_owner_from_ownership(r, links_by_matter.get(mat_id), ownership)
        item = {
            "id": mat_id,
            "line": ln,
            "title": _clean_text(r["title"] or "", 100),
            "bucket": bkt,
            "sub_bucket": sub,
            "meta": _clean_text(r["one_line_meta"] or "", 64),
            "updated_at": upd,
            "owner_bot_id": eff_owner,
        }
        for key in (("", ln) if ln else ("",)):
            _record_matter_into_bucket(stats, top_matters, key, item)

        _record_matter_into_bucket(member_stats, member_top_matters, eff_owner, item, seen_ids=member_seen_ids)
        if mat_id:
            mlist = member_matter_ids.setdefault(eff_owner, [])
            if mat_id not in mlist:
                mlist.append(mat_id)

    return stats, top_matters, member_stats, member_top_matters, member_matter_ids, active_tasks_by_member


def _collect_matter_overview_by_line(db) -> tuple[dict[str, dict[str, int]], dict[str, list[dict[str, Any]]]]:
    stats, top_matters, _, _, _, _ = _collect_matter_overview(db)
    return stats, top_matters


def _collect_matter_stats_by_line(db) -> dict[str, dict[str, int]]:
    stats, _ = _collect_matter_overview_by_line(db)
    return stats


def _extract_snippet_line(raw_content: str) -> str:
    plain = _strip_markdown_plain(raw_content)
    for ln in plain.splitlines():
        clean = _clean_text(ln, 100)
        if not clean or clean.startswith(("---", "===", "|")):
            continue
        if len(clean) >= 4 and not _TRIVIAL_TURN_RE.match(clean):
            return clean
    return ""


def _collect_thread_activity(db, thread_ids: list[str]) -> dict[str, dict[str, Any]]:
    clean_ids = [t for t in dict.fromkeys(thread_ids) if t]
    if not clean_ids:
        return {}
    placeholders = ",".join("?" for _ in clean_ids)
    out: dict[str, dict[str, Any]] = {}
    try:
        res = rows(
            db,
            f"SELECT thread, COUNT(*) AS c, MAX(created) AS last_at FROM agent_messages WHERE thread IN ({placeholders}) GROUP BY thread",
            tuple(clean_ids),
        )
        for r in res:
            out[str(r["thread"])] = {
                "count": int(r["c"] or 0),
                "last_active_at": int(r["last_at"] or 0),
                "latest_snippet": "",
            }
        recent_rows = rows(
            db,
            f"""SELECT thread, role, content, runtime, created
                FROM (
                  SELECT thread, role, content, runtime, created,
                         ROW_NUMBER() OVER (PARTITION BY thread ORDER BY created DESC) AS rn
                  FROM agent_messages
                  WHERE thread IN ({placeholders})
                )
                WHERE rn <= 6
                ORDER BY thread, rn ASC""",
            tuple(clean_ids),
        )
        for r in recent_rows:
            tid = str(r["thread"] or "")
            slot = out.get(tid)
            if not slot or slot["latest_snippet"]:
                continue
            if str(r["runtime"] or "") == "veeco-bot-group":
                continue
            snip = _extract_snippet_line(str(r["content"] or ""))
            if snip:
                slot["latest_snippet"] = snip
    except Exception:
        return out
    return out


def _collect_thread_msg_counts(db, thread_ids: list[str]) -> dict[str, int]:
    act = _collect_thread_activity(db, thread_ids)
    return {tid: int(v.get("count") or 0) for tid, v in act.items()}


def _collect_recent_memories_by_bot(
    db,
    *,
    line_bindings: dict[str, tuple[str, int]] | None = None,
    member_lines: dict[str, str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {"": []}
    b_map = line_bindings if line_bindings is not None else _line_bindings_map(db)
    try:
        m_rows = rows(
            db,
            """SELECT bot_id, bot_name, line, line_binding, summary, kind, pinned, created_at
               FROM bot_shared_memories
               ORDER BY pinned DESC, created_at DESC
               LIMIT 40""",
        )
    except Exception:
        return grouped
    for r in m_rows:
        ln = str(r.get("line") or "").strip()
        if not _is_line_binding_valid(ln, str(r.get("line_binding") or ""), b_map):
            continue
        bid = str(r["bot_id"] or "master")
        item = {
            "bot_id": bid,
            "bot_name": str(r["bot_name"] or ""),
            "line": ln,
            "summary": str(r["summary"] or ""),
            "kind": str(r["kind"] or "auto_turn"),
            "pinned": bool(r["pinned"]),
            "created_at": int(r["created_at"] or 0),
        }
        if len(grouped[""]) < 6:
            grouped[""].append(item)
        if member_lines is not None and bid in member_lines:
            bound_ln = str(member_lines.get(bid) or "").strip()
            if bound_ln and ln != bound_ln:
                continue
        b_list = grouped.setdefault(bid, [])
        if len(b_list) < 4:
            b_list.append(item)
    return grouped


_LEGACY_MASTER_NAME = "Veeco 秘书"
_DEFAULT_MASTER_NAME = "Veeco Bot"
_LEGACY_MASTER_ROLE = "总管 · 跨工作线统筹调度"
_DEFAULT_MASTER_ROLE = "跨工作线全局调度"
_LEGACY_MASTER_FOCUS = "全局总控 · 汇总各工作线与子 Bot 最新进度"
_DEFAULT_MASTER_FOCUS = "汇总各工作线与子 Bot 最新进度"
_LEGACY_MASTER_STATUS_LABEL = "总控在线"
_DEFAULT_MASTER_STATUS_LABEL = "主 Bot 在线"
_LEGACY_MASTER_SYSTEM_CTX = "全局总控视角：统筹全部工作线待处理、推进中任务与子 Bot 进展，重要外发与建任务前坚持人工确认。"
_DEFAULT_MASTER_SYSTEM_CTX = "主 Bot 全局视角：统筹全部工作线待处理、推进中任务与子 Bot 进展，重要外发与建任务前坚持人工确认。"
_LEGACY_LOCAL_RULE_PHRASE = "当前 Veeco 秘书处于本地规则编排模式"
_DEFAULT_LOCAL_RULE_PHRASE = "当前 Veeco Bot 处于本地规则编排模式"
_DEFAULT_MASTER_SHAPE = "closeup-rabbit"
_DEFAULT_MASTER_COLOR = "berry"
_LEGACY_MASTER_SHAPES = frozenset({"", "circle", "flat-ufo"})
_LEGACY_MASTER_COLORS = frozenset({"", "ink", "mist"})
_MASTER_AVATAR_MIGRATED_META_KEY = "bot_master_avatar_migrated_v1"


def migrate_legacy_master_copy(db) -> bool:
    """Idempotently migrate untouched legacy master defaults in DB without overwriting user edits."""
    changed = False
    existing = db.execute("SELECT * FROM bot_group_members WHERE id='master'").fetchone()
    if existing:
        row = dict(existing)
        updates: dict[str, Any] = {}
        if str(row.get("name") or "") == _LEGACY_MASTER_NAME:
            updates["name"] = _DEFAULT_MASTER_NAME
        if str(row.get("role") or "") == _LEGACY_MASTER_ROLE:
            updates["role"] = _DEFAULT_MASTER_ROLE
        if str(row.get("focus_title") or "") == _LEGACY_MASTER_FOCUS:
            updates["focus_title"] = _DEFAULT_MASTER_FOCUS
        if str(row.get("status_label") or "") == _LEGACY_MASTER_STATUS_LABEL:
            updates["status_label"] = _DEFAULT_MASTER_STATUS_LABEL

        priv_items = _normalize_private_items(row.get("private_context_json"))
        priv_changed = False
        for it in priv_items:
            txt = str(it.get("text") or "")
            new_txt = txt
            if new_txt == _LEGACY_MASTER_SYSTEM_CTX:
                new_txt = _DEFAULT_MASTER_SYSTEM_CTX
            elif _LEGACY_LOCAL_RULE_PHRASE in new_txt:
                new_txt = new_txt.replace(_LEGACY_LOCAL_RULE_PHRASE, _DEFAULT_LOCAL_RULE_PHRASE)
            if new_txt != txt:
                it["text"] = new_txt
                priv_changed = True
        if priv_changed:
            updates["private_context_json"] = pack(priv_items)

        if updates:
            stamp = now()
            set_sql = ", ".join(f"{k}=?" for k in updates)
            db.execute(
                f"UPDATE bot_group_members SET {set_sql}, updated_at=? WHERE id='master'",
                (*updates.values(), stamp),
            )
            changed = True

    try:
        if db.execute(
            "SELECT 1 FROM bot_shared_memories WHERE bot_id='master' AND bot_name=? LIMIT 1",
            (_LEGACY_MASTER_NAME,),
        ).fetchone():
            db.execute(
                "UPDATE bot_shared_memories SET bot_name=? WHERE bot_id='master' AND bot_name=?",
                (_DEFAULT_MASTER_NAME, _LEGACY_MASTER_NAME),
            )
            changed = True
        if db.execute(
            "SELECT 1 FROM bot_shared_memories WHERE summary LIKE ? LIMIT 1",
            (f"%{_LEGACY_LOCAL_RULE_PHRASE}%",),
        ).fetchone():
            db.execute(
                "UPDATE bot_shared_memories SET summary=REPLACE(summary, ?, ?) WHERE summary LIKE ?",
                (_LEGACY_LOCAL_RULE_PHRASE, _DEFAULT_LOCAL_RULE_PHRASE, f"%{_LEGACY_LOCAL_RULE_PHRASE}%"),
            )
            changed = True
        if db.execute(
            "SELECT 1 FROM agent_threads WHERE title=? LIMIT 1",
            (_LEGACY_MASTER_NAME,),
        ).fetchone():
            db.execute(
                "UPDATE agent_threads SET title=? WHERE title=?",
                (_DEFAULT_MASTER_NAME, _LEGACY_MASTER_NAME),
            )
            changed = True
    except Exception:
        pass
    return changed


def _migrate_legacy_master_copy(db, row: dict[str, Any]) -> dict[str, Any]:
    """Ensure untouched legacy master defaults are normalized without issuing writes on clean reads."""
    needs_member_update = (
        str(row.get("name") or "") == _LEGACY_MASTER_NAME
        or str(row.get("role") or "") == _LEGACY_MASTER_ROLE
        or str(row.get("focus_title") or "") == _LEGACY_MASTER_FOCUS
        or str(row.get("status_label") or "") == _LEGACY_MASTER_STATUS_LABEL
        or _LEGACY_MASTER_SYSTEM_CTX in str(row.get("private_context_json") or "")
        or _LEGACY_LOCAL_RULE_PHRASE in str(row.get("private_context_json") or "")
    )
    if not needs_member_update:
        return row
    try:
        migrate_legacy_master_copy(db)
        refreshed = db.execute("SELECT * FROM bot_group_members WHERE id='master'").fetchone()
        if refreshed:
            return dict(refreshed)
    except Exception:
        pass
    return row


def _migrate_legacy_master_avatar(db, row: dict[str, Any]) -> dict[str, Any]:
    """One-time migration of untouched legacy master avatar defaults to立耳兔 without overwriting custom edits."""
    try:
        done = db.execute("SELECT value FROM meta WHERE key=?", (_MASTER_AVATAR_MIGRATED_META_KEY,)).fetchone()
        if done and str(done["value"] or "") == "1":
            return row
    except Exception:
        return row
    cur_shape = str(row.get("shape") or "").strip().lower()
    cur_color = str(row.get("color") or "").strip().lower()
    try:
        if cur_shape in _LEGACY_MASTER_SHAPES and cur_color in _LEGACY_MASTER_COLORS:
            db.execute(
                "UPDATE bot_group_members SET shape=?, color=?, updated_at=? WHERE id='master'",
                (_DEFAULT_MASTER_SHAPE, _DEFAULT_MASTER_COLOR, now()),
            )
            row["shape"] = _DEFAULT_MASTER_SHAPE
            row["color"] = _DEFAULT_MASTER_COLOR
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_MASTER_AVATAR_MIGRATED_META_KEY, "1"))
    except Exception:
        pass
    return row


def ensure_master_member(db, *, store_root: Path | None = None) -> dict[str, Any]:
    """Idempotently ensure the pinned master bot (`Veeco Bot`) exists and is linked to the active Bot thread."""
    from . import bot_hub

    existing = db.execute("SELECT * FROM bot_group_members WHERE id='master'").fetchone()
    if existing:
        row = _migrate_legacy_master_copy(db, dict(existing))
        row = _migrate_legacy_master_avatar(db, row)
        # Keep master thread_id aligned with active global bot thread if missing/deleted
        tid = str(row.get("thread_id") or "").strip()
        if not tid or not db.execute("SELECT id FROM agent_threads WHERE id=?", (tid,)).fetchone():
            th = bot_hub.ensure_bot_thread(db, store_root=store_root)
            tid = str(th["id"])
            db.execute(
                "UPDATE bot_group_members SET thread_id=?, updated_at=? WHERE id='master'",
                (tid, now()),
            )
            row["thread_id"] = tid
        return row

    th = bot_hub.ensure_bot_thread(db, store_root=store_root)
    stamp = now()
    default_private = [
        {
            "id": f"pc_{uid()[:8]}",
            "text": _DEFAULT_MASTER_SYSTEM_CTX,
            "kind": "system",
            "created_at": stamp,
        }
    ]
    db.execute(
        """INSERT OR IGNORE INTO bot_group_members(
             id, name, role, shape, color, line, ctx_mode, focus_title,
             private_context_json, thread_id, status, status_label,
             is_master, archived, sort_order, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            "master",
            _DEFAULT_MASTER_NAME,
            _DEFAULT_MASTER_ROLE,
            _DEFAULT_MASTER_SHAPE,
            _DEFAULT_MASTER_COLOR,
            "",
            "rw",
            _DEFAULT_MASTER_FOCUS,
            pack(default_private),
            str(th["id"]),
            "running",
            _DEFAULT_MASTER_STATUS_LABEL,
            1,
            0,
            0,
            stamp,
            stamp,
        ),
    )
    try:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_MASTER_AVATAR_MIGRATED_META_KEY, "1"))
    except Exception:
        pass
    row = db.execute("SELECT * FROM bot_group_members WHERE id='master'").fetchone()
    return dict(row) if row else {}


def sync_master_thread_id(db, thread_id: str) -> None:
    """Keep master member's thread_id synchronized when user opens a new global bot thread."""
    tid = str(thread_id or "").strip()
    if not tid:
        return
    try:
        db.execute(
            "UPDATE bot_group_members SET thread_id=?, updated_at=? WHERE id='master'",
            (tid, now()),
        )
    except Exception:
        pass


def has_ready_master_member(db) -> bool:
    """Return True if the master member already exists with a valid thread and migrated avatar/copy (read-only)."""
    existing = db.execute("SELECT id, name, thread_id, shape FROM bot_group_members WHERE id='master'").fetchone()
    if not existing:
        return False
    tid = str(existing["thread_id"] or "").strip()
    if not tid or not db.execute("SELECT 1 FROM agent_threads WHERE id=?", (tid,)).fetchone():
        return False
    mig = db.execute("SELECT value FROM meta WHERE key=?", (_MASTER_AVATAR_MIGRATED_META_KEY,)).fetchone()
    if not (mig and str(mig["value"] or "") == "1"):
        return False
    return True


def read_member_thread(
    db,
    member_id: str,
    *,
    store_root: Path | None = None,
    include_member: bool = True,
) -> tuple[dict[str, Any] | None, dict[str, Any]] | None:
    """Fast read-only lookup for a Bot member's existing thread; returns None if lazy creation/migration is needed."""
    from . import agent_core, bot_hub

    mid = str(member_id or "master").strip() or "master"
    if mid == "master":
        if not has_ready_master_member(db):
            return None
        th = bot_hub.read_bot_thread(db)
        if not th:
            return None
        row = db.execute("SELECT * FROM bot_group_members WHERE id='master'").fetchone()
        if not row or str(row["thread_id"] or "").strip() != str(th["id"]):
            return None
        member = get_member(db, mid, store_root=store_root, ensure_master=False) if include_member else None
        return (member, th) if (member or not include_member) else None

    row = db.execute("SELECT * FROM bot_group_members WHERE id=? AND archived=0", (mid,)).fetchone()
    if not row:
        raise Problem("未找到对应 Bot", 404)
    tid = str(row["thread_id"] or "").strip()
    if not tid or not db.execute("SELECT 1 FROM agent_threads WHERE id=?", (tid,)).fetchone():
        return None
    if not db.execute("SELECT 1 FROM meta WHERE key=?", (bot_hub.BOT_THREAD_META_PREFIX + tid,)).fetchone():
        return None
    th = agent_core.get_thread(db, tid)
    member = get_member(db, mid, store_root=store_root, ensure_master=False) if include_member else None
    return (member, th) if (member or not include_member) else None


def get_member(db, member_id: str, *, store_root: Path | None = None, ensure_master: bool = True) -> dict[str, Any] | None:
    mid = str(member_id or "").strip()
    if not mid:
        return None
    if mid == "master" and ensure_master:
        ensure_master_member(db, store_root=store_root)
    r = db.execute("SELECT * FROM bot_group_members WHERE id=?", (mid,)).fetchone()
    if not r:
        return None
    line_names = _line_name_map(db)
    line_bindings = _line_bindings_map(db)
    unshared_lines = _unshared_lines_set(db)
    (
        matter_stats,
        top_matters_map,
        member_matter_stats,
        member_top_matters,
        member_owned_matter_ids,
        member_owned_task_ids,
    ) = _collect_matter_overview(db)
    thread_activity = _collect_thread_activity(db, [str(r["thread_id"] or "")])
    memories_by_bot = _collect_recent_memories_by_bot(
        db,
        line_bindings=line_bindings,
        member_lines={str(r["id"]): str(r["line"] or "").strip()},
    )
    return _hydrate_member(
        dict(r),
        line_names=line_names,
        matter_stats=matter_stats,
        top_matters_map=top_matters_map,
        member_matter_stats=member_matter_stats,
        member_top_matters=member_top_matters,
        member_owned_matter_ids=member_owned_matter_ids,
        member_owned_task_ids=member_owned_task_ids,
        thread_activity=thread_activity,
        memories_by_bot=memories_by_bot,
        line_bindings=line_bindings,
        unshared_lines=unshared_lines,
    )


def find_member_by_thread(db, thread_id: str) -> dict[str, Any] | None:
    tid = str(thread_id or "").strip()
    if not tid:
        return None
    owner_mid = resolve_thread_owner_bot_id(db, tid)
    if not owner_mid:
        return None
    return get_member(db, owner_mid, ensure_master=False)


def list_roster_summary(db) -> list[dict[str, Any]]:
    """Fast read-only roster summary for `/api/state` first-paint hydration with single-track per-Bot status."""
    try:
        raw_rows = rows(
            db,
            "SELECT id, name, role, shape, color, line, ctx_mode, focus_title, status, status_label, is_master, sort_order "
            "FROM bot_group_members WHERE archived=0 "
            "ORDER BY is_master DESC, sort_order ASC, created_at DESC",
        )
    except Exception:
        return []
    if not raw_rows or not any(bool(r.get("is_master")) or str(r.get("id") or "") == "master" for r in raw_rows):
        return []
    line_names = _line_name_map(db)
    (
        _m_stats,
        _top_map,
        member_matter_stats,
        _member_top,
        member_owned_matter_ids,
        member_owned_task_ids,
    ) = _collect_matter_overview(db)
    out: list[dict[str, Any]] = []
    for r in raw_rows:
        is_master = bool(r.get("is_master")) or str(r.get("id") or "") == "master"
        mid = "master" if is_master else str(r.get("id") or "").strip()
        line_id = "" if is_master else str(r.get("line") or "").strip()
        line_name = "全部工作线" if not line_id else line_names.get(line_id, line_id)
        shape = normalize_shape(r.get("shape"), _DEFAULT_MASTER_SHAPE if is_master else "cloud")
        color = normalize_color(r.get("color"), _DEFAULT_MASTER_COLOR if is_master else "mist")
        st = dict(member_matter_stats.get(mid) or _empty_matter_stats())
        owned_matter_list = list(member_owned_matter_ids.get(mid) or [])
        owned_task_list = list(member_owned_task_ids.get(mid) or [])
        owned_task_cnt = len(owned_task_list)
        if st["urgent"] > 0 or st["blocked"] > 0:
            status = "urgent"
            status_label = f"待关注 · {st['urgent'] + st['blocked']}"
        elif st["tracking"] > 0 or owned_task_cnt > 0:
            run_cnt = max(int(st["tracking"] or 0), owned_task_cnt)
            status = "running"
            status_label = f"推进中 · {run_cnt}"
        elif st["todo"] > 0:
            status = "running"
            status_label = f"待处理 · {st['todo']}"
        elif is_master:
            status = "done"
            status_label = "主 Bot 在线"
        else:
            status = "idle"
            status_label = "就绪"
        out.append({
            "id": mid,
            "name": str(r.get("name") or (_DEFAULT_MASTER_NAME if is_master else "Bot")),
            "role": str(r.get("role") or (_DEFAULT_MASTER_ROLE if is_master else "")),
            "shape": shape,
            "color": color,
            "line": line_id,
            "line_name": line_name,
            "ctx_mode": normalize_ctx_mode(r.get("ctx_mode"), "rw"),
            "focus_title": str(r.get("focus_title") or ""),
            "private_context": [],
            "status": status,
            "status_label": status_label,
            "progress_text": status_label,
            "matter_stats": {
                "todo": int(st.get("todo") or 0),
                "urgent": int(st.get("urgent") or 0),
                "tracking": int(st.get("tracking") or 0),
                "blocked": int(st.get("blocked") or 0),
            },
            "owned_matter_ids": owned_matter_list,
            "owned_task_ids": owned_task_list,
            "is_master": is_master,
            "sort_order": 0 if is_master else int(r.get("sort_order") or 0),
        })
    return out


def list_members(
    db,
    *,
    include_archived: bool = False,
    store_root: Path | None = None,
    ensure_master: bool = True,
) -> list[dict[str, Any]]:
    if ensure_master:
        ensure_master_member(db, store_root=store_root)
    sql = (
        "SELECT * FROM bot_group_members "
        + ("" if include_archived else "WHERE archived=0 ")
        + "ORDER BY is_master DESC, sort_order ASC, created_at DESC"
    )
    raw_rows = rows(db, sql)
    line_names = _line_name_map(db)
    line_bindings = _line_bindings_map(db)
    unshared_lines = _unshared_lines_set(db)
    (
        matter_stats,
        top_matters_map,
        member_matter_stats,
        member_top_matters,
        member_owned_matter_ids,
        member_owned_task_ids,
    ) = _collect_matter_overview(db)
    thread_activity = _collect_thread_activity(db, [str(r["thread_id"] or "") for r in raw_rows])
    memories_by_bot = _collect_recent_memories_by_bot(
        db,
        line_bindings=line_bindings,
        member_lines={str(r["id"]): str(r["line"] or "").strip() for r in raw_rows},
    )
    out: list[dict[str, Any]] = []
    for r in raw_rows:
        item = _hydrate_member(
            dict(r),
            line_names=line_names,
            matter_stats=matter_stats,
            top_matters_map=top_matters_map,
            member_matter_stats=member_matter_stats,
            member_top_matters=member_top_matters,
            member_owned_matter_ids=member_owned_matter_ids,
            member_owned_task_ids=member_owned_task_ids,
            thread_activity=thread_activity,
            memories_by_bot=memories_by_bot,
            line_bindings=line_bindings,
            unshared_lines=unshared_lines,
        )
        if item:
            out.append(item)
    return out


def _seed_member_greeting(
    db,
    *,
    thread_id: str,
    name: str,
    role: str,
    line: str,
    line_name: str,
    ctx_mode: str,
) -> None:
    """Seed a Grokbot-style opening greeting that reflects real live lines & shared context."""
    stamp = now()
    all_lines = [str(r["name"] or r["id"]) for r in rows(db, "SELECT id, name FROM lines ORDER BY id='personal' DESC, name ASC")][:4]
    shared_cnt = int(
        (db.execute("SELECT COUNT(*) AS c FROM bot_shared_memories WHERE (?='' OR line='' OR line=?)", (line, line)).fetchone() or {"c": 0})["c"]
    )
    scope_phrase = (
        f"工作线「**{line_name}**」"
        if line
        else (f"工作台（{'、'.join(all_lines)}）" if all_lines else "全部工作线")
    )
    sync_phrase = (
        "每轮对话结束后我会自动提炼一句结论回写到全组共享层"
        if ctx_mode == "rw"
        else "我以只读方式参考全组共享层，不主动对外写入"
    )
    role_line = f"我的专项职责是：**{role}**。" if role else ""
    mem_hint = f"（当前已同步 {shared_cnt} 条全组共享记忆）" if shared_cnt > 0 else ""
    greeting = (
        f"Hi，我是 **{name}**。{role_line}\n\n"
        f"我已接入 {scope_phrase} 的全组共享上下文{mem_hint}，同时这里会作为我们的**高优先级独立单线会话**，不被其他并行任务稀释。{sync_phrase}。\n\n"
        "想先把哪件单线任务交给我盯紧？"
    )
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (uid(), thread_id, "assistant", greeting, "veeco-bot-group", "", "[]", "[]", stamp),
    )


def create_member(db, payload: dict[str, Any], *, store_root: Path | None = None) -> dict[str, Any]:
    from . import agent_core, bot_hub

    ensure_master_member(db, store_root=store_root)
    if not isinstance(payload, dict):
        raise Problem("请提供 Bot 配置")
    name = _clean_text(payload.get("name") or "", 32)
    if not name:
        raise Problem("请填写 Bot 名称")
    shape = normalize_shape(payload.get("shape"), "flat-rabbit")
    color = normalize_color(payload.get("color"), "mist")
    line = str(payload.get("line") or "").strip()[:80]
    if line:
        one(db, "SELECT id FROM lines WHERE id=?", (line,))
    ctx_mode = normalize_ctx_mode(payload.get("ctx_mode"), "rw")
    line_names = _line_name_map(db)
    line_name = line_names.get(line, line) if line else "全部工作线"
    role = _clean_text(payload.get("role") or "", 120) or f"{line_name}单线专项助手"
    focus_title = _clean_text(payload.get("focus_title") or role, 160)

    # Create a dedicated persistent agent_threads row isolated from project sidebars
    th = agent_core.create_thread(
        db,
        line=line,
        title=f"Bot · {name}"[:48],
        store_root=store_root,
        include_briefing=False,
    )
    tid = str(th["id"])
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_META_PREFIX + tid, "1"))

    stamp = now()
    member_id = f"bot_{uid()[:12]}"
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + tid, member_id))
    # Shift existing sub-bots sort_order down so newly created bot appears right below master (Grokbot UX)
    db.execute("UPDATE bot_group_members SET sort_order = sort_order + 1 WHERE is_master = 0")

    init_private = [
        {
            "id": f"pc_{uid()[:8]}",
            "text": f"P0 单线职责定位：{role}",
            "kind": "role",
            "created_at": stamp,
        }
    ]
    db.execute(
        """INSERT INTO bot_group_members(
             id, name, role, shape, color, line, ctx_mode, focus_title,
             private_context_json, thread_id, status, status_label,
             is_master, archived, sort_order, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            member_id,
            name,
            role,
            shape,
            color,
            line,
            ctx_mode,
            focus_title,
            pack(init_private),
            tid,
            "idle",
            "就绪",
            0,
            0,
            1,
            stamp,
            stamp,
        ),
    )

    _seed_member_greeting(
        db,
        thread_id=tid,
        name=name,
        role=role,
        line=line,
        line_name=line_name,
        ctx_mode=ctx_mode,
    )

    if ctx_mode == "rw":
        add_shared_memory(
            db,
            bot_id=member_id,
            bot_name=name,
            line=line,
            summary=f"新成员「{name}」加入 Bot Group（{line_name} · {role}）",
            kind="system",
            source_thread_id=tid,
        )

    return get_member(db, member_id, store_root=store_root) or {}


def update_member(db, member_id: str, patch: dict[str, Any], *, store_root: Path | None = None) -> dict[str, Any]:
    mid = str(member_id or "").strip()
    if mid == "master":
        ensure_master_member(db, store_root=store_root)
    existing = db.execute("SELECT * FROM bot_group_members WHERE id=?", (mid,)).fetchone()
    if not existing:
        raise Problem("未找到对应 Bot", 404)
    row = dict(existing)
    if not isinstance(patch, dict):
        raise Problem("无效更新参数")

    name = _clean_text(patch["name"], 32) if "name" in patch and str(patch.get("name") or "").strip() else row["name"]
    role = _clean_text(patch["role"], 120) if "role" in patch else row["role"]
    shape = normalize_shape(patch["shape"], row["shape"]) if "shape" in patch else row["shape"]
    color = normalize_color(patch["color"], row["color"]) if "color" in patch else row["color"]
    ctx_mode = row["ctx_mode"] if bool(row["is_master"]) else (normalize_ctx_mode(patch["ctx_mode"], row["ctx_mode"]) if "ctx_mode" in patch else row["ctx_mode"])
    focus_title = _clean_text(patch["focus_title"], 160) if "focus_title" in patch else row["focus_title"]

    line = row["line"]
    if "line" in patch and not bool(row["is_master"]):
        next_line = str(patch.get("line") or "").strip()[:80]
        if next_line:
            one(db, "SELECT id FROM lines WHERE id=?", (next_line,))
        if next_line != str(row["line"] or "").strip() and "focus_title" not in patch:
            focus_title = ""
        line = next_line

    status = row["status"]
    if "status" in patch:
        st_in = str(patch.get("status") or "").strip().lower()
        if st_in in VALID_STATUSES:
            status = st_in
    status_label = _clean_text(patch["status_label"], 40) if "status_label" in patch else row["status_label"]

    db.execute(
        """UPDATE bot_group_members
           SET name=?, role=?, shape=?, color=?, line=?, ctx_mode=?, focus_title=?,
               status=?, status_label=?, updated_at=?
           WHERE id=?""",
        (name, role, shape, color, line, ctx_mode, focus_title, status, status_label, now(), mid),
    )
    if bool(row["is_master"]) and ("shape" in patch or "color" in patch):
        try:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_MASTER_AVATAR_MIGRATED_META_KEY, "1"))
        except Exception:
            pass
    return get_member(db, mid, store_root=store_root) or {}


def delete_member(db, member_id: str) -> dict[str, Any]:
    mid = str(member_id or "").strip()
    if not mid or mid == "master":
        raise Problem("主 Bot「Veeco Bot」不可删除", 400)
    existing = db.execute("SELECT id, name FROM bot_group_members WHERE id=?", (mid,)).fetchone()
    if not existing:
        raise Problem("未找到对应 Bot", 404)
    db.execute("UPDATE bot_group_members SET archived=1, updated_at=? WHERE id=?", (now(), mid))
    return {"deleted": True, "id": mid}


def reorder_members(db, payload: Any, *, store_root: Path | None = None) -> list[dict[str, Any]]:
    """Persist custom sub-Bot arrangement order while keeping master Bot pinned at index 0."""
    ensure_master_member(db, store_root=store_root)
    raw_ids: Any = None
    if isinstance(payload, list):
        raw_ids = payload
    elif isinstance(payload, dict):
        for k in ("member_ids", "ids", "order"):
            if k in payload:
                raw_ids = payload.get(k)
                break
    if not isinstance(raw_ids, list):
        raise Problem("请提供有效的 Bot 顺序列表", 400)

    requested_ids: list[str] = []
    seen_req: set[str] = set()
    for item in raw_ids:
        if not isinstance(item, (str, int)):
            raise Problem("Bot ID 格式无效", 400)
        mid = str(item).strip()
        if not mid or mid == "master" or mid in seen_req:
            continue
        seen_req.add(mid)
        requested_ids.append(mid)

    active_sub_rows = rows(
        db,
        "SELECT id FROM bot_group_members WHERE archived=0 AND is_master=0 "
        "ORDER BY sort_order ASC, created_at DESC",
    )
    active_sub_ids = [str(r["id"]) for r in active_sub_rows if str(r.get("id") or "").strip()]
    active_sub_set = set(active_sub_ids)

    unknown = [mid for mid in requested_ids if mid not in active_sub_set]
    if unknown:
        raise Problem("未找到对应 Bot", 404)

    final_sub_ids = list(requested_ids)
    for sid in active_sub_ids:
        if sid not in seen_req:
            final_sub_ids.append(sid)

    db.execute("UPDATE bot_group_members SET sort_order=0 WHERE is_master=1 OR id='master'")
    for idx, sid in enumerate(final_sub_ids, start=1):
        db.execute("UPDATE bot_group_members SET sort_order=? WHERE id=?", (idx, sid))

    return list_members(db, include_archived=False, store_root=store_root, ensure_master=False)


def ensure_member_thread(db, member_id: str, *, store_root: Path | None = None) -> dict[str, Any]:
    from . import agent_core, bot_hub

    mid = str(member_id or "master").strip() or "master"
    if mid == "master":
        ensure_master_member(db, store_root=store_root)
        th = bot_hub.ensure_bot_thread(db, store_root=store_root)
        sync_master_thread_id(db, str(th["id"]))
        return th

    row = db.execute("SELECT * FROM bot_group_members WHERE id=? AND archived=0", (mid,)).fetchone()
    if not row:
        raise Problem("未找到对应 Bot", 404)
    tid = str(row["thread_id"] or "").strip()
    if tid and db.execute("SELECT id FROM agent_threads WHERE id=?", (tid,)).fetchone():
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_META_PREFIX + tid, "1"))
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + tid, mid))
        return agent_core.get_thread(db, tid)

    th = agent_core.create_thread(
        db,
        line=str(row["line"] or ""),
        title=f"Bot · {row['name']}"[:48],
        store_root=store_root,
        include_briefing=False,
    )
    tid = str(th["id"])
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_META_PREFIX + tid, "1"))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + tid, mid))
    db.execute("UPDATE bot_group_members SET thread_id=?, updated_at=? WHERE id=?", (tid, now(), mid))
    return agent_core.get_thread(db, tid)


def new_member_thread(db, member_id: str, *, store_root: Path | None = None) -> dict[str, Any]:
    from . import agent_core, bot_hub

    mid = str(member_id or "master").strip() or "master"
    if mid == "master":
        th = bot_hub.new_bot_thread(db, store_root=store_root)
        sync_master_thread_id(db, str(th["id"]))
        return th

    row = db.execute("SELECT * FROM bot_group_members WHERE id=? AND archived=0", (mid,)).fetchone()
    if not row:
        raise Problem("未找到对应 Bot", 404)
    old_tid = str(row["thread_id"] or "").strip()
    if old_tid:
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_META_PREFIX + old_tid, "1"))
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + old_tid, mid))
    th = agent_core.create_thread(
        db,
        line=str(row["line"] or ""),
        title=f"Bot · {row['name']}"[:48],
        store_root=store_root,
        include_briefing=False,
    )
    tid = str(th["id"])
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_META_PREFIX + tid, "1"))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + tid, mid))
    db.execute("UPDATE bot_group_members SET thread_id=?, updated_at=? WHERE id=?", (tid, now(), mid))
    line_names = _line_name_map(db)
    ln = str(row["line"] or "")
    _seed_member_greeting(
        db,
        thread_id=tid,
        name=str(row["name"] or ""),
        role=str(row["role"] or ""),
        line=ln,
        line_name=line_names.get(ln, ln) if ln else "全部工作线",
        ctx_mode=normalize_ctx_mode(row["ctx_mode"], "rw"),
    )
    return agent_core.get_thread(db, tid)


def add_private_context(
    db,
    member_id: str,
    text: str,
    *,
    kind: str = "manual",
    update_focus: bool = False,
) -> dict[str, Any]:
    mid = str(member_id or "").strip()
    if mid == "master":
        ensure_master_member(db)
    row = db.execute("SELECT * FROM bot_group_members WHERE id=?", (mid,)).fetchone()
    if not row:
        raise Problem("未找到对应 Bot", 404)
    clean = _clean_text(text, 240)
    if not clean:
        raise Problem("上下文内容不能为空")
    m_line = str(row["line"] or "").strip()
    m_bind = _line_bindings_map(db).get(m_line, ("", 0))[0] if m_line else ""
    items = _normalize_private_items(row["private_context_json"])
    # Deduplicate consecutive identical entries
    items = [it for it in items if it.get("text") != clean]
    new_pc: dict[str, Any] = {
        "id": f"pc_{uid()[:10]}",
        "text": clean,
        "kind": str(kind or "manual")[:24],
        "created_at": now(),
    }
    if m_line:
        new_pc["line"] = m_line
    if m_bind:
        new_pc["line_binding"] = m_bind
    items.insert(0, new_pc)
    items = items[:MAX_PRIVATE_CONTEXT_ITEMS]
    focus = clean[:120] if update_focus else str(row["focus_title"] or "")
    db.execute(
        "UPDATE bot_group_members SET private_context_json=?, focus_title=?, updated_at=? WHERE id=?",
        (pack(items), focus, now(), mid),
    )
    return get_member(db, mid) or {}


def remove_private_context(db, member_id: str, entry_id: str) -> dict[str, Any]:
    mid = str(member_id or "").strip()
    eid = str(entry_id or "").strip()
    row = db.execute("SELECT * FROM bot_group_members WHERE id=?", (mid,)).fetchone()
    if not row:
        raise Problem("未找到对应 Bot", 404)
    existing_items = _normalize_private_items(row["private_context_json"])
    removed = [it for it in existing_items if it.get("id") == eid]
    items = [it for it in existing_items if it.get("id") != eid]
    db.execute(
        "UPDATE bot_group_members SET private_context_json=?, updated_at=? WHERE id=?",
        (pack(items), now(), mid),
    )
    if removed and removed[0].get("text"):
        from . import context_engine as _ce_bg
        _ce_bg.record_memory_tombstone(
            db,
            scope_bot=mid,
            scope_line=str(row["line"] or ""),
            target_kind="private_context",
            text=str(removed[0]["text"]),
        )
    return get_member(db, mid) or {}


def list_shared_memories(
    db,
    *,
    line: str = "",
    limit: int = 30,
    allowed_lines: set[str] | list[str] | tuple[str, ...] | None = None,
) -> list[dict[str, Any]]:
    clean_line = str(line or "").strip()
    lim = max(1, min(int(limit or 30), 80))
    if allowed_lines is not None:
        allowed_set = sorted({str(x).strip() for x in allowed_lines if str(x or "").strip()})
        if not allowed_set or (clean_line and clean_line not in allowed_set):
            return []
        if clean_line:
            mem_rows = rows(
                db,
                """SELECT * FROM bot_shared_memories
                   WHERE line=? AND COALESCE(bot_id, '') <> 'master'
                   ORDER BY pinned DESC, created_at DESC
                   LIMIT ?""",
                (clean_line, min(lim * 2, 120)),
            )
        else:
            placeholders = ",".join("?" for _ in allowed_set)
            mem_rows = rows(
                db,
                f"""SELECT * FROM bot_shared_memories
                    WHERE line IN ({placeholders}) AND COALESCE(bot_id, '') <> 'master'
                    ORDER BY pinned DESC, created_at DESC
                    LIMIT ?""",
                (*allowed_set, min(lim * 2, 120)),
            )
    elif clean_line:
        mem_rows = rows(
            db,
            """SELECT * FROM bot_shared_memories
               WHERE line='' OR line=?
               ORDER BY pinned DESC, created_at DESC
               LIMIT ?""",
            (clean_line, min(lim * 2, 120)),
        )
    else:
        mem_rows = rows(
            db,
            """SELECT * FROM bot_shared_memories
               ORDER BY pinned DESC, created_at DESC
               LIMIT ?""",
            (min(lim * 2, 120),),
        )
    line_names = _line_name_map(db)
    line_bindings = _line_bindings_map(db)
    member_meta = {
        str(r["id"]): {
            "name": str(r["name"] or ""),
            "color": normalize_color(r["color"], _DEFAULT_MASTER_COLOR if r["is_master"] else "blue"),
            "shape": normalize_shape(r["shape"], _DEFAULT_MASTER_SHAPE if r["is_master"] else "cloud"),
        }
        for r in rows(db, "SELECT id, name, color, shape, is_master FROM bot_group_members")
    }
    from . import context_engine as _ce_bg
    out: list[dict[str, Any]] = []
    for r in mem_rows:
        bid = str(r["bot_id"] or "master")
        mm = member_meta.get(bid, {})
        ln = str(r["line"] or "").strip()
        if not _is_line_binding_valid(ln, str(r.get("line_binding") or ""), line_bindings):
            continue
        sum_txt = str(r["summary"] or "")
        if _ce_bg.is_tombstoned(db, scope_bot=bid, scope_line=ln, target_kind="shared_memory", text=sum_txt):
            continue
        out.append({
            "id": str(r["id"]),
            "bot_id": bid,
            "bot_name": str(r["bot_name"] or mm.get("name") or _DEFAULT_MASTER_NAME),
            "bot_color": mm.get("color") or _DEFAULT_MASTER_COLOR,
            "bot_shape": mm.get("shape") or _DEFAULT_MASTER_SHAPE,
            "line": ln,
            "line_name": line_names.get(ln, ln) if ln else "全部工作线",
            "summary": sum_txt,
            "kind": str(r["kind"] or "auto_turn"),
            "source_thread_id": str(r["source_thread_id"] or ""),
            "pinned": bool(r["pinned"]),
            "created_at": int(r["created_at"] or 0),
        })
        if len(out) >= lim:
            break
    return out


def add_shared_memory(
    db,
    *,
    bot_id: str = "master",
    bot_name: str = "",
    line: str = "",
    summary: str = "",
    kind: str = "manual_pin",
    pinned: bool = False,
    source_thread_id: str = "",
    source_turn_id: str = "",
) -> dict[str, Any]:
    clean_sum = _clean_text(summary, 220)
    if not clean_sum:
        raise Problem("共享记忆内容不能为空")
    from . import context_engine as _ce_bg
    if _ce_bg.contains_sensitive_secret(clean_sum):
        if kind == "auto_turn":
            return {"id": "", "summary": "", "skipped_sensitive": True}
        clean_sum = _ce_bg.redact_sensitive_text(clean_sum)
    bid = str(bot_id or "master").strip() or "master"
    bname = str(bot_name or "").strip()
    clean_line = str(line or "").strip()[:80]
    if kind == "auto_turn" and _ce_bg.is_tombstoned(
        db, scope_bot=bid, scope_line=clean_line, target_kind="shared_memory", text=clean_sum
    ):
        return {"id": "", "summary": "", "skipped_tombstoned": True}
    if kind == "manual_pin":
        _ce_bg.clear_memory_tombstone(
            db, scope_bot=bid, scope_line=clean_line, target_kind="shared_memory", text=clean_sum
        )
    if not bname:
        r = db.execute("SELECT name, line FROM bot_group_members WHERE id=?", (bid,)).fetchone()
        if r:
            bname = str(r["name"] or _DEFAULT_MASTER_NAME)
            if not clean_line and r["line"]:
                clean_line = str(r["line"])
        else:
            bname = _DEFAULT_MASTER_NAME
    stamp = now()
    clean_kind = str(kind or "manual_pin").strip()[:24]
    cur_line_bind = _line_bindings_map(db).get(clean_line, ("", 0))[0] if clean_line else ""

    # Deduplicate if exact same summary from same bot & current directory binding exists recently
    dup = db.execute(
        "SELECT id FROM bot_shared_memories WHERE bot_id=? AND line=? AND line_binding=? AND summary=? ORDER BY created_at DESC LIMIT 1",
        (bid, clean_line, cur_line_bind, clean_sum),
    ).fetchone()
    if dup:
        db.execute(
            "UPDATE bot_shared_memories SET created_at=?, pinned=MAX(pinned, ?), kind=? WHERE id=?",
            (stamp, 1 if pinned else 0, clean_kind, dup["id"]),
        )
        mem_id = str(dup["id"])
    else:
        mem_id = f"bsm_{uid()[:12]}"
        db.execute(
            """INSERT INTO bot_shared_memories(
                 id, bot_id, bot_name, line, line_binding, summary, kind,
                 source_thread_id, source_turn_id, pinned, created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                mem_id,
                bid,
                bname[:40],
                clean_line,
                cur_line_bind,
                clean_sum,
                clean_kind,
                str(source_thread_id or "")[:64],
                str(source_turn_id or "")[:64],
                1 if pinned else 0,
                stamp,
            ),
        )
        # Trim oldest unpinned auto memories beyond retention cap
        db.execute(
            """DELETE FROM bot_shared_memories
               WHERE pinned=0 AND id NOT IN (
                 SELECT id FROM bot_shared_memories ORDER BY pinned DESC, created_at DESC LIMIT ?
               )""",
            (MAX_SHARED_MEMORIES_RETENTION,),
        )
    all_mems = list_shared_memories(db, line="", limit=80)
    return next((m for m in all_mems if m["id"] == mem_id), {"id": mem_id, "summary": clean_sum})


def delete_shared_memory(db, memory_id: str) -> dict[str, Any]:
    mid = str(memory_id or "").strip()
    if not mid:
        raise Problem("缺少记忆 ID")
    old_row = db.execute("SELECT bot_id, line, summary FROM bot_shared_memories WHERE id=?", (mid,)).fetchone()
    cur = db.execute("DELETE FROM bot_shared_memories WHERE id=?", (mid,))
    if cur.rowcount == 0:
        raise Problem("未找到对应共享记忆", 404)
    if old_row and old_row["summary"]:
        from . import context_engine as _ce_bg
        _ce_bg.record_memory_tombstone(
            db,
            scope_bot=str(old_row["bot_id"] or "master"),
            scope_line=str(old_row["line"] or ""),
            target_kind="shared_memory",
            text=str(old_row["summary"]),
        )
    return {"deleted": True, "id": mid}


def _strip_markdown_plain(text: str) -> str:
    raw = str(text or "")
    cleaned = _MD_STRIP_RE.sub(lambda m: m.group(1) or m.group(2) or m.group(3) or " ", raw)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"^\s*[-*•>]\s*", "", cleaned, flags=re.MULTILINE)
    return cleaned


def distill_turn_summary(user_text: str, reply_text: str, *, bot_name: str = "") -> str:
    """Deterministically distill a single crisp progress/conclusion line after each Bot turn."""
    u = _clean_text(user_text, 120)
    if not u or _TRIVIAL_TURN_RE.match(u):
        return ""
    r_plain = _strip_markdown_plain(reply_text)
    lines = [
        _clean_text(ln, 140)
        for ln in r_plain.splitlines()
        if _clean_text(ln, 140) and not ln.strip().startswith(("---", "===", "|"))
    ]
    # Pick first substantive reply line (skip meta fallback warnings)
    picked_reply = ""
    for ln in lines:
        if ln.startswith(("Codex CLI 调用未通过", "调用未通过")):
            continue
        if len(ln) >= 6:
            picked_reply = ln
            break
    if not picked_reply:
        return _clean_text(u, 140)
    # Combine short user topic + distilled reply conclusion
    u_short = _clean_text(u, 48)
    r_short = _clean_text(picked_reply, 108)
    if u_short.lower() in r_short.lower():
        return r_short
    return _clean_text(f"{u_short} → {r_short}", 156)


def record_turn_context_sync(
    db,
    *,
    thread_id: str,
    user_text: str,
    reply_text: str,
    turn_id: str = "",
    focused_context: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Auto-sync P0 private context and (when ctx_mode=='rw') auto-distill to P1 shared memory after a turn."""
    member = find_member_by_thread(db, thread_id)
    if not member and isinstance(focused_context, dict) and focused_context.get("bot_id"):
        member = get_member(db, str(focused_context.get("bot_id") or ""))
    if not member:
        return None

    from . import context_engine as _ce_bg
    if _ce_bg.contains_sensitive_secret(user_text) or _ce_bg.contains_sensitive_secret(reply_text):
        return None
    mid = str(member["id"])
    summary = distill_turn_summary(user_text, reply_text, bot_name=member["name"])
    if not summary or _ce_bg.contains_sensitive_secret(summary):
        return None
    if _ce_bg.is_tombstoned(db, scope_bot=mid, scope_line=str(member["line"] or ""), target_kind="private_context", text=summary):
        return None

    # 1. Always update this Bot's P0 exclusive high-priority private context
    user_topic = _clean_text(user_text, 90)
    update_focus = not member["is_master"] and bool(user_topic) and not _TRIVIAL_TURN_RE.match(user_topic)
    p_text = summary
    m_line = str(member["line"] or "").strip()
    m_bind = _line_bindings_map(db).get(m_line, ("", 0))[0] if m_line else ""
    row = db.execute("SELECT private_context_json, focus_title, status FROM bot_group_members WHERE id=?", (mid,)).fetchone()
    if row:
        items = _normalize_private_items(row["private_context_json"])
        items = [it for it in items if not (it.get("text") == p_text and str(it.get("line_binding") or "") == m_bind)]
        new_pc_turn: dict[str, Any] = {
            "id": f"pc_{uid()[:10]}",
            "text": p_text,
            "kind": "turn",
            "created_at": now(),
        }
        if m_line:
            new_pc_turn["line"] = m_line
        if m_bind:
            new_pc_turn["line_binding"] = m_bind
        items.insert(0, new_pc_turn)
        items = items[:MAX_PRIVATE_CONTEXT_ITEMS]
        next_focus = user_topic if update_focus else str(row["focus_title"] or "")
        db.execute(
            "UPDATE bot_group_members SET private_context_json=?, focus_title=?, updated_at=? WHERE id=?",
            (pack(items), next_focus, now(), mid),
        )

    # 2. Auto-distill writeback to P1 Bot Group shared memory when ctx_mode == 'rw'
    shared_mem = None
    if member["ctx_mode"] == "rw":
        shared_mem = add_shared_memory(
            db,
            bot_id=mid,
            bot_name=member["name"],
            line=member["line"],
            summary=summary,
            kind="auto_turn",
            pinned=False,
            source_thread_id=thread_id,
            source_turn_id=turn_id,
        )
    return {"member_id": mid, "summary": summary, "shared_memory": shared_mem}


def build_group_prompt_block(
    db,
    *,
    thread_id: str = "",
    bot_id: str = "",
    line: str = "",
    focused_context: dict[str, Any] | None = None,
    allowed_lines: set[str] | list[str] | tuple[str, ...] | None = None,
) -> str:
    """Build dual-layer prompt context: P0 exclusive bot context FIRST, then P1 Bot Group shared layer."""
    allowed_set = (
        {str(x).strip() for x in allowed_lines if str(x or "").strip()}
        if allowed_lines is not None else None
    )
    if allowed_set is not None and not allowed_set:
        return ""

    member = None
    explicit_bid = str(bot_id or (focused_context.get("bot_id") if isinstance(focused_context, dict) else "") or "").strip()
    if explicit_bid:
        member = get_member(db, explicit_bid)
    if not member and thread_id:
        member = find_member_by_thread(db, thread_id)
    if not member:
        if allowed_set is not None:
            return ""
        ensure_master_member(db)
        member = get_member(db, "master")
    if not member:
        return ""

    all_members = list_members(db, include_archived=False, ensure_master=(allowed_set is None))
    if allowed_set is not None:
        if member.get("is_master") or member["id"] == "master" or (member.get("line") and member["line"] not in allowed_set):
            req_line = str(line or "").strip()
            scoped_candidates = [
                m for m in all_members
                if not m.get("is_master")
                and m["id"] != "master"
                and str(m.get("line") or "") in allowed_set
                and (not req_line or m.get("line") == req_line)
            ]
            if not scoped_candidates:
                return ""
            member = scoped_candidates[0]
        effective_line = str(member.get("line") or line or "").strip()
        if effective_line and effective_line not in allowed_set:
            return ""
        peers = [
            m for m in all_members
            if m["id"] != member["id"]
            and not m.get("is_master")
            and m["id"] != "master"
            and str(m.get("line") or "") in allowed_set
            and (not effective_line or m["line"] == effective_line)
        ]
        shared_mems = list_shared_memories(db, line=effective_line, limit=10, allowed_lines=allowed_set)
    else:
        effective_line = member["line"] or str(line or "").strip()
        peers = [
            m for m in all_members
            if m["id"] != member["id"] and (not effective_line or not m["line"] or m["line"] == effective_line)
        ]
        shared_mems = list_shared_memories(db, line=effective_line, limit=10)

    out: list[str] = []
    # P0 Exclusive High-Priority Context (strictly at top)
    if not member["is_master"]:
        out.append(f"【P0 当前 Bot 高优先级独立上下文（严格优先遵守，不要被其他 Bot 的话题稀释）】")
        out.append(f"- 你的身份：{member['name']}（{member['role'] or '专项助手'} · 绑定工作线：{member['line_name']}）")
        if member["focus_title"]:
            out.append(f"- 当前单线焦点：{member['focus_title']}")
        out.append(
            "- 共享同步策略："
            + ("本轮结束后自动提炼结论回写至全组共享层" if member["ctx_mode"] == "rw" else "只读全组共享层，不对外回写")
        )
        if member["private_context"]:
            out.append("- 本 Bot 独占高优记忆（P0）：")
            for pc in member["private_context"][:8]:
                out.append(f"  · {pc['text']}")
        out.append("")
    else:
        master_label = str(member.get("name") or _DEFAULT_MASTER_NAME)
        out.append(f"【P0 当前身份：{master_label}（Bot Group 主 Bot）】")
        if member["private_context"]:
            for pc in member["private_context"][:4]:
                out.append(f"- {pc['text']}")
        out.append("")

    # P1 Bot Group Shared Context
    if peers or shared_mems:
        out.append("【P1 Bot Group 全组共享上下文（用于知晓其他 Bot 进度与跨线结论，优先级低于本 Bot P0 焦点）】")
        if peers:
            out.append("- 全组其他 Bot 实时状态：")
            for p in peers[:10]:
                out.append(f"  · {p['name']}（{p['line_name']} · {p['status_label']}）：{p['focus_title'] or p['role']}")
        if shared_mems:
            out.append("- 全组最新共享记忆：")
            _sm_chars = 0
            _sm_count = 0
            for sm in shared_mems[:10]:
                if _sm_count >= 5:
                    break
                pin_tag = "[置顶] " if sm["pinned"] else ""
                line_txt = f"  · {pin_tag}[{sm['bot_name']} · {sm['line_name']}] {sm['summary']}"
                if _sm_count > 0 and (_sm_chars + len(line_txt)) > 800:
                    break
                out.append(line_txt[:260])
                _sm_chars += len(line_txt[:260])
                _sm_count += 1
        out.append("")

    return "\n".join(out) + ("\n" if out else "")


def build_group_payload(
    db,
    *,
    line: str = "",
    store_root: Path | None = None,
    ensure_master: bool = True,
) -> dict[str, Any]:
    """Assemble full Bot Group state for workspace & API consumers."""
    members = list_members(db, include_archived=False, store_root=store_root, ensure_master=ensure_master)
    shared_memories = list_shared_memories(db, line=line, limit=40)
    return {
        "members": members,
        "shared_memories": shared_memories,
        "shapes": list(VALID_SHAPES),
        "colors": [{"id": tok, "hex": hx} for tok, hx in COLOR_TOKENS],
    }
