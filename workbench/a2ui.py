"""Unified AG-UI interleaved message blocks & A2UI 1.0 declarative component catalog.

Separates *what* an agent emits (commentary text, grouped tool invocations,
reasoning summaries, artifact previews, and declarative A2UI cards) from *how*
Veeco surfaces render them under strict CSP.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

# Pre-approved A2UI 1.0 component catalog owned by Veeco frontend.
A2UI_CATALOG: frozenset[str] = frozenset({
    "veeco.proposal",
    "veeco.task_candidate",
    "veeco.task_status",
    "veeco.engine_status",
    "veeco.plan_confirm",
    "veeco.question_prompt",
    "veeco.artifact_preview",
    "veeco.metric_grid",
    "veeco.callout",
    "veeco.decision_matrix",
    "veeco.goal_pulse",
    "veeco.today_agenda",
    "veeco.project_radar",
})

_LEGACY_CARD_TO_COMPONENT: dict[str, str] = {
    "knowledge_proposal": "veeco.proposal",
    "goal_proposal": "veeco.proposal",
    "schedule_proposal": "veeco.proposal",
    "mcp_tool_proposal": "veeco.proposal",
    "candidate": "veeco.task_candidate",
    "task": "veeco.task_status",
    "bot_task": "veeco.task_status",
    "exception": "veeco.task_status",
    "deliverable": "veeco.task_status",
    "engine_status": "veeco.engine_status",
}

_A2UI_FENCE_RE = re.compile(
    r"```(?:a2ui|a2ui-json)\s*\n([\s\S]*?)\n```",
    re.IGNORECASE,
)

_WORKBENCH_MCP_LABELS: dict[str, tuple[str, str]] = {
    "get_workspace_overview": ("核对", "工作台全局进展"),
    "list_tasks": ("核对", "当前任务队列"),
    "get_task_detail": ("查看", "任务详情与上下文"),
    "list_candidates": ("查看", "待确认事项"),
    "list_knowledge_sources": ("检索", "已挂载知识源"),
    "search_knowledge": ("检索", "项目知识库"),
    "read_knowledge_source": ("阅读", "知识库文档"),
    "draft_candidate_task": ("起草", "待确认任务提案"),
    "draft_knowledge_proposal": ("起草", "知识源接入提案"),
    "draft_goal_proposal": ("起草", "专项立项提案"),
    "draft_schedule_proposal": ("起草", "定时任务提案"),
    "list_schedules": ("查看", "定时任务计划"),
    "get_engine_status": ("检查", "本机 Agent 引擎状态"),
    "list_goals": ("核对", "专项进展与风险状态"),
    "get_today_focus": ("核对", "今日行动与优先级"),
}


def _short_target_path(raw_path: str) -> str:
    p = str(raw_path or "").strip().strip("'\"")
    if not p:
        return ""
    parts = [seg for seg in p.replace("\\", "/").split("/") if seg and seg != "."]
    if not parts:
        return p[:48]
    if len(parts) == 1:
        return parts[0][:56]
    return f"{parts[-2]}/{parts[-1]}"[:64]


def _extract_skill_display_name(raw_text: str) -> str:
    s = str(raw_text or "").replace("\\", "/")
    m = re.search(r"(?:^|[/\"'\s])([A-Za-z0-9._-]+)/(?:SKILL\.md)\b", s, re.I)
    if not m:
        return ""
    slug = m.group(1).strip()
    if not slug or slug in (".", "..", "skills"):
        return ""
    if re.fullmatch(r"[a-z]+", slug):
        return slug[0].upper() + slug[1:]
    return slug


_ORCHESTRATION_TOOL_LABELS: dict[str, tuple[str, str]] = {
    "define_subagent": ("定义", "协作子 Agent"),
    "invoke_subagent": ("启动", "子 Agent"),
    "spawn_agent": ("启动", "子 Agent"),
    "send_message": ("发送", "子 Agent 协作消息"),
    "send_input": ("发送", "子 Agent 协作消息"),
    "followup_task": ("派发", "子 Agent 后续任务"),
    "manage_subagents": ("核对", "子 Agent 状态"),
    "close_agent": ("回收", "子 Agent 实例"),
    "update_steps": ("更新", "执行清单"),
    "update_focus": ("更新", "当前执行焦点"),
    "update_plan": ("更新", "执行清单"),
    "todowrite": ("更新", "执行清单"),
}


def humanize_tool_item(tool: dict[str, Any]) -> dict[str, Any]:
    """Normalize a raw tool call dict into semantic category, verb, and human target."""
    raw_name = str(tool.get("name") or "").strip()
    raw_label = str(tool.get("label") or "").strip()
    raw_kind = str(tool.get("kind") or "").strip().lower()
    raw_path = str(tool.get("path") or "").strip()
    raw_cmd = str(tool.get("cmd") or "").strip()
    status = str(tool.get("status") or "ok").strip().lower()
    if status not in ("running", "error", "ok"):
        status = "ok"

    base_name = raw_name
    if "__" in base_name:
        base_name = base_name.split("__")[-1]
    base_name = re.sub(r"^run\s+", "", base_name, flags=re.I).strip()
    low_name = base_name.lower()

    # 0. Orchestration / subagent / checklist tools (Antigravity, Claude Code, Codex)
    if low_name in _ORCHESTRATION_TOOL_LABELS:
        verb, tgt = _ORCHESTRATION_TOOL_LABELS[low_name]
        sub_role = str(tool.get("subagent_role") or tool.get("subagent_type") or "").strip()
        if low_name in ("invoke_subagent", "spawn_agent") and sub_role:
            tgt = f"子 Agent · {sub_role[:40]}"
        return {"category": "organize", "verb": verb, "target": tgt, "status": status}

    # 1. Known Veeco workbench MCP tools
    if low_name in _WORKBENCH_MCP_LABELS:
        verb, tgt = _WORKBENCH_MCP_LABELS[low_name]
        summary_hint = str(tool.get("summary") or "").strip()
        return {
            "category": "research" if verb in ("检索", "阅读", "核对", "查看", "检查") else "action",
            "verb": verb,
            "target": summary_hint[:64] if (summary_hint and summary_hint != "完成") else tgt,
            "status": status,
        }

    # 2. Strip boilerplate prefixes from existing labels
    clean_lbl = re.sub(r"^(?:正在执行|已完成|调用工具|执行命令|运行命令)[:：\s]*", "", raw_label).strip()

    # 3. Search / web / research tools
    if (
        raw_kind in ("search", "fetch", "web")
        or any(k in low_name for k in ("search", "web", "fetch", "grep", "glob", "find", "research"))
        or re.match(r"^(?:搜索|检索|查询|调研|抓取)\b", clean_lbl)
    ):
        tgt = re.sub(r"^(?:搜索|检索|查询|调研|抓取)\s*", "", clean_lbl).strip()
        if not tgt or tgt.lower() == low_name:
            tgt = _short_target_path(raw_path) or "相关资料与代码"
        return {"category": "research", "verb": "调研" if "web" in low_name or "search" in low_name else "检索", "target": tgt[:68], "status": status}

    # 4. File read / inspect (with dedicated Skill SKILL.md recognition)
    if (
        raw_kind in ("read", "view")
        or low_name in ("read", "read_file", "view_file", "cat", "head", "tail", "ls", "list_dir")
        or re.match(r"^(?:查看|读取|浏览|阅读)\b", clean_lbl)
    ):
        skill_name = _extract_skill_display_name(raw_path or clean_lbl)
        if skill_name:
            return {"category": "skill", "verb": "阅读", "target": f"{skill_name} 技能", "status": status}
        tgt = _short_target_path(raw_path) or re.sub(r"^(?:查看|读取|浏览|阅读)\s*", "", clean_lbl).strip()
        if not tgt or tgt.lower() == low_name:
            tgt = "项目文件"
        return {"category": "read", "verb": "查看", "target": tgt[:68], "status": status}

    # 5. File edit / write / patch
    if (
        raw_kind in ("edit", "write", "patch", "delete")
        or low_name in ("edit", "edit_file", "write", "write_file", "apply_patch", "multiedit", "notebookedit")
        or re.match(r"^(?:修改|编辑|写入|更新|创建)\b", clean_lbl)
    ):
        tgt = _short_target_path(raw_path) or re.sub(r"^(?:修改|编辑|写入|更新|创建)\s*", "", clean_lbl).strip()
        if not tgt or tgt.lower() == low_name:
            tgt = "代码与配置文件"
        return {"category": "edit", "verb": "更新", "target": tgt[:68], "status": status}

    # 6. Terminal / shell command
    if (
        raw_kind in ("execute", "command", "bash", "shell", "terminal")
        or low_name in ("bash", "run_command", "exec", "shell", "exec_command")
        or bool(raw_cmd)
    ):
        cmd_src = raw_cmd or clean_lbl
        if re.search(r"\b(?:pytest|unittest|node\s+--test|npm\s+test|ui_smoke|flow_review)\b", cmd_src):
            return {"category": "command", "verb": "运行", "target": "自动化测试验证", "status": status}
        if re.search(r"\b(?:py_compile|node\s+--check|tsc|eslint|ruff|flake8)\b", cmd_src):
            return {"category": "command", "verb": "检查", "target": "代码语法与静态规则", "status": status}
        if re.search(r"\b(?:rg|grep|find|fd)\b", cmd_src):
            return {"category": "research", "verb": "检索", "target": "仓库代码引用", "status": status}
        if re.search(r"\bgit\s+(?:status|diff|log|show)\b", cmd_src):
            return {"category": "read", "verb": "核对", "target": "Git 变更状态", "status": status}
        if not re.search(r"[|>;]|&&", cmd_src) and re.match(r"^\s*(?:cat|head|tail|sed\s+-n)\b", cmd_src):
            skill_name = _extract_skill_display_name(cmd_src)
            if skill_name:
                return {"category": "skill", "verb": "阅读", "target": f"{skill_name} 技能", "status": status}
            tail_args = re.sub(r"^\s*(?:cat|head|tail|sed\s+-n)\b", "", cmd_src).strip()
            tokens = [
                tok.strip("'\"")
                for tok in tail_args.split()
                if not tok.startswith("-") and not re.fullmatch(r"['\"]?\d+(?:,\d+)?[pP]['\"]?", tok)
            ]
            read_tgt = _short_target_path(tokens[-1]) if tokens else ""
            if read_tgt:
                return {"category": "read", "verb": "查看", "target": read_tgt[:68], "status": status}
        short_cmd = " ".join(cmd_src.split())[:52]
        return {"category": "command", "verb": "执行", "target": short_cmd or "终端命令", "status": status}

    # 7. Browser / Cua computer-use
    if any(k in low_name for k in ("browser", "cua", "navigate", "screenshot", "snapshot", "click")):
        tgt = clean_lbl if (clean_lbl and clean_lbl.lower() != low_name) else "页面与界面状态"
        return {"category": "browser", "verb": "操作", "target": tgt[:68], "status": status}

    # Fallback clean label
    if clean_lbl and clean_lbl.lower() != low_name and not clean_lbl.startswith("mcp__"):
        return {"category": "action", "verb": "", "target": clean_lbl[:72], "status": status}
    pretty_name = base_name.replace("_", " ").strip() or "工作台工具"
    return {"category": "action", "verb": "调用", "target": pretty_name[:56], "status": status}


def summarize_tool_group(tools: list[dict[str, Any]]) -> dict[str, str]:
    """Produce a single Codex-style human summary phrase + icon kind for a group of consecutive tools."""
    if not tools:
        return {"summary": "", "status": "ok", "icon": "tool"}

    parsed = [humanize_tool_item(t) for t in tools if isinstance(t, dict)]
    if not parsed:
        return {"summary": "", "status": "ok", "icon": "tool"}

    running_item = next((p for p in reversed(parsed) if p["status"] == "running"), None)
    has_error = any(p["status"] == "error" for p in parsed)
    status = "running" if running_item else ("error" if has_error else "ok")

    cats = {p["category"] for p in parsed}
    if cats == {"skill"}:
        icon = "book"
    elif "command" in cats and len(cats) == 1:
        icon = "terminal"
    elif "edit" in cats:
        icon = "edit"
    elif "browser" in cats:
        icon = "browser"
    elif cats <= {"research", "read", "skill"}:
        icon = "search"
    else:
        icon = "tool"

    if running_item:
        v = running_item["verb"]
        t = running_item["target"]
        phrase = f"正在{v} {t}".strip() if v else (t if t.startswith("正在") else f"正在处理 {t}")
        run_ico = "book" if running_item["category"] == "skill" else ("terminal" if running_item["category"] == "command" else icon)
        return {"summary": phrase[:88], "status": status, "icon": run_ico}

    prefix = "执行异常：" if status == "error" else "已"
    if len(parsed) == 1:
        p0 = parsed[0]
        if status == "error":
            body = f"{p0['verb']} {p0['target']}".strip()
            return {"summary": f"{prefix}{body}"[:88], "status": status, "icon": icon}
        if p0["verb"]:
            return {"summary": f"已{p0['verb']} {p0['target']}"[:88], "status": status, "icon": icon}
        txt = p0["target"]
        return {"summary": (txt if txt.startswith("已") else f"已完成 {txt}")[:88], "status": status, "icon": icon}

    # Multi-tool group semantic compression
    unique_targets: list[str] = []
    for p in parsed:
        t = p["target"]
        if t and t not in unique_targets:
            unique_targets.append(t)

    if cats == {"skill"}:
        lead = unique_targets[0] if unique_targets else "技能说明"
        extra = f" 等 {len(unique_targets)} 项技能" if len(unique_targets) > 1 else ""
        return {"summary": f"已阅读 {lead}{extra}"[:88], "status": status, "icon": "book"}

    if cats <= {"research", "read", "skill"}:
        research_targets = [p["target"] for p in parsed if p["category"] == "research" and p["target"] not in ("相关资料与代码", "仓库代码引用")]
        if research_targets:
            lead = research_targets[0]
            extra = f" 等 {len(parsed)} 项内容" if len(unique_targets) > 1 else ""
            return {"summary": f"已调研 {lead}{extra}"[:88], "status": status, "icon": "search"}
        lead = unique_targets[0] if unique_targets else "项目上下文"
        extra = f" 等 {len(unique_targets)} 处文件与资料" if len(unique_targets) > 1 else ""
        return {"summary": f"已查看 {lead}{extra}"[:88], "status": status, "icon": "search"}

    if "edit" in cats:
        edit_targets = []
        for p in parsed:
            if p["category"] == "edit" and p["target"] not in edit_targets:
                edit_targets.append(p["target"])
        lead = edit_targets[0] if edit_targets else (unique_targets[0] if unique_targets else "代码文件")
        extra = f" 等 {len(edit_targets)} 个文件" if len(edit_targets) > 1 else ""
        tail = " 并运行验证" if "command" in cats else ""
        return {"summary": f"已更新 {lead}{extra}{tail}"[:88], "status": status, "icon": "edit"}

    lead_p = parsed[0]
    if lead_p["verb"]:
        return {"summary": f"已{lead_p['verb']} {lead_p['target']} 等 {len(parsed)} 步操作"[:88], "status": status, "icon": icon}
    return {"summary": f"已完成 {lead_p['target']} 等 {len(parsed)} 步操作"[:88], "status": status, "icon": icon}


def sanitize_a2ui_surface(raw: Any, *, idx: int = 0) -> dict[str, Any] | None:
    """Validate an agent-emitted A2UI JSON object against `A2UI_CATALOG` (zero raw HTML)."""
    if not isinstance(raw, dict):
        return None
    comp = str(raw.get("component") or raw.get("type") or "").strip()
    if comp and not comp.startswith("veeco.") and f"veeco.{comp}" in A2UI_CATALOG:
        comp = f"veeco.{comp}"
    if comp not in A2UI_CATALOG:
        return None
    raw_props = raw.get("props") if isinstance(raw.get("props"), dict) else {
        k: v for k, v in raw.items() if k not in ("component", "type", "surface_id", "id")
    }
    clean_props: dict[str, Any] = {}
    for k, v in list(raw_props.items())[:24]:
        key = str(k)[:48]
        if isinstance(v, (str, int, float, bool)) or v is None:
            clean_props[key] = v[:1200] if isinstance(v, str) else v
        elif isinstance(v, list):
            clean_list = []
            for item in v[:20]:
                if isinstance(item, (str, int, float, bool)):
                    clean_list.append(item[:400] if isinstance(item, str) else item)
                elif isinstance(item, dict):
                    clean_list.append({
                        str(ik)[:40]: (iv[:400] if isinstance(iv, str) else iv)
                        for ik, iv in list(item.items())[:16]
                        if isinstance(iv, (str, int, float, bool)) or iv is None
                    })
            clean_props[key] = clean_list
    return {
        "type": "a2ui",
        "surface_id": str(raw.get("surface_id") or raw.get("id") or f"a2ui-{idx}")[:64],
        "component": comp,
        "props": clean_props,
    }


def normalize_cards_to_a2ui(cards: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Map legacy `cards[]` items onto `A2UI_CATALOG` blocks."""
    out: list[dict[str, Any]] = []
    for idx, c in enumerate(cards or []):
        if not isinstance(c, dict):
            continue
        if c.get("type") == "a2ui" and c.get("component") in A2UI_CATALOG:
            san = sanitize_a2ui_surface(c, idx=idx)
            if san:
                out.append(san)
            continue
        kind = str(c.get("kind") or "").strip()
        comp = _LEGACY_CARD_TO_COMPONENT.get(kind)
        if not comp:
            continue
        cid = str(c.get("id") or "").strip()
        out.append({
            "type": "a2ui",
            "surface_id": f"{kind}:{cid or idx}"[:64],
            "component": comp,
            "props": {
                "kind": kind,
                "id": cid,
                "note": str(c.get("note") or "")[:240],
            },
        })
    return out


