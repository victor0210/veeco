"""Zero-enumeration 3-layer smart routing, NL preference parser, and live pipeline simulator."""
import json
import re

from .store import now, one, rows

ROUTING_STRATEGIES = ("quality", "balanced", "fast")
ROUTING_LANE_KEYS = ("computer_use", "code", "analysis", "quick")
TASK_DISPATCH_META_PREFIX = "task_dispatch:"

DISPATCH_TIERS = {
    "L0": {"label": "极速直出", "short_label": "L0 极速"},
    "L1": {"label": "单体追踪", "short_label": "L1 单体"},
    "L2": {"label": "双步闭环", "short_label": "L2 双步"},
    "L3": {"label": "完整编排", "short_label": "L3 编排"},
}

AGENT_CAPABILITIES = {
    "antigravity": {
        "label": "Antigravity",
        "short_label": "Agy",
        "is_model": False,
        "quality_tier": 3,
        "speed_tier": 2,
        "affinity": {"browser": 1.0, "vision": 0.95, "analysis": 0.80, "code": 0.72, "quick": 0.72},
    },
    "codex": {
        "label": "Codex",
        "short_label": "Codex",
        "is_model": False,
        "quality_tier": 3,
        "speed_tier": 2,
        "affinity": {"code": 1.0, "analysis": 0.80, "vision": 0.70, "browser": 0.50, "quick": 0.75},
    },
    "claude": {
        "label": "Claude Code",
        "short_label": "Claude",
        "is_model": False,
        "quality_tier": 3,
        "speed_tier": 2,
        "affinity": {"analysis": 0.96, "code": 0.90, "vision": 0.78, "browser": 0.45, "quick": 0.72},
    },
    "grokbot": {
        "label": "Grok Bot",
        "short_label": "Grok",
        "is_model": False,
        "quality_tier": 2,
        "speed_tier": 2,
        "affinity": {"analysis": 0.72, "quick": 0.78, "code": 0.60, "vision": 0.50, "browser": 0.30},
    },
    "deepseek": {
        "label": "DeepSeek",
        "short_label": "DeepSeek",
        "is_model": False,
        "quality_tier": 2,
        "speed_tier": 3,
        "affinity": {"code": 0.78, "analysis": 0.76, "quick": 0.88, "vision": 0.40, "browser": 0.25},
    },
    "model:openai": {
        "label": "OpenAI 模型",
        "short_label": "OpenAI",
        "is_model": True,
        "quality_tier": 3,
        "speed_tier": 3,
        "affinity": {"code": 0.84, "analysis": 0.85, "vision": 0.80, "quick": 0.86, "browser": 0.65},
    },
    "model:anthropic": {
        "label": "Anthropic 模型",
        "short_label": "Claude API",
        "is_model": True,
        "quality_tier": 3,
        "speed_tier": 2,
        "affinity": {"analysis": 0.94, "code": 0.86, "vision": 0.76, "quick": 0.74, "browser": 0.55},
    },
    "model:gemini": {
        "label": "Gemini 模型",
        "short_label": "Gemini",
        "is_model": True,
        "quality_tier": 3,
        "speed_tier": 3,
        "affinity": {"vision": 0.90, "analysis": 0.85, "code": 0.76, "quick": 0.88, "browser": 0.65},
    },
    "model:grok": {
        "label": "Grok 模型",
        "short_label": "Grok",
        "is_model": True,
        "quality_tier": 2,
        "speed_tier": 3,
        "affinity": {"analysis": 0.78, "quick": 0.85, "code": 0.70, "vision": 0.55, "browser": 0.50},
    },
    "model:deepseek": {
        "label": "DeepSeek 模型",
        "short_label": "DeepSeek",
        "is_model": True,
        "quality_tier": 2,
        "speed_tier": 3,
        "affinity": {"code": 0.80, "analysis": 0.78, "quick": 0.94, "vision": 0.40, "browser": 0.45},
    },
    "model:qwen": {
        "label": "通义千问",
        "short_label": "Qwen",
        "is_model": True,
        "quality_tier": 2,
        "speed_tier": 3,
        "affinity": {"analysis": 0.78, "code": 0.76, "quick": 0.90, "vision": 0.65, "browser": 0.45},
    },
    "model:custom": {
        "label": "自定义模型",
        "short_label": "自定义",
        "is_model": True,
        "quality_tier": 2,
        "speed_tier": 3,
        "affinity": {"quick": 0.82, "analysis": 0.74, "code": 0.72, "vision": 0.55, "browser": 0.45},
    },
}

_BROWSER_RE = re.compile(
    r"(浏览器|网页|打开|点击|扫码|(?:网页|浏览器|扫码)登录|桌面|弹窗|飞书|微信|chrome|safari|browser|playwright|\bcua\b|\bgui\b)",
    re.I,
)
_CODE_RE = re.compile(
    r"(代码|接口|单测|测试|报错|修复|重构|脚本|编译|部署|数据库|实际做修改|改一下|修一下|排查|调试|联调|初步验收|"
    r"\bsql\b|\bapi\b|\bbug\b|\bgit\b|\bpr\b|\bcommit\b|\btest\b|pytest|unittest|python|react|node)",
    re.I,
)
_L2_VERIFY_RE = re.compile(
    r"(独立验收|初步验收|验收|复核|交叉验证|回归测试|单元测试|集成测试|补单测|重构|多文件|核心链路|"
    r"设计(?:并且|并|和)?实现|方案.{0,6}实现|"
    r"数据库|迁移|权限|支付|安全|上线|发布|改造|\b(?:refactor|verify|review|migration|security|release)\b)",
    re.I,
)
_RESEARCH_L2_VERIFY_RE = re.compile(
    r"(独立验收|初步验收|交叉验证|复核|核验|核对证据|回归测试|做验收|帮我验收|验收一下|严格验收|\b(?:verify|cross[- ]?check|audit)\b)",
    re.I,
)
_RESEARCH_L2_RE = re.compile(
    r"(调研报告|分析报告|评估报告|趋势报告|行业报告|研究报告|方案评估|综述|横向对比|对比分析|多源|系统调研|市场调研|行业分析|趋势分析|数据汇总|前两页)",
    re.I,
)
_NODE_PROMPT_PREFIX_RE = re.compile(r"^\[节点(?:追问|插话)\s*·\s*[^\]]+\]\s*")
_L3_ORCH_RE = re.compile(
    r"(全链路|跨端|跨仓|多端同步|多模块|架构重构|架构升级|从零搭建|完整系统|分阶段|并行调研|多目标|并发拆解|"
    r"调研.{0,8}设计.{0,8}(?:研发|开发|实现)|\b(?:end-to-end|multi-repo|cross-platform|architecture)\b)",
    re.I,
)
_ANALYSIS_RE = re.compile(
    r"(方案|架构|规划|思考|分析|调研|研究|总结|复盘|周报|报告|文档|长文|撰写|写作|评审|对比|策略|design|plan|spec|review|summary|report)",
    re.I,
)
_QUICK_RE = re.compile(
    r"^(?:test\d*|hi|hello|ping|在吗|你好|简单问答|测试|试试|ok|123)$",
    re.I,
)
_SIMPLE_QA_RE = re.compile(r"(简单问答|直出|问候|打招呼|一句话|速答|快答|闲聊)", re.I)

_PLAN_STAGE_RE = re.compile(r"(思考|规划|方案|设计|调研|拆解|plan|architect)", re.I)
_EXEC_STAGE_RE = re.compile(r"(执行|落地|开发|实现|交付|写代码|跑|build|exec)", re.I)
_REV_STAGE_RE = re.compile(r"(验收|复核|审阅|检查|测试验收|review|verify)", re.I)
_NEGATION_RE = re.compile(r"(不要|别用|避免|禁用|不用|别给|勿用|排除|avoid|never|no\s+)", re.I)

