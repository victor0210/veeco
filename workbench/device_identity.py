"""Persistent per-installation Veeco device identity & dual-format scoped pair-code helpers (`M2`)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import socket
import sys
import threading
import time
from typing import Any

from .store import Problem, digest, meta_prefix_rows, now, one

_IDENTITY_LOCK = threading.Lock()
_IDENTITY_CACHE: dict[str, dict[str, Any]] = {}

VALID_ACCESS_SCOPES = frozenset({"full", "lines"})


def _default_display_name() -> str:
    raw = socket.gethostname().removesuffix(".local").strip()
    return (raw[:64] if raw else "Veeco Mac")


def get_device_identity(store_root: Path | str | None) -> dict[str, Any]:
    """Load or atomically create `<store_root>/device-identity.json` (`0o600`)."""
    root = Path(store_root) if store_root else (Path(__file__).resolve().parent.parent / ".runtime")
    key = str(root.resolve())
    with _IDENTITY_LOCK:
        cached = _IDENTITY_CACHE.get(key)
        if cached is not None:
            return dict(cached)
        root.mkdir(parents=True, exist_ok=True)
        id_file = root / "device-identity.json"
        loaded: dict[str, Any] = {}
        if id_file.is_file():
            try:
                parsed = json.loads(id_file.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    loaded = parsed
            except (OSError, ValueError, TypeError):
                loaded = {}
        dev_id = str(loaded.get("device_id") or "").strip()
        if not dev_id or len(dev_id) < 12:
            dev_id = f"dev_{secrets.token_hex(10)}"
        disp = str(loaded.get("display_name") or "").strip()[:64] or _default_display_name()
        plat = str(loaded.get("platform") or sys.platform).strip()[:24] or sys.platform
        created = int(loaded.get("created_at") or int(time.time()))
        ident = {
            "device_id": dev_id,
            "display_name": disp,
            "platform": plat,
            "created_at": created,
        }
        if loaded != ident or not id_file.is_file():
            try:
                tmp = root / f".device-identity.{os.getpid()}.tmp"
                fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as fp:
                    json.dump(ident, fp, ensure_ascii=False, indent=2)
                os.replace(str(tmp), str(id_file))
            except OSError:
                pass
        _IDENTITY_CACHE[key] = ident
        return dict(ident)


def set_device_display_name(store_root: Path | str | None, display_name: str) -> dict[str, Any]:
    clean = str(display_name or "").strip()[:64]
    if not clean:
        raise Problem("请填写设备显示名称（1–64 字）")
    root = Path(store_root) if store_root else (Path(__file__).resolve().parent.parent / ".runtime")
    key = str(root.resolve())
    cur = get_device_identity(root)
    updated = {**cur, "display_name": clean}
    with _IDENTITY_LOCK:
        id_file = root / "device-identity.json"
        tmp = root / f".device-identity.{os.getpid()}.tmp"
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(updated, fp, ensure_ascii=False, indent=2)
        os.replace(str(tmp), str(id_file))
        _IDENTITY_CACHE[key] = updated
    return dict(updated)


# ── Dual-Format Scoped Pair-Code Helpers (`P2-1`) ────────────────────────────

def parse_pair_record(raw_value: Any) -> dict[str, Any] | None:
    """Parse either legacy integer string expiry or v0.5.0 JSON scoped pair payload."""
    s = str(raw_value if raw_value is not None else "").strip()
    if not s:
        return None
    if s.isdigit():
        return {
            "expires_at": int(s),
            "access_scope": "full",
            "allowed_lines": [],
            "allow_reciprocal": True,
            "allow_host_exec": True,
            "label": "",
        }
    if s.startswith("{"):
        try:
            obj = json.loads(s)
        except (ValueError, TypeError):
            return None
        if not isinstance(obj, dict):
            return None
        try:
            exp = int(obj.get("expires_at") or 0)
        except (TypeError, ValueError):
            return None
        scope = str(obj.get("access_scope") or "full").strip().lower()
        if scope not in VALID_ACCESS_SCOPES:
            scope = "full"
        lines_in = obj.get("allowed_lines") if isinstance(obj.get("allowed_lines"), list) else []
        clean_lines = [str(x).strip() for x in lines_in if str(x or "").strip()]
        return {
            "expires_at": exp,
            "access_scope": scope,
            "allowed_lines": clean_lines if scope == "lines" else [],
            "allow_reciprocal": bool(obj.get("allow_reciprocal", scope == "full")) and (scope == "full"),
            "allow_host_exec": bool(obj.get("allow_host_exec", scope == "full")),
            "label": str(obj.get("label") or "").strip()[:64],
        }
    return None


def cleanup_expired_pair_codes(db, now_ts: int | None = None) -> int:
    cur = int(now_ts if now_ts is not None else now())
    expired_keys: list[str] = []
    for row in meta_prefix_rows(db, "pair:"):
        rec = parse_pair_record(row["value"])
        if rec is None or rec["expires_at"] <= cur:
            expired_keys.append(str(row["key"]))
    for k in expired_keys:
        db.execute("DELETE FROM meta WHERE key=?", (k,))
    return len(expired_keys)


def count_active_pair_codes(db, now_ts: int | None = None) -> int:
    cur = int(now_ts if now_ts is not None else now())
    cnt = 0
    for row in meta_prefix_rows(db, "pair:"):
        rec = parse_pair_record(row["value"])
        if rec is not None and rec["expires_at"] > cur:
            cnt += 1
    return cnt


def issue_scoped_pair_code(
    db,
    *,
    lifetime: int = 900,
    access_scope: str = "full",
    allowed_lines: list[str] | None = None,
    allow_reciprocal: bool = True,
    allow_host_exec: bool | None = None,
    label: str = "",
    code: str = "",
) -> dict[str, Any]:
    """Issue a 1-time pair code supporting `full` (own devices) or `lines` (colleague project-line collaboration)."""
    cleanup_expired_pair_codes(db)
    scope = str(access_scope or "full").strip().lower()
    if scope not in VALID_ACCESS_SCOPES:
        raise Problem("不支持的配对权限范围（仅支持 full / lines）")
    clean_lines: list[str] = []
    if scope == "lines":
        seen: set[str] = set()
        for raw_lid in (allowed_lines or []):
            lid = str(raw_lid or "").strip()
            if not lid or lid in seen:
                continue
            if lid == "personal":
                raise Problem("同事指定工作线授权不可包含『个人工作』私有线，请仅勾选项目工作线")
            one(db, "SELECT id FROM lines WHERE id=?", (lid,))
            seen.add(lid)
            clean_lines.append(lid)
        if not clean_lines:
            raise Problem("同事指定工作线配对请至少勾选 1 条非个人私有工作线")
        eff_reciprocal = False
        eff_host_exec = bool(allow_host_exec) if allow_host_exec is not None else False
    else:
        eff_reciprocal = bool(allow_reciprocal)
        eff_host_exec = True if allow_host_exec is None else bool(allow_host_exec)

    raw_code = str(code or "").strip() or secrets.token_urlsafe(18)
    exp = now() + max(60, min(int(lifetime or 900), 86400))
    rec = {
        "expires_at": exp,
        "access_scope": scope,
        "allowed_lines": clean_lines,
        "allow_reciprocal": eff_reciprocal,
        "allow_host_exec": eff_host_exec,
        "label": str(label or "").strip()[:64],
    }
    if scope == "full" and eff_reciprocal and eff_host_exec and not rec["label"]:
        # Store legacy integer string for default full-scope codes so older branches remain 100% compatible!
        stored_val = str(exp)
    else:
        stored_val = json.dumps(rec, ensure_ascii=False)
    new_key = "pair:" + digest(raw_code)
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (new_key, stored_val))
    # Cap active unexpired codes with the exact same scope/config to prevent unbounded buildup on repeated refreshes.
    sig = (scope, tuple(sorted(clean_lines)), eff_reciprocal, eff_host_exec, rec["label"])
    cur_ts = now()
    same_sig: list[tuple[int, int, str]] = []
    for row in meta_prefix_rows(db, "pair:"):
        rk = str(row["key"])
        parsed = parse_pair_record(row["value"])
        if parsed is None or parsed["expires_at"] <= cur_ts:
            continue
        r_sig = (
            parsed["access_scope"],
            tuple(sorted(parsed["allowed_lines"])),
            bool(parsed["allow_reciprocal"]),
            bool(parsed["allow_host_exec"]),
            str(parsed["label"] or ""),
        )
        if r_sig == sig:
            same_sig.append((1 if rk == new_key else 0, int(parsed["expires_at"]), rk))
    if len(same_sig) > 3:
        same_sig.sort(reverse=True)
        for _, _, drop_key in same_sig[3:]:
            db.execute("DELETE FROM meta WHERE key=?", (drop_key,))
    return {"code": raw_code, **rec}


def consume_scoped_pair_code(db, code: str) -> dict[str, Any]:
    clean_code = str(code or "").strip()
    if not clean_code:
        raise Problem("请输入配对码")
    key = "pair:" + digest(clean_code)
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if not row:
        raise Problem("配对码已失效", 403)
    db.execute("DELETE FROM meta WHERE key=?", (key,))
    rec = parse_pair_record(row[0])
    if rec is None or rec["expires_at"] <= now():
        raise Problem("配对码已失效", 403)
    return rec
