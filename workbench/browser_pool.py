"""Per-agent persistent Chrome CDP browser pool + real-time CDP Screencast takeover."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import websocket as _ws_mod
except ImportError:  # pragma: no cover - optional only in stripped envs
    _ws_mod = None

VIEWPORT_W = 1280
VIEWPORT_H = 820

DEFAULT_SLOTS = {
    "antigravity": {"port": 9301, "label": "Antigravity 专属浏览器"},
    "codex": {"port": 9302, "label": "Codex 专属浏览器"},
    "deepseek": {"port": 9303, "label": "DeepSeek 专属浏览器"},
    "shared": {"port": 9304, "label": "Veeco 共享真浏览器"},
    "claude": {"port": 9300, "label": "Claude Code 专属浏览器"},
}

SHARED_PRIMARY_SLOT = "shared"
TAB_GROUP_COLORS = ("blue", "green", "amber", "purple", "rose", "cyan", "slate")
DEFAULT_GROUP_COLORS = {
    "antigravity": "blue",
    "agy": "blue",
    "codex": "green",
    "claude": "purple",
    "deepseek": "cyan",
    "user": "slate",
    "shared": "amber",
    "personal": "blue",
}
_PARK_LEFT = -32000
_PARK_TOP = -32000
_GROUPS_LOCK = threading.RLock()

CUSTOM_PORT_RANGE = range(9305, 9350)
SLOT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_BROWSER_PORT_OFFSET = 5000


def _browser_port_offset() -> int:
    raw = (os.environ.get("APLIOT_BROWSER_PORT_OFFSET") or "").strip()
    if not raw:
        return 0
    try:
        val = int(raw)
    except ValueError:
        return 0
    return val if 0 <= val <= MAX_BROWSER_PORT_OFFSET else 0


class LeaseConflictError(RuntimeError):
    """Raised when another active owner holds a valid lease on the target tab."""

    def __init__(self, message: str, *, holder: str = "", generation: int = 0, expires_at: float = 0.0):
        super().__init__(message)
        self.holder = holder
        self.generation = int(generation or 0)
        self.expires_at = float(expires_at or 0.0)


def default_bg_mode() -> str:
    """Preferred background Chrome mode for external slots: pure headless by default to avoid macOS window flash / focus steal."""
    override = (os.getenv("APLIOT_BROWSER_BG_MODE") or "").strip().lower()
    if override in ("headed_bg", "headless", "visible"):
        return override
    return "headless"


def _normalize_mode(raw: str | None) -> str:
    m = str(raw or "").strip().lower()
    if m == "visible":
        return "visible"
    if m in ("headed_bg", "headed", "background", "bg"):
        return "headed_bg"
    if m == "auto":
        return default_bg_mode()
    return "headless"


def _groups_file_for(slot_name: str, *, root: Path | None = None) -> Path:
    spec = slot_spec(slot_name, create_custom=True, root=root)
    return Path(spec["state_file"]).with_suffix(".groups.json")


def _load_groups_data(path: Path) -> dict:
    if not path.is_file():
        return {"groups": {}, "tab_group": {}, "leases": {}}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {"groups": {}, "tab_group": {}, "leases": {}}
        return {
            "groups": raw.get("groups") if isinstance(raw.get("groups"), dict) else {},
            "tab_group": raw.get("tab_group") if isinstance(raw.get("tab_group"), dict) else {},
            "leases": raw.get("leases") if isinstance(raw.get("leases"), dict) else {},
        }
    except (OSError, ValueError):
        return {"groups": {}, "tab_group": {}, "leases": {}}


def _save_groups_data(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".groups.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _infer_line_from_group(group_name: str, explicit_line: str = "") -> str:
    exp = str(explicit_line or "").strip()
    if exp:
        return exp
    raw = str(group_name or "").strip()
    if ":" in raw:
        prefix, suffix = raw.split(":", 1)
        pref = prefix.strip().lower()
        suf = suffix.strip()
        if suf:
            if suf.lower() == "personal":
                return "personal"
            if pref in ("line", "project"):
                return suf
            if re.fullmatch(r"[0-9a-f]{12,32}", suf, flags=re.IGNORECASE):
                return suf
    return ""


def _slug_group_id(name: str) -> str:
    raw = str(name or "").strip().lower()
    slug = re.sub(r"[^a-z0-9_-]+", "_", raw).strip("_-")
    if not slug:
        # Preserve stable hash for non-ASCII names (e.g. Chinese org-line titles)
        import hashlib
        slug = "g_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]
    return f"grp_{slug[:28]}" if not slug.startswith("grp_") else slug[:32]


def _pick_group_color(name: str, agent: str = "", explicit: str = "") -> str:
    exp = str(explicit or "").strip().lower()
    if exp in TAB_GROUP_COLORS:
        return exp
    for key in (agent, name):
        k = str(key or "").strip().lower()
        if k in DEFAULT_GROUP_COLORS:
            return DEFAULT_GROUP_COLORS[k]
    idx = sum(ord(ch) for ch in (str(name or agent or "g"))) % len(TAB_GROUP_COLORS)
    return TAB_GROUP_COLORS[idx]


def _prune_groups_for_live_tabs(data: dict, live_tab_ids: set[str] | None, *, now_ts: float | None = None) -> bool:
    changed = False
    ts = time.time() if now_ts is None else now_ts
    tab_group = data["tab_group"]
    leases = data["leases"]
    if live_tab_ids is not None:
        for tid in list(tab_group.keys()):
            if tid not in live_tab_ids:
                tab_group.pop(tid, None)
                changed = True
        for tid in list(leases.keys()):
            if tid not in live_tab_ids:
                leases.pop(tid, None)
                changed = True
    for tid, lrec in list(leases.items()):
        if not isinstance(lrec, dict):
            leases.pop(tid, None)
            changed = True
            continue
        state = str(lrec.get("state") or "active")
        exp = float(lrec.get("expires_at") or 0)
        if state == "active" and exp > 0 and exp < ts:
            lrec["state"] = "expired"
            changed = True
    return changed


def list_tab_groups(slot_name: str, *, live_tabs: list[dict] | None = None, root: Path | None = None) -> dict:
    """Return tab groups, tab->group mapping, and active/paused leases for *slot_name*."""
    gpath = _groups_file_for(slot_name, root=root)
    live_ids = {str(t.get("id") or "") for t in live_tabs if t.get("id")} if live_tabs is not None else None
    now_ts = time.time()
    with _GROUPS_LOCK:
        data = _load_groups_data(gpath)
        if _prune_groups_for_live_tabs(data, live_ids, now_ts=now_ts):
            _save_groups_data(gpath, data)
        groups_out = []
        tab_group = dict(data["tab_group"])
        leases_out = {}
        for tid, lrec in data["leases"].items():
            if not isinstance(lrec, dict):
                continue
            st = str(lrec.get("state") or "active")
            exp = float(lrec.get("expires_at") or 0)
            active = st == "active" and (exp <= 0 or exp >= now_ts)
            leases_out[tid] = {
                **lrec,
                "active": active,
                "remaining_sec": max(0, int(round(exp - now_ts))) if exp > 0 else 0,
            }
        for gid, gmeta in data["groups"].items():
            if not isinstance(gmeta, dict):
                continue
            member_ids = [tid for tid, g in tab_group.items() if g == gid]
            groups_out.append({
                "group_id": gid,
                "name": str(gmeta.get("name") or gid),
                "color": str(gmeta.get("color") or "blue"),
                "agent": str(gmeta.get("agent") or ""),
                "line": str(gmeta.get("line") or ""),
                "tab_ids": member_ids,
                "tab_count": len(member_ids),
                "updated_at": int(gmeta.get("updated_at") or 0),
            })
        groups_out.sort(key=lambda x: (-x["tab_count"], -x["updated_at"], x["name"]))
        return {"groups": groups_out, "tab_group": tab_group, "leases": leases_out}


def assign_tab_group(
    slot_name: str,
    target_id: str,
    group_name: str,
    *,
    color: str = "",
    agent: str = "",
    line: str = "",
    root: Path | None = None,
) -> dict:
    """Create or update a named tab group and bind *target_id* into it."""
    tid = str(target_id or "").strip()
    clean_name = str(group_name or "").strip()[:64] or (str(agent or "shared").strip()[:64])
    gid = _slug_group_id(clean_name)
    resolved_line = _infer_line_from_group(clean_name, line)
    gpath = _groups_file_for(slot_name, root=root)
    now_i = int(time.time())
    with _GROUPS_LOCK:
        data = _load_groups_data(gpath)
        existing = data["groups"].get(gid) if isinstance(data["groups"].get(gid), dict) else {}
        resolved_color = _pick_group_color(clean_name, agent=agent, explicit=color or existing.get("color", ""))
        group_rec = {
            "group_id": gid,
            "name": clean_name,
            "color": resolved_color,
            "agent": str(agent or existing.get("agent") or ""),
            "line": str(resolved_line or existing.get("line") or ""),
            "created_at": int(existing.get("created_at") or now_i),
            "updated_at": now_i,
        }
        data["groups"][gid] = group_rec
        if tid:
            data["tab_group"][tid] = gid
        _save_groups_data(gpath, data)
    return group_rec


def acquire_tab_lease(
    slot_name: str,
    target_id: str,
    owner: str,
    *,
    ttl: float = 90.0,
    group_id: str = "",
    force: bool = False,
    root: Path | None = None,
) -> dict:
    """OneDay-style tab lease with monotonic generation + TTL to prevent stale-owner clobbering."""
    tid = str(target_id or "").strip()
    own = str(owner or "").strip()[:96]
    if not tid or not own:
        raise ValueError("acquire_tab_lease 需要 target_id 与 owner")
    gpath = _groups_file_for(slot_name, root=root)
    now_ts = time.time()
    ttl_clamped = max(10.0, min(1800.0, float(ttl or 90.0)))
    with _GROUPS_LOCK:
        data = _load_groups_data(gpath)
        prev = data["leases"].get(tid) if isinstance(data["leases"].get(tid), dict) else None
        prev_gen = int((prev or {}).get("generation") or 0)
        if prev and not force:
            prev_state = str(prev.get("state") or "active")
            prev_exp = float(prev.get("expires_at") or 0)
            prev_owner = str(prev.get("owner") or "")
            still_held = (prev_state in ("active", "paused_captcha")) and (prev_exp <= 0 or prev_exp > now_ts)
            if still_held and prev_owner and prev_owner != own:
                raise LeaseConflictError(
                    f"标签页 {tid} 正由 {prev_owner} 持有租约（generation={prev_gen}）",
                    holder=prev_owner,
                    generation=prev_gen,
                    expires_at=prev_exp,
                )
        next_gen = prev_gen + 1 if (not prev or prev.get("owner") != own or prev.get("state") != "active") else max(1, prev_gen)
        rec = {
            "target_id": tid,
            "group_id": str(group_id or data["tab_group"].get(tid) or ""),
            "owner": own,
            "generation": next_gen,
            "acquired_at": float((prev or {}).get("acquired_at") or now_ts) if (prev and prev.get("owner") == own and prev.get("state") == "active") else now_ts,
            "heartbeat_at": now_ts,
            "expires_at": now_ts + ttl_clamped,
            "state": "active",
            "challenge_reason": "",
        }
        data["leases"][tid] = rec
        _save_groups_data(gpath, data)
    return {**rec, "active": True, "remaining_sec": int(round(ttl_clamped))}


def heartbeat_tab_lease(
    slot_name: str,
    target_id: str,
    owner: str,
    generation: int,
    *,
    ttl: float = 90.0,
    root: Path | None = None,
) -> dict:
    """Extend a tab lease only if (owner, generation) still matches current authority."""
    tid = str(target_id or "").strip()
    own = str(owner or "").strip()[:96]
    gen = int(generation or 0)
    gpath = _groups_file_for(slot_name, root=root)
    now_ts = time.time()
    ttl_clamped = max(10.0, min(1800.0, float(ttl or 90.0)))
    with _GROUPS_LOCK:
        data = _load_groups_data(gpath)
        cur = data["leases"].get(tid)
        if not isinstance(cur, dict):
            raise LeaseConflictError(f"标签页 {tid} 租约已释放或不存在")
        if str(cur.get("owner") or "") != own or int(cur.get("generation") or 0) != gen:
            raise LeaseConflictError(
                f"标签页 {tid} 租约所有权已变更（当前持有者 {cur.get('owner')} gen={cur.get('generation')}）",
                holder=str(cur.get("owner") or ""),
                generation=int(cur.get("generation") or 0),
                expires_at=float(cur.get("expires_at") or 0),
            )
        if str(cur.get("state") or "") == "paused_captcha":
            raise LeaseConflictError(
                f"标签页 {tid} 已因验证码/登录拦截挂起，等待人工接管放行",
                holder=own,
                generation=gen,
                expires_at=float(cur.get("expires_at") or 0),
            )
        cur["heartbeat_at"] = now_ts
        cur["expires_at"] = now_ts + ttl_clamped
        cur["state"] = "active"
        data["leases"][tid] = cur
        _save_groups_data(gpath, data)
    return {**cur, "active": True, "remaining_sec": int(round(ttl_clamped))}


def release_tab_lease(
    slot_name: str,
    target_id: str,
    *,
    owner: str | None = None,
    generation: int | None = None,
    root: Path | None = None,
) -> dict:
    tid = str(target_id or "").strip()
    gpath = _groups_file_for(slot_name, root=root)
    with _GROUPS_LOCK:
        data = _load_groups_data(gpath)
        cur = data["leases"].get(tid)
        if not isinstance(cur, dict):
            return {"released": False, "target_id": tid}
        if owner is not None and str(cur.get("owner") or "") != str(owner):
            raise LeaseConflictError(
                f"无法释放非本人租约（当前持有者 {cur.get('owner')}）",
                holder=str(cur.get("owner") or ""),
                generation=int(cur.get("generation") or 0),
            )
        if generation is not None and int(cur.get("generation") or 0) != int(generation):
            raise LeaseConflictError(
                f"无法释放过期 generation={generation}（当前 {cur.get('generation')}）",
                holder=str(cur.get("owner") or ""),
                generation=int(cur.get("generation") or 0),
            )
        data["leases"].pop(tid, None)
        _save_groups_data(gpath, data)
    return {"released": True, "target_id": tid}


def mark_tab_challenge(
    slot_name: str,
    target_id: str,
    *,
    reason: str = "captcha",
    url: str = "",
    root: Path | None = None,
) -> dict:
    """Freeze a tab lease into paused_captcha state so agents stop retrying and hand over to human."""
    tid = str(target_id or "").strip()
    gpath = _groups_file_for(slot_name, root=root)
    now_ts = time.time()
    with _GROUPS_LOCK:
        data = _load_groups_data(gpath)
        cur = data["leases"].get(tid) if isinstance(data["leases"].get(tid), dict) else {
            "target_id": tid,
            "group_id": str(data["tab_group"].get(tid) or ""),
            "owner": "human_takeover",
            "generation": 1,
            "acquired_at": now_ts,
        }
        cur["state"] = "paused_captcha"
        cur["challenge_reason"] = str(reason or "captcha")[:120]
        cur["challenge_url"] = str(url or "")[:500]
        cur["heartbeat_at"] = now_ts
        cur["expires_at"] = now_ts + 900.0
        data["leases"][tid] = cur
        _save_groups_data(gpath, data)
    return cur


def resume_tab_after_takeover(slot_name: str, target_id: str, *, ttl: float = 90.0, root: Path | None = None) -> dict:
    """Resume a paused_captcha tab after human completes verification."""
    tid = str(target_id or "").strip()
    gpath = _groups_file_for(slot_name, root=root)
    now_ts = time.time()
    with _GROUPS_LOCK:
        data = _load_groups_data(gpath)
        cur = data["leases"].get(tid)
        if not isinstance(cur, dict):
            return {"resumed": False, "target_id": tid}
        cur["state"] = "active"
        cur["challenge_reason"] = ""
        cur["heartbeat_at"] = now_ts
        cur["expires_at"] = now_ts + max(30.0, float(ttl or 90.0))
        data["leases"][tid] = cur
        _save_groups_data(gpath, data)
    return {"resumed": True, **cur}


def has_active_leases(slot_name: str, *, root: Path | None = None) -> bool:
    info = list_tab_groups(slot_name, root=root)
    return any(
        bool(lrec.get("active")) or str(lrec.get("state") or "") == "paused_captcha"
        for lrec in (info.get("leases") or {}).values()
    )

_SPECIAL_KEYS = {
    "Enter": ("Enter", 13),
    "Return": ("Enter", 13),
    "Backspace": ("Backspace", 8),
    "Tab": ("Tab", 9),
    "Escape": ("Escape", 27),
    "Delete": ("Delete", 46),
    "ArrowLeft": ("ArrowLeft", 37),
    "ArrowUp": ("ArrowUp", 38),
    "ArrowRight": ("ArrowRight", 39),
    "ArrowDown": ("ArrowDown", 40),
    "Home": ("Home", 36),
    "End": ("End", 35),
    "PageUp": ("PageUp", 33),
    "PageDown": ("PageDown", 34),
    "Space": (" ", 32),
    " ": (" ", 32),
}


_DEFAULT_RUNTIME_DIR = (Path(__file__).resolve().parent.parent / ".runtime").resolve()


def pool_root() -> Path:
    env = (os.getenv("APLIOT_BROWSER_POOL_DIR") or "").strip()
    root = Path(env).expanduser() if env else (Path.home() / ".apliot" / "browser-pool")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root


def pool_root_for_store(store_or_db_root: Path | str | None = None) -> Path:
    """Resolve isolated browser-pool root for non-default Store dirs (e.g. unit tests / sandboxes)."""
    env = (os.getenv("APLIOT_BROWSER_POOL_DIR") or "").strip()
    if env:
        return pool_root()
    if store_or_db_root:
        try:
            resolved = Path(store_or_db_root).expanduser().resolve()
            if resolved.is_file():
                resolved = resolved.parent
            if resolved != _DEFAULT_RUNTIME_DIR:
                custom_root = resolved / "browser-pool"
                custom_root.mkdir(parents=True, exist_ok=True, mode=0o700)
                try:
                    custom_root.chmod(0o700)
                except OSError:
                    pass
                return custom_root
        except OSError:
            pass
    return pool_root()


def pool_root_for_db(db) -> Path:
    """Resolve browser-pool root matching the SQLite connection's Store directory."""
    env = (os.getenv("APLIOT_BROWSER_POOL_DIR") or "").strip()
    if env:
        return pool_root()
    try:
        row = db.execute("PRAGMA database_list").fetchone()
        db_file = str(row[2] or "") if row and len(row) > 2 else ""
        if db_file:
            return pool_root_for_store(Path(db_file).parent)
        import tempfile
        mem_root = Path(tempfile.gettempdir()) / f"apliot-mem-bp-{os.getpid()}"
        mem_root.mkdir(parents=True, exist_ok=True, mode=0o700)
        return mem_root
    except Exception:
        return pool_root()