DOMAIN_LABELS = {
    "browser": "桌面与浏览器",
    "vision": "多模态读图",
    "code": "代码与研发",
    "analysis": "方案与长文",
    "quick": "短问直出",
}


_DISPATCH_DIRECTIVE_RE = re.compile(r"<!--\s*VEECO_DISPATCH\s*:\s*(\{[\s\S]*?\})\s*-->", re.I)


def _match_pool_entry(target: str, model_pool: list[dict], *, preferred_model: str = "") -> dict | None:
    """Match a Thinking model's dispatch target string against the configured model_pool."""
    raw = str(target or "").strip()
    if not raw or not model_pool:
        return None
    low = raw.lower()
    pref_m = str(preferred_model or "").strip().lower()
    # 1) Exact agent + optional model match
    for ent in model_pool:
        if not isinstance(ent, dict):
            continue
        aid = str(ent.get("agent") or "").strip().lower()
        mp_m = str((ent.get("model_params") or {}).get("model") or "").strip().lower()
        if aid == low and (not pref_m or mp_m == pref_m):
            return ent
    # 2) Exact agent match regardless of submodel
    for ent in model_pool:
        if isinstance(ent, dict) and str(ent.get("agent") or "").strip().lower() == low:
            return ent
    # 3) Exact pool id or model name match
    for ent in model_pool:
        if not isinstance(ent, dict):
            continue
        eid = str(ent.get("id") or "").strip().lower()
        mp_m = str((ent.get("model_params") or {}).get("model") or "").strip().lower()
        lbl = str(ent.get("label") or "").strip().lower()
        short_lbl = str(ent.get("short_label") or "").strip().lower()
        if low in (eid, mp_m, lbl, short_lbl) and low:
            return ent
    # 4) Substring match on agent / model / label
    for ent in model_pool:
        if not isinstance(ent, dict):
            continue
        hay = " ".join([
            str(ent.get("agent") or ""),
            str((ent.get("model_params") or {}).get("model") or ""),
            str(ent.get("label") or ""),
            str(ent.get("short_label") or ""),
        ]).lower()
        if low in hay:
            return ent
    return None


def parse_thinking_dispatch_directive(output: str, model_pool: list[dict]) -> dict | None:
    """Extract optional <!-- VEECO_DISPATCH: {...} --> directive produced by the Thinking model."""
    txt = str(output or "")
    if not txt or not model_pool:
        return None
    matches = list(_DISPATCH_DIRECTIVE_RE.finditer(txt))
    if not matches:
        return None
    raw_json = matches[-1].group(1)
    try:
        parsed = json.loads(raw_json)
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    exec_ent = _match_pool_entry(
        str(parsed.get("executor") or parsed.get("model") or parsed.get("agent") or ""),
        model_pool,
        preferred_model=str(parsed.get("executor_model") or ""),
    )
    rev_ent = _match_pool_entry(
        str(parsed.get("reviewer") or ""),
        model_pool,
        preferred_model=str(parsed.get("reviewer_model") or ""),
    )
    if not exec_ent and not rev_ent:
        return None
    reason = " ".join(str(parsed.get("reason") or "").split()).strip()[:160]
    return {
        "executor": exec_ent,
        "reviewer": rev_ent,
        "reason": reason,
    }


def _resolve_skill_dispatch_route(
    db,
    *,
    text: str,
    flow: str,
    stage: int,
    stage_kind: str,
    line: str,
    pool_set: set[str],
    peers: set[str],
    domain: str,
    complexity: str,
    policy: dict,
    stage_spec: dict | None,
) -> dict | None:
    """Resolve routing strictly inside a custom skill_dispatch profile's model_pool + Thinking model + Skill."""
    from . import providers

    prof_name = str(policy.get("profile_name") or "自定义调度").strip()
    think_agent = providers.normalize_agent_spec(str(policy.get("thinking_model") or policy.get("planner") or "").strip())
    think_params = providers.compact_model_params(policy.get("thinking_model_params") or {})
    raw_pool = list(policy.get("model_pool") or [])
    pool_entries: list[dict] = []
    for ent in raw_pool:
        if not isinstance(ent, dict):
            continue
        aid = providers.normalize_agent_spec(str(ent.get("agent") or "").strip())
        if not aid or aid in ("auto", "local", "none") or aid.startswith("route:"):
            continue
        pool_entries.append({
            "id": str(ent.get("id") or ""),
            "agent": aid,
            "model_params": providers.compact_model_params(ent.get("model_params") or {}),
            "note": str(ent.get("note") or "").strip(),
            "label": str(ent.get("label") or "") or _agent_capability_profile(aid).get("label", aid),
            "is_thinking": bool(ent.get("is_thinking")) or (aid == think_agent and providers.compact_model_params(ent.get("model_params") or {}) == think_params),
        })
    if think_agent and think_agent not in ("auto", "local", "none") and not any(e["agent"] == think_agent for e in pool_entries):
        pool_entries.insert(0, {
            "id": "mp_think",
            "agent": think_agent,
            "model_params": think_params,
            "note": "",
            "label": _agent_capability_profile(think_agent).get("label", think_agent),
            "is_thinking": True,
        })
    if not pool_entries:
        return None

    # Honor explicit stage_spec assignment (e.g. dynamic dispatch written by Thinking stage)
    if isinstance(stage_spec, dict):
        raw_sa = str(stage_spec.get("agent") or "auto").strip()
        sa = providers.normalize_agent_spec(raw_sa) if raw_sa.lower() != "auto" else "auto"
        if sa not in ("", "auto") and sa in pool_set:
            sa_mp = providers.compact_model_params(stage_spec.get("model_params") or {})
            if not sa_mp:
                matched_ent = next((e for e in pool_entries if e["agent"] == sa), None)
                if matched_ent:
                    sa_mp = dict(matched_ent["model_params"])
            lbl = _agent_capability_profile(sa).get("label", sa)
            st_name = str(stage_spec.get("name") or stage_kind)
            return {
                "agent": sa,
                "model_params": sa_mp,
                "domain": domain,
                "complexity": complexity,
                "reason": f"自定义调度「{prof_name}」· {st_name} → {lbl}",
                "matched_pref": prof_name,
            }

    online_entries = [e for e in pool_entries if e["agent"] in pool_set]
    if not online_entries:
        return None

    # Plan / Review stages always prefer the designated default Thinking model
    if stage_kind in ("plan", "review"):
        think_online = next((e for e in online_entries if e["is_thinking"]), None) or next(
            (e for e in online_entries if e["agent"] == think_agent), None
        ) or online_entries[0]
        return {
            "agent": think_online["agent"],
            "model_params": dict(think_online["model_params"]),
            "domain": domain,
            "complexity": complexity,
            "reason": f"自定义调度「{prof_name}」· 默认 Thinking 模型 → {think_online['label']}",
            "matched_pref": f"Thinking: {think_online['label']}",
        }

    # Execute stage: parse custom dispatch_skill + pool member notes strictly within online_entries
    dispatch_skill = str(policy.get("dispatch_skill") or "").strip()
    allowed_agents = {e["agent"] for e in online_entries}
    parsed_skill = parse_nl_preference(dispatch_skill, allowed_agents)
    dom_boosts = parsed_skill["domain_boosts"].get(domain, {})
    st_boosts = parsed_skill["stage_boosts"].get(stage_kind, {})
    penalties = parsed_skill["penalties"]
    obs_rates = _observation_rates(db, line, flow, stage, list(allowed_agents))
    override_scores = load_domain_override_scores(db, line, domain)
    custom_agents_map = {}
    if db is not None:
        from . import custom_agents
        custom_agents_map = {a["id"]: a for a in custom_agents.list_custom_agents(db)}

    low_text = str(text or "").lower()
    best_ent = online_entries[0]
    best_score = -999.0
    best_reason = ""
    for idx, ent in enumerate(online_entries):
        aid = ent["agent"]
        mp = ent["model_params"]
        note = ent["note"]
        cap = _agent_capability_profile(aid, custom_agents_map)
        aff = float(cap.get("affinity", {}).get(domain, 0.6))
        q_norm = float(cap.get("quality_tier", 2)) / 3.0
        s_norm = float(cap.get("speed_tier", 2)) / 3.0
        sub_m_low = str(mp.get("model") or "").lower()
        if any(tok in sub_m_low for tok in ("flash", "mini", "haiku", "turbo", "nano", "lite")):
            s_norm = 1.0
            if domain == "quick":
                aff = max(aff, 0.96)
        elif any(tok in sub_m_low for tok in ("opus", "pro", "reasoner", "r1", "max", "o3", "o4", "thinking")):
            q_norm = 1.0
            if domain in ("analysis", "code"):
                aff = max(aff, 0.94)

        tier_score = (0.20 * q_norm + 0.55 * s_norm) if domain == "quick" else (0.45 * q_norm + 0.20 * s_norm)
        skill_bonus = float(dom_boosts.get(aid, 0.0)) + float(st_boosts.get(aid, 0.0)) - float(penalties.get(aid, 0.0))
        note_bonus = 0.0
        if note:
            if domain == "code" and _CODE_RE.search(note):
                note_bonus += 0.85
            elif domain == "analysis" and _ANALYSIS_RE.search(note):
                note_bonus += 0.85
            elif domain == "browser" and _BROWSER_RE.search(note):
                note_bonus += 0.90
            elif domain == "quick" and (_SIMPLE_QA_RE.search(note) or re.search(r"(简单|快速|轻量|速答|省钱)", note, re.I)):
                note_bonus += 0.90
            elif domain == "vision" and re.search(r"(图|视觉|多模态|截图|vision)", note, re.I):
                note_bonus += 0.90
            # Direct keyword hit between task text and member note
            note_tokens = [t.strip().lower() for t in re.split(r"[,，;；、/\s]+", note) if len(t.strip()) >= 2]
            if any(tok in low_text for tok in note_tokens):
                note_bonus += 0.55

        # Direct model-name mention in dispatch_skill for the active domain
        if sub_m_low and dispatch_skill and sub_m_low in dispatch_skill.lower():
            skill_bonus += 0.25

        think_bonus = 0.18 if (ent["is_thinking"] and domain == "analysis" and complexity == "deep") else 0.0
        obs_bonus = (obs_rates.get(aid, 0.66) - 0.66) * 0.40
        learn_bonus = float(override_scores.get(aid, 0.0))
        peer_penalty = -0.85 if (aid in peers and len(online_entries) > 1) else 0.0
        tie_eps = -idx * 0.0001
        total = aff + tier_score + skill_bonus + note_bonus + think_bonus + obs_bonus + learn_bonus + peer_penalty + tie_eps
        if total > best_score:
            best_score = total
            best_ent = ent
            why = "命中 Skill 规则" if skill_bonus > 0.2 else ("命中模型备注分工" if note_bonus > 0.2 else "模型池能力匹配")
            best_reason = f"自定义调度「{prof_name}」· {DOMAIN_LABELS.get(domain, domain)} · {why} → {ent['label']}"

    return {
        "agent": best_ent["agent"],
        "model_params": dict(best_ent["model_params"]),
        "domain": domain,
        "complexity": complexity,
        "reason": best_reason,
        "matched_pref": "；".join(parsed_skill["matched_rules"][:2]) or prof_name,
    }


