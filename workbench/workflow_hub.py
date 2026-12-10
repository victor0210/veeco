"""Unified 7-stage Agent-Native Workflow Hub (ingest -> triage -> goal -> plan -> execute -> review -> distill)."""
import copy
import json
import re
from pathlib import Path

from . import providers, smart_routing
from .store import Problem, now

WORKFLOW_HUB_KEY = "workflow:hub:v1"

PHASE_GROUPS = ("ingest", "triage", "goal", "plan", "execute", "review", "distill")
GATE_MODES = ("auto", "confirm", "bypass")
INGEST_MODES = ("hybrid", "manual_only")
SKILL_MODES = ("auto", "pin", "off")
AUTOPILOT_MODES = ("checkpoint", "full_auto")
AUTOPILOT_MODE_META = (
    {
        "id": "checkpoint",
        "label": "关键点确认",
        "description": "常规收集、拆解、执行与自检自动推进，仅在方向拍板、高风险操作或异常时问我",
        "tone": "default",
    },
    {
        "id": "full_auto",
        "label": "全自动托管",
        "description": "已授权范围内端到端自动推进并发布，仅在阻塞卡点或最终结案时提醒",
        "tone": "warn",
    },
)
PRESET_GUARDRAIL_RULES = (
    "改数据库/迁移",
    "删除/覆盖文件",
    "外部发送/发布",
    "涉及资金/付费",
    "改生产配置",
)

PHASE_GROUP_META = {
    "ingest": {"label": "消息接收", "short": "接收"},
    "triage": {"label": "加工处理", "short": "加工"},
    "goal": {"label": "目标定制", "short": "目标"},
    "plan": {"label": "任务拆解", "short": "拆解"},
    "execute": {"label": "任务执行", "short": "执行"},
    "review": {"label": "自动验收", "short": "验收"},
    "distill": {"label": "经验沉淀", "short": "沉淀"},
}

FULL_WORKFLOW_STAGES = (
    {
        "id": "ingest",
        "label": "消息接收",
        "phase_group": "ingest",
        "optional": True,
        "enabled": True,
        "ingest_mode": "hybrid",
        "agent": "auto",
        "model_params": {},
        "gate": "auto",
        "prompt": "接收飞书/IM/文档/Webhook 或直接交办的原始信号；不接外部消息源时自动以手动交办为入口。",
        "skill_mode": "auto",
        "skills": [],
        "dispatch_rules": [],
        "parallel_dispatch": False,
        "guardrails": {"pre_block_rules": [], "auto_reject": False, "max_reject_loops": 3, "independent_reviewer": False},
        "custom": False,
    },
    {
        "id": "triage",
        "label": "加工处理",
        "phase_group": "triage",
        "optional": False,
        "enabled": True,
        "ingest_mode": "hybrid",
        "agent": "auto",
        "model_params": {},
        "gate": "confirm",
        "prompt": "过滤无关闲聊，识别对等待任务的回复与重复事项，提炼短标题、清晰交付物和可检验标准。",
        "skill_mode": "auto",
        "skills": [],
        "dispatch_rules": [],
        "parallel_dispatch": False,
        "guardrails": {"pre_block_rules": [], "auto_reject": False, "max_reject_loops": 3, "independent_reviewer": False},
        "custom": False,
    },
    {
        "id": "goal",
        "label": "目标定制",
        "phase_group": "goal",
        "optional": True,
        "enabled": True,
        "ingest_mode": "hybrid",
        "agent": "auto",
        "model_params": {},
        "gate": "auto",
        "prompt": "自动对齐当前组织线的长期目标，必要时将模糊需求转化为带验收口径的阶段目标。",
        "skill_mode": "auto",
        "skills": [],
        "dispatch_rules": [],
        "parallel_dispatch": False,
        "guardrails": {"pre_block_rules": [], "auto_reject": False, "max_reject_loops": 3, "independent_reviewer": False},
        "custom": False,
    },
    {
        "id": "decompose",
        "label": "任务拆解",
        "phase_group": "plan",
        "optional": False,
        "enabled": True,
        "ingest_mode": "hybrid",
        "agent": "auto",
        "model_params": {},
        "gate": "auto",
        "prompt": "只读调研上下文、代码与附件材料，拆解分步可执行方案与前置风险点。",
        "skill_mode": "auto",
        "skills": [],
        "dispatch_rules": [],
        "parallel_dispatch": False,
        "guardrails": {"pre_block_rules": [], "auto_reject": False, "max_reject_loops": 3, "independent_reviewer": False},
        "custom": False,
    },
    {
        "id": "execute",
        "label": "任务执行",
        "phase_group": "execute",
        "optional": False,
        "enabled": True,
        "ingest_mode": "hybrid",
        "agent": "auto",
        "model_params": {},
        "gate": "auto",
        "prompt": "按既定方案调度 CLI Agent、独立模型或工具链完成修改、验证并整理结构化交付物。",
        "skill_mode": "auto",
        "skills": [],
        "dispatch_rules": [],
        "parallel_dispatch": False,
        "guardrails": {"pre_block_rules": [], "auto_reject": False, "max_reject_loops": 3, "independent_reviewer": False},
        "custom": False,
    },
    {
        "id": "verify",
        "label": "自动验收",
        "phase_group": "review",
        "optional": False,
        "enabled": True,
        "ingest_mode": "hybrid",
        "agent": "auto",
        "model_params": {},
        "gate": "auto",
        "prompt": "对照验收标准与运行证据独立核验结果，若不达标自动附具体缺项打回返工。",
        "skill_mode": "auto",
        "skills": [],
        "dispatch_rules": [],
        "parallel_dispatch": False,
        "guardrails": {"pre_block_rules": [], "auto_reject": True, "max_reject_loops": 3, "independent_reviewer": False},
        "custom": False,
    },
    {
        "id": "distill",
        "label": "经验沉淀复用",
        "phase_group": "distill",
        "optional": True,
        "enabled": True,
        "ingest_mode": "hybrid",
        "agent": "auto",
        "model_params": {},
        "gate": "auto",
        "prompt": "从返工原因、验收通过样本与高价值产物中自动提炼检查项与可复用工作流模板，并在后续同类任务回注。",
        "skill_mode": "auto",
        "skills": [],
        "dispatch_rules": [],
        "parallel_dispatch": False,
        "guardrails": {"pre_block_rules": [], "auto_reject": False, "max_reject_loops": 3, "independent_reviewer": False},
        "custom": False,
    },
)

DEFAULT_WORKFLOW_STAGES = (
    FULL_WORKFLOW_STAGES[3],
    FULL_WORKFLOW_STAGES[4],
    FULL_WORKFLOW_STAGES[5],
)

_FULL_STAGE_BY_ID = {d["id"]: d for d in FULL_WORKFLOW_STAGES}

WORKFLOW_TEMPLATE_SPECS = (
    {
        "id": "quick_3",
        "name": "极简 3 步",
        "badge": "默认",
        "summary": "拆解 → 执行 → 验收，单排极简，一句话直接交办即可跑通",
        "stages": (
            {"id": "decompose"},
            {"id": "execute"},
            {"id": "verify"},
        ),
    },
    {
        "id": "smart_branch",
        "name": "条件分流 + 阻断",
        "badge": "智能",
        "summary": "拆解后按任务语义分流给 A / B 并行执行，高风险自动阻断审批，独立复核不达标自动打回",
        "stages": (
            {"id": "decompose", "label": "分析与拆解"},
            {
                "id": "execute",
                "label": "条件分流执行",
                "parallel_dispatch": True,
                "dispatch_rules": [
                    {"id": "rule_fe", "when": "前端 UI、页面样式、交互或落地页", "agent": "claude", "model_params": {}, "require_approval": False},
                    {"id": "rule_be", "when": "后端接口、数据库迁移、脚本或单元测试", "agent": "codex", "model_params": {}, "require_approval": False},
                ],
                "guardrails": {
                    "pre_block_rules": ["改数据库/迁移", "外部发送/发布"],
                    "auto_reject": False,
                    "max_reject_loops": 3,
                    "independent_reviewer": False,
                },
            },
            {
                "id": "verify",
                "label": "自动阻断验收",
                "guardrails": {
                    "pre_block_rules": [],
                    "auto_reject": True,
                    "max_reject_loops": 2,
                    "independent_reviewer": True,
                },
            },
            {"id": "distill", "label": "经验沉淀"},
        ),
    },
    {
        "id": "code_delivery",
        "name": "研发交付",
        "badge": "研发",
        "summary": "架构调研 → 编码实现 → 安全与测试验收 → 经验沉淀，适合开发与修 Bug",
        "stages": (
            {"id": "decompose", "label": "架构调研"},
            {"id": "execute", "label": "编码实现"},
            {"id": "verify", "label": "安全与测试验收"},
            {"id": "distill", "label": "经验沉淀"},
        ),
    },
    {
        "id": "content_research",
        "name": "调研写作",
        "badge": "内容",
        "summary": "资料去噪 → 大纲拆解 → 正文撰写 → 事实核验，适合竞品分析与长文",
        "stages": (
            {"id": "triage", "label": "资料去噪", "gate": "auto"},
            {"id": "decompose", "label": "大纲拆解"},
            {"id": "execute", "label": "正文撰写"},
            {"id": "verify", "label": "事实核验"},
        ),
    },
    {
        "id": "im_assistant",
        "name": "群消息接单",
        "badge": "IM",
        "summary": "接飞书/IM 群消息 → 加工分拣（人工确认）→ 拆解 → 执行 → 验收",
        "stages": (
            {"id": "ingest"},
            {"id": "triage", "gate": "confirm"},
            {"id": "decompose"},
            {"id": "execute"},
            {"id": "verify"},
        ),
    },
    {
        "id": "full_7",
        "name": "7 环全自动闭环",
        "badge": "全景",
        "summary": "完整 7 环全景链路：消息接收、分拣、目标对齐、拆解、执行、验收与经验沉淀",
        "stages": tuple({"id": st["id"]} for st in FULL_WORKFLOW_STAGES),
    },
)

