"""Scheduled tasks (automations): standalone or session-linked recurring/one-shot runs."""
import calendar
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .store import AGENTS, FLOWS, Problem, confirm, continue_task, create_candidate, field, infer_flow, now, one, pack, rows, uid

REPEAT_KINDS = ("once", "hourly", "daily", "weekly", "monthly", "custom")
EXEC_MODES = ("full", "sandbox", "computer_use")
CONFIRM_MODES = ("auto", "pending")
SESSION_KINDS = ("", "task", "thread", "workflow", "goal")
SESSION_MODES = ("followup", "new_task")
WEEKDAY_NAMES = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}

_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS schedules(
 id TEXT PRIMARY KEY,
 line TEXT NOT NULL REFERENCES lines,
 title TEXT NOT NULL,
 instructions TEXT NOT NULL,
 repeat_kind TEXT NOT NULL DEFAULT 'daily',
 time_of_day TEXT NOT NULL DEFAULT '09:00',
 weekday INTEGER NOT NULL DEFAULT 1,
 day_of_month INTEGER NOT NULL DEFAULT 1,
 interval_hours INTEGER NOT NULL DEFAULT 1,
 cron_expr TEXT NOT NULL DEFAULT '',
 run_at INTEGER NOT NULL DEFAULT 0,
 timezone TEXT NOT NULL DEFAULT '',
 flow TEXT NOT NULL DEFAULT 'brief',
 agent TEXT NOT NULL DEFAULT 'auto',
 exec_mode TEXT NOT NULL DEFAULT 'full',
 confirm_mode TEXT NOT NULL DEFAULT 'auto',
 session_kind TEXT NOT NULL DEFAULT '',
 session_id TEXT NOT NULL DEFAULT '',
 session_mode TEXT NOT NULL DEFAULT 'followup',
 status TEXT NOT NULL DEFAULT 'active',
 next_run_at INTEGER NOT NULL DEFAULT 0,
 last_run_at INTEGER NOT NULL DEFAULT 0,
 last_task_id TEXT NOT NULL DEFAULT '',
 last_error TEXT NOT NULL DEFAULT '',
 run_count INTEGER NOT NULL DEFAULT 0,
 misfire_grace_sec INTEGER NOT NULL DEFAULT 3600,
 consecutive_failures INTEGER NOT NULL DEFAULT 0,
 max_consecutive_failures INTEGER NOT NULL DEFAULT 3,
 request_key TEXT NOT NULL DEFAULT '',
 version INTEGER NOT NULL DEFAULT 1,
 created INTEGER NOT NULL,
 updated INTEGER NOT NULL,
 UNIQUE(line, request_key)
);
CREATE TABLE IF NOT EXISTS schedule_runs(
 id TEXT PRIMARY KEY,
 schedule_id TEXT NOT NULL REFERENCES schedules ON DELETE CASCADE,
 scheduled_for INTEGER NOT NULL,
 started_at INTEGER NOT NULL,
 task_id TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'triggered',
 summary TEXT NOT NULL DEFAULT '',
 UNIQUE(schedule_id, scheduled_for)
);
"""


def ensure_schema_columns(db) -> None:
    """Idempotent additive migration for schedule resilience columns."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(schedules)").fetchall()}
    if not cols:
        return
    if "misfire_grace_sec" not in cols:
        db.execute("ALTER TABLE schedules ADD COLUMN misfire_grace_sec INTEGER NOT NULL DEFAULT 3600")
    if "consecutive_failures" not in cols:
        db.execute("ALTER TABLE schedules ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0")
    if "max_consecutive_failures" not in cols:
        db.execute("ALTER TABLE schedules ADD COLUMN max_consecutive_failures INTEGER NOT NULL DEFAULT 3")


def _resolve_tz(tz_name: str):
    clean = str(tz_name or "").strip()
    if not clean:
        return datetime.now().astimezone().tzinfo
    try:
        return ZoneInfo(clean)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise Problem("无效的时区设置") from exc