def prune_orphan_line_slots(valid_line_ids: list[str] | set[str], *, root: Path | None = None) -> list[str]:
    """Remove non-running auto-created `line_*` custom slots whose org lines no longer exist."""
    r, profiles_dir, state_dir = _ensure_dirs(root)
    keep_slots = {line_slot_name(str(lid)) for lid in (valid_line_ids or []) if str(lid or "").strip()}
    reg = _load_registry(r)
    removed: list[str] = []
    for slot in list(reg.keys()):
        if slot in DEFAULT_SLOTS or not slot.startswith("line_") or slot in keep_slots:
            continue
        meta = reg.get(slot)
        port = int(meta.get("port") or 0) if isinstance(meta, dict) else 0
        if port and _port_open(port, timeout=0.03):
            continue
        reg.pop(slot, None)
        removed.append(slot)
        for sf in (state_dir / f"{slot}.json", state_dir / f"{slot}.groups.json"):
            try:
                sf.unlink(missing_ok=True)
            except OSError:
                pass
        prof_dir = profiles_dir / slot
        try:
            if prof_dir.is_dir() and not any(prof_dir.iterdir()):
                prof_dir.rmdir()
        except OSError:
            pass
    if removed:
        _save_registry(r, reg)
    return removed


def _ensure_dirs(root: Path | None = None) -> tuple[Path, Path, Path]:
    r = root or pool_root()
    prof = r / "profiles"
    state = r / "state"
    for d in (prof, state):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return r, prof, state


def chrome_bin() -> str:
    env = os.getenv("APLIOT_CHROME_BIN")
    if env is not None:
        candidate = env.strip()
        if not candidate:
            return ""
        p = Path(candidate).expanduser()
        return str(p) if (p.is_file() and os.access(p, os.X_OK)) else (shutil.which(candidate) or "")
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    for item in candidates:
        if item and Path(item).is_file() and os.access(item, os.X_OK):
            return str(item)
    try:
        from . import platform_os
        return platform_os.find_chrome_binary("")
    except Exception:
        return ""


def chrome_available() -> bool:
    return bool(chrome_bin())


def _sanitize_slot(name: str) -> str:
    slot = str(name or "").strip().lower()
    if not SLOT_NAME_RE.match(slot):
        raise ValueError("无效的浏览器槽位名称（仅支持小写字母、数字、下划线或连字符，1–32 位）")
    return slot


def line_slot_name(line_id: str) -> str:
    """Map an organization line id deterministically to an isolated Chrome slot name."""
    raw = str(line_id or "").strip().lower()
    if raw.startswith("line_") and SLOT_NAME_RE.match(raw):
        return raw
    slug = re.sub(r"[^a-z0-9_-]+", "_", raw).strip("_-")
    if not slug:
        slug = "personal"
    return f"line_{slug[:26]}"


def slot_for_line(
    line_id: str,
    line_name: str = "",
    *,
    create: bool = True,
    root: Path | None = None,
) -> dict:
    """Resolve or create an org-line isolated browser slot with friendly label."""
    slot = line_slot_name(line_id)
    spec = slot_spec(slot, create_custom=create, root=root)
    clean_name = str(line_name or "").strip()[:24]
    if clean_name:
        desired_label = f"{clean_name} 浏览器"
        if spec.get("label") != desired_label:
            r, _, _ = _ensure_dirs(root)
            reg = _load_registry(r)
            if slot in reg and isinstance(reg[slot], dict):
                reg[slot]["label"] = desired_label
                _save_registry(r, reg)
                spec["label"] = desired_label
    return spec


def _load_registry(root: Path) -> dict[str, dict]:
    reg_path = root / "registry.json"
    if not reg_path.is_file():
        return {}
    try:
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_registry(root: Path, data: dict[str, dict]) -> None:
    reg_path = root / "registry.json"
    reg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        reg_path.chmod(0o600)
    except OSError:
        pass


def slot_spec(name: str, *, create_custom: bool = True, root: Path | None = None) -> dict:
    slot = _sanitize_slot(name)
    r, profiles_dir, state_dir = _ensure_dirs(root)
    offset = _browser_port_offset()
    if slot in DEFAULT_SLOTS:
        meta = dict(DEFAULT_SLOTS[slot])
        meta["port"] = int(meta["port"]) + offset
    else:
        reg = _load_registry(r)
        if slot in reg:
            meta = dict(reg[slot])
        elif create_custom:
            custom_range = range(CUSTOM_PORT_RANGE.start + offset, CUSTOM_PORT_RANGE.stop + offset)
            used_ports = {int(v["port"]) + offset for v in DEFAULT_SLOTS.values()} | {
                int(v.get("port") or 0) for v in reg.values() if isinstance(v, dict)
            }
            free_port = next((p for p in custom_range if p not in used_ports), None)
            if free_port is None:
                raise RuntimeError(f"自定义浏览器槽位已达上限（{custom_range.start}–{custom_range.stop - 1}）")
            meta = {"port": free_port, "label": f"{slot} 专属浏览器"}
            reg[slot] = meta
            _save_registry(r, reg)
        else:
            raise ValueError(f"未注册的浏览器槽位: {slot}")
    prof_dir = profiles_dir / slot
    prof_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    return {
        "slot": slot,
        "port": int(meta["port"]),
        "label": str(meta.get("label") or f"{slot} 专属浏览器"),
        "profile_dir": str(prof_dir),
        "state_file": str(state_dir / f"{slot}.json"),
        "cdp_url": f"http://127.0.0.1:{int(meta['port'])}",
        "builtin": slot in DEFAULT_SLOTS,
    }


def _all_slot_specs(root: Path | None = None) -> list[dict]:
    r, _, _ = _ensure_dirs(root)
    reg = _load_registry(r)
    names = list(DEFAULT_SLOTS.keys()) + [k for k in sorted(reg) if k not in DEFAULT_SLOTS]
    return [slot_spec(n, create_custom=False, root=r) for n in names]