def _agent_capability_profile(aid: str, custom_agents_map: dict | None = None) -> dict:
    if aid in AGENT_CAPABILITIES:
        return AGENT_CAPABILITIES[aid]
    if str(aid).startswith("cli:"):
        ca = (custom_agents_map or {}).get(aid) or {}
        caps = set(ca.get("capabilities") or ["code", "analysis"])
        return {
            "label": ca.get("name") or aid,
            "short_label": str(ca.get("name") or aid)[:14],
            "is_model": False,
            "quality_tier": 2,
            "speed_tier": 2,
            "affinity": {
                "code": 0.90 if "code" in caps else 0.55,
                "analysis": 0.86 if "analysis" in caps else 0.60,
                "quick": 0.80 if "quick" in caps else 0.65,
                "vision": 0.72 if "vision" in caps else 0.40,
                "browser": 0.75 if "browser" in caps else 0.35,
            },
        }
    if str(aid).lower().startswith("model:"):
        from . import providers
        pid, sub_m = providers.parse_model_agent_id(aid)
        base = AGENT_CAPABILITIES.get(f"model:{pid}", AGENT_CAPABILITIES["model:custom"])
        aff = dict(base.get("affinity") or {})
        q_tier = int(base.get("quality_tier", 2))
        s_tier = int(base.get("speed_tier", 2))
        low_m = sub_m.lower()
        if any(tok in low_m for tok in ("flash", "mini", "haiku", "turbo", "nano", "lite")):
            s_tier = 3
            aff["quick"] = max(float(aff.get("quick", 0.8)), 0.95)
        elif any(tok in low_m for tok in ("pro", "opus", "reasoner", "r1", "max", "o4", "o3")):
            q_tier = 3
            aff["analysis"] = max(float(aff.get("analysis", 0.8)), 0.92)
            aff["code"] = max(float(aff.get("code", 0.78)), 0.88)
        return {
            "label": f"{base['label']} · {sub_m}" if sub_m else base["label"],
            "short_label": sub_m[:16] if sub_m else base.get("short_label", pid),
            "is_model": True,
            "quality_tier": q_tier,
            "speed_tier": s_tier,
            "affinity": aff,
        }
    return {
        "label": aid,
        "short_label": str(aid)[:14],
        "is_model": False,
        "quality_tier": 2,
        "speed_tier": 2,
        "affinity": {"code": 0.65, "analysis": 0.65, "quick": 0.7, "vision": 0.5, "browser": 0.4},
    }


def classify_task_features(
    text: str,
    flow: str = "brief",
    has_attachments: bool = False,
    task_mode: str = "full",
    suggested_domain: str = "",
) -> dict:
    """Deterministic zero-latency task feature classifier (honors lightweight multimodal router domain when present)."""
    clean = str(text or "").strip()
    signals: list[str] = []
    if task_mode == "computer_use":
        signals.append("桌面/浏览器控制")
        return {"domain": "browser", "complexity": "deep", "signals": signals}

    has_browser = bool(_BROWSER_RE.search(clean))
    has_code = bool(_CODE_RE.search(clean))
    has_analysis = bool(_ANALYSIS_RE.search(clean))
    is_short = len(clean) <= 28

    if has_browser:
        signals.append("浏览器/桌面交互")
    if has_attachments:
        signals.append("含附件/图片")
    if has_code:
        signals.append("代码/命令信号")
    if has_analysis:
        signals.append("分析/长文信号")

    if flow == "quick" or _QUICK_RE.match(clean) or (_SIMPLE_QA_RE.search(clean) and flow != "build" and not has_code and not has_browser):
        signals.append("轻量直出")
        return {"domain": "quick", "complexity": "quick", "signals": signals}
    clean_sug_dom = str(suggested_domain or "").strip().lower()
    if clean_sug_dom in ("browser", "vision", "code", "analysis", "quick"):
        signals.append("图文模型语义判域")
        if clean_sug_dom == "quick" and not has_attachments:
            return {"domain": "quick", "complexity": "quick", "signals": signals}
        if clean_sug_dom == "browser":
            return {"domain": "browser", "complexity": "deep" if len(clean) > 40 else "standard", "signals": signals}
        if clean_sug_dom == "code":
            comp = "deep" if (flow == "build" or len(clean) > 70) else "standard"
            return {"domain": "code", "complexity": comp, "signals": signals}
        if clean_sug_dom == "vision":
            return {"domain": "vision", "complexity": "standard", "signals": signals}
        if clean_sug_dom == "analysis":
            comp = "deep" if (flow in ("build", "research") or len(clean) > 80) else "standard"
            return {"domain": "analysis", "complexity": comp, "signals": signals}
    if not has_attachments and not has_browser:
        from . import store as _store_mod
        if _store_mod.is_readonly_progress_query("", clean, has_attachments=has_attachments, exec_mode=task_mode):
            signals.append("只读进展速查")
            return {"domain": "quick", "complexity": "quick", "signals": signals}
    if has_browser:
        return {"domain": "browser", "complexity": "deep" if len(clean) > 40 else "standard", "signals": signals}
    if has_attachments and flow == "build":
        return {"domain": "code", "complexity": "deep", "signals": signals}
    if has_attachments:
        return {"domain": "vision", "complexity": "standard", "signals": signals}
    if has_code and not (has_analysis and not re.search(r"(改|写|修|跑|测试|接口|bug)", clean, re.I)):
        comp = "deep" if (flow == "build" or len(clean) > 70) else "standard"
        return {"domain": "code", "complexity": comp, "signals": signals}
    if has_analysis or flow in ("build", "research", "writing"):
        comp = "deep" if (flow in ("build", "research") or len(clean) > 80) else "standard"
        return {"domain": "analysis", "complexity": comp, "signals": signals}
    if is_short and ("?" in clean or "？" in clean or "是什么" in clean or "怎么" in clean):
        signals.append("短句问答")
        return {"domain": "quick", "complexity": "quick", "signals": signals}
    return {"domain": "analysis", "complexity": "standard", "signals": signals or ["通用任务"]}