def extract_a2ui_blocks_from_text(text: str) -> list[dict[str, Any]]:
    """Split markdown text containing optional ```a2ui JSON fences into ordered `text` + `a2ui` blocks."""
    src = str(text or "")
    if not src.strip():
        return []
    if "```a2ui" not in src.lower():
        return [{"type": "text", "text": src, "role": "final"}]

    blocks: list[dict[str, Any]] = []
    last_end = 0
    surface_idx = 0
    for m in _A2UI_FENCE_RE.finditer(src):
        before = src[last_end:m.start()].strip()
        if before:
            blocks.append({"type": "text", "text": before, "role": "commentary"})
        raw_json = m.group(1).strip()
        parsed_any = None
        try:
            parsed_any = json.loads(raw_json)
        except json.JSONDecodeError:
            parsed_any = None
        items = parsed_any if isinstance(parsed_any, list) else ([parsed_any] if parsed_any is not None else [])
        valid_surfaces = []
        for item in items:
            san = sanitize_a2ui_surface(item, idx=surface_idx)
            if san:
                surface_idx += 1
                valid_surfaces.append(san)
        if valid_surfaces:
            blocks.extend(valid_surfaces)
        else:
            # Keep raw block as normal text if JSON wasn't a valid A2UI catalog surface
            blocks.append({"type": "text", "text": m.group(0), "role": "final"})
        last_end = m.end()

    tail = src[last_end:].strip()
    if tail:
        blocks.append({"type": "text", "text": tail, "role": "final"})
    elif blocks and blocks[-1]["type"] == "text":
        blocks[-1]["role"] = "final"
    return blocks


