"""Local-first Veeco Team domain store, dual-space isolation, scoped distiller & outbox.

Strictly maintains SQLite `PRAGMA user_version=5` backward compatibility:
- Uses `CREATE TABLE IF NOT EXISTS` for the 4 additive `team_*` tables.
- Adds 3 defaulted columns (`org_id`, `shared_line_id`, `share_scope`) to `lines`
  via idempotent `PRAGMA table_info(lines)` inspection.
- Never performs network I/O inside SQLite transactions (all Hub writes enqueue
  into `team_outbox` and are flushed asynchronously by `workbench/team_client.py`).
- Personal lines (`share_scope != 'org_shared'`) are hard-blocked from sending
  A2A inquiries and strictly excluded from inbound scoped distillation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from typing import Any

from . import team_sanitizer
from .store import Problem, confirm, create_candidate, event, now, one, pack, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS team_orgs (
  org_id TEXT PRIMARY KEY,
  slug TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL,
  hub_url TEXT NOT NULL,
  member_id TEXT NOT NULL,
  user_handle TEXT NOT NULL DEFAULT '',
  display_name TEXT NOT NULL DEFAULT '',
  role TEXT NOT NULL DEFAULT 'member',
  directory_version INTEGER NOT NULL DEFAULT 0,
  last_mailbox_cursor INTEGER NOT NULL DEFAULT 0,
  auto_send_inquiry INTEGER NOT NULL DEFAULT 0,
  l0_mode TEXT NOT NULL DEFAULT 'draft_only',
  status TEXT NOT NULL DEFAULT 'active',
  joined_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS team_directory_cache (
  org_id TEXT NOT NULL REFERENCES team_orgs(org_id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  item_id TEXT NOT NULL,
  slug TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  data_json TEXT NOT NULL DEFAULT '{}',
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(org_id, kind, item_id)
);
CREATE INDEX IF NOT EXISTS idx_team_dir_org_kind ON team_directory_cache(org_id, kind);

CREATE TABLE IF NOT EXISTS team_inquiries (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES team_orgs(org_id) ON DELETE CASCADE,
  direction TEXT NOT NULL,
  local_line_id TEXT NOT NULL DEFAULT '',
  shared_line_id TEXT NOT NULL DEFAULT '',
  source_task_id TEXT NOT NULL DEFAULT '',
  source_task_stage INTEGER NOT NULL DEFAULT 0,
  source_task_title TEXT NOT NULL DEFAULT '',

  root_inquiry_id TEXT NOT NULL,
  parent_inquiry_id TEXT NOT NULL DEFAULT '',
  hop_count INTEGER NOT NULL DEFAULT 0,
  max_hops INTEGER NOT NULL DEFAULT 1,

  peer_member_id TEXT NOT NULL DEFAULT '',
  peer_display_name TEXT NOT NULL DEFAULT '',
  target_capability_slug TEXT NOT NULL DEFAULT '',
  urgency TEXT NOT NULL DEFAULT 'blocking',

  question TEXT NOT NULL,
  context_summary TEXT NOT NULL DEFAULT '',
  suggested_options_json TEXT NOT NULL DEFAULT '[]',
  distilled_card_json TEXT NOT NULL DEFAULT '',
  answer_json TEXT NOT NULL DEFAULT '',

  status TEXT NOT NULL DEFAULT 'draft_confirm',
  revision INTEGER NOT NULL DEFAULT 1,
  deadline_at INTEGER NOT NULL DEFAULT 0,
  feishu_chat_id TEXT NOT NULL DEFAULT '',
  feishu_message_id TEXT NOT NULL DEFAULT '',
  feishu_peer_open_id TEXT NOT NULL DEFAULT '',
  feishu_last_reply_id TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_team_inq_dir_status ON team_inquiries(direction, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_team_inq_source_task ON team_inquiries(source_task_id, status);
CREATE INDEX IF NOT EXISTS idx_team_inq_org_line ON team_inquiries(org_id, local_line_id, created_at DESC);

CREATE TABLE IF NOT EXISTS team_delegations (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES team_orgs(org_id) ON DELETE CASCADE,
  direction TEXT NOT NULL,
  local_line_id TEXT NOT NULL DEFAULT '',
  shared_line_id TEXT NOT NULL DEFAULT '',
  goal_id TEXT NOT NULL DEFAULT '',
  goal_node_id TEXT NOT NULL DEFAULT '',
  local_task_id TEXT NOT NULL DEFAULT '',
  source_task_id TEXT NOT NULL DEFAULT '',
  peer_member_id TEXT NOT NULL DEFAULT '',
  peer_display_name TEXT NOT NULL DEFAULT '',
  target_capability_slug TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  brief TEXT NOT NULL DEFAULT '',
  criteria TEXT NOT NULL DEFAULT '',
  due TEXT NOT NULL DEFAULT '',
  delivery_summary TEXT NOT NULL DEFAULT '',
  reject_reason TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft_confirm',
  revision INTEGER NOT NULL DEFAULT 1,
  deadline_at INTEGER NOT NULL DEFAULT 0,
  feishu_chat_id TEXT NOT NULL DEFAULT '',
  feishu_message_id TEXT NOT NULL DEFAULT '',
  feishu_peer_open_id TEXT NOT NULL DEFAULT '',
  feishu_last_reply_id TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_team_deleg_dir_status ON team_delegations(direction, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_team_deleg_goal ON team_delegations(goal_id, goal_node_id);
CREATE INDEX IF NOT EXISTS idx_team_deleg_local_task ON team_delegations(local_task_id);

CREATE TABLE IF NOT EXISTS team_outbox (
  id TEXT PRIMARY KEY,
  org_id TEXT NOT NULL REFERENCES team_orgs(org_id) ON DELETE CASCADE,
  inquiry_id TEXT NOT NULL DEFAULT '',
  msg_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending',
  tries INTEGER NOT NULL DEFAULT 0,
  next_retry_at INTEGER NOT NULL DEFAULT 0,
  last_error TEXT NOT NULL DEFAULT '',
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_team_outbox_pending ON team_outbox(state, next_retry_at, created_at);
"""

TERMINAL_INQUIRY_STATUSES = frozenset({"closed", "answered", "rejected", "expired", "canceled", "failed_fallback"})
TERMINAL_DELEGATION_STATUSES = frozenset({"completed", "rejected", "canceled"})

_PEER_INQUIRY_RE = re.compile(
    r"\[VEECO_PEER_INQUIRY\]\s*(\{.*?\})\s*\[/VEECO_PEER_INQUIRY\]",
    re.S | re.I,
)


def _json_loads(raw: Any, fallback: Any) -> Any:
    if not raw or not isinstance(raw, str):
        return fallback
    try:
        parsed = json.loads(raw)
        return fallback if parsed is None else parsed
    except (ValueError, TypeError):
        return fallback


def ensure_team_delegation_columns(db) -> None:
    """Idempotently add backward-compatible Feishu anchor columns to `team_delegations`."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(team_delegations)").fetchall()}
    if not cols:
        return
    for col_name, col_def in (
        ("feishu_chat_id", "TEXT NOT NULL DEFAULT ''"),
        ("feishu_message_id", "TEXT NOT NULL DEFAULT ''"),
        ("feishu_peer_open_id", "TEXT NOT NULL DEFAULT ''"),
        ("feishu_last_reply_id", "TEXT NOT NULL DEFAULT ''"),
    ):
        if col_name not in cols:
            db.execute(f"ALTER TABLE team_delegations ADD COLUMN {col_name} {col_def}")


def ensure_line_team_columns(db) -> None:
    """Idempotently add backward-compatible team columns to `lines` (stays user_version=5)."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(lines)").fetchall()}
    if "org_id" not in cols:
        db.execute("ALTER TABLE lines ADD COLUMN org_id TEXT DEFAULT ''")
    if "shared_line_id" not in cols:
        db.execute("ALTER TABLE lines ADD COLUMN shared_line_id TEXT DEFAULT ''")
    if "share_scope" not in cols:
        db.execute("ALTER TABLE lines ADD COLUMN share_scope TEXT DEFAULT 'personal'")
    ensure_team_delegation_columns(db)


def _key_file_path(store_root: Path) -> Path:
    return Path(store_root) / "team-node-key.json"


def _write_json_0600(path: Path, data: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".team-key-", dir=str(path.parent))
    try:
        os.chmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def ensure_team_node_identity(store_root: Path) -> dict[str, Any]:
    """Return persistent local node_id & per-org HMAC secrets (mode 0600, never in SQLite)."""
    path = _key_file_path(store_root)
    if path.is_file():
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict) and str(parsed.get("node_id") or "").strip():
                if not isinstance(parsed.get("org_secrets"), dict):
                    parsed["org_secrets"] = {}
                return parsed
        except (OSError, ValueError, TypeError):
            pass
    identity = {
        "node_id": f"vnode_{secrets.token_hex(12)}",
        "org_secrets": {},
        "created_at": now(),
    }
    _write_json_0600(path, identity)
    return identity


def save_org_node_secret(store_root: Path, org_id: str, node_secret: str) -> dict[str, Any]:
    ident = ensure_team_node_identity(store_root)
    ident["org_secrets"][str(org_id)] = str(node_secret)
    ident["updated_at"] = now()
    _write_json_0600(_key_file_path(store_root), ident)
    return ident


def get_org_node_secret(store_root: Path, org_id: str) -> tuple[str, str]:
    ident = ensure_team_node_identity(store_root)
    return str(ident.get("node_id") or ""), str((ident.get("org_secrets") or {}).get(str(org_id)) or "")


