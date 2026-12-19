"""Host-managed task-associated background daemons (`task_daemons`)."""
from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import artifacts
from .store import Problem, now, one, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_daemons(
 id TEXT PRIMARY KEY,
 task_id TEXT NOT NULL,
 line TEXT NOT NULL,
 label TEXT NOT NULL,
 command_json TEXT NOT NULL,
 cwd TEXT NOT NULL DEFAULT '',
 pid INTEGER NOT NULL DEFAULT 0,
 pgid INTEGER NOT NULL DEFAULT 0,
 log_path TEXT NOT NULL DEFAULT '',
 health_url TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'running',
 exit_reason TEXT NOT NULL DEFAULT '',
 started_at INTEGER NOT NULL DEFAULT 0,
 updated_at INTEGER NOT NULL DEFAULT 0,
 stopped_at INTEGER NOT NULL DEFAULT 0,
 restart_policy TEXT NOT NULL DEFAULT 'never',
 restart_count INTEGER NOT NULL DEFAULT 0,
 max_restarts INTEGER NOT NULL DEFAULT 3,
 last_alert_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_task_daemons_task_status ON task_daemons(task_id, status);
CREATE INDEX IF NOT EXISTS idx_task_daemons_line_status ON task_daemons(line, status);
"""

_VALID_STATUSES = frozenset({"running", "stopped", "exited"})
_VALID_RESTART_POLICIES = frozenset({"never", "on_failure", "always"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_CMD_ARGS = 64
_MAX_CMD_BYTES = 4096
_MAX_LOG_TAIL_BYTES = 256 * 1024
_DEFAULT_LOG_LINES = 200
_MAX_LOG_LINES = 1000
_MAX_LOG_FILE_BYTES = 10 * 1024 * 1024
_HEALTH_TIMEOUT_SEC = 1.5
_DEFAULT_PROBE_INTERVAL_SEC = 15.0
_ALERT_COOLDOWN_SEC = 60


def ensure_schema_columns(db) -> None:
    """Additive, idempotent column migration for existing `task_daemons` tables."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(task_daemons)").fetchall()}
    if not cols:
        return
    if "restart_policy" not in cols:
        db.execute("ALTER TABLE task_daemons ADD COLUMN restart_policy TEXT NOT NULL DEFAULT 'never'")
    if "restart_count" not in cols:
        db.execute("ALTER TABLE task_daemons ADD COLUMN restart_count INTEGER NOT NULL DEFAULT 0")
    if "max_restarts" not in cols:
        db.execute("ALTER TABLE task_daemons ADD COLUMN max_restarts INTEGER NOT NULL DEFAULT 3")
    if "last_alert_at" not in cols:
        db.execute("ALTER TABLE task_daemons ADD COLUMN last_alert_at INTEGER NOT NULL DEFAULT 0")


def normalize_restart_policy(raw: Any) -> str:
    val = str(raw or "never").strip().lower()
    if not val:
        return "never"
    if val not in _VALID_RESTART_POLICIES:
        raise Problem("restart_policy 仅支持 never / on_failure / always", 400)
    return val


def normalize_max_restarts(raw: Any, default: int = 3) -> int:
    if raw is None or raw == "":
        return max(0, min(10, int(default)))
    val = _safe_int(raw, default)
    return max(0, min(10, val))


def _rotate_log_if_needed(log_path: Path, max_bytes: int = _MAX_LOG_FILE_BYTES) -> bool:
    """Rotate `log_path` to `<log_path>.1` (keeping 1 backup) when larger than `max_bytes`."""
    try:
        if not log_path.exists() or log_path.is_symlink():
            return False
        if log_path.stat().st_size <= int(max_bytes):
            return False
        backup = log_path.with_name(log_path.name + ".1")
        os.replace(str(log_path), str(backup))
        return True
    except OSError:
        return False


def _sample_process_rss_mb(pid: int) -> float | None:
    if pid <= 1:
        return None
    try:
        out = subprocess.check_output(
            ["ps", "-o", "rss=", "-p", str(pid)],
            stderr=subprocess.DEVNULL,
            timeout=1.0,
            text=True,
        ).strip()
        if not out:
            return None
        kb = _safe_int(out.splitlines()[0].strip(), 0)
        if kb <= 0:
            return None
        return round(kb / 1024.0, 1)
    except (OSError, subprocess.SubprocessError):
        return None

_LOCK = threading.Lock()
_LIVE_PROCS: dict[str, subprocess.Popen] = {}
_REAPED_REASONS: dict[str, str] = {}
_HEALTH_CACHE: dict[str, dict[str, Any]] = {}
_MONITOR_THREADS: dict[str, threading.Event] = {}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ARG002
        return None


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _probe_interval_sec() -> float:
    raw = (os.getenv("APLIOT_DAEMON_PROBE_INTERVAL_SEC") or "").strip()
    try:
        v = float(raw) if raw else _DEFAULT_PROBE_INTERVAL_SEC
        return max(1.0, min(300.0, v))
    except ValueError:
        return _DEFAULT_PROBE_INTERVAL_SEC


def _daemon_logs_root(store_root: Path | str) -> Path:
    return Path(store_root).expanduser().resolve() / "daemons"