def _parse_hhmm(raw: str, default: str = "09:00") -> tuple[int, int]:
    text = str(raw or "").strip() or default
    m = _HHMM_RE.match(text)
    if not m:
        raise Problem("时间格式无效（需 HH:MM）")
    hour, minute = int(m.group(1)), int(m.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise Problem("时间超出有效范围（00:00–23:59）")
    return hour, minute


def _parse_once_timestamp(data: dict, tz) -> int:
    raw_run_at = data.get("run_at")
    if raw_run_at not in (None, "", 0, "0"):
        try:
            ts = int(raw_run_at)
        except (TypeError, ValueError) as exc:
            raise Problem("一次性执行时间格式无效") from exc
        if ts > 0:
            return ts
    date_str = str(data.get("once_date") or "").strip()
    time_str = str(data.get("once_time") or data.get("time_of_day") or "09:00").strip()
    if not date_str:
        raise Problem("请选择一次性定时任务的执行日期")
    dm = _DATE_RE.match(date_str)
    if not dm:
        raise Problem("执行日期格式无效（需 YYYY-MM-DD）")
    year, month, day = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
    hour, minute = _parse_hhmm(time_str)
    try:
        dt = datetime(year, month, day, hour, minute, 0, tzinfo=tz)
    except ValueError as exc:
        raise Problem("执行日期不存在") from exc
    return int(dt.timestamp())


def _parse_cron_field(token: str, lo: int, hi: int, *, sunday_alias: bool = False) -> set[int]:
    out: set[int] = set()
    for part in token.split(","):
        part = part.strip()
        if not part:
            raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
        step = 1
        if "/" in part:
            pieces = part.split("/")
            if len(pieces) != 2 or not pieces[1].isdigit():
                raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
            step = int(pieces[1])
            if step <= 0:
                raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
            base = pieces[0]
        else:
            base = part
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            bounds = base.split("-")
            if len(bounds) != 2 or not bounds[0].isdigit() or not bounds[1].isdigit():
                raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
            start, end = int(bounds[0]), int(bounds[1])
            if start > end or start < lo or end > hi:
                raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
        elif base.isdigit():
            val = int(base)
            if val < lo or val > hi:
                raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
            start, end = val, (hi if "/" in part else val)
        else:
            raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
        for v in range(start, end + 1, step):
            out.add(0 if (sunday_alias and v == 7) else v)
    if not out:
        raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
    return out


def _parse_cron(expr: str) -> tuple[set[int], set[int], set[int], set[int], set[int], bool, bool]:
    parts = str(expr or "").strip().split()
    if len(parts) != 5:
        raise Problem("Cron 表达式格式无效（需 5 段：分 时 日 月 周）")
    mins = _parse_cron_field(parts[0], 0, 59)
    hours = _parse_cron_field(parts[1], 0, 23)
    doms = _parse_cron_field(parts[2], 1, 31)
    months = _parse_cron_field(parts[3], 1, 12)
    dows = _parse_cron_field(parts[4], 0, 7, sunday_alias=True)
    dom_wild = parts[2] == "*"
    dow_wild = parts[4] == "*"
    return mins, hours, doms, months, dows, dom_wild, dow_wild


def _cron_day_matches(dt: datetime, doms: set[int], dows: set[int], dom_wild: bool, dow_wild: bool) -> bool:
    cron_dow = (dt.weekday() + 1) % 7
    dom_ok = dt.day in doms
    dow_ok = cron_dow in dows
    if dom_wild and dow_wild:
        return True
    if dom_wild:
        return dow_ok
    if dow_wild:
        return dom_ok
    return dom_ok or dow_ok


def compute_next_run(spec: dict, after_ts: int) -> int:
    """Compute the next Unix timestamp strictly greater than after_ts."""
    kind = str(spec.get("repeat_kind") or "daily").strip().lower()
    if kind not in REPEAT_KINDS:
        raise Problem("未知的重复周期")
    tz = _resolve_tz(spec.get("timezone") or "")
    if kind == "once":
        run_at = int(spec.get("run_at") or 0)
        return run_at if run_at > after_ts else 0

    dt_after = datetime.fromtimestamp(after_ts, tz=tz)
    hour, minute = _parse_hhmm(spec.get("time_of_day") or "09:00")

    if kind == "hourly":
        interval = int(spec.get("interval_hours") or 1)
        if not 1 <= interval <= 24:
            raise Problem("每小时间隔需在 1–24 之间")
        base = dt_after.replace(minute=0, second=0, microsecond=0)
        for offset in range(0, 49):
            cand_hour = base + timedelta(hours=offset)
            cand = cand_hour.replace(minute=minute)
            if int(cand.timestamp()) <= after_ts:
                continue
            if interval == 1 or (cand.hour % interval == 0):
                return int(cand.timestamp())
        return int((base + timedelta(hours=1)).replace(minute=minute).timestamp())

    if kind == "daily":
        d = dt_after.date()
        cand = datetime(d.year, d.month, d.day, hour, minute, 0, tzinfo=tz)
        if int(cand.timestamp()) <= after_ts:
            d2 = d + timedelta(days=1)
            cand = datetime(d2.year, d2.month, d2.day, hour, minute, 0, tzinfo=tz)
        return int(cand.timestamp())

    if kind == "weekly":
        wd = int(spec.get("weekday") or 1)
        if not 1 <= wd <= 7:
            raise Problem("每周执行日需在周一至周日之间")
        delta = (wd - dt_after.isoweekday()) % 7
        d = dt_after.date() + timedelta(days=delta)
        cand = datetime(d.year, d.month, d.day, hour, minute, 0, tzinfo=tz)
        if int(cand.timestamp()) <= after_ts:
            d2 = d + timedelta(days=7)
            cand = datetime(d2.year, d2.month, d2.day, hour, minute, 0, tzinfo=tz)
        return int(cand.timestamp())

    if kind == "monthly":
        dom = int(spec.get("day_of_month") or 1)
        if not 1 <= dom <= 31:
            raise Problem("每月执行日需在 1–31 之间")
        y, m = dt_after.year, dt_after.month
        for _ in range(13):
            last_day = calendar.monthrange(y, m)[1]
            cand = datetime(y, m, min(dom, last_day), hour, minute, 0, tzinfo=tz)
            if int(cand.timestamp()) > after_ts:
                return int(cand.timestamp())
            m += 1
            if m > 12:
                m = 1
                y += 1
        return 0

    # custom 5-field cron
    mins, hours, doms, months, dows, dom_wild, dow_wild = _parse_cron(spec.get("cron_expr") or "")
    start = dt_after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = start + timedelta(days=366)
    cur = start
    while cur < limit:
        if cur.month not in months:
            y, m = cur.year, cur.month + 1
            if m > 12:
                m = 1
                y += 1
            cur = datetime(y, m, 1, 0, 0, 0, tzinfo=tz)
            continue
        if not _cron_day_matches(cur, doms, dows, dom_wild, dow_wild):
            next_d = cur.date() + timedelta(days=1)
            cur = datetime(next_d.year, next_d.month, next_d.day, 0, 0, 0, tzinfo=tz)
            continue
        if cur.hour not in hours:
            cur = (cur + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
            continue
        if cur.minute not in mins:
            cur = cur + timedelta(minutes=1)
            continue
        return int(cur.timestamp())
    raise Problem("Cron 表达式在未来一年内没有可触发时间")


def format_summary(row: dict) -> str:
    kind = str(row.get("repeat_kind") or "daily")
    tz = _resolve_tz(row.get("timezone") or "")
    if kind == "once":
        ts = int(row.get("run_at") or 0)
        if ts > 0:
            dt = datetime.fromtimestamp(ts, tz=tz)
            return f"一次性 · {dt.strftime('%m-%d %H:%M')}"
        return "一次性"
    hh, mm = _parse_hhmm(row.get("time_of_day") or "09:00")
    if kind == "hourly":
        iv = max(1, int(row.get("interval_hours") or 1))
        return f"每小时 · :{mm:02d}" if iv == 1 else f"每 {iv} 小时 · :{mm:02d}"
    if kind == "daily":
        return f"每天 {hh:02d}:{mm:02d}"
    if kind == "weekly":
        wd = int(row.get("weekday") or 1)
        return f"每{WEEKDAY_NAMES.get(wd, '周一')} {hh:02d}:{mm:02d}"
    if kind == "monthly":
        dom = int(row.get("day_of_month") or 1)
        return f"每月 {dom} 日 {hh:02d}:{mm:02d}"
    if kind == "custom":
        return f"自定义 · {str(row.get('cron_expr') or '').strip()}"
    return kind


def _linked_goal_id(row: dict) -> str:
    sk = str(row.get("session_kind") or "").strip()
    sid = str(row.get("session_id") or "").strip()
    if sk == "goal" and sid:
        return sid
    if not sk:
        req_k = str(row.get("request_key") or "")
        if req_k.startswith("goal_due_"):
            return req_k.removeprefix("goal_due_").strip()
    return ""


def _enrich_rows(db, items: list[dict], *, include_runs: bool = True) -> list[dict]:
    if not items:
        return []
    task_titles = {
        r["id"]: r["title"]
        for r in rows(db, "SELECT id, title FROM candidates")
    }
    thread_titles = {
        r["id"]: r["title"]
        for r in rows(db, "SELECT id, title FROM agent_threads")
    }
    workflow_titles = {}
    try:
        workflow_titles = {
            r["id"]: r["name"]
            for r in rows(db, "SELECT id, name FROM my_workflows WHERE archived=0")
        }
    except Exception:
        pass
    goal_titles = {}
    try:
        goal_titles = {
            r["id"]: r["title"]
            for r in rows(db, "SELECT id, title FROM goals")
        }
    except Exception:
        pass
    runs_by_sched: dict[str, list[dict]] = {}
    if include_runs:
        run_rows = rows(
            db,
            """SELECT r.id, r.schedule_id, r.scheduled_for, r.started_at, r.task_id, r.status, r.summary,
                      c.title AS task_title, t.status AS task_status, t.revision AS task_revision
               FROM schedule_runs r
               LEFT JOIN candidates c ON c.id = r.task_id
               LEFT JOIN tasks t ON t.id = r.task_id
               ORDER BY r.started_at DESC, r.rowid DESC""",
        )
        for rr in run_rows:
            bucket = runs_by_sched.setdefault(rr["schedule_id"], [])
            if len(bucket) < 6:
                bucket.append(rr)
    out = []
    for item in items:
        row = dict(item)
        try:
            row["summary"] = format_summary(row)
        except Problem:
            row["summary"] = row.get("repeat_kind") or ""
        sk = row.get("session_kind") or ""
        sid = row.get("session_id") or ""
        if sk == "task" and sid:
            row["session_title"] = task_titles.get(sid, "")
            row["session_exists"] = sid in task_titles
            row["source_kind"] = "session"
            row["source_label"] = "关联会话"
        elif sk == "thread" and sid:
            row["session_title"] = thread_titles.get(sid, "")
            row["session_exists"] = sid in thread_titles
            row["source_kind"] = "session"
            row["source_label"] = "关联会话"
        elif sk == "workflow" and sid:
            row["session_title"] = workflow_titles.get(sid, "")
            row["session_exists"] = sid in workflow_titles
            row["source_kind"] = "workflow"
            row["source_label"] = "自定义流程"
        elif sk == "goal" and sid:
            row["session_title"] = goal_titles.get(sid, "")
            row["session_exists"] = sid in goal_titles
            row["source_kind"] = "goal"
            row["source_label"] = "目标复盘"
        else:
            row["session_title"] = ""
            row["session_exists"] = False
            req_k = str(row.get("request_key") or "")
            if req_k.startswith("goal_due_"):
                gid = req_k.removeprefix("goal_due_")
                row["session_kind"] = "goal"
                row["session_id"] = gid
                row["session_title"] = goal_titles.get(gid, "")
                row["session_exists"] = gid in goal_titles
                row["source_kind"] = "goal"
                row["source_label"] = "目标复盘"
            else:
                row["source_kind"] = "standalone"
                row["source_label"] = "轻定时"
        if include_runs:
            row["recent_runs"] = runs_by_sched.get(row["id"], [])
        out.append(row)
    return out


def listing(db) -> list[dict]:
    items = rows(
        db,
        """SELECT * FROM schedules
           ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
                    CASE WHEN next_run_at > 0 THEN next_run_at ELSE 9999999999 END ASC,
                    updated DESC, rowid DESC""",
    )
    return _enrich_rows(db, items, include_runs=True)


def for_session(db, session_kind: str, session_id: str) -> list[dict]:
    if session_kind == "goal":
        items = rows(
            db,
            """SELECT * FROM schedules
               WHERE (session_kind='goal' AND session_id=?)
                  OR (session_kind='' AND request_key=?)
               ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
                        CASE WHEN next_run_at > 0 THEN next_run_at ELSE 9999999999 END ASC,
                        updated DESC, rowid DESC""",
            (session_id, f"goal_due_{session_id}"),
        )
    else:
        items = rows(
            db,
            """SELECT * FROM schedules
               WHERE session_kind=? AND session_id=?
               ORDER BY CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 ELSE 2 END,
                        updated DESC, rowid DESC""",
            (session_kind, session_id),
        )
    return _enrich_rows(db, items, include_runs=False)


def _normalize_spec(db, data: dict, *, existing: dict | None = None) -> dict:
    line = str(data.get("line") if data.get("line") is not None else (existing["line"] if existing else "")).strip()
    if not line:
        raise Problem("请选择所属项目")
    one(db, "SELECT id FROM lines WHERE id=?", (line,))

    raw_inst = data.get("instructions") if "instructions" in data else (existing["instructions"] if existing else "")
    instructions = field({"instructions": raw_inst}, "instructions", 40000)

    raw_title = data.get("title") if "title" in data else (existing["title"] if existing else "")
    title = str(raw_title or "").strip()
    if not title:
        first_line = next((ln.strip() for ln in instructions.splitlines() if ln.strip()), "")
        title = (first_line or "定时任务")[:60]
    if len(title) > 120:
        raise Problem("任务名称不能超过 120 字")

    repeat_kind = str(data.get("repeat_kind") if data.get("repeat_kind") is not None else (existing["repeat_kind"] if existing else "daily")).strip().lower()
    if repeat_kind not in REPEAT_KINDS:
        raise Problem("未知的重复周期")

    tz_name = str(data.get("timezone") if "timezone" in data else (existing["timezone"] if existing else "")).strip()
    tz = _resolve_tz(tz_name)

    time_raw = data.get("time_of_day") if "time_of_day" in data else (existing["time_of_day"] if existing else "09:00")
    if repeat_kind == "hourly" and "hourly_minute" in data and str(data.get("hourly_minute") or "").strip() != "":
        hm = int(data["hourly_minute"])
        if not 0 <= hm <= 59:
            raise Problem("分钟超出有效范围（0–59）")
        time_of_day = f"00:{hm:02d}"
    else:
        hh, mm = _parse_hhmm(str(time_raw or "09:00"))
        time_of_day = f"{hh:02d}:{mm:02d}"

    try:
        weekday = int(data.get("weekday") if data.get("weekday") not in (None, "") else (existing["weekday"] if existing else 1))
    except (TypeError, ValueError) as exc:
        raise Problem("星期参数无效") from exc
    if not 1 <= weekday <= 7:
        raise Problem("每周执行日需在周一至周日之间")

    try:
        day_of_month = int(data.get("day_of_month") if data.get("day_of_month") not in (None, "") else (existing["day_of_month"] if existing else 1))
    except (TypeError, ValueError) as exc:
        raise Problem("日期参数无效") from exc
    if not 1 <= day_of_month <= 31:
        raise Problem("每月执行日需在 1–31 之间")

    try:
        interval_hours = int(data.get("interval_hours") if data.get("interval_hours") not in (None, "") else (existing["interval_hours"] if existing else 1))
    except (TypeError, ValueError) as exc:
        raise Problem("间隔小时参数无效") from exc
    if not 1 <= interval_hours <= 24:
        raise Problem("每小时间隔需在 1–24 之间")

    cron_expr = str(data.get("cron_expr") if "cron_expr" in data else (existing["cron_expr"] if existing else "")).strip()
    if repeat_kind == "custom":
        _parse_cron(cron_expr)

    run_at = int(existing["run_at"]) if existing else 0
    if repeat_kind == "once":
        if any(k in data for k in ("run_at", "once_date", "once_time")):
            run_at = _parse_once_timestamp(data, tz)
        elif not existing or not run_at:
            run_at = _parse_once_timestamp(data, tz)

    agent = str(data.get("agent") if data.get("agent") is not None else (existing["agent"] if existing else "auto")).strip() or "auto"
    if agent not in AGENTS:
        raise Problem("未知的执行引擎")

    exec_mode = str(data.get("exec_mode") if data.get("exec_mode") is not None else (existing["exec_mode"] if existing else "full")).strip().lower() or "full"
    from .store import validate_task_exec_mode
    exec_mode = validate_task_exec_mode(exec_mode)

    confirm_mode = str(data.get("confirm_mode") if data.get("confirm_mode") is not None else (existing["confirm_mode"] if existing else "auto")).strip().lower() or "auto"
    if confirm_mode not in CONFIRM_MODES:
        raise Problem("未知的触发方式")

    raw_flow = str(data.get("flow") if data.get("flow") is not None else (existing["flow"] if existing else "")).strip().lower()
    flow = raw_flow if raw_flow in FLOWS else infer_flow(title, instructions, agent=agent, exec_mode=exec_mode)

    session_kind = str(data.get("session_kind") if "session_kind" in data else (existing["session_kind"] if existing else "")).strip().lower()
    session_id = str(data.get("session_id") if "session_id" in data else (existing["session_id"] if existing else "")).strip()
    if session_kind not in SESSION_KINDS:
        raise Problem("未知的关联会话类型")
    if not session_kind or not session_id:
        session_kind = ""
        session_id = ""
    elif session_kind == "task":
        t_row = one(db, "SELECT id, line FROM tasks WHERE id=?", (session_id,))
        if t_row["line"] != line:
            raise Problem("关联会话与所属项目不一致")
    elif session_kind == "thread":
        one(db, "SELECT id FROM agent_threads WHERE id=?", (session_id,))
    elif session_kind == "workflow":
        from . import my_workflows
        my_workflows.ensure_schema(db)
        one(db, "SELECT id FROM my_workflows WHERE id=? AND archived=0", (session_id,))
    elif session_kind == "goal":
        g_row = one(db, "SELECT id, line FROM goals WHERE id=?", (session_id,))
        if g_row["line"] != line:
            raise Problem("关联专项与所属项目不一致")

    session_mode = str(data.get("session_mode") if data.get("session_mode") is not None else (existing["session_mode"] if existing else "followup")).strip().lower() or "followup"
    if session_mode not in SESSION_MODES:
        raise Problem("未知的会话关联方式")

    return {
        "line": line,
        "title": title,
        "instructions": instructions,
        "repeat_kind": repeat_kind,
        "time_of_day": time_of_day,
        "weekday": weekday,
        "day_of_month": day_of_month,
        "interval_hours": interval_hours,
        "cron_expr": cron_expr,
        "run_at": run_at,
        "timezone": tz_name,
        "flow": flow,
        "agent": agent,
        "exec_mode": exec_mode,
        "confirm_mode": confirm_mode,
        "session_kind": session_kind,
        "session_id": session_id,
        "session_mode": session_mode,
    }


def _default_criteria(flow: str) -> str:
    if flow == "archive":
        return "逐字保留原文并校验内容摘要"
    if flow == "quick":
        return ""
    if flow == "build":
        return "附真实构建验证与改动说明"
    return "完整回应交办内容，注明依据和待验证事项"


def _not_before(db, sid: str) -> int:
    row = db.execute("SELECT value FROM meta WHERE key=?", ("schedule_not_before:" + sid,)).fetchone()
    if not row:
        return 0
    try:
        start = int(row[0])
        if start <= 0:
            raise ValueError
        return start
    except (TypeError, ValueError) as exc:
        raise Problem("定时任务的开始日期无效，请重新设置。") from exc


def _windowed_next(spec, stamp, start):
    # compute_next_run is exclusive. The first local midnight itself is eligible.
    return compute_next_run(spec, max(stamp, start - 1))


def _trigger_one(db, s: dict, cur_ts: int, *, manual: bool = False, store_root=None) -> str | None:
    scheduled_for = cur_ts if manual else int(s.get("next_run_at") or cur_ts)
    misfire_grace = int(s.get("misfire_grace_sec") or 3600)
    if not manual and misfire_grace > 0 and (cur_ts - scheduled_for) > misfire_grace:
        nxt_after_miss = _windowed_next(s, cur_ts, _not_before(db, s["id"]))
        db.execute(
            "UPDATE schedules SET next_run_at=?, last_error=?, updated=? WHERE id=?",
            (nxt_after_miss, f"跳过逾期触发窗口（延迟 {cur_ts - scheduled_for}s > {misfire_grace}s），已对齐下次时间", cur_ts, s["id"]),
        )
        return None
    start = _not_before(db, s["id"])
    if start and scheduled_for < start:
        if manual:
            raise Problem("尚未到达已确认的开始日期。", 409)
        # An older editor may have computed a date before the lower bound.
        db.execute("UPDATE schedules SET next_run_at=? WHERE id=?",
                   (_windowed_next(s, cur_ts, start), s["id"]))
        return None
    dup = db.execute(
        "SELECT task_id FROM schedule_runs WHERE schedule_id=? AND scheduled_for=?",
        (s["id"], scheduled_for),
    ).fetchone()
    if dup:
        return dup["task_id"]

    triggered_task_id = ""
    run_status = "triggered"
    run_summary = ""

    if s.get("session_kind") == "workflow" and s.get("session_id"):
        from . import my_workflows
        my_workflows.ensure_schema(db)
        wf_row = db.execute(
            "SELECT id, enabled FROM my_workflows WHERE id=? AND archived=0",
            (s["session_id"],),
        ).fetchone()
        if not wf_row:
            raise Problem("关联的自定义流程已删除", 404)
        wf_run = my_workflows.start_workflow_run(
            db,
            store_root,
            s["session_id"],
            {
                "input": s.get("instructions") or "",
                "trigger_source": "manual" if manual else "schedule",
            },
        )
        triggered_task_id = str(wf_run.get("id") or "")
        wf_st = str(wf_run.get("status") or "done")
        if wf_st == "waiting_gate":
            run_status = "pending"
            run_summary = "流程已运行至人工审核点，等待拍板"
        elif wf_st == "failed":
            run_status = "failed"
            run_summary = f"流程执行失败：{str(wf_run.get('error') or '')[:80]}"
        else:
            run_status = "triggered"
            run_summary = "已自动运行自定义流程"
    else:
        use_followup = (
            s.get("session_kind") == "task"
            and bool(s.get("session_id"))
            and s.get("session_mode") == "followup"
        )
        if use_followup:
            t_row = db.execute("SELECT id, status FROM tasks WHERE id=?", (s["session_id"],)).fetchone()
            if t_row:
                if t_row["status"] in ("running", "publishing"):
                    if manual:
                        raise Problem("关联会话当前正在执行中，请等待本轮完成后再立即运行", 409)
                    db.execute(
                        "UPDATE schedules SET next_run_at=?, last_error=?, updated=? WHERE id=?",
                        (cur_ts + 30, "关联会话仍在执行中，30 秒后重试", cur_ts, s["id"]),
                    )
                    return None
                res = continue_task(
                    db,
                    s["session_id"],
                    {
                        "prompt": (
                            f"{s['instructions']}\n\n"
                            "[RESUME-LINK 周期增量协议] 请先简要回显上轮关键发现与未闭环项，再仅核查本周期新增变化；"
                            "若无新异常或实质变动，请在结尾明确标注 [NO_NEW_ALERT] 以便静默归档。"
                        ),
                        "agent": s["agent"],
                        "exec_mode": s.get("exec_mode") or "full",
                    },
                )
                triggered_task_id = s["session_id"]
                run_summary = f"在关联会话推进第 {res.get('round', '')} 轮"
            else:
                use_followup = False

        if not use_followup:
            next_num = int(s.get("run_count") or 0) + 1
            title = s["title"] if (s["repeat_kind"] == "once" and next_num == 1) else f"{s['title']} · 第 {next_num} 次"
            body = s["instructions"]
            if s.get("session_kind") == "thread" and s.get("session_id"):
                th = db.execute("SELECT title FROM agent_threads WHERE id=?", (s["session_id"],)).fetchone()
                if th and th["title"]:
                    body = f"[关联会话：{th['title']}]\n\n{body}"
            flow = s.get("flow") if s.get("flow") in FLOWS else infer_flow(title, body, agent=s["agent"], exec_mode=s.get("exec_mode") or "full")
            raw_goal_id = _linked_goal_id(s)
            goal_id = ""
            if raw_goal_id:
                g_row = db.execute("SELECT id FROM goals WHERE id=? AND line=?", (raw_goal_id, s["line"])).fetchone()
                if g_row:
                    goal_id = str(g_row["id"])
            cand_payload = {
                "line": s["line"],
                "title": title[:180],
                "body": body[:40000],
                "flow": flow,
                "criteria": _default_criteria(flow),
                "agent": s["agent"],
                "reviewer": "auto",
                "target": "",
                "exec_mode": s.get("exec_mode") or "full",
            }
            if goal_id:
                cand_payload["goal"] = goal_id
            cid = create_candidate(
                db,
                cand_payload,
                source=f"schedule:{s['id']}",
                external=f"{s['id']}:{scheduled_for}",
            )
            exec_mode = s.get("exec_mode") or "full"
            if exec_mode != "full":
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + cid, exec_mode))
            if s.get("confirm_mode") == "auto":
                confirm(db, [{"id": cid, "version": 1}])
                run_summary = "已自动触发并派工"
            else:
                run_status = "pending"
                run_summary = "已生成待确认任务"
            triggered_task_id = cid

    db.execute(
        """INSERT INTO schedule_runs(id, schedule_id, scheduled_for, started_at, task_id, status, summary)
           VALUES(?,?,?,?,?,?,?)""",
        (uid(), s["id"], scheduled_for, cur_ts, triggered_task_id, run_status, run_summary),
    )

    if manual:
        next_status = s["status"]
        next_run_at = int(s.get("next_run_at") or 0)
        if s["repeat_kind"] == "once" and next_run_at <= cur_ts:
            next_status = "completed"
            next_run_at = 0
    else:
        if s["repeat_kind"] == "once":
            next_status = "completed"
            next_run_at = 0
        else:
            next_status = "active"
            next_run_at = compute_next_run(s, max(cur_ts, scheduled_for))

    db.execute(
        """UPDATE schedules
           SET last_run_at=?, last_task_id=?, last_error='', consecutive_failures=0,
               run_count=run_count+1, next_run_at=?, status=?, updated=?
           WHERE id=?""",
        (cur_ts, triggered_task_id, next_run_at, next_status, cur_ts, s["id"]),
    )
    return triggered_task_id


