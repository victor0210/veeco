"""Goals 2.0 (autonomous milestone loop + AI proposal) and Plan Mode confirmation engine."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from . import collab, line_context, providers, schedules
from .deepseek_bridge import call_deepseek_chat
from .store import Problem, confirm, create_candidate, event, field, now, one, pack, rows, uid

PLAN_CONFIRM_PHASE = "制定方案"
GOAL_STATUSES = ("active", "paused", "blocked", "review", "done", "archived")
GOAL_AUTONOMIES = ("auto", "checkpoint")
PLAN_STATUSES = ("planning", "awaiting_confirm", "approved", "executing", "revising", "cancelled")
PLAN_AUTONOMIES = ("auto", "step_confirm")

SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_specs(
 goal TEXT PRIMARY KEY REFERENCES goals(id) ON DELETE CASCADE,
 status TEXT NOT NULL DEFAULT 'active',
 autonomy TEXT NOT NULL DEFAULT 'auto',
 criteria_json TEXT NOT NULL DEFAULT '[]',
 boundaries_json TEXT NOT NULL DEFAULT '[]',
 questions_json TEXT NOT NULL DEFAULT '[]',
 milestones_json TEXT NOT NULL DEFAULT '[]',
 current_milestone INTEGER NOT NULL DEFAULT 0,
 schedule_id TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 1,
 summary TEXT NOT NULL DEFAULT '',
 created INTEGER NOT NULL DEFAULT 0,
 updated INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS task_plans(
 task TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
 status TEXT NOT NULL DEFAULT 'planning',
 summary TEXT NOT NULL DEFAULT '',
 criteria_json TEXT NOT NULL DEFAULT '[]',
 questions_json TEXT NOT NULL DEFAULT '[]',
 steps_json TEXT NOT NULL DEFAULT '[]',
 autonomy TEXT NOT NULL DEFAULT 'auto',
 user_note TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 1,
 raw_plan TEXT NOT NULL DEFAULT '',
 updated INTEGER NOT NULL DEFAULT 0
);
"""


def _safe_json_loads(raw, default):
    if raw is None or raw == "":
        return default
    if isinstance(raw, (list, dict)):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, type(default)) else default
    except (ValueError, TypeError):
        return default


def _extract_json_block(text: str) -> dict | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    candidates = [*fenced, raw]
    first_brace = raw.find("{")
    last_brace = raw.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(raw[first_brace : last_brace + 1])
    for cand in candidates:
        s = cand.strip()
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
        except (ValueError, TypeError):
            continue
    return None


_GENERIC_PLAN_CRITERIA = {
    "完整回应交办内容，注明依据和待验证事项",
    "附真实构建验证与改动说明",
    "给出关键发现、可核验依据与明确结论",
    "产出完整且可独立核验的交付结果与依据说明",
}

_MODEL_MARKUP_BLOCK_RE = re.compile(
    r"<(?:\s*[|｜]+\s*DSML\s*[|｜]+\s*(?:function_calls|calls|invoke|parameter)[^>]*"
    r"|(?:antml:)?(?:function_calls|tool_call|invoke|thinking|thought)\b[^>]*)>"
    r"[\s\S]*?(?:</(?:\s*[|｜]+\s*DSML\s*[|｜]+\s*(?:function_calls|calls|invoke|parameter)[^>]*"
    r"|(?:antml:)?(?:function_calls|tool_call|invoke|thinking|thought)\b[^>]*)>|$)",
    re.IGNORECASE,
)
_MODEL_MARKUP_TAG_RE = re.compile(
    r"</?(?:\s*[|｜]+\s*DSML\s*[|｜]+[^>]*|(?:antml:)?(?:function_calls|tool_call|invoke|parameter|thinking|thought)\b[^>]*)>",
    re.IGNORECASE,
)


def _strip_model_markup(raw: str) -> str:
    """Strip leaked tool-call / DSML / thinking XML markup from raw model outputs."""
    text = str(raw or "")
    if not text:
        return ""
    cleaned = _MODEL_MARKUP_BLOCK_RE.sub("\n", text)
    cleaned = _MODEL_MARKUP_TAG_RE.sub("", cleaned)
    # Remove orphan tag-only lines like `< | DSML | calls >`
    out_lines = []
    for ln in cleaned.splitlines():
        s = ln.strip()
        if not s:
            out_lines.append("")
            continue
        if re.fullmatch(r"<\s*[/!]?[\s|｜A-Za-z0-9_:-]{1,64}\s*/?>", s) and re.search(r"dsml|call|tool|invoke|think", s, re.I):
            continue
        out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _clean_prompt_headline(body: str, fallback_title: str = "") -> str:
    """Extract a clean headline from the latest user prompt body, falling back to title."""
    raw = str(body or "").strip()
    if raw:
        for ln in raw.splitlines():
            s = ln.strip()
            if not s or s.startswith("---") or s.startswith("【工作台") or s.startswith("[system"):
                continue
            s = re.sub(r"^#+\s*", "", s).strip()
            if s:
                return s[:60]
    return str(fallback_title or "").strip()[:60]


def _normalize_criteria_list(raw_items, fallback_text: str = "", *, allow_empty: bool = False) -> list[dict]:
    items = []
    if isinstance(raw_items, str):
        raw_items = [ln.strip(" -•*\t") for ln in raw_items.splitlines() if ln.strip()]
    if isinstance(raw_items, list):
        for idx, item in enumerate(raw_items):
            if isinstance(item, str):
                txt = _strip_model_markup(item).strip()
                if txt and (not allow_empty or txt not in _GENERIC_PLAN_CRITERIA):
                    items.append({"id": f"c{idx + 1}", "text": txt[:240], "checked": True, "evidence": ""})
            elif isinstance(item, dict):
                txt = _strip_model_markup(str(item.get("text") or item.get("title") or "")).strip()
                if txt and (not allow_empty or txt not in _GENERIC_PLAN_CRITERIA):
                    items.append({
                        "id": str(item.get("id") or f"c{idx + 1}")[:32],
                        "text": txt[:240],
                        "checked": bool(item.get("checked", True)),
                        "evidence": str(item.get("evidence") or "")[:300],
                    })
    if not items and fallback_text.strip():
        for idx, ln in enumerate(fallback_text.splitlines()):
            s = ln.strip(" -•*\t")
            if s and (not allow_empty or s not in _GENERIC_PLAN_CRITERIA):
                items.append({"id": f"c{idx + 1}", "text": s[:240], "checked": True, "evidence": ""})
    if not items and not allow_empty:
        items.append({"id": "c1", "text": "产出完整且可独立核验的交付结果与依据说明", "checked": True, "evidence": ""})
    return items[:8]


def _normalize_boundaries_list(raw_items) -> list[str]:
    out = []
    if isinstance(raw_items, str):
        raw_items = [ln.strip(" -•*\t") for ln in raw_items.splitlines() if ln.strip()]
    if isinstance(raw_items, list):
        for item in raw_items:
            txt = str(item if not isinstance(item, dict) else (item.get("text") or "")).strip()
            if txt and txt not in out:
                out.append(txt[:200])
    if not out:
        out = [
            "不擅自对外发送消息、发布内容或修改外部生产账号配置",
            "遇到登录/验证码、凭据缺失、高风险删除或范围分歧时暂停交由你拍板",
        ]
    return out[:6]


def _normalize_questions_list(raw_items) -> list[dict]:
    out = []
    if not isinstance(raw_items, list):
        return out
    for idx, q in enumerate(raw_items):
        if not isinstance(q, dict):
            continue
        q_text = str(q.get("question") or q.get("title") or "").strip()
        if not q_text:
            continue
        raw_opts = q.get("options") if isinstance(q.get("options"), list) else []
        opts = []
        rec_label = ""
        for o in raw_opts[:4]:
            if isinstance(o, str):
                lbl = o.strip()
                rec = False
            elif isinstance(o, dict):
                lbl = str(o.get("label") or o.get("text") or "").strip()
                rec = bool(o.get("recommended"))
            else:
                continue
            if not lbl:
                continue
            if rec and not rec_label:
                rec_label = lbl[:120]
            opts.append({"label": lbl[:120], "recommended": rec})
        if len(opts) < 2:
            continue
        if not rec_label:
            opts[0]["recommended"] = True
            rec_label = opts[0]["label"]
        answer = str(q.get("answer") or rec_label).strip()[:120]
        custom = str(q.get("custom") or "").strip()[:240]
        out.append({
            "id": str(q.get("id") or f"q{idx + 1}")[:32],
            "question": q_text[:200],
            "options": opts,
            "answer": answer,
            "custom": custom,
        })
        if len(out) >= 3:
            break
    return out


