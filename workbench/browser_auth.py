"""Domain-scoped browser auth routing policy, per-task HMAC bridge capabilities & zero-Keychain local browser probe (`VEECO-BROW-002`)."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
from typing import Any
from urllib.parse import urlsplit

from . import ext_bridge
from .store import Problem, meta_prefix_rows, now, one, uid

POLICY_META_PREFIX = "browser:auth_policy:"
GLOBAL_POLICY_KEY = "browser:auth_policy:__global__"
TASK_GRANT_PREFIX = "task_browser_grant:"
AUTH_REQ_PREFIX = "browser_auth_req:"
WORKSPACE_BRIDGE_FILENAME = ".veeco_browser_bridge.json"

VALID_DEFAULT_MODES = frozenset({"ask_on_auth_wall", "auto_allowlist", "isolated_only"})
VALID_CHANNELS = frozenset({"ext_bridge", "cua_existing", "isolated"})

_DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_PROBE_CACHE_LOCK = threading.Lock()
_PROBE_CACHE: tuple[float, list[dict[str, Any]]] = (0.0, [])
_RUNTIME_ENDPOINT_LOCK = threading.Lock()
_RUNTIME_LOCAL_API_URL = "http://127.0.0.1:8765"


def set_runtime_local_api_url(url: str) -> None:
    global _RUNTIME_LOCAL_API_URL
    clean = str(url or "").strip().rstrip("/")
    if clean:
        with _RUNTIME_ENDPOINT_LOCK:
            _RUNTIME_LOCAL_API_URL = clean


def get_runtime_local_api_url() -> str:
    with _RUNTIME_ENDPOINT_LOCK:
        return _RUNTIME_LOCAL_API_URL


def normalize_domain(raw: str) -> tuple[str, bool]:
    """Normalize a domain pattern or URL into `(clean_domain, match_subdomains)`.

    Accepts `https://github.com/org/repo`, `*.feishu.cn`, or `github.com`.
    Rejects empty strings, wildcards on public TLDs (`*.com`), `localhost`, or private/loopback IPs.
    """
    s = str(raw or "").strip().lower()
    if not s:
        raise Problem("请填写有效的域名")
    match_subdomains = True
    if "://" in s:
        parts = urlsplit(s)
        if (parts.scheme or "").lower() not in ("http", "https"):
            raise Problem("仅支持 http/https 网页域名")
        host = (parts.hostname or "").strip().lower().rstrip(".")
    else:
        s = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].strip()
        if s.startswith("*."):
            s = s[2:]
            match_subdomains = True
        elif s.startswith("."):
            s = s[1:]
            match_subdomains = True
        if ":" in s and not s.startswith("["):
            s = s.rsplit(":", 1)[0]
        host = s.rstrip(".")

    if not host or host in ("localhost", "local"):
        raise Problem("本地回环域名无需配置本地浏览器登录态桥接")
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
        if ip.is_loopback or ip.is_unspecified or ip.is_link_local:
            raise Problem("禁止为本机回环或链路本地地址授权日常浏览器桥接")
        return str(ip), False
    except ValueError:
        pass

    labels = host.split(".")
    if len(labels) < 2:
        raise Problem(f"无效的域名格式：{host}")
    for lbl in labels:
        if not _DOMAIN_LABEL_RE.match(lbl):
            raise Problem(f"无效的域名格式：{host}")
    return host, match_subdomains


def extract_url_domain(url: str) -> str:
    s = str(url or "").strip()
    if not s:
        return ""
    if "://" not in s and "/" not in s and "." in s:
        s = "https://" + s
    try:
        parts = urlsplit(s)
    except ValueError:
        return ""
    if (parts.scheme or "").lower() not in ("http", "https"):
        return ""
    return (parts.hostname or "").strip().lower().rstrip(".")


def domain_matches(target_host: str, rule_domain: str, *, match_subdomains: bool = True) -> bool:
    host = str(target_host or "").strip().lower().rstrip(".")
    dom = str(rule_domain or "").strip().lower().rstrip(".")
    if not host or not dom:
        return False
    if host == dom:
        return True
    if match_subdomains and host.endswith("." + dom):
        return True
    return False


def url_matches_domain_specs(url: str, specs: list[dict[str, Any]]) -> bool:
    host = extract_url_domain(url)
    if not host:
        return False
    for sp in specs or ():
        if not isinstance(sp, dict):
            continue
        dom = str(sp.get("domain") or "").strip().lower()
        if domain_matches(host, dom, match_subdomains=bool(sp.get("match_subdomains", True))):
            return True
    return False


# ── Per-Line Domain Policy CRUD (`VEECO-PROD-002`) ──────────────────────────

def _load_raw_policy(db, key: str) -> dict[str, Any]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if not row or not row[0]:
        return {}
    try:
        parsed = json.loads(row[0])
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def get_global_default_mode(db) -> str:
    raw = _load_raw_policy(db, GLOBAL_POLICY_KEY)
    mode = str(raw.get("default_mode") or "ask_on_auth_wall").strip().lower()
    return mode if mode in VALID_DEFAULT_MODES else "ask_on_auth_wall"


def set_global_default_mode(db, mode: str) -> str:
    clean = str(mode or "").strip().lower()
    if clean not in VALID_DEFAULT_MODES:
        raise Problem(f"不支持的默认路由策略：{mode}")
    payload = {"default_mode": clean, "updated_at": now()}
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (GLOBAL_POLICY_KEY, json.dumps(payload, ensure_ascii=False)))
    return clean


def get_line_policy(db, line: str) -> dict[str, Any]:
    clean_line = str(line or "personal").strip() or "personal"
    global_mode = get_global_default_mode(db)
    raw = _load_raw_policy(db, POLICY_META_PREFIX + clean_line)
    l_mode = str(raw.get("default_mode") or "").strip().lower()
    eff_mode = l_mode if l_mode in VALID_DEFAULT_MODES else global_mode
    rules_in = raw.get("rules") if isinstance(raw.get("rules"), list) else []
    rules_out: list[dict[str, Any]] = []
    for r in rules_in:
        if not isinstance(r, dict) or not r.get("domain"):
            continue
        ch = str(r.get("channel") or "ext_bridge").strip().lower()
        if ch not in VALID_CHANNELS:
            ch = "ext_bridge"
        rules_out.append({
            "id": str(r.get("id") or f"br_{uid()[:8]}"),
            "line": clean_line,
            "domain": str(r["domain"]).strip().lower(),
            "match_subdomains": bool(r.get("match_subdomains", True)),
            "channel": ch,
            "created_at": int(r.get("created_at") or 0),
            "updated_at": int(r.get("updated_at") or 0),
        })
    return {
        "line": clean_line,
        "default_mode": eff_mode,
        "line_mode_override": l_mode if l_mode in VALID_DEFAULT_MODES else "",
        "global_default_mode": global_mode,
        "rules": rules_out,
    }


def list_all_policies(db) -> dict[str, Any]:
    global_mode = get_global_default_mode(db)
    by_line: dict[str, dict[str, Any]] = {}
    all_rules: list[dict[str, Any]] = []
    for row in meta_prefix_rows(db, POLICY_META_PREFIX):
        key = str(row["key"])
        if key == GLOBAL_POLICY_KEY:
            continue
        lid = key[len(POLICY_META_PREFIX):]
        if not lid:
            continue
        pol = get_line_policy(db, lid)
        by_line[lid] = pol
        all_rules.extend(pol["rules"])
    all_rules.sort(key=lambda r: (r["line"], r["domain"]))
    return {
        "global_default_mode": global_mode,
        "lines": by_line,
        "rules": all_rules,
    }


def upsert_domain_rule(
    db,
    *,
    line: str,
    domain: str,
    channel: str = "ext_bridge",
    match_subdomains: bool | None = None,
    line_default_mode: str = "",
) -> dict[str, Any]:
    clean_line = str(line or "personal").strip() or "personal"
    norm_dom, auto_sub = normalize_domain(domain)
    use_sub = auto_sub if match_subdomains is None else bool(match_subdomains)
    ch = str(channel or "ext_bridge").strip().lower()
    if ch not in VALID_CHANNELS:
        raise Problem(f"不支持的浏览器通道：{channel}")
    cur = get_line_policy(db, clean_line)
    stamp = now()
    updated_rule = None
    next_rules: list[dict[str, Any]] = []
    for r in cur["rules"]:
        if r["domain"] == norm_dom:
            updated_rule = {
                **r,
                "match_subdomains": use_sub,
                "channel": ch,
                "updated_at": stamp,
            }
            next_rules.append(updated_rule)
        else:
            next_rules.append(r)
    if updated_rule is None:
        updated_rule = {
            "id": f"br_{uid()[:10]}",
            "line": clean_line,
            "domain": norm_dom,
            "match_subdomains": use_sub,
            "channel": ch,
            "created_at": stamp,
            "updated_at": stamp,
        }
        next_rules.append(updated_rule)
    mode_ov = str(line_default_mode or cur["line_mode_override"] or "").strip().lower()
    saved = {
        "line": clean_line,
        "default_mode": mode_ov if mode_ov in VALID_DEFAULT_MODES else "",
        "rules": next_rules[:120],
        "updated_at": stamp,
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (POLICY_META_PREFIX + clean_line, json.dumps(saved, ensure_ascii=False)),
    )
    return updated_rule


def remove_domain_rule(db, *, line: str, rule_id_or_domain: str) -> bool:
    clean_line = str(line or "personal").strip() or "personal"
    target = str(rule_id_or_domain or "").strip().lower()
    if not target:
        return False
    cur = get_line_policy(db, clean_line)
    kept = [r for r in cur["rules"] if r["id"].lower() != target and r["domain"] != target]
    if len(kept) == len(cur["rules"]):
        return False
    saved = {
        "line": clean_line,
        "default_mode": cur["line_mode_override"],
        "rules": kept,
        "updated_at": now(),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (POLICY_META_PREFIX + clean_line, json.dumps(saved, ensure_ascii=False)),
    )
    return True


def delete_line_policies(db, line: str) -> None:
    clean_line = str(line or "").strip()
    if not clean_line:
        return
    db.execute("DELETE FROM meta WHERE key=?", (POLICY_META_PREFIX + clean_line,))
    for row in meta_prefix_rows(db, TASK_GRANT_PREFIX):
        try:
            g = json.loads(row["value"] or "{}")
        except (ValueError, TypeError):
            g = {}
        if isinstance(g, dict) and str(g.get("line") or "") == clean_line:
            db.execute("DELETE FROM meta WHERE key=?", (row["key"],))


# ── Task-Scoped Ephemeral Grants (`P1-4` Full Lifecycle Revocation) ─────────

def get_task_grant(db, task_id: str) -> dict[str, Any] | None:
    tid = str(task_id or "").strip()
    if not tid:
        return None
    row = db.execute("SELECT value FROM meta WHERE key=?", (TASK_GRANT_PREFIX + tid,)).fetchone()
    if not row or not row[0]:
        return None
    try:
        g = json.loads(row[0])
    except (ValueError, TypeError):
        return None
    if not isinstance(g, dict):
        return None
    exp = int(g.get("expires_at") or 0)
    if exp and exp <= now():
        db.execute("DELETE FROM meta WHERE key=?", (TASK_GRANT_PREFIX + tid,))
        return None
    return g


def grant_task_local_browser(
    db,
    *,
    task_id: str,
    line: str,
    domains: list[str],
    channel: str = "ext_bridge",
    granted_by: str = "button",
    remember_in_line: bool = False,
    ttl_sec: int = 14400,
) -> dict[str, Any]:
    tid = str(task_id or "").strip()
    clean_line = str(line or "personal").strip() or "personal"
    if not tid:
        raise Problem("缺少任务 ID")
    ch = str(channel or "ext_bridge").strip().lower()
    if ch not in ("ext_bridge", "cua_existing"):
        ch = "ext_bridge"
    norm_specs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_d in (domains or []):
        dom, match_sub = normalize_domain(raw_d)
        if dom not in seen:
            seen.add(dom)
            norm_specs.append({"domain": dom, "match_subdomains": match_sub})
            if remember_in_line:
                upsert_domain_rule(db, line=clean_line, domain=dom, channel=ch, match_subdomains=match_sub)
    if not norm_specs:
        raise Problem("请至少指定一个要授权访问的网站域名")
    existing = get_task_grant(db, tid)
    if existing and str(existing.get("line") or "") == clean_line:
        for prev_sp in (existing.get("domains") or []):
            if isinstance(prev_sp, dict) and prev_sp.get("domain") and prev_sp["domain"] not in seen:
                seen.add(prev_sp["domain"])
                norm_specs.append({"domain": prev_sp["domain"], "match_subdomains": bool(prev_sp.get("match_subdomains", True))})
    stamp = now()
    grant = {
        "task_id": tid,
        "line": clean_line,
        "channel": ch,
        "domains": norm_specs[:32],
        "granted_by": str(granted_by or "button")[:32],
        "remembered": bool(remember_in_line),
        "created_at": stamp,
        "expires_at": stamp + max(300, int(ttl_sec or 14400)),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (TASK_GRANT_PREFIX + tid, json.dumps(grant, ensure_ascii=False)),
    )
    db.execute("DELETE FROM meta WHERE key=?", (AUTH_REQ_PREFIX + tid,))
    return grant


def revoke_task_grant(db, task_id: str) -> None:
    tid = str(task_id or "").strip()
    if not tid:
        return
    db.execute("DELETE FROM meta WHERE key IN (?, ?)", (TASK_GRANT_PREFIX + tid, AUTH_REQ_PREFIX + tid))


def effective_local_browser_domains(db, task_id: str, line: str) -> dict[str, Any]:
    """Return merged allowed domain specs for `(task_id, line)` strictly within `line` scope."""
    clean_line = str(line or "personal").strip() or "personal"
    pol = get_line_policy(db, clean_line)
    grant = get_task_grant(db, task_id) if task_id else None
    specs: list[dict[str, Any]] = []
    seen: set[str] = set()
    channel = "ext_bridge"
    if grant and str(grant.get("line") or "") == clean_line:
        channel = str(grant.get("channel") or "ext_bridge")
        for sp in (grant.get("domains") or []):
            if isinstance(sp, dict) and sp.get("domain") and sp["domain"] not in seen:
                seen.add(sp["domain"])
                specs.append({"domain": sp["domain"], "match_subdomains": bool(sp.get("match_subdomains", True)), "source": "task_grant"})
    if pol["default_mode"] != "isolated_only":
        for r in pol["rules"]:
            if r["channel"] in ("ext_bridge", "cua_existing") and r["domain"] not in seen:
                seen.add(r["domain"])
                specs.append({"domain": r["domain"], "match_subdomains": bool(r.get("match_subdomains", True)), "source": "line_policy"})
    return {
        "line": clean_line,
        "default_mode": pol["default_mode"],
        "channel": channel,
        "domains": specs,
        "has_task_grant": bool(grant),
    }


# ── Per-Task HMAC Capability Token & Pooled Daemon Workspace Context (`P0-4`) ──

def _bridge_secret_file(store_root: Path) -> Path:
    return Path(store_root) / "browser_bridge_secret"


def ensure_bridge_secret(store_root: Path) -> str:
    root = Path(store_root)
    root.mkdir(parents=True, exist_ok=True)
    sf = _bridge_secret_file(root)
    if sf.is_file():
        try:
            val = sf.read_text(encoding="utf-8").strip()
            if len(val) >= 32:
                return val
        except OSError:
            pass
    tok = secrets.token_hex(32)
    tmp = root / f".browser_bridge_secret.{os.getpid()}.tmp"
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        fp.write(tok)
    os.replace(str(tmp), str(sf))
    return tok


def issue_task_bridge_capability(store_root: Path, *, task_id: str, line: str, lease: str) -> str:
    secret = ensure_bridge_secret(store_root)
    msg = f"{task_id}:{line}:{lease}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_task_bridge_capability(db, store_root: Path, *, task_id: str, token: str) -> dict[str, Any]:
    """Verify per-task HMAC capability against live active `tasks` row & lease (`P0-4`)."""
    tid = str(task_id or "").strip()
    tok = str(token or "").strip()
    if not tid or not tok:
        raise Problem("缺少任务浏览器桥接凭证", 401)
    t_row = db.execute("SELECT id, line, status, lease FROM tasks WHERE id=?", (tid,)).fetchone()
    if not t_row:
        raise Problem("任务不存在或已结束", 404)
    if str(t_row["status"] or "") not in ("running", "remote"):
        raise Problem("仅运行中任务可调用本地浏览器桥接", 403)
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
    if mode_row and str(mode_row[0] or "").strip() == "sandbox":
        raise Problem("沙盒受限任务禁止访问本机个人浏览器", 403)
    expected = issue_task_bridge_capability(
        store_root,
        task_id=tid,
        line=str(t_row["line"] or "personal"),
        lease=str(t_row["lease"] or ""),
    )
    if not hmac.compare_digest(tok, expected):
        raise Problem("任务浏览器桥接令牌无效或租约已过期", 403)
    return {"task_id": tid, "line": str(t_row["line"] or "personal"), "lease": str(t_row["lease"] or "")}


def write_workspace_bridge_context(
    workspace_dir: Path | str | None,
    *,
    api_url: str,
    task_id: str,
    line: str,
    token: str,
) -> Path | None:
    if not workspace_dir or not task_id or not token:
        return None
    wdir = Path(workspace_dir)
    if not wdir.is_dir():
        return None
    ctx_path = wdir / WORKSPACE_BRIDGE_FILENAME
    payload = json.dumps(
        {
            "api_url": str(api_url or get_runtime_local_api_url()).rstrip("/"),
            "task_id": str(task_id),
            "line": str(line or "personal"),
            "token": str(token),
            "updated_at": int(time.time()),
        },
        ensure_ascii=False,
    )
    try:
        fd = os.open(str(ctx_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(payload)
        return ctx_path
    except OSError:
        return None


def cleanup_workspace_bridge_context(workspace_dir: Path | str | None) -> None:
    if not workspace_dir:
        return
    try:
        (Path(workspace_dir) / WORKSPACE_BRIDGE_FILENAME).unlink(missing_ok=True)
    except OSError:
        pass


def write_runtime_bridge_lease(
    store_root: Path | str | None,
    *,
    api_url: str,
    task_id: str,
    line: str,
    token: str,
    cwd_paths: list[str | Path] | None = None,
) -> Path | None:
    """Write `<store_root>/bridge_leases/<task_id>.json` (`0o600`) so pooled daemons running inside a Git repo resolve capability without touching the repo (`P0-4`)."""
    if not store_root or not task_id or not token:
        return None
    leases_dir = Path(store_root) / "bridge_leases"
    leases_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    norm_cwds: list[str] = []
    for p in (cwd_paths or []):
        if not p:
            continue
        try:
            rp = str(Path(p).expanduser().resolve())
            if rp and rp not in norm_cwds:
                norm_cwds.append(rp)
        except OSError:
            pass
    lease_path = leases_dir / f"{task_id}.json"
    payload = json.dumps(
        {
            "api_url": str(api_url or get_runtime_local_api_url()).rstrip("/"),
            "task_id": str(task_id),
            "line": str(line or "personal"),
            "token": str(token),
            "cwd_paths": norm_cwds,
            "updated_at": time.time(),
        },
        ensure_ascii=False,
    )
    try:
        fd = os.open(str(lease_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            fp.write(payload)
        return lease_path
    except OSError:
        return None


def cleanup_runtime_bridge_lease(store_root: Path | str | None, task_id: str) -> None:
    if not store_root or not task_id:
        return
    try:
        (Path(store_root) / "bridge_leases" / f"{task_id}.json").unlink(missing_ok=True)
    except OSError:
        pass


def discover_worker_bridge_context(cwd: Path | str | None = None) -> dict[str, str]:
    """Resolve `{api_url, task_id, line, token}` from explicit worker env, workspace file, or `<store_root>/bridge_leases` (`P0-4`)."""
    env_tid = str(os.getenv("VEECO_TASK_ID") or os.getenv("APLIOT_TASK_ID") or "").strip()
    env_tok = str(os.getenv("VEECO_BRIDGE_CAP_TOKEN") or "").strip()
    env_api = str(os.getenv("VEECO_LOCAL_API_URL") or get_runtime_local_api_url()).rstrip("/")
    env_line = str(os.getenv("VEECO_TASK_LINE") or os.getenv("APLIOT_LINE") or "personal").strip()
    if env_tid and env_tok:
        return {"api_url": env_api, "task_id": env_tid, "line": env_line, "token": env_tok}

    start = Path(cwd or Path.cwd()).resolve()
    for d in (start, *list(start.parents)[:6]):
        cand = d / WORKSPACE_BRIDGE_FILENAME
        if cand.is_file():
            try:
                parsed = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(parsed, dict) and parsed.get("task_id") and parsed.get("token"):
                    return {
                        "api_url": str(parsed.get("api_url") or env_api).rstrip("/"),
                        "task_id": str(parsed["task_id"]),
                        "line": str(parsed.get("line") or env_line),
                        "token": str(parsed["token"]),
                    }
            except (OSError, ValueError, TypeError):
                pass

    rt_root = str(os.getenv("VEECO_RUNTIME_ROOT") or "").strip()
    if rt_root:
        leases_dir = Path(rt_root) / "bridge_leases"
        if leases_dir.is_dir():
            best: tuple[float, dict[str, str]] | None = None
            for lf in leases_dir.glob("*.json"):
                try:
                    parsed = json.loads(lf.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    continue
                if not isinstance(parsed, dict) or not parsed.get("task_id") or not parsed.get("token"):
                    continue
                matched = False
                for cp in (parsed.get("cwd_paths") or []):
                    try:
                        cp_path = Path(cp)
                        if start == cp_path or cp_path in start.parents:
                            matched = True
                            break
                    except OSError:
                        continue
                if matched:
                    ts = float(parsed.get("updated_at") or 0.0)
                    cand_ctx = {
                        "api_url": str(parsed.get("api_url") or env_api).rstrip("/"),
                        "task_id": str(parsed["task_id"]),
                        "line": str(parsed.get("line") or env_line),
                        "token": str(parsed["token"]),
                    }
                    if best is None or ts > best[0]:
                        best = (ts, cand_ctx)
            if best is not None:
                return best[1]

    return {
        "api_url": env_api,
        "task_id": env_tid,
        "line": env_line,
        "token": env_tok,
    }


def call_local_bridge_api(
    endpoint: str,
    payload: dict[str, Any],
    *,
    cwd: Path | str | None = None,
    task_id: str = "",
    token: str = "",
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Invoke loopback `/api/internal/browser/*` from worker CLI (`apliot-browser ext-*` / `request-auth`)."""
    import urllib.error
    import urllib.request

    ctx = discover_worker_bridge_context(cwd)
    eff_tid = str(task_id or ctx.get("task_id") or "").strip()
    eff_tok = str(token or ctx.get("token") or "").strip()
    api_url = str(ctx.get("api_url") or "http://127.0.0.1:8765").rstrip("/")
    if not eff_tid or not eff_tok:
        raise Problem("未检测到当前任务的本地浏览器桥接凭证（仅限 Veeco 托管的本机运行中任务调用）", 401)
    body = json.dumps({"task_id": eff_tid, **payload}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{api_url}{endpoint}",
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Veeco-Task-Bridge-Token": eff_tok,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {"ok": True}
    except urllib.error.HTTPError as exc:
        raw_err = exc.read().decode("utf-8", "replace")
        try:
            err_obj = json.loads(raw_err)
            if isinstance(err_obj, dict) and err_obj.get("error"):
                raise Problem(str(err_obj["error"]), exc.code) from exc
        except Problem:
            raise
        except Exception:
            pass
        raise Problem(f"本地浏览器桥接请求失败（HTTP {exc.code}）", exc.code) from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise Problem(f"无法连接本机 Veeco 服务（{api_url}）：{exc}", 502) from exc


def ensure_local_browser_cli_shim(store_root: Path) -> Path:
    """Provision `<store_root>/bin/apliot-browser` pointing to THIS worktree's `workbench.browser_pool` (`P0-4`)."""
    repo_root = Path(__file__).resolve().parent.parent
    rt_root = Path(store_root).resolve()
    bin_dir = rt_root / "bin"
    bin_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    shim = bin_dir / "apliot-browser"
    py_exe = sys.executable or "python3"
    script = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        f'export VEECO_RUNTIME_ROOT="${{VEECO_RUNTIME_ROOT:-{rt_root}}}"\n'
        f'export PYTHONPATH="{repo_root}${{PYTHONPATH:+:$PYTHONPATH}}"\n'
        f'exec "{py_exe}" -m workbench.browser_pool "$@"\n'
    )
    try:
        cur = shim.read_text(encoding="utf-8") if shim.is_file() else ""
        if cur != script:
            shim.write_text(script, encoding="utf-8")
        shim.chmod(0o755)
    except OSError:
        pass
    return bin_dir