SCENARIO_SAMPLES = {
    "feishu_req": {
        "label": "飞书群新需求触发",
        "sample": "飞书研发群消息：把登录接口的报错信息改成带请求追踪号，同时补一组回归测试并总结排查手册。",
    },
    "direct_brief": {
        "label": "一句话直接交办（无外挂源）",
        "sample": "整理本周 Q4 自动化覆盖率推进情况，找出阻塞项并给出下周排期建议。",
    },
    "research_distill": {
        "label": "调研 + 复盘沉淀",
        "sample": "对比三家竞品的网页引导流程与首屏转化设计，形成结论报告并沉淀为团队检查清单。",
    },
}


def _clean_text(val, limit: int) -> str:
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(val or "")).strip()[:limit]


def _default_stage_pos(idx: int, total: int = 3) -> dict[str, int]:
    """Arrange workflow nodes cleanly: single flat row for <=4 stages, balanced 2-row grid for 5+."""
    n = max(1, int(total or 3))
    if n <= 4:
        return {"x": 44 + idx * 276, "y": 92}
    if n == 5:
        row = 0 if idx < 3 else 1
        col = idx if idx < 3 else idx - 3
        return {
            "x": 44 + col * 276 + (138 if row == 1 else 0),
            "y": 44 + row * 196,
        }
    col = idx % 4
    row = idx // 4
    return {
        "x": 44 + col * 268,
        "y": 44 + row * 196,
    }


def _normalize_pos(raw_pos, idx: int, total: int = 3) -> dict[str, int]:
    default = _default_stage_pos(idx, total)
    if not isinstance(raw_pos, dict):
        return default
    try:
        px = int(round(float(raw_pos.get("x"))))
        py = int(round(float(raw_pos.get("y"))))
    except (TypeError, ValueError):
        return default
    return {
        "x": max(-2000, min(6000, px)),
        "y": max(-2000, min(4000, py)),
    }


def list_workflow_templates() -> list[dict]:
    """Return built-in one-click workflow templates with ready coordinates and edges."""
    out: list[dict] = []
    for spec in WORKFLOW_TEMPLATE_SPECS:
        stage_specs = spec["stages"]
        n = len(stage_specs)
        stages: list[dict] = []
        for idx, ov in enumerate(stage_specs):
            base = copy.deepcopy(_FULL_STAGE_BY_ID[ov["id"]])
            for k in ("label", "gate", "prompt", "ingest_mode", "parallel_dispatch", "dispatch_rules", "guardrails"):
                if k in ov:
                    base[k] = copy.deepcopy(ov[k])
            base["pos"] = _default_stage_pos(idx, n)
            stages.append(base)
        out.append({
            "id": spec["id"],
            "name": spec["name"],
            "badge": spec["badge"],
            "summary": spec["summary"],
            "stages": stages,
            "edges": _default_edges_for_stages(stages),
        })
    return out


def _default_edges_for_stages(stages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for i in range(len(stages) - 1):
        src = stages[i]["id"]
        dst = stages[i + 1]["id"]
        out.append({"id": f"e_{src}_{dst}"[:48], "from": src, "to": dst})
    return out


def _normalize_edges(raw_edges, stage_ids: set[str], stages: list[dict], *, strict: bool = False) -> list[dict]:
    if raw_edges is None:
        return _default_edges_for_stages(stages)
    if not isinstance(raw_edges, list):
        if strict:
            raise Problem("工作流连线格式无效", 400)
        return _default_edges_for_stages(stages)
    cleaned: list[dict] = []
    seen_pairs: set[tuple[str, str]] = set()
    for item in raw_edges[:32]:
        if not isinstance(item, dict):
            continue
        src = str(item.get("from") or "").strip()
        dst = str(item.get("to") or "").strip()
        if not src or not dst or src not in stage_ids or dst not in stage_ids:
            continue
        if src == dst:
            if strict:
                raise Problem("节点不能连接自身", 400)
            continue
        if (src, dst) in seen_pairs:
            continue
        seen_pairs.add((src, dst))
        eid = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or f"e_{src}_{dst}").lower())[:48] or f"e_{src}_{dst}"[:48]
        cleaned.append({"id": eid, "from": src, "to": dst})
    return cleaned


def _seed_from_routing(stages: list[dict], routing_policy: dict | None) -> list[dict]:
    if not isinstance(routing_policy, dict):
        return stages
    r_stages = routing_policy.get("stages") or []
    if not isinstance(r_stages, list) or not r_stages:
        return stages
    role_to_default_id = {"plan": "decompose", "execute": "execute", "review": "verify"}
    by_id = {st["id"]: st for st in stages}
    extra_custom: list[dict] = []
    seen_default_roles: set[str] = set()
    for rs in r_stages:
        if not isinstance(rs, dict):
            continue
        role = str(rs.get("role") or "execute").strip().lower()
        if role not in ("plan", "execute", "review"):
            role = "execute"
        agent = providers.normalize_agent_spec(str(rs.get("agent") or "auto"))
        if not providers.is_valid_agent_spec(agent) or agent == "local" or agent.startswith("route:"):
            agent = "auto"
        st_params = {} if (agent == "auto" or agent.startswith("cli:")) else providers.compact_model_params(rs.get("model_params"))
        duty = _clean_text(rs.get("duty") or "", 600)
        rs_id = str(rs.get("id") or "")
        if role not in seen_default_roles and rs_id in ("planner", "executor", "reviewer", "decompose", "execute", "verify"):
            seen_default_roles.add(role)
            target = by_id.get(role_to_default_id[role])
            if target:
                if agent != "auto":
                    target["agent"] = agent
                if st_params:
                    target["model_params"] = st_params
                if duty and rs.get("name") != PHASE_GROUP_META[role]["label"]:
                    target["prompt"] = duty
                if rs.get("name"):
                    target["label"] = _clean_text(rs["name"], 24) or target["label"]
        else:
            extra_custom.append({
                "id": re.sub(r"[^a-z0-9_-]", "", rs_id.lower())[:32] or f"custom_{len(extra_custom) + 1}",
                "label": _clean_text(rs.get("name") or PHASE_GROUP_META[role]["label"], 24),
                "phase_group": role,
                "optional": True,
                "enabled": True,
                "ingest_mode": "hybrid",
                "agent": agent,
                "model_params": st_params,
                "gate": "auto",
                "prompt": duty or FULL_WORKFLOW_STAGES[4]["prompt"],
                "skill_mode": "auto",
                "skills": [],
                "dispatch_rules": [],
                "parallel_dispatch": False,
                "guardrails": {"pre_block_rules": [], "auto_reject": (role == "review"), "max_reject_loops": 3, "independent_reviewer": False},
                "custom": True,
            })
    if extra_custom:
        insert_at = next((i + 1 for i, s in enumerate(stages) if s["phase_group"] == "review"), len(stages) - 1)
        stages = stages[:insert_at] + extra_custom + stages[insert_at:]
    return stages


def _normalize_dispatch_rules(raw_rules, *, strict: bool = False) -> list[dict]:
    if not isinstance(raw_rules, list):
        return []
    out: list[dict] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_rules[:6]):
        if not isinstance(item, dict):
            continue
        when = _clean_text(item.get("when") or item.get("condition") or "", 120)
        if not when:
            continue
        r_agent = providers.normalize_agent_spec(str(item.get("agent") or "auto"))
        if not providers.is_valid_agent_spec(r_agent) or r_agent == "local":
            if strict:
                raise Problem("条件分流指定的 Agent 或模型标识无效", 400)
            r_agent = "auto"
        raw_mp = item.get("model_params")
        if r_agent != "auto" and not r_agent.startswith("cli:") and isinstance(raw_mp, dict):
            r_mp = providers.compact_model_params(providers.normalize_model_params(raw_mp, strict=strict))
        else:
            r_mp = {}
        rid = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or f"rule_{idx + 1}").strip().lower())[:28] or f"rule_{idx + 1}"
        while rid in seen_ids:
            rid = f"rule_{len(seen_ids) + 1}"
        seen_ids.add(rid)
        out.append({
            "id": rid,
            "when": when,
            "agent": r_agent,
            "model_params": r_mp,
            "require_approval": bool(item.get("require_approval", False)),
        })
    return out


def _normalize_guardrails(raw_guard, phase_group: str) -> dict:
    g = raw_guard if isinstance(raw_guard, dict) else {}
    raw_pre = g.get("pre_block_rules") if isinstance(g.get("pre_block_rules"), list) else []
    pre_rules: list[str] = []
    for r in raw_pre:
        val = _clean_text(r, 48)
        if val and val not in pre_rules:
            pre_rules.append(val)
        if len(pre_rules) >= 8:
            break
    try:
        loops = int(g.get("max_reject_loops") if g.get("max_reject_loops") is not None else 3)
    except (TypeError, ValueError):
        loops = 3
    loops = max(1, min(5, loops))
    return {
        "pre_block_rules": pre_rules,
        "auto_reject": bool(g.get("auto_reject", phase_group == "review")),
        "max_reject_loops": loops,
        "independent_reviewer": bool(g.get("independent_reviewer", False)),
    }