def _normalize_milestones_list(raw_items, goal_title: str = "", default_criteria: str = "") -> list[dict]:
    out = []
    if isinstance(raw_items, list):
        for idx, m in enumerate(raw_items):
            if isinstance(m, str):
                title = m.strip()
                body = title
                criteria = default_criteria or "完成本阶段交付并附核验依据"
                flow = "auto"
                risk = "low"
                enabled = True
                task_id = ""
                status = "pending"
                excerpt = ""
            elif isinstance(m, dict):
                title = str(m.get("title") or "").strip()
                body = str(m.get("body") or m.get("detail") or title).strip()
                criteria = str(m.get("criteria") or default_criteria or "完成本阶段交付并附核验依据").strip()
                flow = str(m.get("flow") or "auto").strip().lower()
                if flow not in ("auto", "brief", "research", "build"):
                    flow = "auto"
                risk = str(m.get("risk") or "low").strip().lower()
                if risk not in ("low", "write", "external"):
                    risk = "low"
                enabled = bool(m.get("enabled", True))
                task_id = str(m.get("task_id") or "").strip()
                status = str(m.get("status") or "pending").strip().lower()
                if status not in ("pending", "running", "done", "blocked", "skipped"):
                    status = "pending"
                excerpt = str(m.get("excerpt") or "").strip()
            else:
                continue
            if not title:
                continue
            out.append({
                "id": str((m.get("id") if isinstance(m, dict) else None) or f"m{idx + 1}")[:32],
                "title": title[:120],
                "body": body[:2000],
                "criteria": criteria[:600],
                "flow": flow,
                "risk": risk,
                "enabled": enabled,
                "task_id": task_id,
                "status": status,
                "excerpt": excerpt[:400],
            })
            if len(out) >= 6:
                break
    if not out and goal_title.strip():
        out = [{
            "id": "m1",
            "title": f"推进与交付：{goal_title.strip()[:80]}",
            "body": goal_title.strip(),
            "criteria": default_criteria or "完成目标对应交付物并提供可核验依据",
            "flow": "auto",
            "risk": "low",
            "enabled": True,
            "task_id": "",
            "status": "pending",
            "excerpt": "",
        }]
    return out


def _heuristic_goal_proposal(intent: str, line_ctx: dict | None = None) -> dict:
    clean = " ".join(str(intent or "").split()).strip()
    first_line = str(intent or "").splitlines()[0].strip() if str(intent or "").strip() else clean
    title = (first_line[:44] + "…") if len(first_line) > 45 else (first_line or "长期目标")
    low = clean.lower()
    has_code = bool((line_ctx or {}).get("root_path")) or bool(
        re.search(r"代码|重构|接口|页面|功能|bug|修复|测试|脚本|部署|构建|build|api|ui", low)
    )
    has_research = bool(re.search(r"调研|分析|竞品|对比|报告|梳理|总结|盘点|方案|选型|评估", low))
    has_external = bool(re.search(r"发布|上线|发送|邮件|飞书|公众号|推广|部署", low))

    if has_code and not has_research:
        criteria = [
            f"围绕「{title}」完成核心实现并保持现有功能不回退",
            "通过语法检查、单元测试或真实运行验证，附实测输出摘要",
            "改动范围清晰可控，明确列出修改文件与未覆盖风险",
        ]
        milestones = [
            {
                "id": "m1",
                "title": "现状调研与实现边界确认",
                "body": f"只读盘点与「{clean}」相关的现有代码、配置与测试入口，明确改造点与影响面。",
                "criteria": "输出受影响文件清单、关键约束与具体落地方案",
                "flow": "research",
                "risk": "low",
                "enabled": True,
            },
            {
                "id": "m2",
                "title": "核心功能开发与测试验证",
                "body": f"依据上一阶段方案落地「{clean}」，补齐必要回归测试并实际运行核验。",
                "criteria": "完成代码实现，相关检查与回归测试全部通过并附输出",
                "flow": "build",
                "risk": "write",
                "enabled": True,
            },
            {
                "id": "m3",
                "title": "交付自检与复盘清单整理",
                "body": f"对照目标成功标准复查「{clean}」最终产物、关键截图或运行证据，汇总未决事项。",
                "criteria": "逐条核对成功标准并形成终验摘要",
                "flow": "brief",
                "risk": "low",
                "enabled": True,
            },
        ]
    elif has_research:
        criteria = [
            f"针对「{title}」完成多维度信息检索与事实核验，标注来源",
            "形成结构化结论、对比依据与可直接落地的下一步建议",
        ]
        milestones = [
            {
                "id": "m1",
                "title": "资料收集与口径核对",
                "body": f"收集「{clean}」的一手资料、现有上下文与关键数据口径，排查信息缺口。",
                "criteria": "列出核实后的关键事实、来源与待确认边界",
                "flow": "research",
                "risk": "low",
                "enabled": True,
            },
            {
                "id": "m2",
                "title": "结构化结论与行动方案产出",
                "body": f"基于上一阶段素材形成「{clean}」最终结论报告与优先级行动建议。",
                "criteria": "输出结论先行报告，每条核心判断均有明确依据",
                "flow": "brief",
                "risk": "low",
                "enabled": True,
            },
        ]
    else:
        criteria = [
            f"明确产出对应「{title}」的完整可执行成果",
            "每项关键结论或交付物均附可核验的依据与状态说明",
        ]
        milestones = [
            {
                "id": "m1",
                "title": "拆解现状与执行路径",
                "body": f"围绕「{clean}」梳理现有材料、关键约束与可行做法。",
                "criteria": "给出清晰可落地的拆解结论与前置条件",
                "flow": "research",
                "risk": "low",
                "enabled": True,
            },
            {
                "id": "m2",
                "title": "推进核心交付并完成核验",
                "body": f"按上一阶段确定的路径交付「{clean}」的核心成果并核对结果。",
                "criteria": "交付物完整可用，已对照目标核验通过",
                "flow": "brief",
                "risk": "write" if has_code else "low",
                "enabled": True,
            },
        ]

    questions = []
    if len(clean) < 28 or not re.search(r"标准|指标|验收|格式|输出|交付|范围|优先", clean):
        questions.append({
            "id": "q_depth",
            "question": "推进过程中遇到非关键细节分歧时，默认怎么取舍？",
            "options": [
                {"label": "优先保证稳妥可验证，最小改动按时交付", "recommended": True},
                {"label": "优先追求覆盖全面，宁可多轮补齐细节", "recommended": False},
            ],
        })
    if has_external:
        questions.append({
            "id": "q_ext",
            "question": "涉及外部发布或发送动作时如何收口？",
            "options": [
                {"label": "先完成草稿与本地验证，外发前停下让我拍板", "recommended": True},
                {"label": "若已配置授权发布目标，验收通过后直接交付", "recommended": False},
            ],
        })

    return {
        "title": title,
        "summary": f"自动拆解为 {len(milestones)} 个连续里程碑推进，达成后汇总证据交你终验。",
        "criteria": criteria,
        "boundaries": [
            "不擅自对外发送消息、发布内容或修改外部生产账号配置",
            "遇到登录/验证码、凭据缺失或不可逆风险操作时立即暂停交你拍板",
        ],
        "questions": questions,
        "milestones": milestones,
        "source": "heuristic",
    }