def _build_log_path(store_root: Path | str, line: str, task_id: str, daemon_id: str) -> Path:
    base = _daemon_logs_root(store_root)
    return base / artifacts.safe_segment(line, "personal") / artifacts.safe_segment(task_id, "task") / f"{artifacts.safe_segment(daemon_id, 'daemon')}.log"


def validate_health_url(raw_url: Any) -> str:
    url = str(raw_url or "").strip()
    if not url:
        return ""
    if len(url) > 512 or any(ord(ch) < 32 for ch in url):
        raise Problem("health_url 无效", 400)
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        raise Problem("health_url 仅支持 http/https 协议", 400)
    host = (parsed.hostname or "").strip().lower()
    if host not in _LOOPBACK_HOSTS:
        raise Problem("health_url 仅允许本机回环地址（127.0.0.1 / localhost / ::1）", 400)
    if parsed.port is not None and not (1 <= parsed.port <= 65535):
        raise Problem("health_url 端口无效", 400)
    return url


def normalize_command(raw_command: Any) -> list[str]:
    if isinstance(raw_command, list):
        argv = [str(item) for item in raw_command]
    elif isinstance(raw_command, str):
        text = raw_command.strip()
        if not text:
            raise Problem("command 不能为空", 400)
        try:
            argv = shlex.split(text)
        except ValueError as exc:
            raise Problem(f"command 解析失败：{exc}", 400) from exc
    else:
        raise Problem("command 必须为字符串数组或命令字符串", 400)
    if not argv or not argv[0].strip():
        raise Problem("command 不能为空", 400)
    if len(argv) > _MAX_CMD_ARGS:
        raise Problem(f"command 参数数量超过上限（{_MAX_CMD_ARGS}）", 400)
    total_len = 0
    for arg in argv:
        if "\x00" in arg:
            raise Problem("command 含非法空字符", 400)
        total_len += len(arg)
    if total_len > _MAX_CMD_BYTES:
        raise Problem(f"command 长度超过上限（{_MAX_CMD_BYTES}）", 400)
    return argv


def _format_exit_code(rc: int) -> str:
    if rc < 0:
        return f"signal:{-rc}"
    return f"returncode:{rc}"


def is_abnormal_exit(status: str, exit_reason: str) -> bool:
    st = str(status or "").strip().lower()
    if st != "exited":
        return False
    reason = str(exit_reason or "").strip().lower()
    if reason in ("returncode:0", "stopped", "stopped_by_user") or reason.startswith("stopped_by_"):
        return False
    return True


def _assert_scope(row: dict[str, Any], *, line: str = "", task_id: str = "") -> None:
    clean_line = str(line or "").strip()
    clean_tid = str(task_id or "").strip()
    if clean_line and str(row.get("line") or "") != clean_line:
        raise Problem("跨组织线访问已拦截", 403)
    if clean_tid and str(row.get("task_id") or "") != clean_tid:
        raise Problem("跨任务访问已拦截", 403)


def _command_tokens(command_json: str) -> list[str]:
    try:
        parsed = json.loads(command_json or "[]")
        if isinstance(parsed, list):
            return [str(x) for x in parsed if str(x).strip()]
    except (ValueError, TypeError):
        pass
    return []


def _pid_exists_raw(pid: int) -> bool:
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _pid_matches_daemon(pid: int, pgid: int, command_json: str) -> bool:
    """Confirm PID is alive and still belongs to this daemon (guards PID reuse after host restart)."""
    if not _pid_exists_raw(pid):
        return False
    try:
        out = subprocess.check_output(
            ["ps", "-o", "pgid=,stat=,command=", "-p", str(pid)],
            stderr=subprocess.DEVNULL,
            timeout=1.5,
            text=True,
        ).strip()
        if not out:
            return False
        parts = out.split(None, 2)
        if len(parts) < 2:
            return False
        actual_pgid = _safe_int(parts[0], 0)
        stat_str = parts[1].strip().upper()
        cmd_str = parts[2] if len(parts) >= 3 else ""
        if stat_str.startswith("Z"):
            return False
        if pgid > 1 and actual_pgid > 0 and actual_pgid != pgid:
            return False
        tokens = _command_tokens(command_json)
        if tokens and cmd_str:
            exe_name = Path(tokens[0]).name.lower()
            if exe_name and exe_name not in cmd_str.lower():
                # Allow scripts invoked via symlink/interpreter basename mismatch only when an argument matches
                matched_arg = any(
                    len(tok) >= 3 and Path(tok).name.lower() in cmd_str.lower()
                    for tok in tokens[1:4]
                )
                if not matched_arg:
                    return False
        return True
    except (OSError, subprocess.SubprocessError):
        # Fallback when `ps` is unavailable: verify pgid if possible.
        if hasattr(os, "getpgid") and pgid > 1:
            try:
                return os.getpgid(pid) == pgid
            except OSError:
                return False
        return True


