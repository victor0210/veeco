"""Veeco Secretary Invisible Instant-Pulse Kernel (`L-1` Workspace Introspection).

Embeds high-leverage AI Agent design patterns directly inside Veeco's scheduling
kernel with zero user-facing configuration jargon:

1. Routing + Closed-Loop Re-routing (Pattern 05):
   Separates read-only workspace introspection (`data_pulse`, <50ms, zero project
   assignment, zero task creation) from conversational light Q&A (`light_qa`) and
   project worker execution (`project_task`), with strict mutation veto guards and
   automatic fallback re-routing when no workspace state applies.
2. Direct In-Process Tool Read Gate (Pattern 01) & Fault-Isolated Fan-out (Pattern 06):
   Collects enriched goals, active matters, project radar, and recent deliverables
   in parallel-isolated collectors so one noisy/empty source never blocks others.
3. Structured Data Chaining (Pattern 04) & Zero-Token Reflection Guard (Pattern 07):
   Chains raw DB extraction -> risk/priority scoring -> strict org-line isolation
   & jargon-stripping verification -> declarative `A2UI 1.0` micro-view cards.
4. Memory Write-Worthiness Gate (Pattern 11):
   Flags transient status snapshots (`ephemeral_pulse=True`) so ephemeral counts
   never pollute persistent P0/P1 Bot group memories.
5. Read-Zero-Friction / Write-Explicit-Confirm HITL (Pattern 12):
   Executes read-only queries immediately without project-choice popups while
   exposing 1-click manual confirmation buttons (`revision`-checked) on cards.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from typing import Any, Callable

from . import a2ui, goals_plans, secretary_prep, secretary_store as ss
from .store import rows

# ── Hard Veto Guards: Never intercept mutations, fixes, or creation proposals ──

_MUTATION_OR_BUILD_VETO_RE = re.compile(
    r"(?:"
    r"开发|实现|修复|修掉|修一下|修好|修个|重构|调试|写一个|改一下|改成|改为|换成|替换成?"
    r"|美化|调整|调大|调小|优化|完善|补齐|补上|补充|新增|添加|加一个|加上|去掉|删掉|删除|移除|隐藏"
    r"|挪到|移到|对齐|统一|拆分|合并|接入|升级|适配|回滚|部署|发布|重启|编译|打包"
    r"|\bfix\b|\bimplement\b|\brefactor\b|\breplace\b|\bdeploy\b"
    r"|(?:有问题|出问题|报错|崩溃|闪退|失效|不生效|没反应|点不动|打不开|加载不出|错位|重叠|遮挡|截断)"
    r"|(?:可以|能否|能不能|麻烦|帮我|请).{0,14}(?:换|改|修|调|加|删|去|美化|重构|实现|开发|写|生成代码)"
    r")",
    re.I,
)

_PROPOSAL_CREATE_VETO_RE = re.compile(
    r"(?:"
    r"(?:新建|创建|建个|起草|交办|派工|拆成|分发|派发).{0,8}任务|\bcreate\s+task\b"
    r"|(?:设定|设置|新建|创建|立项|新增|制定|发起|定一个?).{0,10}(?:(?:长期)?目标|专项)|(?:目标|专项)立项|拆解里程碑|\bcreate\s+goal\b|\bset\s+goal\b"
    r"|(?:设置|创建|新建|加一个?|安排).{0,8}(?:定时|定期|周期|循环|提醒)"
    r"|(?:每天|每日|每周|每星期|每月|每(?:隔)?\s*\d+\s*小时|工作日|周一到周五).{1,36}(?:执行|汇总|发|查|巡检|生成|提醒|同步|跑|报告|复盘)"
    r"|(?:接入|集成|绑定|挂载|关联|导入).{0,20}(?:知识库|知识源|文档|notion|confluence|语雀)"
    r"|(?:切换|改成|换成|设为|调成).{0,8}(?:策略|模式|预设)"
    r"|(?:把|将).{1,28}(?:通知|提醒|消息|告警|推送).{0,8}(?:静默|屏蔽|忽略|过滤|折叠|摘要|升格|待拍板)"
    r"|^(?:以后|今后|每次|下次|不要再|别再).{1,36}(?:静默|屏蔽|忽略|折叠|摘要|提醒|打扰)"
    r"|@全组进度|全组(?:进度|状态|记忆)|其他\s*bot|大家(?:各自)?的?进度"
    r")",
    re.I,
)

_POLICY_STYLE_BRIEFING_RE = re.compile(
    r"(?:帮我判断|先处理哪|待拍板|按.{0,6}策略|策略过滤)",
    re.I,
)

# ── Positive Workspace Introspection Slot Patterns ────────────────────────────

_SLASH_PULSE_MAP: dict[str, list[str]] = {
    "/goals": ["goals"],
    "/risks": ["goals"],
    "/today": ["today"],
    "/agenda": ["today"],
    "/projects": ["projects"],
    "/pulse": ["goals", "today"],
}

_GOAL_PULSE_RE = re.compile(
    r"(?:"
    r"(?:我(?:现在|目前|当前|手头)?的?|当前|目前|现在|所有|全部|整体|各个?)?.{0,8}(?:目标|专项).{0,16}(?:什么情况|进展|进度|状态|怎么样|如何|风险|滞后|延期|卡点|未开始|进行中|完成|达成|盘点|汇总|情况)"
    r"|(?:哪些|有没有|查看|看看|查一下|汇报|说说).{0,10}(?:目标|专项)"
    r"|(?:目标|专项)(?:情况|进展|进度|状态|风险|总览|概览|清单|列表)"
    r"|里程碑.{0,12}(?:进展|进度|状态|情况|风险|未开始|进行中|卡住)"
    r"|(?:未开始|还没开始|待启动|延期|滞后).{0,10}(?:的)?(?:目标|专项|里程碑)"
    r")",
    re.I,
)

_COLLOQUIAL_GOAL_AND_TODAY_RE = re.compile(
    r"(?:"
    r"(?:现在|目前|当前|手头|整体|全局|最近|近期)?.{0,8}(?:有什么|有哪些|存在什么|有啥|有没有|哪里有).{0,10}(?:风险|卡点|延期|滞后|隐患|阻塞)"
    r"|(?:风险|卡点|延期|滞后).{0,10}(?:有哪些|有什么|需要关注|多不多|情况)"
    r"|(?:汇报|同步|盘点|看看|查一下|说说).{0,10}(?:整体|全局|当前|目前|手头|最近)?.{0,6}(?:进度(?!条)|进展|风险)"
    r"|(?:最近|近期|目前|现在|当前|手头|整体|全局).{0,8}(?:有什么|有哪些|有啥).{0,6}(?:新)?(?:进展|进度(?!条))"
    r"|^(?:目前|现在|当前|手头|整体|最近|近期)(?:的)?(?:工作|事情|事项|任务)?(?:整体)?(?:进展|进度(?!条)|什么情况|情况如何|怎么样)[？?！!吧呢呀~\s]*$"
    r"|(?:哪些|有什么|有哪些|还有哪些|多少).{0,12}(?:还没开始|未开始|没开始|还没动|待启动)"
    r"|(?:还没开始|未开始|没开始|还没动|待启动)的?(?:目标|专项|项目|工作|任务|事项|事情|事|里程碑)?.{0,10}(?:有哪些|有什么|是哪些|有多少|多不多|情况)"
    r"|(?:未开始|还没开始).{0,10}(?:和|与|及)?.{0,8}(?:进行中|推进中|在跑)"
    r"|(?:现在|目前|当前|手头|今天|今日)?.{0,10}(?:还有多少|还有哪些|有什么|有哪些|剩多少|还剩多少).{0,10}(?:没做完|还没做完|未完成|没完成|还没完成|待完成|没搞定|没收尾)"
    r"|(?:没做完|还没做完|未完成|没完成|待完成)的?(?:任务|事项|事情|事|工作|目标|专项)?.{0,8}(?:有哪些|有什么|还有多少|剩多少)"
    r")",
    re.I,
)

_PROJECT_RADAR_RE = re.compile(
    r"(?:"
    r"(?:各个?|所有|全部|目前|现在|手头|整体).{0,6}(?:项目|工作线).{0,16}(?:什么情况|进展|进度|状态|怎么样|如何|风险|未开始|进行中|概况|盘点|汇总|负载)"
    r"|(?:哪些|哪个|有没有).{0,6}(?:项目|工作线).{0,14}(?:未开始|还没动|没开始|进行中|在跑|有风险|卡住|积压|空闲)"
    r"|(?:未开始|进行中).{0,8}(?:和|与|及)?.{0,6}(?:进行中|未开始)?.{0,6}的?(?:项目|工作线)"
    r"|项目(?:整体|全局)?(?:进展|进度|情况|风险|总览|概览|盘点)"
    r")",
    re.I,
)

_TODAY_AGENDA_RE = re.compile(
    r"(?:"
    r"(?:今天|今日|现在|接下来|眼下|目前).{0,10}(?:需要做什么|要做什么|做什么|该做什么|干什么|干啥|干嘛|做啥|先做什么|先干哪个|先做哪个|安排|待办|急件|重点|优先级|先处理哪)"
    r"|(?:今日|今天的?)(?:工作)?(?:简报|待办|清单|重点|安排)"
    r"|(?:有什么|有哪些|看看|查一下|还有多少).{0,8}(?:待验收|没验收|未验收|待拍板|待处理|卡住|阻塞|急件|急事|待办)"
    r"|(?:现在|目前|手头|后台)?.{0,8}(?:在跑什么|有什么在跑|有哪些.{0,8}(?:进行中|推进中|在跑|正在跑|运行中)的?(?:任务|事项|事情|事|活|工作)?)"
    r"|(?:进行中|推进中|正在跑|在跑|运行中)的?(?:任务|事项|事情|事|活|工作).{0,10}(?:有哪些|有什么|是哪些|有多少|什么情况|进展|进度(?!条)|怎么样)"
    r"|推进中.{0,8}(?:进度(?!条)|卡点|任务|事项)"
    r")",
    re.I,
)

_DELIVERABLE_LOOKUP_RE = re.compile(
    r"(?:"
    r"(?:刚|刚刚|最近|最新|上一个).{0,10}(?:跑完|完成|交付|结束).{0,12}(?:任务|报告|结果|结论|产物|改了啥|是什么|在哪)"
    r")",
    re.I,
)

_PROJECT_WORK_CUE_RE = re.compile(
    r"(?:"
    r"[/\\][\w.-]+"
    r"|\b[\w-]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|css|html|json|yaml|yml|toml|md|sql|sh|swift|go|rs|java)\b"
    r"|代码仓|仓库|worktree|分支|commit|提交|\bPR\b|单测|单元测试|\bE2E\b|playwright"
    r"|接口|端点|数据库表|workbench\.sqlite3|迁移脚本|组件|页面|弹窗|按钮|图标|样式|配色|布局|状态栏|侧边栏|顶栏"
    r"|日志|堆栈|部署|发版|打包|竞品|市场调研|调研报告|排查|定位|抓取|爬虫|脚本"
    r"|生成.{0,8}(?:报告|表格|文件|方案)|整理一份"
    r")",
    re.I,
)

_FILE_OR_REPO_TARGET_RE = re.compile(
    r"(?:"
    r"[/\\][\w.-]+"
    r"|\b[\w-]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|css|html|json|yaml|yml|toml|md|sql|sh|swift|go|rs|java)\b"
    r"|代码仓|仓库|worktree|修改文件|改代码|提交|commit|\bPR\b"
    r")",
    re.I,
)

_PURE_TEXT_POLISH_RE = re.compile(
    r"(?:润色|改写得更|缩写成|扩写|翻译成?|怎么翻译|英文怎么说|中文怎么说|\btranslate\b|\bpolish\b)",
    re.I,
)

_LIGHT_QA_POSITIVE_RE = re.compile(
    r"(?:"
    r"什么是|啥是|是什么|指什么|有什么区别|区别是什么|怎么理解|解释一下|科普一下|介绍一下|为什么叫|原理是什么"
    r"|翻译成?|怎么翻译|英文怎么说|中文怎么说|润色|改写得更|缩写成|扩写|总结一下这段|怎么表达|怎么回比较"
    r"|怎么算|等于多少|几月几号|星期几|推荐几个"
    r"|\bwhat\s+is\b|\bdifference\s+between\b|\bexplain\b|\btranslate\b|\brewrite\b|\bpolish\b"
    r"|[?？]\s*$"
    r")",
    re.I,
)

_INTERNAL_JARGON_RE = re.compile(r"\b(?:L-1|L0|L1|L2|L3|MCP|A2UI)\b")


def classify_workspace_pulse_intent(
    text: str,
    *,
    has_attachments: bool = False,
    has_ctx_items: bool = False,
    has_focused_card: bool = False,
) -> dict[str, Any]:
    """Classify whether `text` should enter the `<50ms` `L-1` workspace pulse fast-path."""
    clean = str(text or "").strip()
    if not clean or has_attachments or has_ctx_items or has_focused_card:
        return {"is_pulse": False, "slots": [], "veto": "context_or_attachment"}
    if len(clean) > 160:
        return {"is_pulse": False, "slots": [], "veto": "too_long"}

    low_cmd = clean.lower()
    if low_cmd in _SLASH_PULSE_MAP:
        return {
            "is_pulse": True,
            "slots": list(_SLASH_PULSE_MAP[low_cmd]),
            "slash": low_cmd,
            "include_policy_lead": False,
            "veto": "",
        }

    if _PROPOSAL_CREATE_VETO_RE.search(clean):
        return {"is_pulse": False, "slots": [], "veto": "proposal_or_policy_mutation"}
    if _MUTATION_OR_BUILD_VETO_RE.search(clean):
        return {"is_pulse": False, "slots": [], "veto": "build_or_fix_intent"}

    slots: list[str] = []
    if _GOAL_PULSE_RE.search(clean):
        slots.append("goals")
    if _PROJECT_RADAR_RE.search(clean):
        slots.append("projects")
    if _TODAY_AGENDA_RE.search(clean):
        slots.append("today")
    if _COLLOQUIAL_GOAL_AND_TODAY_RE.search(clean):
        if "goals" not in slots:
            slots.append("goals")
        if "today" not in slots:
            slots.append("today")
        if re.search(r"(?:未开始|还没开始|还没动)", clean) and "projects" not in slots:
            slots.append("projects")
    if _DELIVERABLE_LOOKUP_RE.search(clean):
        slots.append("deliverables")

    if not slots:
        return {"is_pulse": False, "slots": [], "veto": "no_slot_match"}

    include_policy = bool(_POLICY_STYLE_BRIEFING_RE.search(clean))
    return {
        "is_pulse": True,
        "slots": slots,
        "slash": "",
        "include_policy_lead": include_policy,
        "veto": "",
    }


def _match_mentioned_line(text: str, line_rows: list[dict[str, Any]]) -> tuple[str, str]:
    """Detect if the user explicitly named a specific project line in `text`."""
    low = str(text or "").lower()
    best_id = ""
    best_name = ""
    best_len = 0
    for r in line_rows:
        lid = str(r.get("id") or "").strip()
        lname = str(r.get("name") or lid).strip()
        if not lid or lid == "personal":
            continue
        for tok in (lname, lid):
            t = tok.strip().lower()
            if len(t) >= 2 and t in low and len(t) > best_len:
                best_id = lid
                best_name = lname
                best_len = len(t)
    return best_id, best_name


def _classify_goal_pulse_item(g: dict[str, Any]) -> dict[str, Any]:
    """Transform an enriched goal row into a prioritized, flat `veeco.goal_pulse` item."""
    st = str(g.get("status") or "active").strip().lower()
    pct = max(0, min(100, int(g.get("pct") or 0)))
    raw_tp = g.get("time_pct")
    time_pct = max(0, min(100, int(raw_tp))) if isinstance(raw_tp, (int, float)) else -1
    days_left = g.get("days_left") if isinstance(g.get("days_left"), int) else None
    sc = g.get("status_counts") if isinstance(g.get("status_counts"), dict) else {}
    pending_cnt = int(sc.get("waiting") or sc.get("pending") or 0)
    running_cnt = int(sc.get("running") or 0)
    done_cnt = int(sc.get("done") or g.get("done_count") or 0)
    blocked_cnt = max(int(sc.get("blocked") or 0), int(g.get("blocked_count") or 0))
    verify_cnt = int(g.get("pending_verify_count") or 0) + int(g.get("pending_approvals_count") or 0)
    risk_chain = g.get("risk_chain_ids") if isinstance(g.get("risk_chain_ids"), list) else []

    nodes = g.get("nodes") if isinstance(g.get("nodes"), list) else []
    first_launch_node = next(
        (
            n for n in nodes
            if isinstance(n, dict)
            and str(n.get("status") or "") in ("waiting", "pending")
            and not str(n.get("task_id") or "").strip()
            and str(n.get("owner_type") or "agent") == "agent"
        ),
        None,
    )
    focus_node = (
        next((n for n in nodes if isinstance(n, dict) and n.get("status") == "blocked"), None)
        or next((n for n in nodes if isinstance(n, dict) and n.get("status") == "running"), None)
        or first_launch_node
        or (nodes[0] if nodes and isinstance(nodes[0], dict) else None)
    )

    is_overdue = days_left is not None and days_left < 0 and st != "done"
    is_lagging = time_pct >= 35 and pct < 100 and (time_pct - pct) >= 20 and st != "done"
    has_risk = st == "blocked" or blocked_cnt > 0 or is_overdue or is_lagging or len(risk_chain) > 0

    if st == "done":
        state = "done"
        state_label = "已达成"
        prio = 4
    elif has_risk:
        state = "risk"
        if blocked_cnt > 0 or st == "blocked":
            state_label = f"受阻 · {blocked_cnt} 项卡点" if blocked_cnt > 0 else "受阻停靠"
            prio = 0
        elif is_overdue:
            state_label = f"逾期 {abs(int(days_left or 0))} 天"
            prio = 0
        else:
            state_label = "进度滞后风险"
            prio = 0
    elif st == "review" or verify_cnt > 0:
        state = "verify"
        state_label = "待终验达成" if st == "review" else f"待验收 {verify_cnt}"
        prio = 1
    elif pct == 0 and running_cnt == 0 and done_cnt == 0:
        state = "not_started"
        state_label = "已暂停 · 未启动" if st == "paused" else "未开始"
        prio = 3
    else:
        state = "in_progress"
        state_label = "已暂停" if st == "paused" else "进行中"
        prio = 2

    parts_stat: list[str] = []
    if pending_cnt:
        parts_stat.append(f"未开始 {pending_cnt}")
    if running_cnt:
        parts_stat.append(f"进行中 {running_cnt}")
    if verify_cnt:
        parts_stat.append(f"待验收 {verify_cnt}")
    if blocked_cnt:
        parts_stat.append(f"阻塞 {blocked_cnt}")
    if done_cnt and len(parts_stat) < 3:
        parts_stat.append(f"已完成 {done_cnt}")
    node_summary = " · ".join(parts_stat) if parts_stat else "尚未拆解子节点"

    detail_text = ""
    if state == "risk":
        blk_reason = str(g.get("blocked_task_reason") or "").strip()
        blk_node = next((n for n in nodes if isinstance(n, dict) and n.get("status") == "blocked"), None)
        if blk_node:
            n_title = str(blk_node.get("title") or "").strip()
            detail_text = f"卡点「{n_title[:26]}」" + (f"：{blk_reason[:44]}" if blk_reason else "执行受阻")
        elif blk_reason:
            detail_text = f"风险：{blk_reason[:64]}"
        elif is_overdue:
            detail_text = f"已逾期 {abs(int(days_left or 0))} 天，当前完成 {pct}%"
        elif is_lagging:
            detail_text = f"时间已过 {time_pct}% 但完成度 {pct}%，存在延期风险"
        if len(risk_chain) > 1:
            detail_text = f"{detail_text}（波及关联节点 {len(risk_chain)} 项）".strip()
    elif state == "not_started":
        if first_launch_node:
            detail_text = f"首节点待启动：{str(first_launch_node.get('title') or '')[:38]}"
        else:
            detail_text = str(g.get("next_hint") or "尚未启动执行节点")[:68]
    else:
        act_title = str(g.get("active_task_title") or "").strip()
        if act_title:
            clean_act = goals_plans.strip_goal_title_prefix(act_title, str(g.get("title") or ""))
            detail_text = f"当前推进：{clean_act[:42]}"
        else:
            detail_text = str(g.get("next_hint") or g.get("summary") or "")[:68]

    return {
        "_prio": prio,
        "_pct": pct,
        "goal_id": str(g["id"]),
        "title": str(g.get("title") or "未命名目标")[:72],
        "line": str(g.get("line") or "personal"),
        "line_name": str(g.get("line_name") or g.get("line") or "个人工作")[:28],
        "state": state,
        "state_label": state_label[:24],
        "pct": pct,
        "time_pct": time_pct,
        "node_summary": node_summary[:56],
        "detail_text": detail_text[:96],
        "launch_node_id": str(first_launch_node.get("id") or "") if first_launch_node else "",
        "launch_node_title": str(first_launch_node.get("title") or "")[:36] if first_launch_node else "",
        "focus_node_id": str(focus_node.get("id") or "") if focus_node else "",
        "revision": int(g.get("revision") or 1),
    }


def _collect_goals_bundle(raw_goals: list[dict[str, Any]], scope_line: str) -> dict[str, Any]:
    scoped = [
        g for g in raw_goals
        if g.get("status") != "archived" and (not scope_line or str(g.get("line") or "") == scope_line)
    ]
    classified = [_classify_goal_pulse_item(g) for g in scoped]
    active_items = [it for it in classified if it["state"] != "done"]
    done_items = [it for it in classified if it["state"] == "done"]
    active_items.sort(key=lambda x: (x["_prio"], x["_pct"]))

    counts = {
        "risk": sum(1 for x in active_items if x["state"] == "risk"),
        "verify": sum(1 for x in active_items if x["state"] == "verify"),
        "in_progress": sum(1 for x in active_items if x["state"] == "in_progress"),
        "not_started": sum(1 for x in active_items if x["state"] == "not_started"),
        "done": len(done_items),
    }
    clean_items = [
        {k: v for k, v in it.items() if not k.startswith("_")}
        for it in active_items[:10]
    ]
    return {"counts": counts, "items": clean_items, "all_classified": classified}


def _collect_today_bundle(
    matters: list[dict[str, Any]],
    classified_goals: list[dict[str, Any]],
    line_names: dict[str, str],
) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    def _matter_task_id(m: dict[str, Any]) -> str:
        fp = str(m.get("source_fingerprint") or "")
        return fp[5:].strip() if fp.startswith("task:") else ""

    urgent_or_blocked = [
        m for m in matters
        if (m.get("bucket") == "todo" and m.get("sub_bucket") == "urgent")
        or (m.get("bucket") == "tracking" and m.get("sub_bucket") == "blocked")
    ]
    verify_or_decision = [
        m for m in matters
        if m.get("bucket") == "todo" and m.get("sub_bucket") in ("verify", "decision")
    ]
    running_matters = [
        m for m in matters
        if m.get("bucket") == "tracking" and m.get("sub_bucket") == "running"
    ]

    for m in urgent_or_blocked[:4]:
        lid = str(m.get("line") or "personal")
        t_str = str(m.get("title") or "")[:68]
        seen_titles.add(t_str)
        items.append({
            "lane": "blocker",
            "lane_label": "需清障",
            "kind": "matter",
            "title": t_str,
            "sub_text": str(m.get("one_line_meta") or "等待人工介入或处理异常")[:56],
            "line": lid,
            "line_name": line_names.get(lid, lid)[:24],
            "matter_id": str(m.get("id") or ""),
            "task_id": _matter_task_id(m),
            "goal_id": str(m.get("goal_id") or ""),
            "node_id": "",
            "revision": int(m.get("revision") or 1),
        })

    for g in classified_goals:
        if g["state"] == "risk" and len(items) < 5:
            gt = g["title"]
            if gt not in seen_titles:
                seen_titles.add(gt)
                items.append({
                    "lane": "blocker",
                    "lane_label": "目标风险",
                    "kind": "goal_risk",
                    "title": gt,
                    "sub_text": (g["detail_text"] or g["state_label"])[:56],
                    "line": g["line"],
                    "line_name": g["line_name"],
                    "matter_id": "",
                    "task_id": "",
                    "goal_id": g["goal_id"],
                    "node_id": g["focus_node_id"],
                    "revision": g["revision"],
                })

    for m in verify_or_decision[:4]:
        lid = str(m.get("line") or "personal")
        t_str = str(m.get("title") or "")[:68]
        is_ver = m.get("sub_bucket") == "verify"
        seen_titles.add(t_str)
        items.append({
            "lane": "verify",
            "lane_label": "待验收" if is_ver else "待拍板",
            "kind": "matter_verify" if is_ver else "matter",
            "title": t_str,
            "sub_text": str(m.get("one_line_meta") or ("已完成交付，可一键验收" if is_ver else "待你确认处理方案"))[:56],
            "line": lid,
            "line_name": line_names.get(lid, lid)[:24],
            "matter_id": str(m.get("id") or ""),
            "task_id": _matter_task_id(m),
            "goal_id": str(m.get("goal_id") or ""),
            "node_id": "",
            "revision": int(m.get("revision") or 1),
        })

    for g in classified_goals:
        if g["state"] == "not_started" and g.get("launch_node_id") and len(items) < 9:
            items.append({
                "lane": "launch",
                "lane_label": "待启动",
                "kind": "goal_node",
                "title": f"{g['title'][:32]} · {g['launch_node_title'] or '首节点'}",
                "sub_text": "目标尚未启动，可一键派发首节点",
                "line": g["line"],
                "line_name": g["line_name"],
                "matter_id": "",
                "task_id": "",
                "goal_id": g["goal_id"],
                "node_id": g["launch_node_id"],
                "revision": g["revision"],
            })

    for m in running_matters[:3]:
        if len(items) >= 10:
            break
        lid = str(m.get("line") or "personal")
        items.append({
            "lane": "running",
            "lane_label": "进行中",
            "kind": "matter",
            "title": str(m.get("title") or "")[:68],
            "sub_text": str(m.get("one_line_meta") or m.get("current_phase") or "后台推进中")[:56],
            "line": lid,
            "line_name": line_names.get(lid, lid)[:24],
            "matter_id": str(m.get("id") or ""),
            "task_id": _matter_task_id(m),
            "goal_id": str(m.get("goal_id") or ""),
            "node_id": "",
            "revision": int(m.get("revision") or 1),
        })

    return {
        "blocker_count": sum(1 for x in items if x["lane"] == "blocker"),
        "verify_count": sum(1 for x in items if x["lane"] == "verify"),
        "focus_count": sum(1 for x in items if x["lane"] in ("launch", "running")),
        "raw_counts": {
            "urgent": sum(1 for m in matters if m.get("bucket") == "todo" and m.get("sub_bucket") == "urgent"),
            "decision": sum(1 for m in matters if m.get("bucket") == "todo" and m.get("sub_bucket") == "decision"),
            "verify": sum(1 for m in matters if m.get("bucket") == "todo" and m.get("sub_bucket") == "verify"),
            "blocked": sum(1 for m in matters if m.get("bucket") == "tracking" and m.get("sub_bucket") == "blocked"),
            "running": len(running_matters),
        },
        "items": items[:10],
    }


def _collect_projects_bundle(
    line_rows: list[dict[str, Any]],
    classified_goals: list[dict[str, Any]],
    matters: list[dict[str, Any]],
    pending_cands_by_line: dict[str, int],
    scope_line: str,
) -> dict[str, Any]:
    proj_items: list[dict[str, Any]] = []
    for lr in line_rows:
        lid = str(lr.get("id") or "").strip()
        if not lid or (scope_line and lid != scope_line):
            continue
        lname = str(lr.get("name") or lid).strip()
        l_goals = [g for g in classified_goals if g["line"] == lid and g["state"] != "done"]
        l_mats = [m for m in matters if str(m.get("line") or "") == lid]
        risk_g = [g for g in l_goals if g["state"] == "risk"]
        unstarted_g = [g for g in l_goals if g["state"] == "not_started"]
        inprog_g = [g for g in l_goals if g["state"] in ("in_progress", "verify")]
        blk_m = [m for m in l_mats if m.get("sub_bucket") in ("blocked", "urgent")]
        run_m = [m for m in l_mats if m.get("bucket") == "tracking" and m.get("sub_bucket") == "running"]
        only_ver_m = [m for m in l_mats if m.get("bucket") == "todo" and m.get("sub_bucket") == "verify"]
        ver_m = [m for m in l_mats if m.get("bucket") == "todo" and m.get("sub_bucket") in ("verify", "decision")]
        pend_c = int(pending_cands_by_line.get(lid) or 0)

        unstarted_total = len(unstarted_g) + pend_c
        running_total = len(run_m) + len(inprog_g)

        if risk_g or blk_m:
            state = "risk"
            state_label = "存在风险"
            prio = 0
        elif running_total > 0 or only_ver_m:
            state = "running"
            state_label = "推进中"
            prio = 1
        elif unstarted_total > 0:
            state = "not_started"
            state_label = "未开始 / 待启动"
            prio = 2
        else:
            state = "idle"
            state_label = "暂无活跃项"
            prio = 3

        segs: list[str] = []
        if inprog_g or run_m:
            segs.append(f"进行中 {len(inprog_g)} 目标 / {len(run_m)} 任务")
        if unstarted_g:
            segs.append(f"未开始目标 {len(unstarted_g)}")
        if pend_c:
            segs.append(f"待确认草案 {pend_c}")
        if ver_m:
            segs.append(f"待验收/拍板 {len(ver_m)}")
        if risk_g or blk_m:
            segs.append(f"风险/卡点 {len(risk_g) + len(blk_m)}")
        summary_text = " · ".join(segs) if segs else "当前无未开始或运行中事项"

        risk_text = ""
        if risk_g:
            risk_text = f"{risk_g[0]['title'][:24]}：{risk_g[0]['detail_text'] or risk_g[0]['state_label']}"[:76]
        elif blk_m:
            risk_text = f"受阻事项：{str(blk_m[0].get('title') or '')[:44]}"

        if prio == 3 and len(line_rows) > 4 and lid == "personal":
            # Keep idle fallback compact unless few lines exist
            pass

        proj_items.append({
            "_prio": prio,
            "_weight": -(len(risk_g) * 10 + running_total * 4 + unstarted_total * 2 + len(ver_m)),
            "line": lid,
            "line_name": lname[:28],
            "state": state,
            "state_label": state_label,
            "summary_text": summary_text[:84],
            "risk_text": risk_text[:84],
            "goal_count": len(l_goals),
            "unstarted_count": unstarted_total,
            "running_count": len(run_m),
            "verify_count": len(ver_m),
            "top_goal_id": l_goals[0]["goal_id"] if l_goals else "",
        })

    proj_items.sort(key=lambda x: (x["_prio"], x["_weight"], 0 if x["line"] != "personal" else 1))
    # Prioritize active/unstarted/risk projects; keep at most 2 idle lines so card stays crisp
    non_idle = [p for p in proj_items if p["state"] != "idle"]
    idle = [p for p in proj_items if p["state"] == "idle"]
    merged = non_idle + idle[: (2 if non_idle else 4)]
    clean_items = [{k: v for k, v in p.items() if not k.startswith("_")} for p in merged[:8]]
    return {
        "risk_projects": sum(1 for p in proj_items if p["state"] == "risk"),
        "active_projects": sum(1 for p in proj_items if p["state"] == "running"),
        "unstarted_projects": sum(1 for p in proj_items if p["state"] == "not_started"),
        "items": clean_items,
    }


def _run_parallel_collectors(tasks: dict[str, Callable[[], Any]], timeout_sec: float = 0.8) -> dict[str, Any]:
    """Pattern 06 (Parallelization): run independent pure-Python post-processors concurrently with fault isolation."""
    if len(tasks) <= 1:
        out: dict[str, Any] = {}
        for k, fn in tasks.items():
            try:
                out[k] = fn()
            except Exception:
                out[k] = None
        return out
    results: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=min(4, len(tasks))) as pool:
        futs = {k: pool.submit(fn) for k, fn in tasks.items()}
        for k, fut in futs.items():
            try:
                results[k] = fut.result(timeout=timeout_sec)
            except (FuturesTimeoutError, Exception):
                results[k] = None
    return results


def _reflect_and_sanitize_pulse(
    summary_md: str,
    cards: list[dict[str, Any]],
    *,
    locked_line: str = "",
) -> tuple[str, list[dict[str, Any]]]:
    """Pattern 07 (Zero-Token Reflection Guard): enforce org-line isolation, strip scheduler jargon, validate A2UI."""
    clean_md = _INTERNAL_JARGON_RE.sub("", str(summary_md or "")).strip()
    clean_cards: list[dict[str, Any]] = []
    for idx, c in enumerate(cards):
        if not isinstance(c, dict):
            continue
        props = dict(c.get("props") or {})
        if locked_line and isinstance(props.get("items"), list):
            props["items"] = [
                it for it in props["items"]
                if not isinstance(it, dict) or not it.get("line") or str(it.get("line")) == locked_line
            ]
        san = a2ui.sanitize_a2ui_surface({**c, "props": props}, idx=idx)
        if san:
            clean_cards.append(san)
    return clean_md, clean_cards


def execute_workspace_pulse(
    db,
    *,
    text: str,
    line: str = "",
    is_master_bot: bool = True,
    store_root: Path | str | None = None,
    policy_short_label: str = "",
) -> dict[str, Any] | None:
    """Execute `<50ms` in-process workspace pulse query, returning `{summary_md, cards, slots, elapsed_ms, ephemeral_pulse}`."""
    t0 = time.perf_counter()
    intent = classify_workspace_pulse_intent(text)
    if not intent["is_pulse"]:
        return None

    slots: list[str] = intent["slots"]
    line_rows = rows(db, "SELECT id, name FROM lines ORDER BY rowid ASC")
    line_names = {str(r["id"]): str(r["name"] or r["id"]) for r in line_rows}

    # Pattern 10 & VEECO-PROD-002: Sub-bots strictly lock to their bound line; Master Vixi aggregates globally unless a line is named
    locked_line = ""
    if not is_master_bot and str(line or "").strip():
        scope_line = str(line).strip()
        locked_line = scope_line
    else:
        mentioned_id, _ = _match_mentioned_line(text, line_rows)
        if mentioned_id:
            scope_line = mentioned_id
        elif re.search(r"(?:当前项目|本工作线|这个项目)", text):
            scope_line = str(line or "").strip()
        else:
            scope_line = ""

    scope_label = line_names.get(scope_line, scope_line) if scope_line else "全部工作线"

    try:
        secretary_prep.sync_matters_from_sources(db, store_root=store_root)
    except Exception:
        pass

    raw_goals = goals_plans.list_enriched_goals(db)
    matters = ss.list_matters(db, line=scope_line, include_archived=False, limit=200)
    cand_rows = rows(
        db,
        "SELECT line, COUNT(*) AS cnt FROM candidates WHERE status='pending' AND (?='' OR line=?) "
        "AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:candidate:' || candidates.id) GROUP BY line",
        (scope_line, scope_line),
    )
    pending_cands_by_line = {str(r["line"]): int(r["cnt"] or 0) for r in cand_rows}

    recent_done_rows: list[dict[str, Any]] = []
    if "deliverables" in slots:
        recent_done_rows = rows(
            db,
            "SELECT t.id, t.line, t.updated, c.title, c.flow FROM tasks t JOIN candidates c ON c.id=t.id "
            "WHERE t.status='done' AND (?='' OR t.line=?) ORDER BY t.updated DESC LIMIT 3",
            (scope_line, scope_line),
        )

    # First compute normalized goals (shared input for today/projects collectors)
    goals_bundle = _collect_goals_bundle(raw_goals, scope_line)
    classified_goals = goals_bundle["all_classified"]

    collector_jobs: dict[str, Callable[[], Any]] = {}
    if "today" in slots or ("goals" in slots and len(slots) == 1 and re.search(r"今天|今日|待办|做什么", text)):
        collector_jobs["today"] = lambda: _collect_today_bundle(matters, classified_goals, line_names)
    if "projects" in slots:
        collector_jobs["projects"] = lambda: _collect_projects_bundle(
            line_rows, classified_goals, matters, pending_cands_by_line, scope_line
        )
    parallel_out = _run_parallel_collectors(collector_jobs)
    today_bundle = parallel_out.get("today")
    projects_bundle = parallel_out.get("projects")

    cards: list[dict[str, Any]] = []
    lead_clauses: list[str] = []

    if intent.get("include_policy_lead") and policy_short_label:
        lead_clauses.append(f"按当前策略「**{policy_short_label}**」过滤后：")

    if "goals" in slots:
        gc = goals_bundle["counts"]
        active_total = gc["risk"] + gc["verify"] + gc["in_progress"] + gc["not_started"]
        if active_total == 0 and gc["done"] == 0:
            lead_clauses.append(f"**{scope_label}** 当前还没有立项的专项（可直接对我说「帮我发起一个 XXX 专项」立项）。")
        else:
            g_segs = []
            if gc["risk"]:
                g_segs.append(f"**{gc['risk']}** 个存在风险/卡点")
            if gc["in_progress"]:
                g_segs.append(f"**{gc['in_progress']}** 个进行中")
            if gc["not_started"]:
                g_segs.append(f"**{gc['not_started']}** 个未开始")
            if gc["verify"]:
                g_segs.append(f"**{gc['verify']}** 个待验收")
            if not g_segs and gc["done"]:
                lead_clauses.append(f"**{scope_label}** 共有 **{gc['done']}** 个专项均已达成，当前无积压未完项专项。")
            else:
                lead_clauses.append(
                    f"**{scope_label}** 当前共 **{active_total}** 个未完项专项（{' · '.join(g_segs)}）"
                    + (f"，另有 {gc['done']} 个已达成。" if gc["done"] else "。")
                )
        escalate_prompt = (
            f"请针对当前存在滞后或阻塞风险的专项，结合各项目里程碑依赖帮我梳理一份深度排雷与赶工拆解方案（范围：{scope_label}）"
            if gc["risk"] > 0
            else ""
        )
        cards.append({
            "type": "a2ui",
            "surface_id": f"goal-pulse:{scope_line or 'all'}",
            "component": "veeco.goal_pulse",
            "props": {
                "scope_line": scope_line,
                "scope_label": scope_label,
                "risk_count": gc["risk"],
                "verify_count": gc["verify"],
                "in_progress_count": gc["in_progress"],
                "not_started_count": gc["not_started"],
                "done_count": gc["done"],
                "escalate_prompt": escalate_prompt,
                "items": goals_bundle["items"],
            },
        })

    if projects_bundle is not None:
        lead_clauses.append(
            f"项目盘点：**{projects_bundle['risk_projects']}** 个项目有风险 · "
            f"**{projects_bundle['active_projects']}** 个进行中 · "
            f"**{projects_bundle['unstarted_projects']}** 个含未开始目标/待确认草案。"
        )
        cards.append({
            "type": "a2ui",
            "surface_id": f"project-radar:{scope_line or 'all'}",
            "component": "veeco.project_radar",
            "props": {
                "scope_line": scope_line,
                "scope_label": scope_label,
                "risk_projects": projects_bundle["risk_projects"],
                "active_projects": projects_bundle["active_projects"],
                "unstarted_projects": projects_bundle["unstarted_projects"],
                "items": projects_bundle["items"],
            },
        })

    if today_bundle is not None:
        rc = today_bundle["raw_counts"]
        bc = today_bundle["blocker_count"]
        vc = today_bundle["verify_count"]
        fc_cnt = today_bundle["focus_count"]
        if bc + vc + fc_cnt == 0:
            lead_clauses.append("今日桌面已清空，暂无阻塞、待验收或待启动事项。")
        else:
            t_segs = []
            if bc:
                t_segs.append(f"**{bc}** 项阻塞/风险需先清障")
            if vc:
                t_segs.append(f"**{vc}** 项待你验收/拍板")
            if fc_cnt:
                t_segs.append(f"**{fc_cnt}** 项待启动或后台推进中")
            lead_clauses.append(f"今日建议按优先级处理：{'，'.join(t_segs)}（运行中任务 {rc['running']} 项）。")
        cards.append({
            "type": "a2ui",
            "surface_id": f"today-agenda:{scope_line or 'all'}",
            "component": "veeco.today_agenda",
            "props": {
                "scope_line": scope_line,
                "scope_label": scope_label,
                "blocker_count": bc,
                "verify_count": vc,
                "focus_count": fc_cnt,
                "running_count": rc["running"],
                "items": today_bundle["items"],
            },
        })

    if "deliverables" in slots:
        if recent_done_rows:
            lead_clauses.append(
                "最近已完成交付："
                + "；".join(f"**{r['title']}**（{line_names.get(str(r['line']), str(r['line']))}）" for r in recent_done_rows[:3])
                + "。"
            )
            for r in recent_done_rows[:2]:
                cards.append({
                    "type": "a2ui",
                    "surface_id": f"deliverable:{r['id']}",
                    "component": "veeco.task_status",
                    "props": {"kind": "deliverable", "id": str(r["id"]), "note": "点击直接阅读交付正文"},
                })
        else:
            lead_clauses.append(f"**{scope_label}** 暂无近期已完成交付记录。")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    summary_md = " ".join(lead_clauses).strip()
    clean_md, clean_cards = _reflect_and_sanitize_pulse(
        summary_md,
        cards,
        locked_line=locked_line,
    )
    return {
        "summary_md": clean_md,
        "cards": clean_cards,
        "slots": slots,
        "scope_line": scope_line,
        "scope_label": scope_label,
        "elapsed_ms": elapsed_ms,
        "ephemeral_pulse": True,
    }


def classify_light_qa_intent(
    text: str,
    *,
    line_rows: list[dict[str, Any]] | None = None,
    has_attachments: bool = False,
    has_ctx_items: bool = False,
    has_focused_card: bool = False,
) -> dict[str, Any]:
    """Classify pure conversational light Q&A (`light_qa`) that should answer directly in Vixi chat
    without project assignment (`/api/line/route-preview`) or background task creation."""
    clean = str(text or "").strip()
    if not clean or has_attachments or has_ctx_items or has_focused_card:
        return {"is_light_qa": False, "veto": "context_or_attachment"}
    if len(clean) < 2 or len(clean) > 220 or clean.startswith("/"):
        return {"is_light_qa": False, "veto": "length_or_slash"}
    if _PROPOSAL_CREATE_VETO_RE.search(clean):
        return {"is_light_qa": False, "veto": "proposal_or_policy"}
    is_pure_text_polish = bool(_PURE_TEXT_POLISH_RE.search(clean) and not _FILE_OR_REPO_TARGET_RE.search(clean))
    if not is_pure_text_polish and _MUTATION_OR_BUILD_VETO_RE.search(clean):
        return {"is_light_qa": False, "veto": "mutation_or_build"}
    if not is_pure_text_polish and _PROJECT_WORK_CUE_RE.search(clean):
        return {"is_light_qa": False, "veto": "project_work_cue"}
    if not is_pure_text_polish and line_rows:
        mentioned_lid, _ = _match_mentioned_line(clean, line_rows)
        if mentioned_lid:
            return {"is_light_qa": False, "veto": f"mentioned_line:{mentioned_lid}"}
    if classify_workspace_pulse_intent(clean)["is_pulse"]:
        return {"is_light_qa": False, "veto": "already_pulse"}
    if not _LIGHT_QA_POSITIVE_RE.search(clean):
        return {"is_light_qa": False, "veto": "no_qa_signal"}
    return {"is_light_qa": True, "veto": ""}


def run_cli_light_qa_turn(
    store,
    *,
    user_text: str,
    history: list[dict[str, Any]] | None = None,
    cli_agent: str = "",
    model_params: dict[str, Any] | None = None,
    cli_runner_fn: Callable[..., Any] | None = None,
    timeout_sec: float = 18.0,
) -> tuple[str, str, str] | None:
    """Execute a fast, zero-tool, lowest-thinking single conversational turn on the bound CLI engine.

    Never binds a project worktree, never spawns `/api/candidate/run`, and never creates task cards.
    Returns `(reply_text, runtime_tag, effective_model)` or `None` if no CLI engine is available.
    """
    from . import line_routing, providers

    clean_q = str(user_text or "").strip()
    if not clean_q:
        return None

    with store.read() as db:
        engine_spec = line_routing._resolve_routing_engine(
            db,
            store.root,
            agent=str(cli_agent or "").strip(),
            model_params=model_params if isinstance(model_params, dict) else None,
        )

    sys_prompt = (
        "你是 Vixi（Veeco 个人 AI 工作台的轻量对话助手）。"
        "请直接用简洁、自然、准确的中文回答用户的轻量问答、概念解释、翻译或文案润色；"
        "无需调用外部工具，不要输出多余寒暄或思考过程标签。"
    )
    hist_lines: list[str] = []
    for m in (history or [])[-4:]:
        role_lbl = "用户" if m.get("role") == "user" else "Vixi"
        c_txt = str(m.get("content") or "").strip()
        if c_txt and m.get("runtime") != "briefing":
            hist_lines.append(f"{role_lbl}：{c_txt[:220]}")
    ctx_block = ("\n".join(hist_lines) + "\n\n") if hist_lines else ""
    full_prompt = f"{sys_prompt}\n\n{ctx_block}用户：{clean_q}\nVixi："

    if cli_runner_fn is not None:
        res = cli_runner_fn(
            prompt=full_prompt,
            user_text=clean_q,
            engine_spec=engine_spec,
            cli_agent=cli_agent,
        )
        if isinstance(res, dict):
            txt = str(res.get("text") or "").strip()
            if txt:
                return (
                    txt,
                    f"cli-light:{res.get('cli_id') or cli_agent or 'cli'}",
                    str(res.get("model") or (engine_spec or {}).get("model") or ""),
                )
        elif isinstance(res, str) and res.strip():
            return res.strip(), f"cli-light:{cli_agent or 'cli'}", str((engine_spec or {}).get("model") or "")
        return None

    stub_reply = (os.getenv("VEECO_LIGHT_QA_STUB_REPLY") or "").strip()
    if stub_reply:
        cid = str((engine_spec or {}).get("cli_id") or cli_agent or "cli").strip()
        mdl = str((engine_spec or {}).get("model") or cid).strip()
        if stub_reply == "__AUTO__":
            if "润色" in clean_q:
                ans = "润色建议：「我们计划于下周二正式发布新版本，届时将同步完整更新说明。」"
            else:
                ans = "MCP（Model Context Protocol）是用于连接 AI 助手与外部数据源及工具的开放标准协议。"
            return ans, f"cli-light:{cid}", mdl
        return stub_reply, f"cli-light:{cid}", mdl

    if str(os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return None
    if not isinstance(engine_spec, dict):
        return None

    if engine_spec.get("kind") == "api" and isinstance(engine_spec.get("provider_cfg"), dict):
        pcfg = engine_spec["provider_cfg"]
        mdl = str(engine_spec.get("model") or pcfg.get("model") or "").strip()
        payload: dict[str, Any] = {
            "model": mdl,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": f"{ctx_block}{clean_q}" if ctx_block else clean_q},
            ],
            "stream": False,
        }
        low_eff = str(engine_spec.get("lowest_effort") or "").strip()
        if low_eff:
            payload["_effort"] = low_eff
        try:
            resp = providers.call_provider_chat(pcfg, payload)
            msg = (resp.get("choices") or [{}])[0].get("message") or {}
            txt = str(msg.get("content") or "").strip()
            if txt:
                return txt, "provider-direct", mdl
        except Exception:
            return None
        return None

    if engine_spec.get("kind") not in ("cli", "custom_cli"):
        return None

    cli_id = str(engine_spec.get("cli_id") or "").strip().lower()
    bin_path = str(engine_spec.get("bin") or engine_spec.get("bin_path") or "").strip()
    model = str(engine_spec.get("model") or "").strip()
    if not bin_path:
        return None

    clean_env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    base_root = Path(store.root) if getattr(store, "root", None) else (Path(tempfile.gettempdir()) / f"veeco-lqa-{os.getuid()}")
    qa_cwd = base_root / ".veeco_router_cwd"
    try:
        qa_cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        qa_cwd = Path(tempfile.gettempdir())
    td = str(qa_cwd)

    if cli_id == "antigravity":
        from . import acp_client
        low_model = line_routing._rebase_cli_low_model(cli_id, model)
        if acp_client.is_agy_acp_enabled():
            try:
                acp_res = acp_client.run_agy_acp_turn(
                    agy_bin=bin_path,
                    tid="",
                    prompt=full_prompt,
                    work_dir=td,
                    full_local=False,
                    env=clean_env,
                    model=model,
                    effort="low",
                    lane="quick",
                    prefer_fast_model=False,
                    no_tools=True,
                    max_wall=timeout_sec,
                )
                txt = str(acp_res.get("text") or "").strip()
                if txt:
                    return txt, "cli-light:antigravity", str(acp_res.get("model") or low_model or model or "antigravity")
            except Exception:
                pass
        cmd = [bin_path, "--sandbox", "--disable-slash-commands", "--effort", "low", "--print-timeout", f"{int(max(5, timeout_sec))}s"]
        if low_model:
            cmd.extend(["--model", low_model])
        cmd.extend(["-p", full_prompt])
        try:
            proc = subprocess.run(cmd, cwd=td, env=clean_env, capture_output=True, text=True, timeout=timeout_sec, check=False)
            if proc.returncode == 0 and (proc.stdout or "").strip():
                return proc.stdout.strip(), "cli-light:antigravity", (low_model or model or "antigravity")
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    if cli_id == "codex":
        from . import codex_client
        src_home = (os.getenv("CODEX_HOME") or "").strip() or str(Path.home() / ".codex")
        iso_home = codex_client.prepare_persistent_codex_home(
            base_root,
            src_codex_home=src_home,
            store_root="",
            line="router",
            exec_mode="sandbox",
            explicit_model=model,
            full_local=False,
            include_mcp=False,
            disable_tools=True,
            work_dir=td,
        )
        if codex_client.is_enabled() and codex_client.supports_app_server(bin_path):
            try:
                c_res = codex_client.run_codex_app_server_turn(
                    codex_bin=bin_path,
                    tid="",
                    prompt=full_prompt,
                    work_dir=td,
                    full_local=False,
                    env={**clean_env, "CODEX_HOME": iso_home},
                    codex_home=iso_home,
                    model=model,
                    effort="low",
                    prefer_quick=True,
                    max_wall=timeout_sec,
                )
                txt = str(c_res.get("text") or "").strip()
                if txt:
                    return txt, "cli-light:codex", str(c_res.get("model") or model or "codex")
            except Exception:
                pass
        with tempfile.TemporaryDirectory(prefix="veeco-lqa-cdx-", ignore_cleanup_errors=True) as out_td:
            out_file = Path(out_td) / "qa_out.txt"
            cmd = [
                bin_path, "exec",
                "--ignore-user-config", "--ignore-rules", "--ephemeral",
                "--skip-git-repo-check", "--sandbox", "read-only",
                "--disable", "shell_tool", "-c", 'model_reasoning_effort="low"',
            ]
            if model:
                cmd.extend(["-m", model])
            cmd.extend(["-o", str(out_file), "-"])
            try:
                proc = subprocess.run(
                    cmd, input=full_prompt, cwd=td, env={**clean_env, "CODEX_HOME": iso_home},
                    capture_output=True, text=True, timeout=timeout_sec, check=False,
                )
                raw_out = out_file.read_text(encoding="utf-8", errors="ignore").strip() if out_file.is_file() else (proc.stdout or "").strip()
                if proc.returncode == 0 and raw_out:
                    return raw_out, "cli-light:codex", (model or "codex")
            except (OSError, subprocess.SubprocessError):
                pass
        return None

    if cli_id == "claude":
        cmd = [
            bin_path, "-p", "--output-format", "text",
            "--tools", "", "--no-session-persistence", "--disable-slash-commands",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--effort", "low", "--system-prompt", sys_prompt,
        ]
        if model:
            cmd.extend(["--model", model])
        try:
            proc = subprocess.run(
                cmd, input=f"{ctx_block}{clean_q}" if ctx_block else clean_q,
                cwd=td, env=clean_env, capture_output=True, text=True, timeout=timeout_sec, check=False,
            )
            if proc.returncode == 0 and (proc.stdout or "").strip():
                return proc.stdout.strip(), "cli-light:claude", (model or "claude")
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    cmd = [bin_path, "-p", full_prompt]
    if cli_id == "gemini" and model:
        cmd.extend(["-m", model])
    try:
        proc = subprocess.run(cmd, cwd=td, env=clean_env, capture_output=True, text=True, timeout=timeout_sec, check=False)
        if proc.returncode == 0 and (proc.stdout or "").strip():
            return proc.stdout.strip(), f"cli-light:{cli_id or 'custom'}", (model or cli_id or "cli")
    except (OSError, subprocess.SubprocessError):
        pass
    return None
