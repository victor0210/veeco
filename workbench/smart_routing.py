"""Zero-enumeration 3-layer smart routing, NL preference parser, and live pipeline simulator."""
import json
import re

from .store import now, one, rows

ROUTING_STRATEGIES = ("quality", "balanced", "fast")
ROUTING_LANE_KEYS = ("computer_use", "code", "analysis", "quick")

AGENT_CAPABILITIES = {
    "antigravity": {
        "label": "Antigravity",
        "short_label": "Agy",
        "is_model": False,
        "quality_tier": 3,
        "speed_tier": 2,
        "affinity": {"browser": 1.0, "vision": 0.95, "analysis": 0.88, "code": 0.72, "quick": 0.72},
    },
    "codex": {
        "label": "Codex",
        "short_label": "Codex",
        "is_model": False,
        "quality_tier": 3,
        "speed_tier": 2,
        "affinity": {"code": 1.0, "analysis": 0.75, "vision": 0.70, "browser": 0.50, "quick": 0.75},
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
    r"(代码|接口|单测|测试|报错|修复|重构|脚本|编译|部署|数据库|\bsql\b|\bapi\b|\bbug\b|\bgit\b|\bpr\b|\bcommit\b|\btest\b|pytest|unittest|python|react|node)",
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
) -> dict:
    """Deterministic zero-latency task feature classifier."""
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

    if flow == "quick" or _QUICK_RE.match(clean) or (_SIMPLE_QA_RE.search(clean) and not has_code and not has_browser):
        signals.append("轻量直出")
        return {"domain": "quick", "complexity": "quick", "signals": signals}
    if has_browser:
        return {"domain": "browser", "complexity": "deep" if len(clean) > 40 else "standard", "signals": signals}
    if has_attachments:
        return {"domain": "vision", "complexity": "standard", "signals": signals}
    if has_code and not (has_analysis and not re.search(r"(改|写|修|跑|测试|接口|bug)", clean, re.I)):
        comp = "deep" if (flow == "build" or len(clean) > 70) else "standard"
        return {"domain": "code", "complexity": comp, "signals": signals}
    if has_analysis or flow in ("build", "research", "writing"):
        comp = "deep" if (flow in ("build", "research") or len(clean) > 80) else "standard"
        return {"domain": "analysis", "complexity": comp, "signals": signals}
    if is_short and "?" in clean or "？" in clean or "是什么" in clean or "怎么" in clean:
        signals.append("短句问答")
        return {"domain": "quick", "complexity": "quick", "signals": signals}
    return {"domain": "analysis", "complexity": "standard", "signals": signals or ["通用任务"]}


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

    feat = classify_task_features(text, flow=flow, has_attachments=has_attachments, task_mode=task_mode)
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

    # 3) Default deterministic priority (Agent first -> Cloud Model -> Local Model)
    # Hard capability gate: computer_use / visual attachments require a Cua/vision-capable agent when available.
    candidates = _candidate_order(pool_set, db=db, policy=policy)
    parsed_nl = parse_nl_preference(nl_pref, pool_set)
    override_scores = load_domain_override_scores(db, line, domain)
    has_active_smart_bias = (
        strategy != "balanced"
        or bool(nl_pref)
        or bool(override_scores)
        or any(str(v or "auto") != "auto" for v in lane_ov.values())
    )
    if not has_active_smart_bias and mode == "auto":
        if (task_mode == "computer_use" or has_attachments) and "antigravity" in pool_set:
            return {
                "agent": "antigravity",
                "domain": domain,
                "complexity": complexity,
                "reason": "桌面操控 / 视觉附件硬能力匹配 → Antigravity",
                "matched_pref": "",
            }
        non_local = [a for a in candidates if not _is_local_model_id(a, db)]
        primary_pool = non_local if non_local else candidates
        idle_pool = [a for a in primary_pool if a not in peers]
        picked = idle_pool[0] if idle_pool else primary_pool[0]
        lbl = _agent_capability_profile(picked).get("label", picked)
        is_model_pick = str(picked).startswith("model:")
        reason = (
            f"默认调度 · 列表首个可用 Agent → {lbl}"
            if not is_model_pick
            else (f"默认调度 · 无可用 Agent，使用首个模型 → {lbl}")
        )
        return {
            "agent": picked,
            "domain": domain,
            "complexity": complexity,
            "reason": reason,
            "matched_pref": "",
        }

    obs_rates = _observation_rates(db, line, flow, stage, candidates)
    dom_boosts = parsed_nl["domain_boosts"].get(domain, {})
    st_boosts = parsed_nl["stage_boosts"].get(stage_kind, {})
    penalties = parsed_nl["penalties"]

    custom_agents_map = {}
    if db is not None:
        from . import custom_agents
        custom_agents_map = {a["id"]: a for a in custom_agents.list_custom_agents(db)}

    best_agent = candidates[0]
    best_score = -999.0
    best_reason = ""
    for idx, aid in enumerate(candidates):
        cap = _agent_capability_profile(aid, custom_agents_map)
        aff = float(cap.get("affinity", {}).get(domain, 0.6))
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
        peer_penalty = -0.95 if (aid in peers and len(candidates) > 1) else 0.0
        local_penalty = -0.85 if (_is_local_model_id(aid, db) and nl_bonus <= 0.0 and len(candidates) > 1) else 0.0
        tie_eps = -idx * 0.0001
        total = aff + tier_score + nl_bonus + obs_bonus + learn_bonus + peer_penalty + local_penalty + tie_eps
        if total > best_score:
            best_score = total
            best_agent = aid
            parts = [DOMAIN_LABELS.get(domain, domain)]
            if nl_bonus > 0.2:
                parts.append("命中自然语言偏好")
            elif learn_bonus > 0.1:
                parts.append("沿用历史改派偏好")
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