def _check_process_status(row: dict[str, Any], *, fast: bool = False) -> tuple[bool, str]:
    """Return (is_alive, exit_reason_if_dead)."""
    did = str(row.get("id") or "")
    pid = _safe_int(row.get("pid"), 0)
    pgid = _safe_int(row.get("pgid"), 0) or pid
    with _LOCK:
        proc = _LIVE_PROCS.get(did)
    if proc is not None:
        rc = proc.poll()
        if rc is None:
            return True, ""
        reason = _format_exit_code(rc)
        with _LOCK:
            if _LIVE_PROCS.get(did) is proc:
                _LIVE_PROCS.pop(did, None)
            if len(_REAPED_REASONS) >= 512:
                _REAPED_REASONS.pop(next(iter(_REAPED_REASONS)), None)
            _REAPED_REASONS[did] = reason
        return False, reason
    with _LOCK:
        reaped = _REAPED_REASONS.get(did)
    if reaped:
        return False, reaped
    if pid <= 1:
        return False, "process_missing"
    if fast:
        return (_pid_exists_raw(pid), "" if _pid_exists_raw(pid) else "process_missing")
    if _pid_matches_daemon(pid, pgid, str(row.get("command_json") or "")):
        return True, ""
    return False, "process_missing"


def _probe_health_url(url: str) -> tuple[bool, int | None, str]:
    try:
        clean_url = validate_health_url(url)
    except Problem as exc:
        return False, None, str(exc)
    if not clean_url:
        return True, None, ""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
    req = urllib.request.Request(clean_url, method="GET", headers={"User-Agent": "Veeco-Daemon-Probe/1.0"})
    try:
        with opener.open(req, timeout=_HEALTH_TIMEOUT_SEC) as resp:
            code = int(getattr(resp, "status", 200) or 200)
            ok = 200 <= code < 400
            return ok, code, "" if ok else f"HTTP {code}"
    except urllib.error.HTTPError as exc:
        code = int(getattr(exc, "code", 0) or 0) or None
        return False, code, f"HTTP {code}" if code else str(exc)[:160]
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return False, None, str(exc)[:160]


def _record_health_result(daemon_id: str, ok: bool, code: int | None, error: str) -> dict[str, Any]:
    stamp = now()
    with _LOCK:
        prev = _HEALTH_CACHE.get(daemon_id) or {}
        fail_count = 0 if ok else int(prev.get("fail_count") or 0) + 1
        entry = {
            "ok": bool(ok),
            "code": code,
            "error": "" if ok else str(error or "")[:160],
            "fail_count": fail_count,
            "checked_at": stamp,
        }
        _HEALTH_CACHE[daemon_id] = entry
        return dict(entry)


def _enrich_row(row: dict[str, Any], *, rss_mb: float | None = None) -> dict[str, Any]:
    out = dict(row)
    did = str(out.get("id") or "")
    status = str(out.get("status") or "exited")
    exit_reason = str(out.get("exit_reason") or "")
    out["pid"] = _safe_int(out.get("pid"), 0)
    out["pgid"] = _safe_int(out.get("pgid"), 0)
    out["started_at"] = _safe_int(out.get("started_at"), 0)
    out["updated_at"] = _safe_int(out.get("updated_at"), 0)
    out["stopped_at"] = _safe_int(out.get("stopped_at"), 0)
    out["restart_policy"] = str(out.get("restart_policy") or "never")
    out["restart_count"] = _safe_int(out.get("restart_count"), 0)
    out["max_restarts"] = _safe_int(out.get("max_restarts"), 3)
    out["last_alert_at"] = _safe_int(out.get("last_alert_at"), 0)
    out["running"] = status == "running"
    out["uptime_sec"] = max(0, now() - out["started_at"]) if (status == "running" and out["started_at"] > 0) else 0
    if rss_mb is not None:
        out["rss_mb"] = rss_mb
    out["is_abnormal"] = is_abnormal_exit(status, exit_reason)
    out["command"] = _command_tokens(str(out.get("command_json") or "[]"))
    with _LOCK:
        hc = dict(_HEALTH_CACHE.get(did) or {})
    if str(out.get("health_url") or "") and hc:
        out["health_ok"] = bool(hc.get("ok"))
        out["health_code"] = hc.get("code")
        out["health_error"] = str(hc.get("error") or "")
        out["health_fail_count"] = int(hc.get("fail_count") or 0)
        out["health_checked_at"] = int(hc.get("checked_at") or 0)
    else:
        out["health_ok"] = None
        out["health_code"] = None
        out["health_error"] = ""
        out["health_fail_count"] = 0
        out["health_checked_at"] = 0
    return out


def _compact_daemon(row: dict[str, Any]) -> dict[str, Any]:
    enr = _enrich_row(row)
    return {
        "id": enr["id"],
        "task_id": enr["task_id"],
        "line": enr["line"],
        "label": enr["label"],
        "pid": enr["pid"],
        "status": enr["status"],
        "exit_reason": enr["exit_reason"],
        "health_url": enr["health_url"],
        "health_ok": enr["health_ok"],
        "health_code": enr["health_code"],
        "health_error": enr["health_error"],
        "health_fail_count": enr["health_fail_count"],
        "restart_policy": enr["restart_policy"],
        "restart_count": enr["restart_count"],
        "max_restarts": enr["max_restarts"],
        "started_at": enr["started_at"],
        "updated_at": enr["updated_at"],
        "stopped_at": enr["stopped_at"],
        "is_abnormal": enr["is_abnormal"],
    }