_SEMANTIC_KEYWORDS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("前端", "ui", "样式", "css", "页面", "落地页", "交互", "按钮", "组件", "react", "vue", "html", "tailwind", "设计"),
     ("前端", "ui", "样式", "css", "页面", "落地页", "交互", "按钮", "组件", "react", "vue", "html", "tailwind", "设计", "界面", "布局", "卡片", "弹窗")),
    (("后端", "接口", "api", "数据库", "sql", "迁移", "脚本", "单测", "测试", "python", "server", "服务", "鉴权"),
     ("后端", "接口", "api", "数据库", "sql", "迁移", "脚本", "单测", "测试", "python", "server", "服务", "鉴权", "表", "字段", "pytest", "unittest")),
    (("调研", "报告", "写作", "长文", "竞品", "总结", "文档", "分析", "周报"),
     ("调研", "报告", "写作", "长文", "竞品", "总结", "文档", "分析", "周报", "对比", "材料", "纪要")),
    (("浏览器", "网页", "截图", "飞书", "抓取", "桌面", "点击"),
     ("浏览器", "网页", "截图", "飞书", "抓取", "桌面", "点击", "chrome", "url", "网页版")),
)

_GUARDRAIL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "改数据库/迁移": ("数据库", "迁移", "建表", "删表", "改表", "alter", "drop", "migrate", "migration", "schema", "sql"),
    "删除/覆盖文件": ("删除", "清空", "覆盖", "rm ", "unlink", "truncate", "删掉"),
    "外部发送/发布": ("外发", "外部发送", "群发", "发邮件", "发送邮件", "推送", "发消息", "发布", "上线", "publish", "push", "deploy"),
    "涉及资金/付费": ("资金", "付费", "支付", "付款", "扣款", "转账", "下单", "购买", "消费", "预算"),
    "改生产配置": ("生产配置", "线上配置", "密钥", "token", "凭证", "权限", "主分支", "master", "prod", "production"),
}


def _rule_keywords(expr: str) -> list[str]:
    low = str(expr or "").lower()
    toks: set[str] = set()
    for triggers, expanded in _SEMANTIC_KEYWORDS:
        if any(t in low for t in triggers):
            toks.update(expanded)
    for m in re.findall(r"[a-z0-9_.-]{2,}", low):
        toks.add(m)
    for chunk in re.findall(r"[\u4e00-\u9fff]{2,}", low):
        toks.add(chunk)
        for i in range(len(chunk) - 1):
            sub = chunk[i : i + 2]
            if sub not in ("或者", "以及", "相关", "任务", "处理", "如果", "涉及", "需要", "优先"):
                toks.add(sub)
    return list(toks)


def _text_matches_guardrail(rule_txt: str, low_text: str) -> bool:
    r_low = str(rule_txt or "").lower().strip()
    if not r_low or not low_text:
        return False
    preset_kws = _GUARDRAIL_KEYWORDS.get(rule_txt)
    if preset_kws:
        return any(kw in low_text for kw in preset_kws)
    for _, kws in _GUARDRAIL_KEYWORDS.items():
        if any(k in r_low for k in kws[:3]) and any(kw in low_text for kw in kws):
            return True
    toks = [t for t in _rule_keywords(r_low) if len(t) >= 2]
    return any(t in low_text for t in toks)


def evaluate_stage_dispatch(stage: dict, text: str, available_agents=None) -> dict:
    """Evaluate conditional dispatch rules and pre-execution blocking guardrails for a workflow stage."""
    st = stage if isinstance(stage, dict) else {}
    low = str(text or "").lower()
    avail_set = set(available_agents) if available_agents is not None else None

    rules = st.get("dispatch_rules") if isinstance(st.get("dispatch_rules"), list) else []
    scored: list[tuple[int, int, dict]] = []
    for idx, rule in enumerate(rules):
        if not isinstance(rule, dict):
            continue
        when = str(rule.get("when") or "").strip()
        if not when:
            continue
        kws = _rule_keywords(when)
        hits = sum(1 for kw in kws if kw in low)
        if hits > 0:
            scored.append((hits, -idx, rule))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    matched_rules = [item[2] for item in scored]

    selected_agent = ""
    selected_mp: dict = {}
    for mr in matched_rules:
        cand = str(mr.get("agent") or "auto")
        if cand and cand != "auto" and (avail_set is None or cand in avail_set):
            selected_agent = cand
            selected_mp = dict(mr.get("model_params") or {})
            break
    if not selected_agent and matched_rules:
        cand = str(matched_rules[0].get("agent") or "")
        if cand and cand != "auto":
            selected_agent = cand
            selected_mp = dict(matched_rules[0].get("model_params") or {})

    parallel_targets: list[dict] = []
    if st.get("parallel_dispatch") and len(matched_rules) >= 2:
        seen_ag: set[str] = set()
        for mr in matched_rules:
            ag = str(mr.get("agent") or "auto")
            if ag not in seen_ag:
                seen_ag.add(ag)
                parallel_targets.append({"rule_id": mr.get("id") or "", "when": mr.get("when") or "", "agent": ag})

    guardrails = st.get("guardrails") if isinstance(st.get("guardrails"), dict) else {}
    pre_rules = guardrails.get("pre_block_rules") if isinstance(guardrails.get("pre_block_rules"), list) else []
    block_reasons: list[str] = []
    for pr in pre_rules:
        if _text_matches_guardrail(pr, low) and pr not in block_reasons:
            block_reasons.append(pr)
    for mr in matched_rules:
        if mr.get("require_approval"):
            tag = f"分支「{str(mr.get('when') or '')[:24]}」需审批"
            if tag not in block_reasons:
                block_reasons.append(tag)
    if str(st.get("gate") or "") == "confirm":
        if "节点已设人工确认门禁" not in block_reasons:
            block_reasons.append("节点已设人工确认门禁")

    return {
        "matched_rules": matched_rules,
        "selected_agent": selected_agent,
        "selected_model_params": selected_mp,
        "parallel_targets": parallel_targets,
        "blocked": bool(block_reasons),
        "block_reasons": block_reasons,
    }


def normalize_workflow_hub(raw, routing_policy: dict | None = None, *, strict: bool = False) -> dict:
    """Normalize stored or submitted Workflow Hub configuration (3-stage simple default)."""
    if raw is None or not isinstance(raw, dict):
        stages = [copy.deepcopy(item) for item in DEFAULT_WORKFLOW_STAGES]
        stages = _seed_from_routing(stages, routing_policy)
        total = len(stages)
        for i, st in enumerate(stages):
            st["pos"] = _default_stage_pos(i, total)
        return {
            "version": 1,
            "template_id": "quick_3",
            "name": "极简 3 步闭环",
            "autopilot_mode": "checkpoint",
            "architect_note": "",
            "stages": stages,
            "edges": _default_edges_for_stages(stages),
            "updated_at": 0,
        }

    raw_stages = raw.get("stages")
    if not isinstance(raw_stages, list) or not raw_stages:
        if strict:
            raise Problem("工作流至少需要保留 1 个环节", 400)
        stages = [copy.deepcopy(item) for item in DEFAULT_WORKFLOW_STAGES]
        stages = _seed_from_routing(stages, routing_policy)
        raw_stages = stages

    if len(raw_stages) > 12:
        if strict:
            raise Problem("工作流最多支持 12 个环节", 400)
        raw_stages = raw_stages[:12]

    default_by_id = {d["id"]: d for d in FULL_WORKFLOW_STAGES}
    total_stages = len(raw_stages)
    cleaned: list[dict] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_stages):
        if not isinstance(item, dict):
            if strict:
                raise Problem("环节数据格式无效", 400)
            continue
        raw_id = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or "").strip().lower())[:32]
        sid = raw_id or f"stage_{idx + 1}"
        while sid in seen_ids:
            sid = f"{raw_id or 'stage'}_{len(seen_ids) + 1}"[:32]
        seen_ids.add(sid)

        base = default_by_id.get(sid)
        label = _clean_text(item.get("label") or item.get("name") or (base["label"] if base else ""), 28)
        if not label:
            if strict:
                raise Problem("环节名称不能为空", 400)
            label = f"环节 {idx + 1}"

        pg = str(item.get("phase_group") or (base["phase_group"] if base else "execute")).strip().lower()
        if pg not in PHASE_GROUPS:
            if strict:
                raise Problem("无效的环节阶段分类", 400)
            pg = "execute"

        agent = providers.normalize_agent_spec(str(item.get("agent") or "auto"))
        if not providers.is_valid_agent_spec(agent) or agent == "local":
            if strict:
                raise Problem("无效的执行 Agent 或模型标识", 400)
            agent = "auto"

        raw_mp = item.get("model_params")
        if agent != "auto" and not agent.startswith("cli:") and isinstance(raw_mp, dict):
            model_params = providers.compact_model_params(providers.normalize_model_params(raw_mp, strict=strict))
        else:
            model_params = {}

        gate = str(item.get("gate") or (base["gate"] if base else "auto")).strip().lower()
        if gate not in GATE_MODES:
            gate = "auto"

        ingest_mode = str(item.get("ingest_mode") or (base["ingest_mode"] if base else "hybrid")).strip().lower()
        if ingest_mode not in INGEST_MODES:
            ingest_mode = "hybrid"

        enabled = bool(item.get("enabled", True))
        optional = bool(item.get("optional", base["optional"] if base else (pg in ("ingest", "goal", "distill"))))
        prompt = _clean_text(item.get("prompt") or (base["prompt"] if base else ""), 2000)

        raw_skills = item.get("skills") if isinstance(item.get("skills"), list) else []
        skills_list: list[str] = []
        for sk in raw_skills:
            s_val = _clean_text(sk, 64)
            if s_val and s_val not in skills_list:
                skills_list.append(s_val)
            if len(skills_list) >= 8:
                break

        raw_skill_mode = str(item.get("skill_mode") or "").strip().lower()
        if raw_skill_mode in SKILL_MODES:
            skill_mode = raw_skill_mode
        else:
            skill_mode = "pin" if skills_list else "auto"

        dispatch_rules = _normalize_dispatch_rules(item.get("dispatch_rules"), strict=strict)
        parallel_dispatch = bool(item.get("parallel_dispatch", False))
        guardrails = _normalize_guardrails(item.get("guardrails"), pg)

        cleaned.append({
            "id": sid,
            "label": label,
            "phase_group": pg,
            "optional": optional,
            "enabled": enabled,
            "ingest_mode": ingest_mode if pg == "ingest" else "hybrid",
            "agent": agent,
            "model_params": model_params,
            "gate": gate,
            "prompt": prompt,
            "skill_mode": skill_mode,
            "skills": skills_list,
            "dispatch_rules": dispatch_rules,
            "parallel_dispatch": parallel_dispatch,
            "guardrails": guardrails,
            "pos": _normalize_pos(item.get("pos"), idx, total_stages),
            "custom": bool(item.get("custom", sid not in default_by_id)),
        })

    if not cleaned:
        if strict:
            raise Problem("工作流至少需要保留 1 个环节", 400)
        cleaned = [
            {**copy.deepcopy(item), "pos": _default_stage_pos(i, len(DEFAULT_WORKFLOW_STAGES))}
            for i, item in enumerate(DEFAULT_WORKFLOW_STAGES)
        ]

    stage_ids = {s["id"] for s in cleaned}
    raw_edges = raw.get("edges") if isinstance(raw, dict) and "edges" in raw else None
    edges = _normalize_edges(raw_edges, stage_ids, cleaned, strict=strict)

    raw_ap = str(raw.get("autopilot_mode") or "checkpoint").strip().lower()
    if raw_ap not in AUTOPILOT_MODES:
        if strict:
            raise Problem("无效的自动推进模式", 400)
        raw_ap = "checkpoint"

    return {
        "version": 1,
        "template_id": _clean_text(raw.get("template_id") or "", 32),
        "name": _clean_text(raw.get("name") or "极简 3 步闭环", 64) or "极简 3 步闭环",
        "autopilot_mode": raw_ap,
        "architect_note": _clean_text(raw.get("architect_note") or "", 400),
        "stages": cleaned,
        "edges": edges,
        "updated_at": int(raw.get("updated_at") or 0),
    }


