"""Read-only evidence of work continuing after a task turn has returned."""
from __future__ import annotations

import json
from functools import lru_cache
import os
import stat
import threading
import time
from pathlib import Path

from . import artifacts

# A one-shot executor owns its process group. Never register a pooled CLI server.
_groups: dict[tuple[str, str, str], set[int]] = {}
_lock = threading.Lock()
HEARTBEAT_TTL = 90


def _surviving_group(pgid: int) -> bool:
    if pgid <= 1 or not hasattr(os, "killpg"):
        return False
    try:
        os.getpgid(pgid)
    except ProcessLookupError:
        # The leader was reaped. Signal zero checks existence without sending a signal.
        try:
            os.killpg(pgid, 0)
            return True
        except OSError:
            return False
    except OSError:
        return False
    return False  # Leader still present or PID reused.


def track_after_exit(env, pgid: int) -> None:
    key = tuple(env.get(k) for k in ("VEECO_RUNTIME_ROOT", "APLIOT_LINE", "APLIOT_TASK_ID"))
    if all(key) and pgid and _surviving_group(pgid):
        with _lock:
            _groups.setdefault(key, set()).add(pgid)


@lru_cache(maxsize=128)
def _unindexed_paths(ws, window):
    """Bounded recovery for running jobs and legacy full indexes. Cache names only."""
    found = []
    try:
        if ws.resolve() != ws or not ws.is_dir():
            return ()
        for n, (folder, dirs, files) in enumerate(os.walk(ws, followlinks=False)):
            if n >= 64:
                break
            base = Path(folder)
            if len(base.relative_to(ws).parts) >= artifacts.MAX_SCAN_DEPTH:
                dirs.clear()
            else:
                dirs[:] = sorted(d for d in dirs if not artifacts._should_ignore_name(d))[:64]
            for name in files:
                if artifacts.is_progress_file(name):
                    rel = (base / name).relative_to(ws).as_posix()
                    if not artifacts._is_ignored_rel_path(rel):
                        found.append(rel)
                        if len(found) == 16:
                            return tuple(found)
    except (OSError, RuntimeError, ValueError):
        return ()
    return tuple(found)


def _progress(root, row, stamp):
    """Allowlist numeric telemetry. Never forward paths, PIDs or free-form file contents."""
    ws = root / artifacts.safe_segment(row["line"], "personal") / artifacts.safe_segment(row["task"], "task")
    path = ws / row["rel_path"]
    try:
        if path.resolve() != path or not path.is_relative_to(ws):
            return None
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            return None
        updated = int(info.st_mtime)
        if not 0 <= stamp - updated < 86400:
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            value = json.loads(f.read(65537))
        if not isinstance(value, dict) or not value:
            return None
        state = str(value.get("status", "")).lower()
        if state not in ("", "running", "monitoring", "active", "in_progress", "failed", "error"):
            return None
        beat = value.get("heartbeat_at")
        if beat is not None:
            if type(beat) is not int or not 0 <= stamp - beat < 86400:
                return None
            fresh = stamp - beat < HEARTBEAT_TTL and stamp - updated < HEARTBEAT_TTL
            updated = beat
        elif (not row["id"] or updated <= max(row["updated"], row["delivered"])
              or stamp - updated >= HEARTBEAT_TTL):
            return None
        else:
            fresh = True
        status = "failed" if state in ("failed", "error") else ("live" if fresh else "stale")
        result = {"state":status, "updated_at":updated, "heartbeat":beat is not None}
        if row["id"]:
            result["artifact_id"] = row["id"]
        completed, total = value.get("completed"), value.get("total")
        if completed is None and total is None:
            completed, total = value.get("qualified"), value.get("target")
        if type(completed) is int and type(total) is int and 0 <= completed <= total <= 2**53 - 1 and total:
            if completed == total and not state:
                return None
            result.update(completed=completed, total=total)
        started = value.get("started_at")
        if type(started) is int and 0 < started <= updated:
            result["started_at"] = started
        worker_beat = value.get("worker_heartbeat_at")
        if type(worker_beat) is int and 0 < worker_beat <= stamp:
            result["worker_at"] = worker_beat
        # The monitor and worker may publish two files for one job.
        monitor = value.get("monitor_pid")
        key = monitor if type(monitor) is int and monitor > 1 else row["rel_path"]
        return key, result
    except (OSError, ValueError, RuntimeError):
        return None