def save_org_membership(
    db,
    *,
    hub_url: str,
    org: dict[str, Any],
    member: dict[str, Any],
    default_shared_line: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stamp = now()
    org_id = str(org.get("id") or "").strip()
    if not org_id:
        raise Problem("组织信息缺少 id", 400)
    db.execute(
        """INSERT INTO team_orgs(
             org_id, slug, name, hub_url, member_id, user_handle, display_name, role,
             directory_version, last_mailbox_cursor, auto_send_inquiry, l0_mode, status, joined_at, updated_at
           ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 'draft_only', 'active', ?, ?)
           ON CONFLICT(org_id) DO UPDATE SET
             slug=excluded.slug,
             name=excluded.name,
             hub_url=excluded.hub_url,
             member_id=excluded.member_id,
             user_handle=excluded.user_handle,
             display_name=excluded.display_name,
             role=excluded.role,
             status='active',
             updated_at=excluded.updated_at""",
        (
            org_id,
            str(org.get("slug") or ""),
            str(org.get("name") or org_id),
            str(hub_url or "").strip().rstrip("/"),
            str(member.get("id") or ""),
            str(member.get("user_handle") or ""),
            str(member.get("display_name") or member.get("user_handle") or ""),
            str(member.get("role") or "member"),
            int(org.get("directory_version") or 1),
            stamp,
            stamp,
        ),
    )
    if default_shared_line and default_shared_line.get("id"):
        db.execute(
            """INSERT OR REPLACE INTO team_directory_cache(org_id, kind, item_id, slug, title, data_json, updated_at)
               VALUES(?, 'shared_line', ?, ?, ?, ?, ?)""",
            (
                org_id,
                str(default_shared_line["id"]),
                str(default_shared_line.get("slug") or ""),
                str(default_shared_line.get("name") or ""),
                pack(default_shared_line),
                stamp,
            ),
        )
    return one(db, "SELECT * FROM team_orgs WHERE org_id=?", (org_id,))


def update_org_prefs(db, org_id: str, *, auto_send_inquiry: bool | None = None, status: str | None = None) -> dict[str, Any]:
    org = one(db, "SELECT * FROM team_orgs WHERE org_id=?", (org_id,))
    stamp = now()
    next_auto = int(bool(auto_send_inquiry)) if auto_send_inquiry is not None else int(org["auto_send_inquiry"])
    next_status = str(status) if status in ("active", "disconnected", "revoked") else str(org["status"])
    db.execute(
        "UPDATE team_orgs SET auto_send_inquiry=?, status=?, updated_at=? WHERE org_id=?",
        (next_auto, next_status, stamp, org_id),
    )
    return one(db, "SELECT * FROM team_orgs WHERE org_id=?", (org_id,))


def sync_directory_cache(db, org_id: str, directory: dict[str, Any]) -> None:
    if not directory or directory.get("unchanged"):
        return
    stamp = now()
    ver = int(directory.get("directory_version") or 1)
    assignments = directory.get("assignments") or []
    caps_by_member: dict[str, list[dict[str, Any]]] = {}
    for asg in assignments:
        mid = str(asg.get("member_id") or "")
        if mid:
            caps_by_member.setdefault(mid, []).append({
                "capability_slug": str(asg.get("capability_slug") or ""),
                "routing_weight": int(asg.get("routing_weight") or 100),
                "l0_mode": str(asg.get("l0_mode") or "draft_only"),
            })

    db.execute("DELETE FROM team_directory_cache WHERE org_id=?", (org_id,))
    for mem in directory.get("members") or []:
        mid = str(mem.get("id") or "")
        if not mid:
            continue
        enriched = dict(mem)
        enriched["capabilities"] = caps_by_member.get(mid, [])
        db.execute(
            """INSERT OR REPLACE INTO team_directory_cache(org_id, kind, item_id, slug, title, data_json, updated_at)
               VALUES(?, 'member', ?, ?, ?, ?, ?)""",
            (org_id, mid, str(mem.get("user_handle") or ""), str(mem.get("display_name") or ""), pack(enriched), stamp),
        )
    for cap in directory.get("capabilities") or []:
        cid = str(cap.get("id") or cap.get("slug") or "")
        if not cid:
            continue
        c_slug = str(cap.get("slug") or "")
        holders = [
            {
                "member_id": str(asg.get("member_id") or ""),
                "routing_weight": int(asg.get("routing_weight") or 100),
            }
            for asg in assignments
            if str(asg.get("capability_slug") or "") == c_slug
        ]
        enriched_cap = dict(cap)
        enriched_cap["holders"] = holders
        db.execute(
            """INSERT OR REPLACE INTO team_directory_cache(org_id, kind, item_id, slug, title, data_json, updated_at)
               VALUES(?, 'capability', ?, ?, ?, ?, ?)""",
            (org_id, cid, c_slug, str(cap.get("title") or ""), pack(enriched_cap), stamp),
        )
    for sline in directory.get("shared_lines") or []:
        sid = str(sline.get("id") or "")
        if not sid:
            continue
        db.execute(
            """INSERT OR REPLACE INTO team_directory_cache(org_id, kind, item_id, slug, title, data_json, updated_at)
               VALUES(?, 'shared_line', ?, ?, ?, ?, ?)""",
            (org_id, sid, str(sline.get("slug") or ""), str(sline.get("name") or ""), pack(sline), stamp),
        )

    db.execute(
        "UPDATE team_orgs SET directory_version=?, name=COALESCE(NULLIF(?,''), name), updated_at=? WHERE org_id=?",
        (ver, str(directory.get("name") or ""), stamp, org_id),
    )


def list_directory(db, org_id: str) -> dict[str, list[dict[str, Any]]]:
    items = rows(
        db,
        "SELECT kind, item_id, slug, title, data_json FROM team_directory_cache WHERE org_id=? ORDER BY title ASC",
        (org_id,),
    )
    out: dict[str, list[dict[str, Any]]] = {"members": [], "capabilities": [], "shared_lines": []}
    key_map = {"member": "members", "capability": "capabilities", "shared_line": "shared_lines"}
    for it in items:
        bucket = key_map.get(it["kind"])
        if bucket:
            out[bucket].append(_json_loads(it["data_json"], {}))
    return out


def bind_line_to_shared_line(db, line_id: str, *, org_id: str = "", shared_line_id: str = "") -> dict[str, Any]:
    ensure_line_team_columns(db)
    line_row = one(db, "SELECT id, name, org_id, shared_line_id, share_scope FROM lines WHERE id=?", (line_id,))
    clean_org = str(org_id or "").strip()
    clean_sline = str(shared_line_id or "").strip()
    if not clean_org or not clean_sline:
        db.execute(
            "UPDATE lines SET org_id='', shared_line_id='', share_scope='personal' WHERE id=?",
            (line_row["id"],),
        )
        return one(db, "SELECT id, name, org_id, shared_line_id, share_scope FROM lines WHERE id=?", (line_row["id"],))

    org = db.execute("SELECT org_id, status FROM team_orgs WHERE org_id=?", (clean_org,)).fetchone()
    if not org or org["status"] != "active":
        raise Problem("目标组织未加入或已断开", 404)
    db.execute(
        "UPDATE lines SET org_id=?, shared_line_id=?, share_scope='org_shared' WHERE id=?",
        (clean_org, clean_sline, line_row["id"]),
    )
    return one(db, "SELECT id, name, org_id, shared_line_id, share_scope FROM lines WHERE id=?", (line_row["id"],))


def get_line_team_binding(db, line_id: str) -> dict[str, Any]:
    ensure_line_team_columns(db)
    row = db.execute(
        "SELECT id, name, COALESCE(org_id,'') AS org_id, COALESCE(shared_line_id,'') AS shared_line_id, COALESCE(share_scope,'personal') AS share_scope FROM lines WHERE id=?",
        (line_id,),
    ).fetchone()
    if not row:
        return {"line_id": line_id, "share_scope": "personal", "org_id": "", "shared_line_id": ""}
    res = dict(row)
    if res["share_scope"] == "org_shared" and res["org_id"]:
        org = db.execute("SELECT name, hub_url, member_id, role, auto_send_inquiry, status FROM team_orgs WHERE org_id=?", (res["org_id"],)).fetchone()
        if org:
            res["org_name"] = org["name"]
            res["org_status"] = org["status"]
            res["member_id"] = org["member_id"]
            res["auto_send_inquiry"] = bool(org["auto_send_inquiry"])
        sl = db.execute(
            "SELECT title FROM team_directory_cache WHERE org_id=? AND kind='shared_line' AND item_id=?",
            (res["org_id"], res["shared_line_id"]),
        ).fetchone()
        if sl:
            res["shared_line_name"] = sl["title"]
    return res


def detect_peer_inquiry(output: str) -> dict[str, Any] | None:
    """Parse `[VEECO_PEER_INQUIRY]{...}[/VEECO_PEER_INQUIRY]` emitted by an Agent."""
    txt = str(output or "").strip()
    if not txt:
        return None
    from . import turn_distill

    spans = turn_distill.find_protocol_block_spans(txt, "PEER_INQUIRY")
    if not spans:
        return None
    obj = None
    raw_inner = ""
    for _, _, _, i_start, i_end in reversed(spans):
        raw_inner = txt[i_start:i_end]
        cand = turn_distill.parse_loose_protocol_json(raw_inner)
        if isinstance(cand, dict):
            obj = cand
            break
    if not isinstance(obj, dict):
        clean_q = turn_distill.strip_md_inline(raw_inner).strip()
        if not clean_q:
            return None
        obj = {"question": clean_q}
    question = str(obj.get("question") or "").strip()
    if not question:
        return None
    return {
        "target_capability": str(obj.get("target_capability") or obj.get("target_capability_slug") or "").strip()[:64],
        "target_member_id": str(obj.get("target_member_id") or "").strip()[:64],
        "urgency": str(obj.get("urgency") or "blocking").strip().lower(),
        "question": question[:1000],
        "context_summary": str(obj.get("context_summary") or obj.get("context") or "").strip()[:2400],
        "suggested_options": obj.get("suggested_options") if isinstance(obj.get("suggested_options"), list) else [],
        "expected_format": str(obj.get("expected_format") or "single_choice_with_note").strip()[:48],
        "timeout_sec": int(obj.get("timeout_sec") or 3600),
    }


def strip_peer_inquiry_block(output: str) -> str:
    from . import turn_distill

    return turn_distill.strip_protocol_blocks(str(output or "")).strip()


def build_prompt_directory_hint(db, line_id: str) -> str:
    """Build compact org capability routing prompt ONLY for `org_shared` lines."""
    binding = get_line_team_binding(db, line_id)
    if binding.get("share_scope") != "org_shared" or binding.get("org_status") != "active":
        return ""
    org_id = binding["org_id"]
    directory = list_directory(db, org_id)
    caps = directory.get("capabilities") or []
    members = [m for m in (directory.get("members") or []) if m.get("id") != binding.get("member_id")]
    if not caps and not members:
        return ""

    lines_out = [
        f"【团队共享工作线 · {binding.get('org_name', org_id)} / {binding.get('shared_line_name', binding.get('shared_line_id', ''))}】",
        "若遇到明确属于其他同事职能域且当前资料无法自行确认的阻塞问题，可输出单行 [VEECO_PEER_INQUIRY]{\"target_capability\":\"职能slug\",\"urgency\":\"blocking\",\"question\":\"问题\",\"context_summary\":\"脱敏后的最小背景\",\"suggested_options\":[{\"label\":\"选项A\",\"detail\":\"理由\"}]}[/VEECO_PEER_INQUIRY] 发起跨人异步询问（系统将自动脱敏并挂起当前任务，待对方拍板后自动唤醒；禁止夹带本地路径或凭据）。",
    ]
    if caps:
        cap_parts = []
        for c in caps[:12]:
            kw = ",".join((c.get("keywords") or [])[:5])
            cap_parts.append(f"- `{c.get('slug')}`（{c.get('title')}）：{c.get('description') or ''}{(' [' + kw + ']') if kw else ''}")
        lines_out.append("可用组织职能目录：\n" + "\n".join(cap_parts))
    elif members:
        mem_parts = [f"- {m.get('display_name')} (`{m.get('id')}`)" for m in members[:10]]
        lines_out.append("组织成员：\n" + "\n".join(mem_parts))
    hint = "\n".join(lines_out)
    return hint[:1500]


def _enqueue_outbox(db, org_id: str, inquiry_id: str, msg_type: str, payload: dict[str, Any]) -> str:
    oid = f"obx_{uid()}"
    stamp = now()
    db.execute(
        """INSERT INTO team_outbox(id, org_id, inquiry_id, msg_type, payload_json, state, tries, next_retry_at, last_error, created_at, updated_at)
           VALUES(?, ?, ?, ?, ?, 'pending', 0, 0, '', ?, ?)""",
        (oid, org_id, inquiry_id, msg_type, pack(payload), stamp, stamp),
    )
    return oid


def _hydrate_inquiry_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["suggested_options"] = _json_loads(out.get("suggested_options_json"), [])
    out["distilled_card"] = _json_loads(out.get("distilled_card_json"), None)
    out["answer"] = _json_loads(out.get("answer_json"), None)
    return out


def create_outbound_inquiry(
    db,
    *,
    line_id: str,
    source_task_id: str = "",
    source_task_stage: int = 0,
    source_task_title: str = "",
    target_capability: str = "",
    target_member_id: str = "",
    question: str = "",
    context_summary: str = "",
    suggested_options: list[Any] | None = None,
    urgency: str = "blocking",
    timeout_sec: int = 3600,
    auto_send: bool | None = None,
    hop_count: int = 0,
    max_hops: int = 1,
    root_inquiry_id: str = "",
    parent_inquiry_id: str = "",
) -> dict[str, Any]:
    binding = get_line_team_binding(db, line_id)
    if binding.get("share_scope") != "org_shared" or not binding.get("org_id") or not binding.get("shared_line_id"):
        raise Problem("个人私有工作线严禁发起跨人询问，请先将该工作线绑定至组织共享线", 403)
    if binding.get("org_status") != "active":
        raise Problem("该工作线所属组织当前未连接或已停用", 409)

    clean_cap = str(target_capability or "").strip()[:64]
    clean_mem = str(target_member_id or "").strip()[:64]
    if not clean_cap and not clean_mem:
        raise Problem("请指定目标职能标签或目标同事", 400)

    if hop_count >= max(1, int(max_hops or 1)):
        raise Problem("已达到跨人询问跳数上限（防 Agent 级联互聊死循环）", 409)

    sanitized = team_sanitizer.sanitize_outbound_payload(
        question=question,
        context_summary=context_summary,
        suggested_options=suggested_options,
        source_task_title=source_task_title,
    )
    if not sanitized["question"]:
        raise Problem("询问问题不能为空", 400)

    stamp = now()
    inq_id = f"inq_{uid()}"
    eff_timeout = max(60, min(86400, int(timeout_sec or 3600)))
    deadline_at = stamp + eff_timeout
    eff_urgency = urgency if urgency in ("blocking", "normal", "low") else "blocking"

    # Security guardrail: sensitive redaction hit ALWAYS requires manual draft confirmation
    want_auto = bool(binding.get("auto_send_inquiry")) if auto_send is None else bool(auto_send)
    if sanitized["has_sensitive_match"]:
        want_auto = False

    status = "queued_outbox" if want_auto else "draft_confirm"
    peer_name = ""
    if clean_mem:
        mrow = db.execute(
            "SELECT title FROM team_directory_cache WHERE org_id=? AND kind='member' AND item_id=?",
            (binding["org_id"], clean_mem),
        ).fetchone()
        if mrow:
            peer_name = str(mrow["title"] or "")

    meta_card = {
        "redactions": sanitized["redactions"],
        "has_sensitive_match": sanitized["has_sensitive_match"],
    }
    db.execute(
        """INSERT INTO team_inquiries(
             id, org_id, direction, local_line_id, shared_line_id, source_task_id, source_task_stage, source_task_title,
             root_inquiry_id, parent_inquiry_id, hop_count, max_hops, peer_member_id, peer_display_name,
             target_capability_slug, urgency, question, context_summary, suggested_options_json,
             distilled_card_json, answer_json, status, revision, deadline_at, created_at, updated_at
           ) VALUES(?, ?, 'outbound', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, 1, ?, ?, ?)""",
        (
            inq_id,
            binding["org_id"],
            line_id,
            binding["shared_line_id"],
            str(source_task_id or ""),
            int(source_task_stage or 0),
            sanitized["source_task_title"],
            root_inquiry_id or inq_id,
            parent_inquiry_id or "",
            int(hop_count),
            int(max_hops),
            clean_mem,
            peer_name,
            clean_cap,
            eff_urgency,
            sanitized["question"],
            sanitized["context_summary"],
            pack(sanitized["suggested_options"]),
            pack(meta_card),
            status,
            deadline_at,
            stamp,
            stamp,
        ),
    )

    if status == "queued_outbox":
        _enqueue_outbox(
            db,
            binding["org_id"],
            inq_id,
            "a2a.inquiry.create",
            {
                "inquiry_id": inq_id,
                "shared_line_id": binding["shared_line_id"],
                "root_inquiry_id": root_inquiry_id or inq_id,
                "parent_inquiry_id": parent_inquiry_id or "",
                "hop_count": int(hop_count),
                "max_hops": int(max_hops),
                "target_capability": clean_cap,
                "target_member_id": clean_mem,
                "urgency": eff_urgency,
                "source_task_title": sanitized["source_task_title"],
                "question": sanitized["question"],
                "context_summary": sanitized["context_summary"],
                "suggested_options": sanitized["suggested_options"],
                "deadline_at": deadline_at,
            },
        )

    if source_task_id:
        trow = db.execute("SELECT id FROM tasks WHERE id=?", (source_task_id,)).fetchone()
        if trow:
            event(
                db,
                source_task_id,
                "peer_inquiry_sent",
                pack({
                    "inquiry_id": inq_id,
                    "org_id": binding["org_id"],
                    "status": status,
                    "target_capability": clean_cap,
                    "target_member_id": clean_mem,
                    "question": sanitized["question"],
                    "deadline_at": deadline_at,
                    "redactions": sanitized["redactions"],
                }),
            )
            db.execute(
                "UPDATE tasks SET status='waiting', lease='', tries=0, reason=?, wake=?, updated=? WHERE id=?",
                (f"peer_inquiry:{inq_id}", deadline_at, stamp, source_task_id),
            )

    return _hydrate_inquiry_row(one(db, "SELECT * FROM team_inquiries WHERE id=?", (inq_id,)))


def confirm_send_inquiry(
    db,
    inquiry_id: str,
    *,
    question: str | None = None,
    context_summary: str | None = None,
    target_capability: str | None = None,
    target_member_id: str | None = None,
    revision: int | None = None,
) -> dict[str, Any]:
    inq = one(db, "SELECT * FROM team_inquiries WHERE id=? AND direction='outbound'", (inquiry_id,))
    if inq["status"] in ("queued_outbox", "routed", "delivered_to_peer", "awaiting_peer_owner"):
        return _hydrate_inquiry_row(inq)
    if inq["status"] != "draft_confirm":
        raise Problem(f"当前询问状态（{inq['status']}）不可发送", 409)
    if revision is not None and int(revision) != int(inq["revision"]):
        raise Problem("该询问已被其他端更新，请刷新后重试", 409)

    sanitized = team_sanitizer.sanitize_outbound_payload(
        question=question if question is not None else inq["question"],
        context_summary=context_summary if context_summary is not None else inq["context_summary"],
        suggested_options=_json_loads(inq["suggested_options_json"], []),
        source_task_title=inq["source_task_title"],
    )
    if not sanitized["question"]:
        raise Problem("询问问题不能为空", 400)
    next_cap = str(target_capability if target_capability is not None else inq["target_capability_slug"]).strip()[:64]
    next_mem = str(target_member_id if target_member_id is not None else inq["peer_member_id"]).strip()[:64]
    if not next_cap and not next_mem:
        raise Problem("请指定目标职能或目标同事", 400)

    stamp = now()
    deadline_at = max(int(inq["deadline_at"] or 0), stamp + 1800)
    db.execute(
        """UPDATE team_inquiries
           SET question=?, context_summary=?, target_capability_slug=?, peer_member_id=?,
               status='queued_outbox', revision=revision+1, deadline_at=?, updated_at=?
           WHERE id=?""",
        (sanitized["question"], sanitized["context_summary"], next_cap, next_mem, deadline_at, stamp, inquiry_id),
    )
    _enqueue_outbox(
        db,
        inq["org_id"],
        inquiry_id,
        "a2a.inquiry.create",
        {
            "inquiry_id": inquiry_id,
            "shared_line_id": inq["shared_line_id"],
            "root_inquiry_id": inq["root_inquiry_id"],
            "parent_inquiry_id": inq["parent_inquiry_id"],
            "hop_count": int(inq["hop_count"]),
            "max_hops": int(inq["max_hops"]),
            "target_capability": next_cap,
            "target_member_id": next_mem,
            "urgency": inq["urgency"],
            "source_task_title": sanitized["source_task_title"],
            "question": sanitized["question"],
            "context_summary": sanitized["context_summary"],
            "suggested_options": sanitized["suggested_options"],
            "deadline_at": deadline_at,
        },
    )
    if inq["source_task_id"]:
        db.execute(
            "UPDATE tasks SET wake=?, updated=? WHERE id=? AND status='waiting' AND reason=?",
            (deadline_at, stamp, inq["source_task_id"], f"peer_inquiry:{inquiry_id}"),
        )
    return _hydrate_inquiry_row(one(db, "SELECT * FROM team_inquiries WHERE id=?", (inquiry_id,)))


def _scoped_distill_inbound(
    db,
    *,
    org_id: str,
    shared_line_id: str,
    question: str,
    context_summary: str,
    suggested_options: list[dict[str, Any]],
    from_member_name: str,
) -> tuple[str, dict[str, Any]]:
    """Deterministic local-only scoped distiller.

    SECURITY INVARIANT: Queries ONLY local lines explicitly bound to `(org_id, share_scope='org_shared')`.
    Personal lines (`share_scope='personal'`) are NEVER read.
    """
    ensure_line_team_columns(db)
    safety = team_sanitizer.check_inbound_safety(question, context_summary)
    auth_lines = rows(
        db,
        "SELECT id, name, shared_line_id FROM lines WHERE share_scope='org_shared' AND org_id=?",
        (org_id,),
    )
    matched_local_line = ""
    allowed_line_ids: list[str] = []
    for lr in auth_lines:
        allowed_line_ids.append(lr["id"])
        if lr["shared_line_id"] == shared_line_id and not matched_local_line:
            matched_local_line = lr["id"]
    if not matched_local_line and allowed_line_ids:
        matched_local_line = allowed_line_ids[0]

    # Extract meaningful search tokens from question + context
    tokens = [
        tok.lower()
        for tok in re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fa5]{2,}", f"{question} {context_summary}")
        if len(tok) >= 2
    ]
    # Also add 2-char CJK bigrams for Chinese phrases
    bigrams: list[str] = []
    for tok in tokens:
        if re.match(r"^[\u4e00-\u9fa5]{4,}$", tok):
            for i in range(0, min(len(tok) - 1, 10)):
                bigrams.append(tok[i : i + 2])
    query_terms = list(dict.fromkeys(tokens[:12] + bigrams[:12]))

    hits: list[dict[str, Any]] = []
    if allowed_line_ids and not safety["flagged"]:
        placeholders = ",".join("?" for _ in allowed_line_ids)
        # 1. Search authorized shared-line notes ONLY
        note_rows = rows(
            db,
            f"SELECT id, line, body, created FROM notes WHERE line IN ({placeholders}) ORDER BY created DESC LIMIT 30",
            tuple(allowed_line_ids),
        )
        for nr in note_rows:
            body = str(nr.get("body") or "")
            low = body.lower()
            score = sum(1 for t in query_terms if t in low)
            if score > 0:
                clean_excerpt, _, _ = team_sanitizer.sanitize_text(body, limit=200)
                hits.append({
                    "ref_type": "note",
                    "line": nr["line"],
                    "title": clean_excerpt.splitlines()[0][:64] if clean_excerpt else "共享线笔记",
                    "excerpt": clean_excerpt,
                    "score": score,
                })

        # 2. Search authorized shared-line task_context_cards ONLY
        try:
            card_rows = rows(
                db,
                f"""SELECT tcc.task, tcc.line, tcc.goal, tcc.findings, tcc.open_questions, tcc.updated
                    FROM task_context_cards tcc
                    WHERE tcc.line IN ({placeholders})
                    ORDER BY tcc.updated DESC LIMIT 20""",
                tuple(allowed_line_ids),
            )
            for cr in card_rows:
                combined = f"{cr.get('goal') or ''} {cr.get('findings') or ''} {cr.get('open_questions') or ''}"
                low = combined.lower()
                score = sum(1 for t in query_terms if t in low)
                if score > 0:
                    clean_excerpt, _, _ = team_sanitizer.sanitize_text(combined, limit=200)
                    hits.append({
                        "ref_type": "context_card",
                        "line": cr["line"],
                        "title": str(cr.get("goal") or "共享任务上下文")[:64],
                        "excerpt": clean_excerpt,
                        "score": score,
                    })
        except Exception:
            pass

    hits.sort(key=lambda h: int(h.get("score") or 0), reverse=True)
    top_hits = [{k: v for k, v in h.items() if k != "score"} for h in hits[:3]]

    options: list[dict[str, Any]] = []
    for idx, opt in enumerate(suggested_options[:4]):
        if isinstance(opt, dict) and opt.get("label"):
            options.append({
                "label": str(opt["label"])[:120],
                "detail": str(opt.get("detail") or "")[:180],
                "recommended": idx == 0 and not safety["flagged"],
            })
        elif isinstance(opt, str) and opt.strip():
            options.append({"label": opt.strip()[:120], "detail": "", "recommended": idx == 0 and not safety["flagged"]})
    if not options:
        options = [
            {"label": "确认按此方案推进", "detail": "同意提问方当前背景中的推进方向", "recommended": not safety["flagged"]},
            {"label": "暂缓 / 需补充信息", "detail": "请提问方补充更多口径细节", "recommended": False},
        ]

    draft_answer = ""
    if top_hits:
        draft_answer = f"参考共享线已有记录「{top_hits[0]['title']}」：{top_hits[0]['excerpt'][:140]}"
    elif options and not safety["flagged"]:
        draft_answer = options[0]["label"]

    card = {
        "triage_level": safety["level"],
        "safety_reasons": safety["reasons"],
        "one_line_summary": f"{from_member_name or '同事'} 询问：{question[:96]}",
        "peer_context_hits": top_hits,
        "recommended_option_index": 0 if (options and not safety["flagged"]) else None,
        "options": options,
        "draft_answer": draft_answer,
        "scoped_lines_searched": len(allowed_line_ids),
    }
    return matched_local_line, card