def _kill_process_group(pid: int, pgid: int, sig: int) -> None:
    own_pgid = os.getpgrp() if hasattr(os, "getpgrp") else -1
    if pgid > 1 and pgid != own_pgid and hasattr(os, "killpg"):
        try:
            os.killpg(pgid, sig)
            return
        except ProcessLookupError:
            return
        except PermissionError:
            pass
        except OSError:
            pass
    if pid > 1 and pid != os.getpid():
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def start_daemon(
    store,
    *,
    task_id: str,
    line: str = "",
    label: str = "",
    command: Any,
    cwd: str = "",
    health_url: str = "",
    restart_policy: str = "never",
    max_restarts: int = 3,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Spawn a task-associated daemon in its own detached session/process group."""
    clean_tid = str(task_id or "").strip()
    if not clean_tid or len(clean_tid) > 120:
        raise Problem("缺少有效的 task_id", 400)
    clean_req_line = str(line or "").strip()
    argv = normalize_command(command)
    clean_health = validate_health_url(health_url)
    clean_policy = normalize_restart_policy(restart_policy)
    clean_max_restarts = normalize_max_restarts(max_restarts, 3)
    clean_label = str(label or "").strip() or Path(argv[0]).name or "daemon"
    if len(clean_label) > 120:
        clean_label = clean_label[:120]

    with store.read() as db:
        t_row = one(db, "SELECT id, line, status FROM tasks WHERE id=?", (clean_tid,))
        task_line = str(t_row["line"] or "personal")
        if clean_req_line and task_line != clean_req_line:
            raise Problem("跨组织线访问已拦截", 403)
        default_cwd = ""
        try:
            from . import line_context
            lctx = line_context.get_line_context(db, task_line)
            if lctx and lctx.get("root_path") and Path(str(lctx["root_path"])).is_dir():
                default_cwd = str(lctx["root_path"])
        except Exception:
            default_cwd = ""

    raw_cwd = str(cwd or "").strip() or default_cwd or str(store.root)
    cwd_path = Path(raw_cwd).expanduser().resolve()
    if not cwd_path.is_dir():
        raise Problem("cwd 目录不存在", 400)

    did = f"dm_{uid()}"
    log_path = _build_log_path(store.root, task_line, clean_tid, did)
    log_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not log_path.resolve().is_relative_to(_daemon_logs_root(store.root)):
        raise Problem("日志路径非法", 400)

    child_env = dict(os.environ)
    if env:
        for k, v in env.items():
            if isinstance(k, str) and isinstance(v, str):
                child_env[k] = v
    child_env["VEECO_DAEMON_ID"] = did
    child_env["VEECO_TASK_ID"] = clean_tid
    child_env["VEECO_LINE"] = task_line

    _rotate_log_if_needed(log_path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    log_fd = os.open(str(log_path), flags, 0o600)
    proc: subprocess.Popen | None = None
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd_path),
            stdin=subprocess.DEVNULL,
            stdout=log_fd,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            env=child_env,
        )
    except OSError as exc:
        raise Problem(f"启动常驻进程失败：{exc}", 500) from exc
    finally:
        try:
            os.close(log_fd)
        except OSError:
            pass

    pid = int(proc.pid)
    try:
        pgid = int(os.getpgid(pid)) if hasattr(os, "getpgid") else pid
    except OSError:
        pgid = pid

    stamp = now()
    cmd_json = json.dumps(argv, ensure_ascii=False)
    try:
        with store.tx() as db:
            db.execute(
                """INSERT INTO task_daemons(
                     id, task_id, line, label, command_json, cwd, pid, pgid,
                     log_path, health_url, status, exit_reason, started_at, updated_at, stopped_at,
                     restart_policy, restart_count, max_restarts, last_alert_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    did, clean_tid, task_line, clean_label, cmd_json, str(cwd_path),
                    pid, pgid, str(log_path), clean_health, "running", "", stamp, stamp, 0,
                    clean_policy, 0, clean_max_restarts, 0,
                ),
            )
            row = one(db, "SELECT * FROM task_daemons WHERE id=?", (did,))
    except Exception:
        _kill_process_group(pid, pgid, signal.SIGTERM)
        try:
            proc.wait(timeout=1.0)
        except Exception:
            _kill_process_group(pid, pgid, signal.SIGKILL)
        raise

    with _LOCK:
        _LIVE_PROCS[did] = proc
    ensure_monitor_started(store)
    return _enrich_row(dict(row))