# ── Zero-Keychain Local Browser Readiness Probe ──────────────────────────────

def _chromium_user_data_roots() -> list[tuple[str, Path]]:
    home = Path.home()
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
        return [
            ("Chrome", base / "Google" / "Chrome"),
            ("Arc", base / "Arc" / "User Data"),
            ("Edge", base / "Microsoft Edge"),
            ("Brave", base / "BraveSoftware" / "Brave-Browser"),
            ("Chromium", base / "Chromium"),
        ]
    cfg = home / ".config"
    return [
        ("Chrome", cfg / "google-chrome"),
        ("Edge", cfg / "microsoft-edge"),
        ("Brave", cfg / "BraveSoftware" / "Brave-Browser"),
        ("Chromium", cfg / "chromium"),
    ]


def probe_local_browsers() -> dict[str, Any]:
    """Read-only probe of live `ext_bridge` + local Chromium Preferences JSON (ZERO Keychain or Cookies access!)."""
    ext_st = ext_bridge.status_snapshot()
    now_m = time.monotonic()
    with _PROBE_CACHE_LOCK:
        cached_until, cached_list = _PROBE_CACHE
    if now_m < cached_until:
        installed = list(cached_list)
    else:
        installed = []
        ext_dir_norm = str(Path(ext_bridge.extension_dir()).resolve())
        for b_name, u_root in _chromium_user_data_roots():
            if not u_root.is_dir():
                continue
            ext_loaded = False
            for prof_name in ("Default", "Profile 1", "Profile 2"):
                pref_file = u_root / prof_name / "Preferences"
                if not pref_file.is_file():
                    continue
                try:
                    if pref_file.stat().st_size <= 8_000_000:
                        raw_txt = pref_file.read_text(encoding="utf-8", errors="ignore")
                        if "Veeco Tab Group Bridge" in raw_txt or ext_dir_norm in raw_txt:
                            ext_loaded = True
                            break
                except OSError:
                    continue
            installed.append({
                "browser": b_name,
                "extension_installed": ext_loaded,
            })
        with _PROBE_CACHE_LOCK:
            globals()["_PROBE_CACHE"] = (now_m + 15.0, installed)

    connected_browsers = [str(c.get("browser") or "Chrome") for c in (ext_st.get("clients") or [])]
    primary_browser = (
        connected_browsers[0]
        if connected_browsers
        else (installed[0]["browser"] if installed else "本地浏览器")
    )
    return {
        "ext_connected": bool(ext_st.get("connected")),
        "connected_browsers": connected_browsers,
        "installed_browsers": installed,
        "primary_browser": primary_browser,
        "extension_dir": ext_st.get("extension_dir") or ext_bridge.extension_dir(),
    }