def _effective_dispatch_text(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if "[附带上下文]" in raw:
        from . import collab
        authored, _ = collab.split_composer_text(raw)
        if authored.strip():
            raw = authored.strip()
    raw = re.split(
        r"\n\n(?:【(?:总目标|用户已确认口径|执行边界|上一里程碑交付摘要|防假完成红线)|执行限制\n)",
        raw,
        maxsplit=1,
    )[0].strip()
    lines = [_NODE_PROMPT_PREFIX_RE.sub("", ln.strip()).strip() for ln in raw.splitlines() if ln.strip()]
    lines = [ln for ln in lines if ln]
    if len(lines) >= 2:
        first_probe = lines[0].rstrip("….").strip()
        if len(first_probe) >= 8 and lines[1].startswith(first_probe):
            lines = lines[1:]
    deduped: list[str] = []
    title_probe = lines[0].rstrip("….").strip() if lines else ""
    for idx, ln in enumerate(lines):
        if idx > 0 and ln.startswith("结合上文："):
            rest = ln[len("结合上文："):].strip()
            if not rest or (len(title_probe) >= 8 and (rest.startswith(title_probe) or title_probe.startswith(rest[:len(title_probe)]))):
                continue
        deduped.append(ln)
    return "\n".join(deduped).strip()


def classify_dispatch_tier(
    text: str,
    *,
    flow: str = "brief",
    has_attachments: bool = False,
    task_mode: str = "full",
    has_target: bool = False,
    is_direct_model: bool = False,
    has_repo_context: bool = False,
    explicit_flow: bool = False,
    phases: list[str] | None = None,
    suggested_tier: str = "",
    suggested_reason: str = "",
    suggested_domain: str = "",
    research_request: str | None = None,
) -> dict:
    """Classify a task into L0–L3 adaptive dispatch tiers without over-splitting."""
    clean = _effective_dispatch_text(text)
    clean_flow = str(flow or "brief").strip().lower() or "brief"
    feat = classify_task_features(
        clean,
        flow=clean_flow,
        has_attachments=has_attachments,
        task_mode=task_mode,
        suggested_domain=suggested_domain,
    )
    domain = feat["domain"]
    domain_label = DOMAIN_LABELS.get(domain, "常规任务")
    complexity = feat["complexity"]
    signals = list(feat.get("signals") or [])
    if has_repo_context and "绑定代码仓" not in signals:
        signals.append("绑定代码仓")
    if has_target and "外部交付目标" not in signals:
        signals.append("外部交付目标")

    def _pack(tier: str, rec_phases: list[str], *, shadow_steps: bool, cross_review: bool, reason: str) -> dict:
        meta = DISPATCH_TIERS.get(tier, DISPATCH_TIERS["L1"])
        return {
            "tier": tier,
            "label": meta["label"],
            "short_label": meta["short_label"],
            "domain": domain,
            "domain_label": domain_label,
            "complexity": complexity,
            "phases": list(rec_phases),
            "shadow_steps": bool(shadow_steps),
            "cross_review": bool(cross_review),
            "reason": reason,
            "signals": signals,
        }

    if clean_flow == "archive":
        return _pack(
            "L1",
            ["整理原文", "核对原文"],
            shadow_steps=False,
            cross_review=False,
            reason="原文归档 · 逐字校验",
        )

    clean_sug_tier = str(suggested_tier or "").strip().upper()
    if (
        clean_flow == "quick"
        or is_direct_model
        or (
            domain == "quick"
            and clean_sug_tier not in ("L1", "L2", "L3")
            and not has_attachments
            and not has_target
            and not explicit_flow
            and task_mode != "computer_use"
        )
    ):
        return _pack(
            "L0",
            ["直接回复"],
            shadow_steps=False,
            cross_review=False,
            reason="轻问答直出 · 零额外编排开销",
        )

    # Honor explicitly supplied multi-phase structure (e.g., approved plan or custom workflow)
    explicit_phases = [str(p).strip() for p in (phases or []) if str(p).strip()]
    if len(explicit_phases) >= 3:
        return _pack(
            "L3",
            explicit_phases,
            shadow_steps=True,
            cross_review=True,
            reason=f"{domain_label} · {len(explicit_phases)} 阶段完整编排",
        )
    if len(explicit_phases) == 2:
        return _pack(
            "L2",
            explicit_phases,
            shadow_steps=True,
            cross_review=True,
            reason=f"{domain_label} · 双步执行与独立验收",
        )

    # Honor lightweight multimodal/semantic router tier recommendation when provided on auto-flow tasks
    if not explicit_flow and clean_sug_tier in ("L1", "L2", "L3"):
        sug_note = str(suggested_reason or "").strip()
        if clean_sug_tier == "L3":
            signals.append("图文模型综合判为多阶段")
            rec_p = (
                ["调研", "设计", "研发", "测试与验收"]
                if clean_flow == "build"
                else (["调研", "撰写报告", "验收"] if clean_flow == "research" else ["思考规划", "交付草稿", "验收"])
            )
            return _pack(
                "L3",
                rec_p,
                shadow_steps=True,
                cross_review=True,
                reason=f"{domain_label} · {sug_note or '多阶段完整编排'}",
            )
        if clean_sug_tier == "L2":
            signals.append("图文模型判需独立验收")
            rec_p = (
                ["研发与实现", "独立验收"]
                if clean_flow == "build"
                else (["调研", "独立验收"] if clean_flow == "research" else ["交付草稿", "验收"])
            )
            return _pack(
                "L2",
                rec_p,
                shadow_steps=True,
                cross_review=True,
                reason=f"{domain_label} · {sug_note or '执行 + 独立交叉验收'}",
            )
        if clean_sug_tier == "L1":
            signals.append("图文模型判为单体直跑")
            return _pack(
                "L1",
                ["直接回复"],
                shadow_steps=True,
                cross_review=False,
                reason=f"{domain_label} · {sug_note or '单轮高速执行 + 旁路步骤追踪'}",
            )

    line_count = len([ln for ln in clean.splitlines() if ln.strip()])
    # For an independently routed read-only request the title, user text and
    # paraphrase can triple the apparent length. Keep all impact checks on clean.
    research_length = len(research_request.strip()) if research_request else len(clean)
    has_l3_signal = bool(
        _L3_ORCH_RE.search(clean)
        or (clean_flow == "build" and (len(clean) >= 600 or line_count >= 10))
        or (clean_flow == "research" and (research_length >= 160 or re.search(r"竞品|多维度|全景|深度调研|对比.{0,12}(?:款|个|家)", clean)))
    )
    if has_l3_signal:
        signals.append("高复杂度/多模块")
        rec_p = (
            ["调研", "设计", "研发", "测试与验收"]
            if clean_flow == "build"
            else (["调研", "撰写报告", "验收"] if clean_flow == "research" else ["思考规划", "交付草稿", "验收"])
        )
        return _pack(
            "L3",
            rec_p,
            shadow_steps=True,
            cross_review=True,
            reason=f"{domain_label} · 复杂任务启用多阶段编排",
        )

    if clean_flow == "research":
        has_l2_signal = bool(
            has_target
            or _RESEARCH_L2_VERIFY_RE.search(clean)
            or _RESEARCH_L2_RE.search(clean)
            or len(clean) >= 120
            or line_count >= 4
        )
    else:
        has_l2_signal = bool(
            has_target
            or _L2_VERIFY_RE.search(clean)
        )
    if has_l2_signal:
        signals.append("需独立验收/复核")
        if clean_flow == "build":
            rec_p = ["研发与实现", "独立验收"]
        elif clean_flow == "research":
            rec_p = ["调研", "独立验收"]
        else:
            rec_p = ["交付草稿", "验收"]
        return _pack(
            "L2",
            rec_p,
            shadow_steps=True,
            cross_review=True,
            reason=f"{domain_label} · 执行 + 独立交叉验收",
        )

    return _pack(
        "L1",
        ["直接回复"],
        shadow_steps=True,
        cross_review=False,
        reason=f"{domain_label} · 单轮高速执行 + 旁路步骤追踪",
    )


def save_task_dispatch(db, tid: str, info: dict) -> dict | None:
    clean_id = str(tid or "").strip()
    if not clean_id or not isinstance(info, dict):
        return None
    tier = str(info.get("tier") or "L1").upper()
    if tier not in DISPATCH_TIERS:
        tier = "L1"
    meta = DISPATCH_TIERS[tier]
    rec = {
        "tier": tier,
        "label": str(info.get("label") or meta["label"])[:32],
        "short_label": str(info.get("short_label") or meta["short_label"])[:24],
        "domain": str(info.get("domain") or "analysis")[:32],
        "domain_label": str(info.get("domain_label") or DOMAIN_LABELS.get(str(info.get("domain") or ""), "常规任务"))[:32],
        "agent": str(info.get("agent") or "")[:64],
        "reason": str(info.get("reason") or "")[:160],
        "shadow_steps": bool(info.get("shadow_steps", tier != "L0")),
        "cross_review": bool(info.get("cross_review", tier in ("L2", "L3"))),
        "signals": [str(s)[:32] for s in (info.get("signals") or [])[:6] if str(s or "").strip()],
        "updated_at": int(info.get("updated_at") or now()),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (f"{TASK_DISPATCH_META_PREFIX}{clean_id}", json.dumps(rec, ensure_ascii=False)),
    )
    return rec


def get_task_dispatch(db, tid: str) -> dict | None:
    clean_id = str(tid or "").strip()
    if not clean_id:
        return None
    row = db.execute("SELECT value FROM meta WHERE key=?", (f"{TASK_DISPATCH_META_PREFIX}{clean_id}",)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        parsed = json.loads(row["value"])
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        return None


def task_dispatch_map(db) -> dict[str, dict]:
    from .store import meta_prefix_rows
    out: dict[str, dict] = {}
    for row in meta_prefix_rows(db, TASK_DISPATCH_META_PREFIX):
        key = str(row.get("key") or "")
        tid = key[len(TASK_DISPATCH_META_PREFIX):].strip()
        if not tid or not row.get("value"):
            continue
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict):
                out[tid] = parsed
        except (ValueError, TypeError):
            continue
    return out


def _detect_mentioned_agents(clause: str, pool: set[str] | None = None) -> list[str]:
    low = clause.lower()
    hits: list[str] = []

    def add(aid: str):
        if aid not in hits:
            hits.append(aid)

    if re.search(r"antigravity|\bagy\b", low):
        add("antigravity")
    if re.search(r"\bcodex\b", low):
        add("codex")
    if re.search(r"claude[\s_-]?api|anthropic", low):
        add("model:anthropic")
    elif re.search(r"claude[\s_-]?code|克劳德|\bclaude\b", low):
        if pool is not None and "claude" not in pool and "model:anthropic" in pool:
            add("model:anthropic")
        else:
            add("claude")
    if re.search(r"grok[\s_-]?bot", low):
        add("grokbot")
    elif re.search(r"\bgrok\b", low):
        add("model:grok" if (pool is None or "model:grok" in pool or "grokbot" not in pool) else "grokbot")
    if re.search(r"deepseek|深度求索", low):
        add("model:deepseek")
    if re.search(r"openai|\bgpt\b", low):
        add("model:openai")
    if re.search(r"gemini", low):
        add("model:gemini")
    if re.search(r"qwen|通义|千问", low):
        add("model:qwen")
    if re.search(r"自定义模型|ollama|vllm|lmstudio|model:custom", low):
        add("model:custom")
    return hits


def parse_nl_preference(nl_text: str, pool: set[str] | None = None) -> dict:
    """Parse 1-sentence natural-language routing rules into domain/stage weights & readable tags."""
    clean = str(nl_text or "").strip()
    domain_boosts: dict[str, dict[str, float]] = {}
    stage_boosts: dict[str, dict[str, float]] = {}
    penalties: dict[str, float] = {}
    matched_rules: list[str] = []
    if not clean:
        return {
            "domain_boosts": domain_boosts,
            "stage_boosts": stage_boosts,
            "penalties": penalties,
            "matched_rules": matched_rules,
        }

    clauses = [c.strip() for c in re.split(r"[，,；;。\n]+", clean) if c.strip()]
    for clause in clauses[:40]:
        agents = _detect_mentioned_agents(clause, pool)
        if not agents:
            continue
        is_neg = bool(_NEGATION_RE.search(clause))
        if is_neg:
            for aid in agents:
                penalties[aid] = penalties.get(aid, 0.0) + 1.2
            matched_rules.append("避开 " + "/".join(AGENT_CAPABILITIES.get(a, {}).get("short_label", a) for a in agents))
            continue

        domains: list[str] = []
        if _BROWSER_RE.search(clause):
            domains.append("browser")
        if re.search(r"(图片|视觉|截图|读图|附件|vision)", clause, re.I):
            domains.append("vision")
        if _CODE_RE.search(clause):
            domains.append("code")
        if _ANALYSIS_RE.search(clause):
            domains.append("analysis")
        if _SIMPLE_QA_RE.search(clause) or re.search(r"(简单|短问|日常|轻量|快|省钱)", clause, re.I):
            domains.append("quick")

        stages: list[str] = []
        if _PLAN_STAGE_RE.search(clause):
            stages.append("plan")
        if _EXEC_STAGE_RE.search(clause):
            stages.append("execute")
        if _REV_STAGE_RE.search(clause):
            stages.append("review")

        for d in domains:
            bucket = domain_boosts.setdefault(d, {})
            for aid in agents:
                bucket[aid] = bucket.get(aid, 0.0) + 1.15
        for st in stages:
            bucket = stage_boosts.setdefault(st, {})
            for aid in agents:
                bucket[aid] = bucket.get(aid, 0.0) + 0.95
        if not domains and not stages:
            for d in ("code", "analysis", "quick"):
                bucket = domain_boosts.setdefault(d, {})
                for aid in agents:
                    bucket[aid] = bucket.get(aid, 0.0) + 0.7

        names_lbl = "/".join(AGENT_CAPABILITIES.get(a, {}).get("short_label", a) for a in agents)
        if domains:
            dom_lbl = "/".join(DOMAIN_LABELS.get(d, d) for d in domains[:2])
            matched_rules.append(f"{dom_lbl} → {names_lbl}")
        elif stages:
            st_lbl = "/".join({"plan": "思考", "execute": "执行", "review": "验收"}[s] for s in stages[:2])
            matched_rules.append(f"{st_lbl} → {names_lbl}")
        else:
            matched_rules.append(f"优先 {names_lbl}")

    return {
        "domain_boosts": domain_boosts,
        "stage_boosts": stage_boosts,
        "penalties": penalties,
        "matched_rules": matched_rules[:8],
    }


def _pref_meta_key(line: str, domain: str) -> str:
    return f"routing_pref:{line}:{domain}"


def record_manual_override(db, line: str, text: str, flow: str, chosen_agent: str, *, has_attachments: bool = False, task_mode: str = "full") -> None:
    """Record a bounded line-local manual override signal when learning is enabled."""
    if not db or not line or not chosen_agent or chosen_agent in ("auto", "local"):
        return
    row_line = one(db, "SELECT learn FROM lines WHERE id=?", (line,))
    if not row_line or not row_line["learn"]:
        return
    feat = classify_task_features(text, flow=flow, has_attachments=has_attachments, task_mode=task_mode)
    domain = feat["domain"]
    key = _pref_meta_key(line, domain)
    existing = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    history: list[str] = []
    if existing and existing[0]:
        try:
            parsed = json.loads(existing[0])
            if isinstance(parsed, list):
                history = [str(x) for x in parsed if isinstance(x, str)]
        except (ValueError, TypeError):
            history = []
    history.append(chosen_agent)
    history = history[-20:]
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (key, json.dumps(history, ensure_ascii=False, separators=(",", ":"))),
    )