def _port_open(port: int, timeout: float = 0.04) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _read_state_file(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state_file(path: str | Path, data: dict) -> None:
    p = Path(path)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        p.chmod(0o600)
    except OSError:
        pass
    try:
        clear_fast_slots_cache()
    except Exception:
        pass


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _http_json(url: str, *, method: str = "GET", timeout: float = 1.5):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


def _cdp_version(port: int, timeout: float = 0.6) -> dict | None:
    try:
        data = _http_json(f"http://127.0.0.1:{port}/json/version", timeout=timeout)
        return data if isinstance(data, dict) else None
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None


def _cdp_tabs(port: int, timeout: float = 0.8) -> list[dict]:
    try:
        items = _http_json(f"http://127.0.0.1:{port}/json/list", timeout=timeout)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return []
    if not isinstance(items, list):
        return []
    pages = []
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "page":
            continue
        url = str(item.get("url") or "")
        if (
            url.startswith(("devtools://", "chrome-extension://"))
            or "veeco_shell=1" in url
            or url.endswith("/notch.html")
        ):
            continue
        pages.append({
            "id": str(item.get("id") or ""),
            "title": str(item.get("title") or "") or url or "新标签页",
            "url": url,
            "ws_url": str(item.get("webSocketDebuggerUrl") or ""),
        })
    return pages


def _pick_target(tabs: list[dict], target_id: str | None = None, state: dict | None = None) -> dict | None:
    if target_id:
        for t in tabs:
            if t["id"] == target_id:
                return t
    last_id = (state or {}).get("active_tab_id")
    if last_id:
        for t in tabs:
            if t["id"] == last_id:
                return t
    return tabs[0] if tabs else None


_FAST_SLOTS_CACHE_LOCK = threading.Lock()
_FAST_SLOTS_CACHE: dict[str, tuple[float, dict]] = {}
_FAST_SLOTS_CACHE_TTL = 3.0
_ORIG_PORT_OPEN = _port_open
_ORIG_ALL_SLOT_SPECS = _all_slot_specs


def clear_fast_slots_cache() -> None:
    with _FAST_SLOTS_CACHE_LOCK:
        _FAST_SLOTS_CACHE.clear()


def fast_slots_summary(*, root: Path | None = None) -> dict:
    """Fast non-blocking snapshot summary (<5ms) suitable for /api/state polling."""
    use_cache = (
        _port_open is _ORIG_PORT_OPEN
        and _all_slot_specs is _ORIG_ALL_SLOT_SPECS
    )
    cache_key = str(root or "")
    now_m = time.monotonic()
    if use_cache:
        with _FAST_SLOTS_CACHE_LOCK:
            hit = _FAST_SLOTS_CACHE.get(cache_key)
        if hit is not None and (now_m - hit[0]) < _FAST_SLOTS_CACHE_TTL:
            return hit[1]
    has_chrome = chrome_available()
    slots = []
    running_count = 0
    for spec in _all_slot_specs(root=root):
        is_up = _port_open(spec["port"], timeout=0.03)
        st = _read_state_file(spec["state_file"]) if is_up else {}
        if is_up:
            running_count += 1
        slots.append({
            "slot": spec["slot"],
            "label": spec["label"],
            "port": spec["port"],
            "cdp_url": spec["cdp_url"],
            "running": is_up,
            "mode": str(st.get("mode") or ("headless" if is_up else "stopped")),
            "builtin": spec["builtin"],
        })
    res = {
        "available": has_chrome,
        "running_count": running_count,
        "slots": slots,
    }
    if use_cache:
        with _FAST_SLOTS_CACHE_LOCK:
            if len(_FAST_SLOTS_CACHE) > 16:
                _FAST_SLOTS_CACHE.clear()
            _FAST_SLOTS_CACHE[cache_key] = (now_m, res)
    return res


def _slot_status_for_spec(spec: dict, *, root: Path | None = None) -> dict:
    ver = _cdp_version(spec["port"], timeout=0.35) if _port_open(spec["port"], timeout=0.05) else None
    running = ver is not None
    st = _read_state_file(spec["state_file"])
    tabs = _cdp_tabs(spec["port"], timeout=0.6) if running else []
    ginfo = list_tab_groups(spec["slot"], live_tabs=tabs if running else None, root=root)
    gmap = {g["group_id"]: g for g in (ginfo.get("groups") or [])}
    t2g = ginfo.get("tab_group") or {}
    leases = ginfo.get("leases") or {}
    enriched_tabs = []
    for tb in tabs:
        tid = tb["id"]
        gid = t2g.get(tid) or ""
        gmeta = gmap.get(gid)
        lrec = leases.get(tid)
        gname = gmeta["name"] if gmeta else ""
        gline = _infer_line_from_group(gname, gmeta.get("line", "") if gmeta else "")
        enriched_tabs.append({
            **tb,
            "group_id": gid,
            "group_name": gname,
            "group_color": gmeta["color"] if gmeta else "",
            "line": gline,
            "lease": lrec if lrec else None,
        })
    active = _pick_target(enriched_tabs, state=st) if enriched_tabs else None
    with _RELAYS_LOCK:
        relay = _RELAYS.get(spec["slot"])
        vw = int(relay._frame_w or VIEWPORT_W) if relay else VIEWPORT_W
        vh = int(relay._frame_h or VIEWPORT_H) if relay else VIEWPORT_H
    return {
        "slot": spec["slot"],
        "label": spec["label"],
        "port": spec["port"],
        "cdp_url": spec["cdp_url"],
        "profile_dir": spec["profile_dir"],
        "builtin": spec["builtin"],
        "running": running,
        "mode": str(st.get("mode") or "headless") if running else "stopped",
        "headed": str(st.get("mode") or "") in ("headed_bg", "visible") if running else False,
        "pid": int(st.get("pid") or 0) if running and _pid_alive(int(st.get("pid") or 0)) else 0,
        "browser": str(ver.get("Browser") or "") if ver else "",
        "tabs": enriched_tabs,
        "groups": ginfo.get("groups") or [],
        "leases": leases,
        "active_tab_id": active["id"] if active else "",
        "viewport_w": vw,
        "viewport_h": vh,
    }


def list_slots(*, root: Path | None = None) -> list[dict]:
    """Full status of all configured slots including open page tabs for running browsers."""
    return [_slot_status_for_spec(spec, root=root) for spec in _all_slot_specs(root=root)]


def get_slot_status(slot_name: str) -> dict:
    spec = slot_spec(slot_name)
    return _slot_status_for_spec(spec)


def _cleanup_relay(slot: str) -> None:
    with _RELAYS_LOCK:
        relay = _RELAYS.pop(slot, None)
    if relay is not None:
        relay.close()


def _normalize_url(raw: str) -> str:
    s = str(raw or "").strip()
    if not s or s.startswith("about:") or "://" in s:
        return s
    host_part = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].lower()
    if (
        host_part == "localhost"
        or host_part.startswith("localhost:")
        or host_part == "127.0.0.1"
        or host_part.startswith("127.0.0.1:")
        or host_part == "0.0.0.0"
        or host_part.startswith("0.0.0.0:")
        or host_part == "[::1]"
        or host_part.startswith("[::1]:")
    ):
        return "http://" + s
    return "https://" + s


def _set_window_park_state(port: int, *, park: bool, width: int = VIEWPORT_W, height: int = VIEWPORT_H) -> bool:
    """Move a real headed Chrome window off-screen (park=True) or front-center (park=False) via CDP."""
    if _ws_mod is None:
        return False
    ver = _cdp_version(port, timeout=0.6)
    ws_browser = str((ver or {}).get("webSocketDebuggerUrl") or "")
    if not ws_browser:
        return False
    tabs = _cdp_tabs(port, timeout=0.6)
    target_id = tabs[0]["id"] if tabs else ""
    try:
        ws = _ws_mod.create_connection(ws_browser, timeout=1.5, suppress_origin=True)
        try:
            def _rpc(cid: int, method: str, params: dict) -> dict:
                ws.send(json.dumps({"id": cid, "method": method, "params": params}))
                deadline = time.monotonic() + 1.5
                while time.monotonic() < deadline:
                    ws.settimeout(max(0.1, deadline - time.monotonic()))
                    raw = ws.recv()
                    msg = json.loads(raw) if raw else {}
                    if msg.get("id") == cid:
                        return msg.get("result") or {}
                return {}

            win_res = _rpc(1, "Browser.getWindowForTarget", {"targetId": target_id} if target_id else {})
            wid = int((win_res or {}).get("windowId") or 0)
            if wid <= 0:
                return False
            bounds = (
                {"left": _PARK_LEFT, "top": _PARK_TOP, "width": width, "height": height + 88, "windowState": "normal"}
                if park
                else {"left": 100, "top": 72, "width": width, "height": height + 88, "windowState": "normal"}
            )
            _rpc(2, "Browser.setWindowBounds", {"windowId": wid, "bounds": bounds})
            return True
        finally:
            ws.close()
    except Exception:
        return False