# ── Structured Auth-Wall Escalation Request & Question Enrichment (`P1-3`) ───

def record_task_auth_request(db, *, task_id: str, line: str, url: str, reason: str = "") -> dict[str, Any]:
    tid = str(task_id or "").strip()
    if not tid:
        raise Problem("缺少任务 ID")
    dom, _ = normalize_domain(url)
    clean_url = str(url or "").strip()
    if "://" not in clean_url:
        clean_url = f"https://{dom}"
    rec = {
        "task_id": tid,
        "line": str(line or "personal").strip() or "personal",
        "domain": dom,
        "url": clean_url[:500],
        "reason": str(reason or "").strip()[:400],
        "created_at": now(),
    }
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (AUTH_REQ_PREFIX + tid, json.dumps(rec, ensure_ascii=False)))
    return rec


def get_pending_auth_request(db, task_id: str) -> dict[str, Any] | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (AUTH_REQ_PREFIX + str(task_id or "").strip(),)).fetchone()
    if not row or not row[0]:
        return None
    try:
        parsed = json.loads(row[0])
        return parsed if isinstance(parsed, dict) and parsed.get("domain") else None
    except (ValueError, TypeError):
        return None


def build_browser_auth_question(
    db,
    *,
    task_id: str,
    line: str,
    url: str,
    reason: str = "",
    stage: int = 0,
    phase: str = "",
) -> dict[str, Any]:
    dom, _ = normalize_domain(url)
    clean_url = str(url or "").strip()
    if "://" not in clean_url:
        clean_url = f"https://{dom}"
    probe = probe_local_browsers()
    b_label = probe["primary_browser"]
    ext_hint = "已连接就绪，后台标签组零弹窗直达" if probe["ext_connected"] else "授权后走受控本地浏览器桥接"
    reason_prefix = f"{reason.strip()} " if str(reason or "").strip() else ""
    return {
        "kind": "browser_auth",
        "category": "missing_info",
        "domain": dom,
        "url": clean_url[:500],
        "local_browser_ready": probe["ext_connected"],
        "local_browser_name": b_label,
        "stage": int(stage or 0),
        "phase": str(phase or ""),
        "question": f"{reason_prefix}访问 {dom} 需要登录态。是否授权使用你本机 {b_label} 已登录会话继续？",
        "options": [
            {
                "option_id": "opt_local_once",
                "label": f"使用本机 {b_label} 已登录会话继续（仅本任务授权 {dom}）",
                "description": ext_hint,
                "recommended": True,
            },
            {
                "option_id": "opt_local_remember",
                "label": f"使用本机 {b_label} 继续，并在当前工作线记住 {dom}",
                "description": "后续本工作线访问该域名遇未登录自动走本地浏览器标签组",
            },
            {
                "option_id": "opt_builtin_login",
                "label": f"在 Veeco 右栏内置隔离浏览器中手动登录 {dom}",
                "description": "与个人日常浏览器完全隔离（适合测试账号）",
            },
            {
                "option_id": "opt_skip",
                "label": "暂不授权，保留当前状态",
                "description": "不访问该登录态页面",
            },
        ],
    }