def _fast_ai_goal_proposal(ctx_bundle: dict) -> dict | None:
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return None
    prov = ctx_bundle.get("fast_provider_cfg")
    use_ds = ctx_bundle.get("has_deepseek_key")
    if not prov and not use_ds:
        return None

    line_ctx = ctx_bundle.get("line_ctx") or {}
    ctx_summary = {
        "项目名称": ctx_bundle.get("line_name") or "",
        "项目说明": str(line_ctx.get("instructions") or "")[:600],
        "已有目录": bool(line_ctx.get("root_path")),
        "近期目标": [g["title"] for g in (ctx_bundle.get("recent_goals") or [])[:5]],
        "用户一句话意图": ctx_bundle.get("intent") or "",
    }
    prompt = (
        "你是一个个人 AI 工作台的目标规划助手。用户只给了一句话目标，请你帮他补全「可核验的成功标准、权限边界、0-2个关键选择题（如有必要，带推荐默认值）、以及2-4个全自动推进里程碑」。\n"
        "请只输出一个 JSON 对象，不要附加 markdown 解释：\n"
        "{\n"
        '  "title": "精炼目标标题（<=40字）",\n'
        '  "summary": "1-2句执行策略说明",\n'
        '  "criteria": ["可核验成功标准1", "可核验成功标准2"],\n'
        '  "boundaries": ["不做什么/何时必须停下问用户"],\n'
        '  "questions": [{"id":"q1","question":"仅存在真实分歧时提1-2题，否则[]","options":[{"label":"推荐做法","recommended":true},{"label":"备选做法","recommended":false}]}],\n'
        '  "milestones": [{"id":"m1","title":"里程碑短标题","body":"具体交付要求","criteria":"本阶段验收标准","flow":"research或build或brief","risk":"low或write或external"}]\n'
        "}\n"
        f"上下文：{pack(ctx_summary)}"
    )
    payload = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 1400}
    try:
        if prov:
            payload["model"] = prov["model"]
            resp = providers.call_provider_chat(prov, payload, timeout=15)
        else:
            payload["model"] = os.getenv("APLIOT_DEEPSEEK_MODEL") or "deepseek-chat"
            resp = call_deepseek_chat(payload, timeout=15)
        choices = resp.get("choices") or []
        msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
        content = msg.get("content") if isinstance(msg, dict) else ""
        parsed = _extract_json_block(content)
        if not parsed or not parsed.get("milestones"):
            return None
        parsed["source"] = "ai"
        return parsed
    except Exception:
        return None


def read_goal_propose_context(db, store_root: Path | str | None, data: dict) -> dict:
    """Read SQLite state required for goal proposal so network calls happen outside transactions."""
    target_line = str(data.get("line") or "").strip()
    if not target_line:
        raise Problem("请选择所属组织线")
    line_row = one(db, "SELECT id,name FROM lines WHERE id=?", (target_line,))
    intent = field(data, "intent", 2000)
    due = str(data.get("due") or "").strip()[:20]
    auto_sched = bool(data.get("auto_schedule_review", bool(due)))
    lctx = line_context.build_prompt_context(db, target_line, include_excerpts=False)
    recent_goals = rows(db, "SELECT id,title FROM goals WHERE line=? ORDER BY rowid DESC LIMIT 5", (target_line,))
    active_prov = providers.resolve_background_provider(db, store_root)
    fast_prov = active_prov if (active_prov and active_prov.get("key_configured")) else None
    ds_row = next((p for p in providers.list_providers(db, store_root).get("items", []) if p["id"] == "deepseek"), None)
    has_ds = bool(ds_row and ds_row.get("manually_configured") and ds_row.get("ready") and ds_row.get("worker_enabled") and ds_row.get("key_configured"))
    return {
        "line": target_line,
        "line_name": line_row["name"],
        "intent": intent,
        "due": due,
        "auto_schedule_review": auto_sched,
        "line_ctx": lctx,
        "recent_goals": recent_goals,
        "fast_provider_cfg": fast_prov,
        "has_deepseek_key": has_ds,
    }


def build_goal_proposal(ctx_bundle: dict) -> dict:
    """Generate a structured Goal Proposal Card outside SQLite transactions."""
    ai_raw = _fast_ai_goal_proposal(ctx_bundle)
    raw = ai_raw or _heuristic_goal_proposal(ctx_bundle["intent"], ctx_bundle.get("line_ctx"))
    title = str(raw.get("title") or "").strip()[:180] or ctx_bundle["intent"].splitlines()[0][:60]
    criteria = _normalize_criteria_list(raw.get("criteria"), "")
    metric_preview = "\n".join(c["text"] for c in criteria if c.get("checked", True))
    return {
        "line": ctx_bundle["line"],
        "line_name": ctx_bundle["line_name"],
        "intent": ctx_bundle["intent"],
        "title": title,
        "summary": str(raw.get("summary") or "")[:500],
        "criteria": criteria,
        "boundaries": _normalize_boundaries_list(raw.get("boundaries")),
        "questions": _normalize_questions_list(raw.get("questions")),
        "milestones": _normalize_milestones_list(raw.get("milestones"), title, metric_preview),
        "autonomy": "auto",
        "due": ctx_bundle["due"],
        "auto_schedule_review": ctx_bundle["auto_schedule_review"],
        "source": str(raw.get("source") or "heuristic"),
    }


def propose_goal(db, store_root: Path | str | None, data: dict) -> dict:
    ctx_bundle = read_goal_propose_context(db, store_root, data)
    return build_goal_proposal(ctx_bundle)


def _format_criteria_metric(criteria: list[dict], fallback: str = "") -> str:
    checked = [c["text"] for c in criteria if c.get("checked", True) and str(c.get("text") or "").strip()]
    if not checked:
        checked = [c["text"] for c in criteria if str(c.get("text") or "").strip()]
    joined = "\n".join(checked).strip()
    return (joined or fallback or "按目标完成对应交付并附可核验依据")[:1000]


def _build_milestone_task_body(goal_row: dict, spec: dict, milestone: dict, prev_excerpt: str = "") -> str:
    criteria = _safe_json_loads(spec.get("criteria_json"), [])
    boundaries = _safe_json_loads(spec.get("boundaries_json"), [])
    questions = _safe_json_loads(spec.get("questions_json"), [])
    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    m_pos = next((i + 1 for i, m in enumerate(milestones) if m.get("id") == milestone.get("id")), 1)
    parts = [
        f"【长期目标】{goal_row['title']}",
        f"【当前里程碑 {m_pos}/{max(1, len(milestones))}】{milestone['title']}",
        f"【本阶段具体任务】\n{milestone.get('body') or milestone['title']}",
    ]
    checked_criteria = [c["text"] for c in criteria if c.get("checked", True)]
    if checked_criteria:
        parts.append("【总目标成功标准】\n" + "\n".join(f"- {c}" for c in checked_criteria))
    answered = []
    for q in questions:
        ans = str(q.get("custom") or q.get("answer") or "").strip()
        if ans:
            answered.append(f"- {q.get('question')} → {ans}")
    if answered:
        parts.append("【用户已确认口径】\n" + "\n".join(answered))
    if boundaries:
        parts.append("【执行边界（严守）】\n" + "\n".join(f"- {b}" for b in boundaries))
    if prev_excerpt:
        parts.append(f"【上一里程碑交付摘要】\n{prev_excerpt[:1200]}")
    return "\n\n".join(parts)


def _dispatch_milestone_task(
    db,
    gid: str,
    m_idx: int,
    *,
    prev_task_id: str = "",
    prev_excerpt: str = "",
    auto_confirm: bool = True,
    agent: str = "auto",
) -> str:
    goal_row = dict(one(db, "SELECT * FROM goals WHERE id=?", (gid,)))
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    if not (0 <= m_idx < len(milestones)):
        return ""
    m = milestones[m_idx]
    ext_key = f"goal:{gid}:m:{m['id']}:{uid()[:6]}" if m.get("task_id") else f"goal:{gid}:m:{m['id']}"
    existing = db.execute(
        "SELECT id FROM candidates WHERE line=? AND source=? AND external=?",
        (goal_row["line"], "目标:" + gid, ext_key),
    ).fetchone()
    if existing:
        return existing["id"]
    body = _build_milestone_task_body(goal_row, spec, m, prev_excerpt=prev_excerpt)
    flow = m.get("flow") if m.get("flow") in ("brief", "research", "build") else "auto"
    cid = create_candidate(
        db,
        {
            "line": goal_row["line"],
            "goal": gid,
            "title": f"{goal_row['title'][:22]} · {m['title'][:28]}",
            "body": body,
            "criteria": m.get("criteria") or "完成本里程碑交付并附核验依据",
            "flow": flow,
            "agent": agent if agent else "auto",
            "reviewer": "auto",
        },
        source="目标:" + gid,
        external=ext_key,
    )
    if auto_confirm:
        confirm(db, [{"id": cid, "version": 1}])
        if prev_task_id:
            try:
                collab.create_link(
                    db,
                    goal_row["line"],
                    cid,
                    prev_task_id,
                    "context_ref",
                    score=0.9,
                    reason="同长期目标上一里程碑交付上下文",
                )
            except Exception:
                pass
        m["status"] = "running"
    else:
        m["status"] = "pending"
    m["task_id"] = cid
    milestones[m_idx] = m
    db.execute(
        "UPDATE goal_specs SET milestones_json=?,current_milestone=?,updated=? WHERE goal=?",
        (pack(milestones), m_idx, now(), gid),
    )
    return cid