def _macos_set_hidden(pid: int, hidden: bool) -> bool:
    """Hide (Cmd+H) or show a real headed Chrome process on macOS so zero window appears on any monitor."""
    if sys.platform != "darwin" or not pid or pid <= 0:
        return False
    vis = "false" if hidden else "true"
    try:
        res = subprocess.run(
            ["osascript", "-e", f'tell application "System Events" to set visible of (first process whose unix id is {int(pid)}) to {vis}'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def _macos_activate_pid(pid: int) -> None:
    """Best-effort bring Chrome window to foreground on macOS only when user requests visible takeover."""
    if sys.platform != "darwin" or not pid or pid <= 0:
        return
    try:
        subprocess.run(
            ["osascript", "-e", f'tell application "System Events" to set frontmost of (first process whose unix id is {int(pid)}) to true'],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
            check=False,
        )
    except Exception:
        pass


def ensure_slot(
    slot_name: str,
    *,
    mode: str = "headless",
    timeout: float = 8.0,
    initial_url: str = "about:blank",
) -> dict:
    """Start or attach to a persistent Chrome CDP instance for *slot_name*.

    Supported modes:
    - ``headed_bg``: Real headed Chrome (OneDay-style ``headless: false``) parked invisibly
      (Linux ``xvfb-run`` virtual display or macOS off-screen non-activating window).
    - ``visible``: Real headed Chrome positioned on the main display for human takeover.
    - ``headless``: Fallback ``--headless=new`` mode.
    - ``auto``: Picks ``headed_bg`` when display/xvfb is available, else ``headless``.
    """
    norm_mode = _normalize_mode(mode)
    raw_url = str(initial_url or "").strip()
    start_url = raw_url if raw_url.startswith(("http://", "https://")) else "about:blank"
    spec = slot_spec(slot_name, create_custom=True)
    port = spec["port"]
    if _port_open(port, timeout=0.06) and _cdp_version(port, timeout=0.6):
        tabs = _cdp_tabs(port)
        if not tabs:
            try:
                _http_json(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
            except (urllib.error.URLError, OSError, ValueError):
                pass
        return get_slot_status(spec["slot"])

    binary = chrome_bin()
    if not binary:
        raise RuntimeError("本机未检测到 Google Chrome / Chromium（可设置 APLIOT_CHROME_BIN）")

    # Remove stale Chromium singleton lock left by an unclean exit while port is closed.
    prof = Path(spec["profile_dir"])
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lp = prof / lock_name
        if lp.is_symlink() or lp.exists():
            try:
                lp.unlink()
            except OSError:
                pass

    use_xvfb = False
    if norm_mode == "headed_bg" and sys.platform.startswith("linux"):
        if shutil.which("xvfb-run"):
            use_xvfb = True
        elif not (os.getenv("DISPLAY") or "").strip():
            norm_mode = "headless"

    args = [
        binary,
        f"--user-data-dir={spec['profile_dir']}",
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-default-apps",
        "--disable-features=Translate",
        "--disable-blink-features=AutomationControlled",
        "--use-mock-keychain",
        f"--window-size={VIEWPORT_W},{VIEWPORT_H}",
    ]
    if norm_mode == "headless":
        args.append("--headless=new")
        if (os.getenv("APLIOT_BROWSER_HEADLESS_GPU") or "").strip().lower() not in ("1", "true", "on"):
            args.append("--disable-gpu")
        args.append("--mute-audio")
        raw_dpr = (os.getenv("APLIOT_BROWSER_HEADLESS_DPR") or "1").strip()
        dpr = "2" if raw_dpr == "2" else "1"
        args.append(f"--force-device-scale-factor={dpr}")
    elif norm_mode == "headed_bg":
        if sys.platform == "darwin":
            args.append("--window-position=100,72")
        elif not use_xvfb:
            args.append(f"--window-position={_PARK_LEFT},{_PARK_TOP}")
        args.append("--disable-background-timer-throttling")
        args.append("--disable-renderer-backgrounding")
        args.append("--disable-backgrounding-occluded-windows")
    elif norm_mode == "visible":
        args.append("--window-position=100,72")
    args.append(start_url)

    launch_cmd = (
        ["xvfb-run", "-a", "--server-args=-screen 0 1440x960x24", *args]
        if use_xvfb
        else args
    )

    log_path = pool_root() / "state" / f"{spec['slot']}.log"
    with open(os.devnull, "rb") as devnull, open(log_path, "ab") as logf:
        proc = subprocess.Popen(
            launch_cmd,
            stdin=devnull,
            stdout=logf,
            stderr=logf,
            start_new_session=True,
        )

    _write_state_file(spec["state_file"], {
        "slot": spec["slot"],
        "port": port,
        "pid": proc.pid,
        "mode": norm_mode,
        "xvfb": use_xvfb,
        "hidden": bool(norm_mode == "headed_bg" and sys.platform == "darwin"),
        "started_at": int(time.time()),
        "last_used_at": int(time.time()),
    })

    deadline = time.monotonic() + timeout
    did_early_hide = False
    while time.monotonic() < deadline:
        if proc.poll() is not None and not _port_open(port, timeout=0.05):
            raise RuntimeError(f"启动 {spec['label']} 失败（Chrome 提前退出，退出码 {proc.returncode}）")
        if norm_mode == "headed_bg" and sys.platform == "darwin" and not did_early_hide:
            did_early_hide = _macos_set_hidden(proc.pid, True)
        if _cdp_version(port, timeout=0.4) is not None:
            tabs = _cdp_tabs(port)
            if not tabs:
                try:
                    _http_json(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
                except (urllib.error.URLError, OSError, ValueError):
                    pass
            if norm_mode == "headed_bg" and not use_xvfb:
                if sys.platform == "darwin":
                    _macos_set_hidden(proc.pid, True)
                else:
                    _set_window_park_state(port, park=True)
            return get_slot_status(spec["slot"])
        time.sleep(0.12)
    raise RuntimeError(f"等待 {spec['label']} CDP 端口 {port} 就绪超时")


def stop_slot(slot_name: str, *, timeout: float = 4.0, root: Path | None = None) -> dict:
    spec = slot_spec(slot_name, create_custom=False, root=root)
    _cleanup_relay(spec["slot"])
    port = spec["port"]
    st = _read_state_file(spec["state_file"])
    pid = int(st.get("pid") or 0)

    # Try graceful CDP Browser.close first if websocket-client is available.
    ver = _cdp_version(port, timeout=0.35) if _port_open(port, timeout=0.05) else None
    ws_browser = str((ver or {}).get("webSocketDebuggerUrl") or "")
    if ws_browser and _ws_mod is not None:
        try:
            ws = _ws_mod.create_connection(ws_browser, timeout=1.5, suppress_origin=True)
            ws.send(json.dumps({"id": 1, "method": "Browser.close", "params": {}}))
            ws.close()
        except Exception:
            pass

    if pid and _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _port_open(port, timeout=0.05) and not _pid_alive(pid):
            break
        time.sleep(0.1)
    if pid and _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    _write_state_file(spec["state_file"], {**st, "pid": 0, "mode": "stopped", "stopped_at": int(time.time())})
    if root is not None:
        return _slot_status_for_spec(slot_spec(spec["slot"], create_custom=False, root=root))
    return get_slot_status(spec["slot"])


def switch_mode(slot_name: str, mode: str) -> dict:
    target_mode = _normalize_mode(mode)
    cur = get_slot_status(slot_name)
    if cur["running"] and cur["mode"] == target_mode:
        return cur
    spec = slot_spec(slot_name, create_custom=True)
    # Zero-restart instant takeover / hide-back when Chrome is already running headed!
    if cur["running"] and cur["mode"] in ("headed_bg", "visible") and target_mode in ("headed_bg", "visible"):
        st = _read_state_file(spec["state_file"])
        if not st.get("xvfb"):
            pid = int(st.get("pid") or 0)
            if sys.platform == "darwin" and pid > 0:
                if target_mode == "headed_bg":
                    switched = _macos_set_hidden(pid, True)
                else:
                    _set_window_park_state(
                        spec["port"],
                        park=False,
                        width=int(st.get("viewport_w") or VIEWPORT_W),
                        height=int(st.get("viewport_h") or VIEWPORT_H),
                    )
                    switched = _macos_set_hidden(pid, False)
                    _macos_activate_pid(pid)
                if switched:
                    st["mode"] = target_mode
                    st["hidden"] = target_mode == "headed_bg"
                    _write_state_file(spec["state_file"], st)
                    relay = _get_existing_relay(spec["slot"])
                    if relay is not None:
                        if target_mode == "headed_bg":
                            relay._ensure_hidden_pump()
                        else:
                            relay._stop_hidden_pump()
                    return get_slot_status(spec["slot"])
            moved = _set_window_park_state(
                spec["port"],
                park=(target_mode == "headed_bg"),
                width=int(st.get("viewport_w") or VIEWPORT_W),
                height=int(st.get("viewport_h") or VIEWPORT_H),
            )
            if moved:
                st["mode"] = target_mode
                st["hidden"] = False
                _write_state_file(spec["state_file"], st)
                if target_mode == "visible":
                    _macos_activate_pid(pid)
                return get_slot_status(spec["slot"])
    active_url = "about:blank"
    if cur["running"]:
        tabs = cur.get("tabs") or []
        active_id = cur.get("active_tab_id") or ""
        chosen = next((t for t in tabs if t.get("id") == active_id), None) or next(
            (t for t in tabs if str(t.get("url") or "").startswith(("http://", "https://"))),
            None,
        )
        candidate_url = str((chosen or {}).get("url") or "").strip()
        if candidate_url.startswith(("http://", "https://")):
            active_url = candidate_url
        stop_slot(slot_name)
    res = ensure_slot(slot_name, mode=target_mode, initial_url=active_url)
    if target_mode == "visible":
        _macos_activate_pid(int(res.get("pid") or 0))
    return res


def bring_to_front(slot_name: str, *, target_id: str | None = None) -> dict:
    """Bring a headed background Chrome window to foreground on main display (zero-restart if headed_bg)."""
    res = switch_mode(slot_name, "visible")
    if target_id:
        try:
            res = activate_tab(slot_name, target_id)
        except Exception:
            pass
    return res


def park_background(slot_name: str) -> dict:
    """Park a visible headed Chrome window back off-screen without restarting or losing tabs."""
    override = (os.getenv("APLIOT_BROWSER_BG_MODE") or "").strip().lower()
    if override == "headless":
        return switch_mode(slot_name, "headless")
    if sys.platform == "darwin" or (
        sys.platform.startswith("linux")
        and (shutil.which("xvfb-run") or (os.getenv("DISPLAY") or "").strip())
    ):
        return switch_mode(slot_name, "headed_bg")
    return switch_mode(slot_name, "headless")


def reset_profile(slot_name: str) -> dict:
    spec = slot_spec(slot_name, create_custom=False)
    stop_slot(spec["slot"])
    prof = Path(spec["profile_dir"])
    if prof.exists():
        shutil.rmtree(prof, ignore_errors=True)
    prof.mkdir(parents=True, exist_ok=True, mode=0o700)
    return get_slot_status(spec["slot"])


class CdpSlotSession:
    """Thread-safe CDP target WebSocket session supporting live screencast + input forwarding."""

    def __init__(self, slot: str, port: int, state_file: str):
        if _ws_mod is None:
            raise RuntimeError("缺少 websocket-client 依赖，无法建立 CDP 实时视图")
        self.slot = slot
        self.port = int(port)
        self.state_file = state_file
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._ws = None
        self._target_id = ""
        self._ws_url = ""
        self._reader_thread = None
        self._next_id = 1
        self._pending: dict[int, dict] = {}
        self._pending_ev: dict[int, threading.Event] = {}
        self._viewers = 0
        self._screencasting = False
        self._frame_seq = 0
        self._frame_bytes = b""
        st_init = _read_state_file(state_file)
        init_w = int(st_init.get("viewport_w") or VIEWPORT_W)
        init_h = int(st_init.get("viewport_h") or VIEWPORT_H)
        if init_w < 360:
            init_w = VIEWPORT_W
        if init_h < 320:
            init_h = VIEWPORT_H
        self._frame_w = init_w
        self._frame_h = init_h
        self._target_w = init_w
        self._target_h = init_h
        self._target_dpr = 1.0
        self._quality_mode = "smooth"
        self._last_frame_at = 0.0
        self._last_auto_heal_at = 0.0
        self._auto_healing = False
        self._png_timer: threading.Timer | None = None
        self._png_in_flight = False
        self._pump_stop = threading.Event()
        self._pump_wake = threading.Event()
        self._pump_thread: threading.Thread | None = None
        self._last_activity_at = 0.0
        self._last_used = time.monotonic()

    def _connect_target(self, target_id: str | None = None) -> str:
        tabs = _cdp_tabs(self.port, timeout=1.0)
        if not tabs:
            created = _http_json(f"http://127.0.0.1:{self.port}/json/new?about:blank", method="PUT")
            if isinstance(created, dict) and created.get("id"):
                tabs = _cdp_tabs(self.port, timeout=1.0)
        st = _read_state_file(self.state_file)
        tab = _pick_target(tabs, target_id=target_id, state=st)
        if not tab or not tab.get("ws_url"):
            raise RuntimeError(f"槽位 {self.slot} 没有可用标签页")

        with self._lock:
            if self._ws is not None and self._target_id == tab["id"] and self._ws_url == tab["ws_url"]:
                return self._target_id
            self._close_ws_locked()
            ws = _ws_mod.create_connection(tab["ws_url"], timeout=4.0, suppress_origin=True)
            ws.settimeout(None)
            self._ws = ws
            self._target_id = tab["id"]
            self._ws_url = tab["ws_url"]
            self._screencasting = False
            st["active_tab_id"] = tab["id"]
            _write_state_file(self.state_file, st)
            t = threading.Thread(target=self._reader_loop, args=(ws,), daemon=True)
            self._reader_thread = t
            t.start()
        try:
            self.call("Page.enable", {}, timeout=2.5)
            self.call("Runtime.enable", {}, timeout=2.5)
            if str(st.get("mode") or "headless") not in ("visible", "embedded_electron"):
                self._apply_headless_viewport(self._target_w, self._target_h, self._target_dpr)
            metrics = self.call("Page.getLayoutMetrics", {}, timeout=2.5)
            clv = metrics.get("cssLayoutViewport") or metrics.get("layoutViewport") or {}
            cw = int(clv.get("clientWidth") or 0)
            ch = int(clv.get("clientHeight") or 0)
            if cw > 0 and ch > 0:
                with self._lock:
                    self._frame_w = cw
                    self._frame_h = ch
        except Exception:
            pass
        if self._viewers > 0:
            self._ensure_screencast()
            try:
                self.capture_frame()
            except Exception:
                pass
        return tab["id"]

    def _cancel_png_timer_locked(self) -> None:
        t = self._png_timer
        self._png_timer = None
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _schedule_idle_png(self, delay: float = 0.36) -> None:
        with self._lock:
            if self._viewers <= 0 or self._ws is None:
                return
            self._cancel_png_timer_locked()
            seq_snap = self._frame_seq
            tmr = threading.Timer(delay, self._fire_idle_png, args=(seq_snap,))
            tmr.daemon = True
            self._png_timer = tmr
            tmr.start()

    def _fire_idle_png(self, expected_seq: int) -> None:
        with self._lock:
            self._png_timer = None
            if self._viewers <= 0 or self._ws is None or self._png_in_flight or self._frame_seq != expected_seq:
                return
            self._png_in_flight = True
        try:
            self.capture_png_frame()
        except Exception:
            pass
        finally:
            with self._lock:
                self._png_in_flight = False

    def _needs_hidden_pump(self) -> bool:
        if sys.platform != "darwin":
            return False
        st = _read_state_file(self.state_file)
        return str(st.get("mode") or "") == "headed_bg" and not st.get("xvfb")

    def notify_activity(self) -> None:
        self._last_activity_at = time.monotonic()
        self._pump_wake.set()

    def _ensure_hidden_pump(self) -> None:
        with self._lock:
            if self._viewers <= 0 or self._ws is None or not self._needs_hidden_pump():
                return
            if self._pump_thread is not None and self._pump_thread.is_alive() and not self._pump_stop.is_set():
                self._pump_wake.set()
                return
            self._pump_stop.clear()
            self._pump_wake.set()
            t = threading.Thread(target=self._hidden_pump_loop, daemon=True)
            self._pump_thread = t
            t.start()

    def _stop_hidden_pump(self) -> None:
        self._pump_stop.set()
        self._pump_wake.set()

    def _hidden_pump_loop(self) -> None:
        last_bytes = b""
        png_settled = False
        while not self._pump_stop.is_set():
            with self._lock:
                if self._viewers <= 0 or self._ws is None:
                    break
            if not self._needs_hidden_pump():
                break
            now_m = time.monotonic()
            since_act = now_m - self._last_activity_at
            if since_act < 1.35:
                # Active interaction burst: fast JPEG frames (~14fps) while scrolling/clicking
                png_settled = False
                try:
                    res = self.call("Page.captureScreenshot", {"format": "jpeg", "quality": 76}, timeout=2.5)
                    raw = base64.b64decode(res.get("data") or "")
                    if raw and raw != last_bytes:
                        last_bytes = raw
                        with self._cond:
                            self._frame_seq += 1
                            self._frame_bytes = raw
                            self._last_frame_at = time.monotonic()
                            self._cond.notify_all()
                except Exception:
                    pass
                self._pump_wake.clear()
                self._pump_wake.wait(0.065)
                continue

            if not png_settled:
                # Settled right after interaction: deliver 1 crisp lossless Retina PNG frame
                png_settled = True
                try:
                    png_raw, _, _ = self.capture_png_frame()
                    if png_raw:
                        last_bytes = png_raw
                except Exception:
                    pass
                self._pump_wake.clear()
                self._pump_wake.wait(0.5)
                continue

            # Quiet background watch: zero traffic when idle; wakes in <5ms on input or polls Agent updates
            self._pump_wake.clear()
            woke = self._pump_wake.wait(0.85)
            if self._pump_stop.is_set():
                break
            if woke:
                continue
            try:
                res = self.call("Page.captureScreenshot", {"format": "jpeg", "quality": 74}, timeout=2.5)
                raw = base64.b64decode(res.get("data") or "")
                if raw and raw != last_bytes:
                    last_bytes = raw
                    png_settled = False
                    self._last_activity_at = time.monotonic() - 1.0
                    with self._cond:
                        self._frame_seq += 1
                        self._frame_bytes = raw
                        self._last_frame_at = time.monotonic()
                        self._cond.notify_all()
            except Exception:
                pass

    def _close_ws_locked(self) -> None:
        self._cancel_png_timer_locked()
        self._stop_hidden_pump()
        ws = self._ws
        self._ws = None
        self._screencasting = False
        for ev in self._pending_ev.values():
            ev.set()
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self._viewers = 0
            self._close_ws_locked()
            self._cond.notify_all()

    def _reader_loop(self, ws) -> None:
        while True:
            try:
                raw = ws.recv()
            except Exception:
                break
            if not raw:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            mid = msg.get("id")
            if mid is not None:
                with self._lock:
                    self._pending[mid] = msg
                    ev = self._pending_ev.get(mid)
                    if ev is not None:
                        ev.set()
                continue
            method = msg.get("method")
            if method == "Page.screencastFrame":
                params = msg.get("params") or {}
                sid = params.get("sessionId")
                b64 = params.get("data") or ""
                meta = params.get("metadata") or {}
                if sid is not None:
                    self._send_nowait("Page.screencastFrameAck", {"sessionId": sid}, ws=ws)
                if b64:
                    try:
                        jpg = base64.b64decode(b64)
                    except ValueError:
                        continue
                    dw = int(meta.get("deviceWidth") or 0)
                    dh = int(meta.get("deviceHeight") or 0)
                    heal_args = None
                    with self._cond:
                        self._frame_seq += 1
                        self._frame_bytes = jpg
                        if dw > 0 and dh > 0:
                            if (
                                self._target_dpr > 1.0
                                and abs(dw - round(self._target_w * self._target_dpr)) <= 4
                                and abs(dh - round(self._target_h * self._target_dpr)) <= 4
                            ):
                                self._frame_w = self._target_w
                                self._frame_h = self._target_h
                            else:
                                self._frame_w = dw
                                self._frame_h = dh
                        else:
                            self._frame_w = self._target_w or VIEWPORT_W
                            self._frame_h = self._target_h or VIEWPORT_H
                        now_mono = time.monotonic()
                        self._last_frame_at = now_mono
                        if (
                            self._viewers > 0
                            and self._target_w >= 360
                            and self._target_h >= 320
                            and not self._auto_healing
                            and (abs(self._frame_w - self._target_w) > 24 or abs(self._frame_h - self._target_h) > 24)
                            and (now_mono - self._last_auto_heal_at) >= 1.5
                        ):
                            self._auto_healing = True
                            self._last_auto_heal_at = now_mono
                            heal_args = (self._target_w, self._target_h, self._target_dpr)
                        self._cond.notify_all()
                    if heal_args is not None:
                        threading.Thread(
                            target=self._auto_heal_viewport,
                            args=heal_args,
                            daemon=True,
                        ).start()
                    else:
                        self._schedule_idle_png()
        with self._cond:
            if self._ws is ws:
                self._close_ws_locked()
                self._cond.notify_all()

    def _send_nowait(self, method: str, params: dict | None = None, *, ws=None) -> None:
        with self._lock:
            target_ws = ws or self._ws
            if target_ws is None:
                return
            cid = self._next_id
            self._next_id += 1
            payload = json.dumps({"id": cid, "method": method, "params": params or {}})
            try:
                target_ws.send(payload)
            except Exception:
                pass

    def call(self, method: str, params: dict | None = None, *, timeout: float = 5.0, target_id: str | None = None) -> dict:
        self._last_used = time.monotonic()
        self._connect_target(target_id=target_id)
        ev = threading.Event()
        with self._lock:
            ws = self._ws
            if ws is None:
                raise RuntimeError("CDP WebSocket 未连接")
            cid = self._next_id
            self._next_id += 1
            self._pending_ev[cid] = ev
            try:
                ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
            except Exception as exc:
                self._pending_ev.pop(cid, None)
                raise RuntimeError(f"CDP 发送失败: {exc}") from exc
        if not ev.wait(timeout):
            with self._lock:
                self._pending_ev.pop(cid, None)
            raise TimeoutError(f"CDP {method} 超时")
        with self._lock:
            self._pending_ev.pop(cid, None)
            msg = self._pending.pop(cid, {})
        if "error" in msg:
            err = msg["error"]
            raise RuntimeError(str(err.get("message") or err))
        return msg.get("result") or {}

    def set_quality_mode(self, mode: str) -> str:
        norm = "hd" if str(mode or "").strip().lower() == "hd" else "smooth"
        restart = False
        with self._lock:
            if self._quality_mode != norm:
                self._quality_mode = norm
                restart = bool(self._screencasting and self._viewers > 0)
        if restart:
            self._ensure_screencast(force_restart=True)
        return norm

    def _ensure_screencast(self, *, force_restart: bool = False) -> None:
        stop_first = False
        with self._lock:
            if self._screencasting:
                if not force_restart:
                    return
                self._screencasting = False
                stop_first = True
            self._screencasting = True
            is_hd = self._quality_mode == "hd"
            jpeg_q = 86 if is_hd else 74
            raw_w = self._target_w * self._target_dpr
            raw_h = self._target_h * self._target_dpr
            cap_w = 1920.0 if is_hd else 1280.0
            scale_down = min(1.0, cap_w / raw_w) if raw_w > cap_w else 1.0
            max_w = int(round(raw_w * scale_down))
            max_h = int(round(raw_h * scale_down))
        if stop_first:
            try:
                self._send_nowait("Page.stopScreencast", {})
            except Exception:
                pass
        try:
            self.call(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": jpeg_q,
                    "maxWidth": max(360, max_w),
                    "maxHeight": max(320, max_h),
                    "everyNthFrame": 1,
                },
                timeout=3.0,
            )
        except Exception:
            with self._lock:
                self._screencasting = False

    def _apply_headless_viewport(self, w: int, h: int, scale: float) -> None:
        st = _read_state_file(self.state_file)
        cur_mode = str(st.get("mode") or "headless")
        if cur_mode in ("visible", "embedded_electron"):
            return
        self.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": w,
                "height": h,
                "deviceScaleFactor": scale,
                "mobile": False,
                "screenWidth": w,
                "screenHeight": h,
            },
            timeout=2.5,
        )
        try:
            win = self.call("Browser.getWindowForTarget", {}, timeout=1.5)
            wid = int((win or {}).get("windowId") or 0)
            if wid > 0:
                bounds = {"width": w, "height": h + 88, "windowState": "normal"}
                if cur_mode == "headed_bg" and not st.get("xvfb") and sys.platform != "darwin":
                    bounds["left"] = _PARK_LEFT
                    bounds["top"] = _PARK_TOP
                self.call(
                    "Browser.setWindowBounds",
                    {
                        "windowId": wid,
                        "bounds": bounds,
                    },
                    timeout=1.5,
                )
        except Exception:
            pass

    def ensure_viewport(self, width: int, height: int, dpr: float = 1.0) -> None:
        if int(width or 0) < 360 or int(height or 0) < 320:
            return
        w = max(360, min(2560, int(width)))
        h = max(320, min(1440, int(height)))
        scale = max(1.0, min(2.0, round(float(dpr or 1.0), 2)))
        with self._lock:
            same = (
                self._target_w == w
                and self._target_h == h
                and abs(self._target_dpr - scale) <= 0.05
            )
        if same:
            return
        st = _read_state_file(self.state_file)
        if str(st.get("mode") or "headless") in ("visible", "embedded_electron"):
            return
        self.set_viewport(w, h, scale)

    def current_seq(self) -> int:
        with self._lock:
            return self._frame_seq

    def _auto_heal_viewport(self, w: int, h: int, dpr: float) -> None:
        try:
            st = _read_state_file(self.state_file)
            if str(st.get("mode") or "headless") in ("visible", "embedded_electron"):
                return
            with self._lock:
                if self._viewers <= 0 or self._ws is None:
                    return
            self._apply_headless_viewport(w, h, dpr)
            self._ensure_screencast(force_restart=True)
        except Exception:
            pass
        finally:
            with self._lock:
                self._auto_healing = False

    def set_viewport(self, width: int, height: int, dpr: float = 1.0) -> None:
        w = max(360, min(2560, int(width or VIEWPORT_W)))
        h = max(320, min(1440, int(height or VIEWPORT_H)))
        scale = max(1.0, min(2.0, round(float(dpr or 1.0), 2)))
        with self._lock:
            self._target_w = w
            self._target_h = h
            self._target_dpr = scale
        st = _read_state_file(self.state_file)
        if str(st.get("mode") or "headless") in ("visible", "embedded_electron"):
            return
        if isinstance(st, dict):
            st["viewport_w"] = w
            st["viewport_h"] = h
            try:
                _write_state_file(self.state_file, st)
            except OSError:
                pass
        self._connect_target()
        self._apply_headless_viewport(w, h, scale)
        with self._lock:
            self._frame_w = w
            self._frame_h = h
            active_stream = self._viewers > 0 or self._screencasting
        if active_stream:
            self._ensure_screencast(force_restart=True)
            try:
                self.capture_frame()
            except Exception:
                pass

    def attach_viewer(self) -> None:
        with self._lock:
            self._viewers += 1
        self._connect_target()
        self._ensure_screencast()
        self._ensure_hidden_pump()

    def detach_viewer(self) -> None:
        stop_needed = False
        with self._lock:
            self._viewers = max(0, self._viewers - 1)
            if self._viewers == 0:
                self._cancel_png_timer_locked()
                self._stop_hidden_pump()
            if self._viewers == 0 and self._screencasting:
                self._screencasting = False
                stop_needed = True
        if stop_needed:
            try:
                self._send_nowait("Page.stopScreencast", {})
            except Exception:
                pass

    def capture_frame(self, target_id: str | None = None) -> tuple[bytes, int, int]:
        res = self.call("Page.captureScreenshot", {"format": "jpeg", "quality": 88}, timeout=5.0, target_id=target_id)
        data = base64.b64decode(res.get("data") or "")
        with self._cond:
            if data:
                self._frame_seq += 1
                self._frame_bytes = data
                self._last_frame_at = time.monotonic()
                self._cond.notify_all()
            return data, self._frame_w, self._frame_h

    def capture_png_frame(self, target_id: str | None = None) -> tuple[bytes, int, int]:
        """Capture a crisp lossless PNG Retina frame and broadcast to live viewers."""
        res = self.call("Page.captureScreenshot", {"format": "png"}, timeout=5.0, target_id=target_id)
        data = base64.b64decode(res.get("data") or "")
        with self._cond:
            if data:
                self._frame_seq += 1
                self._frame_bytes = data
                self._last_frame_at = time.monotonic()
                self._cond.notify_all()
            return data, self._frame_w, self._frame_h

    def wait_frame(self, after_seq: int, timeout: float = 0.8) -> tuple[int, bytes, int, int]:
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._frame_seq <= after_seq and self._ws is not None:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._cond.wait(rem)
            return self._frame_seq, self._frame_bytes, self._frame_w, self._frame_h


_RELAYS: dict[str, CdpSlotSession] = {}
_RELAYS_LOCK = threading.Lock()


def _get_existing_relay(slot_name: str) -> CdpSlotSession | None:
    slot = _sanitize_slot(slot_name)
    with _RELAYS_LOCK:
        relay = _RELAYS.get(slot)
        if relay is not None and relay._ws is not None:
            return relay
    return None


def _get_relay(slot_name: str, *, target_id: str | None = None, auto_start: bool = True) -> CdpSlotSession:
    st = get_slot_status(slot_name)
    if not st["running"]:
        if not auto_start:
            raise RuntimeError(f"{st['label']} 尚未启动")
        st = ensure_slot(slot_name, mode=default_bg_mode())
    with _RELAYS_LOCK:
        relay = _RELAYS.get(st["slot"])
        if relay is None:
            relay = CdpSlotSession(st["slot"], st["port"], spec_file_for(st["slot"]))
            _RELAYS[st["slot"]] = relay
    if target_id:
        relay._connect_target(target_id=target_id)
    return relay


def spec_file_for(slot_name: str) -> str:
    return slot_spec(slot_name, create_custom=False)["state_file"]


def resize_viewport(slot_name: str, width: int, height: int, dpr: float = 1.0) -> dict:
    st = get_slot_status(slot_name)
    if not st["running"]:
        return st
    relay = _get_relay(slot_name, auto_start=False)
    relay.set_viewport(width, height, dpr)
    return get_slot_status(slot_name)


def navigate(slot_name: str, url: str, target_id: str | None = None) -> dict:
    raw = _normalize_url(url)
    if not raw:
        raise ValueError("请输入网址")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https", "about", "file"):
        raise ValueError("仅支持 http / https / about / file 地址")
    relay = _get_relay(slot_name, target_id=target_id)
    relay.call("Page.navigate", {"url": raw}, timeout=8.0, target_id=target_id)
    relay.notify_activity()
    return get_slot_status(slot_name)


def _electron_control_call(slot_name: str, method: str, path: str, body: dict | None = None, *, timeout: float = 4.0) -> dict | None:
    """Call Electron's localhost-only tab control bridge when *slot_name* is hosted by embedded Electron."""
    try:
        spec = slot_spec(slot_name, create_custom=False)
    except ValueError:
        return None
    st = _read_state_file(spec["state_file"])
    if str(st.get("mode") or "") != "embedded_electron":
        return None
    pid = int(st.get("pid") or 0)
    ctrl_url = str(st.get("control_url") or "").rstrip("/")
    ctrl_tok = str(st.get("control_token") or "")
    if not ctrl_url or not ctrl_tok or (pid > 0 and not _pid_alive(pid)):
        return None
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{ctrl_url}{path}",
        data=raw,
        method=method,
        headers={
            "X-Veeco-Control-Token": ctrl_tok,
            **({"Content-Type": "application/json"} if raw is not None else {}),
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            txt = resp.read().decode("utf-8", "replace")
            return json.loads(txt) if txt.strip() else {"ok": True}
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None


def new_tab(
    slot_name: str,
    url: str = "about:blank",
    *,
    group_name: str = "",
    color: str = "",
    agent: str = "",
    line: str = "",
    owner: str = "",
    ttl: float = 90.0,
    activate: bool = True,
) -> dict:
    st = get_slot_status(slot_name)
    if not st["running"]:
        st = ensure_slot(slot_name, mode=default_bg_mode())
    safe_url = _normalize_url(url) or "about:blank"
    resolved_line = _infer_line_from_group(group_name or agent, line)
    el_res = _electron_control_call(
        slot_name,
        "POST",
        "/tabs/open",
        {
            "url": safe_url,
            "group_name": group_name or agent,
            "color": _pick_group_color(group_name or agent, agent=agent, explicit=color) if (group_name or agent or color) else "",
            "agent": agent,
            "line": resolved_line,
            "activate": activate,
            "reuse_blank": False,
        },
    )
    if isinstance(el_res, dict) and el_res.get("ok"):
        tid = str(el_res.get("target_id") or "")
        gid = ""
        if tid and (group_name or agent):
            grec = assign_tab_group(slot_name, tid, group_name or agent, color=color, agent=agent, line=resolved_line)
            gid = grec["group_id"]
        if tid and owner:
            try:
                acquire_tab_lease(slot_name, tid, owner, ttl=ttl, group_id=gid)
            except LeaseConflictError:
                pass
        return get_slot_status(slot_name)

    q = urllib.parse.quote(safe_url, safe=":/?&=#")
    created = _http_json(f"http://127.0.0.1:{st['port']}/json/new?{q}", method="PUT")
    tid = str((created or {}).get("id") or "")
    if tid:
        gid = ""
        if group_name or agent:
            grec = assign_tab_group(
                slot_name,
                tid,
                group_name or agent,
                color=color,
                agent=agent,
                line=line,
            )
            gid = grec["group_id"]
        if owner:
            try:
                acquire_tab_lease(slot_name, tid, owner, ttl=ttl, group_id=gid)
            except LeaseConflictError:
                pass
        if activate:
            sf = spec_file_for(slot_name)
            sdata = _read_state_file(sf)
            sdata["active_tab_id"] = tid
            _write_state_file(sf, sdata)
            relay = _get_relay(slot_name, target_id=tid)
            relay._connect_target(target_id=tid)
    return get_slot_status(slot_name)


def open_group_tab(
    slot_name: str,
    group_name: str,
    url: str = "about:blank",
    *,
    color: str = "",
    agent: str = "",
    line: str = "",
    owner: str = "",
    ttl: float = 90.0,
    activate: bool = False,
    reuse_blank: bool = True,
) -> dict:
    """Open (or reuse an idle blank tab in) a named Agent/org-line Tab Group on a shared Chrome/Electron process."""
    st = get_slot_status(slot_name)
    if not st["running"]:
        st = ensure_slot(slot_name, mode=default_bg_mode())
    safe_url = _normalize_url(url) or "about:blank"
    gid = _slug_group_id(group_name or agent or "shared")
    resolved_color = _pick_group_color(group_name or agent, agent=agent, explicit=color)
    resolved_line = _infer_line_from_group(group_name or agent, line)

    el_res = _electron_control_call(
        slot_name,
        "POST",
        "/tabs/open",
        {
            "url": safe_url,
            "group_id": gid,
            "group_name": group_name or agent or "共享",
            "color": resolved_color,
            "agent": agent,
            "line": resolved_line,
            "activate": activate,
            "reuse_blank": reuse_blank,
        },
    )
    if isinstance(el_res, dict) and el_res.get("ok"):
        tid = str(el_res.get("target_id") or "")
        grec = assign_tab_group(slot_name, tid, group_name or agent, color=resolved_color, agent=agent, line=resolved_line) if tid else None
        lrec = acquire_tab_lease(slot_name, tid, owner, ttl=ttl, group_id=grec["group_id"]) if (tid and owner and grec) else None
        return {"slot": get_slot_status(slot_name), "target_id": tid, "electron_tab_id": el_res.get("id", ""), "group": grec, "lease": lrec}

    tid = ""
    if reuse_blank:
        for tb in (st.get("tabs") or []):
            if tb.get("group_id") == gid and (tb.get("url") in ("", "about:blank")):
                lrec = tb.get("lease") or {}
                if not lrec.get("active") or lrec.get("owner") == owner:
                    tid = tb["id"]
                    break
    if tid:
        if safe_url != "about:blank":
            navigate(slot_name, safe_url, target_id=tid)
        grec = assign_tab_group(slot_name, tid, group_name or agent, color=color, agent=agent, line=line)
        lrec = acquire_tab_lease(slot_name, tid, owner, ttl=ttl, group_id=grec["group_id"]) if owner else None
        if activate:
            activate_tab(slot_name, tid)
        return {"slot": get_slot_status(slot_name), "target_id": tid, "group": grec, "lease": lrec}

    q = urllib.parse.quote(safe_url, safe=":/?&=#")
    created = _http_json(f"http://127.0.0.1:{st['port']}/json/new?{q}", method="PUT")
    tid = str((created or {}).get("id") or "")
    grec = assign_tab_group(slot_name, tid, group_name or agent, color=color, agent=agent, line=line) if tid else None
    lrec = acquire_tab_lease(slot_name, tid, owner, ttl=ttl, group_id=grec["group_id"]) if (tid and owner and grec) else None
    if tid and activate:
        activate_tab(slot_name, tid)
    return {"slot": get_slot_status(slot_name), "target_id": tid, "group": grec, "lease": lrec}


def close_group_tabs(slot_name: str, group_id: str) -> dict:
    """Close every tab belonging to *group_id* on *slot_name*."""
    st = get_slot_status(slot_name)
    targets = [tb["id"] for tb in (st.get("tabs") or []) if tb.get("group_id") == group_id]
    for tid in targets:
        try:
            close_tab(slot_name, tid)
        except Exception:
            pass
    return get_slot_status(slot_name)


def activate_tab(slot_name: str, target_id: str) -> dict:
    el_res = _electron_control_call(slot_name, "POST", "/tabs/activate", {"target_id": target_id})
    if isinstance(el_res, dict) and el_res.get("ok"):
        sf = spec_file_for(slot_name)
        sdata = _read_state_file(sf)
        sdata["active_tab_id"] = target_id
        _write_state_file(sf, sdata)
        return get_slot_status(slot_name)
    spec = slot_spec(slot_name, create_custom=False)
    try:
        _http_json(f"http://127.0.0.1:{spec['port']}/json/activate/{urllib.parse.quote(target_id)}")
    except (urllib.error.URLError, OSError, ValueError):
        pass
    sf = spec["state_file"]
    sdata = _read_state_file(sf)
    sdata["active_tab_id"] = target_id
    _write_state_file(sf, sdata)
    relay = _get_relay(slot_name, target_id=target_id)
    relay._connect_target(target_id=target_id)
    relay.notify_activity()
    return get_slot_status(slot_name)


def close_tab(slot_name: str, target_id: str) -> dict:
    el_res = _electron_control_call(slot_name, "POST", "/tabs/close", {"target_id": target_id})
    if isinstance(el_res, dict) and el_res.get("ok"):
        return get_slot_status(slot_name)
    spec = slot_spec(slot_name, create_custom=False)
    tabs = _cdp_tabs(spec["port"])
    if len(tabs) <= 1:
        return navigate(slot_name, "about:blank", target_id=tabs[0]["id"] if tabs else None)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{spec['port']}/json/close/{urllib.parse.quote(target_id)}", method="GET")
        urllib.request.urlopen(req, timeout=1.5).read()
    except (urllib.error.URLError, OSError):
        pass
    time.sleep(0.1)
    rem = _cdp_tabs(spec["port"])
    if rem:
        return activate_tab(slot_name, rem[0]["id"])
    return get_slot_status(slot_name)


def reload_tab(slot_name: str, target_id: str | None = None) -> dict:
    relay = _get_relay(slot_name, target_id=target_id)
    relay.call("Page.reload", {"ignoreCache": False}, timeout=5.0, target_id=target_id)
    relay.notify_activity()
    return get_slot_status(slot_name)


def history_go(slot_name: str, delta: int, target_id: str | None = None) -> dict:
    relay = _get_relay(slot_name, target_id=target_id)
    hist = relay.call("Page.getNavigationHistory", {}, timeout=3.0, target_id=target_id)
    entries = hist.get("entries") or []
    cur = int(hist.get("currentIndex") or 0)
    nxt = cur + int(delta)
    if 0 <= nxt < len(entries):
        relay.call("Page.navigateToHistoryEntry", {"entryId": entries[nxt]["id"]}, timeout=5.0, target_id=target_id)
        relay.notify_activity()
    return get_slot_status(slot_name)


def capture_frame(slot_name: str, target_id: str | None = None) -> tuple[bytes, int, int]:
    relay = _get_relay(slot_name, target_id=target_id)
    return relay.capture_frame(target_id=target_id)


def capture_preview_frame(slot_name: str, max_age: float = 2.0) -> tuple[bytes, int, int] | None:
    """Return cached or lightweight JPEG thumbnail for a running slot without auto-launching Chrome."""
    try:
        st = get_slot_status(slot_name)
    except Exception:
        return None
    if not st.get("running"):
        return None
    try:
        relay = _get_relay(slot_name, auto_start=False)
    except Exception:
        return None
    with relay._lock:
        if relay._frame_bytes and (time.monotonic() - relay._last_frame_at) <= max_age:
            return relay._frame_bytes, relay._frame_w, relay._frame_h
    try:
        res = relay.call("Page.captureScreenshot", {"format": "jpeg", "quality": 45}, timeout=2.5)
        data = base64.b64decode(res.get("data") or "")
        with relay._lock:
            if data:
                relay._frame_seq += 1
                relay._frame_bytes = data
                relay._last_frame_at = time.monotonic()
                return data, relay._frame_w, relay._frame_h
            return (relay._frame_bytes, relay._frame_w, relay._frame_h) if relay._frame_bytes else None
    except Exception:
        with relay._lock:
            return (relay._frame_bytes, relay._frame_w, relay._frame_h) if relay._frame_bytes else None


@contextmanager
def live_viewer(slot_name: str):
    relay = _get_relay(slot_name, auto_start=True)
    relay.attach_viewer()
    try:
        yield relay
    finally:
        relay.detach_viewer()


def dispatch_input(slot_name: str, payload: dict) -> dict:
    relay = _get_existing_relay(slot_name)
    if relay is None:
        relay = _get_relay(slot_name, auto_start=False)
    kind = str(payload.get("type") or "").strip().lower()
    fw = float(relay._frame_w or VIEWPORT_W)
    fh = float(relay._frame_h or VIEWPORT_H)

    def _resolve_xy():
        if payload.get("rx") is not None and payload.get("ry") is not None:
            rx = max(0.0, min(1.0, float(payload.get("rx"))))
            ry = max(0.0, min(1.0, float(payload.get("ry"))))
            return round(rx * fw, 2), round(ry * fh, 2)
        return (
            max(0.0, min(fw, float(payload.get("x") or 0))),
            max(0.0, min(fh, float(payload.get("y") or 0))),
        )

    def _finalize_interaction(res_extra=None):
        time.sleep(0.05)
        after_tabs = _cdp_tabs(relay.port, timeout=0.5)
        new_tabs = [t for t in after_tabs if t["id"] not in before_ids] if before_ids is not None else []
        out = {"ok": True, **(res_extra or {})}
        if new_tabs:
            picked = new_tabs[-1]
            slot_status = activate_tab(slot_name, picked["id"])
            try:
                relay.capture_frame()
            except Exception:
                pass
            out["switched_tab"] = picked["id"]
            out["slot"] = slot_status
        return out

    key_val = str(payload.get("key") or "")
    track_tabs = kind in ("click", "dblclick", "mouseup") or (kind == "key" and key_val in ("Enter", "Return"))
    before_ids = {t["id"] for t in _cdp_tabs(relay.port, timeout=0.4)} if track_tabs else None

    if kind in ("click", "dblclick", "mousedown", "mouseup", "mousemove"):
        x, y = _resolve_xy()
        button = str(payload.get("button") or "left")
        if button not in ("left", "right", "middle"):
            button = "left"
        buttons_mask = 1 if button == "left" else (2 if button == "right" else 4)
        if kind in ("click", "dblclick"):
            clicks = max(1, min(3, int(payload.get("clickCount") or (2 if kind == "dblclick" else 1))))
            relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": clicks})
            relay.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": clicks})
            return _finalize_interaction({"x": x, "y": y})
        if kind == "mousedown":
            relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": 1})
            return {"ok": True, "x": x, "y": y}
        if kind == "mouseup":
            relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": button, "buttons": buttons_mask})
            relay.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": 1})
            return _finalize_interaction({"x": x, "y": y})
        btns = int(payload.get("buttons") or 0)
        relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": btns})
        return {"ok": True}
    if kind == "wheel":
        x, y = _resolve_xy() if (payload.get("rx") is not None or payload.get("x") is not None) else (fw / 2.0, fh / 2.0)
        dx = max(-800.0, min(800.0, float(payload.get("deltaX") or 0)))
        dy = max(-800.0, min(800.0, float(payload.get("deltaY") or 0)))
        relay.call("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy})
        return {"ok": True}
    if kind == "text":
        txt = str(payload.get("text") or "")
        if txt:
            relay.call("Input.insertText", {"text": txt})
        return {"ok": True}
    if kind == "key":
        key = key_val
        mods = int(payload.get("modifiers") or 0)
        if key in _SPECIAL_KEYS:
            code, vk = _SPECIAL_KEYS[key]
            relay.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1 and mods:
            vk = ord(key.upper())
            relay.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1:
            relay.call("Input.insertText", {"text": key})
        return _finalize_interaction() if track_tabs else {"ok": True}
    raise ValueError(f"不支持的输入类型: {kind}")


def dispatch_input_fast(slot_name: str, payload: dict) -> dict:
    """Low-latency non-blocking CDP input dispatch for WebSocket interactive takeover (<1ms)."""
    relay = _get_existing_relay(slot_name)
    if relay is None:
        relay = _get_relay(slot_name, auto_start=False)
    relay._last_used = time.monotonic()
    kind = str(payload.get("type") or "").strip().lower()
    if kind != "mousemove" or int(payload.get("buttons") or 0) != 0:
        if hasattr(relay, "notify_activity"):
            relay.notify_activity()
    fw = float(relay._frame_w or VIEWPORT_W)
    fh = float(relay._frame_h or VIEWPORT_H)

    def _resolve_xy():
        if payload.get("rx") is not None and payload.get("ry") is not None:
            rx = max(0.0, min(1.0, float(payload.get("rx"))))
            ry = max(0.0, min(1.0, float(payload.get("ry"))))
            return round(rx * fw, 2), round(ry * fh, 2)
        return (
            max(0.0, min(fw, float(payload.get("x") or 0))),
            max(0.0, min(fh, float(payload.get("y") or 0))),
        )

    if kind in ("click", "dblclick", "mousedown", "mouseup", "mousemove"):
        x, y = _resolve_xy()
        button = str(payload.get("button") or "left")
        if button not in ("left", "right", "middle"):
            button = "left"
        buttons_mask = 1 if button == "left" else (2 if button == "right" else 4)
        if kind in ("click", "dblclick"):
            clicks = max(1, min(3, int(payload.get("clickCount") or (2 if kind == "dblclick" else 1))))
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": clicks})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": clicks})
            return {"ok": True, "x": x, "y": y, "track_tabs": True}
        if kind == "mousedown":
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": 1})
            return {"ok": True, "x": x, "y": y}
        if kind == "mouseup":
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": button, "buttons": buttons_mask})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": 1})
            return {"ok": True, "x": x, "y": y, "track_tabs": True}
        btns = int(payload.get("buttons") or 0)
        relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": btns})
        return {"ok": True}
    if kind == "wheel":
        x, y = _resolve_xy() if (payload.get("rx") is not None or payload.get("x") is not None) else (fw / 2.0, fh / 2.0)
        dx = max(-1200.0, min(1200.0, float(payload.get("deltaX") or 0)))
        dy = max(-1200.0, min(1200.0, float(payload.get("deltaY") or 0)))
        relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy})
        return {"ok": True}
    if kind == "text":
        txt = str(payload.get("text") or "")
        if txt:
            relay._send_nowait("Input.insertText", {"text": txt})
        return {"ok": True}
    if kind == "key":
        key = str(payload.get("key") or "")
        mods = int(payload.get("modifiers") or 0)
        if key in _SPECIAL_KEYS:
            code, vk = _SPECIAL_KEYS[key]
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1 and mods:
            vk = ord(key.upper())
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1:
            relay._send_nowait("Input.insertText", {"text": key})
        return {"ok": True, "track_tabs": key in ("Enter", "Return")}
    raise ValueError(f"不支持的输入类型: {kind}")


