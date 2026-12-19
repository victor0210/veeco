"""Optional self-hosted encrypted relay & mobile push dispatch (zero sensitive payloads)."""
from __future__ import annotations

import ipaddress
import json
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from .store import Problem, now

_COALESCE_LOCK = threading.Lock()
_COALESCE_BUCKETS: dict[str, dict] = {}
DEFAULT_COALESCE_WINDOW_SEC = 6.0
_COALESCABLE_EVENTS = frozenset({"blocked", "takeover", "agent_question", "peer_inquiry"})


def enqueue_coalesced_push(
    cfg: dict,
    *,
    event_kind: str,
    title: str,
    task_id: str = "",
    line_id: str = "",
    window_sec: float = DEFAULT_COALESCE_WINDOW_SEC,
    post_fn=None,
) -> dict:
    """Coalesce burst approval/waiting notifications within window_sec into one summary push."""
    if not cfg.get("enabled") or not cfg.get("push_webhook_url"):
        return {"sent": False, "reason": "disabled"}
    if event_kind not in (cfg.get("push_events") or []):
        return {"sent": False, "reason": "filtered"}
    if event_kind not in _COALESCABLE_EVENTS or window_sec <= 0:
        return dispatch_push_with_config(
            cfg, event_kind=event_kind, title=title, task_id=task_id, line_id=line_id, post_fn=post_fn
        )
    bucket_key = f"{cfg.get('push_webhook_url')}|{line_id or 'all'}"
    item = {"event": event_kind, "title": str(title or "")[:80], "task_id": str(task_id or "")[:40]}
    with _COALESCE_LOCK:
        bucket = _COALESCE_BUCKETS.get(bucket_key)
        if bucket is None:
            bucket = {"items": [], "cfg": dict(cfg), "line_id": line_id, "post_fn": post_fn, "timer": None}
            _COALESCE_BUCKETS[bucket_key] = bucket
        bucket["items"].append(item)
        count = len(bucket["items"])
        if bucket["timer"] is None:
            t = threading.Timer(float(window_sec), _flush_coalesced_bucket, args=(bucket_key,))
            t.daemon = True
            bucket["timer"] = t
            t.start()
    return {"sent": False, "queued": True, "coalesced_count": count}


def _flush_coalesced_bucket(bucket_key: str) -> dict | None:
    with _COALESCE_LOCK:
        bucket = _COALESCE_BUCKETS.pop(bucket_key, None)
    if not bucket or not bucket.get("items"):
        return None
    items = bucket["items"]
    cfg = bucket["cfg"]
    line_id = bucket["line_id"]
    post_fn = bucket["post_fn"]
    if len(items) == 1:
        it = items[0]
        return dispatch_push_with_config(
            cfg,
            event_kind=it["event"],
            title=it["title"],
            task_id=it["task_id"],
            line_id=line_id,
            post_fn=post_fn,
        )
    summary_title = f"{len(items)} 项任务待你拍板：{items[0]['title'][:40]}"
    return dispatch_push_with_config(
        cfg,
        event_kind="blocked",
        title=summary_title,
        task_id=items[0]["task_id"],
        line_id=line_id,
        post_fn=post_fn,
    )


def flush_all_coalesced_pushes() -> list[dict]:
    """Flush all pending coalesced push buckets immediately (for tests and graceful shutdown)."""
    with _COALESCE_LOCK:
        keys = list(_COALESCE_BUCKETS.keys())
        for k in keys:
            t = _COALESCE_BUCKETS[k].get("timer")
            if t is not None:
                t.cancel()
    out = []
    for k in keys:
        r = _flush_coalesced_bucket(k)
        if r is not None:
            out.append(r)
    return out

RELAY_META_KEY = "remote_relay:v1"

DEFAULT_RELAY_CONFIG = {
    "enabled": False,
    "tailscale_preferred": True,
    "relay_url": "",
    "device_label": "Veeco Mobile",
    "push_webhook_url": "",
    "push_events": ["blocked", "done", "takeover", "app_update"],
    "updated": 0,
}