def _load_stored_hub(db) -> dict | None:
    if db is None:
        return None
    row = db.execute("SELECT value FROM meta WHERE key=?", (WORKFLOW_HUB_KEY,)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        parsed = json.loads(row["value"])
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        return None


def get_stage_runtime(db, stage_id_or_group: str) -> dict:
    """Fast runtime lookup for triage/learning without probing external CLIs."""
    stored = _load_stored_hub(db)
    cfg = normalize_workflow_hub(stored, None)
    key = str(stage_id_or_group or "").strip().lower()
    for st in cfg["stages"]:
        if st["id"] == key or st["phase_group"] == key:
            return st
    for st in FULL_WORKFLOW_STAGES:
        if st["id"] == key or st["phase_group"] == key:
            return copy.deepcopy(st)
    return copy.deepcopy(FULL_WORKFLOW_STAGES[0])


def _collect_telemetry(db, store_root: Path | str | None = None, *, fast: bool = False) -> dict:
    telem = {
        "sources_enabled": 0,
        "sources_total": 0,
        "docs_total": 0,
        "feishu_ready": False,
        "pending_candidates": 0,
        "active_goals": 0,
        "running_tasks": 0,
        "done_tasks": 0,
        "tips_active": 0,
        "tips_trial": 0,
        "workflows_count": 0,
        "learn_lines": 0,
    }
    if db is None:
        return telem
    try:
        telem["sources_total"] = int(db.execute("SELECT count(*) FROM sources").fetchone()[0])
        telem["sources_enabled"] = int(db.execute("SELECT count(*) FROM sources WHERE enabled=1").fetchone()[0])
        telem["docs_total"] = int(db.execute("SELECT count(*) FROM knowledge_sources WHERE enabled=1").fetchone()[0])
        telem["pending_candidates"] = int(db.execute("SELECT count(*) FROM candidates WHERE status='pending' AND archived_at=0").fetchone()[0])
        telem["active_goals"] = int(db.execute("SELECT count(*) FROM goals WHERE status!='archived'").fetchone()[0])
        telem["running_tasks"] = int(db.execute("SELECT count(*) FROM tasks WHERE status!='done' AND archived_at=0").fetchone()[0])
        telem["done_tasks"] = int(db.execute("SELECT count(*) FROM tasks WHERE status='done'").fetchone()[0])
        telem["tips_active"] = int(db.execute("SELECT count(*) FROM tips WHERE state='active'").fetchone()[0])
        telem["tips_trial"] = int(db.execute("SELECT count(*) FROM tips WHERE state='trial'").fetchone()[0])
        telem["workflows_count"] = int(db.execute("SELECT count(*) FROM workflows WHERE archived=0").fetchone()[0])
        telem["learn_lines"] = int(db.execute("SELECT count(*) FROM lines WHERE learn=1").fetchone()[0])
    except Exception:
        pass
    if store_root and not fast:
        try:
            from . import ceo_channels
            f_st = ceo_channels.feishu_auth_status(store_root, verify_network=False)
            telem["feishu_ready"] = bool(f_st.get("ready"))
        except Exception:
            pass
    elif store_root:
        cred_file = Path(store_root) / "feishu_credentials.json"
        telem["feishu_ready"] = cred_file.is_file()
    telem["channels_connected"] = bool(telem.get("sources_enabled") or telem.get("feishu_ready"))
    return telem


def get_autopilot_digest(db, store_root: Path | str | None = None) -> dict:
    """Return compact quiet-run summary for Today / Key Decisions view."""
    stored = _load_stored_hub(db)
    cfg = normalize_workflow_hub(stored, None)
    telem = _collect_telemetry(db, store_root, fast=True)
    since = now() - 86400
    digest = {
        "autopilot_mode": cfg.get("autopilot_mode") or "checkpoint",
        "channels_connected": bool(telem.get("channels_connected")),
        "done_24h": 0,
        "running_tasks": int(telem.get("running_tasks") or 0),
        "active_goals": int(telem.get("active_goals") or 0),
        "schedule_runs_24h": 0,
        "workflow_runs_24h": 0,
        "pending_gates": 0,
    }
    if db is None:
        return digest
    try:
        digest["done_24h"] = int(db.execute(
            "SELECT count(*) FROM tasks WHERE status='done' AND updated>=?", (since,)
        ).fetchone()[0])
    except Exception:
        pass
    try:
        digest["schedule_runs_24h"] = int(db.execute(
            "SELECT count(*) FROM schedule_runs WHERE started_at>=?", (since,)
        ).fetchone()[0])
    except Exception:
        pass
    try:
        digest["workflow_runs_24h"] = int(db.execute(
            "SELECT count(*) FROM my_workflow_runs WHERE started_at>=?", (since,)
        ).fetchone()[0])
        digest["pending_gates"] = int(db.execute(
            "SELECT count(*) FROM my_workflow_runs WHERE status='waiting_gate'"
        ).fetchone()[0])
    except Exception:
        pass
    return digest


def get_workflow_hub(db, store_root: Path | str | None = None, *, fast: bool = False, prov_state: dict | None = None) -> dict:
    """Return full normalized 7-stage Workflow Hub state plus runtime telemetry and skills."""
    if isinstance(prov_state, dict) and isinstance(prov_state.get("routing"), dict):
        routing_policy = prov_state["routing"]
    else:
        routing_policy = providers.get_routing_policy(db) if db is not None else {}
    stored = _load_stored_hub(db)
    cfg = normalize_workflow_hub(stored, routing_policy=routing_policy)

    recent_tips = []
    recent_workflows = []
    avail_skills = []
    if db is not None:
        try:
            recent_tips = [
                {"id": r["id"], "line": r["line"], "flow": r["flow"], "advice": r["advice"], "state": r["state"]}
                for r in db.execute(
                    "SELECT id, line, flow, advice, state FROM tips WHERE state IN ('active','trial') ORDER BY rowid DESC LIMIT 6"
                ).fetchall()
            ]
        except Exception:
            pass
        try:
            recent_workflows = [
                {"id": r["id"], "line": r["line"], "name": r["name"], "flow": r["flow"], "agent": r["agent"]}
                for r in db.execute(
                    "SELECT id, line, name, flow, agent FROM workflows WHERE archived=0 ORDER BY rowid DESC LIMIT 6"
                ).fetchall()
            ]
        except Exception:
            pass
        if not fast:
            try:
                from . import skills
                sk_res = skills.discover_ecosystem_skills(db)
                for it in (sk_res.get("items") or [])[:500]:
                    name = _clean_text(it.get("name") or it.get("id") or "", 48)
                    sid = _clean_text(it.get("id") or name, 64)
                    desc = _clean_text(it.get("description") or "", 120)
                    if sid:
                        avail_skills.append({
                            "id": sid,
                            "slug": _clean_text(it.get("slug") or sid, 64),
                            "name": name or sid,
                            "summary": desc,
                            "description": desc,
                            "sources": list(it.get("sources") or []),
                        })
            except Exception:
                avail_skills = []

    telem = _collect_telemetry(db, store_root, fast=fast)
    return {
        **cfg,
        "autopilot_modes": list(AUTOPILOT_MODE_META),
        "channels_connected": bool(telem.get("channels_connected")),
        "phase_meta": PHASE_GROUP_META,
        "telemetry": telem,
        "recent_tips": recent_tips,
        "recent_workflows": recent_workflows,
        "available_skills": avail_skills,
        "skills_loaded": not fast,
        "templates": list_workflow_templates(),
        "scenarios": [{"id": k, "label": v["label"], "sample": v["sample"]} for k, v in SCENARIO_SAMPLES.items()],
    }


def _sync_mid_stages_to_routing(db, store_root: Path | str | None, norm: dict) -> None:
    mid = [st for st in norm["stages"] if st["phase_group"] in ("plan", "execute", "review")][:8]
    if not mid:
        return
    routing_stages = []
    for st in mid:
        role = st["phase_group"]
        st_agent = st["agent"]
        st_mp = (
            providers.compact_model_params(st.get("model_params"))
            if (st_agent != "auto" and not st_agent.startswith("cli:"))
            else {}
        )
        routing_stages.append({
            "id": st["id"],
            "name": st["label"][:32],
            "role": role,
            "role_label": PHASE_GROUP_META[role]["label"],
            "duty": st["prompt"][:300],
            "agent": st_agent,
            "skill_mode": st.get("skill_mode") or "auto",
            "skills": list(st.get("skills") or [])[:8],
            "model_params": st_mp,
        })
    cur_routing = providers.get_routing_policy(db)
    has_non_auto = any(s["agent"] != "auto" or bool(s["model_params"]) for s in routing_stages)
    is_custom_len = len(routing_stages) != 3
    patch = {"stages": routing_stages}
    if has_non_auto or is_custom_len:
        patch["mode"] = "role"
    elif cur_routing.get("mode"):
        patch["mode"] = cur_routing["mode"]
    providers.save_routing_policy(db, store_root, patch)


def save_workflow_hub(db, store_root: Path | str | None, payload: dict) -> dict:
    """Validate, persist Workflow Hub config, and sync execution stages with providers.routing."""
    if not isinstance(payload, dict):
        raise Problem("工作流参数格式无效", 400)
    if payload.get("reset"):
        db.execute("DELETE FROM meta WHERE key=?", (WORKFLOW_HUB_KEY,))
        providers.save_routing_policy(db, store_root, {"reset_stages": True})
        return get_workflow_hub(db, store_root)

    routing_policy = providers.get_routing_policy(db)
    effective_payload = dict(payload)
    if "stages" not in effective_payload and "autopilot_mode" in effective_payload:
        cur_cfg = normalize_workflow_hub(_load_stored_hub(db), routing_policy=routing_policy)
        effective_payload = {**cur_cfg, **effective_payload}
    elif "autopilot_mode" not in effective_payload:
        prev = _load_stored_hub(db)
        if isinstance(prev, dict) and prev.get("autopilot_mode") in AUTOPILOT_MODES:
            effective_payload["autopilot_mode"] = prev["autopilot_mode"]
    norm = normalize_workflow_hub(effective_payload, routing_policy=routing_policy, strict=True)
    norm["updated_at"] = now()
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (WORKFLOW_HUB_KEY, json.dumps(norm, ensure_ascii=False)),
    )
    _sync_mid_stages_to_routing(db, store_root, norm)
    return get_workflow_hub(db, store_root)