def _default_idle_reap_sec() -> float:
    raw = (os.getenv("APLIOT_BROWSER_IDLE_REAP_SEC") or "").strip()
    if raw:
        try:
            return max(60.0, float(raw))
        except ValueError:
            pass
    return 900.0


def cleanup_idle_slots(max_idle_sec: float | None = None, *, root: Path | None = None) -> list[str]:
    """Stop idle headless browser slots with zero active viewers or leases to conserve host RAM."""
    stopped: list[str] = []
    eff_idle = _default_idle_reap_sec() if max_idle_sec is None else float(max_idle_sec)
    idle_window = max(60.0, eff_idle)
    cutoff_mono = time.monotonic() - idle_window
    cutoff_wall = time.time() - idle_window
    pool_r = Path(root) if root is not None else pool_root()
    with _RELAYS_LOCK:
        active_relay_slots = set(_RELAYS.keys())
        candidates = [
            (slot, relay)
            for slot, relay in list(_RELAYS.items())
            if relay._viewers <= 0 and relay._last_used < cutoff_mono
        ]
    seen: set[str] = set()
    for slot, relay in candidates:
        seen.add(slot)
        if slot == "shared":
            continue
        st = _read_state_file(relay.state_file)
        if str(st.get("mode") or "headless") in ("visible", "headed_bg", "embedded_electron", "stopped"):
            continue
        if has_active_leases(slot, root=pool_r):
            continue
        try:
            stop_slot(slot, root=pool_r)
            stopped.append(slot)
        except Exception:
            pass
    state_dir = pool_r / "state"
    if state_dir.is_dir():
        for sf in sorted(state_dir.glob("*.json")):
            slot = sf.stem
            if slot in seen or slot in active_relay_slots or slot == "shared":
                continue
            if slot.endswith(".tabs") or ".tabs" in slot:
                continue
            st = _read_state_file(sf)
            mode = str(st.get("mode") or "")
            if mode != "headless":
                continue
            pid = int(st.get("pid") or 0)
            port = int(st.get("port") or 0)
            if not ((pid > 0 and _pid_alive(pid)) or (port > 0 and _port_open(port, timeout=0.03))):
                continue
            try:
                last_ts = float(st.get("last_used_at") or st.get("started_at") or sf.stat().st_mtime)
            except OSError:
                continue
            if last_ts >= cutoff_wall:
                continue
            if has_active_leases(slot, root=pool_r):
                continue
            try:
                stop_slot(slot, root=pool_r)
                stopped.append(slot)
            except Exception:
                pass
    return stopped