def load_domain_override_scores(db, line: str, domain: str) -> dict[str, float]:
    """Return bounded [0..0.5] preference bonus per agent from line-local manual overrides."""
    if not db or not line or not domain:
        return {}
    row_line = one(db, "SELECT learn FROM lines WHERE id=?", (line,))
    if not row_line or not row_line["learn"]:
        return {}
    row = db.execute("SELECT value FROM meta WHERE key=?", (_pref_meta_key(line, domain),)).fetchone()
    if not row or not row[0]:
        return {}
    try:
        items = json.loads(row[0])
    except (ValueError, TypeError):
        return {}
    if not isinstance(items, list) or not items:
        return {}
    counts: dict[str, int] = {}
    for item in items[-20:]:
        if isinstance(item, str) and item:
            counts[item] = counts.get(item, 0) + 1
    total = sum(counts.values()) or 1
    return {
        aid: min(0.45, 0.45 * (cnt / total))
        for aid, cnt in counts.items()
        if cnt >= 2
    }


def _domain_to_lane_key(domain: str) -> str:
    if domain in ("browser", "vision"):
        return "computer_use"
    if domain in ("code", "analysis", "quick"):
        return domain
    return "analysis"


def _is_local_model_id(aid: str, db=None) -> bool:
    low = str(aid or "").strip().lower()
    if not low.startswith("model:"):
        return False
    from . import providers
    pid, _ = providers.parse_model_agent_id(low)
    if providers.is_local_provider(pid):
        return True
    if db is not None:
        cfg = providers._load_config(db)
        stored = (cfg.get("providers") or {}).get(pid)
        if isinstance(stored, dict):
            return providers.is_local_provider({"id": pid, **stored})
    return False