def activity_map(db, store_root):
    """Sparse task projection. No status, revision, acknowledgement or scheduling writes."""
    active = {}
    root = str(Path(store_root).resolve()) if store_root else ""
    with _lock:
        for key, groups in list(_groups.items()):
            if key[0] != root:
                continue
            live = {pgid for pgid in groups if _surviving_group(pgid)}
            if live:
                _groups[key] = live
                active[key[2]] = {"line": key[1], "process_groups": len(live)}
            else:
                del _groups[key]
    # A planned run is not a live process. Scheduling stays on its own surface.
    if not store_root:
        return active
    stamp = int(time.time())
    base = Path(os.getenv("APLIOT_ARTIFACTS_DIR") or Path(root) / "artifacts").expanduser().resolve()
    reports = {}
    indexed = set()

    def collect(row):
        found = _progress(base, row, stamp)
        if not found:
            return
        key, value = found
        group = reports.setdefault((row["task"], row["line"]), {})
        prior = group.get(key)
        if not prior or value["updated_at"] > prior["updated_at"]:
            group[key] = value
        if prior:
            for field in ("started_at", "worker_at"):
                if field in prior or field in value:
                    group[key][field] = max(prior.get(field, 0), value.get(field, 0))

    # SQLite otherwise repeats a project-wide scan for every task on that line.
    for row in db.execute("""SELECT a.id,a.task,a.line,a.rel_path,a.updated,
                   COALESCE(d.created,0) AS delivered
            FROM task_artifacts a CROSS JOIN tasks t ON t.id=a.task AND t.line=a.line
            LEFT JOIN deliveries d ON d.task=a.task WHERE lower(a.name) LIKE '%progress.json'"""):
        if artifacts.is_progress_file(row["rel_path"].rsplit("/",1)[-1]):
            indexed.add((row["task"], row["rel_path"]))
            collect(row)
    # Running rounds may not have indexed their outputs yet. Never rewrite old task records.
    for tid, line in db.execute("""SELECT id,line FROM tasks WHERE status='running'
                OR id IN (SELECT task FROM task_artifacts GROUP BY task HAVING count(*)>=?)""",
                (artifacts.MAX_SCAN_FILES,)):
        ws = base / artifacts.safe_segment(line, "personal") / artifacts.safe_segment(tid, "task")
        for rel in _unindexed_paths(ws, stamp // 30):
            if (tid, rel) not in indexed:
                collect(dict(task=tid,line=line,id="",rel_path=rel,updated=0,delivered=0))
    for (tid, line), jobs in reports.items():
        item = active.setdefault(tid, {"line":line})
        if line != item["line"]:
            continue
        entries = sorted(jobs.values(),key=lambda r:(r["state"]=="live",r["updated_at"]),reverse=True)
        item["reports"] = entries
        latest = db.execute("SELECT created FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC LIMIT 1",
                            (tid,)).fetchone()
        if latest:
            item["instruction_at"] = int(latest[0])
        if entries[0]["state"] == "live":
            item.update(entries[0])
    if active:
        ids = tuple(active)
        placeholders = ",".join("?" for _ in ids)
        # Finished/archived DAG rows can lack the tree preview in the rail.
        for row in db.execute(f"""SELECT DISTINCT n.matter_id, n.linked_task_id, m.line
                FROM bot_task_nodes n JOIN bot_matters m ON m.id=n.matter_id
                WHERE n.linked_task_id IN ({placeholders}) ORDER BY n.matter_id""", ids):
            item = active.get(row["linked_task_id"])
            if item and item["line"] == row["line"]:
                item.setdefault("matter_ids", []).append(row["matter_id"])
    return active


def attach(tasks, active):
    for task in tasks:
        item = active.get(task.get("id"))
        if not item or item["line"] != task.get("line"):
            continue
        if item.get("reports"):
            task["background_reports"] = item["reports"]
            task["background_instruction_at"] = item.get("instruction_at")
        if item.get("state") == "live" or item.get("process_groups"):
            task["background_activity"] = {k:v for k,v in item.items() if k != "reports"}


def task_evidence(db, store_root):
    """Give the secretary the same activity evidence as the task rail."""
    if not store_root:
        return {}
    active = activity_map(db, store_root)
    live = {}
    for tid, item in active.items():
        if not (item.get("reports") or item.get("process_groups")):
            continue
        row = db.execute("""SELECT status FROM tasks WHERE id=? AND line=?
                          AND NOT EXISTS (SELECT 1 FROM meta WHERE key='archive:task:'||tasks.id)""",
                         (tid, item["line"])).fetchone()
        if row:
            latest = (item.get("reports") or [{}])[0]
            label = {"live":"监控中", "stale":"心跳过期", "failed":"后台失败"}.get(latest.get("state"))
            live[tid] = {"状态":label or "后台运行中", "line":item["line"],
                         "turn_status":row[0],
                         "active":bool(item.get("state") == "live" or item.get("process_groups"))}
            if latest.get("total"):
                live[tid]["进度"] = f"{latest['completed']}/{latest['total']}"
    return live