def idle_reap_loop(store, stop, interval_sec: float = 180.0, max_idle_sec: float | None = None) -> None:
    """Periodically reap idle headless browser slots that have no active viewers or leases."""
    root = pool_root_for_store(getattr(store, "root", None))
    wait_s = max(30.0, float(interval_sec))
    startup_grace = min(15.0, wait_s)
    if not stop.wait(startup_grace):
        try:
            cleanup_idle_slots(max_idle_sec=max_idle_sec, root=root)
        except Exception:
            pass
    while not stop.wait(wait_s):
        try:
            cleanup_idle_slots(max_idle_sec=max_idle_sec, root=root)
        except Exception:
            pass


def is_challenge_url(url: str) -> bool:
    """Return True when URL points to blank or a CAPTCHA/login verification gate."""
    raw = str(url or "").strip().lower()
    if not raw or raw == "about:blank" or not raw.startswith(("http://", "https://")):
        return True
    parsed = urllib.parse.urlsplit(raw)
    host_path = f"{parsed.netloc}{parsed.path}"
    return any(
        tok in host_path
        for tok in (
            "/sorry/",
            "/sorry",
            "captcha",
            "recaptcha",
            "hcaptcha",
            "turnstile",
            "cdn-cgi/challenge",
            "/challenge",
            "security-check",
            "/login",
            "/signin",
            "/sign-in",
            "accounts.google.com",
            "passport.",
        )
    )