def _maybe_create_due_schedule(db, line_id: str, gid: str, title: str, metric: str, due: str) -> str:
    clean_due = str(due or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", clean_due):
        return ""
    try:
        tz = schedules._resolve_tz("")
        y, mo, d = (int(x) for x in clean_due.split("-"))
        run_ts = int(datetime(y, mo, d, 9, 30, 0, tzinfo=tz).timestamp())
    except (ValueError, TypeError):
        return ""
    if run_ts <= now() + 60:
        return ""
    res = schedules.mutate(
        db,
        "create",
        {
            "line": line_id,
            "title": f"目标复盘 · {title[:40]}",
            "instructions": f"对照成功标准复盘长期目标「{title}」当前交付进展、未决风险与下一步建议。\n\n成功标准：\n{metric}",
            "repeat_kind": "once",
            "once_date": clean_due,
            "once_time": "09:30",
            "confirm_mode": "auto",
            "flow": "brief",
            "session_kind": "goal",
            "session_id": gid,
            "request_id": f"goal_due_{gid}",
        },
    )
    return str(res.get("id") or "")


def ensure_default_goal_spec(db, gid: str, title: str, metric: str) -> None:
    """Create a lightweight default goal_specs row for legacy /api/goal or CEO channel goals."""
    exists = db.execute("SELECT 1 FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if exists:
        return
    stamp = now()
    criteria = _normalize_criteria_list([], fallback_text=metric or title)
    milestones = _normalize_milestones_list([], goal_title=title, default_criteria=metric)
    db.execute(
        """INSERT INTO goal_specs(goal,status,autonomy,criteria_json,boundaries_json,questions_json,
           milestones_json,current_milestone,schedule_id,revision,summary,created,updated)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            gid,
            "active",
            "auto",
            pack(criteria),
            pack(_normalize_boundaries_list([])),
            "[]",
            pack(milestones),
            0,
            "",
            1,
            "",
            stamp,
            stamp,
        ),
    )


def launch_goal(db, data: dict) -> dict:
    """Create a structured Goal 2.0 and immediately launch Milestone 1 (idempotent via request_id)."""
    target_line = str(data.get("line") or "").strip()
    if not target_line:
        raise Problem("请选择所属组织线")
    one(db, "SELECT id FROM lines WHERE id=?", (target_line,))
    req_id = str(data.get("request_id") or "").strip()[:120]
    req_key = f"goal_req:{target_line}:{req_id}" if req_id else ""
    if req_key:
        known = db.execute("SELECT value FROM meta WHERE key=?", (req_key,)).fetchone()
        if known and known["value"]:
            existing = db.execute("SELECT id FROM goals WHERE id=?", (known["value"],)).fetchone()
            if existing:
                detail = get_goal_detail(db, existing["id"])
                return {
                    "id": existing["id"],
                    "goal": detail,
                    "first_task_id": detail.get("active_task_id") or "",
                    "schedule_id": detail.get("schedule_id") or "",
                }

    title = field({"title": data.get("title") or ""}, "title", 180)
    summary = str(data.get("summary") or "").strip()[:500]
    due = str(data.get("due") or "").strip()[:20]
    autonomy = str(data.get("autonomy") or "auto").strip().lower()
    if autonomy not in GOAL_AUTONOMIES:
        raise Problem("无效的目标推进模式")
    criteria = _normalize_criteria_list(data.get("criteria"), fallback_text=str(data.get("metric") or ""))
    metric = _format_criteria_metric(criteria, fallback=summary or title)
    boundaries = _normalize_boundaries_list(data.get("boundaries"))
    questions = _normalize_questions_list(data.get("questions"))
    milestones = _normalize_milestones_list(data.get("milestones"), goal_title=title, default_criteria=metric)
    enabled_indices = [i for i, m in enumerate(milestones) if m.get("enabled", True)]
    if not enabled_indices:
        milestones[0]["enabled"] = True
        enabled_indices = [0]

    gid = uid()
    stamp = now()
    db.execute("INSERT INTO goals VALUES(?,?,?,?,?)", (gid, target_line, title, metric, due))
    sched_id = ""
    if due and data.get("auto_schedule_review", True):
        sched_id = _maybe_create_due_schedule(db, target_line, gid, title, metric, due)
    db.execute(
        """INSERT INTO goal_specs(goal,status,autonomy,criteria_json,boundaries_json,questions_json,
           milestones_json,current_milestone,schedule_id,revision,summary,created,updated)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            gid,
            "active",
            autonomy,
            pack(criteria),
            pack(boundaries),
            pack(questions),
            pack(milestones),
            enabled_indices[0],
            sched_id,
            1,
            summary,
            stamp,
            stamp,
        ),
    )
    if req_key:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (req_key, gid))
    first_tid = _dispatch_milestone_task(
        db,
        gid,
        enabled_indices[0],
        auto_confirm=True,
        agent=str(data.get("agent") or "auto"),
    )
    return {
        "id": gid,
        "goal": get_goal_detail(db, gid),
        "first_task_id": first_tid,
        "schedule_id": sched_id,
    }


def _enrich_goal_row(goal_row: dict, spec_row: dict | None, tasks_for_goal: list[dict], cands_for_goal: list[dict]) -> dict:
    gid = goal_row["id"]
    if spec_row:
        criteria = _safe_json_loads(spec_row["criteria_json"], [])
        boundaries = _safe_json_loads(spec_row["boundaries_json"], [])
        questions = _safe_json_loads(spec_row["questions_json"], [])
        milestones = _safe_json_loads(spec_row["milestones_json"], [])
        status = spec_row["status"] if spec_row["status"] in GOAL_STATUSES else "active"
        autonomy = spec_row["autonomy"] if spec_row["autonomy"] in GOAL_AUTONOMIES else "auto"
        current_milestone = int(spec_row["current_milestone"] or 0)
        schedule_id = spec_row["schedule_id"] or ""
        revision = int(spec_row["revision"] or 1)
        summary = spec_row["summary"] or ""
        created = int(spec_row["created"] or 0)
        updated = int(spec_row["updated"] or 0)
    else:
        criteria = _normalize_criteria_list([], fallback_text=goal_row.get("metric") or "")
        boundaries = []
        questions = []
        milestones = []
        has_blocked = any(t["status"] == "blocked" for t in tasks_for_goal)
        has_active = any(t["status"] in ("queued", "running", "waiting", "publishing", "remote") for t in tasks_for_goal)
        all_done = bool(tasks_for_goal) and all(t["status"] == "done" for t in tasks_for_goal)
        status = "blocked" if has_blocked else ("active" if has_active else ("review" if all_done else "active"))
        autonomy = "auto"
        current_milestone = 0
        schedule_id = ""
        revision = 1
        summary = ""
        created = 0
        updated = 0

    task_by_id = {t["id"]: t for t in tasks_for_goal}
    for m in milestones:
        tid = m.get("task_id") or ""
        if tid and tid in task_by_id:
            st = task_by_id[tid]["status"]
            if st == "done":
                m["status"] = "done"
            elif st == "blocked":
                m["status"] = "blocked"
            elif st in ("queued", "running", "waiting", "publishing", "remote"):
                m["status"] = "running"

    enabled_ms = [m for m in milestones if m.get("enabled", True)]
    if enabled_ms:
        done_ms = sum(1 for m in enabled_ms if m.get("status") == "done")
        total_ms = len(enabled_ms)
    else:
        done_ms = sum(1 for t in tasks_for_goal if t["status"] == "done")
        total_ms = len(tasks_for_goal)

    active_task = next((t for t in tasks_for_goal if t["status"] in ("running", "queued", "waiting", "publishing")), None)
    blocked_task = next((t for t in tasks_for_goal if t["status"] == "blocked"), None)
    final_review_task = next(
        (t for t in tasks_for_goal if str(t.get("external") or "") == f"goal:{gid}:final_review"),
        None,
    )
    pending_cands = [c for c in cands_for_goal if c["status"] == "pending"]
    if status == "active" and blocked_task and not active_task:
        status = "blocked"

    return {
        **goal_row,
        "status": status,
        "autonomy": autonomy,
        "criteria": criteria,
        "boundaries": boundaries,
        "questions": questions,
        "milestones": milestones,
        "current_milestone": current_milestone,
        "schedule_id": schedule_id,
        "revision": revision,
        "summary": summary,
        "created": created,
        "updated": updated,
        "done_count": done_ms,
        "total_count": total_ms,
        "task_done_count": sum(1 for t in tasks_for_goal if t["status"] == "done"),
        "task_total_count": len(tasks_for_goal),
        "blocked_count": sum(1 for t in tasks_for_goal if t["status"] == "blocked"),
        "pending_candidates_count": len(pending_cands),
        "active_task_id": active_task["id"] if active_task else "",
        "active_task_title": active_task["title"] if active_task else "",
        "active_task_status": active_task["status"] if active_task else "",
        "blocked_task_id": blocked_task["id"] if blocked_task else "",
        "blocked_task_reason": blocked_task.get("reason") or "" if blocked_task else "",
        "final_review_task_id": final_review_task["id"] if final_review_task else "",
    }