def _agent_candidates_catalog(db, store_root: Path | str | None) -> list[tuple[str, str, list[str]]]:
    entries: list[tuple[str, str, list[str]]] = [
        ("auto", "自动智能调度", ["自动", "auto", "智能调度", "默认"]),
        ("codex", "Codex", ["codex", "openai cli"]),
        ("claude", "Claude Code", ["claude", "claude code", "claudecode"]),
        ("antigravity", "Antigravity", ["antigravity", "agy"]),
        ("gemini", "Gemini CLI", ["gemini cli", "gemini-cli"]),
        ("deepseek", "DeepSeek", ["deepseek"]),
        ("grokbot", "Grok Bot", ["grokbot", "grok bot"]),
    ]
    if db is not None:
        prov = providers.list_providers(db, store_root)
        for p in prov.get("items") or []:
            pid = p["id"]
            lbl = p.get("label") or pid
            aliases = [lbl.lower(), pid.lower(), f"model:{pid}".lower()]
            if pid == "gemini":
                aliases.append("gemini")
            elif pid == "openai":
                aliases.append("openai")
            elif pid == "anthropic":
                aliases.append("anthropic")
            elif pid == "qwen":
                aliases.extend(["qwen", "千问", "通义"])
            entries.append((f"model:{pid}", f"{lbl} 模型", aliases))
            for pm in p.get("pinned_models") or []:
                entries.append((f"model:{pid}:{pm}", f"{lbl}·{pm}", [pm.lower(), f"{pid}:{pm}".lower()]))
        for ca in prov.get("custom_agents") or []:
            entries.append((ca["id"], ca["name"], [ca["name"].lower(), ca["id"].lower()]))
    return entries


def _detect_agent_in_clause(clause: str, catalog: list[tuple[str, str, list[str]]]) -> tuple[str, str] | None:
    low = clause.lower()
    # Check custom/pinned models & specific aliases before generic words
    best: tuple[int, str, str] | None = None
    for spec, label, aliases in catalog:
        for al in aliases:
            if not al:
                continue
            hit = False
            if re.search(r"^[a-z0-9_.:-]+$", al):
                hit = bool(re.search(rf"(?<![a-z0-9_]){re.escape(al)}(?![a-z0-9_])", low))
            else:
                hit = al in low
            if hit:
                score = len(al) + (10 if ":" in spec else 0)
                if best is None or score > best[0]:
                    best = (score, spec, label)
    return (best[1], best[2]) if best else None


def _match_stage_indices(clause: str, stages: list[dict]) -> list[int]:
    low = clause.lower()
    matched: list[int] = []
    # Explicit "第 N 环 / 第 N 步"
    cn_nums = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    for m in re.finditer(r"第\s*([1-9]|1[0-2]|[一二三四五六七八九])\s*(?:环|步|节点|阶段)", clause):
        tok = m.group(1)
        idx = (cn_nums.get(tok) or int(tok)) - 1
        if 0 <= idx < len(stages) and idx not in matched:
            matched.append(idx)
    if matched:
        return matched

    keyword_groups = {
        "ingest": ("消息接收", "接收", "信息源", "外部源", "飞书接入", "采集", "入口"),
        "triage": ("加工处理", "加工", "清洗", "去噪", "提炼", "分拣"),
        "goal": ("目标定制", "目标", "okr", "对齐目标"),
        "plan": ("任务拆解", "拆解", "思考", "规划", "方案"),
        "execute": ("任务执行", "执行", "交付", "开发", "实施"),
        "review": ("自动验收", "验收", "复核", "核验", "审查", "质检"),
        "distill": ("经验沉淀", "沉淀复用", "沉淀", "复盘", "经验", "复用", "学习"),
    }
    for idx, st in enumerate(stages):
        lbl_low = st["label"].lower()
        if lbl_low and lbl_low in low:
            matched.append(idx)
            continue
        for kw in keyword_groups.get(st["phase_group"], ()):
            if kw in low:
                matched.append(idx)
                break
    return matched