def _candidate_order(pool: set[str], db=None, policy: dict | None = None) -> list[str]:
    """Deterministic priority order:
    1. Enabled Agents in user-defined/list priority order (CLI & custom agents).
    2. Cloud Model APIs.
    3. Local loopback models (Ollama / oMLX / LM Studio) strictly last.
    """
    from . import providers

    order_cfg = list((policy or {}).get("agent_order") or [])
    if not order_cfg and db is not None:
        order_cfg = providers.agent_priority_order(providers._load_config(db))
    if not order_cfg:
        order_cfg = ["codex", "claude", "antigravity", "deepseek", "grokbot"]

    agents_tier: list[str] = []
    cloud_models: list[str] = []
    local_models: list[str] = []

    for aid in order_cfg:
        if aid in pool and not str(aid).startswith("model:") and aid not in agents_tier:
            agents_tier.append(aid)
    for aid in sorted(pool):
        if aid in agents_tier:
            continue
        if str(aid).startswith("model:"):
            if _is_local_model_id(aid, db):
                local_models.append(aid)
            else:
                cloud_models.append(aid)
        else:
            agents_tier.append(aid)

    cloud_pref = ("model:openai", "model:anthropic", "model:gemini", "model:grok", "model:qwen", "model:deepseek")
    cloud_sorted = [a for a in cloud_pref if a in cloud_models] + [a for a in cloud_models if a not in cloud_pref]
    return agents_tier + cloud_sorted + local_models


def _observation_rates(db, line: str, flow: str, stage: int, candidates: list[str]) -> dict[str, float]:
    if not db or not line:
        return {}
    row_line = one(db, "SELECT learn FROM lines WHERE id=?", (line,))
    if not row_line or not row_line["learn"]:
        return {}
    history = rows(
        db,
        "SELECT agent,ok FROM observations WHERE line=? AND flow=? AND stage=? ORDER BY id DESC LIMIT 40",
        (line, flow, stage),
    )
    out: dict[str, float] = {}
    for agent in candidates:
        sample = [r["ok"] for r in history if r["agent"] == agent]
        out[agent] = (2.0 + sum(sample)) / (3.0 + len(sample))
    return out