def list_enriched_goals(db) -> list[dict]:
    g_rows = rows(db, "SELECT * FROM goals ORDER BY rowid DESC")
    if not g_rows:
        return []
    specs = {r["goal"]: r for r in rows(db, "SELECT * FROM goal_specs")}
    t_rows = rows(
        db,
        """SELECT t.id,t.status,t.reason,t.updated,c.goal,c.title,c.external
           FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal IS NOT NULL AND c.goal!=''""",
    )
    c_rows = rows(
        db,
        "SELECT id,goal,title,status FROM candidates WHERE goal IS NOT NULL AND goal!=''",
    )
    t_by_goal: dict[str, list[dict]] = {}
    for t in t_rows:
        t_by_goal.setdefault(t["goal"], []).append(t)
    c_by_goal: dict[str, list[dict]] = {}
    for c in c_rows:
        c_by_goal.setdefault(c["goal"], []).append(c)
    return [
        _enrich_goal_row(g, specs.get(g["id"]), t_by_goal.get(g["id"], []), c_by_goal.get(g["id"], []))
        for g in g_rows
    ]


def get_goal_detail(db, gid: str) -> dict:
    g = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    spec = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    spec_dict = dict(spec) if spec else None
    t_rows = rows(
        db,
        """SELECT t.id,t.status,t.stage,t.reason,t.updated,c.goal,c.title,c.external,
           (SELECT substr(d.body,1,500) FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivery_excerpt
           FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=? ORDER BY t.created ASC""",
        (gid,),
    )
    c_rows = rows(db, "SELECT id,goal,title,status FROM candidates WHERE goal=? ORDER BY created ASC", (gid,))
    enriched = _enrich_goal_row(g, spec_dict, t_rows, c_rows)
    enriched["tasks"] = t_rows
    enriched["pending_candidates"] = [c for c in c_rows if c["status"] == "pending"]
    return enriched