def restart_daemon(
    store,
    daemon_id: str,
    *,
    line: str = "",
    task_id: str = "",
    reason: str = "restarted_by_user",
    reset_count: bool = True,
    timeout_sec: float = 3.0,
) -> dict[str, Any]:
    """Restart a managed daemon in place (reusing command/cwd/log_path/health_url)."""
    clean_id = str(daemon_id or "").strip()
    if not clean_id:
        raise Problem("缺少 daemon_id", 400)
    clean_reason = str(reason or "restarted_by_user").strip()[:120] or "restarted_by_user"
    with store.read() as db:
        row = one(db, "SELECT * FROM task_daemons WHERE id=?", (clean_id,))
    _assert_scope(row, line=line, task_id=task_id)

    argv = _command_tokens(str(row.get("command_json") or "[]"))
    if not argv:
        raise Problem("无法重启：命令记录缺失", 400)
    raw_cwd = str(row.get("cwd") or "").strip() or str(store.root)
    cwd_path = Path(raw_cwd).expanduser().resolve()
    if not cwd_path.is_dir():
        raise Problem("cwd 目录不存在", 400)

    # Stop existing live process if still running
    if str(row.get("status") or "") == "running":
        pid_old = _safe_int(row.get("pid"), 0)
        pgid_old = _safe_int(row.get("pgid"), 0) or pid_old
        with _LOCK:
            old_proc = _LIVE_PROCS.get(clean_id)
        wait_budget = max(0.2, min(10.0, float(timeout_sec)))
        if old_proc is not None:
            if old_proc.poll() is None:
                _kill_process_group(pid_old, pgid_old, signal.SIGTERM)
                deadline = time.monotonic() + wait_budget
                while time.monotonic() < deadline:
                    if old_proc.poll() is not None:
                        break
                    time.sleep(0.05)
                if old_proc.poll() is None:
                    _kill_process_group(pid_old, pgid_old, signal.SIGKILL)
                    try:
                        old_proc.wait(timeout=1.0)
                    except Exception:
                        pass
            with _LOCK:
                if _LIVE_PROCS.get(clean_id) is old_proc:
                    _LIVE_PROCS.pop(clean_id, None)
        elif _pid_matches_daemon(pid_old, pgid_old, str(row.get("command_json") or "")):
            _kill_process_group(pid_old, pgid_old, signal.SIGTERM)
            deadline = time.monotonic() + wait_budget
            while time.monotonic() < deadline:
                if not _pid_matches_daemon(pid_old, pgid_old, str(row.get("command_json") or "")):
                    break
                time.sleep(0.05)
            if _pid_matches_daemon(pid_old, pgid_old, str(row.get("command_json") or "")):
                _kill_process_group(pid_old, pgid_old, signal.SIGKILL)
                time.sleep(0.1)

    with _LOCK:
        _HEALTH_CACHE.pop(clean_id, None)
        _REAPED_REASONS.pop(clean_id, None)

    task_line = str(row.get("line") or "personal")
    clean_tid = str(row.get("task_id") or "")
    raw_log = str(row.get("log_path") or "").strip()
    log_path = Path(raw_log) if raw_log else _build_log_path(store.root, task_line, clean_tid, clean_id)
    logs_root = _daemon_logs_root(store.root)
    if not log_path.resolve(strict=False).is_relative_to(logs_root):
        log_path = _build_log_path(store.root, task_line, clean_tid, clean_id)
    log_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _rotate_log_if_needed(log_path)

    child_env = dict(os.environ)
    child_env["VEECO_DAEMON_ID"] = clean_id
    child_env["VEECO_TASK_ID"] = clean_tid
    child_env["VEECO_LINE"] = task_line

    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    log_fd = os.open(str(log_path), flags, 0o600)
    proc: subprocess.Popen | None = None
    try:
        try:
            os.write(log_fd, f"\n[veeco-daemon] restarted ({clean_reason})\n".encode("utf-8", "replace"))
        except OSError:
            pass
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd_path),
            stdin=subprocess.DEVNULL,
            stdout=log_fd,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
            env=child_env,
        )
    except OSError as exc:
        raise Problem(f"重启常驻进程失败：{exc}", 500) from exc
    finally:
        try:
            os.close(log_fd)
        except OSError:
            pass

    pid_new = int(proc.pid)
    try:
        pgid_new = int(os.getpgid(pid_new)) if hasattr(os, "getpgid") else pid_new
    except OSError:
        pgid_new = pid_new

    stamp = now()
    try:
        with store.tx() as db:
            if reset_count:
                db.execute(
                    """UPDATE task_daemons
                       SET pid=?, pgid=?, log_path=?, status='running', exit_reason='',
                           started_at=?, stopped_at=0, updated_at=?, restart_count=0
                       WHERE id=?""",
                    (pid_new, pgid_new, str(log_path), stamp, stamp, clean_id),
                )
            else:
                db.execute(
                    """UPDATE task_daemons
                       SET pid=?, pgid=?, log_path=?, status='running', exit_reason='',
                           started_at=?, stopped_at=0, updated_at=?, restart_count=restart_count+1
                       WHERE id=?""",
                    (pid_new, pgid_new, str(log_path), stamp, stamp, clean_id),
                )
            updated = one(db, "SELECT * FROM task_daemons WHERE id=?", (clean_id,))
    except Exception:
        _kill_process_group(pid_new, pgid_new, signal.SIGTERM)
        try:
            proc.wait(timeout=1.0)
        except Exception:
            _kill_process_group(pid_new, pgid_new, signal.SIGKILL)
        raise

    with _LOCK:
        _LIVE_PROCS[clean_id] = proc
    ensure_monitor_started(store)
    return _enrich_row(dict(updated))