def receive_inbound_inquiry(db, org_id: str, envelope: dict[str, Any]) -> dict[str, Any] | None:
    """Idempotently ingest an `a2a.inquiry.deliver` event and run scoped local distillation."""
    payload = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}
    inq_id = str(payload.get("inquiry_id") or "").strip()
    if not inq_id:
        return None
    existing = db.execute("SELECT * FROM team_inquiries WHERE id=?", (inq_id,)).fetchone()
    if existing:
        return _hydrate_inquiry_row(dict(existing))

    org = db.execute("SELECT * FROM team_orgs WHERE org_id=? AND status='active'", (org_id,)).fetchone()
    if not org:
        return None

    question = str(payload.get("question") or "").strip()[:1000]
    context_summary = str(payload.get("context_summary") or "").strip()[:2400]
    suggested = payload.get("suggested_options") if isinstance(payload.get("suggested_options"), list) else []
    from_name = str(payload.get("from_member_name") or "同事").strip()[:64]
    shared_line_id = str(payload.get("shared_line_id") or "").strip()

    local_line_id, distilled_card = _scoped_distill_inbound(
        db,
        org_id=org_id,
        shared_line_id=shared_line_id,
        question=question,
        context_summary=context_summary,
        suggested_options=suggested,
        from_member_name=from_name,
    )

    stamp = now()
    db.execute(
        """INSERT INTO team_inquiries(
             id, org_id, direction, local_line_id, shared_line_id, source_task_id, source_task_stage, source_task_title,
             root_inquiry_id, parent_inquiry_id, hop_count, max_hops, peer_member_id, peer_display_name,
             target_capability_slug, urgency, question, context_summary, suggested_options_json,
             distilled_card_json, answer_json, status, revision, deadline_at, created_at, updated_at
           ) VALUES(?, ?, 'inbound', ?, ?, '', 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 'awaiting_peer_owner', 1, ?, ?, ?)""",
        (
            inq_id,
            org_id,
            local_line_id,
            shared_line_id,
            str(payload.get("source_task_title") or "")[:160],
            str(payload.get("root_inquiry_id") or inq_id),
            str(payload.get("parent_inquiry_id") or ""),
            int(payload.get("hop_count") or 1),
            int(payload.get("max_hops") or 1),
            str(payload.get("from_member_id") or ""),
            from_name,
            str(payload.get("target_capability_slug") or ""),
            str(payload.get("urgency") or "blocking"),
            question,
            context_summary,
            pack(suggested),
            pack(distilled_card),
            int(payload.get("deadline_at") or (stamp + 3600)),
            stamp,
            stamp,
        ),
    )
    return _hydrate_inquiry_row(one(db, "SELECT * FROM team_inquiries WHERE id=?", (inq_id,)))


