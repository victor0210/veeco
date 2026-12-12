"""Weekly personal goals use dated self-reports as their source of progress."""
import json
import re
from collections import Counter
from datetime import date, timedelta

from .store import Problem, pack


_ACTIVITY = r"(?:健身|锻炼|训练|运动|跑步|游泳|骑行|瑜伽|阅读|练琴|冥想)"
_COUNT = r"([1-9][0-9]?|[一二两三四五六七八九十])\s*次"


def target_for(title, scope, explicit=None):
    if scope != "personal":
        return 0
    if explicit not in (None, ""):
        if type(explicit) is not int or not 1 <= explicit <= 99:
            raise Problem("每周打卡次数应为 1 到 99 的整数")
        return explicit
    match = re.fullmatch(
        rf"(?:我(?:想|要)?\s*)?每(?:周|星期)\s*(?:坚持|完成|至少)?\s*(?:{_COUNT}\s*{_ACTIVITY}|{_ACTIVITY}\s*{_COUNT})[。！! ]*",
        title.strip(),
    )
    if not match:
        return 0
    value = match.group(1) or match.group(2)
    return int(value) if value.isdecimal() else "零一二三四五六七八九十".index(value.replace("两", "二"))


def valid_date(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def monday(day):
    return day - timedelta(days=day.weekday())


def progress(spec, due, today):
    target = spec["weekly_target"]
    start = date.fromisoformat(spec["start_date"])
    end = date.fromisoformat(due) if due else None
    last = min(today, end) if end else today
    week = monday(last)
    records = json.loads(spec["checkins_json"])
    totals = Counter()
    for day, count in records.items():
        totals[monday(date.fromisoformat(day))] += count
    count = totals[week]
    required = (monday(end) - monday(start)).days // 7 + 1 if end else None
    met = sum(n >= target for n in totals.values())
    return {
        "target": target, "count": count, "week": week.isoformat(), "today": today.isoformat(),
        "last_day": last.isoformat(), "records": records, "weeks_met": met, "weeks_required": required,
        "can_complete": bool(end and today >= end and met == required),
    }


def record(db, spec, data, view, stamp):
    if spec["status"] != "active" or data.get("revision") != spec["revision"]:
        raise Problem("目标状态已变化，请刷新后再记录", 409)
    try:
        day = date.fromisoformat(str(data.get("day") or "")).isoformat()
    except ValueError:
        raise Problem("请选择实际完成日期")
    if not spec["start_date"] <= day <= view["last_day"]:
        raise Problem("只能记录目标期间内已经发生的活动")
    records = view["records"]
    count = records.get(day, 0)
    if data["action"] == "checkin":
        records[day] = count + 1
    elif count > 1:
        records[day] = count - 1
    elif count:
        del records[day]
    else:
        raise Problem("当天没有可撤销的记录")
    db.execute("UPDATE goal_specs SET checkins_json=?, revision=revision+1, updated=? WHERE goal=?",
               (pack(records), stamp, spec["goal"]))