def reconcile_running(
    store,
    *,
    task_id: str = "",
    line: str = "",
    check_health: bool = False,
) -> list[dict[str, Any]]:
    """Probe running daemons outside SQLite transactions, rotate logs, auto-restart or alert on exit."""
    clauses = ["status='running'"]
    params: list[Any] = []
    if task_id:
        clauses.append("task_id=?")
        params.append(str(task_id).strip())
    if line:
        clauses.append("line=?")
        params.append(str(line).strip())
    with store.read() as db:
        candidates = rows(db, f"SELECT * FROM task_daemons WHERE {' AND '.join(clauses)} ORDER BY started_at DESC", tuple(params))
    if not candidates:
        return []

    auto_restart_targets: list[tuple[dict[str, Any], str]] = []
    exited_updates: list[tuple[dict[str, Any], str]] = []
    still_running: list[dict[str, Any]] = []
    for row in candidates:
        did = str(row["id"])
        alive, exit_reason = _check_process_status(row, fast=False)
        if not alive:
            reason_clean = exit_reason or "process_missing"
            with _LOCK:
                _HEALTH_CACHE.pop(did, None)
                _REAPED_REASONS.pop(did, None)
            pol = str(row.get("restart_policy") or "never").strip().lower()
            rcnt = _safe_int(row.get("restart_count"), 0)
            max_r = _safe_int(row.get("max_restarts"), 3)
            should_restart = rcnt < max_r and (
                pol == "always" or (pol == "on_failure" and is_abnormal_exit("exited", reason_clean))
            )
            if should_restart:
                auto_restart_targets.append((row, reason_clean))
            else:
                exited_updates.append((row, reason_clean))
            continue
        raw_log = str(row.get("log_path") or "").strip()
        if raw_log:
            _rotate_log_if_needed(Path(raw_log))
        still_running.append(row)
        if check_health and str(row.get("health_url") or "").strip():
            ok, code, err = _probe_health_url(str(row["health_url"]))
            _record_health_result(did, ok, code, err)

    for row, reason_clean in auto_restart_targets:
        did = str(row["id"])
        try:
            restart_daemon(
                store,
                did,
                line=str(row.get("line") or ""),
                task_id=str(row.get("task_id") or ""),
                reason=f"auto_restart:{reason_clean}",
                reset_count=False,
            )
            still_running.append(row)
        except Exception:
            exited_updates.append((row, f"{reason_clean};restart_failed"))

    if exited_updates:
        stamp = now()
        with store.tx() as db:
            for row, reason in exited_updates:
                did = str(row["id"])
                cur = db.execute(
                    "UPDATE task_daemons SET status='exited', exit_reason=?, stopped_at=?, updated_at=? WHERE id=? AND status='running'",
                    (reason, stamp, stamp, did),
                )
                with _LOCK:
                    _REAPED_REASONS.pop(did, None)
                if cur.rowcount and is_abnormal_exit("exited", reason):
                    last_alert = _safe_int(row.get("last_alert_at"), 0)
                    if (stamp - last_alert) >= _ALERT_COOLDOWN_SEC:
                        try:
                            from . import bot_hub
                            sent = bot_hub.notify_bot_thread_daemon_alert(
                                db,
                                str(row.get("task_id") or ""),
                                did,
                                str(row.get("label") or did),
                                reason,
                            )
                            if sent:
                                db.execute("UPDATE task_daemons SET last_alert_at=? WHERE id=?", (stamp, did))
                        except Exception:
                            pass
    return still_running


def list_daemons(
    store,
    *,
    task_id: str = "",
    line: str = "",
    status: str = "",
    probe: bool = True,
    check_health: bool = True,
) -> list[dict[str, Any]]:
    clean_tid = str(task_id or "").strip()
    clean_line = str(line or "").strip()
    clean_status = str(status or "").strip().lower()
    if clean_status == "all":
        clean_status = ""
    if clean_status and clean_status not in _VALID_STATUSES:
        raise Problem("无效的 daemon 状态过滤", 400)

    if clean_tid:
        with store.read() as db:
            t_row = one(db, "SELECT id, line FROM tasks WHERE id=?", (clean_tid,))
            if clean_line and str(t_row["line"] or "") != clean_line:
                raise Problem("跨组织线访问已拦截", 403)
            clean_line = clean_line or str(t_row["line"] or "")

    if probe:
        reconcile_running(store, task_id=clean_tid, line=clean_line, check_health=check_health)

    clauses: list[str] = []
    params: list[Any] = []
    if clean_tid:
        clauses.append("task_id=?")
        params.append(clean_tid)
    if clean_line:
        clauses.append("line=?")
        params.append(clean_line)
    if clean_status:
        clauses.append("status=?")
        params.append(clean_status)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with store.read() as db:
        items = rows(db, f"SELECT * FROM task_daemons {where_sql} ORDER BY started_at DESC, rowid DESC", tuple(params))
    out: list[dict[str, Any]] = []
    for r in items:
        rss_val = _sample_process_rss_mb(_safe_int(r.get("pid"), 0)) if (probe and str(r.get("status") or "") == "running") else None
        out.append(_enrich_row(r, rss_mb=rss_val))
    return out


def get_daemon(store, daemon_id: str, *, line: str = "", task_id: str = "") -> dict[str, Any]:
    clean_id = str(daemon_id or "").strip()
    if not clean_id:
        raise Problem("缺少 daemon_id", 400)
    with store.read() as db:
        row = one(db, "SELECT * FROM task_daemons WHERE id=?", (clean_id,))
    _assert_scope(row, line=line, task_id=task_id)
    return _enrich_row(row)