_DOM_INSPECT_HELPERS_JS = r"""
  const vw = Math.max(1, window.innerWidth || document.documentElement.clientWidth || 1);
  const vh = Math.max(1, window.innerHeight || document.documentElement.clientHeight || 1);
  const cleanCls = el => Array.from(el.classList || []).filter(c => c && !c.startsWith('veeco-ann-')).slice(0, 6);
  const cssEsc = v => (window.CSS && typeof CSS.escape === 'function') ? CSS.escape(String(v)) : String(v).replace(/[^a-zA-Z0-9_-]/g, s => '\\' + s);
  const partFor = el => {
    const tag = (el.tagName || 'div').toLowerCase();
    if (el.id && !el.id.startsWith('veecoAnn')) {
      try {
        if (document.querySelectorAll('#' + cssEsc(el.id)).length === 1) return '#' + cssEsc(el.id);
      } catch {}
    }
    const cls = cleanCls(el).slice(0, 2);
    let sel = tag + (cls.length ? '.' + cls.map(cssEsc).join('.') : '');
    const keyAttrs = ['data-cmd', 'data-i18n', 'data-live-cmd', 'data-ctx-tab', 'data-key', 'name', 'aria-label'];
    for (const k of keyAttrs) {
      const val = el.getAttribute && el.getAttribute(k);
      if (val && val.length <= 48) {
        sel += '[' + k + '="' + String(val).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"]';
        break;
      }
    }
    return sel;
  };
  const buildSelector = el => {
    if (!el || el.nodeType !== 1) return '';
    const p0 = partFor(el);
    if (p0.startsWith('#')) return p0;
    try { if (document.querySelectorAll(p0).length === 1) return p0; } catch {}
    const parts = [];
    let cur = el;
    for (let depth = 0; cur && cur.nodeType === 1 && depth < 5; depth++) {
      let part = partFor(cur);
      if (part.startsWith('#')) { parts.unshift(part); break; }
      const parent = cur.parentElement;
      if (parent) {
        const same = Array.from(parent.children).filter(ch => ch.tagName === cur.tagName);
        if (same.length > 1) part += ':nth-of-type(' + (same.indexOf(cur) + 1) + ')';
      }
      parts.unshift(part);
      const joined = parts.join(' > ');
      try { if (document.querySelectorAll(joined).length === 1) return joined; } catch {}
      cur = parent;
    }
    return parts.join(' > ');
  };
  const buildAncestors = el => {
    const out = [];
    let cur = el ? el.parentElement : null;
    for (let i = 0; cur && cur.nodeType === 1 && i < 3; i++) {
      const tag = (cur.tagName || '').toLowerCase();
      if (tag === 'html' || tag === 'body') break;
      const id = cur.id ? '#' + cur.id : '';
      const cls = cleanCls(cur).slice(0, 2).map(c => '.' + c).join('');
      out.unshift(tag + id + cls);
      cur = cur.parentElement;
    }
    return out;
  };
  const pickAttrs = el => {
    const out = {};
    const names = ['data-cmd', 'data-i18n', 'data-key', 'data-live-cmd', 'data-ctx-tab', 'role', 'aria-label', 'name', 'type', 'placeholder'];
    for (const k of names) {
      const v = el.getAttribute && el.getAttribute(k);
      if (v) out[k] = String(v).trim().slice(0, 80);
    }
    return out;
  };
  const pickStyles = el => {
    const cs = window.getComputedStyle(el);
    if (!cs) return {};
    const raw = {
      display: cs.display,
      position: cs.position !== 'static' ? cs.position : '',
      fontSize: cs.fontSize,
      fontWeight: cs.fontWeight !== '400' ? cs.fontWeight : '',
      color: cs.color,
      backgroundColor: (cs.backgroundColor && cs.backgroundColor !== 'rgba(0, 0, 0, 0)' && cs.backgroundColor !== 'transparent') ? cs.backgroundColor : '',
      padding: (cs.padding && cs.padding !== '0px') ? cs.padding : '',
      margin: (cs.margin && cs.margin !== '0px') ? cs.margin : '',
      gap: (cs.gap && cs.gap !== 'normal' && cs.gap !== '0px') ? cs.gap : '',
      borderRadius: (cs.borderRadius && cs.borderRadius !== '0px') ? cs.borderRadius : '',
      zIndex: (cs.zIndex && cs.zIndex !== 'auto') ? cs.zIndex : '',
    };
    const out = {};
    for (const [k, v] of Object.entries(raw)) {
      if (v) out[k] = String(v);
    }
    return out;
  };
  const serializeEl = (el, withStyles) => {
    const r = el.getBoundingClientRect();
    const x = Math.round(r.left);
    const y = Math.round(r.top);
    const w = Math.round(r.width);
    const h = Math.round(r.height);
    const txt = String(el.innerText || el.textContent || el.value || el.getAttribute?.('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 120);
    const base = {
      tag: (el.tagName || 'div').toLowerCase(),
      id: el.id || '',
      classes: cleanCls(el),
      selector: buildSelector(el),
      ancestors: buildAncestors(el),
      attrs: pickAttrs(el),
      text: txt,
      rect: { x, y, width: w, height: h },
      norm: {
        rx: Math.max(0, Math.min(1, r.left / vw)),
        ry: Math.max(0, Math.min(1, r.top / vh)),
        rw: Math.max(0, Math.min(1, r.width / vw)),
        rh: Math.max(0, Math.min(1, r.height / vh)),
      },
    };
    if (withStyles) base.styles = pickStyles(el);
    return base;
  };
  const pageMeta = {
    url: String(location.href || ''),
    title: String(document.title || ''),
    viewport: { width: vw, height: vh, dpr: Number(window.devicePixelRatio || 1) },
  };
"""


def inspect_point(
    slot_name: str,
    *,
    rx: float | None = None,
    ry: float | None = None,
    x: float | None = None,
    y: float | None = None,
    with_styles: bool = True,
    target_id: str | None = None,
) -> dict:
    """Inspect the DOM element at a normalized (rx, ry) or viewport (x, y) point in a CDP slot."""
    relay = _get_existing_relay(slot_name)
    if relay is None:
        relay = _get_relay(slot_name, target_id=target_id, auto_start=False)
    fw = float(relay._frame_w or VIEWPORT_W)
    fh = float(relay._frame_h or VIEWPORT_H)
    if rx is not None and ry is not None:
        px = round(max(0.0, min(1.0, float(rx))) * fw, 2)
        py = round(max(0.0, min(1.0, float(ry))) * fh, 2)
    else:
        px = max(0.0, min(fw, float(x or 0)))
        py = max(0.0, min(fh, float(y or 0)))
    expr = f"""(() => {{
{_DOM_INSPECT_HELPERS_JS}
  const px = {px};
  const py = {py};
  const deepElementAt = (cx, cy) => {{
    let list = document.elementsFromPoint(cx, cy) || [];
    let el = list.find(n => n && n.nodeType === 1 && n.tagName !== 'HTML' && n.tagName !== 'BODY') || list[0] || document.body;
    let guard = 0;
    while (el && el.shadowRoot && guard++ < 6) {{
      const inner = el.shadowRoot.elementsFromPoint ? el.shadowRoot.elementsFromPoint(cx, cy) : [];
      const next = inner.find(n => n && n !== el && n.nodeType === 1);
      if (!next) break;
      el = next;
    }}
    return el;
  }};
  const target = deepElementAt(px, py);
  if (!target || target.nodeType !== 1) return {{ ok: false, page: pageMeta }};
  return {{
    ok: true,
    kind: 'element',
    element: serializeEl(target, {'true' if with_styles else 'false'}),
    page: pageMeta,
  }};
}})()"""
    res = relay.call(
        "Runtime.evaluate",
        {"expression": expr, "returnByValue": True, "awaitPromise": False},
        timeout=3.0,
        target_id=target_id,
    )
    val = (res.get("result") or {}).get("value")
    if isinstance(val, dict):
        return val
    return {"ok": False, "error": "无法读取页面元素"}