def on_goal_task_finished(db, tid: str) -> None:
    """Advance autonomous Goal milestones when a goal-linked task finishes."""
    cand = db.execute("SELECT id,line,goal,title,external FROM candidates WHERE id=?", (tid,)).fetchone()
    if not cand or not cand["goal"]:
        return
    gid = cand["goal"]
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not spec_row:
        return
    spec = dict(spec_row)
    if spec["status"] in ("paused", "done", "archived"):
        return
    deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
    excerpt = str(deliv["body"] if deliv else "")[:500]
    stamp = now()

    if str(cand["external"] or "") == f"goal:{gid}:final_review":
        db.execute(
            "UPDATE goal_specs SET status='review',summary=?,revision=revision+1,updated=? WHERE goal=?",
            (f"终验核对完成，待你确认达成：{excerpt[:180]}" if excerpt else "终验核对完成，待你确认达成", stamp, gid),
        )
        return

    milestones = _safe_json_loads(spec["milestones_json"], [])
    matched_idx = next((i for i, m in enumerate(milestones) if m.get("task_id") == tid), -1)
    if matched_idx >= 0:
        milestones[matched_idx]["status"] = "done"
        if excerpt:
            milestones[matched_idx]["excerpt"] = excerpt[:360]
        db.execute("UPDATE goal_specs SET milestones_json=?,updated=? WHERE goal=?", (pack(milestones), stamp, gid))

    next_idx = next(
        (i for i, m in enumerate(milestones) if m.get("enabled", True) and m.get("status") == "pending"),
        -1,
    )
    if next_idx >= 0:
        if spec["autonomy"] == "auto":
            _dispatch_milestone_task(db, gid, next_idx, prev_task_id=tid, prev_excerpt=excerpt, auto_confirm=True)
            db.execute("UPDATE goal_specs SET status='active',revision=revision+1,updated=? WHERE goal=?", (stamp, gid))
        else:
            _dispatch_milestone_task(db, gid, next_idx, prev_task_id=tid, prev_excerpt=excerpt, auto_confirm=False)
            db.execute(
                "UPDATE goal_specs SET status='blocked',summary=?,revision=revision+1,updated=? WHERE goal=?",
                ("上一里程碑已完成，等待你在待确认中放行下一里程碑", stamp, gid),
            )
        return

    # All enabled milestones done -> dispatch single lightweight final review if >=2 milestones
    enabled_done = [m for m in milestones if m.get("enabled", True) and m.get("status") == "done"]
    has_final = db.execute(
        "SELECT id FROM candidates WHERE goal=? AND external=?",
        (gid, f"goal:{gid}:final_review"),
    ).fetchone()
    if len(enabled_ms := [m for m in milestones if m.get("enabled", True)]) >= 2 and not has_final and len(enabled_done) >= 2:
        goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
        criteria = _safe_json_loads(spec["criteria_json"], [])
        criteria_txt = "\n".join(f"- {c['text']}" for c in criteria if c.get("checked", True)) or goal_row["metric"]
        summary_lines = "\n".join(
            f"- {m['title']}：{m.get('excerpt') or '已完成'}" for m in enabled_ms
        )
        cid = create_candidate(
            db,
            {
                "line": goal_row["line"],
                "goal": gid,
                "title": f"终验：{goal_row['title'][:32]}",
                "body": f"请汇总检查目标「{goal_row['title']}」各里程碑交付产物，逐条核对是否满足下列成功标准，给出结论与实际证据摘要。\n\n【成功标准】\n{criteria_txt}\n\n【里程碑产出】\n{summary_lines}",
                "criteria": "逐条对照目标成功标准给出证据与未决项清单",
                "flow": "brief",
                "agent": "auto",
                "reviewer": "auto",
            },
            source="目标:" + gid,
            external=f"goal:{gid}:final_review",
        )
        confirm(db, [{"id": cid, "version": 1}])
        for m in enabled_ms:
            if m.get("task_id"):
                try:
                    collab.create_link(db, goal_row["line"], cid, m["task_id"], "context_ref", score=0.95, reason="终验汇总里程碑产物")
                except Exception:
                    pass
        db.execute(
            "UPDATE goal_specs SET status='active',summary='里程碑全部交付，正在自动终验核对…',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    else:
        db.execute(
            "UPDATE goal_specs SET status='review',summary='所有里程碑已交付，待你确认达成',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )


def on_goal_task_blocked(db, tid: str, reason: str = "") -> None:
    cand = db.execute("SELECT goal FROM candidates WHERE id=?", (tid,)).fetchone()
    if not cand or not cand["goal"]:
        return
    gid = cand["goal"]
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not spec_row or spec_row["status"] in ("done", "archived", "paused"):
        return
    milestones = _safe_json_loads(spec_row["milestones_json"], [])
    for m in milestones:
        if m.get("task_id") == tid:
            m["status"] = "blocked"
            break
    short_reason = " ".join(str(reason or "").split())[:180]
    summary = f"推进受阻：{short_reason}" if short_reason else "推进受阻，需你拍板处理"
    db.execute(
        "UPDATE goal_specs SET status='blocked',milestones_json=?,summary=?,revision=revision+1,updated=? WHERE goal=?",
        (pack(milestones), summary, now(), gid),
    )


def update_goal(db, data: dict) -> dict:
    gid = str(data.get("id") or "").strip()
    if not gid:
        raise Problem("缺少目标 ID")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if data.get("revision") is not None and int(data["revision"]) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    title = field({"title": data.get("title", goal_row["title"])}, "title", 180)
    summary = str(data.get("summary") if "summary" in data else spec["summary"]).strip()[:500]
    due = str(data.get("due") if "due" in data else goal_row["due"]).strip()[:20]
    autonomy = str(data.get("autonomy") if "autonomy" in data else spec["autonomy"]).strip().lower()
    if autonomy not in GOAL_AUTONOMIES:
        raise Problem("无效的推进模式")
    criteria = (
        _normalize_criteria_list(data["criteria"], fallback_text=str(data.get("metric") or ""))
        if "criteria" in data
        else _safe_json_loads(spec["criteria_json"], [])
    )
    boundaries = (
        _normalize_boundaries_list(data["boundaries"])
        if "boundaries" in data
        else _safe_json_loads(spec["boundaries_json"], [])
    )
    milestones = (
        _normalize_milestones_list(data["milestones"], goal_title=title, default_criteria=goal_row["metric"])
        if "milestones" in data
        else _safe_json_loads(spec["milestones_json"], [])
    )
    metric = _format_criteria_metric(criteria, fallback=summary or title)
    sched_id = spec["schedule_id"] or ""
    if due and due != goal_row["due"] and data.get("auto_schedule_review", True) and not sched_id:
        sched_id = _maybe_create_due_schedule(db, goal_row["line"], gid, title, metric, due)

    db.execute("UPDATE goals SET title=?,metric=?,due=? WHERE id=?", (title, metric, due, gid))
    db.execute(
        """UPDATE goal_specs SET autonomy=?,criteria_json=?,boundaries_json=?,milestones_json=?,
           schedule_id=?,summary=?,revision=revision+1,updated=? WHERE goal=?""",
        (autonomy, pack(criteria), pack(boundaries), pack(milestones), sched_id, summary, now(), gid),
    )
    return {"id": gid, "goal": get_goal_detail(db, gid)}


def goal_action(db, data: dict) -> dict:
    gid = str(data.get("id") or "").strip()
    action = str(data.get("action") or "").strip().lower()
    if not gid or action not in ("pause", "resume", "complete", "reopen", "archive", "unarchive", "delete"):
        raise Problem("未知的目标操作")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if data.get("revision") is not None and int(data["revision"]) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    stamp = now()
    cancel_ids: list[str] = []

    if action == "delete":
        sched_id = spec.get("schedule_id") or ""
        if sched_id:
            try:
                schedules.mutate(db, "delete", {"id": sched_id})
            except Exception:
                pass
        db.execute("UPDATE candidates SET goal=NULL WHERE goal=?", (gid,))
        db.execute("DELETE FROM goal_specs WHERE goal=?", (gid,))
        db.execute("DELETE FROM goals WHERE id=?", (gid,))
        return {"ok": True, "deleted": gid, "cancel_ids": []}

    if action == "pause":
        active_tasks = rows(
            db,
            """SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id
               WHERE c.goal=? AND t.status IN ('queued','running','waiting','remote')""",
            (gid,),
        )
        for row in active_tasks:
            tid = row["id"]
            rel = db.execute("SELECT state FROM releases WHERE task=?", (tid,)).fetchone()
            if rel and rel["state"] != "ready":
                continue
            db.execute(
                "UPDATE tasks SET status='paused',reason='目标已暂停',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
                (stamp, tid),
            )
            event(db, tid, "pause", "所属长期目标已暂停")
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "task", tid)
            except Exception:
                pass
            cancel_ids.append(tid)
        db.execute(
            "UPDATE goal_specs SET status='paused',summary='已暂停推进',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    elif action == "resume":
        paused_tasks = rows(
            db,
            """SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id
               WHERE c.goal=? AND t.status='paused'""",
            (gid,),
        )
        for row in paused_tasks:
            db.execute(
                "UPDATE tasks SET status='queued',reason='',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
                (stamp, row["id"]),
            )
            event(db, row["id"], "resume", "恢复长期目标推进")
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "task", row["id"])
            except Exception:
                pass
        if not paused_tasks:
            milestones = _safe_json_loads(spec["milestones_json"], [])
            next_idx = next(
                (i for i, m in enumerate(milestones) if m.get("enabled", True) and m.get("status") == "pending"),
                -1,
            )
            has_running = db.execute(
                """SELECT 1 FROM tasks t JOIN candidates c ON c.id=t.id
                   WHERE c.goal=? AND t.status IN ('queued','running','waiting','publishing')""",
                (gid,),
            ).fetchone()
            if next_idx >= 0 and not has_running:
                _dispatch_milestone_task(db, gid, next_idx, auto_confirm=True)
        db.execute(
            "UPDATE goal_specs SET status='active',summary='已恢复推进',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    elif action == "complete":
        criteria = _safe_json_loads(spec["criteria_json"], [])
        for c in criteria:
            c["checked"] = True
        db.execute(
            "UPDATE goal_specs SET status='done',criteria_json=?,summary='目标已验收达成',revision=revision+1,updated=? WHERE goal=?",
            (pack(criteria), stamp, gid),
        )
    elif action == "reopen":
        note = str(data.get("note") or "").strip()[:1000]
        milestones = _safe_json_loads(spec["milestones_json"], [])
        new_idx = len(milestones)
        milestones.append({
            "id": f"m{new_idx + 1}",
            "title": f"补充返工：{(note[:36] if note else '继续完善交付')}",
            "body": note or "根据用户复核意见补充完善目标交付物并重新核验。",
            "criteria": "解决补充意见并满足全部目标成功标准",
            "flow": "auto",
            "risk": "low",
            "enabled": True,
            "task_id": "",
            "status": "pending",
            "excerpt": "",
        })
        db.execute(
            "UPDATE goal_specs SET status='active',milestones_json=?,summary='已重启并追加里程碑推进',revision=revision+1,updated=? WHERE goal=?",
            (pack(milestones), stamp, gid),
        )
        _dispatch_milestone_task(db, gid, new_idx, auto_confirm=True)
    elif action == "archive":
        db.execute(
            "UPDATE goal_specs SET status='archived',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    elif action == "unarchive":
        db.execute(
            "UPDATE goal_specs SET status='active',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )

    return {"ok": True, "goal": get_goal_detail(db, gid), "cancel_ids": cancel_ids}


# ---------------------------------------------------------------------------
# Plan Mode + Inline Plan Confirmation Form
# ---------------------------------------------------------------------------


def plan_phases_for_flow(flow: str) -> list[str]:
    clean = str(flow or "brief").strip().lower()
    if clean == "build":
        return [PLAN_CONFIRM_PHASE, "研发", "测试与验收"]
    if clean == "research":
        return [PLAN_CONFIRM_PHASE, "撰写报告", "验收"]
    return [PLAN_CONFIRM_PHASE, "交付草稿", "验收"]


def has_task_plan(db, tid: str) -> bool:
    return bool(db.execute("SELECT 1 FROM task_plans WHERE task=?", (tid,)).fetchone())


def init_task_plan(db, tid: str, flow: str, autonomy: str = "auto") -> dict:
    clean_autonomy = str(autonomy or "auto").strip().lower()
    if clean_autonomy not in PLAN_AUTONOMIES:
        clean_autonomy = "auto"
    phases = plan_phases_for_flow(flow)
    stamp = now()
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_phases:" + tid, pack(phases)))
    db.execute(
        """INSERT INTO task_plans(task,status,summary,criteria_json,questions_json,steps_json,autonomy,user_note,revision,raw_plan,updated)
           VALUES(?,?,?,?,?,?,?,?,1,?,?)
           ON CONFLICT(task) DO UPDATE SET
             status='planning', summary='', criteria_json='[]', questions_json='[]', steps_json='[]',
             autonomy=excluded.autonomy, user_note='', revision=task_plans.revision+1, raw_plan='', updated=excluded.updated""",
        (tid, "planning", "", "[]", "[]", "[]", clean_autonomy, "", "", stamp),
    )
    return {"task": tid, "phases": phases, "status": "planning"}


def _normalize_plan_steps(raw_steps, fallback_title: str = "") -> list[dict]:
    steps = []
    if isinstance(raw_steps, list):
        for idx, s in enumerate(raw_steps):
            if isinstance(s, str):
                title = s.strip()
                detail = title
                risk = "low"
                enabled = True
                done = False
            elif isinstance(s, dict):
                title = str(s.get("title") or "").strip()
                detail = str(s.get("detail") or s.get("body") or title).strip()
                risk = str(s.get("risk") or "low").strip().lower()
                if risk not in ("low", "write", "external"):
                    risk = "low"
                enabled = bool(s.get("enabled", True))
                done = bool(s.get("done", False))
            else:
                continue
            if not title:
                continue
            steps.append({
                "id": str((s.get("id") if isinstance(s, dict) else None) or f"s{idx + 1}")[:32],
                "title": title[:140],
                "detail": detail[:600],
                "risk": risk,
                "enabled": enabled,
                "done": done,
            })
            if len(steps) >= 8:
                break
    if not steps:
        steps = [{
            "id": "s1",
            "title": f"处理：{fallback_title[:44] or '当前任务'}",
            "detail": "按需求推进并给出清晰结论",
            "risk": "low",
            "enabled": True,
            "done": False,
        }]
    return steps


def parse_plan_output(output: str, fallback_title: str = "", fallback_criteria: str = "") -> dict:
    """Parse structured JSON plan output, falling back gracefully to Markdown bullets."""
    raw = _strip_model_markup(output)
    clean_title = str(fallback_title or "").strip()[:60]
    parsed = _extract_json_block(raw)
    if parsed:
        summary = _strip_model_markup(str(parsed.get("summary") or "")).strip()[:500]
        criteria = _normalize_criteria_list(parsed.get("criteria"), fallback_text=fallback_criteria, allow_empty=True)
        questions = _normalize_questions_list(parsed.get("questions"))
        steps = _normalize_plan_steps(parsed.get("steps"), fallback_title=clean_title)
        if not summary:
            summary = f"围绕「{clean_title}」整理了 {len(steps)} 步执行方案，确认后立即推进。" if clean_title else f"已制定 {len(steps)} 步执行方案，请确认后开始。"
        return {
            "summary": summary,
            "criteria": criteria,
            "questions": questions,
            "steps": steps,
        }

    # Heuristic markdown fallback
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    summary = ""
    step_lines = []
    for ln in lines:
        m = re.match(r"^(?:\d+[.)、]|[-*•])\s+(.+)$", ln)
        if m:
            txt = _strip_model_markup(m.group(1)).strip()
            if txt:
                step_lines.append(txt)
        elif not summary and not ln.startswith("#") and not ln.startswith("```"):
            cand_sum = _strip_model_markup(ln.lstrip("*")).strip()[:400]
            if cand_sum and not re.fullmatch(r"[\W_]+", cand_sum):
                summary = cand_sum
    if not summary:
        summary = (
            f"将围绕「{clean_title}」分 {len(step_lines) or 1} 步执行并给出结论，确认后开始。"
            if clean_title
            else f"已整理初步方案（{len(step_lines) or 1} 步），请核对并确认执行。"
        )
    steps = _normalize_plan_steps(
        [{"title": s[:80], "detail": s, "risk": "write" if re.search(r"修改|写入|删除|编辑|patch|write", s, re.I) else "low"} for s in step_lines[:8]],
        fallback_title=clean_title,
    )
    criteria = _normalize_criteria_list([], fallback_text=fallback_criteria, allow_empty=True)
    return {"summary": summary, "criteria": criteria, "questions": [], "steps": steps}


def on_plan_stage_finished(db, tid: str, output: str) -> None:
    cand = one(db, "SELECT title,body,criteria FROM candidates WHERE id=?", (tid,))
    effective_title = _clean_prompt_headline(cand.get("body") or "", cand.get("title") or "")
    parsed = parse_plan_output(output, fallback_title=effective_title, fallback_criteria=cand["criteria"])
    stamp = now()
    existing = db.execute("SELECT revision,autonomy FROM task_plans WHERE task=?", (tid,)).fetchone()
    if existing:
        db.execute(
            """UPDATE task_plans SET status='awaiting_confirm',summary=?,criteria_json=?,questions_json=?,
               steps_json=?,raw_plan=?,revision=revision+1,updated=? WHERE task=?""",
            (
                parsed["summary"],
                pack(parsed["criteria"]),
                pack(parsed["questions"]),
                pack(parsed["steps"]),
                str(output or "")[:20000],
                stamp,
                tid,
            ),
        )
    else:
        db.execute(
            """INSERT INTO task_plans(task,status,summary,criteria_json,questions_json,steps_json,autonomy,user_note,revision,raw_plan,updated)
               VALUES(?,?,?,?,?,?,?,?,1,?,?)""",
            (
                tid,
                "awaiting_confirm",
                parsed["summary"],
                pack(parsed["criteria"]),
                pack(parsed["questions"]),
                pack(parsed["steps"]),
                "auto",
                "",
                str(output or "")[:20000],
                stamp,
            ),
        )
    db.execute(
        "UPDATE tasks SET status='waiting',stage=1,lease='',tries=0,reason='plan_confirm',wake=0,updated=? WHERE id=?",
        (stamp, tid),
    )
    event(db, tid, "plan_ready", parsed["summary"])
    try:
        from . import work_tracks
        work_tracks.auto_sync_entity(db, "task", tid)
    except Exception:
        pass


def _row_to_plan_dict(row, fallback_title: str = "") -> dict:
    if not row:
        return {}
    raw_summary = str(row["summary"] or "")
    steps = _safe_json_loads(row["steps_json"], [])
    criteria = _safe_json_loads(row["criteria_json"], [])
    # Auto-heal legacy rows persisted before DSML/fallback-title cleanup
    needs_heal = bool(
        re.search(r"DSML|function_calls|tool_call", raw_summary, re.IGNORECASE)
        or (steps and len(steps) == 1 and str(steps[0].get("detail") or "") == "按计划完成核心改动与本地核验")
    )
    if needs_heal:
        re_parsed = parse_plan_output(row.get("raw_plan") or raw_summary, fallback_title=fallback_title)
        raw_summary = re_parsed["summary"]
        if not steps or (len(steps) == 1 and str(steps[0].get("detail") or "") == "按计划完成核心改动与本地核验"):
            steps = re_parsed["steps"]
        criteria = [c for c in criteria if str(c.get("text") or "").strip() not in _GENERIC_PLAN_CRITERIA]
    return {
        "task": row["task"],
        "status": row["status"],
        "summary": raw_summary,
        "criteria": criteria,
        "questions": _safe_json_loads(row["questions_json"], []),
        "steps": steps,
        "autonomy": row["autonomy"] if row["autonomy"] in PLAN_AUTONOMIES else "auto",
        "user_note": row["user_note"] or "",
        "revision": int(row["revision"] or 1),
        "updated": int(row["updated"] or 0),
    }


def get_task_plan(db, tid: str) -> dict | None:
    row = db.execute(
        "SELECT p.*, c.title AS _cand_title, c.body AS _cand_body FROM task_plans p LEFT JOIN candidates c ON c.id=p.task WHERE p.task=?",
        (tid,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    fb = _clean_prompt_headline(d.get("_cand_body") or "", d.get("_cand_title") or "")
    return _row_to_plan_dict(d, fallback_title=fb)


def task_plans_map(db) -> dict[str, dict]:
    out = {}
    for row in rows(
        db,
        "SELECT p.*, c.title AS _cand_title, c.body AS _cand_body FROM task_plans p LEFT JOIN candidates c ON c.id=p.task",
    ):
        fb = _clean_prompt_headline(row.get("_cand_body") or "", row.get("_cand_title") or "")
        out[row["task"]] = _row_to_plan_dict(row, fallback_title=fb)
    return out


def confirm_task_plan(db, data: dict) -> dict:
    tid = str(data.get("id") or data.get("task") or "").strip()
    decision = str(data.get("decision") or "approve").strip().lower()
    if not tid or decision not in ("approve", "revise", "cancel"):
        raise Problem("无效的方案确认请求")
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    cand = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
    plan_row = db.execute("SELECT * FROM task_plans WHERE task=?", (tid,)).fetchone()
    if not plan_row:
        raise Problem("当前任务没有待确认的执行方案", 404)
    plan = dict(plan_row)

    req_id = str(data.get("request_id") or "").strip()[:120]
    if req_id:
        known = db.execute("SELECT value FROM meta WHERE key=?", (f"plan_req:{tid}:{req_id}",)).fetchone()
        if known:
            return {"ok": True, "id": tid, "decision": decision, "plan": get_task_plan(db, tid)}

    if data.get("revision") is not None and int(data["revision"]) != int(plan["revision"]):
        raise Problem("方案已在其他终端更新，请刷新后重试", 409)

    stamp = now()
    if decision == "cancel":
        db.execute(
            "UPDATE task_plans SET status='cancelled',revision=revision+1,updated=? WHERE task=?",
            (stamp, tid),
        )
        db.execute(
            "UPDATE tasks SET status='paused',reason='已取消执行方案',wake=0,lease='',updated=? WHERE id=?",
            (stamp, tid),
        )
        event(db, tid, "plan_cancelled", "用户取消了当前执行方案")
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
    elif decision == "revise":
        note = str(data.get("user_note") or data.get("feedback") or "").strip()[:2000]
        if not note:
            raise Problem("请输入需要调整方案的意见")
        db.execute(
            "UPDATE task_plans SET status='revising',user_note=?,revision=revision+1,updated=? WHERE task=?",
            (note, stamp, tid),
        )
        db.execute("DELETE FROM steps WHERE task=? AND stage=0", (tid,))
        db.execute("DELETE FROM meta WHERE key=?", (f"task_question:{tid}",))
        db.execute(
            "UPDATE tasks SET status='queued',stage=0,reason='',wake=0,lease='',tries=0,updated=? WHERE id=?",
            (stamp, tid),
        )
        event(db, tid, "material", f"方案修订意见：{note}")
        event(db, tid, "plan_revised", note)
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
    else:
        if plan["status"] not in ("awaiting_confirm", "planning", "revising"):
            raise Problem("当前方案状态无需重复批准", 409)
        criteria = (
            _normalize_criteria_list(data["criteria"], fallback_text="", allow_empty=True)
            if "criteria" in data
            else _safe_json_loads(plan["criteria_json"], [])
        )
        raw_qs = data.get("questions") if "questions" in data else _safe_json_loads(plan["questions_json"], [])
        questions = _normalize_questions_list(raw_qs)
        steps = (
            _normalize_plan_steps(data["steps"], fallback_title=cand["title"])
            if "steps" in data
            else _safe_json_loads(plan["steps_json"], [])
        )
        if not any(s.get("enabled", True) for s in steps):
            raise Problem("请至少保留一个执行步骤")
        autonomy = str(data.get("autonomy") or plan["autonomy"] or "auto").strip().lower()
        if autonomy not in PLAN_AUTONOMIES:
            autonomy = "auto"
        user_note = str(data.get("user_note") or "").strip()[:2000]
        new_criteria_text = _format_criteria_metric(criteria, fallback=cand["criteria"])

        db.execute(
            """UPDATE task_plans SET status='approved',criteria_json=?,questions_json=?,steps_json=?,
               autonomy=?,user_note=?,revision=revision+1,updated=? WHERE task=?""",
            (pack(criteria), pack(questions), pack(steps), autonomy, user_note, stamp, tid),
        )
        db.execute("UPDATE candidates SET criteria=?,version=version+1 WHERE id=?", (new_criteria_text, tid))

        lines = ["【用户已批准执行方案】"]
        if plan["summary"]:
            lines.append(f"方案概述：{plan['summary']}")
        checked_c = [c["text"] for c in criteria if c.get("checked", True)]
        if checked_c:
            lines.append("验收标准：\n" + "\n".join(f"- {x}" for x in checked_c))
        q_lines = []
        for q in questions:
            ans = str(q.get("custom") or q.get("answer") or "").strip()
            if ans:
                q_lines.append(f"- {q['question']} → {ans}")
        if q_lines:
            lines.append("已确认决策：\n" + "\n".join(q_lines))
        enabled_s = [s for s in steps if s.get("enabled", True)]
        lines.append(
            "批准执行步骤：\n"
            + "\n".join(f"{i + 1}. {s['title']}" + (f"（{s['detail']}）" if s.get("detail") and s["detail"] != s["title"] else "") for i, s in enumerate(enabled_s))
        )
        if user_note:
            lines.append(f"补充指示：{user_note}")
        lines.append("推进策略：" + ("全自动推进直至验收交付" if autonomy == "auto" else "关键节点留意提示"))
        compiled = "\n\n".join(lines)

        event(db, tid, "material", compiled)
        event(db, tid, "plan_approved", plan["summary"] or "已批准执行方案")
        next_stage = max(1, int(t["stage"] or 0))
        db.execute("DELETE FROM meta WHERE key=?", (f"task_question:{tid}",))
        db.execute(
            "UPDATE tasks SET status='queued',stage=?,reason='',wake=0,lease='',tries=0,updated=? WHERE id=?",
            (next_stage, stamp, tid),
        )
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
        if cand["agent"] == "auto":
            from . import task_todolist
            from .store import task_phases
            rnd = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0])
            task_todolist.sync_from_approved_plan(
                db, tid, steps, task_phases(db, tid, cand["flow"]), round_no=rnd,
            )

    if req_id:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"plan_req:{tid}:{req_id}", "1"))
    return {"ok": True, "id": tid, "decision": decision, "plan": get_task_plan(db, tid)}


def compact_session(db, kind: str, target_id: str) -> dict:
    """Create a compact summary checkpoint for a task session or agent chat thread."""
    clean_kind = str(kind or "").strip().lower()
    tid = str(target_id or "").strip()
    if not tid or clean_kind not in ("task", "thread"):
        raise Problem("请指定需要压缩的会话")
    stamp = now()
    if clean_kind == "task":
        t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
        from .store import task_turns
        turns = task_turns(db, tid, task_row=t, candidate_row=c)
        key_points = []
        for tr in turns[-6:]:
            role = "用户" if tr["role"] == "user" else "助手"
            snippet = " ".join(str(tr.get("text") or "").split())[:140]
            if snippet:
                key_points.append(f"- {role}（第{tr['round']}轮）：{snippet}")
        summary = f"已压缩 {len(turns)} 轮对话上下文：\n" + ("\n".join(key_points) or f"- 任务：{c['title']}")
        event(db, tid, "material", f"【会话上下文压缩摘要】\n{summary}")
        event(db, tid, "compact", summary[:400])
        return {"ok": True, "kind": "task", "id": tid, "summary": summary}

    thread = one(db, "SELECT * FROM agent_threads WHERE id=?", (tid,))
    msgs = rows(
        db,
        "SELECT role,content,created FROM agent_messages WHERE thread=? ORDER BY created ASC,rowid ASC",
        (tid,),
    )
    snippets = []
    for m in msgs[-8:]:
        role = "用户" if m["role"] == "user" else "助手"
        txt = " ".join(str(m.get("content") or "").split())[:120]
        if txt:
            snippets.append(f"- {role}：{txt}")
    summary = f"**会话上下文压缩摘要**（已归拢近 {len(msgs)} 条消息）\n\n" + ("\n".join(snippets) or "当前会话暂无更多历史。")
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (uid(), tid, "assistant", summary, "compact", thread["model"], "[]", "[]", stamp),
    )
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, tid))
    from .agent_core import get_thread
    return {"ok": True, "kind": "thread", "id": tid, "summary": summary, "thread": get_thread(db, tid)}