def _record_shared_decision_note(db, local_line_id: str, question: str, decision_text: str, peer_name: str) -> None:
    """Persist sanitized decision summary to the authorized shared line to avoid repeat questions."""
    if not local_line_id:
        return
    binding = get_line_team_binding(db, local_line_id)
    if binding.get("share_scope") != "org_shared":
        return
    clean_q, _, _ = team_sanitizer.sanitize_text(question, limit=180)
    clean_a, _, _ = team_sanitizer.sanitize_text(decision_text, limit=500)
    if not clean_q or not clean_a:
        return
    body = f"【团队拍板结论｜{peer_name or '同事'}】问题：{clean_q}\n结论：{clean_a}"
    db.execute(
        "INSERT INTO notes(id, line, task, body, created) VALUES(?, ?, '', ?, ?)",
        (uid(), local_line_id, body, now()),
    )


def answer_inbound_inquiry(
    db,
    inquiry_id: str,
    *,
    option_index: int | None = None,
    answer_text: str = "",
    rationale_summary: str = "",
    revision: int | None = None,
) -> dict[str, Any]:
    inq = one(db, "SELECT * FROM team_inquiries WHERE id=? AND direction='inbound'", (inquiry_id,))
    if inq["status"] == "answered":
        return _hydrate_inquiry_row(inq)
    if inq["status"] in TERMINAL_INQUIRY_STATUSES:
        raise Problem(f"该询问已处于终态（{inq['status']}），不可再答复", 409)
    if revision is not None and int(revision) != int(inq["revision"]):
        raise Problem("该待拍板卡已被其他设备更新，请刷新后查看", 409)

    card = _json_loads(inq["distilled_card_json"], {}) or {}
    options = card.get("options") if isinstance(card.get("options"), list) else _json_loads(inq["suggested_options_json"], [])
    chosen_label = ""
    if option_index is not None and 0 <= int(option_index) < len(options):
        opt = options[int(option_index)]
        chosen_label = str(opt.get("label") if isinstance(opt, dict) else opt or "").strip()

    clean_note = str(answer_text or "").strip()
    if chosen_label and clean_note and chosen_label not in clean_note:
        final_text = f"{chosen_label}：{clean_note}"
    else:
        final_text = clean_note or chosen_label
    if not final_text:
        raise Problem("请选择一个选项或填写答复内容", 400)

    sanitized_ans, _, _ = team_sanitizer.sanitize_text(final_text, limit=2400)
    sanitized_rat, _, _ = team_sanitizer.sanitize_text(rationale_summary, limit=600)
    evidence_refs = (card.get("peer_context_hits") or [])[:3]

    stamp = now()
    ans_payload = {
        "inquiry_id": inquiry_id,
        "answer_id": f"ans_{uid()}",
        "action": "answer",
        "resolution_mode": "owner_approved",
        "selected_option_index": int(option_index) if option_index is not None else None,
        "selected_option_label": chosen_label,
        "answer_text": sanitized_ans,
        "rationale_summary": sanitized_rat,
        "evidence_refs": evidence_refs,
        "answered_at": stamp,
    }
    db.execute(
        """UPDATE team_inquiries
           SET status='answered', answer_json=?, revision=revision+1, updated_at=?
           WHERE id=?""",
        (pack(ans_payload), stamp, inquiry_id),
    )
    is_demo = str(inquiry_id or "").startswith("demo_inq_")
    if not is_demo:
        _enqueue_outbox(db, inq["org_id"], inquiry_id, "a2a.inquiry.answer", ans_payload)
        _record_shared_decision_note(db, inq["local_line_id"], inq["question"], sanitized_ans, "本人拍板")
    return _hydrate_inquiry_row(one(db, "SELECT * FROM team_inquiries WHERE id=?", (inquiry_id,)))