def _validate_endpoint_url(raw_url: str, *, allow_empty: bool = True) -> str:
    s = str(raw_url or "").strip()
    if not s:
        if allow_empty:
            return ""
        raise Problem("地址不能为空")
    u = urlsplit(s)
    host = (u.hostname or "").strip().lower()
    if not host:
        raise Problem("无效 URL 地址")
    is_loopback = host in ("127.0.0.1", "localhost", "::1")
    if u.scheme == "http" and not is_loopback:
        raise Problem("非本机回环地址必须使用 https:// 加密传输")
    if u.scheme not in ("http", "https"):
        raise Problem("仅支持 https://（或本机 http://）协议")
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_link_local or ip_obj.is_multicast:
            raise Problem("禁止连接链路本地或组播保留地址（SSRF 防护）")
    except ValueError:
        if host.endswith(".internal") or host == "metadata.google.internal":
            raise Problem("禁止连接云元数据内部域名（SSRF 防护）")
    return s[:400]


def get_relay_config(db) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (RELAY_META_KEY,)).fetchone()
    cfg = dict(DEFAULT_RELAY_CONFIG)
    if row and row["value"]:
        try:
            loaded = json.loads(row["value"])
            if isinstance(loaded, dict):
                cfg.update({k: loaded[k] for k in DEFAULT_RELAY_CONFIG if k in loaded})
        except (ValueError, TypeError):
            pass
    return cfg


def save_relay_config(db, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise Problem("配置格式无效")
    cur = get_relay_config(db)
    relay_url = _validate_endpoint_url(payload.get("relay_url", cur["relay_url"]))
    push_url = _validate_endpoint_url(payload.get("push_webhook_url", cur["push_webhook_url"]))
    events_raw = payload.get("push_events", cur["push_events"])
    allowed_events = {"blocked", "done", "takeover", "agent_question", "peer_inquiry", "app_update"}
    clean_events = [str(e) for e in (events_raw if isinstance(events_raw, list) else []) if str(e) in allowed_events]
    next_cfg = {
        "enabled": bool(payload.get("enabled", cur["enabled"])),
        "tailscale_preferred": bool(payload.get("tailscale_preferred", cur["tailscale_preferred"])),
        "relay_url": relay_url,
        "device_label": str(payload.get("device_label", cur["device_label"]) or "Veeco Mobile").strip()[:60],
        "push_webhook_url": push_url,
        "push_events": clean_events or ["blocked", "done", "takeover", "app_update"],
        "updated": now(),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (RELAY_META_KEY, json.dumps(next_cfg, ensure_ascii=False)),
    )
    return next_cfg


def dispatch_push_with_config(
    cfg: dict,
    *,
    event_kind: str,
    title: str,
    task_id: str = "",
    line_id: str = "",
    post_fn=None,
) -> dict:
    """Send compact, non-sensitive push notification outside any SQLite transaction."""
    if not cfg.get("enabled") or not cfg.get("push_webhook_url"):
        return {"sent": False, "reason": "disabled"}
    if event_kind not in (cfg.get("push_events") or []):
        return {"sent": False, "reason": "filtered"}

    body = {
        "app": "Veeco",
        "event": str(event_kind),
        "task_id": str(task_id or "")[:40],
        "line": str(line_id or "")[:40],
        "title": str(title or "需要你关注")[:80],
        "device": cfg.get("device_label") or "Veeco Mobile",
        "ts": now(),
    }
    url = cfg["push_webhook_url"]
    if post_fn is not None:
        return post_fn(url, body)

    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            return {"sent": 200 <= resp.status < 300, "status": resp.status}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Problem(f"移动推送投递失败：{type(exc).__name__}", 502) from None


def dispatch_push(
    db,
    *,
    event_kind: str,
    title: str,
    task_id: str = "",
    line_id: str = "",
    post_fn=None,
) -> dict:
    cfg = get_relay_config(db)
    return dispatch_push_with_config(
        cfg,
        event_kind=event_kind,
        title=title,
        task_id=task_id,
        line_id=line_id,
        post_fn=post_fn,
    )