def stop_daemon(
    store,
    daemon_id: str,
    *,
    line: str = "",
    task_id: str = "",
    reason: str = "stopped_by_user",
    timeout_sec: float = 3.0,
) -> dict[str, Any]:
    clean_id = str(daemon_id or "").strip()
    if not clean_id:
        raise Problem("缺少 daemon_id", 400)
    clean_reason = str(reason or "stopped_by_user").strip()[:120] or "stopped_by_user"
    with store.read() as db:
        row = one(db, "SELECT * FROM task_daemons WHERE id=?", (clean_id,))
    _assert_scope(row, line=line, task_id=task_id)
    if str(row.get("status") or "") != "running":
        return _enrich_row(row)

    pid = _safe_int(row.get("pid"), 0)
    pgid = _safe_int(row.get("pgid"), 0) or pid
    with _LOCK:
        proc = _LIVE_PROCS.get(clean_id)

    wait_budget = max(0.2, min(10.0, float(timeout_sec)))
    final_status = "stopped"
    final_reason = clean_reason

    if proc is not None:
        if proc.poll() is not None:
            rc = proc.returncode if proc.returncode is not None else 0
            final_status = "exited"
            final_reason = _format_exit_code(rc)
        else:
            _kill_process_group(pid, pgid, signal.SIGTERM)
            deadline = time.monotonic() + wait_budget
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
            if proc.poll() is None:
                _kill_process_group(pid, pgid, signal.SIGKILL)
                try:
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
        with _LOCK:
            if _LIVE_PROCS.get(clean_id) is proc:
                _LIVE_PROCS.pop(clean_id, None)
    else:
        if not _pid_matches_daemon(pid, pgid, str(row.get("command_json") or "")):
            final_status = "exited"
            final_reason = "process_missing"
        else:
            _kill_process_group(pid, pgid, signal.SIGTERM)
            deadline = time.monotonic() + wait_budget
            while time.monotonic() < deadline:
                if not _pid_matches_daemon(pid, pgid, str(row.get("command_json") or "")):
                    break
                time.sleep(0.05)
            if _pid_matches_daemon(pid, pgid, str(row.get("command_json") or "")):
                _kill_process_group(pid, pgid, signal.SIGKILL)
                time.sleep(0.1)

    with _LOCK:
        _HEALTH_CACHE.pop(clean_id, None)
        _REAPED_REASONS.pop(clean_id, None)

    stamp = now()
    with store.tx() as db:
        db.execute(
            "UPDATE task_daemons SET status=?, exit_reason=?, stopped_at=?, updated_at=? WHERE id=?",
            (final_status, final_reason, stamp, stamp, clean_id),
        )
        updated = one(db, "SELECT * FROM task_daemons WHERE id=?", (clean_id,))
    return _enrich_row(updated)