def reject_inbound_inquiry(
    db,
    inquiry_id: str,
    *,
    reject_code: str = "owner_declined",
    reason_text: str = "",
    suggested_capability: str = "",
    revision: int | None = None,
) -> dict[str, Any]:
    inq = one(db, "SELECT * FROM team_inquiries WHERE id=? AND direction='inbound'", (inquiry_id,))
    if inq["status"] == "rejected":
        return _hydrate_inquiry_row(inq)
    if inq["status"] in TERMINAL_INQUIRY_STATUSES:
        raise Problem(f"该询问已处于终态（{inq['status']}）", 409)
    if revision is not None and int(revision) != int(inq["revision"]):
        raise Problem("该待拍板卡已被其他设备更新，请刷新后查看", 409)

    clean_reason, _, _ = team_sanitizer.sanitize_text(reason_text or "同事已退回该询问，请自行拍板或转问其他职能", limit=1000)
    stamp = now()
    rej_payload = {
        "inquiry_id": inquiry_id,
        "action": "reject",
        "reject_code": str(reject_code or "owner_declined")[:48],
        "reason_text": clean_reason,
        "suggested_capability": str(suggested_capability or "").strip()[:64],
        "rejected_at": stamp,
    }
    db.execute(
        """UPDATE team_inquiries
           SET status='rejected', answer_json=?, revision=revision+1, updated_at=?
           WHERE id=?""",
        (pack(rej_payload), stamp, inquiry_id),
    )
    if not str(inquiry_id or "").startswith("demo_inq_"):
        _enqueue_outbox(db, inq["org_id"], inquiry_id, "a2a.inquiry.reject", rej_payload)
    return _hydrate_inquiry_row(one(db, "SELECT * FROM team_inquiries WHERE id=?", (inquiry_id,)))


def create_demo_inbound_inquiry(db, org_id: str) -> dict[str, Any]:
    """Create a local-only interactive demo inquiry card so new users can feel 3-second approval safely."""
    org = db.execute("SELECT * FROM team_orgs WHERE org_id=? AND status='active'", (org_id,)).fetchone()
    if not org:
        raise Problem("目标团队不存在或未连接", 404)

    existing = db.execute(
        """SELECT * FROM team_inquiries
           WHERE org_id=? AND direction='inbound' AND id LIKE 'demo_inq_%'
             AND status IN ('awaiting_peer_owner', 'distilling')
           ORDER BY created_at DESC LIMIT 1""",
        (org_id,),
    ).fetchone()
    if existing:
        return _hydrate_inquiry_row(dict(existing))

    inq_id = f"demo_inq_{uid()}"
    stamp = now()
    question = "本周上线的新客首单优惠券，结算 GMV 口径是否计入平台补贴部分？"
    context_summary = (
        "同事的 Agent 在整理本周看板口径时遇到歧义，已自动脱敏本地路径与敏感字段，"
        "并挂起任务等待你拍板。你点击选项确认后，对方任务将自动唤醒继续执行。"
    )
    options = [
        {
            "label": "按实付金额统计（不含平台补贴）",
            "detail": "与财务对账口径一致，推荐作为看板默认口径",
            "recommended": True,
        },
        {
            "label": "按原价 GMV 统计（含平台补贴）",
            "detail": "便于评估活动整体拉新规模，需在图表备注",
            "recommended": False,
        },
        {
            "label": "两个口径同时输出",
            "detail": "主指标看实付，副指标展示含补贴 GMV",
            "recommended": False,
        },
    ]
    distilled_card = {
        "is_demo": True,
        "triage_level": "L1_OWNER_APPROVAL",
        "safety_reasons": [],
        "one_line_summary": "演示同事询问：首单优惠券结算 GMV 口径确认",
        "peer_context_hits": [
            {
                "title": "演示提示 · 仅本机演练，不会向飞书外发消息",
                "excerpt": "拍板后该条记录会归档到下方「最近已处理的询问」，真实协作时会自动回传给同事并唤醒对方任务。",
            }
        ],
        "recommended_option_index": 0,
        "options": options,
        "draft_answer": options[0]["label"],
        "scoped_lines_searched": 0,
    }
    db.execute(
        """INSERT INTO team_inquiries(
             id, org_id, direction, local_line_id, shared_line_id, source_task_id, source_task_stage, source_task_title,
             root_inquiry_id, parent_inquiry_id, hop_count, max_hops, peer_member_id, peer_display_name,
             target_capability_slug, urgency, question, context_summary, suggested_options_json,
             distilled_card_json, answer_json, status, revision, deadline_at, created_at, updated_at
           ) VALUES(?, ?, 'inbound', '', '', '', 0, '本周新客看板口径核对（演练）', ?, '', 1, 1, 'demo_peer', '产品同事（演练）',
                    '数据口径', 'blocking', ?, ?, ?, ?, '', 'awaiting_peer_owner', 1, ?, ?, ?)""",
        (
            inq_id,
            org_id,
            inq_id,
            question,
            context_summary,
            pack(options),
            pack(distilled_card),
            stamp + 86400,
            stamp,
            stamp,
        ),
    )
    return _hydrate_inquiry_row(one(db, "SELECT * FROM team_inquiries WHERE id=?", (inq_id,)))


def _fallback_task_to_local_question(db, inq: dict[str, Any], *, notice: str, suggested_capability: str = "") -> None:
    tid = str(inq.get("source_task_id") or "")
    if not tid:
        return
    trow = db.execute("SELECT id, status, reason, stage FROM tasks WHERE id=?", (tid,)).fetchone()
    if not trow or trow["status"] != "waiting" or trow["reason"] != f"peer_inquiry:{inq['id']}":
        return
    from . import task_queue

    opts = _json_loads(inq.get("suggested_options_json"), []) or []
    q_obj = {
        "id": uid(),
        "kind": "peer_fallback",
        "question": str(inq.get("question") or ""),
        "context": notice[:400],
        "bullets": [f"建议转问职能：{suggested_capability}"] if suggested_capability else [],
        "options": opts[:4],
        "allow_freeform": True,
        "asked_by": "veeco-team",
        "stage": int(trow["stage"] or 0),
        "source": "peer_fallback",
        "created": now(),
    }
    task_queue.set_pending_question(db, tid, q_obj)
    event(db, tid, "agent_question", pack(q_obj))
    db.execute(
        "UPDATE tasks SET status='waiting', reason='agent_question', wake=0, updated=? WHERE id=?",
        (now(), tid),
    )
    from . import store as _store_mod
    _store_mod.emit_stream_signal(tid, "done", {"tid": tid, "status": "waiting", "reason": "agent_question"})