def execute_authorized_local_browser_action(
    db,
    *,
    task_id: str,
    line: str,
    action: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate `(task_id, line, allowed_domains)` and execute RPC on `ext_bridge` with live origin checks (`P0-6`)."""
    act = str(action or "").strip().lower()
    raw_params = dict(params or {})
    eff = effective_local_browser_domains(db, task_id, line)
    allowed_specs = eff["domains"]
    if act == "list_state":
        st = ext_bridge.status_snapshot()
        probe = probe_local_browsers()
        line_group_ids = {str(g.get("group_id")) for g in (st.get("groups") or []) if str(g.get("line") or "") == eff["line"]}
        filtered_tabs = (
            [
                t for t in (st.get("tabs") or [])
                if str(t.get("group_id")) in line_group_ids and url_matches_domain_specs(str(t.get("url") or ""), allowed_specs)
            ]
            if allowed_specs
            else []
        )
        return {
            "connected": bool(st.get("connected")),
            "primary_browser": probe["primary_browser"],
            "installed_browsers": probe["installed_browsers"],
            "line": eff["line"],
            "default_mode": eff["default_mode"],
            "allowed_domains": [s["domain"] for s in allowed_specs],
            "tabs": filtered_tabs,
        }
    if not allowed_specs:
        target_url = str(raw_params.get("url") or "")
        dom_hint = extract_url_domain(target_url) or "目标网站"
        raise Problem(
            f"当前任务尚未获授权使用本机日常浏览器访问 {dom_hint}；请先调用 request-auth / veeco_request_browser_auth 向用户发起一键授权。",
            403,
        )

    if act in ("open_tab", "navigate"):
        target_url = str(raw_params.get("url") or "").strip()
        if not target_url or not url_matches_domain_specs(target_url, allowed_specs):
            raise Problem(
                f"目标网址不在当前任务已授权的本地浏览器域名范围内（已授权：{', '.join(s['domain'] for s in allowed_specs)}）",
                403,
            )
        raw_params["activate"] = False  # Never steal foreground focus silently
        raw_params["line"] = eff["line"]
        raw_params["group_name"] = f"Veeco · {eff['line']}"

    # Pass strict `line` and `allowed_domains` down to `background.js` so live `tb.url` is re-verified after any 302 redirect (`P0-6`)!
    raw_params["line"] = eff["line"]
    raw_params["allowed_domains"] = allowed_specs
    try:
        res = ext_bridge.call_rpc(act, raw_params)
    except (RuntimeError, TimeoutError, ValueError) as exc:
        raise Problem(str(exc), 502) from exc

    # Post-check returned URL if present
    ret_url = str((res or {}).get("url") or "")
    if ret_url and ret_url != "about:blank" and not url_matches_domain_specs(ret_url, allowed_specs):
        raise Problem(f"页面已跳转至未授权域名（{extract_url_domain(ret_url)}），已阻断读取", 403)
    return res
