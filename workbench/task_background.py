"""Read-only evidence of work continuing after a task turn has returned."""
from __future__ import annotations

import json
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


def _progress(root, row, stamp):
    """Only indexed, regular files below this task. Never forward their contents."""
    ws = root / artifacts.safe_segment(row["line"], "personal") / artifacts.safe_segment(row["task"], "task")
    path = ws / row["rel_path"]
    try:
        if path.resolve() != path or not path.is_relative_to(ws):
            return None
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            return None
        updated = int(info.st_mtime)
        if not 0 <= stamp - updated < HEARTBEAT_TTL:
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            value = json.loads(f.read(65537))
        if not isinstance(value, dict) or not value:
            return None
        state = str(value.get("status", "")).lower()
        if state and state not in ("running", "monitoring", "active", "in_progress"):
            return None
        # A static progress report produced during delivery is not a heartbeat.
        beat = value.get("heartbeat_at")
        if beat is not None:
            if type(beat) is not int or not 0 <= stamp - beat < HEARTBEAT_TTL:
                return None
            updated = beat
        elif updated <= max(row["updated"], row["delivered"]):
            return None
        result = {"artifact_id": row["id"], "updated_at": updated}
        completed, total = value.get("completed"), value.get("total")
        if type(completed) is int and type(total) is int and 0 <= completed <= total <= 2**53 - 1 and total:
            if completed == total and not state:
                return None
            result.update(completed=completed, total=total)
        return result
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
    for row in db.execute("""SELECT id, line, session_id, next_run_at FROM schedules
            WHERE session_kind='task' AND status='active' AND repeat_kind!='once'
              AND next_run_at>0 ORDER BY next_run_at, id"""):
        item = active.setdefault(row["session_id"], {"line": row["line"]})
        if item["line"] == row["line"] and "schedule_id" not in item:
            item.update(schedule_id=row["id"], next_run_at=row["next_run_at"])
    if not store_root:
        return active
    stamp = int(time.time())
    base = None
    for row in db.execute("""SELECT a.id,a.task,a.line,a.rel_path,a.updated,
                   COALESCE(d.created,0) AS delivered
            FROM task_artifacts a JOIN tasks t ON t.id=a.task AND t.line=a.line
            LEFT JOIN deliveries d ON d.task=a.task
            WHERE lower(a.name) LIKE '%progress.json' AND t.status='done'"""):
        name = row["rel_path"].rsplit("/", 1)[-1].lower()
        if name != "progress.json" and not name.endswith(("-progress.json", "_progress.json", ".progress.json")):
            continue
        if base is None:
            try:
                base = artifacts.artifacts_root(store_root)
            except (OSError, RuntimeError):
                break
        progress = _progress(base, row, stamp)
        if progress:
            item = active.setdefault(row["task"], {"line": row["line"]})
            if progress["updated_at"] > item.get("updated_at", 0):
                item.pop("completed", None)
                item.pop("total", None)
                item.update(progress)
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
        if item and item["line"] == task.get("line") and task.get("status") == "done":
            task["background_activity"] = item