def apply_remote_answer(db, org_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Idempotently apply `a2a.inquiry.answer` and wake the originating task."""
    inq_id = str(payload.get("inquiry_id") or "").strip()
    row = db.execute("SELECT * FROM team_inquiries WHERE id=? AND org_id=? AND direction='outbound'", (inq_id, org_id)).fetchone()
    if not row:
        return {"applied": False, "reason": "not_found"}
    inq = dict(row)
    if inq["status"] in TERMINAL_INQUIRY_STATUSES:
        return {"applied": False, "reason": "already_terminal", "status": inq["status"]}

    stamp = now()
    peer_name = str(payload.get("answered_by_name") or inq["peer_display_name"] or "同事")
    ans_text = str(payload.get("answer_text") or "").strip()
    cap_label = str(inq.get("target_capability_slug") or "同事")

    db.execute(
        """UPDATE team_inquiries
           SET status='closed', peer_display_name=?, answer_json=?, revision=revision+1, updated_at=?
           WHERE id=?""",
        (peer_name, pack(payload), stamp, inq_id),
    )

    woke_task = False
    tid = str(inq.get("source_task_id") or "")
    if tid:
        event(db, tid, "peer_inquiry_answer", pack(payload))
        trow = db.execute("SELECT id, status, reason FROM tasks WHERE id=?", (tid,)).fetchone()
        if trow and trow["status"] == "waiting" and trow["reason"] == f"peer_inquiry:{inq_id}":
            via = "飞书卡片" if payload.get("answered_via") == "feishu_card" else "Veeco"
            mat_body = (
                f"【同事拍板答复｜{peer_name}（{cap_label} · {via}）】\n"
                f"针对问题「{inq['question']}」，同事已确认：\n{ans_text}"
            )
            if payload.get("rationale_summary"):
                mat_body += f"\n补充说明：{payload['rationale_summary']}"
            event(db, tid, "material", mat_body)
            db.execute(
                "UPDATE tasks SET status='queued', reason='', wake=0, updated=? WHERE id=?",
                (stamp, tid),
            )
            woke_task = True

    _record_shared_decision_note(db, inq["local_line_id"], inq["question"], ans_text, peer_name)
    return {"applied": True, "woke_task": woke_task, "task_id": tid}


def apply_remote_reject(db, org_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    inq_id = str(payload.get("inquiry_id") or "").strip()
    row = db.execute("SELECT * FROM team_inquiries WHERE id=? AND org_id=? AND direction='outbound'", (inq_id, org_id)).fetchone()
    if not row:
        return {"applied": False, "reason": "not_found"}
    inq = dict(row)
    if inq["status"] in TERMINAL_INQUIRY_STATUSES:
        return {"applied": False, "reason": "already_terminal"}

    stamp = now()
    reason_text = str(payload.get("reason_text") or "同事已退回该询问").strip()
    suggested_cap = str(payload.get("suggested_capability") or "").strip()
    db.execute(
        """UPDATE team_inquiries
           SET status='rejected', answer_json=?, revision=revision+1, updated_at=?
           WHERE id=?""",
        (pack(payload), stamp, inq_id),
    )
    _fallback_task_to_local_question(
        db,
        inq,
        notice=f"向同事发起的询问已被退回：{reason_text}。请您直接拍板或转问其他同事。",
        suggested_capability=suggested_cap,
    )
    return {"applied": True}


def apply_remote_cancel(db, org_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    inq_id = str(payload.get("inquiry_id") or "").strip()
    row = db.execute("SELECT * FROM team_inquiries WHERE id=? AND org_id=? AND direction='inbound'", (inq_id, org_id)).fetchone()
    if not row or row["status"] in TERMINAL_INQUIRY_STATUSES:
        return {"applied": False}
    db.execute(
        "UPDATE team_inquiries SET status='canceled', answer_json=?, revision=revision+1, updated_at=? WHERE id=?",
        (pack(payload), now(), inq_id),
    )
    return {"applied": True}


def cancel_outbound_inquiry(db, inquiry_id: str, *, reason: str = "owner_took_over") -> dict[str, Any]:
    inq = one(db, "SELECT * FROM team_inquiries WHERE id=? AND direction='outbound'", (inquiry_id,))
    if inq["status"] in TERMINAL_INQUIRY_STATUSES:
        return _hydrate_inquiry_row(inq)
    was_sent = inq["status"] != "draft_confirm"
    next_status = "expired" if reason == "timeout_local" else "canceled"
    stamp = now()
    db.execute(
        "UPDATE team_inquiries SET status=?, revision=revision+1, updated_at=? WHERE id=?",
        (next_status, stamp, inquiry_id),
    )
    if was_sent:
        _enqueue_outbox(
            db,
            inq["org_id"],
            inquiry_id,
            "a2a.inquiry.cancel",
            {"inquiry_id": inquiry_id, "reason": reason},
        )
    notice = (
        "向同事发起的跨人询问已超时未收到答复，系统已自动取消在途请求，请您直接拍板或转问其他职能。"
        if reason == "timeout_local"
        else "您已取消向同事的等待中询问，请直接在此拍板推进任务。"
    )
    _fallback_task_to_local_question(db, inq, notice=notice)
    return _hydrate_inquiry_row(one(db, "SELECT * FROM team_inquiries WHERE id=?", (inquiry_id,)))


def on_inquiry_timeout(db, tid: str, inquiry_id: str) -> None:
    """Called from `store.claim()` when a waiting `peer_inquiry:<id>` task reaches `wake`."""
    row = db.execute("SELECT id, status FROM team_inquiries WHERE id=? AND direction='outbound'", (inquiry_id,)).fetchone()
    if not row:
        # Inquiry record missing — gracefully fall back to normal queued wake
        db.execute("UPDATE tasks SET status='queued', wake=0, reason='' WHERE id=? AND status='waiting'", (tid,))
        return
    if row["status"] in TERMINAL_INQUIRY_STATUSES:
        db.execute("UPDATE tasks SET status='queued', wake=0, reason='' WHERE id=? AND status='waiting'", (tid,))
        return
    cancel_outbound_inquiry(db, inquiry_id, reason="timeout_local")


def _hydrate_delegation_row(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out["revision"] = int(out.get("revision") or 1)
    return out


def _resolve_local_peer_hint(db, org_id: str, member_id: str = "", label_hint: str = "") -> tuple[str, str]:
    """Match a member_id or display_name/handle against cached org directory."""
    clean_id = str(member_id or "").strip()
    if clean_id:
        mrow = db.execute(
            "SELECT item_id, title FROM team_directory_cache WHERE org_id=? AND kind='member' AND item_id=?",
            (org_id, clean_id),
        ).fetchone()
        if mrow:
            return str(mrow["item_id"]), str(mrow["title"] or "")
        return clean_id, str(label_hint or "")
    hint = str(label_hint or "").strip()
    if not hint:
        return "", ""
    # Strip suffixes like `林川·飞书` or `陈默·Agent`
    base_hint = re.split(r"[·•\-/（(]", hint, maxsplit=1)[0].strip().lower()
    for m in rows(db, "SELECT item_id, slug, title FROM team_directory_cache WHERE org_id=? AND kind='member'", (org_id,)):
        title_l = str(m.get("title") or "").strip().lower()
        slug_l = str(m.get("slug") or "").strip().lower()
        if base_hint and (base_hint == title_l or base_hint == slug_l or (len(base_hint) >= 2 and base_hint in title_l)):
            return str(m["item_id"]), str(m["title"] or "")
    return "", hint


def create_outbound_delegation(
    db,
    *,
    line_id: str,
    title: str,
    brief: str = "",
    criteria: str = "",
    due: str = "",
    target_member_id: str = "",
    target_capability_slug: str = "",
    peer_label_hint: str = "",
    goal_id: str = "",
    goal_node_id: str = "",
    source_task_id: str = "",
    auto_send: bool = False,
) -> dict[str, Any]:
    binding = get_line_team_binding(db, line_id)
    if binding.get("share_scope") != "org_shared" or not binding.get("org_id") or not binding.get("shared_line_id"):
        raise Problem("个人私有工作线严禁发起跨人任务委派，请先将该工作线绑定至组织共享线", 403)
    if binding.get("org_status") != "active":
        raise Problem("该工作线所属组织当前未连接或已停用", 409)

    org_id = str(binding["org_id"])
    shared_line_id = str(binding["shared_line_id"])
    clean_cap = str(target_capability_slug or "").strip()[:64]
    resolved_mem_id, resolved_mem_name = _resolve_local_peer_hint(db, org_id, target_member_id, peer_label_hint)
    if not resolved_mem_id and not clean_cap:
        raise Problem("请先选择要委派的团队成员或职能角色", 400)

    clean_title, _, sec_t = team_sanitizer.sanitize_text(title, limit=160)
    clean_brief, _, sec_b = team_sanitizer.sanitize_text(brief or title, limit=2400)
    clean_criteria, _, sec_c = team_sanitizer.sanitize_text(criteria, limit=800)
    if not clean_title:
        raise Problem("委派任务标题不能为空", 400)

    stamp = now()
    deleg_id = f"dlg_{uid()}"
    # If sensitive secret matched in raw text, force draft_confirm unless already explicitly sanitized & confirmed
    should_send = bool(auto_send) and not (sec_t or sec_b or sec_c)
    status = "queued_outbox" if should_send else "draft_confirm"

    db.execute(
        """INSERT INTO team_delegations(
             id, org_id, direction, local_line_id, shared_line_id, goal_id, goal_node_id,
             local_task_id, source_task_id, peer_member_id, peer_display_name, target_capability_slug,
             title, brief, criteria, due, delivery_summary, reject_reason, status, revision, deadline_at, created_at, updated_at
           ) VALUES(?, ?, 'outbound', ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, 1, 0, ?, ?)""",
        (
            deleg_id,
            org_id,
            line_id,
            shared_line_id,
            str(goal_id or "")[:64],
            str(goal_node_id or "")[:64],
            str(source_task_id or "")[:64],
            resolved_mem_id,
            resolved_mem_name or str(peer_label_hint or "")[:80],
            clean_cap,
            clean_title,
            clean_brief,
            clean_criteria,
            str(due or "")[:32],
            status,
            stamp,
            stamp,
        ),
    )

    if should_send:
        _enqueue_outbox(
            db,
            org_id,
            deleg_id,
            "a2a.delegation.create",
            {
                "delegation_id": deleg_id,
                "shared_line_id": shared_line_id,
                "goal_id": str(goal_id or "")[:64],
                "goal_node_id": str(goal_node_id or "")[:64],
                "target_member_id": resolved_mem_id,
                "target_capability_slug": clean_cap,
                "title": clean_title,
                "brief": clean_brief,
                "criteria": clean_criteria,
                "due": str(due or "")[:32],
            },
        )
    return _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (deleg_id,))))


def confirm_send_delegation(db, delegation_id: str, *, revision: int | None = None) -> dict[str, Any]:
    row = dict(one(db, "SELECT * FROM team_delegations WHERE id=? AND direction='outbound'", (delegation_id,)))
    if revision is not None and int(revision) != int(row["revision"]):
        raise Problem("该委派已在其他终端更新，请刷新后重试", 409)
    if row["status"] != "draft_confirm":
        return _hydrate_delegation_row(row)
    stamp = now()
    db.execute(
        "UPDATE team_delegations SET status='queued_outbox', revision=revision+1, updated_at=? WHERE id=?",
        (stamp, delegation_id),
    )
    _enqueue_outbox(
        db,
        row["org_id"],
        delegation_id,
        "a2a.delegation.create",
        {
            "delegation_id": delegation_id,
            "shared_line_id": row["shared_line_id"],
            "goal_id": row["goal_id"],
            "goal_node_id": row["goal_node_id"],
            "target_member_id": row["peer_member_id"],
            "target_capability_slug": row["target_capability_slug"],
            "title": row["title"],
            "brief": row["brief"],
            "criteria": row["criteria"],
            "due": row["due"],
        },
    )
    return _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (delegation_id,))))


def receive_inbound_delegation(db, org_id: str, envelope: dict[str, Any]) -> dict[str, Any] | None:
    """Persist an inbound delegation in `pending_accept` (NEVER auto-creates local task)."""
    payload = envelope.get("payload") if isinstance(envelope.get("payload"), dict) else {}
    deleg_id = str(payload.get("delegation_id") or "").strip()
    if not deleg_id:
        return None
    existing = db.execute("SELECT * FROM team_delegations WHERE id=?", (deleg_id,)).fetchone()
    if existing:
        return _hydrate_delegation_row(dict(existing))

    shared_line_id = str(payload.get("shared_line_id") or "").strip()
    bound_line = db.execute(
        "SELECT id FROM lines WHERE org_id=? AND shared_line_id=? AND share_scope='org_shared' LIMIT 1",
        (org_id, shared_line_id),
    ).fetchone()
    local_line_id = str(bound_line["id"]) if bound_line else ""
    stamp = now()
    db.execute(
        """INSERT INTO team_delegations(
             id, org_id, direction, local_line_id, shared_line_id, goal_id, goal_node_id,
             local_task_id, source_task_id, peer_member_id, peer_display_name, target_capability_slug,
             title, brief, criteria, due, delivery_summary, reject_reason, status, revision, deadline_at, created_at, updated_at
           ) VALUES(?, ?, 'inbound', ?, ?, ?, ?, '', '', ?, ?, ?, ?, ?, ?, ?, '', '', 'pending_accept', 1, ?, ?, ?)""",
        (
            deleg_id,
            org_id,
            local_line_id,
            shared_line_id,
            str(payload.get("goal_id") or "")[:64],
            str(payload.get("goal_node_id") or "")[:64],
            str(payload.get("from_member_id") or "")[:64],
            str(payload.get("from_member_name") or "同事")[:80],
            str(payload.get("target_capability_slug") or "")[:64],
            str(payload.get("title") or "跨人委派任务")[:160],
            str(payload.get("brief") or "")[:2400],
            str(payload.get("criteria") or "")[:800],
            str(payload.get("due") or "")[:32],
            int(payload.get("deadline_at") or 0),
            stamp,
            stamp,
        ),
    )
    return _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (deleg_id,))))


def accept_inbound_delegation(
    db,
    delegation_id: str,
    *,
    revision: int | None = None,
    local_line_id: str = "",
) -> dict[str, Any]:
    """Human-confirmed acceptance of an inbound delegation -> idempotently creates local task."""
    row = dict(one(db, "SELECT * FROM team_delegations WHERE id=? AND direction='inbound'", (delegation_id,)))
    if revision is not None and int(revision) != int(row["revision"]):
        raise Problem("该委派已在其他终端更新，请刷新后重试", 409)
    if row["status"] in ("accepted", "running", "waiting_review", "completed") and row.get("local_task_id"):
        return _hydrate_delegation_row(row)
    if row["status"] in TERMINAL_DELEGATION_STATUSES:
        raise Problem("该委派已结束，无法接单", 409)

    target_line = str(local_line_id or row.get("local_line_id") or "").strip()
    if not target_line:
        bound = db.execute(
            "SELECT id FROM lines WHERE org_id=? AND shared_line_id=? AND share_scope='org_shared' LIMIT 1",
            (row["org_id"], row["shared_line_id"]),
        ).fetchone()
        target_line = str(bound["id"]) if bound else "personal"
    if not db.execute("SELECT 1 FROM lines WHERE id=?", (target_line,)).fetchone():
        target_line = "personal"

    ext_key = f"deleg:{delegation_id}"
    existing_cand = db.execute(
        "SELECT id FROM candidates WHERE source=? AND external=?",
        (f"团队委派:{row['peer_display_name'] or '同事'}", ext_key),
    ).fetchone()
    if existing_cand:
        local_tid = str(existing_cand["id"])
    else:
        body_parts = [
            f"【来自同事的跨人任务委派】发起人：{row['peer_display_name'] or '同事'}",
            f"【任务要求】\n{row['brief'] or row['title']}",
        ]
        if row.get("criteria"):
            body_parts.append(f"【验收口径】\n{row['criteria']}")
        if row.get("due"):
            body_parts.append(f"【期望截止】{row['due']}")
        local_tid = create_candidate(
            db,
            {
                "line": target_line,
                "title": row["title"][:120],
                "body": "\n\n".join(body_parts),
                "criteria": row["criteria"] or "完成委派交付并给出脱敏摘要",
                "flow": "auto",
                "agent": "auto",
                "reviewer": "auto",
            },
            source=f"团队委派:{row['peer_display_name'] or '同事'}",
            external=ext_key,
        )
        confirm(db, [{"id": local_tid, "version": 1}])

    stamp = now()
    db.execute(
        """UPDATE team_delegations
           SET status='accepted', local_line_id=?, local_task_id=?, revision=revision+1, updated_at=?
           WHERE id=?""",
        (target_line, local_tid, stamp, delegation_id),
    )
    _enqueue_outbox(
        db,
        row["org_id"],
        delegation_id,
        "a2a.delegation.respond",
        {"action": "accept", "via": "veeco"},
    )
    return _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (delegation_id,))))


def reject_inbound_delegation(
    db,
    delegation_id: str,
    *,
    reason: str = "",
    revision: int | None = None,
) -> dict[str, Any]:
    row = dict(one(db, "SELECT * FROM team_delegations WHERE id=? AND direction='inbound'", (delegation_id,)))
    if revision is not None and int(revision) != int(row["revision"]):
        raise Problem("该委派已在其他终端更新，请刷新后重试", 409)
    if row["status"] in TERMINAL_DELEGATION_STATUSES:
        return _hydrate_delegation_row(row)
    clean_reason, _, _ = team_sanitizer.sanitize_text(reason or "暂无法承接该委派，建议改派或沟通", limit=600)
    stamp = now()
    db.execute(
        "UPDATE team_delegations SET status='rejected', reject_reason=?, revision=revision+1, updated_at=? WHERE id=?",
        (clean_reason, stamp, delegation_id),
    )
    _enqueue_outbox(
        db,
        row["org_id"],
        delegation_id,
        "a2a.delegation.respond",
        {"action": "reject", "reason": clean_reason, "via": "veeco"},
    )
    return _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (delegation_id,))))


def deliver_inbound_delegation(
    db,
    delegation_id: str,
    *,
    delivery_summary: str = "",
    revision: int | None = None,
) -> dict[str, Any]:
    row = dict(one(db, "SELECT * FROM team_delegations WHERE id=? AND direction='inbound'", (delegation_id,)))
    if revision is not None and int(revision) != int(row["revision"]):
        raise Problem("该委派已在其他终端更新，请刷新后重试", 409)
    if row["status"] in TERMINAL_DELEGATION_STATUSES:
        return _hydrate_delegation_row(row)
    summary_raw = str(delivery_summary or row.get("delivery_summary") or "").strip()
    if not summary_raw and row.get("local_task_id"):
        deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (row["local_task_id"],)).fetchone()
        if deliv and deliv["body"]:
            summary_raw = str(deliv["body"])[:1200]
    clean_summary, _, _ = team_sanitizer.sanitize_text(summary_raw or "已完成委派任务并提交脱敏交付摘要", limit=1800)
    stamp = now()
    db.execute(
        "UPDATE team_delegations SET status='waiting_review', delivery_summary=?, revision=revision+1, updated_at=? WHERE id=?",
        (clean_summary, stamp, delegation_id),
    )
    _enqueue_outbox(
        db,
        row["org_id"],
        delegation_id,
        "a2a.delegation.respond",
        {"action": "deliver", "delivery_summary": clean_summary, "via": "veeco"},
    )
    return _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (delegation_id,))))


def verify_outbound_delegation(
    db,
    delegation_id: str,
    *,
    decision: str = "complete",
    note: str = "",
    revision: int | None = None,
) -> dict[str, Any]:
    row = dict(one(db, "SELECT * FROM team_delegations WHERE id=? AND direction='outbound'", (delegation_id,)))
    if revision is not None and int(revision) != int(row["revision"]):
        raise Problem("该委派已在其他终端更新，请刷新后重试", 409)
    clean_dec = "revision" if str(decision or "").strip().lower() in ("revision", "reject", "rework") else "complete"
    if row["status"] in TERMINAL_DELEGATION_STATUSES:
        return _hydrate_delegation_row(row)
    stamp = now()
    if clean_dec == "complete":
        summary = str(note or row.get("delivery_summary") or "已验收通过").strip()[:1800]
        db.execute(
            "UPDATE team_delegations SET status='completed', delivery_summary=?, revision=revision+1, updated_at=? WHERE id=?",
            (summary, stamp, delegation_id),
        )
        _enqueue_outbox(
            db,
            row["org_id"],
            delegation_id,
            "a2a.delegation.respond",
            {"action": "complete", "delivery_summary": summary, "via": "veeco"},
        )
    else:
        clean_note, _, _ = team_sanitizer.sanitize_text(note or "请按验收口径补充完善后再提交", limit=600)
        db.execute(
            "UPDATE team_delegations SET status='running', reject_reason=?, revision=revision+1, updated_at=? WHERE id=?",
            (clean_note, stamp, delegation_id),
        )
        _enqueue_outbox(
            db,
            row["org_id"],
            delegation_id,
            "a2a.delegation.respond",
            {"action": "revision", "note": clean_note, "via": "veeco"},
        )
    updated = _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (delegation_id,))))
    if updated.get("goal_id"):
        try:
            from . import goals_plans
            goals_plans.on_goal_delegation_updated(db, updated)
        except Exception:
            pass
    return updated


def cancel_outbound_delegation(db, delegation_id: str, *, reason: str = "", revision: int | None = None) -> dict[str, Any]:
    row = dict(one(db, "SELECT * FROM team_delegations WHERE id=? AND direction='outbound'", (delegation_id,)))
    if revision is not None and int(revision) != int(row["revision"]):
        raise Problem("该委派已在其他终端更新，请刷新后重试", 409)
    if row["status"] in TERMINAL_DELEGATION_STATUSES:
        return _hydrate_delegation_row(row)
    clean_reason = str(reason or "发起方已撤回委派").strip()[:400]
    stamp = now()
    was_sent = row["status"] != "draft_confirm"
    db.execute(
        "UPDATE team_delegations SET status='canceled', reject_reason=?, revision=revision+1, updated_at=? WHERE id=?",
        (clean_reason, stamp, delegation_id),
    )
    if was_sent:
        _enqueue_outbox(
            db,
            row["org_id"],
            delegation_id,
            "a2a.delegation.respond",
            {"action": "cancel", "reason": clean_reason, "via": "veeco"},
        )
    updated = _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (delegation_id,))))
    if updated.get("goal_id"):
        try:
            from . import goals_plans
            goals_plans.on_goal_delegation_updated(db, updated)
        except Exception:
            pass
    return updated


def nudge_outbound_delegation(db, delegation_id: str, *, message: str = "") -> dict[str, Any]:
    row = dict(one(db, "SELECT * FROM team_delegations WHERE id=? AND direction='outbound'", (delegation_id,)))
    if row["status"] in TERMINAL_DELEGATION_STATUSES:
        raise Problem("该委派已结束，无需催办", 409)
    clean_msg, _, _ = team_sanitizer.sanitize_text(message or f"辛苦看下「{row['title']}」的最新进展～", limit=600)
    _enqueue_outbox(
        db,
        row["org_id"],
        delegation_id,
        "a2a.delegation.nudge",
        {"message": clean_msg},
    )
    return _hydrate_delegation_row(row)


def on_delegated_task_finished(db, tid: str) -> None:
    """When a locally accepted inbound delegation task finishes, prepare a sanitized delivery draft."""
    row = db.execute(
        "SELECT * FROM team_delegations WHERE direction='inbound' AND local_task_id=? AND status IN ('accepted','running') LIMIT 1",
        (tid,),
    ).fetchone()
    if not row:
        return
    deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
    raw_excerpt = str(deliv["body"] if deliv else "")[:1200]
    clean_summary, _, _ = team_sanitizer.sanitize_text(raw_excerpt or "本地任务已完成，待确认提交交付摘要", limit=1200)
    stamp = now()
    db.execute(
        "UPDATE team_delegations SET status='running', delivery_summary=?, revision=revision+1, updated_at=? WHERE id=?",
        (clean_summary, stamp, row["id"]),
    )
    _enqueue_outbox(
        db,
        row["org_id"],
        row["id"],
        "a2a.delegation.respond",
        {"action": "progress", "progress": 80, "note": "本地执行已完成，正在整理脱敏交付摘要", "via": "veeco"},
    )


def apply_remote_delegation_event(db, org_id: str, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    deleg_id = str(payload.get("delegation_id") or "").strip()
    if not deleg_id:
        return {"applied": False}
    row = db.execute("SELECT * FROM team_delegations WHERE id=? AND org_id=?", (deleg_id, org_id)).fetchone()
    if not row:
        return {"applied": False}
    cur = dict(row)
    stamp = now()

    if event_type == "a2a.delegation.nudge":
        if cur.get("local_task_id"):
            try:
                event(db, cur["local_task_id"], "material", f"【来自发起方 {payload.get('from_member_name') or '同事'} 的进度提醒】{payload.get('message') or ''}")
            except Exception:
                pass
        return {"applied": True, "delegation": _hydrate_delegation_row(cur)}

    next_status = str(payload.get("status") or cur["status"]).strip().lower()
    delivery_summary = str(payload.get("delivery_summary") or cur.get("delivery_summary") or "")[:2000]
    reject_reason = str(payload.get("reject_reason") or cur.get("reject_reason") or "")[:800]
    db.execute(
        """UPDATE team_delegations
           SET status=?, delivery_summary=?, reject_reason=?, revision=revision+1, updated_at=?
           WHERE id=?""",
        (next_status, delivery_summary, reject_reason, stamp, deleg_id),
    )
    updated = _hydrate_delegation_row(dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (deleg_id,))))
    woke_task = False
    if cur["direction"] == "outbound" and updated.get("goal_id"):
        try:
            from . import goals_plans
            res = goals_plans.on_goal_delegation_updated(
                db,
                updated,
                actor_name=str(payload.get("actor_name") or cur.get("peer_display_name") or "协作方"),
                via=str(payload.get("via") or "veeco"),
                note=str(payload.get("note") or ""),
            )
            woke_task = bool(res and res.get("dispatched_task_id"))
        except Exception:
            pass
    return {"applied": True, "delegation": updated, "woke_task": woke_task}


def list_pending_inbound_delegations(db, *, limit: int = 30) -> list[dict[str, Any]]:
    items = rows(
        db,
        """SELECT d.*, o.name AS org_name
           FROM team_delegations d
           JOIN team_orgs o ON o.org_id = d.org_id
           WHERE d.direction='inbound' AND d.status IN ('pending_accept', 'accepted', 'running')
           ORDER BY CASE d.status WHEN 'pending_accept' THEN 0 ELSE 1 END, d.updated_at DESC
           LIMIT ?""",
        (limit,),
    )
    return [_hydrate_delegation_row(r) for r in items]


def list_outbound_delegations(db, *, limit: int = 40) -> list[dict[str, Any]]:
    items = rows(
        db,
        """SELECT d.*, o.name AS org_name
           FROM team_delegations d
           JOIN team_orgs o ON o.org_id = d.org_id
           WHERE d.direction='outbound'
           ORDER BY d.updated_at DESC
           LIMIT ?""",
        (limit,),
    )
    return [_hydrate_delegation_row(r) for r in items]


def list_pending_inbound(db, *, limit: int = 30) -> list[dict[str, Any]]:
    items = rows(
        db,
        """SELECT i.*, o.name AS org_name
           FROM team_inquiries i
           JOIN team_orgs o ON o.org_id = i.org_id
           WHERE i.direction='inbound' AND i.status IN ('awaiting_peer_owner', 'distilling')
           ORDER BY CASE i.urgency WHEN 'blocking' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, i.created_at DESC
           LIMIT ?""",
        (limit,),
    )
    return [_hydrate_inquiry_row(r) for r in items]


def list_outbound_inquiries(db, *, limit: int = 40) -> list[dict[str, Any]]:
    items = rows(
        db,
        """SELECT i.*, o.name AS org_name
           FROM team_inquiries i
           JOIN team_orgs o ON o.org_id = i.org_id
           WHERE i.direction='outbound'
           ORDER BY i.updated_at DESC
           LIMIT ?""",
        (limit,),
    )
    return [_hydrate_inquiry_row(r) for r in items]


def active_task_inquiries_map(db) -> dict[str, dict[str, Any]]:
    """Return `{task_id: inquiry}` for tasks currently waiting on an outbound peer inquiry."""
    items = rows(
        db,
        """SELECT i.*, o.name AS org_name
           FROM team_inquiries i
           JOIN team_orgs o ON o.org_id = i.org_id
           WHERE i.direction='outbound' AND i.source_task_id != ''
             AND i.status IN ('draft_confirm', 'queued_outbox', 'routed', 'delivered_to_peer', 'awaiting_peer_owner')
           ORDER BY i.updated_at DESC""",
    )
    out: dict[str, dict[str, Any]] = {}
    for r in items:
        tid = str(r.get("source_task_id") or "")
        if tid and tid not in out:
            out[tid] = _hydrate_inquiry_row(r)
    return out


def snapshot_summary(db) -> dict[str, Any]:
    """Compact summary attached to `/api/state` (zero overhead when no orgs joined)."""
    ensure_line_team_columns(db)
    orgs = rows(db, "SELECT org_id, slug, name, hub_url, member_id, user_handle, display_name, role, auto_send_inquiry, status FROM team_orgs WHERE status='active' ORDER BY joined_at ASC")
    if not orgs:
        return {
            "enabled": False,
            "orgs": [],
            "pending_inbound": [],
            "pending_drafts": [],
            "pending_delegations": [],
            "outbound_delegations": [],
            "pending_count": 0,
            "line_bindings": {},
            "directories": {},
        }
    inbound = list_pending_inbound(db, limit=25)
    drafts = [
        _hydrate_inquiry_row(r)
        for r in rows(
            db,
            """SELECT i.*, o.name AS org_name
               FROM team_inquiries i
               JOIN team_orgs o ON o.org_id = i.org_id
               WHERE i.direction='outbound' AND i.status='draft_confirm'
               ORDER BY i.created_at DESC LIMIT 20""",
        )
    ]
    pending_delegations = list_pending_inbound_delegations(db, limit=25)
    outbound_delegations = list_outbound_delegations(db, limit=30)
    directories: dict[str, dict[str, Any]] = {}
    for o in orgs:
        directories[o["org_id"]] = list_directory(db, o["org_id"])
    line_bindings: dict[str, dict[str, Any]] = {}
    for lr in rows(db, "SELECT id, org_id, shared_line_id, share_scope FROM lines WHERE share_scope='org_shared'"):
        line_bindings[lr["id"]] = {
            "org_id": lr["org_id"],
            "shared_line_id": lr["shared_line_id"],
            "share_scope": lr["share_scope"],
        }
    waiting_verify_cnt = sum(1 for d in outbound_delegations if d.get("status") == "waiting_review")
    pending_accept_cnt = sum(1 for d in pending_delegations if d.get("status") == "pending_accept")
    return {
        "enabled": True,
        "orgs": orgs,
        "pending_inbound": inbound,
        "pending_drafts": drafts,
        "pending_delegations": pending_delegations,
        "outbound_delegations": outbound_delegations,
        "pending_count": len(inbound) + len(drafts) + pending_accept_cnt + waiting_verify_cnt,
        "line_bindings": line_bindings,
        "directories": directories,
    }


def overview(db, store_root: Path | None = None) -> dict[str, Any]:
    """Full Team workspace view data for `GET /api/team/overview`."""
    ensure_line_team_columns(db)
    orgs = rows(db, "SELECT * FROM team_orgs ORDER BY joined_at ASC")
    directories: dict[str, dict[str, Any]] = {}
    for org in orgs:
        directories[org["org_id"]] = list_directory(db, org["org_id"])
    line_rows = rows(
        db,
        "SELECT id, name, COALESCE(org_id,'') AS org_id, COALESCE(shared_line_id,'') AS shared_line_id, COALESCE(share_scope,'personal') AS share_scope FROM lines ORDER BY id='personal' DESC, name ASC",
    )
    node_id = ""
    if store_root is not None:
        try:
            node_id = str(ensure_team_node_identity(store_root).get("node_id") or "")
        except Exception:
            node_id = ""
    outbox_pending = db.execute("SELECT count(*) FROM team_outbox WHERE state IN ('pending', 'failed')").fetchone()[0]
    return {
        "node_id": node_id,
        "orgs": orgs,
        "directories": directories,
        "lines": line_rows,
        "inbound_pending": list_pending_inbound(db, limit=40),
        "inbound_recent": [
            _hydrate_inquiry_row(r)
            for r in rows(
                db,
                """SELECT i.*, o.name AS org_name
                   FROM team_inquiries i JOIN team_orgs o ON o.org_id=i.org_id
                   WHERE i.direction='inbound' AND i.status NOT IN ('awaiting_peer_owner','distilling')
                   ORDER BY i.updated_at DESC LIMIT 20""",
            )
        ],
        "outbound": list_outbound_inquiries(db, limit=40),
        "inbound_delegations": list_pending_inbound_delegations(db, limit=40),
        "outbound_delegations": list_outbound_delegations(db, limit=40),
        "outbox_pending": int(outbox_pending or 0),
    }