def resolve_route(
    db,
    *,
    text: str,
    flow: str,
    stage: int,
    stage_kind: str,
    line: str,
    pool: set[str],
    running_peers: set[str] | None = None,
    has_attachments: bool = False,
    task_mode: str = "full",
    routing_policy: dict | None = None,
    stage_spec: dict | None = None,
    exclude_runner: str = "",
    suggested_domain: str = "",
) -> dict:
    """Resolve the best agent/model for a stage using hard constraints + role/lane + smart scoring."""
    pool_set = {a for a in (pool or set()) if a and a != "local"}
    if not pool_set:
        return {"agent": "", "domain": "analysis", "complexity": "standard", "reason": "暂无可用执行引擎", "matched_pref": ""}

    peers = set(running_peers or set())
    policy = routing_policy or {}
    mode = "role" if policy.get("mode") == "role" else "auto"
    strategy = policy.get("strategy") if policy.get("strategy") in ROUTING_STRATEGIES else "balanced"
    nl_pref = str(policy.get("nl_preference") or "").strip()
    lane_ov = policy.get("lane_overrides") if isinstance(policy.get("lane_overrides"), dict) else {}

    feat = classify_task_features(
        text,
        flow=flow,
        has_attachments=has_attachments,
        task_mode=task_mode,
        suggested_domain=suggested_domain,
    )
    domain = feat["domain"]
    complexity = feat["complexity"]
    lane_key = _domain_to_lane_key(domain)

    # 0) Custom Skill-driven model-pool dispatch profile (kind == "skill_dispatch")
    if policy.get("kind") == "skill_dispatch":
        sd_res = _resolve_skill_dispatch_route(
            db,
            text=text,
            flow=flow,
            stage=stage,
            stage_kind=stage_kind,
            line=line,
            pool_set=pool_set,
            peers=peers,
            domain=domain,
            complexity=complexity,
            policy=policy,
            stage_spec=stage_spec,
        )
        if sd_res is not None:
            return sd_res

    # 1) Explicit capability lane override (when user pinned a domain lane)
    lane_target = str(lane_ov.get(lane_key) or "auto").strip()
    if lane_target.lower() not in ("auto", "none", ""):
        from . import providers
        lane_norm = providers.normalize_agent_spec(lane_target)
        if lane_norm in pool_set and (stage_kind == "execute" or mode == "auto"):
            lbl = _agent_capability_profile(lane_norm).get("label", lane_norm)
            return {
                "agent": lane_norm,
                "domain": domain,
                "complexity": complexity,
                "reason": f"命中「{DOMAIN_LABELS.get(domain, domain)}」通道特派 → {lbl}",
                "matched_pref": f"通道特派: {lane_key}",
            }

    # 2) Explicit role pipeline mode
    if mode == "role":
        if isinstance(stage_spec, dict):
            from . import providers
            raw_spec_agent = str(stage_spec.get("agent") or "auto").strip()
            spec_agent = providers.normalize_agent_spec(raw_spec_agent) if raw_spec_agent.lower() != "auto" else "auto"
            spec_role = str(stage_spec.get("role") or stage_kind).strip().lower()
            spec_name = str(stage_spec.get("name") or "").strip() or stage_kind
            fb = str(policy.get("executor_fallback") or "auto")
            if spec_agent not in ("", "auto"):
                if spec_agent in pool_set:
                    if spec_role == "execute" and spec_agent in peers and fb in pool_set and fb not in peers:
                        lbl = _agent_capability_profile(fb).get("label", fb)
                        return {"agent": fb, "domain": domain, "complexity": complexity, "reason": f"主执行忙碌，顺延备选 → {lbl}", "matched_pref": ""}
                    lbl = _agent_capability_profile(spec_agent).get("label", spec_agent)
                    return {"agent": spec_agent, "domain": domain, "complexity": complexity, "reason": f"按环节「{spec_name}」指派 → {lbl}", "matched_pref": ""}
                if spec_role == "execute" and fb in pool_set:
                    lbl = _agent_capability_profile(fb).get("label", fb)
                    return {"agent": fb, "domain": domain, "complexity": complexity, "reason": f"环节「{spec_name}」引擎不可用，顺延备选 → {lbl}", "matched_pref": ""}
        if stage_kind == "plan":
            p = str(policy.get("planner") or "auto")
            if p in pool_set:
                lbl = _agent_capability_profile(p).get("label", p)
                return {"agent": p, "domain": domain, "complexity": complexity, "reason": f"分工画布 · 思考节点 → {lbl}", "matched_pref": ""}
        elif stage_kind == "review":
            r = str(policy.get("reviewer") or "auto")
            if r in pool_set:
                lbl = _agent_capability_profile(r).get("label", r)
                return {"agent": r, "domain": domain, "complexity": complexity, "reason": f"分工画布 · 验收节点 → {lbl}", "matched_pref": ""}
        else:
            p = str(policy.get("executor") or "auto")
            fb = str(policy.get("executor_fallback") or "auto")
            if p in pool_set:
                if p in peers and fb in pool_set and fb not in peers:
                    lbl = _agent_capability_profile(fb).get("label", fb)
                    return {"agent": fb, "domain": domain, "complexity": complexity, "reason": f"主执行忙碌，顺延备选 → {lbl}", "matched_pref": ""}
                lbl = _agent_capability_profile(p).get("label", p)
                return {"agent": p, "domain": domain, "complexity": complexity, "reason": f"分工画布 · 执行节点 → {lbl}", "matched_pref": ""}
            if fb in pool_set:
                lbl = _agent_capability_profile(fb).get("label", fb)
                return {"agent": fb, "domain": domain, "complexity": complexity, "reason": f"主执行不可用，顺延备选 → {lbl}", "matched_pref": ""}

    # 3) Capability-aware default smart scoring (affinity + historical success + availability + cross-review diversity)
    candidates = _candidate_order(pool_set, db=db, policy=policy)
    parsed_nl = parse_nl_preference(nl_pref, pool_set)
    override_scores = load_domain_override_scores(db, line, domain)
    # Hard capability gate: explicit desktop/browser computer_use mode requires CUA-capable Antigravity.
    # Multimodal screenshots on regular tasks are scored via affinity (Antigravity 0.95 on vision, Codex 0.95 on code)
    # instead of overriding code/build executors.
    if (
        not nl_pref
        and not override_scores
        and task_mode == "computer_use"
        and "antigravity" in pool_set
    ):
        if not (stage_kind == "review" and exclude_runner == "antigravity" and len(candidates) > 1):
            return {
                "agent": "antigravity",
                "domain": domain,
                "complexity": complexity,
                "reason": "桌面操控硬能力匹配 → Antigravity",
                "matched_pref": "",
            }

    obs_rates = _observation_rates(db, line, flow, stage, candidates)
    dom_boosts = parsed_nl["domain_boosts"].get(domain, {})
    st_boosts = parsed_nl["stage_boosts"].get(stage_kind, {})
    penalties = parsed_nl["penalties"]

    # Zero-I/O live cooldown penalty from cached runner rate-limit/quota state
    cooldown_map: dict[str, dict] = {}
    try:
        from . import agent_quota
        cooldown_map = agent_quota.get_active_cooldowns(db)
    except Exception:
        cooldown_map = {}
    has_healthy_alt = any(str(a).strip().lower() not in cooldown_map for a in candidates)

    custom_agents_map = {}
    if db is not None:
        from . import custom_agents
        custom_agents_map = {a["id"]: a for a in custom_agents.list_custom_agents(db)}

    clean_excl = str(exclude_runner or "").strip()
    has_non_excluded = bool(
        clean_excl
        and any(a != clean_excl and not _is_local_model_id(a, db) for a in candidates)
    )
    has_domain_signal = bool(
        (feat.get("signals") and feat["signals"] != ["通用任务"])
        or strategy != "balanced"
        or nl_pref
        or override_scores
        or stage_kind == "review"
    )
    best_agent = candidates[0]
    best_score = -999.0
    best_reason = ""
    for idx, aid in enumerate(candidates):
        cap = _agent_capability_profile(aid, custom_agents_map)
        aff = float(cap.get("affinity", {}).get(domain, 0.6)) if has_domain_signal else 0.75
        q_norm = float(cap.get("quality_tier", 2)) / 3.0
        s_norm = float(cap.get("speed_tier", 2)) / 3.0
        if strategy == "quality":
            tier_score = 0.65 * q_norm + 0.10 * s_norm
        elif strategy == "fast":
            tier_score = 0.15 * q_norm + 0.65 * s_norm
        else:
            tier_score = 0.35 * q_norm + 0.30 * s_norm

        nl_bonus = float(dom_boosts.get(aid, 0.0)) + float(st_boosts.get(aid, 0.0)) - float(penalties.get(aid, 0.0))
        obs_bonus = (obs_rates.get(aid, 0.66) - 0.66) * 0.45
        learn_bonus = float(override_scores.get(aid, 0.0))
        # Prefer full CLI agents over bare model:* wrappers for code/browser/vision tasks unless NL/learn overrides
        is_cli_agent = not bool(cap.get("is_model"))
        cli_domain_bonus = 0.22 if (has_domain_signal and is_cli_agent and domain in ("code", "browser", "vision") and nl_bonus <= 0.0) else 0.0
        # L2/L3 heterogeneous cross-review: penalize repeating the exact same engine on review stage
        cross_rev_penalty = -0.65 if (stage_kind == "review" and has_non_excluded and aid == clean_excl and nl_bonus <= 0.0) else 0.0
        peer_penalty = -0.95 if (aid in peers and len(candidates) > 1) else 0.0
        cooldown_penalty = -1.50 if (has_healthy_alt and str(aid).strip().lower() in cooldown_map) else 0.0
        local_penalty = -0.85 if (_is_local_model_id(aid, db) and nl_bonus <= 0.0 and len(candidates) > 1) else 0.0
        tie_eps = -idx * 0.005
        total = aff + tier_score + nl_bonus + obs_bonus + learn_bonus + cli_domain_bonus + cross_rev_penalty + peer_penalty + cooldown_penalty + local_penalty + tie_eps
        if total > best_score:
            best_score = total
            best_agent = aid
            parts = [DOMAIN_LABELS.get(domain, domain)]
            if stage_kind == "review" and has_non_excluded and aid != clean_excl:
                parts.append("异构交叉验收")
            elif nl_bonus > 0.2:
                parts.append("命中自然语言偏好")
            elif learn_bonus > 0.1:
                parts.append("沿用历史改派偏好")
            elif has_healthy_alt and cooldown_map:
                parts.append("避开限流冷却引擎")
            elif strategy == "quality":
                parts.append("质量优先")
            elif strategy == "fast":
                parts.append("极速省钱")
            else:
                parts.append("能力匹配")
            lbl = _agent_capability_profile(aid, custom_agents_map).get("label", aid)
            best_reason = f"{' · '.join(parts)} → {lbl}"

    return {
        "agent": best_agent,
        "domain": domain,
        "complexity": complexity,
        "reason": best_reason,
        "matched_pref": "；".join(parsed_nl["matched_rules"][:2]),
    }