def plan_workflow_from_prompt(db, store_root: Path | str | None, data: dict) -> dict:
    """Interpret natural-language Workflow Architect instructions into previewable config diff."""
    if not isinstance(data, dict):
        raise Problem("参数格式无效", 400)
    message = _clean_text(data.get("message") or "", 1500)
    if not message:
        raise Problem("请先输入想调整的 Workflow 指令", 400)

    draft = data.get("draft_config")
    base = normalize_workflow_hub(draft, providers.get_routing_policy(db)) if isinstance(draft, dict) else get_workflow_hub(db, store_root, fast=True)
    proposed = copy.deepcopy({k: base[k] for k in ("version", "template_id", "name", "architect_note", "stages", "edges", "updated_at") if k in base})
    proposed["template_id"] = ""
    stages = proposed["stages"]
    edges = proposed.setdefault("edges", _default_edges_for_stages(stages))
    catalog = _agent_candidates_catalog(db, store_root)
    skill_catalog: list[dict] = []
    if db is not None:
        try:
            from . import skills
            skill_catalog = list((skills.discover_ecosystem_skills(db) or {}).get("items") or [])
        except Exception:
            skill_catalog = []
    changes: list[dict] = []

    def _detect_skills_in_clause(clause_txt: str) -> list[dict]:
        low_c = clause_txt.lower()
        hits: list[dict] = []
        seen_sk: set[str] = set()
        for sk in skill_catalog:
            sid = str(sk.get("id") or sk.get("slug") or "").strip()
            sname = str(sk.get("name") or sid).strip()
            if not sid or sid in seen_sk:
                continue
            for tok in (sid.lower(), sname.lower()):
                if len(tok) < 3:
                    continue
                if re.search(r"^[a-z0-9_.-]+$", tok):
                    matched_tok = bool(re.search(rf"(?<![a-z0-9_.-]){re.escape(tok)}(?![a-z0-9_.-])", low_c))
                else:
                    matched_tok = tok in low_c
                if matched_tok:
                    seen_sk.add(sid)
                    hits.append({"id": sid, "name": sname})
                    break
            if len(hits) >= 8:
                break
        return hits

    clauses = [c.strip() for c in re.split(r"[，,；;。]+|\s*(?:然后|并且|同时|另外)\s*", message) if c.strip()]
    if not clauses:
        clauses = [message]

    for clause in clauses:
        low = clause.lower()
        # 1. Check add-stage request: e.g. "加一个 安全审查 环节用 DeepSeek"
        add_m = re.search(
            r"(?:新增|增加|添加|加|插入)\s*(?:[一1]\s*个\s*)?[「\"']?([A-Za-z0-9\u4e00-\u9fff·_-]{2,20})[」\"']?\s*(?:环节|步骤|节点)?",
            clause,
        )
        if add_m and len(stages) < 12:
            raw_name = re.sub(r"(?:环节|步骤|节点)$", "", add_m.group(1)).strip()
            if raw_name and not any(st["label"] == raw_name for st in stages):
                role_hint = "execute"
                if any(k in raw_name for k in ("审", "检", "验", "测", "核", "安")):
                    role_hint = "review"
                elif any(k in raw_name for k in ("研", "规", "拆", "构", "设")):
                    role_hint = "plan"
                elif any(k in raw_name for k in ("沉", "复", "学", "结")):
                    role_hint = "distill"
                elif any(k in raw_name for k in ("接", "采", "收")):
                    role_hint = "ingest"
                elif any(k in raw_name for k in ("洗", "噪", "整", "拣")):
                    role_hint = "triage"
                elif any(k in raw_name for k in ("标", "okr")):
                    role_hint = "goal"
                agent_hit = _detect_agent_in_clause(clause, catalog)
                new_agent = agent_hit[0] if agent_hit else "auto"
                new_label = agent_hit[1] if agent_hit else "自动智能调度"
                new_id = f"custom_{len(stages) + 1}_{re.sub(r'[^a-z0-9]', '', role_hint)[:6]}"
                new_stage = {
                    "id": new_id,
                    "label": raw_name[:24],
                    "phase_group": role_hint,
                    "optional": True,
                    "enabled": True,
                    "ingest_mode": "hybrid",
                    "agent": new_agent,
                    "model_params": {},
                    "gate": "auto",
                    "prompt": f"围绕「{raw_name[:24]}」独立开展工作并在交付流转中给出清晰结论。",
                    "skill_mode": "auto",
                    "skills": [],
                    "custom": True,
                }
                insert_idx = next((i + 1 for i, s in enumerate(stages) if s["phase_group"] == role_hint), max(1, len(stages) - 1))
                new_stage["pos"] = _default_stage_pos(insert_idx, len(stages) + 1)
                prev_id = stages[insert_idx - 1]["id"] if insert_idx > 0 else ""
                next_id = stages[insert_idx]["id"] if insert_idx < len(stages) else ""
                stages.insert(insert_idx, new_stage)
                if prev_id and next_id:
                    edges[:] = [e for e in edges if not (e["from"] == prev_id and e["to"] == next_id)]
                if prev_id:
                    edges.append({"id": f"e_{prev_id}_{new_id}"[:48], "from": prev_id, "to": new_id})
                if next_id:
                    edges.append({"id": f"e_{new_id}_{next_id}"[:48], "from": new_id, "to": next_id})
                changes.append({
                    "stage_id": new_id,
                    "stage_label": new_stage["label"],
                    "action": "add_stage",
                    "summary": f"新增环节「{new_stage['label']}」· 指派 {new_label}",
                })
                continue

        # 2. Manual-only ingest shortcut
        if any(k in low for k in ("仅手动", "不接外部", "不用飞书", "手动交办入口", "不挂外部")):
            for st in stages:
                if st["phase_group"] == "ingest":
                    st["enabled"] = True
                    st["ingest_mode"] = "manual_only"
                    changes.append({
                        "stage_id": st["id"],
                        "stage_label": st["label"],
                        "action": "ingest_mode",
                        "summary": "切换第 1 环为「仅手动交办」（旁路外部消息源）",
                    })
                    break

        targets = _match_stage_indices(clause, stages)
        agent_hit = _detect_agent_in_clause(clause, catalog)
        disable_hit = any(k in low for k in ("关闭", "停用", "跳过", "不用第", "禁用")) and "手动" not in low
        enable_hit = any(k in low for k in ("开启", "启用", "打开", "恢复"))
        confirm_hit = any(k in low for k in ("人工确认", "人工拍板", "待确认", "需确认"))
        auto_gate_hit = any(k in low for k in ("自动推进", "自动流转", "免确认", "直通"))
        prompt_m = re.search(r"(?:提示词|职责|指令|要求)\s*(?:设为|改为|写成|为|:|：)\s*[「\"']?([^」\"']{4,300})[」\"']?", clause)
        mentions_skill_kw = any(k in low for k in ("skill", "技能", "挂载", "必用"))
        skill_hits = _detect_skills_in_clause(clause) if (mentions_skill_kw or skill_catalog) else []
        skill_auto_hit = mentions_skill_kw and not skill_hits and any(k in low for k in ("自动", "按需", "默认"))
        skill_off_hit = mentions_skill_kw and not skill_hits and any(k in low for k in ("不挂载", "清空", "关闭skill", "禁用skill", "不用skill", "取消挂载"))

        # Conditional dispatch rule: e.g. "前端页面给 Claude" / "后端接口由 Codex 处理" / "涉及数据库改表由 deepseek 跑"
        cond_rule_m = re.search(
            r"^(?:如果|若|当|涉及|遇到|针对)?\s*(.+?)\s*(?:类|任务|需求|场景)?\s*(?:优先|固定|统一)?\s*(?:交给|指派给|派给|给|用|由|走)\s*(.+)$",
            clause,
        )
        if cond_rule_m and agent_hit and not any(k in low for k in ("第", "整条", "全部", "所有")):
            when_raw = re.sub(r"^(?:拆解后|执行时|在执行阶段)?(?:如果|若|当|涉及|遇到|针对)?", "", cond_rule_m.group(1)).strip("「」\"'：: ")
            # Exclude bare stage names like "任务拆解" or "自动验收"
            if len(when_raw) >= 2 and not any(st["label"] in when_raw for st in stages) and not any(w == when_raw for w in ("任务拆解", "任务执行", "自动验收", "加工处理")):
                exec_st = next((s for s in stages if s["phase_group"] == "execute"), None)
                if exec_st is not None:
                    rules = list(exec_st.get("dispatch_rules") or [])
                    existing = next((r for r in rules if r.get("when") == when_raw), None)
                    req_app = any(k in low for k in ("阻断", "审批", "确认", "拦截"))
                    if existing:
                        existing["agent"] = agent_hit[0]
                        existing["require_approval"] = existing.get("require_approval") or req_app
                    elif len(rules) < 6:
                        rules.append({
                            "id": f"rule_{len(rules) + 1}",
                            "when": when_raw[:120],
                            "agent": agent_hit[0],
                            "model_params": {},
                            "require_approval": req_app,
                        })
                    exec_st["dispatch_rules"] = rules
                    changes.append({
                        "stage_id": exec_st["id"],
                        "stage_label": exec_st["label"],
                        "action": "dispatch_rule",
                        "summary": f"「{exec_st['label']}」新增条件分流：{when_raw[:24]} → {agent_hit[1]}",
                    })
                    continue

        # Parallel dispatch toggle
        if any(k in low for k in ("并行", "拆分子单", "同时跑")):
            exec_st = next((s for s in stages if s["phase_group"] == "execute"), None)
            if exec_st is not None:
                exec_st["parallel_dispatch"] = True
                changes.append({
                    "stage_id": exec_st["id"],
                    "stage_label": exec_st["label"],
                    "action": "parallel_dispatch",
                    "summary": f"「{exec_st['label']}」开启多条件命中并行拆单",
                })

        # Automatic pre-execution blocking guardrails
        if any(k in low for k in ("阻断", "拦截", "人工审批", "红线")) and not any(k in low for k in ("打回", "上限")):
            matched_presets = [
                preset for preset, kws in _GUARDRAIL_KEYWORDS.items()
                if any(kw in low for kw in kws)
            ]
            custom_guard = ""
            if not matched_presets:
                gm = re.search(r"(?:涉及|遇到|命中|包含)\s*([^，,；;。]{2,28}?)\s*(?:时|自动|就)?(?:阻断|拦截|审批)", clause)
                if gm:
                    custom_guard = gm.group(1).strip("「」\"' ")
            guard_items = matched_presets or ([custom_guard] if custom_guard else [])
            if guard_items:
                target_sts = [stages[i] for i in targets] if targets else [s for s in stages if s["phase_group"] == "execute"][:1]
                for st in target_sts:
                    g_obj = dict(st.get("guardrails") or _normalize_guardrails({}, st["phase_group"]))
                    pre_list = list(g_obj.get("pre_block_rules") or [])
                    added_g: list[str] = []
                    for gi in guard_items:
                        if gi and gi not in pre_list and len(pre_list) < 8:
                            pre_list.append(gi)
                            added_g.append(gi)
                    g_obj["pre_block_rules"] = pre_list
                    st["guardrails"] = g_obj
                    if added_g:
                        changes.append({
                            "stage_id": st["id"],
                            "stage_label": st["label"],
                            "action": "guardrail",
                            "summary": f"「{st['label']}」新增事前阻断红线：{'、'.join(added_g)}",
                        })

        # Review stage independent reviewer / max reject loops
        if any(k in low for k in ("独立验收", "独立复核", "换引擎验收", "不同引擎")):
            rev_st = next((s for s in stages if s["phase_group"] == "review"), None)
            if rev_st is not None:
                g_obj = dict(rev_st.get("guardrails") or _normalize_guardrails({}, "review"))
                g_obj["independent_reviewer"] = True
                rev_st["guardrails"] = g_obj
                changes.append({
                    "stage_id": rev_st["id"],
                    "stage_label": rev_st["label"],
                    "action": "guardrail",
                    "summary": f"「{rev_st['label']}」开启独立复核（自动避开执行同引擎）",
                })
        loop_m = re.search(r"(?:打回|返工)\s*(?:上限|最多)?\s*([1-5])\s*次", clause)
        if loop_m:
            rev_st = next((s for s in stages if s["phase_group"] == "review"), None)
            if rev_st is not None:
                g_obj = dict(rev_st.get("guardrails") or _normalize_guardrails({}, "review"))
                g_obj["auto_reject"] = True
                g_obj["max_reject_loops"] = int(loop_m.group(1))
                rev_st["guardrails"] = g_obj
                changes.append({
                    "stage_id": rev_st["id"],
                    "stage_label": rev_st["label"],
                    "action": "guardrail",
                    "summary": f"「{rev_st['label']}」设连续打回 {loop_m.group(1)} 次自动阻断转人工",
                })

        if not targets and (agent_hit or skill_hits or skill_auto_hit or skill_off_hit) and any(k in low for k in ("全部", "所有", "全链路", "默认都")):
            targets = list(range(len(stages)))

        for tidx in targets:
            st = stages[tidx]
            if disable_hit and not mentions_skill_kw:
                st["enabled"] = False
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "toggle", "summary": f"停用/旁路环节「{st['label']}」"})
            elif enable_hit and not mentions_skill_kw:
                st["enabled"] = True
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "toggle", "summary": f"启用环节「{st['label']}」"})

            if agent_hit:
                if st.get("agent") != agent_hit[0]:
                    st["model_params"] = {}
                st["agent"] = agent_hit[0]
                st["enabled"] = True
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "agent", "summary": f"「{st['label']}」插拔为 {agent_hit[1]}"})

            if confirm_hit:
                st["gate"] = "confirm"
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "gate", "summary": f"「{st['label']}」设流转前人工确认"})
            elif auto_gate_hit:
                st["gate"] = "auto"
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "gate", "summary": f"「{st['label']}」设自动流转"})

            if skill_off_hit:
                st["skill_mode"] = "off"
                st["skills"] = []
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "skill_mode", "summary": f"「{st['label']}」设为不挂载 Skills"})
            elif skill_auto_hit:
                st["skill_mode"] = "auto"
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "skill_mode", "summary": f"「{st['label']}」设为自动按需匹配 Skills"})
            elif skill_hits:
                cur_sk = list(st.get("skills") or [])
                added_names: list[str] = []
                for sk_hit in skill_hits:
                    if sk_hit["id"] not in cur_sk and len(cur_sk) < 8:
                        cur_sk.append(sk_hit["id"])
                        added_names.append(sk_hit["name"])
                st["skill_mode"] = "pin"
                st["skills"] = cur_sk
                lbl_s = "、".join(added_names) if added_names else "、".join(s["name"] for s in skill_hits)
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "skills", "summary": f"「{st['label']}」固定挂载必用 Skill：{lbl_s}"})

            if prompt_m:
                new_p = prompt_m.group(1).strip()
                st["prompt"] = new_p
                changes.append({"stage_id": st["id"], "stage_label": st["label"], "action": "prompt", "summary": f"更新「{st['label']}」职责指令：{new_p[:36]}"})

    if not changes:
        return {
            "ok": True,
            "reply": "未识别到具体环节或 Agent 变更。试试说：「第 1 环仅手动交办，第 4 环用 Claude Code 拆解，第 5 环用 Codex 执行，新增安全审计环节」。",
            "changes": [],
            "proposed_config": proposed,
        }

    proposed["architect_note"] = message[:240]
    summary_txt = "；".join(c["summary"] for c in changes[:5]) + ("…" if len(changes) > 5 else "")
    return {
        "ok": True,
        "reply": f"已生成 {len(changes)} 项编排变更：{summary_txt}",
        "changes": changes,
        "proposed_config": proposed,
    }