def finalize_stream_blocks(
    raw_blocks: list[dict[str, Any]] | None,
    *,
    final_body: str = "",
    force_done: bool = False,
) -> list[dict[str, Any]]:
    """Clean, deduplicate, and finalize interleaved stream blocks for snapshot or DB persistence."""
    staged: list[dict[str, Any]] = []
    for blk in raw_blocks or []:
        if not isinstance(blk, dict):
            continue
        btype = str(blk.get("type") or "")
        if btype == "text":
            txt = str(blk.get("text") or "")
            if not txt.strip():
                continue
            staged.append({"type": "text", "text": txt, "role": str(blk.get("role") or "final")})
        elif btype == "tool_group":
            raw_tools = [dict(t) for t in (blk.get("tools") or []) if isinstance(t, dict)]
            if not raw_tools:
                continue
            if force_done:
                for t in raw_tools:
                    if t.get("status") == "running":
                        t["status"] = "ok"
            meta = summarize_tool_group(raw_tools)
            compact_tools = []
            for t in raw_tools[-24:]:
                ct: dict[str, Any] = {
                    "name": str(t.get("name") or "")[:64],
                    "label": str(t.get("label") or "")[:160],
                    "status": str(t.get("status") or "ok")[:16],
                }
                for k in ("call_id", "kind", "path", "range", "cmd", "cwd", "subagent_id", "subagent_role", "subagent_type"):
                    if t.get(k):
                        ct[k] = str(t[k])[:240]
                if t.get("output") and not force_done:
                    ct["output"] = str(t["output"])[:1200]
                elif t.get("output") and force_done:
                    ct["output"] = str(t["output"])[:600]
                for k in ("added", "removed"):
                    if isinstance(t.get(k), int) and t[k] > 0:
                        ct[k] = t[k]
                compact_tools.append(ct)
            staged.append({
                "type": "tool_group",
                "summary": meta["summary"],
                "status": meta["status"],
                "icon": meta["icon"],
                "count": len(raw_tools),
                "tools": compact_tools,
            })
        elif btype == "thinking":
            th_txt = str(blk.get("text") or "").strip()
            if th_txt:
                staged.append({
                    "type": "thinking",
                    "summary": str(blk.get("summary") or "思考过程")[:80],
                    "text": th_txt[:4000] if force_done else th_txt[:12000],
                })
        elif btype == "a2ui":
            san = sanitize_a2ui_surface(blk)
            if san:
                staged.append(san)

    # Expand ```a2ui fences on staged text blocks
    out: list[dict[str, Any]] = []
    for blk in staged:
        if force_done and blk.get("type") == "text":
            orig_role = str(blk.get("role") or "final")
            expanded = extract_a2ui_blocks_from_text(blk["text"])
            for eb in expanded:
                if eb["type"] == "text" and orig_role == "commentary":
                    eb["role"] = "commentary"
                out.append(eb)
        else:
            out.append(blk)

    def _blk_sig(b: dict[str, Any]) -> tuple[str, str, str]:
        return (
            str(b.get("type") or ""),
            str(b.get("text") or "").strip(),
            str(b.get("component") or ""),
        )

    # Idempotently reconcile final_body suffix against `out`
    clean_final = str(final_body or "").strip()
    if force_done and clean_final:
        final_blocks = extract_a2ui_blocks_from_text(clean_final)
        n_fin = len(final_blocks)
        if n_fin > 0:
            fin_sigs = [_blk_sig(fb) for fb in final_blocks]
            if len(out) >= n_fin and [_blk_sig(b) for b in out[-n_fin:]] == fin_sigs:
                pass  # Already exact suffix — idempotent no-op
            elif not any(b.get("type") == "text" for b in out):
                out.extend(final_blocks)
            elif out and out[-1].get("type") == "text":
                out[-1:] = final_blocks
            else:
                for b in out:
                    if b.get("type") == "text":
                        b["role"] = "commentary"
                out.extend(final_blocks)

    # Mark any text block immediately preceding a tool_group as commentary;
    # only mark the trailing text block as 'final' when no tool_group follows it.
    for i in range(len(out) - 1):
        if out[i].get("type") == "text" and out[i + 1].get("type") == "tool_group":
            out[i]["role"] = "commentary"
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("type") == "tool_group":
            break
        if out[i].get("type") == "text":
            if force_done or out[i].get("role") != "commentary":
                out[i]["role"] = "final"
            break
    return out


def build_agent_message_blocks(
    content: str,
    tools: list[dict[str, Any]] | None = None,
    cards: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Construct ordered AG-UI + A2UI `blocks[]` for an `agent_core` assistant message."""
    blocks: list[dict[str, Any]] = []
    clean_tools = [
        {
            "name": str(t.get("name") or ""),
            "label": str(t.get("summary") or t.get("label") or t.get("name") or ""),
            "summary": str(t.get("summary") or ""),
            "status": "error" if t.get("error") else "ok",
        }
        for t in (tools or [])
        if isinstance(t, dict) and (t.get("name") or t.get("summary") or t.get("label"))
    ]
    if clean_tools:
        meta = summarize_tool_group(clean_tools)
        blocks.append({
            "type": "tool_group",
            "summary": meta["summary"],
            "status": meta["status"],
            "icon": meta["icon"],
            "count": len(clean_tools),
            "tools": clean_tools,
        })
    blocks.extend(extract_a2ui_blocks_from_text(content))
    blocks.extend(normalize_cards_to_a2ui(cards))
    return blocks
