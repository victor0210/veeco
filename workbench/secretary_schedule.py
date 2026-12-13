"""Host-side schedule proposals. The model can describe cadence, never authority."""
from datetime import date, datetime, time, timedelta
import re

from . import schedules
from .store import Problem, now, rows

COMPACT_PROMPT = """定时任务：查已有定时用 {"intent":"workspace","slots":["schedule_list"]}；仅当明确新建定时才用 {"intent":"workspace","slots":["schedule_proposal"],"request":"原文","schedule":{"repeat_kind":"once|hourly|daily|weekly|monthly","time_of_day":"HH:MM"}}（weekly加weekday 1-7，monthly加day_of_month 1-31，hourly加interval_hours，once可加start或delay_minutes；缺具体时间或非本机时区先 clarify，不猜时间）。"""

PROMPT = """定时查询和新建只用 workspace，不可直接返回顶层 schedule_list 或 schedule_proposal。
查已有提醒、已暂停提醒或定时清单时返回 {"intent":"workspace","slots":["schedule_list"]}，不要凭印象描述界面。
仅当本人明确要求新建，返回 {"intent":"workspace","slots":["schedule_proposal"],"request":"用户本轮逐字全文","schedule":{"repeat_kind":"daily","time_of_day":"HH:MM","start":"tomorrow"}}。只提取原话有依据的字段，所有时间按本机本地时间，24 小时制。中文数字、英文 AM/PM 转成准确时间。除下列字段外不传其他参数：
daily 每天；weekly 每周加 weekday 整数周一 1 至周日 7；monthly 每月加 day_of_month 整数 1–31。hourly 按本地整点分隔，加 interval_hours（1、2、3、4、6、8、12、24）和 time_of_day="00:MM"。以上必须给 time_of_day，明确开始日期时另附 start，为 today、tomorrow 或 YYYY-MM-DD。
once 单次要有 start 和 time_of_day；相对延迟仅用 {"repeat_kind":"once","delay_minutes":正整数分钟}。
不得默猜九点。缺少时间、非本地时区、指定截止时间或持续天数、周期不能准确表示时用 clarify 说明并询问。不要忽略起止条件。修改、删除、代确认、引用或改写文案不属于创建。"""


def _date(value):
    if not isinstance(value, str):
        return False
    if value in ("today", "tomorrow"):
        return True
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _valid(data):
    if not isinstance(data, dict):
        return False
    kind = data.get("repeat_kind")
    if kind not in ("once", "hourly", "daily", "weekly", "monthly"):
        return False
    if kind == "once" and "delay_minutes" in data:
        minutes = data["delay_minutes"]
        return set(data) == {"repeat_kind", "delay_minutes"} and type(minutes) is int and minutes > 0
    hhmm = data.get("time_of_day")
    if not isinstance(hhmm, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", hhmm):
        return False
    required = {"repeat_kind", "time_of_day"}
    if kind == "once" or "start" in data:
        if not _date(data.get("start")):
            return False
        required.add("start")
    index = {"weekly": ("weekday", 7), "monthly": ("day_of_month", 31), "hourly": ("interval_hours", 24)}
    if kind in index:
        field, maximum = index[kind]
        value = data.get(field)
        if type(value) is not int or not 1 <= value <= maximum:
            return False
        # The scheduler anchors hourly intervals at local midnight.
        if kind == "hourly" and (24 % value or hhmm[:2] != "00"):
            return False
        required.add(field)
    return set(data) == required


def spec(decision):
    """Validate a full workspace decision after the host has separately handled project scope."""
    if not isinstance(decision, dict) or decision.get("intent") != "workspace":
        return None
    if decision.get("slots") == ["schedule_list"] and set(decision) == {"intent", "slots"}:
        return {}
    if (decision.get("slots") != ["schedule_proposal"]
            or set(decision) != {"intent", "slots", "request", "schedule"}
            or not isinstance(decision["request"], str) or not decision["request"].strip()
            or not _valid(decision["schedule"])):
        return None
    return dict(decision["schedule"])


def proposal(text, line, spec):
    """Prepare a visible payload. No database access, time inference or execution."""
    if not isinstance(text, str) or not text.strip() or not isinstance(line, str) or not line.strip() or not _valid(spec):
        raise Problem("请补充定时任务的执行日期、周期和准确时间。")
    stamp = now()
    tz = schedules._resolve_tz("")
    data = {k: v for k, v in spec.items() if k not in ("start", "delay_minutes")}
    try:
        if "delay_minutes" in spec:
            data["not_before"] = data["run_at"] = stamp + 60 * spec["delay_minutes"]
            data["time_of_day"] = datetime.fromtimestamp(data["run_at"], tz).strftime("%H:%M")
        if "start" in spec:
            start = spec["start"]
            today = datetime.fromtimestamp(stamp, tz).date()
            day = (today + timedelta(days=int(start == "tomorrow"))
                   if start in ("today", "tomorrow") else date.fromisoformat(start))
            if day < today:
                raise Problem("开始日期已过，请重新选择。")
            data["not_before"] = int(datetime.combine(day, time.min, tz).timestamp())
            if data["repeat_kind"] == "once":
                data["run_at"] = int(datetime.combine(day, time.fromisoformat(data["time_of_day"]), tz).timestamp())
        next_run = schedules.compute_next_run(data, max(stamp, data.get("not_before", 0) - 1))
    except (OverflowError, OSError, ValueError) as exc:
        raise Problem("指定的执行时间超出了支持范围，请重新选择。") from exc
    if next_run <= stamp:
        raise Problem("指定的执行时间已过，请重新选择。")
    summary = schedules.format_summary(data)
    if data["repeat_kind"] == "monthly" and data["day_of_month"] > 28:
        summary += "（短月取月末）"
    first = datetime.fromtimestamp(next_run, tz).strftime("%Y-%m-%d %H:%M")
    return {
        **data, "secretary_schedule_version": 1, "line": line,
        "title": " ".join(text.split())[:60], "instructions": text,
        "agent": "auto", "flow": "brief", "confirm_mode": "pending", "timezone": "",
        "next_run_at": next_run, "summary": f"{summary} · 首次预计 {first}（本地时间） · 到时待确认",
    }


def list_text(db, line):
    """Scope the query before returning schedule names, including paused entries."""
    items = rows(db, """SELECT title, status, repeat_kind, time_of_day, weekday, day_of_month,
                               interval_hours, cron_expr, run_at, timezone FROM schedules
                        WHERE (?='' OR line=?) AND status IN ('active','paused')
                        ORDER BY next_run_at, updated DESC, rowid DESC""", (line, line))
    if not items:
        return "当前还没有配置定时任务。"
    active = sum(item["status"] == "active" for item in items)
    lines = [f"当前共有 **{len(items)}** 项定时任务（运行中 **{active}** · 已暂停 **{len(items)-active}**）"]
    for status, label in (("active", "运行中"), ("paused", "已暂停")):
        group = [item for item in items if item["status"] == status]
        for item in group[:6]:
            try:
                summary = schedules.format_summary(item)
            except (Problem, ValueError, OSError, OverflowError):
                summary = "时间配置需核对"
            lines.append(f"- {item['title']}（{label} · {summary}）")
        if len(group) > 6:
            lines.append(f"另有 {len(group)-6} 项{label}，可在定时任务页查看。")
    return "\n".join(lines)
