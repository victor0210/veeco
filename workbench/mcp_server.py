"""Scoped read-only and draft-only MCP server and in-process toolbox for Apliot."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

from . import goals_plans, knowledge, mcp_hub, schedules, team, workflows
from .agents import available as available_agents, computer_use_capabilities, validate_computer_use_assignment
from .store import AGENTS, FLOWS, Problem, Store, create_candidate, now, one, rows, uid

_PROPOSAL_PREFIX = "agent_proposal:"
_WEEKDAY_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 0, "天": 0}


def save_proposal(db, *, kind: str, line: str, payload: dict, thread_id: str = "") -> dict:
    pid = uid()
    stamp = now()
    rec = {
        "id": pid,
        "kind": kind,
        "line": line or "personal",
        "thread_id": thread_id or "",
        "status": "pending",
        "result_id": "",
        "payload": payload,
        "created": stamp,
        "updated": stamp,
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_PROPOSAL_PREFIX + pid, json.dumps(rec, ensure_ascii=False)),
    )
    return rec


def get_proposal(db, proposal_id: str) -> dict:
    clean = str(proposal_id or "").strip()
    row = db.execute("SELECT value FROM meta WHERE key=?", (_PROPOSAL_PREFIX + clean,)).fetchone()
    if not row or not row["value"]:
        raise Problem("未找到对应的提案记录", 404)
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass
    raise Problem("提案数据已损坏", 500)


def list_proposals(db, *, limit: int = 80) -> dict[str, dict]:
    from .store import meta_prefix_rows

    out: list[dict] = []
    for r in meta_prefix_rows(db, _PROPOSAL_PREFIX, columns="value"):
        try:
            parsed = json.loads(r["value"] or "{}")
            if isinstance(parsed, dict) and parsed.get("id"):
                out.append(parsed)
        except (ValueError, TypeError):
            pass
    out.sort(key=lambda x: int(x.get("updated") or x.get("created") or 0), reverse=True)
    return {item["id"]: item for item in out[:limit]}


def _persist_proposal(db, rec: dict) -> dict:
    rec["updated"] = now()
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_PROPOSAL_PREFIX + rec["id"], json.dumps(rec, ensure_ascii=False)),
    )
    return rec


def dismiss_proposal(db, proposal_id: str) -> dict:
    rec = get_proposal(db, proposal_id)
    if rec.get("status") == "confirmed":
        return rec
    rec["status"] = "dismissed"
    return _persist_proposal(db, rec)


def confirm_proposal(db, proposal_id: str, overrides: dict | None = None) -> dict:
    """Idempotently confirm and materialize an Agentic proposal into real Workbench state."""
    rec = get_proposal(db, proposal_id)
    if rec.get("status") == "confirmed":
        return {"proposal": rec, "result_id": rec.get("result_id") or "", "idempotent": True}
    if rec.get("status") == "dismissed":
        raise Problem("该提案已取消，请重新发起", 409)

    ov = overrides if isinstance(overrides, dict) else {}
    payload = dict(rec.get("payload") or {})
    typed_schedule = rec.get("kind") == "schedule_proposal" and "secretary_schedule_version" in payload
    if typed_schedule and (ov or type(payload["secretary_schedule_version"]) is not int
                           or payload["secretary_schedule_version"] != 1 or payload.get("line") != rec.get("line")
                           or not payload.get("time_of_day") or payload.get("confirm_mode") != "pending"
                           or payload.get("agent") != "auto" or payload.get("flow") != "brief"
                           or payload.get("repeat_kind") not in ("once", "daily", "hourly", "weekly", "monthly")):
        raise Problem("定时提案已变更或版本不支持，请重新起草。", 409)
    for k, v in ov.items():
        if v is not None:
            payload[k] = v

    kind = rec.get("kind")
    result_id = ""
    if kind == "knowledge_proposal":
        target_line = str(payload.get("line") or rec.get("line") or "personal").strip()
        prov = str(payload.get("provider") or "web").strip()
        loc = str(payload.get("locator") or "").strip()
        if not loc:
            raise Problem("请先填写知识源文档地址或文件名")
        name = str(payload.get("name") or "").strip() or "外部知识源"
        writable = bool(payload.get("writable"))
        if prov in ("web", "browser", "mcp"):
            writable = False
        res = knowledge.configure(
            db,
            "add",
            {
                "line": target_line,
                "provider": prov,
                "name": name,
                "locator": loc,
                "writable": writable,
                "connector": payload.get("connector") or knowledge.CONNECTOR_FOR_PROVIDER.get(prov, "public_web"),
                "trigger_mode": payload.get("trigger_mode") or "explicit_only",
                "applicable_flows": payload.get("applicable_flows") or [],
                "auth_state": payload.get("auth_state") or "ready",
                "auth_hint": payload.get("auth_hint") or "",
                "summary": payload.get("summary") or "",
                "sync_policy": payload.get("sync_policy") or "interval",
            },
        )
        result_id = str(res.get("id") or "")
        if result_id and payload.get("share_in_line"):
            knowledge.bind_sources(db, "line", target_line, [result_id])
        payload["line"] = target_line
        payload["provider"] = prov
        payload["locator"] = loc
        payload["name"] = name
        payload["writable"] = writable
    elif kind == "goal_proposal":
        target_line = str(payload.get("line") or rec.get("line") or "personal").strip()
        res = goals_plans.launch_goal(
            db,
            {
                "line": target_line,
                "title": payload.get("title") or "新目标",
                "summary": payload.get("summary") or "",
                "due": payload.get("due") or "",
                "autonomy": payload.get("autonomy") or "auto",
                "criteria": payload.get("criteria") or [],
                "boundaries": payload.get("boundaries") or [],
                "milestones": payload.get("milestones") or [],
                "auto_schedule_review": bool(payload.get("auto_schedule_review", True)),
                "request_id": rec["id"],
            },
        )
        result_id = str(res.get("id") or "")
        payload["line"] = target_line
    elif kind == "schedule_proposal":
        target_line = str(payload.get("line") or rec.get("line") or "personal").strip()
        res = schedules.mutate(
            db,
            "create",
            {
                "line": target_line,
                "title": payload.get("title") or "定时任务",
                "instructions": payload.get("instructions") or payload.get("title") or "",
                "repeat_kind": payload.get("repeat_kind") or "daily",
                "time_of_day": payload.get("time_of_day") or "09:00",
                "weekday": int(payload.get("weekday", 1)),
                "day_of_month": int(payload.get("day_of_month", 1)),
                "interval_hours": int(payload.get("interval_hours", 4)),
                "cron_expr": payload.get("cron_expr") or "",
                **({"run_at": payload["run_at"]} if typed_schedule and "run_at" in payload else {}),
                "flow": payload.get("flow") or "brief",
                "agent": payload.get("agent") or "auto",
                "confirm_mode": payload.get("confirm_mode") or "auto",
                "session_kind": "thread" if rec.get("thread_id") else "",
                "session_id": rec.get("thread_id") or "",
                "request_id": rec["id"],
            },
            not_before=payload.get("not_before", 0) if typed_schedule else 0,
        )
        result_id = str(res.get("id") or "")
        payload["line"] = target_line
    else:
        raise Problem("不支持的提案类型")

    rec["payload"] = payload
    rec["status"] = "confirmed"
    rec["result_id"] = result_id
    _persist_proposal(db, rec)
    return {"proposal": rec, "result_id": result_id, "idempotent": False}


def confirm_mcp_tool_proposal(store: Store, proposal_id: str, overrides: dict | None = None) -> dict:
    """Confirm and execute an `mcp_tool_proposal` outside SQLite tx, idempotently."""
    ov = overrides if isinstance(overrides, dict) else {}
    with store.tx() as db:
        rec = get_proposal(db, proposal_id)
        if rec.get("kind") != "mcp_tool_proposal":
            raise Problem("非 MCP 工具提案")
        if rec.get("status") == "confirmed":
            return {"proposal": rec, "result_id": rec.get("result_id") or "", "idempotent": True}
        if rec.get("status") == "dismissed":
            raise Problem("该提案已取消，请重新发起", 409)
        payload = dict(rec.get("payload") or {})
        if isinstance(ov.get("arguments"), dict):
            payload["arguments"] = ov["arguments"]
        server_id = str(payload.get("server_id") or "").strip()
        tool_name = str(payload.get("tool_name") or "").strip()
        arguments = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
        line = str(rec.get("line") or "personal")
        runner = str(payload.get("runner") or "")
        task_id = str(payload.get("task_id") or "")

    out = mcp_hub.call_hub_tool(
        store,
        line=line,
        exec_mode="full",
        runner=runner,
        task_id=task_id,
        full_tool_name="veeco_mcp_call",
        arguments={"server_id": server_id, "tool_name": tool_name, "arguments": arguments},
        confirmed=True,
    )
    with store.tx() as db:
        cur = get_proposal(db, proposal_id)
        if cur.get("status") == "confirmed":
            return {"proposal": cur, "result_id": cur.get("result_id") or "", "idempotent": True}
        cur_payload = dict(cur.get("payload") or {})
        cur_payload["arguments"] = arguments
        cur_payload["result"] = out
        cur["payload"] = cur_payload
        cur["status"] = "confirmed"
        cur["result_id"] = f"{server_id}:{tool_name}"
        _persist_proposal(db, cur)
        return {"proposal": cur, "result_id": cur["result_id"], "result": out, "idempotent": False}


def parse_schedule_from_text(text: str, *, line: str = "personal") -> dict:
    """Parse natural-language schedule intent into a normalized schedule proposal payload."""
    raw = str(text or "").strip()
    repeat_kind = "daily"
    weekday = 1
    day_of_month = 1
    interval_hours = 4
    time_of_day = "09:00"

    m_hm = re.search(r"(\d{1,2})\s*[:：点时]\s*(\d{1,2})?", raw)
    if m_hm:
        hr = int(m_hm.group(1))
        mn = int(m_hm.group(2) or 0)
        if re.search(r"下午|晚上|晚间|pm", raw, re.I) and 1 <= hr <= 11:
            hr += 12
        hr = max(0, min(23, hr))
        mn = max(0, min(59, mn))
        time_of_day = f"{hr:02d}:{mn:02d}"
    elif re.search(r"晚上|晚间|下班", raw):
        time_of_day = "18:30"
    elif re.search(r"中午|午间", raw):
        time_of_day = "12:00"

    m_int = re.search(r"每(?:隔)?\s*(\d{1,2})\s*(?:个)?小时", raw)
    m_wk = re.search(r"每(?:周|星期)([一二三四五六日天])", raw)
    m_mon = re.search(r"每月\s*(\d{1,2})\s*[日号]?", raw)
    if m_int:
        repeat_kind = "interval"
        interval_hours = max(1, min(168, int(m_int.group(1))))
    elif re.search(r"工作日|周一到周五", raw):
        repeat_kind = "weekdays"
    elif m_wk:
        repeat_kind = "weekly"
        weekday = _WEEKDAY_MAP.get(m_wk.group(1), 1)
    elif m_mon:
        repeat_kind = "monthly"
        day_of_month = max(1, min(28, int(m_mon.group(1))))
    else:
        repeat_kind = "daily"

    flow = "brief"
    if re.search(r"调研|竞品|巡检|扫描|分析", raw):
        flow = "research"
    elif re.search(r"代码|构建|测试|回归", raw):
        flow = "build"

    cleaned = re.sub(
        r"^(?:请|帮我|麻烦)?(?:设置|创建|新建|加一个?|安排)(?:一个)?(?:定时任务|提醒|定期任务)?[：:\s]*",
        "",
        raw,
    ).strip()
    title = re.sub(r"[。！？!?]+$", "", cleaned)[:36] or "新建定时任务"
    summary_map = {
        "daily": f"每天 {time_of_day}",
        "weekdays": f"工作日 {time_of_day}",
        "weekly": f"每周{'日一二三四五六'[weekday]} {time_of_day}",
        "monthly": f"每月 {day_of_month} 日 {time_of_day}",
        "interval": f"每 {interval_hours} 小时",
    }
    return {
        "line": line or "personal",
        "title": title,
        "instructions": cleaned or raw,
        "repeat_kind": repeat_kind,
        "time_of_day": time_of_day,
        "weekday": weekday,
        "day_of_month": day_of_month,
        "interval_hours": interval_hours,
        "cron_expr": "",
        "flow": flow,
        "agent": "auto",
        "confirm_mode": "auto",
        "summary": summary_map.get(repeat_kind, f"每天 {time_of_day}"),
    }

_SIGNAL_PATTERNS = (
    (re.compile(r"报错|错误弹窗|\berror\b|\bexception\b", re.I), "报错"),
    (re.compile(r"超时|\btimed?\s*out\b", re.I), "超时"),
    (re.compile(r"卡住|卡死|无响应|\bstuck\b|\bfrozen\b", re.I), "卡住"),
    (re.compile(r"失败|无法(?:登录|导出|上传|下载|提交|打开|保存|播放)|不能(?:登录|上传|提交)|\bfailed\b", re.I), "失败"),
    (re.compile(r"错位|不同步|out.of.sync", re.I), "不同步"),
    (re.compile(r"丢失|缺失|缺字|乱码|\bmissing\b", re.I), "显示或保存异常"),
    (re.compile(r"延迟|延时|\bdelay(?:ed)?\b", re.I), "延迟"),
    (re.compile(r"不支持|不兼容|\bunsupported\b", re.I), "兼容性"),
)
_SUBJECT_PATTERNS = (
    (re.compile(r"落地页|landing page", re.I), "落地页"),
    (re.compile(r"导出|export", re.I), "导出"),
    (re.compile(r"字幕|subtitle", re.I), "字幕"),
    (re.compile(r"邮件|email", re.I), "邮件"),
    (re.compile(r"通知|notification", re.I), "通知"),
    (re.compile(r"筛选|filter", re.I), "筛选"),
    (re.compile(r"账单|invoice", re.I), "账单"),
    (re.compile(r"登录|login", re.I), "登录"),
    (re.compile(r"上传|upload", re.I), "上传"),
    (re.compile(r"下载|download", re.I), "下载"),
    (re.compile(r"播放|playback", re.I), "播放"),
    (re.compile(r"任务|进度|跑出来|处理过程"), "任务处理"),
    (re.compile(r"页面|网页"), "页面"),
)
_NEGATED_RE = re.compile(r"(?:没有|未(?:出现|发现|遇到)|不会|无)(?:任何|再|明显)?(?:报错|错误|失败|超时|延迟|卡住|异常|问题)")
_DAILY_RE = re.compile(r"^[【\s]*(?:.{0,35}日报|daily (?:usage|quality|metrics) report)", re.I)
_TICKET_RE = re.compile(r"\b[A-Z][A-Z0-9]{0,9}-\d{2,10}\b")


def _clean_message(raw: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]+\)|<(?:image|img|file|video|audio)\b[^>]*\/?>", " ", raw, flags=re.I)
    text = re.sub(r"\[([^\]]*)\]\(https?:\/\/[^)\s]+\)", r"\1", text, flags=re.I)
    text = re.sub(r"https?:\/\/[^\s<>)]+", " ", text, flags=re.I)
    text = re.sub(r"<\/(?:p|div|li)>|<br\s*\/?>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>\n]+>", " ", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("*", "").replace("`", "")
    text = re.sub(r"(?:AKIA|ASIA)[A-Z0-9]{16}\b|\b(?:img|file)_v\d+_[\w-]+\b", " ", text)
    text = re.sub(r"@[^\s@]+", " ", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def extract_weekly_clues(body: str) -> list[dict]:
    """Extract concise ranked issue clues from a numbered weekly snapshot body."""
    idx = body.find("\n\n[1] ")
    if idx < 0:
        return []
    lines = [x for x in re.split(r"(?:^|\n\n)\[\d+\] ", body[idx + 2:]) if x]
    cleaned = [_clean_message(x) for x in lines]
    tickets = [(_TICKET_RE.search(x).group(0) if _TICKET_RE.search(x) else None) for x in cleaned]
    ranked = {}
    for pos, msg in enumerate(cleaned):
        if not msg or _DAILY_RE.search(msg):
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[。！？!?])|\n", msg) if s.strip()]
        best = None
        for s_pos, sent in enumerate(sentences):
            if _NEGATED_RE.search(sent):
                continue
            sym = next((label for pat, label in _SIGNAL_PATTERNS if pat.search(sent)), None)
            if not sym:
                continue
            direct = next((label for pat, label in _SUBJECT_PATTERNS if pat.search(sent)), None)
            subj = direct or (
                next((label for pat, label in _SUBJECT_PATTERNS if pat.search(sentences[s_pos - 1])), None)
                if s_pos > 0 else None
            )
            perms = sym == "报错" and bool(re.search(r"entitlements?|权限不足|缺少权限|permission denied", sent, re.I))
            impact = bool(re.search(r"客户|用户|影响|复现|反馈|customer|users? affected", msg, re.I))
            if not subj and not tickets[pos] and not impact and sym != "卡住":
                continue
            score = (6 if direct else (4 if subj else 0)) + (4 if tickets[pos] else 0) + (2 if impact else 0)
            if re.search(r"日志|提交|反馈|影响|弹窗", sent):
                score += 1
            title = (subj + ("权限报错" if perms else sym)) if subj else (f"工单 {tickets[pos]} · {sym}" if tickets[pos] else f"反馈 · {sym}")
            topic = "页面权限报错" if (perms and (not subj or subj in ("落地页", "页面"))) else title
            if not best or score > best["score"]:
                best = {"title": title, "topic": topic, "score": score, "sentence": sent}
        if not best:
            continue
        key = tickets[pos] or best["topic"]
        if key not in ranked:
            ranked[key] = {**best, "refs": [pos + 1]}
        else:
            ranked[key]["refs"].append(pos + 1)
            if best["score"] > ranked[key]["score"]:
                ranked[key].update(best)
    return sorted(ranked.values(), key=lambda x: (-x["score"], -len(x["refs"]), x["refs"][0]))


class ScopedToolbox:
    """Enforces organization-line isolation and manual-confirmation invariants for every Agent tool call."""

    CARD_KINDS = (
        "candidate", "task", "exception", "deliverable", "engine_status",
        "workflows", "knowledge", "knowledge_proposal", "goal_proposal", "schedule_proposal",
    )

    def __init__(self, store: Store, line: str = "", thread_id: str = "", *, task_id: str = "", exec_mode: str = "full"):
        self.store = store
        self.line = line or ""
        self.thread_id = thread_id or ""
        self.task_id = str(task_id or "").strip()
        self.exec_mode = str(exec_mode or "full").strip().lower()
        self.emitted_cards = []

    def schemas(self) -> list[dict]:
        """Return strictly read-only and draft-only tool schemas for LLM function calling & MCP."""
        base_tools = [
            {
                "type": "function",
                "function": {
                    "name": "get_workspace_briefing",
                    "description": "获取当前作用域内待确认候选、阻塞例外、执行中任务、近期交付与引擎状态的概览。",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_goals",
                    "description": "只读查询当前作用域内的长期目标、进度与时间比、未开始/进行中/阻塞节点及风险卡点。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "include_done": {"type": "boolean", "description": "是否包含已达成的目标（默认 false，聚焦未开始/进行中/风险目标）"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_today_focus",
                    "description": "只读查询今日优先行动清单（按阻塞清障、待验收拍板、未开始待启动与运行中排序）。",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_candidates",
                    "description": "列出当前组织线作用域内所有等待人工确认的候选任务（含飞书周报线索摘要）。",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_candidate",
                    "description": "查看某个待确认候选的详细材料、验收条件与版本信息。",
                    "parameters": {
                        "type": "object",
                        "properties": {"candidate_id": {"type": "string", "description": "候选 ID"}},
                        "required": ["candidate_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_tasks",
                    "description": "列出当前作用域内的任务，可按 active(进行中)、blocked(例外停靠)、done(已交付) 或 all 筛选。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "status_filter": {
                                "type": "string",
                                "enum": ["all", "active", "blocked", "done"],
                                "description": "筛选状态",
                            }
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "inspect_task",
                    "description": "查看已确认任务的阶段进度、阻塞原因、发布回执状态或最终交付文本摘要。",
                    "parameters": {
                        "type": "object",
                        "properties": {"task_id": {"type": "string", "description": "任务 ID"}},
                        "required": ["task_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "search_knowledge",
                    "description": "检索当前组织线隔离范围内的已绑定知识源、历史经验笔记和试用检查项。",
                    "parameters": {
                        "type": "object",
                        "properties": {"query": {"type": "string", "description": "可选检索关键词"}},
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "list_workflows",
                    "description": "列出当前作用域内的个人固定流程定义。",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "draft_candidate",
                    "description": "将用户交办整理为一条『待人工确认』的候选任务（仅草拟，绝不自动确认或派工）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "简洁明确的任务标题"},
                            "body": {"type": "string", "description": "交办上下文、原始反馈或材料正文"},
                            "flow": {
                                "type": "string",
                                "enum": ["brief", "research", "build", "archive"],
                                "description": "流程类型：brief 文稿、research 调研、build 研发、archive 逐字归档",
                            },
                            "criteria": {"type": "string", "description": "可核验的验收条件"},
                            "agent": {"type": "string", "enum": ["auto", "codex", "claude", "deepseek", "antigravity", "grokbot"]},
                            "reviewer": {"type": "string", "enum": ["auto", "codex", "claude", "deepseek", "antigravity", "grokbot"]},
                            "exec_mode": {
                                "type": "string",
                                "enum": ["full", "sandbox", "computer_use"],
                                "description": "执行模式：full 自动提速、sandbox 纯文本沙盒、computer_use 授权操作电脑（仅支持 antigravity / codex）",
                            },
                        },
                        "required": ["title", "body"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_knowledge_source",
                    "description": "根据用户自然语言与链接/路径，自动识别知识源驱动、鉴权状态与归一化使用策略（按需检索/常驻/仅@、只读/回写），生成待用户确认的知识库接入卡（绝不绕过确认直接落库）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string", "description": "用户描述的知识源需求或地址"},
                            "locator": {"type": "string", "description": "可选：提取出的 HTTPS 链接、文档 ID 或本地文件名"},
                            "provider": {"type": "string", "enum": ["local", "web", "feishu", "dingtalk", "browser", "mcp"]},
                            "name": {"type": "string", "description": "可选：知识源显示名称"},
                            "trigger_mode": {"type": "string", "enum": ["on_demand", "always_attach", "explicit_only"]},
                            "writable": {"type": "boolean", "description": "是否允许回写（默认 false 只读）"},
                        },
                        "required": ["text"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_goal",
                    "description": "根据用户意图自动生成包含成功标准与推进里程碑的长期目标提案卡，供用户点击确认立项（可在任意页面对话触发）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "intent": {"type": "string", "description": "用户希望达成的长期目标描述"},
                            "due": {"type": "string", "description": "可选：复盘日期 YYYY-MM-DD"},
                        },
                        "required": ["intent"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_schedule",
                    "description": "根据用户自然语言周期描述生成定时任务提案卡，供用户点击确认创建（可在任意页面对话触发）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string", "description": "定时任务完整描述（含时间周期与执行内容）"},
                            "title": {"type": "string", "description": "可选：简短标题"},
                        },
                        "required": ["text"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "propose_card",
                    "description": "在对话流中挂载一张实时交互卡片（如待确认决策卡、例外处置卡、交付阅读卡或引擎状态卡），供用户点击确认或查看。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "kind": {
                                "type": "string",
                                "enum": list(self.CARD_KINDS),
                                "description": "卡片类型",
                            },
                            "item_id": {"type": "string", "description": "关联的候选或任务 ID"},
                            "note": {"type": "string", "description": "简短说明"},
                        },
                        "required": ["kind"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "veeco_org_directory",
                    "description": "查询当前组织共享工作线所属团队的本地职能目录与成员名片（仅在已绑定组织共享线时可用，只读）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "可选：按职能关键词或成员名过滤"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "veeco_ask_peer",
                    "description": "向当前共享工作线所属组织的指定职能或同事发起脱敏 A2A 异步询问（个人私有线不可用，自动脱敏并按策略进入待确认或发件箱）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "target_capability": {"type": "string", "description": "目标职能 slug（如 order-settlement）"},
                            "target_member_id": {"type": "string", "description": "可选：显式指定的目标成员 ID"},
                            "question": {"type": "string", "description": "明确、脱敏后的核心问题"},
                            "context_summary": {"type": "string", "description": "最小必要背景摘要（禁止含本地路径/凭据）"},
                            "urgency": {"type": "string", "enum": ["blocking", "normal", "low"]},
                            "task_id": {"type": "string", "description": "可选：需要挂起等待回复的本地任务 ID"},
                        },
                        "required": ["question"],
                    },
                },
            },
        ]
        base_tools.extend([
            {
                "type": "function",
                "function": {
                    "name": "veeco_crop_zoom",
                    "description": "裁剪并放大授权目录内的本地图片区域，用于查看 UI 细节、图表或小字。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "image_path": {"type": "string", "description": "本地图片路径（必须在工作区或任务授权目录内）"},
                            "x1": {"type": "number"},
                            "y1": {"type": "number"},
                            "x2": {"type": "number"},
                            "y2": {"type": "number"},
                            "scale": {"type": "number", "description": "放大倍率 1.0–4.0（默认 2.0）"},
                        },
                        "required": ["image_path", "x1", "y1", "x2", "y2"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "veeco_consult_advisor",
                    "description": "遇复杂架构取舍或棘手排障时向高阶推理顾问请求一次精简建议（单阶段最多 3 次）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string", "description": "明确的具体问题"},
                            "context_summary": {"type": "string", "description": "关键背景与已尝试动作摘要"},
                        },
                        "required": ["question"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "veeco_read_skill",
                    "description": "按需读取已授权全局或当前工作线技能的完整 SKILL.md（渐进式披露）。",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "slug": {"type": "string", "description": "技能 slug"},
                        },
                        "required": ["slug"],
                    },
                },
            },
        ])
        if self.task_id and self.exec_mode != "sandbox":
            base_tools.extend([
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_local_browser_status",
                        "description": "查看本机日常浏览器受控标签组桥接就绪状态、当前任务已获授权的域名及所属工作线标签页。",
                        "parameters": {"type": "object", "properties": {}},
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_local_browser_open",
                        "description": "在已获授权的本机日常浏览器后台『Veeco · 工作线』标签组中打开指定网址（不抢焦点、不读磁盘 Cookie，仅限当前任务已授权域名）。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "url": {"type": "string", "description": "要打开的 http/https 网址（须在已授权域名内）"},
                            },
                            "required": ["url"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_local_browser_act",
                        "description": "对已授权本机浏览器『Veeco · 工作线』标签页执行结构化 DOM 读取或交互操作（每次调用均实时校验当前页面域名）。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "action": {
                                    "type": "string",
                                    "enum": ["navigate", "read_dom", "click_selector", "fill_selector", "wait_for_selector", "scroll_page", "press_key", "close_tab"],
                                    "description": "要执行的页面操作",
                                },
                                "tab_id": {"type": "integer", "description": "目标标签页 ID（由 veeco_local_browser_open 返回）"},
                                "url": {"type": "string", "description": "navigate 时的目标网址"},
                                "selector": {"type": "string", "description": "click_selector / fill_selector / wait_for_selector / press_key 时的 CSS 选择器"},
                                "value": {"type": "string", "description": "fill_selector 时填入的文本"},
                                "submit": {"type": "boolean", "description": "fill_selector 后是否提交表单"},
                                "key": {"type": "string", "description": "press_key 时的按键名（如 Enter、Escape、Tab）"},
                                "dy": {"type": "integer", "description": "scroll_page 时的纵向滚动像素"},
                                "timeout_ms": {"type": "integer", "description": "wait_for_selector 超时毫秒数（默认 5000）"},
                            },
                            "required": ["action", "tab_id"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_request_browser_auth",
                        "description": "当内置隔离浏览器或 CLI 遇到 401/未登录墙时，登记结构化授权请求并向用户弹出一键授权卡片（使用本机已登录浏览器继续 / 在本工作线记住该域名 / 在右栏内置浏览器登录）。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "url": {"type": "string", "description": "需要登录态访问的目标网址或域名（如 https://github.com/org/repo）"},
                                "reason": {"type": "string", "description": "简短原因说明（如：GitHub API 返回 401 Bad credentials）"},
                            },
                            "required": ["url"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_start_daemon",
                        "description": "由 Veeco 宿主以独立进程组（start_new_session=True）托管启动与当前任务关联的常驻后台进程，避免 ACP 空闲回收误杀。严禁自行脱离宿主用 nohup/setsid 启动。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "label": {"type": "string", "description": "进程名称（1–120 字）"},
                                "command": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "description": "启动命令与参数数组（禁止 shell 字符串拼接注入）",
                                },
                                "cwd": {"type": "string", "description": "可选：工作目录，默认使用当前工作线目录"},
                                "health_url": {"type": "string", "description": "可选：本机回环健康检查 URL（仅限 127.0.0.1 / localhost / ::1）"},
                                "restart_policy": {"type": "string", "enum": ["never", "on_failure", "always"], "description": "可选：自动重启策略（默认 never；手动 stop 始终不会触发重启）"},
                                "max_restarts": {"type": "integer", "minimum": 0, "maximum": 10, "description": "可选：自动重启次数上限（默认 3，范围 0–10）"},
                            },
                            "required": ["label", "command"],
                        },
                    },
                },
            ])
        if self.exec_mode != "sandbox":
            base_tools.extend([
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_list_daemons",
                        "description": "查询当前工作线或当前任务下由 Veeco 托管的常驻后台进程状态（严格按当前 line/task_id 隔离，禁止跨线读取）。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "task_id": {"type": "string", "description": "可选：过滤指定任务 ID（在任务上下文内仅允许查询当前任务）"},
                                "status": {"type": "string", "enum": ["all", "running", "stopped", "exited"], "description": "可选：状态过滤"},
                            },
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_stop_daemon",
                        "description": "停止当前工作线或当前任务下由 Veeco 托管的指定常驻后台进程（严格按当前 line/task_id 隔离，禁止跨线停止）。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "daemon_id": {"type": "string", "description": "要停止的常驻进程 ID"},
                                "reason": {"type": "string", "description": "可选：停止原因"},
                            },
                            "required": ["daemon_id"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "veeco_restart_daemon",
                        "description": "原地重启当前工作线或当前任务下由 Veeco 托管的指定常驻后台进程（严格按当前 line/task_id 隔离，禁止跨线重启）。",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "daemon_id": {"type": "string", "description": "要重启的常驻进程 ID"},
                                "reason": {"type": "string", "description": "可选：重启原因"},
                            },
                            "required": ["daemon_id"],
                        },
                    },
                },
            ])
        return base_tools

    def _add_card(self, kind: str, item_id: str = "", note: str = ""):
        entry = {"kind": kind, "id": item_id or "", "note": note or ""}
        if not any(c["kind"] == entry["kind"] and c["id"] == entry["id"] for c in self.emitted_cards):
            self.emitted_cards.append(entry)

    def _assert_line(self, item_line: str):
        if self.line and item_line != self.line:
            raise Problem("跨组织线访问已拦截", 403)

    def call(self, name: str, arguments: dict | None = None) -> dict:
        """Execute one scoped read-only or draft-only tool call."""
        args = arguments if isinstance(arguments, dict) else {}
        if name == "get_workspace_briefing":
            return self._briefing()
        if name == "list_goals":
            return self._list_goals(bool(args.get("include_done")))
        if name == "get_today_focus":
            return self._get_today_focus()
        if name == "list_candidates":
            return self._list_candidates()
        if name == "inspect_candidate":
            return self._inspect_candidate(str(args.get("candidate_id") or ""))
        if name == "list_tasks":
            return self._list_tasks(str(args.get("status_filter") or "all"))
        if name == "inspect_task":
            return self._inspect_task(str(args.get("task_id") or ""))
        if name == "search_knowledge":
            return self._search_knowledge(str(args.get("query") or ""))
        if name == "list_workflows":
            return self._list_workflows()
        if name == "draft_candidate":
            return self._draft_candidate(args)
        if name == "propose_knowledge_source":
            return self._propose_knowledge_source(args)
        if name == "propose_goal":
            return self._propose_goal(args)
        if name == "propose_schedule":
            return self._propose_schedule(args)
        if name == "propose_card":
            return self._propose_card(
                str(args.get("kind") or ""),
                str(args.get("item_id") or ""),
                str(args.get("note") or ""),
            )
        if name == "veeco_org_directory":
            return self._veeco_org_directory(str(args.get("query") or ""))
        if name == "veeco_ask_peer":
            return self._veeco_ask_peer(args)
        if name == "veeco_crop_zoom":
            from . import agent_tools
            raw_wd = str(getattr(self, "work_dir", "") or "").strip()
            if not raw_wd:
                return {"ok": False, "error": "未授权工作目录，拒绝访问本地图片"}
            roots = [Path(raw_wd).resolve()]
            out_dir = Path(tempfile.gettempdir()) / "veeco_crops"
            return agent_tools.crop_zoom_image(
                str(args.get("image_path") or ""),
                float(args.get("x1") or 0),
                float(args.get("y1") or 0),
                float(args.get("x2") or 0),
                float(args.get("y2") or 0),
                allowed_roots=roots,
                output_dir=out_dir,
                scale=float(args.get("scale") or 2.0),
            )
        if name == "veeco_consult_advisor":
            from . import agent_tools
            if not hasattr(self, "_advisor_calls"):
                self._advisor_calls = {"n": 0}
            return agent_tools.consult_advisor(
                str(args.get("question") or ""),
                str(args.get("context_summary") or ""),
                store_root=str(getattr(self.store, "root", "") or ""),
                line=str(self.line or ""),
                call_counter=self._advisor_calls,
            )
        if name == "veeco_read_skill":
            from . import agent_tools
            return agent_tools.read_authorized_skill(
                str(args.get("slug") or ""),
                line=str(self.line or ""),
                store_root=str(getattr(self.store, "root", "") or ""),
            )
        if self.task_id and self.exec_mode != "sandbox":
            if name == "veeco_local_browser_status":
                return self._veeco_local_browser_act("list_state", {})
            if name == "veeco_local_browser_open":
                return self._veeco_local_browser_act("open_tab", {"url": str(args.get("url") or "")})
            if name == "veeco_local_browser_act":
                act = str(args.get("action") or "").strip().lower()
                params = {k: v for k, v in args.items() if k != "action" and v is not None}
                return self._veeco_local_browser_act(act, params)
            if name == "veeco_request_browser_auth":
                return self._veeco_request_browser_auth(args)
            if name == "veeco_start_daemon":
                return self._veeco_start_daemon(args)
        if self.exec_mode != "sandbox":
            if name == "veeco_list_daemons":
                return self._veeco_list_daemons(args)
            if name == "veeco_stop_daemon":
                return self._veeco_stop_daemon(args)
            if name == "veeco_restart_daemon":
                return self._veeco_restart_daemon(args)
        raise Problem(f"未授权的工具调用：{name}", 403)

    def _veeco_start_daemon(self, args: dict) -> dict:
        if not self.task_id or self.exec_mode == "sandbox":
            raise Problem("当前上下文不支持启动托管常驻进程", 403)
        req_tid = str(args.get("task_id") or "").strip()
        if req_tid and req_tid != self.task_id:
            raise Problem("跨任务访问已拦截", 403)
        req_line = str(args.get("line") or "").strip()
        if self.line and req_line and req_line != self.line:
            raise Problem("跨组织线访问已拦截", 403)
        payload = {
            "task_id": self.task_id,
            "line": self.line or "",
            "label": str(args.get("label") or ""),
            "command": args.get("command"),
            "cwd": str(args.get("cwd") or ""),
            "health_url": str(args.get("health_url") or ""),
            "restart_policy": str(args.get("restart_policy") or "never"),
            "max_restarts": args.get("max_restarts", 3),
        }
        proxied = _hub_rpc_proxy("start_daemon", payload)
        if isinstance(proxied, dict) and "result" in proxied:
            return proxied["result"]
        from . import daemons
        daemon = daemons.start_daemon(
            self.store,
            task_id=self.task_id,
            line=self.line or "",
            label=payload["label"],
            command=payload["command"],
            cwd=payload["cwd"],
            health_url=payload["health_url"],
            restart_policy=payload["restart_policy"],
            max_restarts=payload["max_restarts"],
        )
        return {"ok": True, "daemon": daemon}

    def _veeco_list_daemons(self, args: dict) -> dict:
        if self.exec_mode == "sandbox":
            raise Problem("当前沙箱上下文不支持查询托管常驻进程", 403)
        req_tid = str(args.get("task_id") or "").strip()
        req_line = str(args.get("line") or "").strip()
        if self.line and req_line and req_line != self.line:
            raise Problem("跨组织线访问已拦截", 403)
        if self.task_id and req_tid and req_tid != self.task_id:
            raise Problem("跨任务访问已拦截", 403)
        eff_tid = self.task_id or req_tid
        eff_line = self.line or req_line
        status_filter = str(args.get("status") or "all").strip().lower()
        proxied = _hub_rpc_proxy(
            "list_daemons",
            {"task_id": eff_tid, "line": eff_line, "status": status_filter},
        )
        if isinstance(proxied, dict) and "result" in proxied:
            return proxied["result"]
        from . import daemons
        items = daemons.list_daemons(
            self.store,
            task_id=eff_tid,
            line=eff_line,
            status=status_filter,
            probe=True,
            check_health=True,
        )
        return {
            "scope_line": eff_line or "all",
            "task_id": eff_tid,
            "count": len(items),
            "running_count": sum(1 for d in items if d.get("status") == "running"),
            "daemons": items,
        }

    def _veeco_stop_daemon(self, args: dict) -> dict:
        if self.exec_mode == "sandbox":
            raise Problem("当前沙箱上下文不支持停止托管常驻进程", 403)
        did = str(args.get("daemon_id") or "").strip()
        reason = str(args.get("reason") or "stopped_by_agent").strip()
        req_line = str(args.get("line") or "").strip()
        if self.line and req_line and req_line != self.line:
            raise Problem("跨组织线访问已拦截", 403)
        proxied = _hub_rpc_proxy(
            "stop_daemon",
            {
                "daemon_id": did,
                "line": self.line or "",
                "task_id": self.task_id or "",
                "reason": reason,
            },
        )
        if isinstance(proxied, dict) and "result" in proxied:
            return proxied["result"]
        from . import daemons
        daemon = daemons.stop_daemon(
            self.store,
            did,
            line=self.line or "",
            task_id=self.task_id or "",
            reason=reason,
        )
        return {"ok": True, "daemon": daemon}

    def _veeco_restart_daemon(self, args: dict) -> dict:
        if self.exec_mode == "sandbox":
            raise Problem("当前沙箱上下文不支持重启托管常驻进程", 403)
        did = str(args.get("daemon_id") or "").strip()
        reason = str(args.get("reason") or "restarted_by_agent").strip()
        req_line = str(args.get("line") or "").strip()
        if self.line and req_line and req_line != self.line:
            raise Problem("跨组织线访问已拦截", 403)
        proxied = _hub_rpc_proxy(
            "restart_daemon",
            {
                "daemon_id": did,
                "line": self.line or "",
                "task_id": self.task_id or "",
                "reason": reason,
            },
        )
        if isinstance(proxied, dict) and "result" in proxied:
            return proxied["result"]
        from . import daemons
        daemon = daemons.restart_daemon(
            self.store,
            did,
            line=self.line or "",
            task_id=self.task_id or "",
            reason=reason,
        )
        return {"ok": True, "daemon": daemon}

    def _veeco_local_browser_act(self, action: str, params: dict) -> dict:
        if not self.task_id or self.exec_mode == "sandbox":
            raise Problem("当前上下文不支持调用本地浏览器桥接", 403)
        proxied = _hub_rpc_proxy(
            "local_browser_action",
            {
                "task_id": self.task_id,
                "line": self.line or "personal",
                "browser_action": action,
                "params": params,
            },
        )
        if isinstance(proxied, dict) and "result" in proxied:
            return proxied["result"]
        from . import browser_auth
        with self.store.read() as db:
            t_row = one(db, "SELECT id, line, status FROM tasks WHERE id=?", (self.task_id,))
            if str(t_row["status"] or "") not in ("running", "remote"):
                raise Problem("仅运行中任务可调用本地浏览器桥接", 403)
            return browser_auth.execute_authorized_local_browser_action(
                db,
                task_id=self.task_id,
                line=str(t_row["line"] or self.line or "personal"),
                action=action,
                params=params,
            )

    def _veeco_request_browser_auth(self, args: dict) -> dict:
        if not self.task_id or self.exec_mode == "sandbox":
            raise Problem("当前上下文不支持申请本地浏览器授权", 403)
        url = str(args.get("url") or "").strip()
        reason = str(args.get("reason") or "").strip()
        proxied = _hub_rpc_proxy(
            "request_browser_auth",
            {
                "task_id": self.task_id,
                "line": self.line or "personal",
                "url": url,
                "reason": reason,
            },
        )
        if isinstance(proxied, dict) and "result" in proxied:
            return proxied["result"]
        from . import browser_auth
        with self.store.tx() as db:
            t_row = one(db, "SELECT id, line FROM tasks WHERE id=?", (self.task_id,))
            rec = browser_auth.record_task_auth_request(
                db,
                task_id=self.task_id,
                line=str(t_row["line"] or self.line or "personal"),
                url=url,
                reason=reason,
            )
        return {
            "ok": True,
            "queued_auth_card": True,
            "domain": rec["domain"],
            "url": rec["url"],
            "note": "已登记本地浏览器一键授权请求。请直接简明说明当前阻塞点并结束本轮，工作台将自动向用户弹出『一键授权本机已登录浏览器继续』卡片。",
        }

    def _veeco_org_directory(self, query: str = "") -> dict:
        line_id = self.line or "personal"
        with self.store.read() as db:
            binding = team.get_line_team_binding(db, line_id)
            if binding.get("share_scope") != "org_shared" or not binding.get("org_id"):
                return {
                    "bound": False,
                    "line": line_id,
                    "note": "当前工作线为个人私有线，未绑定组织共享线，无法检索团队目录。",
                    "capabilities": [],
                    "members": [],
                }
            directory = team.list_directory(db, binding["org_id"])
        q = str(query or "").strip().lower()
        caps = directory.get("capabilities") or []
        mems = directory.get("members") or []
        if q:
            caps = [
                c for c in caps
                if q in str(c.get("slug") or "").lower()
                or q in str(c.get("title") or "").lower()
                or q in str(c.get("description") or "").lower()
                or any(q in str(k).lower() for k in (c.get("keywords") or []))
            ]
            mems = [
                m for m in mems
                if q in str(m.get("display_name") or "").lower()
                or q in str(m.get("user_handle") or "").lower()
            ]
        return {
            "bound": True,
            "org_id": binding["org_id"],
            "org_name": binding.get("org_name") or "",
            "shared_line_id": binding.get("shared_line_id") or "",
            "capabilities": caps[:20],
            "members": [
                {
                    "id": m.get("id"),
                    "display_name": m.get("display_name"),
                    "user_handle": m.get("user_handle"),
                    "member_kind": m.get("member_kind"),
                    "availability": m.get("availability"),
                    "online": m.get("online"),
                }
                for m in mems[:30]
            ],
        }

    def _veeco_ask_peer(self, args: dict) -> dict:
        line_id = self.line or "personal"
        with self.store.tx() as db:
            inq = team.create_outbound_inquiry(
                db,
                line_id=line_id,
                source_task_id=str(args.get("task_id") or ""),
                target_capability=str(args.get("target_capability") or ""),
                target_member_id=str(args.get("target_member_id") or ""),
                question=str(args.get("question") or ""),
                context_summary=str(args.get("context_summary") or ""),
                urgency=str(args.get("urgency") or "blocking"),
            )
        from . import team_client
        team_client.wake_team_sync()
        return {
            "inquiry_id": inq["id"],
            "status": inq["status"],
            "deadline_at": inq["deadline_at"],
            "note": (
                "已生成脱敏跨人询问草稿，待本机用户一键确认发送。"
                if inq["status"] == "draft_confirm"
                else "已入队发送至 Org Hub，待对方同事拍板后自动唤醒任务。"
            ),
        }

    def _scope_sql(self, col: str = "line"):
        if self.line:
            return f"{col}=?", (self.line,)
        return "1=1", ()

    def _briefing(self) -> dict:
        lcond, lparams = self._scope_sql("id")
        cond, params = self._scope_sql("line")
        tcond, tparams = self._scope_sql("t.line")
        with self.store.tx() as db:
            line_rows = rows(db, f"SELECT id,name FROM lines WHERE {lcond}", lparams)
            cands = rows(
                db,
                f"SELECT id,line,title,flow,version,source FROM candidates WHERE status='pending' AND {cond} AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:candidate:' || candidates.id) ORDER BY created DESC,rowid DESC",
                params,
            )
            tasks = rows(
                db,
                f"SELECT t.id,t.line,t.status,t.stage,t.reason,c.title FROM tasks t JOIN candidates c ON c.id=t.id WHERE {tcond} AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:' || t.id) ORDER BY t.updated DESC",
                tparams,
            )
            blocked = [t for t in tasks if t["status"] == "blocked"]
            active = [t for t in tasks if t["status"] not in ("blocked", "done")]
            done = [t for t in tasks if t["status"] == "done"]
            wfs = rows(db, f"SELECT id,line,name,flow FROM workflows WHERE archived=0 AND {cond} ORDER BY rowid DESC LIMIT 6", params)
            packets = {
                r["candidate"]: r
                for r in rows(db, "SELECT candidate,week,included,skipped FROM weekly_packets WHERE candidate IS NOT NULL")
            }
        return {
            "scope_line": self.line or "all",
            "lines": line_rows,
            "counts": {
                "pending_candidates": len(cands),
                "blocked": len(blocked),
                "active": len(active),
                "done": len(done),
                "workflows": len(wfs),
            },
            "top_candidates": [
                {
                    "id": c["id"],
                    "line": c["line"],
                    "title": c["title"],
                    "flow": c["flow"],
                    "version": c["version"],
                    "is_weekly": c["id"] in packets,
                }
                for c in cands[:5]
            ],
            "blocked_tasks": blocked[:5],
            "active_tasks": active[:5],
            "recent_done": done[:5],
            "workflows": wfs,
            "available_worker_agents": sorted(available_agents()),
            "computer_use": computer_use_capabilities(),
        }

    def _list_candidates(self) -> dict:
        cond, params = self._scope_sql("c.line")
        with self.store.tx() as db:
            items = rows(
                db,
                f"""SELECT c.id,c.line,c.title,c.body,c.criteria,c.flow,c.agent,c.reviewer,c.version,
                           COALESCE(s.name,w.name,c.source) AS origin,p.week,p.included,p.skipped
                    FROM candidates c
                    LEFT JOIN sources s ON c.source=s.id
                    LEFT JOIN workflows w ON c.source='workflow:'||w.id
                    LEFT JOIN weekly_packets p ON p.candidate=c.id
                    WHERE c.status='pending' AND {cond}
                      AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:candidate:' || c.id)
                    ORDER BY c.created DESC,c.rowid DESC LIMIT 12""",
                params,
            )
        out = []
        for item in items:
            clues = extract_weekly_clues(item["body"])[:3] if item.get("week") else []
            out.append({
                "id": item["id"],
                "line": item["line"],
                "title": item["title"],
                "flow": item["flow"],
                "criteria": item["criteria"],
                "version": item["version"],
                "origin": item["origin"],
                "is_weekly": bool(item.get("week")),
                "included": item.get("included"),
                "skipped": item.get("skipped"),
                "clues": [{"title": k["title"], "sentence": k["sentence"][:100], "refs": k["refs"]} for k in clues],
                "body_excerpt": item["body"][:260],
            })
        return {"scope_line": self.line or "all", "candidates": out}

    def _inspect_candidate(self, candidate_id: str) -> dict:
        if not candidate_id:
            raise Problem("缺少 candidate_id")
        with self.store.tx() as db:
            c = one(db, "SELECT * FROM candidates WHERE id=?", (candidate_id,))
            self._assert_line(c["line"])
            arch_row = db.execute("SELECT value FROM meta WHERE key=?", ("archive:candidate:" + candidate_id,)).fetchone()
            packet = db.execute("SELECT * FROM weekly_packets WHERE candidate=?", (candidate_id,)).fetchone()
        clues = extract_weekly_clues(c["body"])[:5] if packet else []
        return {
            "id": c["id"],
            "line": c["line"],
            "title": c["title"],
            "status": c["status"],
            "flow": c["flow"],
            "criteria": c["criteria"],
            "agent": c["agent"],
            "reviewer": c["reviewer"],
            "version": c["version"],
            "archived_at": int(arch_row["value"]) if arch_row and str(arch_row["value"]).isdigit() else 0,
            "is_weekly": bool(packet),
            "clues": clues,
            "body_excerpt": c["body"][:1200],
        }

    def _list_tasks(self, status_filter: str) -> dict:
        cond, params = self._scope_sql("t.line")
        with self.store.tx() as db:
            items = rows(
                db,
                f"""SELECT t.id,t.line,t.status,t.stage,t.revision,t.priority,t.reason,t.updated,
                           c.title,c.flow,c.criteria,c.agent,c.reviewer,
                           r.state AS release_state,d.hash AS delivery_hash
                    FROM tasks t
                    JOIN candidates c ON c.id=t.id
                    LEFT JOIN releases r ON r.task=t.id
                    LEFT JOIN deliveries d ON d.task=t.id
                    WHERE {cond} AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:' || t.id)
                    ORDER BY t.priority DESC,t.updated DESC LIMIT 20""",
                params,
            )
        if status_filter == "active":
            items = [x for x in items if x["status"] not in ("blocked", "done")]
        elif status_filter == "blocked":
            items = [x for x in items if x["status"] == "blocked"]
        elif status_filter == "done":
            items = [x for x in items if x["status"] == "done"]
        return {"scope_line": self.line or "all", "tasks": items}

    def _inspect_task(self, task_id: str) -> dict:
        if not task_id:
            raise Problem("缺少 task_id")
        with self.store.tx() as db:
            t = one(
                db,
                """SELECT t.*,c.title,c.body,c.criteria,c.flow,c.agent,c.reviewer
                   FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?""",
                (task_id,),
            )
            self._assert_line(t["line"])
            arch_row = db.execute("SELECT value FROM meta WHERE key=?", ("archive:task:" + task_id,)).fetchone()
            steps = rows(db, "SELECT stage,agent,created,substr(output,1,400) AS excerpt FROM steps WHERE task=? ORDER BY stage", (task_id,))
            delivery = db.execute("SELECT hash,created,substr(body,1,800) AS excerpt FROM deliveries WHERE task=?", (task_id,)).fetchone()
            release = db.execute("SELECT state,receipt FROM releases WHERE task=?", (task_id,)).fetchone()
        return {
            "id": t["id"],
            "line": t["line"],
            "title": t["title"],
            "status": t["status"],
            "stage": t["stage"],
            "revision": t["revision"],
            "reason": t["reason"],
            "flow": t["flow"],
            "criteria": t["criteria"],
            "archived_at": int(arch_row["value"]) if arch_row and str(arch_row["value"]).isdigit() else 0,
            "steps": steps,
            "release": dict(release) if release else None,
            "delivery": dict(delivery) if delivery else None,
        }

    def _search_knowledge(self, query: str) -> dict:
        q = query.strip().lower()
        cond, params = self._scope_sql("line")
        with self.store.tx() as db:
            sources = rows(
                db,
                f"SELECT id,line,name,provider,writable,health,substr(content,1,400) AS excerpt FROM knowledge_sources WHERE {cond} ORDER BY rowid DESC",
                params,
            )
            notes = rows(
                db,
                f"SELECT id,line,task,substr(body,1,300) AS body,created FROM notes WHERE {cond} ORDER BY created DESC LIMIT 12",
                params,
            )
            tips = rows(
                db,
                f"SELECT id,line,flow,advice,state FROM tips WHERE {cond} ORDER BY created DESC LIMIT 12",
                params,
            )
        if q:
            sources = [s for s in sources if q in (s["name"] + s["excerpt"]).lower()]
            notes = [n for n in notes if q in n["body"].lower()]
            tips = [t for t in tips if q in t["advice"].lower()]
        with self.store.tx() as db:
            snippets = knowledge.search_sources(db, self.line, query, max_chars=2000) if query else []
        return {
            "scope_line": self.line or "all",
            "knowledge_sources": sources[:6],
            "matched_snippets": snippets,
            "notes": notes[:6],
            "tips": tips[:6],
        }

    def _propose_knowledge_source(self, args: dict) -> dict:
        target_line = self.line or str(args.get("line") or "").strip() or "personal"
        with self.store.tx() as db:
            plan = knowledge.probe_and_plan(
                db,
                self.store.root,
                text=str(args.get("text") or ""),
                line=target_line,
                locator=str(args.get("locator") or ""),
                provider=str(args.get("provider") or ""),
                name=str(args.get("name") or ""),
                trigger_mode=str(args.get("trigger_mode") or ""),
                writable=args.get("writable") if isinstance(args.get("writable"), bool) else None,
            )
            rec = save_proposal(db, kind="knowledge_proposal", line=plan["line"], payload=plan, thread_id=self.thread_id)
        self._add_card("knowledge_proposal", rec["id"], plan.get("auth_hint") or "请核对归一化接入协议后确认接入")
        return {"proposal_id": rec["id"], "requires_manual_confirm": True, **plan}

    def _propose_goal(self, args: dict) -> dict:
        intent = str(args.get("intent") or args.get("text") or "").strip()
        if not intent:
            raise Problem("请说明想设定的目标内容")
        target_line = self.line or str(args.get("line") or "").strip() or "personal"
        due = str(args.get("due") or "").strip()[:20]
        with self.store.tx() as db:
            if not db.execute("SELECT 1 FROM lines WHERE id=?", (target_line,)).fetchone():
                first = db.execute("SELECT id FROM lines ORDER BY rowid LIMIT 1").fetchone()
                target_line = first["id"] if first else "personal"
            plan = goals_plans._heuristic_goal_proposal(intent)
            payload = {
                "line": target_line,
                "title": plan.get("title") or intent[:40],
                "summary": plan.get("summary") or intent[:180],
                "due": due,
                "autonomy": "auto",
                "criteria": plan.get("criteria") or [],
                "boundaries": plan.get("boundaries") or [],
                "milestones": plan.get("milestones") or [],
                "auto_schedule_review": bool(due),
            }
            rec = save_proposal(db, kind="goal_proposal", line=target_line, payload=payload, thread_id=self.thread_id)
        self._add_card("goal_proposal", rec["id"], "已生成目标立项与里程碑方案，请确认立项")
        return {"proposal_id": rec["id"], "requires_manual_confirm": True, **payload}

    def _propose_schedule(self, args: dict) -> dict:
        raw_text = str(args.get("text") or "").strip()
        if not raw_text:
            raise Problem("请说明定时任务的执行周期与内容")
        target_line = self.line or str(args.get("line") or "").strip() or "personal"
        with self.store.tx() as db:
            if not db.execute("SELECT 1 FROM lines WHERE id=?", (target_line,)).fetchone():
                first = db.execute("SELECT id FROM lines ORDER BY rowid LIMIT 1").fetchone()
                target_line = first["id"] if first else "personal"
            payload = parse_schedule_from_text(raw_text, line=target_line)
            if args.get("title"):
                payload["title"] = str(args["title"]).strip()[:60]
            rec = save_proposal(db, kind="schedule_proposal", line=target_line, payload=payload, thread_id=self.thread_id)
        self._add_card("schedule_proposal", rec["id"], f"周期：{payload['summary']}，请确认创建")
        return {"proposal_id": rec["id"], "requires_manual_confirm": True, **payload}

    def _list_workflows(self) -> dict:
        cond, params = self._scope_sql("line")
        with self.store.tx() as db:
            items = rows(
                db,
                f"SELECT id,line,name,flow,criteria,agent,reviewer,version FROM workflows WHERE archived=0 AND {cond} ORDER BY rowid DESC",
                params,
            )
        return {"scope_line": self.line or "all", "workflows": items}

    def _list_goals(self, include_done: bool = False) -> dict:
        from . import secretary_pulse
        with self.store.read() as db:
            all_goals = goals_plans.list_enriched_goals(db)
        bundle = secretary_pulse._collect_goals_bundle(all_goals, self.line)
        items = list(bundle["items"])
        if include_done:
            done_extra = [
                {k: v for k, v in it.items() if not k.startswith("_")}
                for it in bundle["all_classified"]
                if it["state"] == "done"
            ]
            items.extend(done_extra[:6])
        return {
            "scope_line": self.line or "all",
            "counts": bundle["counts"],
            "goals": items,
        }

    def _get_today_focus(self) -> dict:
        from . import secretary_pulse
        with self.store.read() as db:
            res = secretary_pulse.execute_workspace_pulse(
                db,
                text="/pulse",
                line=self.line,
                is_master_bot=not bool(self.line),
                store_root=self.store.root,
            )
        return {
            "scope_line": self.line or "all",
            "summary": (res or {}).get("summary_md") or "",
            "cards": (res or {}).get("cards") or [],
        }

    def _draft_candidate(self, args: dict) -> dict:
        requested_line = str(args.get("line") or "").strip()
        if requested_line and self.line and requested_line != self.line:
            raise Problem("不能越权向其他组织线起草候选", 403)
        target_line = self.line or requested_line or "personal"
        flow = str(args.get("flow") or "brief").strip()
        if flow not in FLOWS:
            flow = "brief"
        agent = str(args.get("agent") or "auto").strip()
        reviewer = str(args.get("reviewer") or "auto").strip()
        if agent not in AGENTS:
            agent = "auto"
        if reviewer not in AGENTS:
            reviewer = "auto"
        exec_mode = str(args.get("exec_mode") or "full").strip().lower()
        if exec_mode not in ("full", "sandbox", "computer_use"):
            exec_mode = "full"
        if exec_mode == "computer_use":
            validate_computer_use_assignment(agent, flow)
            if reviewer not in ("auto", "antigravity", "codex"):
                reviewer = agent if agent in ("antigravity", "codex") else "auto"
            validate_computer_use_assignment(reviewer, flow)
        title = str(args.get("title") or "").strip()[:180]
        body = str(args.get("body") or title).strip()[:40000]
        if not title:
            title = body.splitlines()[0][:80] if body else "待确认交办"
        criteria = str(args.get("criteria") or "").strip()[:3000]
        payload = {
            "line": target_line,
            "title": title,
            "body": body or title,
            "flow": flow,
            "agent": agent,
            "reviewer": reviewer,
        }
        if criteria and flow != "archive":
            payload["criteria"] = criteria
        with self.store.tx() as db:
            cid = create_candidate(db, payload, source="Agent 起草", external="agent-" + uid())
            tb_tid = str(getattr(self, "thread_id", "") or "").strip()
            if tb_tid:
                from . import bot_group as _bg_mcp
                _bg_mcp.stamp_task_owner_from_thread(db, cid, tb_tid)
            if exec_mode in ("sandbox", "computer_use"):
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + cid, exec_mode))
            c = one(db, "SELECT id,line,title,flow,criteria,agent,reviewer,status,version FROM candidates WHERE id=?", (cid,))
        self._add_card("candidate", c["id"], "已起草待确认候选（授权操作电脑）" if exec_mode == "computer_use" else "已起草待确认候选")
        return {
            "candidate_id": c["id"],
            "line": c["line"],
            "title": c["title"],
            "flow": c["flow"],
            "agent": c["agent"],
            "reviewer": c["reviewer"],
            "exec_mode": exec_mode,
            "criteria": c["criteria"],
            "status": c["status"],
            "version": c["version"],
            "requires_manual_confirm": True,
        }

    def _propose_card(self, kind: str, item_id: str, note: str) -> dict:
        if kind not in self.CARD_KINDS:
            raise Problem("不支持的卡片类型")
        if kind == "candidate":
            if not item_id:
                raise Problem("缺少 candidate item_id")
            with self.store.tx() as db:
                c = one(db, "SELECT id,line,status FROM candidates WHERE id=?", (item_id,))
                self._assert_line(c["line"])
        elif kind in ("task", "exception", "deliverable"):
            if not item_id:
                raise Problem("缺少 task item_id")
            with self.store.tx() as db:
                t = one(db, "SELECT id,line,status FROM tasks WHERE id=?", (item_id,))
                self._assert_line(t["line"])
        self._add_card(kind, item_id, note)
        return {"attached": True, "kind": kind, "id": item_id}


def _read_mcp_message(stdin):
    """Read either Content-Length framed or newline-delimited JSON-RPC message; return (msg, framed)."""
    while True:
        line = stdin.readline()
        if not line:
            return None, False
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(b"{"):
            return json.loads(stripped.decode("utf-8")), False
        headers = {}
        cur = line
        while cur and cur.strip():
            decoded = cur.decode("ascii", "replace")
            if ":" in decoded:
                k, v = decoded.split(":", 1)
                headers[k.strip().lower()] = v.strip()
            cur = stdin.readline()
        length = int(headers.get("content-length", "0"))
        if length <= 0:
            return None, True
        body = stdin.read(length)
        return json.loads(body.decode("utf-8")), True


def _write_mcp_message(stdout, payload: dict, framed: bool):
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if framed:
        stdout.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
    else:
        stdout.write(raw + b"\n")
    stdout.flush()


def _hub_rpc_proxy(action: str, payload: dict) -> dict | None:
    """Forward Hub operations to the live in-process Veeco McpHubPool over loopback HTTP when available."""
    url = (os.environ.get("APLIOT_MCP_HUB_URL") or "").strip()
    token = (os.environ.get("APLIOT_MCP_HUB_TOKEN") or "").strip()
    if not url or not token:
        return None
    body = json.dumps({"action": action, **payload}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Veeco-Hub-Token": token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=35.0) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        try:
            err_body = json.loads(exc.read().decode("utf-8", "replace"))
            if isinstance(err_body, dict) and err_body.get("error"):
                raise Problem(str(err_body["error"]), exc.code) from exc
        except Problem:
            raise
        except Exception:
            pass
        return None
    except (urllib.error.URLError, OSError, ValueError):
        return None


def handle_mcp_request(
    toolbox: ScopedToolbox,
    msg: dict,
    *,
    include_hub: bool = False,
    hub_only: bool = False,
    exec_mode: str = "full",
    runner: str = "",
    task_id: str = "",
) -> dict | None:
    """Handle one JSON-RPC 2.0 MCP request dict and return response dict (or None for notifications)."""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}
    if method == "notifications/initialized" or req_id is None:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "veeco-mcp-hub" if include_hub else "apliot-scoped-mcp", "version": "1.1.0"},
        }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        tools: list[dict] = []
        if not hub_only:
            tools.extend(
                {
                    "name": item["function"]["name"],
                    "description": item["function"]["description"],
                    "inputSchema": item["function"]["parameters"],
                }
                for item in toolbox.schemas()
            )
        if include_hub:
            hub_tools: list[dict] | None = None
            proxied = _hub_rpc_proxy(
                "list_tools",
                {"line": toolbox.line, "exec_mode": exec_mode, "runner": runner},
            )
            if isinstance(proxied, dict) and isinstance(proxied.get("tools"), list):
                hub_tools = proxied["tools"]
            if hub_tools is None:
                try:
                    hub_tools = mcp_hub.list_hub_tools(
                        toolbox.store,
                        line=toolbox.line,
                        exec_mode=exec_mode,
                        runner=runner,
                    )
                except Exception:
                    hub_tools = []
            for t in hub_tools:
                if not isinstance(t, dict) or not t.get("name"):
                    continue
                tools.append({
                    "name": str(t["name"]),
                    "description": str(t.get("description") or ""),
                    "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object", "properties": {}},
                })
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}
    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        try:
            is_hub_tool = include_hub and (name.startswith("mcp__") or name in ("veeco_mcp_discover", "veeco_mcp_call"))
            if is_hub_tool:
                proxied = _hub_rpc_proxy(
                    "call_tool",
                    {
                        "line": toolbox.line,
                        "exec_mode": exec_mode,
                        "runner": runner,
                        "task_id": task_id,
                        "tool_name": name,
                        "arguments": args if isinstance(args, dict) else {},
                    },
                )
                if isinstance(proxied, dict) and "result" in proxied:
                    out = proxied["result"]
                else:
                    out = mcp_hub.call_hub_tool(
                        toolbox.store,
                        line=toolbox.line,
                        exec_mode=exec_mode,
                        runner=runner,
                        task_id=task_id,
                        full_tool_name=name,
                        arguments=args if isinstance(args, dict) else {},
                    )
                if isinstance(out, dict) and isinstance(out.get("content"), list):
                    return {"jsonrpc": "2.0", "id": req_id, "result": out}
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                        "isError": False,
                    },
                }
            if hub_only:
                raise Problem(f"未知的 Hub 工具：{name}", 404)
            out = toolbox.call(name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except Problem as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, ensure_ascii=False)}],
                    "isError": True,
                },
            }
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(
    store: Store,
    line: str = "",
    *,
    include_hub: bool = False,
    hub_only: bool = False,
    exec_mode: str = "full",
    runner: str = "",
    task_id: str = "",
):
    """Run MCP stdio server loop until EOF."""
    toolbox = ScopedToolbox(store, line=line, task_id=task_id, exec_mode=exec_mode)
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        msg, framed = _read_mcp_message(stdin)
        if msg is None:
            break
        resp = handle_mcp_request(
            toolbox,
            msg,
            include_hub=include_hub,
            hub_only=hub_only,
            exec_mode=exec_mode,
            runner=runner,
            task_id=task_id,
        )
        if resp is not None:
            _write_mcp_message(stdout, resp, framed)


def main():
    p = argparse.ArgumentParser(description="Veeco Scoped MCP Server & Aggregating Hub")
    p.add_argument("--data", type=Path, required=True)
    p.add_argument("--line", default="")
    p.add_argument("--mode", default="full")
    p.add_argument("--runner", default="")
    p.add_argument("--task", default="")
    p.add_argument("--include-hub", action="store_true")
    p.add_argument("--hub-only", action="store_true")
    args = p.parse_args()
    serve_stdio(
        Store(args.data),
        line=args.line,
        include_hub=bool(args.include_hub or args.hub_only),
        hub_only=bool(args.hub_only),
        exec_mode=args.mode,
        runner=args.runner,
        task_id=args.task,
    )


if __name__ == "__main__":
    main()