def simulate_routing(
    db,
    store_root,
    text: str,
    *,
    policy_override: dict | None = None,
    profile_id: str = "",
    line: str = "personal",
    has_attachments: bool = False,
    task_mode: str = "full",
) -> dict:
    """Dry-run the full multi-stage routing pipeline for the Settings Canvas simulator."""
    from . import agents as agents_mod
    from . import providers, store

    clean_text = str(text or "").strip() or "帮我调研并生成周报"
    prov = providers.list_providers(db, store_root)
    clean_pid = str(profile_id or "").strip().lower()
    if clean_pid:
        policy = providers.resolve_effective_routing_policy(
            db,
            agent_spec=f"route:{clean_pid}",
            text=clean_text,
            flow="brief",
            has_attachments=has_attachments,
            task_mode=task_mode,
        )
    else:
        policy = providers.get_routing_policy(db)
    if isinstance(policy_override, dict):
        merged = dict(policy)
        for k in ("mode", "strategy", "planner", "executor", "executor_fallback", "reviewer", "brief_plan", "nl_preference"):
            if k in policy_override:
                merged[k] = policy_override[k]
        if isinstance(policy_override.get("stages"), list):
            st_list, custom_st = providers._normalize_routing_stages(policy_override.get("stages"), strict=False)
            merged["stages"] = st_list
            merged["custom_stages"] = custom_st
            pl, ex, rv = providers._sync_slots_from_stages(st_list)
            merged["planner"] = pl
            merged["executor"] = ex
            merged["reviewer"] = rv
        if isinstance(policy_override.get("lane_overrides"), dict):
            lanes = dict(policy.get("lane_overrides") or {})
            lanes.update(policy_override["lane_overrides"])
            merged["lane_overrides"] = lanes
        policy = merged

    enabled_cli = set(prov.get("enabled_cli_agents") or [])
    unhealthy_custom = {
        it["id"] for it in (prov.get("custom_agents") or [])
        if isinstance(it, dict) and it.get("health_status") in ("auth_required", "config_error", "missing", "error")
    }
    enabled_custom = {aid for aid in (prov.get("enabled_custom_agents") or []) if aid not in unhealthy_custom}
    ready_models = {it["agent_id"] for it in (prov.get("model_agents") or [])} | {it["agent_id"] for it in (prov.get("items") or []) if it.get("ready")}
    pool = set(enabled_cli) | enabled_custom | ready_models
    if "grokbot" in agents_mod.available():
        pool.add("grokbot")

    clean_text = clean_text
    feat = classify_task_features(clean_text, flow="brief", has_attachments=has_attachments, task_mode=task_mode)
    domain = feat["domain"]
    complexity = feat["complexity"]

    custom_stage_list: list[dict] | None = None
    if policy.get("mode") == "role" and policy.get("custom_stages") and isinstance(policy.get("stages"), list) and policy["stages"]:
        custom_stage_list = list(policy["stages"])
        flow = "custom"
        phases = [str(st.get("name") or f"环节 {i + 1}") for i, st in enumerate(custom_stage_list)]
    elif domain == "quick" and not (policy.get("mode") == "role" and policy.get("brief_plan_effective")):
        flow = "quick"
        phases = ["直接回复"]
    elif domain == "code" and complexity == "deep":
        flow = "build"
        phases = ["调研", "设计", "研发", "测试与验收"]
    elif policy.get("mode") == "role" and policy.get("brief_plan") and policy.get("planner") not in ("auto", policy.get("executor")):
        flow = "brief"
        phases = ["思考规划", "交付草稿", "验收"]
    else:
        flow = "brief"
        phases = ["交付草稿", "验收"]

    model_labels = {
        it["agent_id"]: (it["label"] if it.get("is_pinned") else f"{it['label']} ({it['model']})")
        for it in (prov.get("model_agents") or prov.get("items") or [])
    }
    custom_map = {it["id"]: it for it in (prov.get("custom_agents") or [])}
    steps = []
    for idx, ph in enumerate(phases):
        st_spec = custom_stage_list[idx] if custom_stage_list and idx < len(custom_stage_list) else None
        if st_spec:
            sk = str(st_spec.get("role") or "execute")
        elif ph in store.REVIEW_PHASES:
            sk = "review"
        elif ph in store.PLANNING_PHASES:
            sk = "plan"
        else:
            sk = "execute"

        sim_pool = set(pool)
        if not sim_pool:
            sim_pool = {"antigravity", "codex", "claude"}
        res = resolve_route(
            db,
            text=clean_text,
            flow=flow,
            stage=idx,
            stage_kind=sk,
            line=line,
            pool=sim_pool,
            running_peers=set(),
            has_attachments=has_attachments,
            task_mode=task_mode,
            routing_policy=policy,
            stage_spec=st_spec,
        )
        aid = res["agent"]
        st_mp = {}
        if isinstance(res.get("model_params"), dict) and res.get("model_params"):
            st_mp = providers.compact_model_params(res.get("model_params"))
        elif st_spec and isinstance(st_spec.get("model_params"), dict) and st_spec.get("model_params") and (st_spec.get("agent") == aid or st_spec.get("agent") == "auto"):
            st_mp = providers.compact_model_params(st_spec.get("model_params"))
        elif policy.get("mode") == "role":
            pol_stages = list(policy.get("stages") or [])
            iter_stages = reversed(pol_stages) if sk == "review" else pol_stages
            for pst in iter_stages:
                if pst.get("role") == sk and pst.get("agent") == aid and pst.get("model_params"):
                    st_mp = providers.compact_model_params(pst.get("model_params"))
                    break
            if not st_mp and sk == "execute" and policy.get("executor_fallback") == aid and policy.get("executor_fallback_params"):
                st_mp = providers.compact_model_params(policy.get("executor_fallback_params"))
        cap = _agent_capability_profile(aid, custom_map)
        lbl = model_labels.get(aid) or cap.get("label") or aid
        short_lbl = cap.get("short_label") or lbl
        steps.append({
            "stage": idx,
            "stage_id": st_spec.get("id", "") if st_spec else "",
            "phase": ph,
            "title": ph,
            "duty": st_spec.get("duty", "") if st_spec else "",
            "role": sk,
            "role_label": st_spec.get("role_label", "") if st_spec else "",
            "agent": aid,
            "label": lbl,
            "short_label": short_lbl,
            "model_params": st_mp,
            "is_model": bool(aid.startswith("model:")),
            "available": aid in pool,
            "reason": res["reason"],
        })

    nl_src = str(policy.get("dispatch_skill") or "") if policy.get("kind") == "skill_dispatch" else str(policy.get("nl_preference") or "")
    parsed_nl = parse_nl_preference(nl_src, pool or None)
    return {
        "text": clean_text,
        "domain": domain,
        "domain_label": DOMAIN_LABELS.get(domain, domain),
        "complexity": complexity,
        "signals": feat["signals"],
        "flow": flow,
        "phases": phases,
        "steps": steps,
        "parsed_rules": parsed_nl["matched_rules"],
        "matched_profile_name": str(policy.get("matched_profile_name") or policy.get("profile_name") or ""),
        "summary": " → ".join(f"{s['phase']}:{s['short_label']}" for s in steps),
    }