def _agent_label(spec: str, cfg_map: dict[str, str]) -> str:
    if spec in cfg_map:
        return cfg_map[spec]
    return providers._ROUTING_LABELS.get(spec, spec)


def simulate_workflow_hub(db, store_root: Path | str | None, data: dict) -> dict:
    """Simulate a signal flowing end-to-end across all stages without mutating runtime tables."""
    if not isinstance(data, dict):
        raise Problem("试跑参数格式无效", 400)
    scenario = str(data.get("scenario") or "feishu_req").strip()
    sc_def = SCENARIO_SAMPLES.get(scenario) or SCENARIO_SAMPLES["feishu_req"]
    sample = _clean_text(data.get("sample") or sc_def["sample"], 1200) or sc_def["sample"]

    draft = data.get("draft_config")
    hub = normalize_workflow_hub(draft, providers.get_routing_policy(db)) if isinstance(draft, dict) else get_workflow_hub(db, store_root, fast=True)
    telem = _collect_telemetry(db, store_root, fast=True) if db is not None else {}

    cfg = providers._load_config(db) if db is not None else {}
    full_map, _ = providers._routing_agent_display_map(cfg, {})

    smart_sim = None
    if db is not None:
        try:
            smart_sim = smart_routing.simulate_routing(db, store_root, sample, has_attachments=False)
        except Exception:
            smart_sim = None

    preview_map = {
        "ingest": lambda st: (
            "来自主对话/快速交办入口的直接指令"
            if st.get("ingest_mode") == "manual_only"
            else (
                f"从 {max(1, telem.get('sources_enabled', 0))} 个启用信源 / 直接交办捕获原始输入"
            ),
            f"标准化原始信号（{len(sample)} 字）：「{sample[:42]}{'…' if len(sample) > 42 else ''}」",
        ),
        "triage": lambda st: (
            "标准化原始信号与近期历史上下文",
            "过滤闲聊噪声，提取标题、交付物与可执行验收标准（等待人工拍板或直接放行）",
        ),
        "goal": lambda st: (
            "已提炼的待办/候选事项",
            f"已关联组织线目标（现有 {telem.get('active_goals', 0)} 项活跃目标）并补全衡量口径",
        ),
        "plan": lambda st: (
            "对齐目标的正式任务单",
            "只读扫描相关上下文与依赖，产出分步计划与前置检查清单",
        ),
        "execute": lambda st: (
            "分步实施计划",
            "调用工具链/模型完成代码改动或文稿产物并运行本地校验",
        ),
        "review": lambda st: (
            "待验收交付物与运行证据",
            "逐条核对验收标准并校验产物完整性，通过后进入交付确认",
        ),
        "distill": lambda st: (
            "已交付结果与过程轨迹",
            f"自动沉淀检查项与可复用模板（当前累计 {telem.get('tips_active', 0) + telem.get('tips_trial', 0)} 条经验规则）",
        ),
    }

    steps: list[dict] = []
    for idx, st in enumerate(hub["stages"], start=1):
        pg = st["phase_group"]
        enabled = bool(st.get("enabled", True))
        assigned = st.get("agent") or "auto"
        eff_agent = assigned
        eff_mp = dict(st.get("model_params") or {})
        eval_res = evaluate_stage_dispatch(st, sample) if enabled else {
            "matched_rules": [],
            "selected_agent": "",
            "selected_model_params": {},
            "parallel_targets": [],
            "blocked": False,
            "block_reasons": [],
        }
        if enabled and eval_res.get("selected_agent"):
            eff_agent = eval_res["selected_agent"]
            eff_mp = eval_res.get("selected_model_params") or eff_mp
        elif enabled and assigned == "auto" and smart_sim:
            if pg == "plan":
                eff_agent = smart_sim.get("planner") or "auto"
            elif pg == "execute":
                eff_agent = smart_sim.get("executor") or "auto"
            elif pg == "review":
                eff_agent = smart_sim.get("reviewer") or "auto"
        inp, out = preview_map.get(pg, preview_map["execute"])(st)
        if not enabled:
            out = f"已配置旁路跳过「{st['label']}」，直接传递上游上下文至下一环"
        elif eval_res.get("blocked"):
            reasons = "、".join(eval_res["block_reasons"])
            out = f"触发自动阻断（命中：{reasons}）→ 挂起等待手机/桌面审批放行"
        elif eval_res.get("matched_rules"):
            top_rule = eval_res["matched_rules"][0]
            par_note = f"；同时命中 {len(eval_res['parallel_targets'])} 条可并行子分支" if len(eval_res.get("parallel_targets") or []) >= 2 else ""
            out = f"命中分流「{top_rule.get('when', '')[:24]}」→ 指派 {_agent_label(eff_agent, full_map)}{par_note}"
        elif pg == "review" and (st.get("guardrails") or {}).get("independent_reviewer"):
            out = f"独立核验交付物与证据（打回上限 {(st.get('guardrails') or {}).get('max_reject_loops', 3)} 次）"
        steps.append({
            "index": idx,
            "id": st["id"],
            "label": st["label"],
            "phase_group": pg,
            "enabled": enabled,
            "status": "blocked" if eval_res.get("blocked") else ("active" if enabled else "bypassed"),
            "agent": eff_agent,
            "agent_label": _agent_label(eff_agent, full_map),
            "model_params": eff_mp,
            "gate": st.get("gate") or "auto",
            "ingest_mode": st.get("ingest_mode") or "hybrid",
            "skill_mode": st.get("skill_mode") or "auto",
            "skills": list(st.get("skills") or []),
            "matched_rules": [{"id": r.get("id"), "when": r.get("when"), "agent": r.get("agent")} for r in (eval_res.get("matched_rules") or [])],
            "parallel_targets": list(eval_res.get("parallel_targets") or []),
            "blocked": bool(eval_res.get("blocked")),
            "block_reasons": list(eval_res.get("block_reasons") or []),
            "independent_reviewer": bool((st.get("guardrails") or {}).get("independent_reviewer")),
            "input_summary": inp,
            "output_preview": out,
            "prompt_hint": (st.get("prompt") or "")[:96],
        })

    active_count = sum(1 for s in steps if s["enabled"])
    blocked_count = sum(1 for s in steps if s.get("blocked"))
    routed_count = sum(1 for s in steps if s.get("matched_rules"))
    sum_parts = [f"全链路 {len(steps)} 环（{active_count} 环激活 · {len(steps) - active_count} 环旁路"]
    if routed_count:
        sum_parts.append(f"{routed_count} 环命中分流")
    if blocked_count:
        sum_parts.append(f"{blocked_count} 环触发自动阻断")
    return {
        "ok": True,
        "scenario": scenario,
        "sample": sample,
        "summary": " · ".join(sum_parts) + "）试跑完成",
        "blocked_count": blocked_count,
        "routed_count": routed_count,
        "steps": steps,
    }