def inspect_rect(
    slot_name: str,
    *,
    rx: float = 0.0,
    ry: float = 0.0,
    rw: float = 0.0,
    rh: float = 0.0,
    target_id: str | None = None,
) -> dict:
    """Inspect DOM elements intersecting a normalized viewport rectangle in a CDP slot."""
    relay = _get_existing_relay(slot_name)
    if relay is None:
        relay = _get_relay(slot_name, target_id=target_id, auto_start=False)
    nrx = max(0.0, min(1.0, float(rx)))
    nry = max(0.0, min(1.0, float(ry)))
    nrw = max(0.0, min(1.0 - nrx, float(rw)))
    nrh = max(0.0, min(1.0 - nry, float(rh)))
    expr = f"""(() => {{
{_DOM_INSPECT_HELPERS_JS}
  const bx = {nrx} * vw;
  const by = {nry} * vh;
  const bw = {nrw} * vw;
  const bh = {nrh} * vh;
  const bRight = bx + bw;
  const bBottom = by + bh;
  const bArea = Math.max(1, bw * bh);
  const candidates = [];
  const all = document.querySelectorAll('body *');
  const maxScan = Math.min(all.length, 2400);
  for (let i = 0; i < maxScan; i++) {{
    const el = all[i];
    if (!el || el.nodeType !== 1) continue;
    const tag = (el.tagName || '').toLowerCase();
    if (tag === 'script' || tag === 'style' || tag === 'noscript' || tag === 'meta' || tag === 'link') continue;
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    const ix = Math.max(0, Math.min(bRight, r.right) - Math.max(bx, r.left));
    const iy = Math.max(0, Math.min(bBottom, r.bottom) - Math.max(by, r.top));
    if (ix <= 2 || iy <= 2) continue;
    const iArea = ix * iy;
    const elArea = Math.max(1, r.width * r.height);
    if (elArea > vw * vh * 0.72) continue;
    const coverage = iArea / Math.min(elArea, bArea);
    const leafBoost = el.children.length === 0 ? 1.35 : (el.children.length <= 3 ? 1.1 : 0.8);
    const score = coverage * leafBoost * (iArea / bArea + 0.25);
    candidates.push({{ el, score, elArea }});
  }}
  candidates.sort((a, b) => b.score - a.score || a.elArea - b.elArea);
  const picked = [];
  const seenSel = new Set();
  for (const item of candidates) {{
    if (picked.length >= 5) break;
    const info = serializeEl(item.el, picked.length === 0);
    if (!info.selector || seenSel.has(info.selector)) continue;
    seenSel.add(info.selector);
    picked.push(info);
  }}
  return {{
    ok: true,
    kind: 'area',
    rect: {{ x: Math.round(bx), y: Math.round(by), width: Math.round(bw), height: Math.round(bh) }},
    norm: {{ rx: {nrx}, ry: {nry}, rw: {nrw}, rh: {nrh} }},
    elements: picked,
    page: pageMeta,
  }};
}})()"""
    res = relay.call(
        "Runtime.evaluate",
        {"expression": expr, "returnByValue": True, "awaitPromise": False},
        timeout=3.5,
        target_id=target_id,
    )
    val = (res.get("result") or {}).get("value")
    if isinstance(val, dict):
        return val
    return {"ok": False, "error": "无法读取框选区域元素"}


def get_slot_active_url(slot_name: str, *, timeout: float = 0.5) -> str:
    """Best-effort lightweight read of a slot's active tab URL without auto-starting Chrome."""
    try:
        spec = slot_spec(slot_name, create_custom=False)
        tabs = _cdp_tabs(spec["port"], timeout=timeout)
        if not tabs:
            return ""
        st = _read_state_file(spec["state_file"])
        tab = _pick_target(tabs, state=st)
        return str((tab or {}).get("url") or "").strip()
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="apliot-browser", description="Per-agent persistent Chrome CDP pool manager")
    sub = p.add_subparsers(dest="cmd", required=True)

    st_p = sub.add_parser("status", help="Show all browser pool slots")
    st_p.add_argument("--json", action="store_true")

    en_p = sub.add_parser("ensure", help="Ensure slot Chrome is running and print CDP URL")
    en_p.add_argument("slot")
    en_p.add_argument("--visible", action="store_true", help="Launch visible native window")
    en_p.add_argument("--headed-bg", action="store_true", help="Launch OneDay-style real headed background Chrome")
    en_p.add_argument("--headless", action="store_true", help="Force --headless=new fallback mode")

    for name in ("stop", "visible", "headless", "headed_bg", "front", "park", "tabs", "reset", "group-list"):
        sp = sub.add_parser(name)
        sp.add_argument("slot")

    go_p = sub.add_parser("goto", help="Navigate active tab of slot to URL")
    go_p.add_argument("slot")
    go_p.add_argument("url")

    grp_p = sub.add_parser("group-open", help="Open or reuse a tab inside an Agent/org-line Tab Group")
    grp_p.add_argument("slot")
    grp_p.add_argument("group")
    grp_p.add_argument("url", nargs="?", default="about:blank")
    grp_p.add_argument("--color", default="")
    grp_p.add_argument("--agent", default="")
    grp_p.add_argument("--line", default="")
    grp_p.add_argument("--owner", default="")
    grp_p.add_argument("--ttl", type=float, default=90.0)
    grp_p.add_argument("--activate", action="store_true")

    la_p = sub.add_parser("lease-acquire", help="Acquire a OneDay-style generation lease on a tab")
    la_p.add_argument("slot")
    la_p.add_argument("target_id")
    la_p.add_argument("owner")
    la_p.add_argument("--ttl", type=float, default=90.0)

    lh_p = sub.add_parser("lease-heartbeat", help="Heartbeat an active tab lease")
    lh_p.add_argument("slot")
    lh_p.add_argument("target_id")
    lh_p.add_argument("owner")
    lh_p.add_argument("generation", type=int)
    lh_p.add_argument("--ttl", type=float, default=90.0)

    lr_p = sub.add_parser("lease-release", help="Release an active tab lease")
    lr_p.add_argument("slot")
    lr_p.add_argument("target_id")
    lr_p.add_argument("--owner", default=None)
    lr_p.add_argument("--generation", type=int, default=None)

    sh_p = sub.add_parser("shot", help="Save JPEG/PNG screenshot of slot active tab")
    sh_p.add_argument("slot")
    sh_p.add_argument("out")
    sh_p.add_argument("--png", action="store_true")

    # Local daily browser bridge commands (`VEECO-BROW-002` — strictly domain-scoped & HMAC capability verified)
    def _add_bridge_auth_args(parser):
        parser.add_argument("--task-id", default="")
        parser.add_argument("--bridge-token", default="")

    exs_p = sub.add_parser("ext-status", help="Inspect authorized local daily browser bridge status & tabs")
    _add_bridge_auth_args(exs_p)

    exo_p = sub.add_parser("ext-open", help="Open an authorized URL in local browser background Veeco Tab Group")
    exo_p.add_argument("url")
    _add_bridge_auth_args(exo_p)

    exn_p = sub.add_parser("ext-navigate", help="Navigate an authorized local browser tab to URL")
    exn_p.add_argument("tab_id", type=int)
    exn_p.add_argument("url")
    _add_bridge_auth_args(exn_p)

    exr_p = sub.add_parser("ext-read", help="Read structured DOM & interactive selectors from an authorized local browser tab")
    exr_p.add_argument("tab_id", type=int)
    _add_bridge_auth_args(exr_p)

    exc_p = sub.add_parser("ext-click", help="Click a CSS selector in an authorized local browser tab")
    exc_p.add_argument("tab_id", type=int)
    exc_p.add_argument("selector")
    _add_bridge_auth_args(exc_p)

    exf_p = sub.add_parser("ext-fill", help="Fill value into a CSS selector in an authorized local browser tab")
    exf_p.add_argument("tab_id", type=int)
    exf_p.add_argument("selector")
    exf_p.add_argument("value")
    exf_p.add_argument("--submit", action="store_true")
    _add_bridge_auth_args(exf_p)

    exw_p = sub.add_parser("ext-wait", help="Wait for a CSS selector to appear in an authorized local browser tab")
    exw_p.add_argument("tab_id", type=int)
    exw_p.add_argument("selector")
    exw_p.add_argument("--timeout-ms", type=int, default=5000)
    _add_bridge_auth_args(exw_p)

    exsc_p = sub.add_parser("ext-scroll", help="Scroll an authorized local browser tab by dy pixels")
    exsc_p.add_argument("tab_id", type=int)
    exsc_p.add_argument("dy", type=int, nargs="?", default=600)
    exsc_p.add_argument("--dx", type=int, default=0)
    _add_bridge_auth_args(exsc_p)

    exk_p = sub.add_parser("ext-key", help="Press a keyboard key (e.g. Enter, Escape, Tab) in an authorized local browser tab")
    exk_p.add_argument("tab_id", type=int)
    exk_p.add_argument("key")
    exk_p.add_argument("--selector", default="")
    _add_bridge_auth_args(exk_p)

    excl_p = sub.add_parser("ext-close", help="Close an authorized local browser tab opened by Veeco")
    excl_p.add_argument("tab_id", type=int)
    _add_bridge_auth_args(excl_p)

    reqa_p = sub.add_parser("request-auth", help="Request 1-click user approval to use local logged-in browser for a domain")
    reqa_p.add_argument("url")
    reqa_p.add_argument("--reason", default="")
    _add_bridge_auth_args(reqa_p)

    args = p.parse_args(argv)
    if args.cmd in (
        "ext-status", "ext-open", "ext-navigate", "ext-read", "ext-click",
        "ext-fill", "ext-wait", "ext-scroll", "ext-key", "ext-close", "request-auth",
    ):
        from . import browser_auth
        from .store import Problem
        try:
            if args.cmd == "request-auth":
                res = browser_auth.call_local_bridge_api(
                    "/api/internal/browser/request-auth",
                    {"url": args.url, "reason": args.reason},
                    task_id=args.task_id,
                    token=args.bridge_token,
                )
            else:
                if args.cmd == "ext-status":
                    rpc_act, rpc_params = "list_state", {}
                elif args.cmd == "ext-open":
                    rpc_act, rpc_params = "open_tab", {"url": _normalize_url(args.url)}
                elif args.cmd == "ext-navigate":
                    rpc_act, rpc_params = "navigate", {"tab_id": args.tab_id, "url": _normalize_url(args.url)}
                elif args.cmd == "ext-read":
                    rpc_act, rpc_params = "read_dom", {"tab_id": args.tab_id}
                elif args.cmd == "ext-click":
                    rpc_act, rpc_params = "click_selector", {"tab_id": args.tab_id, "selector": args.selector}
                elif args.cmd == "ext-fill":
                    rpc_act, rpc_params = "fill_selector", {"tab_id": args.tab_id, "selector": args.selector, "value": args.value, "submit": bool(args.submit)}
                elif args.cmd == "ext-wait":
                    rpc_act, rpc_params = "wait_for_selector", {"tab_id": args.tab_id, "selector": args.selector, "timeout_ms": args.timeout_ms}
                elif args.cmd == "ext-scroll":
                    rpc_act, rpc_params = "scroll_page", {"tab_id": args.tab_id, "dx": args.dx, "dy": args.dy}
                elif args.cmd == "ext-key":
                    rpc_act, rpc_params = "press_key", {"tab_id": args.tab_id, "key": args.key, "selector": args.selector}
                else:
                    rpc_act, rpc_params = "close_tab", {"tab_id": args.tab_id}
                res = browser_auth.call_local_bridge_api(
                    "/api/internal/browser/local-action",
                    {"action": rpc_act, "params": rpc_params},
                    task_id=args.task_id,
                    token=args.bridge_token,
                )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        except Problem as exc:
            print(json.dumps({"ok": False, "error": str(exc), "code": exc.status}, ensure_ascii=False, indent=2), file=sys.stderr)
            return 1
    if args.cmd == "status":
        data = {"available": chrome_available(), "slots": list_slots()}
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for s in data["slots"]:
                state = f"RUNNING ({s['mode']})" if s["running"] else "stopped"
                print(f"{s['slot']:12} port={s['port']} {state:18} cdp={s['cdp_url']} profile={s['profile_dir']}")
        return 0
    if args.cmd == "ensure":
        en_mode = "visible" if args.visible else ("headless" if args.headless else ("headed_bg" if args.headed_bg else default_bg_mode()))
        res = ensure_slot(args.slot, mode=en_mode)
    elif args.cmd == "stop":
        res = stop_slot(args.slot)
    elif args.cmd == "visible":
        res = switch_mode(args.slot, "visible")
    elif args.cmd == "headless":
        res = switch_mode(args.slot, "headless")
    elif args.cmd == "headed_bg":
        res = switch_mode(args.slot, "headed_bg")
    elif args.cmd == "front":
        res = bring_to_front(args.slot)
    elif args.cmd == "park":
        res = park_background(args.slot)
    elif args.cmd == "reset":
        res = reset_profile(args.slot)
    elif args.cmd == "tabs":
        res = get_slot_status(args.slot)
    elif args.cmd == "group-list":
        res = list_tab_groups(args.slot)
    elif args.cmd == "group-open":
        res = open_group_tab(
            args.slot,
            args.group,
            args.url,
            color=args.color,
            agent=args.agent,
            line=args.line or os.environ.get("APLIOT_LINE", ""),
            owner=args.owner,
            ttl=args.ttl,
            activate=args.activate,
        )
    elif args.cmd == "lease-acquire":
        res = acquire_tab_lease(args.slot, args.target_id, args.owner, ttl=args.ttl)
    elif args.cmd == "lease-heartbeat":
        res = heartbeat_tab_lease(args.slot, args.target_id, args.owner, args.generation, ttl=args.ttl)
    elif args.cmd == "lease-release":
        res = release_tab_lease(args.slot, args.target_id, owner=args.owner, generation=args.generation)
    elif args.cmd == "goto":
        res = navigate(args.slot, args.url)
    elif args.cmd == "shot":
        if args.png:
            relay = _get_relay(args.slot)
            raw_img, w, h = relay.capture_png_frame()
        else:
            raw_img, w, h = capture_frame(args.slot)
        out_p = Path(args.out).expanduser()
        out_p.write_bytes(raw_img)
        print(json.dumps({"ok": True, "path": str(out_p), "bytes": len(raw_img), "width": w, "height": h}, ensure_ascii=False))
        return 0
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
