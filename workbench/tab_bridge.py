"""Single-tab opt-in Chrome extension bridge (keeps isolated Chrome pool as default)."""
from __future__ import annotations

import hashlib
import json
import secrets
from urllib.parse import urlsplit

from .store import Problem, event, now, one, pack, uid

TAB_GRANTS_META_KEY = "tab_grants:v1"
DEFAULT_GRANT_TTL = 3600
MAX_ACTIVE_GRANTS = 12


def _hash_token(token: str) -> str:
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def _normalize_origin(raw_url: str) -> str:
    s = str(raw_url or "").strip()
    if not s:
        return ""
    u = urlsplit(s)
    if u.scheme not in ("http", "https") or not u.netloc:
        return ""
    return f"{u.scheme.lower()}://{u.netloc.lower()}"


def _load_raw_grants(db) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (TAB_GRANTS_META_KEY,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        data = json.loads(row["value"])
        if isinstance(data, list):
            return [g for g in data if isinstance(g, dict) and g.get("grant_id")]
    except (ValueError, TypeError):
        pass
    return []


def _save_raw_grants(db, grants: list[dict]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (TAB_GRANTS_META_KEY, pack(grants[:40])),
    )


def _public_grant(g: dict) -> dict:
    stamp = now()
    expired = bool(g.get("expires_at") and int(g["expires_at"]) <= stamp)
    return {
        "grant_id": g["grant_id"],
        "line_id": g.get("line_id") or "personal",
        "task_id": g.get("task_id") or "",
        "tab_id": str(g.get("tab_id") or ""),
        "origin": g.get("origin") or "",
        "title": g.get("title") or "",
        "url": g.get("url") or "",
        "active": bool(g.get("active")) and not expired,
        "expired": expired,
        "created": int(g.get("created") or 0),
        "expires_at": int(g.get("expires_at") or 0),
        "last_snapshot": g.get("last_snapshot"),
    }


def list_grants(db, *, line: str | None = None, include_revoked: bool = False) -> list[dict]:
    grants = _load_raw_grants(db)
    out = []
    for g in grants:
        pub = _public_grant(g)
        if line and pub["line_id"] != line:
            continue
        if not include_revoked and not pub["active"]:
            continue
        out.append(pub)
    return out


def create_grant(
    db,
    *,
    line_id: str,
    task_id: str = "",
    tab_id: str,
    url: str,
    title: str = "",
    ttl_seconds: int = DEFAULT_GRANT_TTL,
) -> dict:
    clean_line = str(line_id or "").strip() or "personal"
    one(db, "SELECT id FROM lines WHERE id=?", (clean_line,))
    clean_task = str(task_id or "").strip()
    if clean_task:
        t_row = one(db, "SELECT id, line FROM tasks WHERE id=?", (clean_task,))
        if t_row["line"] != clean_line:
            raise Problem("单标签页授权必须与任务同属一条组织线", 403)
    clean_tab = str(tab_id or "").strip()
    if not clean_tab:
        raise Problem("缺少 Chrome 标签页 ID")
    origin = _normalize_origin(url)
    if not origin:
        raise Problem("仅支持授权 http:// 或 https:// 网页标签")

    stamp = now()
    ttl = max(60, min(int(ttl_seconds or DEFAULT_GRANT_TTL), 86400))
    token = secrets.token_urlsafe(24)
    grant_id = uid()

    grants = [g for g in _load_raw_grants(db) if bool(g.get("active")) and int(g.get("expires_at") or 0) > stamp]
    if len(grants) >= MAX_ACTIVE_GRANTS:
        grants = grants[-(MAX_ACTIVE_GRANTS - 1):]

    rec = {
        "grant_id": grant_id,
        "line_id": clean_line,
        "task_id": clean_task,
        "tab_id": clean_tab,
        "origin": origin,
        "url": str(url or "")[:1000],
        "title": str(title or origin)[:200],
        "token_hash": _hash_token(token),
        "created": stamp,
        "expires_at": stamp + ttl,
        "active": True,
        "last_snapshot": None,
    }
    grants.append(rec)
    _save_raw_grants(db, grants)
    if clean_task:
        event(db, clean_task, "tab_grant", f"已单标签页显式授权：{origin} (tab {clean_tab})")
    return {**_public_grant(rec), "token": token}


def revoke_grant(db, grant_id: str) -> dict:
    clean_id = str(grant_id or "").strip()
    grants = _load_raw_grants(db)
    target = None
    for g in grants:
        if g.get("grant_id") == clean_id:
            g["active"] = False
            g["expires_at"] = min(int(g.get("expires_at") or now()), now())
            target = g
            break
    if not target:
        raise Problem("授权记录不存在", 404)
    _save_raw_grants(db, grants)
    if target.get("task_id"):
        event(db, target["task_id"], "tab_revoke", f"已收回单标签页授权：{target.get('origin') or clean_id}")
    return _public_grant(target)


def revoke_task_grants(db, task_id: str) -> int:
    clean_tid = str(task_id or "").strip()
    if not clean_tid:
        return 0
    grants = _load_raw_grants(db)
    changed = 0
    stamp = now()
    for g in grants:
        if g.get("task_id") == clean_tid and g.get("active"):
            g["active"] = False
            g["expires_at"] = min(int(g.get("expires_at") or stamp), stamp)
            changed += 1
    if changed:
        _save_raw_grants(db, grants)
    return changed


def push_tab_snapshot(db, grant_id: str, token: str, payload: dict) -> dict:
    clean_id = str(grant_id or "").strip()
    if not clean_id or not token:
        raise Problem("缺少授权 ID 或令牌", 401)
    grants = _load_raw_grants(db)
    target = next((g for g in grants if g.get("grant_id") == clean_id), None)
    if not target:
        raise Problem("授权不存在", 404)
    stamp = now()
    if not target.get("active") or int(target.get("expires_at") or 0) <= stamp:
        raise Problem("单标签页授权已撤销或过期", 403)
    if not secrets.compare_digest(str(target.get("token_hash") or ""), _hash_token(token)):
        raise Problem("授权令牌无效", 403)

    req_tab = str(payload.get("tab_id") or "").strip()
    req_origin = _normalize_origin(str(payload.get("url") or payload.get("origin") or ""))
    if req_tab != str(target.get("tab_id") or ""):
        raise Problem("拒绝跨标签页上报：tab_id 不匹配", 403)
    if not req_origin or req_origin != str(target.get("origin") or ""):
        raise Problem("拒绝跨源上报：origin 不匹配", 403)

    snap = {
        "captured_at": stamp,
        "url": str(payload.get("url") or target.get("url") or "")[:1000],
        "title": str(payload.get("title") or target.get("title") or "")[:200],
        "text_excerpt": str(payload.get("text_excerpt") or "")[:4000],
        "console_errors": [str(e)[:240] for e in (payload.get("console_errors") or [])[:12]],
        "framework_hint": str(payload.get("framework_hint") or "")[:120],
        "dom_nodes": max(0, int(payload.get("dom_nodes") or 0)),
    }
    target["last_snapshot"] = snap
    _save_raw_grants(db, grants)
    return _public_grant(target)