def discover_local_ecosystem(
    db,
    store_root: Path | str | None,
    *,
    home_dir: Path | str | None = None,
    scan_result: dict | None = None,
) -> dict:
    """Read-only authorization scan across built-in CLIs, ecosystem CLIs (Hermes/Pi/OpenClaw/etc.), models, and Skills."""
    from . import custom_agents, skills

    prov = providers.list_providers(db, store_root)
    builtin_agents = [
        {
            "id": c["id"],
            "label": c.get("label") or c["id"],
            "installed": bool(c.get("installed")),
            "enabled": bool(c.get("enabled")),
            "path": c.get("path") or "",
            "desc": c.get("desc") or "",
            "model": c.get("model") or "",
            "local_default_model": c.get("local_default_model") or "",
            "local_default_effort": c.get("local_default_effort") or "",
            "local_default_speed": c.get("local_default_speed") or "",
            "effort": c.get("effort") or "",
            "speed": c.get("speed") or "",
            "context_window": c.get("context_window") or "",
            "capabilities": dict(c.get("capabilities") or {}),
            "models": list(c.get("models") or []),
            "supports_model_select": bool(c.get("supports_model_select")),
            "supports_model_refresh": bool(c.get("supports_model_refresh")),
        }
        for c in (prov.get("cli_agents") or [])
    ]

    scan = scan_result if isinstance(scan_result, dict) else custom_agents.scan_local_agent_candidates(db)
    eco_agents = sorted(
        scan.get("agents") or [],
        key=lambda a: (not bool(a.get("installed")), not bool(a.get("already_added")), str(a.get("name") or "")),
    )

    models = [
        {
            "id": m["id"],
            "agent_id": m.get("agent_id") or f"model:{m['id']}",
            "label": m.get("label") or m["id"],
            "ready": bool(m.get("ready")),
            "worker_enabled": bool(m.get("worker_enabled")),
            "model": m.get("model") or "",
            "models": list(m.get("models") or []),
            "pinned_models": list(m.get("pinned_models") or []),
            "effort": m.get("effort") or "",
            "speed": m.get("speed") or "",
            "context_window": m.get("context_window") or "",
            "capabilities": dict(m.get("capabilities") or {}),
        }
        for m in (prov.get("items") or [])
        if m.get("manually_configured")
    ]

    sk = skills.discover_ecosystem_skills(db, home_dir=home_dir)
    return {
        "ok": True,
        "builtin_agents": builtin_agents,
        "ecosystem_agents": eco_agents,
        "supported_probe_count": len(custom_agents.KNOWN_CLI_PROBES),
        "local_models": scan.get("local_models") or [],
        "models": models,
        "skills": sk,
    }


def apply_discovered_ecosystem(db, store_root: Path | str | None, data: dict) -> dict:
    """Explicitly apply user-selected agents/models and workflow graph after authorization."""
    from . import custom_agents

    if not isinstance(data, dict):
        raise Problem("应用参数格式无效", 400)

    builtin_ids = [str(x).strip().lower() for x in (data.get("builtin_ids") or []) if str(x).strip()]
    builtin_configs = data.get("builtin_configs") if isinstance(data.get("builtin_configs"), dict) else {}
    for bid in builtin_ids:
        if bid in ("codex", "claude", "antigravity", "gemini", "grokbot"):
            cli_payload: dict = {"agent": bid, "enabled": True}
            bcfg = builtin_configs.get(bid)
            if isinstance(bcfg, dict) and bid != "grokbot":
                for fkey in ("model", "effort", "speed", "context_window"):
                    if fkey in bcfg and bcfg[fkey] is not None:
                        cli_payload[fkey] = str(bcfg[fkey]).strip()
            providers.save_cli_settings(db, store_root, cli_payload)

    disable_builtins = [str(x).strip().lower() for x in (data.get("disable_builtin_ids") or []) if str(x).strip()]
    for bid in disable_builtins:
        if bid in ("codex", "claude", "antigravity", "gemini", "grokbot") and bid not in builtin_ids:
            providers.save_cli_settings(db, store_root, {"agent": bid, "enabled": False})

    eco_specs = data.get("ecosystem_agents") or []
    for item in eco_specs[:20]:
        if isinstance(item, dict) and (item.get("slug") or item.get("command")):
            custom_agents.save_custom_agent(
                db,
                {
                    "slug": item.get("slug") or "",
                    "name": item.get("name") or item.get("slug") or "",
                    "command": item.get("command") or "",
                    "args": item.get("args") or [],
                    "prompt_mode": item.get("prompt_mode") or "arg",
                    "capabilities": item.get("capabilities") or ["code", "analysis"],
                    "description": item.get("description") or "",
                    "source": "agent_scan",
                    "enabled": True,
                },
                force_pending=False,
            )

    model_ids = [str(x).strip() for x in (data.get("model_ids") or []) if str(x).strip()]
    model_configs = data.get("model_configs") if isinstance(data.get("model_configs"), dict) else {}
    for pid in model_ids:
        prov_payload: dict = {"id": pid, "worker_enabled": True}
        mcfg = model_configs.get(pid)
        if isinstance(mcfg, dict):
            for fkey in ("model", "effort", "speed", "context_window"):
                if fkey in mcfg and mcfg[fkey] is not None:
                    prov_payload[fkey] = str(mcfg[fkey]).strip()
        try:
            providers.save_provider(db, store_root, prov_payload)
        except Problem:
            pass

    local_models_specs = data.get("local_models") or []
    if local_models_specs:
        prov_now = providers.list_providers(db, store_root)
        existing_provs = prov_now.get("items") or []
        has_higher_tier = bool(
            prov_now.get("enabled_cli_agents")
            or prov_now.get("enabled_custom_agents")
            or any(p.get("ready") and not providers.is_local_provider(p) for p in existing_provs)
        )
        existing_bases = {str(p.get("base_url") or "").strip().rstrip("/") for p in existing_provs if p.get("manually_configured")}
        for lm in local_models_specs[:8]:
            if not isinstance(lm, dict):
                continue
            base_url = str(lm.get("base_url") or "").strip().rstrip("/")
            key_opt = bool(lm.get("key_optional", not bool(lm.get("auth_required"))))
            if not base_url or not key_opt or base_url in existing_bases:
                continue
            first_model = str(lm.get("model") or ((lm.get("models") or [""])[0]) or "local-model").strip()
            preset = str(lm.get("preset") or "local").strip().lower()
            label = str(lm.get("label") or preset).strip()
            explicit_worker = lm.get("worker_enabled")
            worker_en = bool(explicit_worker) if explicit_worker is not None else (not has_higher_tier)
            try:
                providers.save_provider(
                    db,
                    store_root,
                    {
                        "create_custom": True,
                        "slug": preset,
                        "label": label,
                        "protocol": "openai",
                        "base_url": base_url,
                        "model": first_model,
                        "key_optional": True,
                        "enabled": True,
                        "worker_enabled": worker_en,
                        "set_active": False,
                    },
                )
                existing_bases.add(base_url)
            except Problem:
                pass

    default_agent = providers.normalize_agent_spec(str(data.get("default_agent") or ""))
    if default_agent and default_agent not in ("auto", "local") and not default_agent.startswith("route:"):
        if not default_agent.startswith("model:"):
            cur_order = providers.agent_priority_order(providers._load_config(db))
            next_order = [default_agent] + [a for a in cur_order if a != default_agent]
            providers.save_routing_policy(db, store_root, {"agent_order": next_order})

    hub = (
        save_workflow_hub(db, store_root, data["workflow_hub"])
        if isinstance(data.get("workflow_hub"), dict)
        else get_workflow_hub(db, store_root, fast=False)
    )
    return {
        "ok": True,
        "workflow_hub": hub,
        "providers": providers.list_providers(db, store_root),
    }
