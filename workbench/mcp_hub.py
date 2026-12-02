"""Unified Veeco MCP Registry, Multi-CLI Discovery, Scoped Hub Pool, and Write-Gate."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None

from .store import Problem, Store, now

SERVERS_META_KEY = "mcp_hub:servers"
POLICY_META_KEY = "mcp_hub:policy"
AUDIT_META_KEY = "mcp_hub:audit"
SECRETS_FILENAME = "mcp_secrets.json"
MAX_AUDIT_ENTRIES = 120
POOL_IDLE_TTL_SEC = 300

DEFAULT_POLICY = {
    "isolate_cli_mcp": True,
    "passthrough_native_cli": False,
    "auto_discover": True,
    "default_access_mode": "confirm_write",
}

VALID_TRANSPORTS = frozenset({"stdio", "http"})
VALID_SCOPES = frozenset({"global", "lines"})
VALID_ACCESS_MODES = frozenset({"read_only", "confirm_write", "full"})
VALID_LOAD_POLICIES = frozenset({"always", "on_demand"})
VALID_STAGES = frozenset({"discovered", "authorized", "healthy", "verified"})
VALID_HEALTH = frozenset({"unknown", "ok", "auth_required", "error", "disabled"})

_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_SECRET_KEY_RE = re.compile(
    r"(?:auth|token|key|secret|password|passwd|credential|cookie|bearer|private)",
    re.I,
)
_MUTATING_TOOL_RE = re.compile(
    r"(?:^|[_\-./:])(?:create|update|delete|remove|destroy|drop|write|edit|patch|put|post|"
    r"send|publish|deploy|pay|charge|transfer|refund|exec|execute|run|approve|reject|"
    r"revoke|cancel|submit|mutate|modify|set|add|insert|upload|merge|push|commit|kill|"
    r"restart|start|stop|click|type|fill|press|drag|move)(?:$|[_\-./:])",
    re.I,
)
_PRIVATE_HOST_IDS = frozenset({"codex_app", "node_repl"})
_PRIVATE_HOST_CMD_RE = re.compile(
    r"(?:SkyComputerUseClient|cua_node/bin/node_repl|codex-app-tools|launch_codex_app_tools_mcp)",
    re.I,
)

# Runtime loopback bridge info (populated when workbench.server starts).
_RUNTIME_HUB_LOCK = threading.Lock()
_RUNTIME_HUB_INFO: dict[str, str] = {"url": "", "token": ""}


def set_runtime_hub_endpoint(url: str, token: str) -> None:
    """Register the live in-process Veeco HTTP Hub bridge endpoint for stdio shims."""
    with _RUNTIME_HUB_LOCK:
        _RUNTIME_HUB_INFO["url"] = str(url or "").strip()
        _RUNTIME_HUB_INFO["token"] = str(token or "").strip()


def get_runtime_hub_endpoint() -> tuple[str, str]:
    with _RUNTIME_HUB_LOCK:
        return (_RUNTIME_HUB_INFO.get("url") or "", _RUNTIME_HUB_INFO.get("token") or "")


def ensure_runtime_hub_token() -> str:
    with _RUNTIME_HUB_LOCK:
        tok = _RUNTIME_HUB_INFO.get("token") or ""
        if not tok:
            tok = secrets.token_urlsafe(24)
            _RUNTIME_HUB_INFO["token"] = tok
        return tok


def scan_home(home_dir: Path | str | None = None) -> Path:
    """Resolve user home directory, honoring APLIOT_MCP_SCAN_HOME for test isolation."""
    if home_dir is not None:
        return Path(home_dir).expanduser()
    override = str(os.environ.get("APLIOT_MCP_SCAN_HOME") or "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home()


def _slugify(raw: str) -> str:
    s = _SLUG_RE.sub("_", str(raw or "").strip().lower()).strip("_-")
    return s[:48] if s else ""


def _is_secret_key(key: str) -> bool:
    return bool(_SECRET_KEY_RE.search(str(key or "")))


def _mask_secret(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:3]}…{s[-3:]}"


def _secrets_path(store_root: Path | str | None) -> Path | None:
    if store_root is None:
        return None
    return Path(store_root) / SECRETS_FILENAME


def _read_secrets(store_root: Path | str | None) -> dict[str, dict[str, dict[str, str]]]:
    p = _secrets_path(store_root)
    if p is None or not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            out: dict[str, dict[str, dict[str, str]]] = {}
            for sid, bucket in raw.items():
                if not isinstance(bucket, dict):
                    continue
                hdrs = {str(k): str(v) for k, v in (bucket.get("headers") or {}).items() if str(k).strip() and str(v).strip()}
                envs = {str(k): str(v) for k, v in (bucket.get("env") or {}).items() if str(k).strip() and str(v).strip()}
                if hdrs or envs:
                    out[str(sid)] = {"headers": hdrs, "env": envs}
            return out
    except (OSError, ValueError, TypeError):
        pass
    return {}


def _write_secrets(store_root: Path | str | None, data: dict[str, dict[str, dict[str, str]]]) -> None:
    p = _secrets_path(store_root)
    if p is None:
        return
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".mcp_secrets_", suffix=".tmp", dir=str(p.parent))
    try:
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False, indent=2)
        os.replace(tmp_name, p)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def get_policy(db) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (POLICY_META_KEY,)).fetchone()
    parsed = {}
    if row and row["value"]:
        try:
            raw = json.loads(row["value"])
            if isinstance(raw, dict):
                parsed = raw
        except (ValueError, TypeError):
            parsed = {}
    out = dict(DEFAULT_POLICY)
    out["isolate_cli_mcp"] = bool(parsed.get("isolate_cli_mcp", True))
    out["passthrough_native_cli"] = bool(parsed.get("passthrough_native_cli", False))
    out["auto_discover"] = bool(parsed.get("auto_discover", True))
    dam = str(parsed.get("default_access_mode") or DEFAULT_POLICY["default_access_mode"]).strip()
    out["default_access_mode"] = dam if dam in VALID_ACCESS_MODES else DEFAULT_POLICY["default_access_mode"]
    return out


def save_policy(db, patch: dict) -> dict:
    cur = get_policy(db)
    if "isolate_cli_mcp" in patch:
        cur["isolate_cli_mcp"] = bool(patch["isolate_cli_mcp"])
    if "passthrough_native_cli" in patch:
        cur["passthrough_native_cli"] = bool(patch["passthrough_native_cli"])
        if cur["passthrough_native_cli"]:
            cur["isolate_cli_mcp"] = False
    if "auto_discover" in patch:
        cur["auto_discover"] = bool(patch["auto_discover"])
    if "default_access_mode" in patch:
        dam = str(patch["default_access_mode"] or "").strip()
        if dam not in VALID_ACCESS_MODES:
            raise Problem("无效的默认访问模式")
        cur["default_access_mode"] = dam
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (POLICY_META_KEY, json.dumps(cur, ensure_ascii=False)),
    )
    return cur


def _load_raw_servers(db) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (SERVERS_META_KEY,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict) and str(x.get("id") or "").strip()]
    except (ValueError, TypeError):
        pass
    return []


def _save_raw_servers(db, items: list[dict]) -> None:
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (SERVERS_META_KEY, json.dumps(items, ensure_ascii=False)),
    )


def _normalize_tools_cache(raw_tools: list | None) -> list[dict]:
    out: list[dict] = []
    for item in raw_tools or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        ann = item.get("annotations") if isinstance(item.get("annotations"), dict) else {}
        ro_hint = item.get("read_only_hint")
        if ro_hint is None and "readOnlyHint" in ann:
            ro_hint = bool(ann.get("readOnlyHint"))
        destr_hint = item.get("destructive_hint")
        if destr_hint is None and "destructiveHint" in ann:
            destr_hint = bool(ann.get("destructiveHint"))
        schema = item.get("inputSchema") if isinstance(item.get("inputSchema"), dict) else {"type": "object", "properties": {}}
        out.append({
            "name": name[:120],
            "description": str(item.get("description") or "").strip()[:512],
            "inputSchema": schema,
            "read_only_hint": ro_hint if isinstance(ro_hint, bool) else None,
            "destructive_hint": destr_hint if isinstance(destr_hint, bool) else None,
        })
    return out[:200]


def _normalize_server_entry(raw: dict) -> dict:
    sid = _slugify(raw.get("id") or raw.get("name") or "")
    if not sid:
        sid = f"mcp_{secrets.token_hex(4)}"
    transport = str(raw.get("transport") or ("http" if raw.get("url") else "stdio")).strip().lower()
    if transport not in VALID_TRANSPORTS:
        transport = "http" if raw.get("url") else "stdio"
    scope = str(raw.get("scope") or "global").strip().lower()
    if scope not in VALID_SCOPES:
        scope = "global"
    lines_raw = raw.get("lines") if isinstance(raw.get("lines"), list) else []
    lines = sorted({str(x).strip() for x in lines_raw if str(x).strip()})
    access_mode = str(raw.get("access_mode") or "confirm_write").strip().lower()
    if access_mode not in VALID_ACCESS_MODES:
        access_mode = "confirm_write"
    load_policy = str(raw.get("load_policy") or "always").strip().lower()
    if load_policy not in VALID_LOAD_POLICIES:
        load_policy = "always"
    engines_raw = raw.get("engines") if isinstance(raw.get("engines"), list) else []
    engines = sorted({str(x).strip().lower() for x in engines_raw if str(x).strip()})
    stage = str(raw.get("stage") or "discovered").strip().lower()
    if stage not in VALID_STAGES:
        stage = "discovered"
    health = str(raw.get("health_status") or "unknown").strip().lower()
    if health not in VALID_HEALTH:
        health = "unknown"
    args_raw = raw.get("args") if isinstance(raw.get("args"), list) else []
    args = [str(a) for a in args_raw if a is not None]
    env_raw = raw.get("env") if isinstance(raw.get("env"), dict) else {}
    env_clean = {str(k).strip(): str(v) for k, v in env_raw.items() if str(k).strip() and not _is_secret_key(k)}
    hdr_raw = raw.get("headers") if isinstance(raw.get("headers"), dict) else {}
    hdr_clean = {str(k).strip(): str(v) for k, v in hdr_raw.items() if str(k).strip() and not _is_secret_key(k)}
    return {
        "id": sid,
        "name": str(raw.get("name") or sid).strip()[:80] or sid,
        "transport": transport,
        "command": str(raw.get("command") or "").strip()[:300],
        "args": args[:64],
        "cwd": str(raw.get("cwd") or "").strip()[:300],
        "url": str(raw.get("url") or "").strip()[:500],
        "bearer_token_env_var": str(raw.get("bearer_token_env_var") or "").strip()[:120],
        "env": env_clean,
        "headers": hdr_clean,
        "enabled": bool(raw.get("enabled", False)),
        "scope": scope,
        "lines": lines,
        "access_mode": access_mode,
        "load_policy": load_policy,
        "engines": engines,
        "source": str(raw.get("source") or "manual").strip()[:32],
        "stage": stage,
        "health_status": health,
        "last_error": str(raw.get("last_error") or "").strip()[:260],
        "last_checked": int(raw.get("last_checked") or 0),
        "verified_at": int(raw.get("verified_at") or 0),
        "tools_cache": _normalize_tools_cache(raw.get("tools_cache")),
        "private_host_only": bool(raw.get("private_host_only", False)),
        "updated": int(raw.get("updated") or now()),
    }


def _public_server_view(entry: dict, secrets_map: dict) -> dict:
    sid = entry["id"]
    sec = secrets_map.get(sid) or {}
    sec_hdrs = sec.get("headers") or {}
    sec_envs = sec.get("env") or {}
    has_bearer_env = bool(entry.get("bearer_token_env_var") and os.environ.get(entry["bearer_token_env_var"]))
    has_auth = bool(sec_hdrs or has_bearer_env) if entry["transport"] == "http" else True
    return {
        **entry,
        "secret_header_keys": sorted(sec_hdrs.keys()),
        "secret_header_hints": {k: _mask_secret(v) for k, v in sec_hdrs.items()},
        "secret_env_keys": sorted(sec_envs.keys()),
        "secret_env_hints": {k: _mask_secret(v) for k, v in sec_envs.items()},
        "has_secrets": bool(sec_hdrs or sec_envs),
        "has_auth": has_auth,
        "tool_count": len(entry.get("tools_cache") or []),
    }


def list_audit(db, *, limit: int = 40) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (AUDIT_META_KEY,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)][: max(1, min(limit, MAX_AUDIT_ENTRIES))]
    except (ValueError, TypeError):
        pass
    return []


def record_audit(
    db,
    *,
    line: str,
    task_id: str,
    runner: str,
    server_id: str,
    tool: str,
    ok: bool,
    duration_ms: int,
    detail: str = "",
) -> None:
    cur = list_audit(db, limit=MAX_AUDIT_ENTRIES)
    rec = {
        "ts": now(),
        "line": str(line or "personal").strip()[:64],
        "task_id": str(task_id or "").strip()[:64],
        "runner": str(runner or "").strip()[:48],
        "server_id": str(server_id or "").strip()[:64],
        "tool": str(tool or "").strip()[:120],
        "ok": bool(ok),
        "duration_ms": max(0, int(duration_ms or 0)),
        "detail": str(detail or "").strip()[:220],
    }
    nxt = [rec, *cur][:MAX_AUDIT_ENTRIES]
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (AUDIT_META_KEY, json.dumps(nxt, ensure_ascii=False)),
    )


def list_servers(db, store_root: Path | str | None = None, *, include_audit: bool = False) -> dict:
    raw_items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
    sec_map = _read_secrets(store_root)
    policy = get_policy(db)
    views = [_public_server_view(item, sec_map) for item in raw_items]
    views.sort(key=lambda x: (0 if x["enabled"] else 1, 1 if x["private_host_only"] else 0, x["name"].lower()))
    active_count = sum(1 for x in views if x["enabled"] and not x["private_host_only"])
    healthy_count = sum(1 for x in views if x["enabled"] and x["health_status"] == "ok")
    auth_warn_count = sum(1 for x in views if x["enabled"] and x["health_status"] == "auth_required")
    out = {
        "servers": views,
        "policy": policy,
        "summary": {
            "total": len(views),
            "enabled": active_count,
            "healthy": healthy_count,
            "auth_required": auth_warn_count,
            "discovered": sum(1 for x in views if not x["enabled"] and not x["private_host_only"]),
        },
    }
    if include_audit:
        out["audit"] = list_audit(db, limit=30)
    return out


def _is_private_host_server(sid: str, command: str = "", args: list[str] | None = None) -> bool:
    if sid in _PRIVATE_HOST_IDS:
        return True
    joined = " ".join([str(command or ""), *[str(a) for a in (args or [])]])
    return bool(_PRIVATE_HOST_CMD_RE.search(joined))


def _scan_codex_config(home: Path) -> list[tuple[dict, dict, dict]]:
    """Return list of (entry_dict, secret_headers, secret_env) from ~/.codex/config.toml."""
    cfg = home / ".codex" / "config.toml"
    if not cfg.is_file() or tomllib is None:
        return []
    try:
        parsed = tomllib.loads(cfg.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return []
    mcps = parsed.get("mcp_servers")
    if not isinstance(mcps, dict):
        return []
    found: list[tuple[dict, dict, dict]] = []
    for raw_name, spec in mcps.items():
        if not isinstance(spec, dict):
            continue
        sid = _slugify(raw_name)
        if not sid:
            continue
        url = str(spec.get("url") or "").strip()
        cmd = str(spec.get("command") or "").strip()
        args = [str(a) for a in (spec.get("args") or [])] if isinstance(spec.get("args"), list) else []
        cwd = str(spec.get("cwd") or "").strip()
        bearer_env = str(spec.get("bearer_token_env_var") or "").strip()
        raw_hdrs = spec.get("http_headers") if isinstance(spec.get("http_headers"), dict) else {}
        raw_env = spec.get("env") if isinstance(spec.get("env"), dict) else {}
        clean_hdrs, sec_hdrs = {}, {}
        for k, v in raw_hdrs.items():
            ks, vs = str(k).strip(), str(v)
            if not ks or not vs:
                continue
            if _is_secret_key(ks):
                sec_hdrs[ks] = vs
            else:
                clean_hdrs[ks] = vs
        clean_env, sec_env = {}, {}
        for k, v in raw_env.items():
            ks, vs = str(k).strip(), str(v)
            if not ks or not vs:
                continue
            if _is_secret_key(ks):
                sec_env[ks] = vs
            else:
                clean_env[ks] = vs
        transport = "http" if url else "stdio"
        if transport == "stdio" and not cmd:
            continue
        priv = _is_private_host_server(sid, cmd, args)
        has_http_auth = bool(sec_hdrs or (bearer_env and os.environ.get(bearer_env)))
        if transport == "http" and not has_http_auth:
            stage, health, err = "discovered", "auth_required", "需配置认证 Token 或请求头后启用"
        elif transport == "http" and has_http_auth:
            stage, health, err = "authorized", "unknown", ""
        else:
            stage, health, err = "discovered", "unknown", ""
        entry = _normalize_server_entry({
            "id": sid,
            "name": str(raw_name).strip(),
            "transport": transport,
            "command": cmd,
            "args": args,
            "cwd": cwd,
            "url": url,
            "bearer_token_env_var": bearer_env,
            "env": clean_env,
            "headers": clean_hdrs,
            "enabled": False,
            "scope": "global",
            "lines": [],
            "access_mode": "confirm_write",
            "load_policy": "always",
            "source": "codex",
            "stage": stage,
            "health_status": health,
            "last_error": err,
            "private_host_only": priv,
        })
        found.append((entry, sec_hdrs, sec_env))
    return found


def _scan_json_mcp_file(path: Path, source: str) -> list[tuple[dict, dict, dict]]:
    if not path.is_file():
        return []
    try:
        parsed = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return []
    if not isinstance(parsed, dict):
        return []
    buckets: list[dict] = []
    if isinstance(parsed.get("mcpServers"), dict):
        buckets.append(parsed["mcpServers"])
    # Claude ~/.claude.json also stores per-project mcpServers under projects.<path>.mcpServers
    if isinstance(parsed.get("projects"), dict):
        for pcfg in parsed["projects"].values():
            if isinstance(pcfg, dict) and isinstance(pcfg.get("mcpServers"), dict):
                buckets.append(pcfg["mcpServers"])
    found: list[tuple[dict, dict, dict]] = []
    seen_ids: set[str] = set()
    for mcps in buckets:
        for raw_name, spec in mcps.items():
            if not isinstance(spec, dict):
                continue
            sid = _slugify(raw_name)
            if not sid or sid in seen_ids:
                continue
            seen_ids.add(sid)
            url = str(spec.get("url") or spec.get("serverUrl") or spec.get("httpUrl") or "").strip()
            cmd = str(spec.get("command") or "").strip()
            args = [str(a) for a in (spec.get("args") or [])] if isinstance(spec.get("args"), list) else []
            cwd = str(spec.get("cwd") or "").strip()
            raw_hdrs = spec.get("headers") if isinstance(spec.get("headers"), dict) else {}
            raw_env = spec.get("env") if isinstance(spec.get("env"), dict) else {}
            clean_hdrs, sec_hdrs = {}, {}
            for k, v in raw_hdrs.items():
                ks, vs = str(k).strip(), str(v)
                if not ks or not vs:
                    continue
                if _is_secret_key(ks):
                    sec_hdrs[ks] = vs
                else:
                    clean_hdrs[ks] = vs
            clean_env, sec_env = {}, {}
            for k, v in raw_env.items():
                ks, vs = str(k).strip(), str(v)
                if not ks or not vs:
                    continue
                if _is_secret_key(ks):
                    sec_env[ks] = vs
                else:
                    clean_env[ks] = vs
            transport = "http" if url else "stdio"
            if transport == "stdio" and not cmd:
                continue
            priv = _is_private_host_server(sid, cmd, args)
            if transport == "http" and not sec_hdrs:
                stage, health, err = "discovered", "auth_required", "需配置认证 Token 或请求头后启用"
            elif transport == "http":
                stage, health, err = "authorized", "unknown", ""
            else:
                stage, health, err = "discovered", "unknown", ""
            entry = _normalize_server_entry({
                "id": sid,
                "name": str(raw_name).strip(),
                "transport": transport,
                "command": cmd,
                "args": args,
                "cwd": cwd,
                "url": url,
                "env": clean_env,
                "headers": clean_hdrs,
                "enabled": False,
                "scope": "global",
                "lines": [],
                "access_mode": "confirm_write",
                "load_policy": "always",
                "source": source,
                "stage": stage,
                "health_status": health,
                "last_error": err,
                "private_host_only": priv,
            })
            found.append((entry, sec_hdrs, sec_env))
    return found


def discover_local_mcps(
    db,
    store_root: Path | str | None = None,
    *,
    home_dir: Path | str | None = None,
    persist: bool = True,
) -> dict:
    """Scan local Codex / Claude / Gemini MCP configs and non-destructively merge into Veeco Registry."""
    home = scan_home(home_dir)
    candidates: list[tuple[dict, dict, dict]] = []
    candidates.extend(_scan_codex_config(home))
    candidates.extend(_scan_json_mcp_file(home / ".claude.json", "claude"))
    candidates.extend(_scan_json_mcp_file(home / ".claude" / "settings.json", "claude"))
    candidates.extend(_scan_json_mcp_file(home / ".gemini" / "antigravity" / "mcp_config.json", "gemini"))
    candidates.extend(_scan_json_mcp_file(home / ".gemini" / "settings.json", "gemini"))

    existing_list = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
    by_id = {x["id"]: x for x in existing_list}
    sec_map = _read_secrets(store_root)
    sec_dirty = False
    added: list[str] = []
    updated: list[str] = []

    for entry, sec_hdrs, sec_env in candidates:
        sid = entry["id"]
        if sid in ("veeco_hub", "apliot"):
            continue
        if sid not in by_id:
            by_id[sid] = entry
            added.append(sid)
            if sec_hdrs or sec_env:
                sec_map[sid] = {"headers": dict(sec_hdrs), "env": dict(sec_env)}
                sec_dirty = True
        else:
            cur = by_id[sid]
            # Keep user policy/scope/enabled untouched; fill missing transport fields if empty.
            changed = False
            if cur["transport"] == "http" and not cur["url"] and entry["url"]:
                cur["url"] = entry["url"]
                changed = True
            if cur["transport"] == "stdio" and not cur["command"] and entry["command"]:
                cur["command"] = entry["command"]
                cur["args"] = entry["args"]
                changed = True
            if not cur["private_host_only"] and entry["private_host_only"]:
                cur["private_host_only"] = True
                cur["enabled"] = False
                changed = True
            if sec_hdrs or sec_env:
                cur_sec = sec_map.setdefault(sid, {"headers": {}, "env": {}})
                for k, v in sec_hdrs.items():
                    if k not in cur_sec["headers"]:
                        cur_sec["headers"][k] = v
                        sec_dirty = True
                for k, v in sec_env.items():
                    if k not in cur_sec["env"]:
                        cur_sec["env"][k] = v
                        sec_dirty = True
            if changed:
                cur["updated"] = now()
                updated.append(sid)

    if persist:
        _save_raw_servers(db, list(by_id.values()))
        if sec_dirty:
            _write_secrets(store_root, sec_map)
    listing = list_servers(db, store_root, include_audit=True)
    return {**listing, "discovered_added": added, "discovered_updated": updated}


def save_server(db, store_root: Path | str | None, payload: dict) -> dict:
    """Create or update a Veeco-managed MCP server entry, storing sensitive keys outside SQLite."""
    if not isinstance(payload, dict):
        raise Problem("请求参数格式错误")
    raw_id = str(payload.get("id") or "").strip()
    name = str(payload.get("name") or raw_id).strip()
    sid = _slugify(raw_id or name)
    if not sid:
        raise Problem("请填写 MCP 名称或有效标识")
    if sid in ("veeco_hub", "apliot"):
        raise Problem("该标识为工作台保留名称")

    items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
    by_id = {x["id"]: x for x in items}
    existing = by_id.get(sid)
    merged = dict(existing) if existing else {
        "id": sid,
        "name": name or sid,
        "source": "manual",
        "stage": "discovered",
        "health_status": "unknown",
    }

    for field_name in ("name", "transport", "command", "cwd", "url", "bearer_token_env_var", "scope", "access_mode", "load_policy"):
        if field_name in payload and payload[field_name] is not None:
            merged[field_name] = payload[field_name]
    if "args" in payload:
        raw_args = payload["args"]
        if isinstance(raw_args, str):
            import shlex
            try:
                merged["args"] = shlex.split(raw_args)
            except ValueError:
                merged["args"] = [a for a in raw_args.split() if a]
        elif isinstance(raw_args, list):
            merged["args"] = [str(a) for a in raw_args if str(a).strip()]
    if "lines" in payload and isinstance(payload["lines"], list):
        merged["lines"] = payload["lines"]
    if "engines" in payload and isinstance(payload["engines"], list):
        merged["engines"] = payload["engines"]
    if "enabled" in payload:
        merged["enabled"] = bool(payload["enabled"])

    entry = _normalize_server_entry(merged)
    if entry["transport"] == "http" and not entry["url"]:
        raise Problem("HTTP MCP 必须填写服务 URL")
    if entry["transport"] == "stdio" and not entry["command"]:
        raise Problem("Stdio MCP 必须填写启动命令（command）")
    if entry["scope"] == "lines" and not entry["lines"]:
        raise Problem("按组织线隔离时请至少选择一条组织线")
    if _is_private_host_server(entry["id"], entry["command"], entry["args"]):
        entry["private_host_only"] = True
        entry["enabled"] = False

    # Handle headers & env secret splitting cleanly
    sec_map = _read_secrets(store_root)
    cur_sec = sec_map.get(sid) or {"headers": {}, "env": {}}
    sec_hdrs = dict(cur_sec.get("headers") or {})
    sec_envs = dict(cur_sec.get("env") or {})
    sec_changed = False

    if isinstance(payload.get("headers"), dict):
        clean_h = {}
        for k, v in payload["headers"].items():
            ks, vs = str(k).strip(), str(v or "").strip()
            if not ks:
                continue
            if _is_secret_key(ks):
                if vs:
                    sec_hdrs[ks] = vs
                    sec_changed = True
            elif vs:
                clean_h[ks] = vs
        entry["headers"] = clean_h
    if isinstance(payload.get("secret_headers"), dict):
        for k, v in payload["secret_headers"].items():
            ks, vs = str(k).strip(), str(v or "").strip()
            if not ks:
                continue
            if vs:
                sec_hdrs[ks] = vs
                sec_changed = True
            elif ks in sec_hdrs and payload.get("clear_empty_secrets"):
                sec_hdrs.pop(ks, None)
                sec_changed = True
    if payload.get("bearer_token"):
        tok = str(payload["bearer_token"]).strip()
        sec_hdrs["Authorization"] = tok if tok.lower().startswith("bearer ") else f"Bearer {tok}"
        sec_changed = True
    if payload.get("clear_secret_headers"):
        for k in payload["clear_secret_headers"]:
            if str(k) in sec_hdrs:
                sec_hdrs.pop(str(k), None)
                sec_changed = True

    if isinstance(payload.get("env"), dict):
        clean_e = {}
        for k, v in payload["env"].items():
            ks, vs = str(k).strip(), str(v or "").strip()
            if not ks:
                continue
            if _is_secret_key(ks):
                if vs:
                    sec_envs[ks] = vs
                    sec_changed = True
            elif vs:
                clean_e[ks] = vs
        entry["env"] = clean_e
    if isinstance(payload.get("secret_env"), dict):
        for k, v in payload["secret_env"].items():
            ks, vs = str(k).strip(), str(v or "").strip()
            if not ks:
                continue
            if vs:
                sec_envs[ks] = vs
                sec_changed = True

    if sec_changed:
        if sec_hdrs or sec_envs:
            sec_map[sid] = {"headers": sec_hdrs, "env": sec_envs}
        else:
            sec_map.pop(sid, None)
        _write_secrets(store_root, sec_map)
        if entry["transport"] == "http" and sec_hdrs and entry["stage"] == "discovered":
            entry["stage"] = "authorized"
        if entry["health_status"] == "auth_required" and sec_hdrs:
            entry["health_status"] = "unknown"
            entry["last_error"] = ""

    entry["updated"] = now()
    by_id[sid] = entry
    _save_raw_servers(db, list(by_id.values()))
    HUB_POOL.evict(sid)
    return {"server": _public_server_view(entry, sec_map), **list_servers(db, store_root, include_audit=True)}


def toggle_server(db, store_root: Path | str | None, server_id: str, enabled: bool) -> dict:
    sid = _slugify(server_id)
    items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
    target = next((x for x in items if x["id"] == sid), None)
    if target is None:
        raise Problem("未找到对应的 MCP 服务", 404)
    if target["private_host_only"] and enabled:
        raise Problem("该 MCP 为宿主私有内部管道，仅由原 CLI 内部使用，无需在 Veeco 启用", 400)
    target["enabled"] = bool(enabled)
    target["updated"] = now()
    _save_raw_servers(db, items)
    if not enabled:
        HUB_POOL.evict(sid)
    return list_servers(db, store_root, include_audit=True)


def delete_server(db, store_root: Path | str | None, server_id: str) -> dict:
    sid = _slugify(server_id)
    items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
    next_items = [x for x in items if x["id"] != sid]
    if len(next_items) == len(items):
        raise Problem("未找到对应的 MCP 服务", 404)
    _save_raw_servers(db, next_items)
    sec_map = _read_secrets(store_root)
    if sid in sec_map:
        sec_map.pop(sid, None)
        _write_secrets(store_root, sec_map)
    HUB_POOL.evict(sid)
    return list_servers(db, store_root, include_audit=True)


class McpAuthRequiredError(Problem):
    def __init__(self, message: str = "远程 MCP 需要认证（HTTP 401/403）"):
        super().__init__(message, 401)


def _server_config_fingerprint(entry: dict, sec_bucket: dict) -> str:
    payload = {
        "transport": entry["transport"],
        "command": entry["command"],
        "args": entry["args"],
        "cwd": entry["cwd"],
        "url": entry["url"],
        "bearer_token_env_var": entry["bearer_token_env_var"],
        "env": entry["env"],
        "headers": entry["headers"],
        "sec": sec_bucket,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


class DownstreamStdioClient:
    """Persistent stdio JSON-RPC 2.0 MCP client supporting both newline and Content-Length framing."""

    def __init__(self, entry: dict, sec_bucket: dict):
        self.entry = entry
        self.sec_bucket = sec_bucket or {}
        self.proc: subprocess.Popen | None = None
        self._req_id = 0
        self._framed = False
        self._lock = threading.Lock()
        self.last_used = time.monotonic()

    def _start_unlocked(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        cmd = str(self.entry.get("command") or "").strip()
        if not cmd:
            raise Problem("Stdio MCP 缺少启动命令", 400)
        resolved = shutil.which(cmd) or cmd
        env = dict(os.environ)
        for k, v in (self.entry.get("env") or {}).items():
            env[str(k)] = str(v)
        for k, v in (self.sec_bucket.get("env") or {}).items():
            env[str(k)] = str(v)
        cwd = str(self.entry.get("cwd") or "").strip() or None
        if cwd and not Path(cwd).expanduser().is_dir():
            cwd = None
        try:
            self.proc = subprocess.Popen(
                [resolved, *(self.entry.get("args") or [])],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
        except OSError as exc:
            raise Problem(f"无法启动 MCP 进程（{cmd}）：{exc}", 502) from exc
        self._req_id = 0
        self._request_unlocked(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "veeco-mcp-hub", "version": "1.0.0"},
            },
            timeout=15.0,
        )
        self._notify_unlocked("notifications/initialized", {})

    def _write_unlocked(self, payload: dict) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise Problem("MCP 进程未启动", 502)
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            if self._framed:
                self.proc.stdin.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
            else:
                self.proc.stdin.write(raw + b"\n")
            self.proc.stdin.flush()
        except BrokenPipeError as exc:
            self.close()
            raise Problem("MCP 管道已断开", 502) from exc

    def _read_message_unlocked(self, deadline: float) -> dict | None:
        if self.proc is None or self.proc.stdout is None:
            return None
        fd = self.proc.stdout.fileno()
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("MCP 响应超时")
            ready, _, _ = select.select([fd], [], [], min(rem, 0.5))
            if not ready:
                if self.proc.poll() is not None:
                    return None
                continue
            line = self.proc.stdout.readline()
            if not line:
                return None
            stripped = line.strip()
            if not stripped:
                continue
            if stripped.startswith(b"{"):
                try:
                    return json.loads(stripped.decode("utf-8", "replace"))
                except ValueError:
                    continue
            if b":" in line:
                headers = {}
                cur = line
                while cur and cur.strip():
                    dec = cur.decode("ascii", "replace")
                    if ":" in dec:
                        k, v = dec.split(":", 1)
                        headers[k.strip().lower()] = v.strip()
                    cur = self.proc.stdout.readline()
                length = int(headers.get("content-length") or "0")
                if length > 0:
                    self._framed = True
                    body = self.proc.stdout.read(length)
                    return json.loads(body.decode("utf-8", "replace"))

    def _notify_unlocked(self, method: str, params: dict) -> None:
        self._write_unlocked({"jsonrpc": "2.0", "method": method, "params": params})

    def _request_unlocked(self, method: str, params: dict, timeout: float = 20.0) -> dict:
        self._req_id += 1
        req_id = self._req_id
        self._write_unlocked({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        deadline = time.monotonic() + float(timeout)
        while True:
            try:
                msg = self._read_message_unlocked(deadline)
            except TimeoutError as exc:
                self.close()
                raise Problem(f"MCP 调用超时（{method}）", 504) from exc
            if msg is None:
                err_tail = ""
                if self.proc is not None and self.proc.stderr is not None:
                    try:
                        err_tail = self.proc.stderr.read(800).decode("utf-8", "replace").strip()
                    except OSError:
                        err_tail = ""
                self.close()
                raise Problem(f"MCP 进程提前退出" + (f"：{err_tail[:180]}" if err_tail else ""), 502)
            if not isinstance(msg, dict) or msg.get("id") != req_id:
                continue
            if "error" in msg:
                err = msg["error"]
                emsg = err.get("message") if isinstance(err, dict) else str(err)
                raise Problem(f"MCP 错误：{emsg or err}", 502)
            self.last_used = time.monotonic()
            return msg.get("result") or {}

    def list_tools(self, timeout: float = 15.0) -> list[dict]:
        with self._lock:
            self._start_unlocked()
            res = self._request_unlocked("tools/list", {}, timeout=timeout)
            return list(res.get("tools") or [])

    def call_tool(self, name: str, arguments: dict | None = None, timeout: float = 30.0) -> dict:
        with self._lock:
            self._start_unlocked()
            return self._request_unlocked(
                "tools/call",
                {"name": name, "arguments": arguments if isinstance(arguments, dict) else {}},
                timeout=timeout,
            )

    def close(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is None:
            return
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except OSError:
                    pass
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
        except OSError:
            pass


class DownstreamHttpClient:
    """Streamable HTTP / JSON-RPC HTTP MCP client with session tracking and 401 AuthRequired detection."""

    def __init__(self, entry: dict, sec_bucket: dict):
        self.entry = entry
        self.sec_bucket = sec_bucket or {}
        self._req_id = 0
        self._session_id = ""
        self._initialized = False
        self._lock = threading.Lock()
        self.last_used = time.monotonic()

    def _build_headers(self) -> dict[str, str]:
        hdrs = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "Veeco-MCP-Hub/1.0",
        }
        for k, v in (self.entry.get("headers") or {}).items():
            hdrs[str(k)] = str(v)
        for k, v in (self.sec_bucket.get("headers") or {}).items():
            hdrs[str(k)] = str(v)
        b_env = str(self.entry.get("bearer_token_env_var") or "").strip()
        if b_env and "Authorization" not in hdrs:
            tok = (os.environ.get(b_env) or "").strip()
            if tok:
                hdrs["Authorization"] = f"Bearer {tok}"
        if self._session_id:
            hdrs["Mcp-Session-Id"] = self._session_id
        return hdrs

    def _parse_http_body(self, raw_bytes: bytes, content_type: str, expected_id: int | None) -> dict:
        text = raw_bytes.decode("utf-8", "replace").strip()
        if not text:
            return {}
        if "text/event-stream" in content_type.lower() or text.startswith("event:") or text.startswith("data:"):
            last_obj: dict = {}
            for line in text.splitlines():
                ln = line.strip()
                if not ln.startswith("data:"):
                    continue
                payload_str = ln[5:].strip()
                if not payload_str or payload_str == "[DONE]":
                    continue
                try:
                    obj = json.loads(payload_str)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    last_obj = obj
                    if expected_id is not None and obj.get("id") == expected_id:
                        return obj
            return last_obj
        return json.loads(text)

    def _post_unlocked(self, payload: dict, timeout: float = 15.0) -> dict:
        url = str(self.entry.get("url") or "").strip()
        if not url:
            raise Problem("HTTP MCP 缺少 URL", 400)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=self._build_headers(), method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                sid_hdr = resp.headers.get("Mcp-Session-Id") or resp.headers.get("mcp-session-id")
                if sid_hdr:
                    self._session_id = str(sid_hdr).strip()
                ctype = str(resp.headers.get("Content-Type") or "application/json")
                raw = resp.read()
                if resp.status == 202 or not raw.strip():
                    return {}
                return self._parse_http_body(raw, ctype, payload.get("id"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise McpAuthRequiredError(f"远程 MCP 需要登录或配置认证（HTTP {exc.code}）") from exc
            detail = ""
            try:
                detail = exc.read(300).decode("utf-8", "replace").strip()
            except Exception:
                pass
            raise Problem(f"HTTP MCP 请求失败（HTTP {exc.code}）" + (f"：{detail[:140]}" if detail else ""), 502) from exc
        except urllib.error.URLError as exc:
            raise Problem(f"无法连接远程 MCP：{exc.reason}", 502) from exc

    def _ensure_init_unlocked(self, timeout: float = 15.0) -> None:
        if self._initialized:
            return
        self._req_id += 1
        msg = self._post_unlocked(
            {
                "jsonrpc": "2.0",
                "id": self._req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "veeco-mcp-hub", "version": "1.0.0"},
                },
            },
            timeout=timeout,
        )
        if isinstance(msg, dict) and "error" in msg:
            err = msg["error"]
            emsg = err.get("message") if isinstance(err, dict) else str(err)
            if "auth" in str(emsg).lower() or "unauthorized" in str(emsg).lower():
                raise McpAuthRequiredError(str(emsg))
            raise Problem(f"HTTP MCP 初始化失败：{emsg}", 502)
        try:
            self._post_unlocked({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, timeout=5.0)
        except Exception:
            pass
        self._initialized = True

    def list_tools(self, timeout: float = 15.0) -> list[dict]:
        with self._lock:
            self._ensure_init_unlocked(timeout=timeout)
            self._req_id += 1
            msg = self._post_unlocked({"jsonrpc": "2.0", "id": self._req_id, "method": "tools/list", "params": {}}, timeout=timeout)
            if isinstance(msg, dict) and "error" in msg:
                err = msg["error"]
                raise Problem(f"HTTP MCP tools/list 失败：{err.get('message') if isinstance(err, dict) else err}", 502)
            self.last_used = time.monotonic()
            res = msg.get("result") if isinstance(msg, dict) else {}
            return list((res or {}).get("tools") or [])

    def call_tool(self, name: str, arguments: dict | None = None, timeout: float = 30.0) -> dict:
        with self._lock:
            self._ensure_init_unlocked(timeout=min(timeout, 15.0))
            self._req_id += 1
            msg = self._post_unlocked(
                {
                    "jsonrpc": "2.0",
                    "id": self._req_id,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": arguments if isinstance(arguments, dict) else {}},
                },
                timeout=timeout,
            )
            if isinstance(msg, dict) and "error" in msg:
                err = msg["error"]
                raise Problem(f"HTTP MCP 工具调用失败：{err.get('message') if isinstance(err, dict) else err}", 502)
            self.last_used = time.monotonic()
            return (msg.get("result") if isinstance(msg, dict) else {}) or {}

    def close(self) -> None:
        self._initialized = False
        self._session_id = ""


class McpHubPool:
    """Process-wide warm pool of downstream MCP clients with idle cleanup and fault isolation."""

    def __init__(self):
        self._lock = threading.Lock()
        self._clients: dict[str, tuple[str, DownstreamStdioClient | DownstreamHttpClient]] = {}

    def _get_client(self, entry: dict, sec_bucket: dict):
        sid = entry["id"]
        fp = _server_config_fingerprint(entry, sec_bucket)
        old_client = None
        with self._lock:
            self._reap_idle_unlocked()
            cur = self._clients.get(sid)
            if cur is not None and cur[0] == fp:
                cur[1].last_used = time.monotonic()
                return cur[1]
            if cur is not None:
                old_client = cur[1]
            client = DownstreamHttpClient(entry, sec_bucket) if entry["transport"] == "http" else DownstreamStdioClient(entry, sec_bucket)
            self._clients[sid] = (fp, client)
        if old_client is not None:
            try:
                old_client.close()
            except Exception:
                pass
        return client

    def _reap_idle_unlocked(self) -> None:
        cutoff = time.monotonic() - POOL_IDLE_TTL_SEC
        stale = [sid for sid, (_, cli) in self._clients.items() if cli.last_used < cutoff]
        for sid in stale:
            _, cli = self._clients.pop(sid, ("", None))
            if cli is not None:
                try:
                    cli.close()
                except Exception:
                    pass

    def list_tools(self, entry: dict, sec_bucket: dict, *, timeout: float = 15.0) -> list[dict]:
        client = self._get_client(entry, sec_bucket)
        return client.list_tools(timeout=timeout)

    def call_tool(self, entry: dict, sec_bucket: dict, tool_name: str, arguments: dict | None = None, *, timeout: float = 30.0) -> dict:
        client = self._get_client(entry, sec_bucket)
        return client.call_tool(tool_name, arguments, timeout=timeout)

    def evict(self, server_id: str) -> None:
        sid = _slugify(server_id)
        with self._lock:
            item = self._clients.pop(sid, None)
        if item is not None:
            try:
                item[1].close()
            except Exception:
                pass

    def close_all(self) -> None:
        with self._lock:
            items = list(self._clients.values())
            self._clients.clear()
        for _, cli in items:
            try:
                cli.close()
            except Exception:
                pass


HUB_POOL = McpHubPool()


def probe_server(store: Store, server_id: str, *, timeout: float = 12.0) -> dict:
    """Health-check one MCP server outside SQLite tx, then persist status & cached tool descriptors."""
    sid = _slugify(server_id)
    with store.tx() as db:
        items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
        target = next((x for x in items if x["id"] == sid), None)
        if target is None:
            raise Problem("未找到对应的 MCP 服务", 404)
        sec_map = _read_secrets(store.root)
        sec_bucket = sec_map.get(sid) or {}

    t0 = time.monotonic()
    if target["private_host_only"]:
        health, err, tools_cache, next_stage = "disabled", "宿主私有内部管道，跳过 Hub 探测", [], target["stage"]
    else:
        try:
            raw_tools = HUB_POOL.list_tools(target, sec_bucket, timeout=timeout)
            tools_cache = _normalize_tools_cache(raw_tools)
            health = "ok"
            err = ""
            next_stage = "verified" if target["stage"] == "verified" else "healthy"
        except McpAuthRequiredError as exc:
            tools_cache = target.get("tools_cache") or []
            health = "auth_required"
            err = str(exc)
            next_stage = "discovered"
        except Exception as exc:
            tools_cache = target.get("tools_cache") or []
            health = "error"
            err = str(exc)[:240]
            next_stage = target["stage"]

    ms = int((time.monotonic() - t0) * 1000)
    with store.tx() as db:
        items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
        for it in items:
            if it["id"] == sid:
                it["health_status"] = health
                it["last_error"] = err
                it["last_checked"] = now()
                it["tools_cache"] = tools_cache
                it["stage"] = next_stage
                it["updated"] = now()
                break
        _save_raw_servers(db, items)
        listing = list_servers(db, store.root, include_audit=True)
    return {"probed_id": sid, "ok": health == "ok", "health_status": health, "ms": ms, "error": err, **listing}


def probe_all_servers(store: Store, *, enabled_only: bool = True, timeout: float = 10.0) -> dict:
    with store.tx() as db:
        items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
    targets = [
        x["id"]
        for x in items
        if not x["private_host_only"] and (x["enabled"] or not enabled_only)
    ]
    results = []
    for sid in targets:
        res = probe_server(store, sid, timeout=timeout)
        results.append({"id": sid, "ok": res["ok"], "health_status": res["health_status"], "ms": res["ms"], "error": res["error"]})
    with store.tx() as db:
        listing = list_servers(db, store.root, include_audit=True)
    return {"results": results, **listing}


def _engine_matches(engines: list[str], runner: str) -> bool:
    if not engines:
        return True
    r = str(runner or "").strip().lower()
    if not r:
        return True
    norm = "model" if r.startswith("model:") else ("cli" if r.startswith("cli:") else r)
    return (r in engines) or (norm in engines)


def _prompt_mentions_server(prompt_text: str, entry: dict) -> bool:
    if not prompt_text:
        return False
    low = prompt_text.lower()
    sid = entry["id"].lower()
    name = entry["name"].lower()
    return (f"@mcp:{sid}" in low) or (f"@{sid}" in low) or (name and f"@{name}" in low)


def resolve_servers_for_context(
    db,
    *,
    line: str = "",
    exec_mode: str = "full",
    runner: str = "",
    prompt_text: str = "",
) -> tuple[list[dict], list[dict]]:
    """Return (direct_servers, on_demand_servers) authorized for this line/mode/runner."""
    items = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
    clean_line = str(line or "").strip()
    mode = str(exec_mode or "full").strip().lower()
    direct: list[dict] = []
    on_demand: list[dict] = []
    for it in items:
        if not it["enabled"] or it["private_host_only"]:
            continue
        if it["health_status"] == "auth_required":
            continue
        if it["scope"] == "lines":
            if not clean_line or clean_line not in it["lines"]:
                continue
        if not _engine_matches(it["engines"], runner):
            continue
        if mode == "sandbox" and it["access_mode"] != "read_only":
            continue
        if it["load_policy"] == "on_demand" and not _prompt_mentions_server(prompt_text, it):
            on_demand.append(it)
        else:
            direct.append(it)
    return direct, on_demand


def make_hub_tool_name(server_id: str, tool_name: str) -> str:
    s_part = re.sub(r"[^A-Za-z0-9_-]", "_", str(server_id or "")).strip("_")[:24] or "srv"
    t_part = re.sub(r"[^A-Za-z0-9_-]", "_", str(tool_name or "")).strip("_")[:34] or "tool"
    return f"mcp__{s_part}__{t_part}"


def is_mutating_tool(tool_name: str, tool_meta: dict | None = None) -> bool:
    meta = tool_meta if isinstance(tool_meta, dict) else {}
    if meta.get("read_only_hint") is True:
        return False
    if meta.get("destructive_hint") is True:
        return True
    return bool(_MUTATING_TOOL_RE.search(str(tool_name or "")))


def list_hub_tools(
    store: Store,
    *,
    line: str = "",
    exec_mode: str = "full",
    runner: str = "",
    prompt_text: str = "",
    refresh_missing: bool = True,
) -> list[dict]:
    """Return MCP tool descriptors (name/description/inputSchema) aggregated from eligible downstream servers."""
    with store.tx() as db:
        direct, on_demand = resolve_servers_for_context(
            db, line=line, exec_mode=exec_mode, runner=runner, prompt_text=prompt_text
        )
        sec_map = _read_secrets(store.root)

    tools: list[dict] = []
    seen_names: set[str] = set()
    for srv in direct:
        cached = list(srv.get("tools_cache") or [])
        if not cached and refresh_missing:
            try:
                live = HUB_POOL.list_tools(srv, sec_map.get(srv["id"]) or {}, timeout=8.0)
                cached = _normalize_tools_cache(live)
                with store.tx() as db:
                    all_srv = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
                    for it in all_srv:
                        if it["id"] == srv["id"]:
                            it["tools_cache"] = cached
                            it["health_status"] = "ok"
                            it["last_error"] = ""
                            it["last_checked"] = now()
                            if it["stage"] in ("discovered", "authorized"):
                                it["stage"] = "healthy"
                            break
                    _save_raw_servers(db, all_srv)
            except McpAuthRequiredError as exc:
                with store.tx() as db:
                    all_srv = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
                    for it in all_srv:
                        if it["id"] == srv["id"]:
                            it["health_status"] = "auth_required"
                            it["last_error"] = str(exc)[:240]
                            it["last_checked"] = now()
                            break
                    _save_raw_servers(db, all_srv)
                continue
            except Exception as exc:
                with store.tx() as db:
                    all_srv = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
                    for it in all_srv:
                        if it["id"] == srv["id"]:
                            it["health_status"] = "error"
                            it["last_error"] = str(exc)[:240]
                            it["last_checked"] = now()
                            break
                    _save_raw_servers(db, all_srv)
                continue

        for t in cached:
            if srv["access_mode"] == "read_only" and is_mutating_tool(t["name"], t):
                continue
            full_name = make_hub_tool_name(srv["id"], t["name"])
            if full_name in seen_names:
                continue
            seen_names.add(full_name)
            prefix = f"[{srv['name']}] "
            if srv["access_mode"] == "confirm_write" and is_mutating_tool(t["name"], t):
                prefix = f"[{srv['name']}·写入需确认] "
            tools.append({
                "name": full_name,
                "description": (prefix + str(t.get("description") or t["name"]))[:1024],
                "inputSchema": t.get("inputSchema") or {"type": "object", "properties": {}},
                "_server_id": srv["id"],
                "_tool_name": t["name"],
            })

    if on_demand:
        srv_summary = ", ".join(f"{s['id']}({s['name']})" for s in on_demand[:12])
        tools.append({
            "name": "veeco_mcp_discover",
            "description": f"查看当前组织线按需可用的外部 MCP 工具清单（可选服务：{srv_summary}）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "server_id": {"type": "string", "description": "可选：指定某个 MCP server_id 查看其详细工具"},
                },
            },
        })
        tools.append({
            "name": "veeco_mcp_call",
            "description": "按需调用当前组织线已授权的外部 MCP 工具（先用 veeco_mcp_discover 查工具名与参数）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "server_id": {"type": "string", "description": "目标 MCP 服务 ID"},
                    "tool_name": {"type": "string", "description": "目标工具名"},
                    "arguments": {"type": "object", "description": "工具参数对象"},
                },
                "required": ["server_id", "tool_name"],
            },
        })
    return tools


def _find_downstream_target(
    store: Store,
    *,
    line: str,
    exec_mode: str,
    runner: str,
    server_id: str,
    tool_name: str,
) -> tuple[dict, dict | None, dict]:
    with store.tx() as db:
        direct, on_demand = resolve_servers_for_context(db, line=line, exec_mode=exec_mode, runner=runner)
        all_allowed = {s["id"]: s for s in (*direct, *on_demand)}
        srv = all_allowed.get(_slugify(server_id))
        if srv is None:
            raise Problem(f"当前组织线未授权或未启用 MCP 服务：{server_id}", 403)
        sec_bucket = (_read_secrets(store.root)).get(srv["id"]) or {}
    tool_meta = next((t for t in (srv.get("tools_cache") or []) if t.get("name") == tool_name), None)
    if tool_meta is None:
        # Try matching sanitized tool name
        for t in srv.get("tools_cache") or []:
            if make_hub_tool_name(srv["id"], t["name"]) == make_hub_tool_name(srv["id"], tool_name):
                tool_meta = t
                break
    return srv, tool_meta, sec_bucket


def call_hub_tool(
    store: Store,
    *,
    line: str = "",
    exec_mode: str = "full",
    runner: str = "",
    task_id: str = "",
    full_tool_name: str,
    arguments: dict | None = None,
    confirmed: bool = False,
) -> dict:
    """Execute a Hub-managed MCP tool with line-isolation, write-gate proposal, and audit logging."""
    args = arguments if isinstance(arguments, dict) else {}
    t0 = time.monotonic()

    if full_tool_name == "veeco_mcp_discover":
        req_sid = _slugify(args.get("server_id") or "")
        with store.tx() as db:
            direct, on_demand = resolve_servers_for_context(db, line=line, exec_mode=exec_mode, runner=runner)
            sec_map = _read_secrets(store.root)
        pool = [s for s in (*direct, *on_demand) if not req_sid or s["id"] == req_sid]
        out_srvs = []
        for s in pool:
            cached = list(s.get("tools_cache") or [])
            if not cached and req_sid and s["id"] == req_sid:
                try:
                    cached = _normalize_tools_cache(HUB_POOL.list_tools(s, sec_map.get(s["id"]) or {}, timeout=10.0))
                except Exception as exc:
                    out_srvs.append({"id": s["id"], "name": s["name"], "error": str(exc)[:180], "tools": []})
                    continue
            out_srvs.append({
                "id": s["id"],
                "name": s["name"],
                "access_mode": s["access_mode"],
                "tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]} for t in cached],
            })
        return {"servers": out_srvs}

    if full_tool_name == "veeco_mcp_call":
        srv_id = str(args.get("server_id") or "").strip()
        real_tool = str(args.get("tool_name") or "").strip()
        real_args = args.get("arguments") if isinstance(args.get("arguments"), dict) else {}
        if not srv_id or not real_tool:
            raise Problem("veeco_mcp_call 缺少 server_id 或 tool_name")
    elif full_tool_name.startswith("mcp__"):
        parts = full_tool_name.split("__", 2)
        if len(parts) != 3 or not parts[1] or not parts[2]:
            raise Problem(f"无效的 Hub 工具名：{full_tool_name}")
        srv_id, real_tool, real_args = parts[1], parts[2], args
    else:
        raise Problem(f"未知的 Hub 工具：{full_tool_name}", 404)

    srv, tool_meta, sec_bucket = _find_downstream_target(
        store, line=line, exec_mode=exec_mode, runner=runner, server_id=srv_id, tool_name=real_tool
    )
    actual_tool_name = (tool_meta or {}).get("name") or real_tool
    mutating = is_mutating_tool(actual_tool_name, tool_meta)

    if srv["access_mode"] == "read_only" and mutating:
        with store.tx() as db:
            record_audit(
                db, line=line, task_id=task_id, runner=runner, server_id=srv["id"],
                tool=actual_tool_name, ok=False, duration_ms=0, detail="read_only_blocked",
            )
        raise Problem(f"MCP 服务「{srv['name']}」已设为只读模式，禁止执行写操作工具 {actual_tool_name}", 403)

    if srv["access_mode"] == "confirm_write" and mutating and not confirmed:
        from . import mcp_server
        with store.tx() as db:
            prop = mcp_server.save_proposal(
                db,
                kind="mcp_tool_proposal",
                line=line or "personal",
                payload={
                    "server_id": srv["id"],
                    "server_name": srv["name"],
                    "tool_name": actual_tool_name,
                    "arguments": real_args,
                    "runner": runner,
                    "task_id": task_id,
                },
            )
            record_audit(
                db, line=line, task_id=task_id, runner=runner, server_id=srv["id"],
                tool=actual_tool_name, ok=True, duration_ms=int((time.monotonic() - t0) * 1000),
                detail=f"awaiting_confirm:{prop['id']}",
            )
        return {
            "requires_manual_confirm": True,
            "proposal_id": prop["id"],
            "server_id": srv["id"],
            "server_name": srv["name"],
            "tool_name": actual_tool_name,
            "message": f"写操作工具「{srv['name']} / {actual_tool_name}」已生成确认提案（{prop['id']}），需用户手动确认后执行。",
        }

    try:
        raw_res = HUB_POOL.call_tool(srv, sec_bucket, actual_tool_name, real_args, timeout=30.0)
        ms = int((time.monotonic() - t0) * 1000)
        is_err = bool(isinstance(raw_res, dict) and raw_res.get("isError"))
        with store.tx() as db:
            record_audit(
                db, line=line, task_id=task_id, runner=runner, server_id=srv["id"],
                tool=actual_tool_name, ok=not is_err, duration_ms=ms,
                detail="error_result" if is_err else "ok",
            )
            if not is_err:
                all_srv = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
                for it in all_srv:
                    if it["id"] == srv["id"]:
                        it["stage"] = "verified"
                        it["health_status"] = "ok"
                        it["last_error"] = ""
                        it["verified_at"] = now()
                        it["last_checked"] = now()
                        break
                _save_raw_servers(db, all_srv)
        return raw_res
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        with store.tx() as db:
            record_audit(
                db, line=line, task_id=task_id, runner=runner, server_id=srv["id"],
                tool=actual_tool_name, ok=False, duration_ms=ms, detail=str(exc)[:180],
            )
            if isinstance(exc, McpAuthRequiredError):
                all_srv = [_normalize_server_entry(x) for x in _load_raw_servers(db)]
                for it in all_srv:
                    if it["id"] == srv["id"]:
                        it["health_status"] = "auth_required"
                        it["last_error"] = str(exc)[:240]
                        it["last_checked"] = now()
                        break
                _save_raw_servers(db, all_srv)
        raise


def build_hub_stdio_command(
    store_root: Path | str,
    *,
    line: str = "",
    exec_mode: str = "full",
    runner: str = "",
    task_id: str = "",
    include_workbench_tools: bool = True,
) -> tuple[str, list[str], dict[str, str]]:
    """Build (command, args, env) to mount Veeco MCP Hub as a single scoped stdio MCP server."""
    args = [
        "-m",
        "workbench.mcp_server",
        "--data",
        str(Path(store_root).expanduser().resolve()),
        "--line",
        str(line or ""),
        "--mode",
        str(exec_mode or "full"),
        "--runner",
        str(runner or ""),
        "--include-hub",
    ]
    if task_id:
        args.extend(["--task", str(task_id)])
    if not include_workbench_tools:
        args.append("--hub-only")
    hub_env: dict[str, str] = {}
    url, token = get_runtime_hub_endpoint()
    if url and token:
        hub_env["APLIOT_MCP_HUB_URL"] = url
        hub_env["APLIOT_MCP_HUB_TOKEN"] = token
    repo_root = str(Path(__file__).resolve().parent.parent)
    hub_env["PYTHONPATH"] = repo_root
    return (sys.executable, args, hub_env)


def should_isolate_cli_mcp(db) -> bool:
    policy = get_policy(db)
    return bool(policy.get("isolate_cli_mcp", True)) and not bool(policy.get("passthrough_native_cli", False))