def read_daemon_logs(
    store,
    daemon_id: str,
    *,
    line: str = "",
    task_id: str = "",
    lines: int = _DEFAULT_LOG_LINES,
) -> dict[str, Any]:
    row = get_daemon(store, daemon_id, line=line, task_id=task_id)
    max_lines = max(1, min(_MAX_LOG_LINES, _safe_int(lines, _DEFAULT_LOG_LINES)))
    raw_path = str(row.get("log_path") or "").strip()
    if not raw_path:
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "line": row["line"],
            "label": row["label"],
            "status": row["status"],
            "lines": [],
            "content": "",
            "truncated": False,
        }
    logs_root = _daemon_logs_root(store.root)
    log_path = Path(raw_path)
    try:
        resolved = log_path.resolve(strict=False)
        if not resolved.is_relative_to(logs_root):
            raise Problem("日志路径越界已拦截", 403)
        if not resolved.exists():
            return {
                "id": row["id"],
                "task_id": row["task_id"],
                "line": row["line"],
                "label": row["label"],
                "status": row["status"],
                "lines": [],
                "content": "",
                "truncated": False,
            }
        fd = os.open(str(resolved), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            st = os.fstat(fd)
            size = int(st.st_size)
            truncated = size > _MAX_LOG_TAIL_BYTES
            start_off = max(0, size - _MAX_LOG_TAIL_BYTES)
            if start_off > 0:
                os.lseek(fd, start_off, os.SEEK_SET)
            chunks: list[bytes] = []
            remaining = size - start_off
            while remaining > 0:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw_bytes = b"".join(chunks)
        finally:
            os.close(fd)
    except Problem:
        raise
    except OSError:
        return {
            "id": row["id"],
            "task_id": row["task_id"],
            "line": row["line"],
            "label": row["label"],
            "status": row["status"],
            "lines": [],
            "content": "",
            "truncated": False,
        }

    text = raw_bytes.decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    if truncated and all_lines:
        # Drop potentially partial first line when seeking mid-file.
        all_lines = all_lines[1:]
    if len(all_lines) > max_lines:
        all_lines = all_lines[-max_lines:]
        truncated = True
    return {
        "id": row["id"],
        "task_id": row["task_id"],
        "line": row["line"],
        "label": row["label"],
        "status": row["status"],
        "exit_reason": row["exit_reason"],
        "lines": all_lines,
        "content": "\n".join(all_lines),
        "truncated": truncated,
    }


def summary_by_task(db, *, line: str = "") -> dict[str, dict[str, Any]]:
    """Fast read-only projection for `/api/state` and `/api/bot/v4/workspace` (zero HTTP / ps)."""
    try:
        has_tbl = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_daemons'").fetchone()
    except Exception:
        return {}
    if not has_tbl:
        return {}
    clean_line = str(line or "").strip()
    if clean_line:
        all_rows = rows(
            db,
            """SELECT id, task_id, line, label, pid, status, exit_reason, health_url,
                      started_at, updated_at, stopped_at, restart_policy, restart_count, max_restarts
               FROM task_daemons
               WHERE line=? AND status IN ('running', 'exited')
               ORDER BY started_at DESC, rowid DESC""",
            (clean_line,),
        )
    else:
        all_rows = rows(
            db,
            """SELECT id, task_id, line, label, pid, status, exit_reason, health_url,
                      started_at, updated_at, stopped_at, restart_policy, restart_count, max_restarts
               FROM task_daemons
               WHERE status IN ('running', 'exited')
               ORDER BY started_at DESC, rowid DESC""",
        )
    out: dict[str, dict[str, Any]] = {}
    for r in all_rows:
        st = str(r.get("status") or "")
        did = str(r.get("id") or "")
        if st == "running":
            with _LOCK:
                proc = _LIVE_PROCS.get(did)
            if proc is not None and proc.poll() is not None:
                # Avoid showing stale running badge if host-owned child already exited between probes.
                rc = proc.returncode if proc.returncode is not None else 0
                r = {**r, "status": "exited", "exit_reason": _format_exit_code(rc)}
                st = "exited"
        comp = _compact_daemon(r)
        if st == "exited" and not comp["is_abnormal"]:
            continue
        tid = str(comp["task_id"])
        bucket = out.setdefault(
            tid,
            {
                "line": str(comp["line"]),
                "running_count": 0,
                "abnormal_count": 0,
                "unhealthy_count": 0,
                "daemons": [],
            },
        )
        if st == "running":
            bucket["running_count"] += 1
            if comp["health_ok"] is False and int(comp.get("health_fail_count") or 0) >= 1:
                bucket["unhealthy_count"] += 1
        elif comp["is_abnormal"]:
            bucket["abnormal_count"] += 1
        bucket["daemons"].append(comp)
    return out


def running_for_tasks(db, task_ids: list[str] | set[str], *, mark_exited: bool = False) -> list[dict[str, Any]]:
    """Return currently live running daemons linked to any of `task_ids` (fast PID check, zero HTTP)."""
    clean_ids = [str(tid).strip() for tid in task_ids if str(tid).strip()]
    if not clean_ids:
        return []
    try:
        has_tbl = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='task_daemons'").fetchone()
    except Exception:
        return []
    if not has_tbl:
        return []
    ph = ",".join("?" for _ in clean_ids)
    candidates = rows(
        db,
        f"SELECT * FROM task_daemons WHERE task_id IN ({ph}) AND status='running' ORDER BY started_at DESC",
        tuple(clean_ids),
    )
    live: list[dict[str, Any]] = []
    dead: list[tuple[str, str]] = []
    for row in candidates:
        alive, exit_reason = _check_process_status(row, fast=False)
        if alive:
            live.append(_compact_daemon(row))
        else:
            dead.append((str(row["id"]), exit_reason or "process_missing"))
    if mark_exited and dead:
        stamp = now()
        for did, reason in dead:
            db.execute(
                "UPDATE task_daemons SET status='exited', exit_reason=?, stopped_at=?, updated_at=? WHERE id=? AND status='running'",
                (reason, stamp, stamp, did),
            )
            with _LOCK:
                _HEALTH_CACHE.pop(did, None)
                _REAPED_REASONS.pop(did, None)
    return live


def attach(tasks: list[dict[str, Any]], summary_map: dict[str, dict[str, Any]]) -> None:
    """Attach sparse daemon summaries to task payload dicts without breaking legacy callers."""
    for task in tasks:
        tid = str(task.get("id") or "")
        info = summary_map.get(tid)
        if not info or info["line"] != str(task.get("line") or ""):
            task["running_daemons_count"] = 0
            task["abnormal_daemons_count"] = 0
            continue
        task["running_daemons_count"] = int(info["running_count"])
        task["abnormal_daemons_count"] = int(info["abnormal_count"])
        task["unhealthy_daemons_count"] = int(info["unhealthy_count"])
        task["daemons"] = info["daemons"]


def ensure_monitor_started(store) -> None:
    """Start at most one lightweight background probe loop per store path."""
    root_key = str(Path(store.root).expanduser().resolve())
    with _LOCK:
        if root_key in _MONITOR_THREADS:
            return
        stop_ev = threading.Event()
        _MONITOR_THREADS[root_key] = stop_ev

    def _loop() -> None:
        try:
            while not stop_ev.is_set():
                if stop_ev.wait(_probe_interval_sec()):
                    break
                if not store.path.exists():
                    break
                try:
                    reconcile_running(store, check_health=True)
                except Exception:
                    pass
        finally:
            with _LOCK:
                if _MONITOR_THREADS.get(root_key) is stop_ev:
                    _MONITOR_THREADS.pop(root_key, None)

    threading.Thread(target=_loop, daemon=True, name="veeco-daemon-monitor").start()


def stop_monitor(store_root: Path | str) -> None:
    root_key = str(Path(store_root).expanduser().resolve())
    with _LOCK:
        ev = _MONITOR_THREADS.pop(root_key, None)
    if ev is not None:
        ev.set()