def mutate(db, action: str, data: dict, now_ts: int | None = None, *, store_root=None, not_before=0) -> dict:
    cur_ts = now() if now_ts is None else int(now_ts)
    if action == "create":
        spec = _normalize_spec(db, data)
        req_key = str(data.get("request_id") or "").strip() or uid()
        if len(req_key) > 120:
            raise Problem("request_id 过长")
        existing = db.execute(
            "SELECT id, next_run_at FROM schedules WHERE line=? AND request_key=?",
            (spec["line"], req_key),
        ).fetchone()
        if existing:
            return {"id": existing["id"], "next_run_at": existing["next_run_at"]}
        if spec["repeat_kind"] == "once" and spec["run_at"] <= cur_ts:
            raise Problem("一次性定时任务的执行时间必须晚于当前时间")
        if type(not_before) is not int or not 0 <= not_before < 253402300800:
            raise Problem("无法确认定时任务的起始时间。")
        next_run_at = _windowed_next(spec, cur_ts, not_before)
        if not next_run_at:
            raise Problem("已确认的起始时间之后没有可用执行时间。")
        sid = uid()
        db.execute(
            """INSERT INTO schedules(
                 id, line, title, instructions, repeat_kind, time_of_day, weekday, day_of_month,
                 interval_hours, cron_expr, run_at, timezone, flow, agent, exec_mode, confirm_mode,
                 session_kind, session_id, session_mode, status, next_run_at, request_key,
                 version, created, updated
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                sid, spec["line"], spec["title"], spec["instructions"], spec["repeat_kind"],
                spec["time_of_day"], spec["weekday"], spec["day_of_month"], spec["interval_hours"],
                spec["cron_expr"], spec["run_at"], spec["timezone"], spec["flow"], spec["agent"],
                spec["exec_mode"], spec["confirm_mode"], spec["session_kind"], spec["session_id"],
                spec["session_mode"], "active", next_run_at, req_key, 1, cur_ts, cur_ts,
            ),
        )
        if not_before:
            db.execute("INSERT INTO meta(key,value) VALUES(?,?)",
                       ("schedule_not_before:" + sid, str(not_before)))
        return {"id": sid, "next_run_at": next_run_at}

    row = one(db, "SELECT * FROM schedules WHERE id=?", (str(data.get("id") or ""),))
    sid = row["id"]

    if action == "edit":
        if data.get("version") is not None and int(data["version"]) != row["version"]:
            raise Problem("定时任务已在其他终端更新，请刷新", 409)
        spec = _normalize_spec(db, data, existing=row)
        next_status = row["status"]
        if spec["repeat_kind"] == "once":
            if spec["run_at"] <= cur_ts:
                raise Problem("一次性定时任务的执行时间必须晚于当前时间")
            if next_status == "completed":
                next_status = "active"
        start = _not_before(db, sid)
        if spec["repeat_kind"] == "once" and spec["run_at"] < start:
            raise Problem("一次性任务不能早于已确认的开始日期。")
        next_run_at = _windowed_next(spec, cur_ts, start) if next_status == "active" else row["next_run_at"]
        db.execute(
            """UPDATE schedules
               SET line=?, title=?, instructions=?, repeat_kind=?, time_of_day=?, weekday=?,
                   day_of_month=?, interval_hours=?, cron_expr=?, run_at=?, timezone=?,
                   flow=?, agent=?, exec_mode=?, confirm_mode=?, session_kind=?, session_id=?,
                   session_mode=?, status=?, next_run_at=?, last_error='',
                   consecutive_failures=0, version=version+1, updated=?
               WHERE id=?""",
            (
                spec["line"], spec["title"], spec["instructions"], spec["repeat_kind"],
                spec["time_of_day"], spec["weekday"], spec["day_of_month"], spec["interval_hours"],
                spec["cron_expr"], spec["run_at"], spec["timezone"], spec["flow"], spec["agent"],
                spec["exec_mode"], spec["confirm_mode"], spec["session_kind"], spec["session_id"],
                spec["session_mode"], next_status, next_run_at, cur_ts, sid,
            ),
        )
        return {"id": sid, "next_run_at": next_run_at, "status": next_status}

    if action == "toggle":
        if data.get("version") is not None and int(data["version"]) != row["version"]:
            raise Problem("定时任务已在其他终端更新，请刷新", 409)
        target_status = str(data.get("status") or "").strip().lower()
        if not target_status:
            target_status = "paused" if row["status"] == "active" else "active"
        if target_status not in ("active", "paused"):
            raise Problem("无效的任务状态")
        next_run_at = row["next_run_at"]
        if target_status == "active":
            next_run_at = _windowed_next(row, cur_ts, _not_before(db, sid))
            if row["repeat_kind"] == "once" and next_run_at == 0:
                raise Problem("该一次性任务的设定时间已过，请先编辑新的执行时间")
        db.execute(
            "UPDATE schedules SET status=?, next_run_at=?, last_error='', consecutive_failures=0, version=version+1, updated=? WHERE id=?",
            (target_status, next_run_at, cur_ts, sid),
        )
        return {"id": sid, "status": target_status, "next_run_at": next_run_at}

    if action == "run_now":
        tid = _trigger_one(db, row, cur_ts, manual=True, store_root=store_root)
        return {"id": sid, "task_id": tid or "", "status": "triggered"}

    if action == "delete":
        db.execute("DELETE FROM schedule_runs WHERE schedule_id=?", (sid,))
        db.execute("DELETE FROM schedules WHERE id=?", (sid,))
        db.execute("DELETE FROM meta WHERE key=?", ("schedule_not_before:" + sid,))
        return {"id": sid, "deleted": True}

    raise Problem("未知的定时任务操作")


def tick_due(store, now_ts: int | None = None) -> int:
    """Trigger all due active schedules inside a single transaction. Returns triggered count."""
    cur_ts = now() if now_ts is None else int(now_ts)
    triggered = 0
    with store.tx() as db:
        due = rows(
            db,
            "SELECT * FROM schedules WHERE status='active' AND next_run_at > 0 AND next_run_at <= ? ORDER BY next_run_at ASC, rowid ASC",
            (cur_ts,),
        )
        for s in due:
            try:
                tid = _trigger_one(db, s, cur_ts, manual=False, store_root=store.root)
                if tid:
                    triggered += 1
            except Exception as exc:
                msg = str(exc) or type(exc).__name__
                prev_fails = int(s.get("consecutive_failures") or 0)
                new_fails = prev_fails + 1
                max_fails = max(1, int(s.get("max_consecutive_failures") or 3))
                if new_fails >= max_fails:
                    alert_msg = f"连续失败 {new_fails}/{max_fails} 次已自动暂停：{msg[:220]}"
                    db.execute(
                        "UPDATE schedules SET last_error=?, consecutive_failures=?, status='paused', updated=? WHERE id=?",
                        (alert_msg[:300], new_fails, cur_ts, s["id"]),
                    )
                    try:
                        db.execute(
                            """INSERT INTO schedule_runs(id, schedule_id, scheduled_for, started_at, task_id, status, summary)
                               VALUES(?,?,?,?,?,?,?)""",
                            (uid(), s["id"], int(s.get("next_run_at") or cur_ts), cur_ts, "", "failed", alert_msg[:200]),
                        )
                    except Exception:
                        pass
                else:
                    db.execute(
                        "UPDATE schedules SET last_error=?, consecutive_failures=?, next_run_at=?, updated=? WHERE id=?",
                        (msg[:300], new_fails, cur_ts + 60, cur_ts, s["id"]),
                    )
        from . import goal_repeat, goal_runs
        triggered += goal_repeat.tick(db,cur_ts,store.root)
        triggered += goal_runs.tick_windows(db, cur_ts)
    return triggered


def poll_loop(store, stop) -> None:
    while not stop.is_set():
        try:
            if tick_due(store) > 0:
                from . import agents
                agents.wake_workers()
        except Exception:
            pass
        stop.wait(15)
