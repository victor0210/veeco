"""Multi-agent live working context cards, smart A/B task routing, dependency wakeup & synthesis."""
import json
import re

from .store import (
    PLANNING_PHASES,
    REVIEW_PHASES,
    Problem,
    confirm,
    continue_task,
    create_candidate,
    event,
    is_quick_request,
    meta_prefix_rows,
    now,
    one,
    pack,
    rows,
    task_phases,
    task_stage_specs,
    uid,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_context_cards(
  task TEXT PRIMARY KEY REFERENCES tasks ON DELETE CASCADE,
  line TEXT NOT NULL REFERENCES lines,
  goal TEXT DEFAULT '',
  intent TEXT DEFAULT '',
  entities_json TEXT DEFAULT '[]',
  touched_files_json TEXT DEFAULT '[]',
  findings TEXT DEFAULT '',
  open_questions TEXT DEFAULT '',
  status TEXT DEFAULT 'active',
  updated INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_context_cards_line ON task_context_cards(line, updated DESC);

CREATE TABLE IF NOT EXISTS task_links(
  id TEXT PRIMARY KEY,
  line TEXT NOT NULL REFERENCES lines,
  src_task TEXT NOT NULL REFERENCES tasks ON DELETE CASCADE,
  dst_task TEXT NOT NULL REFERENCES tasks ON DELETE CASCADE,
  kind TEXT NOT NULL,
  score REAL DEFAULT 0,
  reason TEXT DEFAULT '',
  shared_entities TEXT DEFAULT '[]',
  conflict_items TEXT DEFAULT '[]',
  created INTEGER NOT NULL,
  UNIQUE(src_task, dst_task, kind)
);
CREATE INDEX IF NOT EXISTS idx_task_links_line ON task_links(line, created DESC);
CREATE INDEX IF NOT EXISTS idx_task_links_src ON task_links(src_task);
CREATE INDEX IF NOT EXISTS idx_task_links_dst ON task_links(dst_task);
"""

ACTIVE_STATUSES = ("queued", "running", "waiting", "paused", "blocked")
LINK_KINDS = ("context_ref", "depends_on", "merged_into", "synthesizes")
ENGINE_ORDER = ("codex", "antigravity", "deepseek", "grokbot")
COLLAB_PARENT_META_PREFIX = "task_collab_parent:"


def classify_task_stage(db, tid: str, flow: str = "brief", stage: int = 0, status: str = "") -> dict:
    """Classify a task's current lifecycle phase bucket for stage-aware integration routing."""
    clean_status = str(status or "").strip().lower()
    clean_flow = str(flow or "brief").strip().lower() or "brief"
    phases = task_phases(db, tid, clean_flow)
    specs = task_stage_specs(db, tid)
    total = max(1, len(phases))
    cur_idx = max(0, min(total - 1, int(stage or 0)))
    cur_name = phases[cur_idx] if cur_idx < len(phases) else f"阶段 {cur_idx + 1}"
    cur_role = str(specs[cur_idx].get("role") or "") if cur_idx < len(specs) else ""
    next_idx = cur_idx + 1
    next_name = phases[next_idx] if next_idx < len(phases) else "后续续跑"
    next_role = str(specs[next_idx].get("role") or "") if next_idx < len(specs) else ""
    next_is_review = bool(
        next_idx < len(phases)
        and (next_role == "review" or phases[next_idx] in REVIEW_PHASES)
    )

    if clean_status == "done":
        bucket = "done"
    elif clean_status == "publishing":
        bucket = "reviewing"
    elif clean_status in ("queued", "waiting", "paused", "blocked") and cur_idx == 0:
        bucket = "not_started"
    elif cur_role == "review" or cur_name in REVIEW_PHASES:
        bucket = "reviewing"
    elif cur_role == "plan" or cur_name in PLANNING_PHASES:
        bucket = "planning"
    else:
        bucket = "executing"

    return {
        "phase_bucket": bucket,
        "stage_idx": cur_idx,
        "stage_name": cur_name,
        "total_stages": total,
        "next_stage_idx": next_idx,
        "next_stage_name": next_name,
        "next_is_review": next_is_review,
        "phases": phases,
    }


def set_collab_parent(
    db,
    child_tid: str,
    parent_tid: str,
    *,
    integration_mode: str = "parallel_branch",
    anchor_stage_idx: int = 0,
    reason: str = "",
) -> dict:
    """Attach a collaborative child task (parallel_branch / sequence_wait) to its host task's Matter."""
    cid = str(child_tid or "").strip()
    pid = str(parent_tid or "").strip()
    if not cid or not pid or cid == pid:
        return {}
    payload = {
        "parent_task_id": pid,
        "integration_mode": str(integration_mode or "parallel_branch").strip().lower(),
        "anchor_stage_idx": max(0, int(anchor_stage_idx or 0)),
        "reason": str(reason or "").strip()[:240],
        "created_at": now(),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (COLLAB_PARENT_META_PREFIX + cid, pack(payload)),
    )
    return payload


def get_collab_parent(db, child_tid: str) -> dict | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (COLLAB_PARENT_META_PREFIX + str(child_tid or ""),)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, dict) and str(parsed.get("parent_task_id") or "").strip():
            return parsed
    except (ValueError, TypeError):
        pass
    return None


def collab_parent_map(db) -> dict[str, dict]:
    """Batch-load all child_tid -> parent metadata mappings."""
    out: dict[str, dict] = {}
    for row in meta_prefix_rows(db, COLLAB_PARENT_META_PREFIX):
        key = str(row["key"] or "")
        cid = key[len(COLLAB_PARENT_META_PREFIX):].strip()
        if not cid or not row["value"]:
            continue
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict) and str(parsed.get("parent_task_id") or "").strip():
                out[cid] = parsed
        except (ValueError, TypeError):
            continue
    return out


def list_collab_children(db, parent_tid: str) -> list[dict]:
    """List child tasks attached to `parent_tid` ordered by creation time."""
    pid = str(parent_tid or "").strip()
    if not pid:
        return []
    pmap = collab_parent_map(db)
    kids = []
    for cid, info in pmap.items():
        if str(info.get("parent_task_id") or "") == pid:
            kids.append({"child_task_id": cid, **info})
    kids.sort(key=lambda x: (int(x.get("created_at") or 0), str(x.get("child_task_id") or "")))
    return kids

_DOMAIN_RE = re.compile(r"(?:https?://)?([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?::\d+)?(?:/[^\s`\"')\]>]+)?")
_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z0-9_./-]+\.(?:csv|tsv|md|markdown|json|jsonl|py|js|mjs|cjs|ts|tsx|jsx|vue|svelte|css|scss|sass|less|html|htm|xml|yaml|yml|toml|sql|sh|zsh|swift|rs|go|c|h|cpp|java|kt|kts|rb|php|dart|xlsx|pdf|png|jpg|jpeg|webp|gif|txt|svg))(?![A-Za-z0-9_])",
    re.I,
)
_ASCII_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,}|[0-9]{2,}[A-Za-z0-9_-]*")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]+")

_STOPWORDS = frozenset({
    "帮我", "一下", "一个", "这个", "那个", "可以", "需要", "任务", "问题", "输出",
    "给我", "看看", "整理", "分析", "怎么", "什么", "如何", "我们", "进行", "当前",
    "使用", "生成", "完成", "请帮", "内容", "结果", "相关", "以及", "或者", "如果",
    "因为", "所以", "就是", "还是", "没有", "一些", "所有", "部分", "方面", "情况",
    "the", "and", "for", "with", "this", "that", "from", "into", "about", "please",
    "help", "make", "give", "show", "find", "check", "report", "task", "file",
})
_REFINEMENT_CUES = (
    "基于", "继续", "刚才", "上面", "前面", "此前", "上一步", "延续", "接着",
    "顺便", "顺手", "再查", "进一步", "整理成", "转成", "合并到", "并入", "补一列", "补充一下", "补充一",
)
_SYSTEM_CONTEXT_FOOTER_RE = re.compile(r"\n\n---\n(?:延续参考对话|延续参考任务|当前聚焦上下文)：[\s\S]*$")
_WRITE_ACTION_RE = re.compile(
    r"修改|改一下|改下|改成|改为|改掉|改代码|写代码|改样式|修一下|修下|修复|修\s*bug|重构|实现|新增|加上|加个|加一个|补上|补个|补全|补充|补一列|"
    r"一起设计|设计好|一并设计|顺便设计|适配|接入|删掉|去掉|移除|隐藏|替换|换成|统一成|统一改|统一一下|调整一下|调整下|优化一下|优化下|处理一下|处理下|更新一下|重写|"
    r"合并到|并入|帮我把|顺便把|顺手把|顺便改|顺手改|顺便修|顺手修|把.{1,24}(?:改|修|调|删|去|换|统一|挪|移|加|补|设计)|"
    r"\b(?:fix|change|modify|update|edit|refactor|implement|remove|delete|replace|unify|adjust|add)\b",
    re.I,
)
_ADVICE_ONLY_RE = re.compile(
    r"先别(?:改|动)|暂不(?:改|动)|不要(?:实际)?(?:改|动)|(?:只|仅)(?:需|想)?(?:分析|评估|讨论|建议|看看)|(?:给|提)(?:点|些|个)?建议"
)
_QUESTION_ONLY_RE = re.compile(
    r"(?:是不是|是否|为什么|为啥|怎么回事|什么原因|对不对|有没有|一样吗|一致吗|正常吗|哪里不同|哪里不对|啥区别|什么区别|吗[？?]?$|呢[？?]?$|[？?]$)"
)
_INSPECT_QUERY_RE = re.compile(r"^(?:帮我|请)?(?:看看|看下|查一下|查查|确认一下|核对一下|对比一下|问一下|问下)")
_DEICTIC_FOLLOWUP_RE = re.compile(
    r"这里|这处|这个页面|这个下拉|这个按钮|这个地方|截图里|顺便|顺手|一起改|也改|再改|刚才|刚刚|上一步|继续|接着"
)
_NEW_TOPIC_RE = re.compile(r"另外(?:建|做|写|开|新|帮我新)|新开一个|独立(?:开|建|做)|顺便新开|另开一个|单独(?:开|做|建)")
_GENERIC_UI_ASCII = frozenset({
    "ui", "ux", "css", "scss", "less", "rgb", "rgba", "hsl", "hex", "px", "rem", "em",
    "bug", "fix", "todo", "ok", "png", "jpg", "jpeg", "webp", "svg", "gif",
})
_HEX_COLOR_RE = re.compile(r"^[0-9a-f]{3,8}$", re.I)
_DISTINCT_DOMAIN_NOUN_RE = re.compile(
    r"账单|发票|支付|结算|退款|登录|注册|鉴权|权限|设置页|个人中心|报表|导出|导入|通知|邮件|日历|搜索|看板|首页|导航栏|侧边栏|页脚|定价|套餐|会员|工单|监控|日志|埋点|部署|迁移|数据库"
)
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_DELIVERABLE_EXTS = frozenset({"md", "markdown", "csv", "tsv", "xlsx", "pdf", "txt", "html", "htm", "json"})
_DELIVERABLE_CREATE_RE = re.compile(
    r"(?:并?写|生成|导出|输出|保存为?|创建|新建|整理成|写成)\s*[`'\"]?([A-Za-z0-9_./-]+\.(?:md|markdown|csv|tsv|xlsx|pdf|txt|html|htm|json))",
    re.I,
)


def split_composer_text(text: str) -> tuple[str, str]:
    """Separate composer-generated transport blocks from authored text.

    A selection without typed text is valid context, but cannot independently
    request work. These markers are the existing composer wire format.
    """
    raw = str(text or "").replace("\r\n", "\n").strip()
    for marker in ("[附带上下文]\n", "---\n[veeco-ui-annotations]\n",
                   "---\n延续参考对话：", "---\n延续参考任务：", "---\n当前聚焦上下文："):
        if raw.startswith(marker):
            return "", raw
    positions = [offset for marker in ("\n\n[附带上下文]\n", "\n\n---\n[veeco-ui-annotations]\n")
                 if (offset := raw.find(marker)) >= 0]
    legacy = _SYSTEM_CONTEXT_FOOTER_RE.search(raw)
    if legacy:
        positions.append(legacy.start())
    if not positions:
        return raw, ""
    offset = min(positions)
    return raw[:offset].strip(), raw[offset:].strip()


def strip_context_footer(text: str) -> str:
    return _SYSTEM_CONTEXT_FOOTER_RE.sub("", str(text or "")).strip()


def is_readonly_inspection(title: str, body: str, *, flow: str = "") -> bool:
    """Return True when the message is a read-only acceptance check / question rather than a modification."""
    clean_flow = str(flow or "").strip().lower()
    if clean_flow == "archive":
        return False
    clean_body = strip_context_footer(body)
    clean_title = str(title or "").strip()
    combined = f"{clean_title}\n{clean_body}".strip() if clean_title and clean_body and clean_title != clean_body else (clean_body or clean_title)
    if not combined:
        return False
    if _ADVICE_ONLY_RE.search(combined):
        return True
    if _WRITE_ACTION_RE.search(combined):
        return False
    if clean_flow == "build":
        return False
    return bool(_QUESTION_ONLY_RE.search(combined) or _INSPECT_QUERY_RE.search(combined))


def _has_distinct_new_deliverable(body: str, peer_files: dict[str, str]) -> bool:
    """Return True when the prompt asks to create a new non-code deliverable absent from the peer task."""
    for m in _DELIVERABLE_CREATE_RE.finditer(str(body or "")):
        raw = str(m.group(1) or "").strip().strip("`'\"").lstrip("./")
        if not raw:
            continue
        ext = raw.rsplit(".", 1)[-1].lower() if "." in raw else ""
        if ext not in _DELIVERABLE_EXTS:
            continue
        low = raw.lower()
        base = low.rsplit("/", 1)[-1]
        if low not in peer_files and base not in peer_files:
            return True
    return False


def _json_list(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(x) for x in raw if str(x).strip()]
    try:
        parsed = json.loads(raw or "[]")
        return [str(x) for x in parsed if str(x).strip()] if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _split_identifier_parts(raw: str) -> list[str]:
    """Split snake_case, kebab-case, dot-separated, and CamelCase identifiers into lowercase parts."""
    out: list[str] = []
    for seg in re.split(r"[_.\-/]+", str(raw or "")):
        if not seg:
            continue
        for sub in _CAMEL_BOUNDARY_RE.split(seg):
            low = sub.lower()
            if len(low) >= 2 and low not in _STOPWORDS:
                out.append(low)
    return out


def extract_signals(title: str, body: str, extra_files: list[str] | None = None) -> dict:
    """Extract normalized domains, file paths, lexical tokens, and display entities."""
    text = f"{title or ''}\n{body or ''}"
    domains: list[str] = []
    seen_dom = set()
    for m in _DOMAIN_RE.finditer(text):
        host = m.group(1).lower().removeprefix("www.")
        # Avoid confusing filenames like foo.csv with web domains unless multi-part/tld is non-file
        if re.search(r"\.(csv|tsv|md|py|js|ts|tsx|jsx|vue|svelte|css|scss|less|html|json|txt|png|jpg|webp|gif|pdf|xlsx|swift|sql|sh)$", host):
            continue
        if host and host not in seen_dom:
            seen_dom.add(host)
            domains.append(host)

    files: list[str] = []
    seen_files = set()
    for raw_f in [*(_FILE_RE.findall(text)), *(extra_files or [])]:
        clean = str(raw_f or "").strip().strip("`'\"").lstrip("./")
        if not clean:
            continue
        low = clean.lower()
        if low not in seen_files:
            seen_files.add(low)
            files.append(clean)

    tokens: set[str] = set()
    entities: list[str] = []
    seen_ent = set()

    def _add_entity(e: str):
        k = e.lower()
        if k not in seen_ent:
            seen_ent.add(k)
            entities.append(e)

    for d in domains:
        tokens.add(d)
        for seg in d.split("."):
            if len(seg) >= 3 and seg not in _STOPWORDS and seg not in ("com", "org", "net", "edu", "gov", "io"):
                tokens.add(seg)
        _add_entity(d)

    for f in files:
        base = f.rsplit("/", 1)[-1]
        tokens.add(base.lower())
        for seg in _split_identifier_parts(base):
            tokens.add(seg)
        _add_entity(f)

    for m in _ASCII_RE.finditer(text):
        raw_tok = m.group(0)
        tok = raw_tok.lower()
        if len(tok) >= 2 and tok not in _STOPWORDS:
            tokens.add(tok)
            for sub in _split_identifier_parts(raw_tok):
                tokens.add(sub)
            _add_entity(tok)

    for run in _HAN_RE.findall(text):
        n = len(run)
        if n < 2:
            continue
        for k in (2, 3):
            for i in range(0, n - k + 1):
                gram = run[i : i + k]
                if gram not in _STOPWORDS:
                    tokens.add(gram)
                    if k == 2 and len(entities) < 24:
                        _add_entity(gram)

    return {
        "domains": domains[:10],
        "files": files[:20],
        "tokens": tokens,
        "entities": entities[:18],
    }


def extract_findings(text: str, live_summary: str = "") -> tuple[str, str]:
    """Distill concise key conclusions and open verification items from draft/delivery text."""
    raw = str(text or "").strip()
    if not raw:
        return (str(live_summary or "").strip()[:280], "")
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("```")]
    findings = ""
    for ln in lines[:12]:
        clean = re.sub(r"^\*\*核心结论\*\*[:：]?\s*", "", ln)
        clean = re.sub(r"^核心结论[:：]?\s*", "", clean)
        clean = re.sub(r"^#{1,4}\s*", "", clean).strip()
        if clean:
            findings = clean
            break
    if not findings and live_summary:
        findings = str(live_summary or "").strip()
    findings = findings[:280]

    q_items: list[str] = []
    for ln in lines:
        if any(marker in ln for marker in ("待验证", "待确认", "缺失", "风险", "未满足", "失败")):
            cleaned = re.sub(r"^[-*•\d.]+\s*", "", ln).strip()
            if cleaned and cleaned != findings:
                q_items.append(cleaned[:110])
        if len(q_items) >= 2:
            break
    open_q = "；".join(q_items)[:240]
    return findings, open_q


def _recent_turn_snippets(db, tid: str, *, limit: int = 2) -> str:
    """Pull latest user turns/materials so long multi-round tasks keep their current focus in context cards."""
    evs = rows(
        db,
        "SELECT kind, body FROM events WHERE task=? AND kind IN ('turn_user','material') ORDER BY id DESC LIMIT ?",
        (tid, limit),
    )
    parts: list[str] = []
    for ev in reversed(evs):
        raw = str(ev.get("body") or "").strip()
        if not raw:
            continue
        if ev.get("kind") == "turn_user":
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    raw = str(parsed.get("prompt") or "").strip()
            except (ValueError, TypeError):
                pass
        if raw:
            parts.append(strip_context_footer(raw)[:320])
    return "\n".join(parts)


def _compute_card_payload(db, tid: str, *, live_summary: str = "") -> dict | None:
    row = db.execute(
        """SELECT t.id,t.line,t.status,t.stage,t.updated,c.title,c.body,c.goal,c.flow,c.agent
           FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?""",
        (tid,),
    ).fetchone()
    if not row:
        return None
    art_rows = rows(db, "SELECT rel_path, name, kind FROM task_artifacts WHERE task=? ORDER BY updated DESC LIMIT 20", (tid,))
    extra_files = [a["rel_path"] for a in art_rows]
    recent_turns = _recent_turn_snippets(db, tid, limit=2)
    deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
    step = db.execute("SELECT output FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1", (tid,)).fetchone()
    body_text = (deliv["body"] if deliv else "") or (step["output"] if step else "")
    findings, open_q = extract_findings(body_text, live_summary=live_summary)
    sig_body = "\n".join(x for x in (row["body"], recent_turns, findings, live_summary) if x)
    sigs = extract_signals(row["title"], sig_body, extra_files=extra_files)
    card_status = "done" if row["status"] == "done" else "active"
    return {
        "task": tid,
        "line": row["line"],
        "goal": row["goal"] or "",
        "intent": (row["title"] or row["body"] or "")[:180],
        "entities": sigs["entities"],
        "touched_files": sigs["files"],
        "findings": findings,
        "open_questions": open_q,
        "status": card_status,
        "updated": int(row["updated"] or now()),
    }


def upsert_context_card(db, tid: str, *, live_summary: str = "") -> dict | None:
    card = _compute_card_payload(db, tid, live_summary=live_summary)
    if not card:
        return None
    existing = db.execute("SELECT touched_files_json FROM task_context_cards WHERE task=?", (tid,)).fetchone()
    merged_files: list[str] = []
    seen_f: set[str] = set()
    for fp in [*(card.get("touched_files") or []), *(_json_list(existing["touched_files_json"]) if existing else [])]:
        low = str(fp or "").strip().lower()
        if low and low not in seen_f:
            seen_f.add(low)
            merged_files.append(str(fp).strip())
    card["touched_files"] = merged_files[:24]
    stamp = now()
    db.execute(
        """INSERT INTO task_context_cards(task,line,goal,intent,entities_json,touched_files_json,findings,open_questions,status,updated)
           VALUES(?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(task) DO UPDATE SET
             line=excluded.line,
             goal=excluded.goal,
             intent=excluded.intent,
             entities_json=excluded.entities_json,
             touched_files_json=excluded.touched_files_json,
             findings=CASE WHEN excluded.findings!='' THEN excluded.findings ELSE task_context_cards.findings END,
             open_questions=CASE WHEN excluded.open_questions!='' THEN excluded.open_questions ELSE task_context_cards.open_questions END,
             status=excluded.status,
             updated=excluded.updated""",
        (
            card["task"],
            card["line"],
            card["goal"],
            card["intent"],
            pack(card["entities"]),
            pack(card["touched_files"]),
            card["findings"],
            card["open_questions"],
            card["status"],
            stamp,
        ),
    )
    card["updated"] = stamp
    return card


def get_context_card(db, tid: str) -> dict | None:
    row = db.execute("SELECT * FROM task_context_cards WHERE task=?", (tid,)).fetchone()
    if row:
        return {
            "task": row["task"],
            "line": row["line"],
            "goal": row["goal"] or "",
            "intent": row["intent"] or "",
            "entities": _json_list(row["entities_json"]),
            "touched_files": _json_list(row["touched_files_json"]),
            "findings": row["findings"] or "",
            "open_questions": row["open_questions"] or "",
            "status": row["status"] or "active",
            "updated": int(row["updated"] or 0),
        }
    return _compute_card_payload(db, tid)


def _norm_file_keys(paths: list[str]) -> dict[str, str]:
    """Map normalized lowercase basename & rel_path -> display name for conflict checks."""
    out: dict[str, str] = {}
    for p in paths or []:
        clean = str(p or "").strip()
        if not clean:
            continue
        out[clean.lower()] = clean
        base = clean.rsplit("/", 1)[-1].lower()
        out.setdefault(base, clean)
    return out


def _pick_distinct_engine(peer_agent: str, available_agents: set[str] | None) -> str:
    avail = set(available_agents or ())
    for eng in ENGINE_ORDER:
        if eng in avail and eng != peer_agent:
            return eng
    for eng in ENGINE_ORDER:
        if eng in avail:
            return eng
    return ""


def analyze_routing(
    db,
    line: str,
    title: str,
    body: str,
    *,
    goal: str = "",
    flow: str = "brief",
    agent: str = "auto",
    target: str = "",
    exclude_task: str = "",
    available_agents: set[str] | None = None,
) -> dict:
    """Read-only A/B routing recommendation inside the same org line."""
    if str(flow or "").strip().lower() == "quick" or is_quick_request(title, body, target=target):
        return {
            "decision": "independent",
            "score": 0.0,
            "explanation": "轻量直出对话无需关联历史上下文。",
            "recommended_agent": "",
            "top_match": None,
            "matches": [],
            "conflicts": [],
        }
    clean_line = str(line or "").strip() or "personal"
    clean_excl = str(exclude_task or "").strip()
    stamp = now()
    peers = rows(
        db,
        """SELECT t.id,t.line,t.status,t.stage,t.updated,c.title,c.body,c.goal,c.flow,c.agent,c.target
           FROM tasks t JOIN candidates c ON c.id=t.id
           WHERE t.line=?
             AND c.flow != 'quick'
             AND (? = '' OR t.id != ?)
             AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:'||t.id)
             AND (t.status IN ('queued','running','waiting','paused','blocked')
                  OR (t.status='done' AND t.updated>=?))
           ORDER BY CASE WHEN t.status='running' THEN 0 WHEN t.status IN ('queued','blocked') THEN 1 WHEN t.status='done' THEN 2 ELSE 3 END,
                    t.updated DESC
           LIMIT 20""",
        (clean_line, clean_excl, clean_excl, stamp - 86400),
    )
    peers = [p for p in peers if not is_quick_request(p.get("title") or "", p.get("body") or "", target=p.get("target") or "")]
    clean_body = strip_context_footer(body)
    sigs_b = extract_signals(title, clean_body)
    b_tok = sigs_b["tokens"]
    b_files = _norm_file_keys(sigs_b["files"])
    low_text = f"{title or ''}\n{clean_body}".lower()
    refinement_cue = any(cue in low_text for cue in _REFINEMENT_CUES)

    from . import line_context
    line_ctx = line_context.get_line_context(db, clean_line)
    has_local_repo = bool(line_ctx.get("root_path") and line_ctx.get("path_exists"))
    serial_root_guard = bool(has_local_repo and line_ctx.get("git_mode") == "serial")
    b_readonly = is_readonly_inspection(title, clean_body, flow=flow)
    b_is_write = (not b_readonly) and (
        str(flow or "").strip().lower() == "build"
        or bool(_WRITE_ACTION_RE.search(f"{title or ''}\n{clean_body}"))
    )

    b_project_target = ""
    if target:
        t_row = db.execute("SELECT id,kind,name FROM targets WHERE id=? AND line=?", (target, clean_line)).fetchone()
        if t_row and t_row["kind"] == "project":
            b_project_target = t_row["id"]

    matches = []
    for p in peers:
        card = get_context_card(db, p["id"])
        findings = (card.get("findings") if card else "") or ""
        p_files_raw = (card["touched_files"] if card else [])
        recent_turns = _recent_turn_snippets(db, p["id"], limit=2)
        peer_body_all = "\n".join(x for x in (p.get("body") or "", recent_turns, findings) if x)
        sigs_a = extract_signals(p["title"], peer_body_all, extra_files=p_files_raw)
        a_tok = sigs_a["tokens"]
        shared = sorted(a_tok & b_tok)
        shared_display = [x for x in sigs_b["entities"] if x.lower() in (a_tok & b_tok)][:6]
        if not shared_display:
            shared_display = shared[:6]

        overlap = (len(shared) / max(1, min(len(a_tok), len(b_tok)))) if (a_tok and b_tok) else 0.0
        jaccard = (len(shared) / max(1, len(a_tok | b_tok))) if (a_tok or b_tok) else 0.0
        entity_score = 0.68 * overlap + 0.32 * jaccard

        dom_shared = set(sigs_a["domains"]) & set(sigs_b["domains"])
        if dom_shared:
            entity_score = min(1.0, entity_score + 0.24)
        ascii_shared = [tok for tok in shared if re.match(r"^[a-z0-9][a-z0-9_.-]{2,}$", tok)]
        if len(ascii_shared) >= 2:
            entity_score = min(1.0, entity_score + 0.14)
        elif ascii_shared and len(shared) >= 2:
            entity_score = min(1.0, entity_score + 0.08)

        # Feature/title anchor match prevents long-body Chinese n-grams from diluting exact topic hits.
        title_clean = str(p.get("title") or "").strip().lower()
        title_bonus = 0.0
        if len(title_clean) >= 4 and title_clean in low_text:
            title_bonus = 0.34
        else:
            a_title_tok = extract_signals(p.get("title") or "", "")["tokens"]
            if a_title_tok:
                t_shared = a_title_tok & b_tok
                t_hit = len(t_shared) / len(a_title_tok)
                if t_hit >= 0.7 and len(t_shared) >= 2:
                    title_bonus = 0.28
                elif t_hit >= 0.5 and len(t_shared) >= 2:
                    title_bonus = 0.16
        if title_bonus > 0:
            entity_score = min(1.0, entity_score + title_bonus)

        a_files = _norm_file_keys(sigs_a["files"] + p_files_raw)
        file_overlap_keys = set(a_files.keys()) & set(b_files.keys())
        if file_overlap_keys:
            entity_score = min(1.0, entity_score + 0.28)
        is_peer_active = p["status"] != "done"
        conflicts = sorted({b_files[k] for k in file_overlap_keys}) if is_peer_active else []
        if is_peer_active and b_project_target and p["target"] == b_project_target:
            conflicts.append("同项目发布目标")
        if is_peer_active and serial_root_guard and (p.get("flow") == "build" or flow == "build"):
            conflicts.append("同项目目录串行保护")

        goal_bonus = 0.35 if (goal and p["goal"] and goal == p["goal"]) else 0.0
        cue_bonus = (0.20 if (refinement_cue and (shared or goal_bonus > 0)) else 0.0)
        score = round(min(1.0, entity_score + goal_bonus + cue_bonus), 3)

        # Separate write-conflict probability (0.0 for readonly/done, high for shared files/module/serial lock).
        a_is_write = (p.get("flow") == "build") or bool(_WRITE_ACTION_RE.search(f"{p.get('title') or ''}\n{peer_body_all}"))
        distinct_deliverable = _has_distinct_new_deliverable(clean_body, a_files)
        explicit_disjoint_files = bool(b_files and a_files and not file_overlap_keys and not serial_root_guard)
        conflict_score = 0.0
        if is_peer_active and not b_readonly:
            if file_overlap_keys:
                conflict_score = max(conflict_score, 0.90)
            if b_project_target and p["target"] == b_project_target:
                conflict_score = max(conflict_score, 0.85)
            if serial_root_guard and (p.get("flow") == "build" or flow == "build"):
                conflict_score = max(conflict_score, 0.78)
            if b_is_write and a_is_write and score >= 0.48 and not distinct_deliverable:
                if explicit_disjoint_files:
                    # Both tasks explicitly name non-overlapping files in a non-serial repo -> low write conflict.
                    conflict_score = max(conflict_score, 0.22)
                else:
                    conflict_score = max(conflict_score, round(min(0.84, 0.42 + 0.48 * score), 3))
            elif b_is_write and a_is_write and has_local_repo:
                conflict_score = max(conflict_score, 0.08)
        conflict_score = round(conflict_score, 3)

        if score < 0.16 and not conflicts and not goal_bonus:
            continue

        stage_info = classify_task_stage(db, p["id"], str(p.get("flow") or "brief"), int(p.get("stage") or 0), str(p.get("status") or ""))
        matches.append({
            "id": p["id"],
            "title": p["title"],
            "status": p["status"],
            "flow": p.get("flow") or "brief",
            "agent": p["agent"],
            "stage": int(p["stage"] or 0),
            "stage_info": stage_info,
            "updated": int(p["updated"] or 0),
            "findings": findings[:220],
            "touched_files": (card["touched_files"] if card else sigs_a["files"])[:8],
            "shared_entities": shared_display,
            "conflicts": conflicts,
            "explicit_disjoint_files": explicit_disjoint_files,
            "score": score,
            "relevance_score": score,
            "conflict_score": conflict_score,
            "entity_score": round(entity_score, 3),
        })

    matches.sort(
        key=lambda m: (
            1 if m["conflicts"] else 0,
            1 if m["status"] != "done" else 0,
            m["score"],
            m["updated"],
        ),
        reverse=True,
    )
    top = matches[0] if matches else None
    if not top or (top["score"] < 0.24 and not top["conflicts"]):
        return {
            "decision": "independent",
            "score": top["score"] if top else 0.0,
            "relevance_score": top["relevance_score"] if top else 0.0,
            "conflict_score": top["conflict_score"] if top else 0.0,
            "explanation": "未检测到高关联或文件冲突，可独立新建工位并行执行。",
            "recommended_agent": "",
            "top_match": None,
            "matches": [],
            "conflicts": [],
        }

    top_age = stamp - int(top["updated"] or 0)
    if (
        top["score"] >= 0.58
        and not top["explicit_disjoint_files"]
        and (refinement_cue or (top["entity_score"] >= 0.55 and not top["conflicts"]))
        and (top["status"] in ("running", "queued", "blocked", "paused", "waiting") or (top["status"] == "done" and top_age <= 7200))
    ):
        decision = "merge_into"
        explanation = f"与任务「{top['title']}」高度同源（关联度 {int(top['score']*100)}%），建议直接并入同一任务保留上下文与产物。"
        rec_agent = top["agent"] if top["agent"] != "auto" else ""
    elif top["conflicts"] and top["status"] != "done":
        decision = "sequence_conflict"
        explanation = f"与进行中任务「{top['title']}」存在文件或目录冲突（{'、'.join(top['conflicts'][:3])}），建议串行等待其完成后自动接续。"
        rec_agent = ""
    else:
        decision = "parallel_shared"
        rec_agent = _pick_distinct_engine(top["agent"], available_agents) if (agent == "auto" and available_agents) else ""
        eng_hint = f"，优先分给 {rec_agent} 与 {top['agent']} 并行" if rec_agent and rec_agent != top["agent"] else ""
        explanation = f"与任务「{top['title']}」存在上下文关联（{'、'.join(top['shared_entities'][:3]) or '同目标'}），可开新工位并行并自动注入其工作摘要{eng_hint}。"

    return {
        "decision": decision,
        "score": top["score"],
        "relevance_score": top["relevance_score"],
        "conflict_score": top["conflict_score"],
        "explanation": explanation,
        "recommended_agent": rec_agent,
        "top_match": top,
        "matches": matches[:3],
        "conflicts": top["conflicts"],
    }


def _has_unrelated_scope_anchor(
    clean_title: str,
    clean_body: str,
    peer_text: str,
    peer_tokens: set[str],
    peer_files: dict[str, str],
) -> bool:
    """Return True when the incoming prompt names a distinct module/file/page absent from the peer task.

    Prevents blunt same-project merging when an elliptical cue like "顺手/这里" is used on an unrelated feature.
    """
    combined = f"{clean_title}\n{clean_body}".strip()
    b_sigs = extract_signals(clean_title, clean_body)
    for f in b_sigs["files"]:
        low = f.lower()
        base = low.rsplit("/", 1)[-1]
        if low not in peer_files and base not in peer_files:
            return True
    for m in _ASCII_RE.finditer(combined):
        raw = m.group(0)
        low = raw.lower()
        if len(low) < 3 or low in _STOPWORDS or low in _GENERIC_UI_ASCII or _HEX_COLOR_RE.fullmatch(low) or low.isdigit():
            continue
        parts = _split_identifier_parts(raw) or [low]
        if low not in peer_tokens and not any(part in peer_tokens for part in parts):
            return True
    peer_low = str(peer_text or "").lower()
    for m in _DISTINCT_DOMAIN_NOUN_RE.finditer(combined):
        noun = m.group(0)
        if noun not in peer_low:
            return True
    return False


def decide_silent_routing(
    db,
    line: str,
    title: str,
    body: str,
    *,
    goal: str = "",
    flow: str = "brief",
    agent: str = "auto",
    target: str = "",
    available_agents: set[str] | None = None,
    owner_bot_id: str = "",
) -> dict:
    """Decide silent routing action using two explicit dimensions: relevance_score x conflict_score.

    1. Read-only acceptance questions (conflict_score = 0) NEVER merge or block; they run fast
       independently with automatic `context_ref` injection when related.
    2. High relevance + high write-conflict probability on an in-flight task silently merges into
       its next-round queue/context instead of spawning concurrent writers.
    3. Distinct tasks/deliverables with high write-conflict probability (shared file / serial repo)
       never merge contexts; they auto-sequence (`waiting`, `dep:<peer_id>`).
    4. Same-project tasks on different modules with low relevance & low conflict run independently.
    """
    clean_flow = str(flow or "").strip().lower() or "brief"
    clean_body = strip_context_footer(body)
    clean_title = str(title or "").strip()
    if clean_flow in ("quick", "archive") or str(target or "").strip() or is_quick_request(clean_title, clean_body, target=target):
        return {
            "action": "independent",
            "preview": None,
            "target": None,
            "relevance_score": 0.0,
            "conflict_score": 0.0,
            "reason": "",
        }

    preview = analyze_routing(
        db,
        line,
        clean_title,
        clean_body,
        goal=goal,
        flow=clean_flow,
        agent=agent,
        target=target,
        available_agents=available_agents,
    )
    top = preview.get("top_match")
    readonly = is_readonly_inspection(clean_title, clean_body, flow=clean_flow)
    combined_text = f"{clean_title}\n{clean_body}".strip()
    b_is_write = (not readonly) and (clean_flow == "build" or bool(_WRITE_ACTION_RE.search(combined_text)))
    in_flight_statuses = ("running", "queued", "publishing")
    explicit_new_topic = bool(_NEW_TOPIC_RE.search(combined_text))

    if readonly:
        if top and float(top.get("relevance_score") or 0.0) >= 0.24:
            return {
                "action": "parallel_shared",
                "preview": preview,
                "target": top,
                "relevance_score": float(top.get("relevance_score") or 0.0),
                "conflict_score": 0.0,
                "reason": "只读验收/提问独立快跑，并自动注入关联任务上下文",
            }
        if _DEICTIC_FOLLOWUP_RE.search(combined_text) and not explicit_new_topic:
            active_rows = rows(
                db,
                """SELECT t.id, t.status, c.title, c.body, c.flow, c.agent
                   FROM tasks t JOIN candidates c ON c.id=t.id
                   WHERE t.line=? AND t.status IN ('running','publishing')
                     AND c.flow != 'quick'
                     AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:'||t.id)
                     AND t.updated >= ?
                   ORDER BY t.updated DESC LIMIT 2""",
                (str(line or "").strip() or "personal", now() - 1800),
            )
            if len(active_rows) == 1:
                p0 = active_rows[0]
                card0 = get_context_card(db, p0["id"])
                p0_files = _norm_file_keys((card0.get("touched_files") if card0 else []) or [])
                p0_text = "\n".join(x for x in (p0["title"], p0["body"], _recent_turn_snippets(db, p0["id"], limit=2)) if x)
                p0_tok = extract_signals(p0["title"], p0_text, extra_files=list(p0_files.values()))["tokens"]
                if not _has_unrelated_scope_anchor(clean_title, clean_body, p0_text, p0_tok, p0_files):
                    return {
                        "action": "parallel_shared",
                        "preview": preview,
                        "target": {
                            "id": p0["id"],
                            "title": p0["title"],
                            "status": p0["status"],
                            "flow": p0["flow"],
                            "agent": p0["agent"],
                            "shared_entities": [],
                            "conflicts": [],
                        },
                        "relevance_score": 0.45,
                        "conflict_score": 0.0,
                        "reason": "只读验收/提问独立快跑，并自动注入进行中任务上下文",
                    }
        return {
            "action": "independent",
            "preview": preview,
            "target": None,
            "relevance_score": float(preview.get("relevance_score") or 0.0),
            "conflict_score": 0.0,
            "reason": "",
        }

    def _stage_merge_mode(peer_dict: dict) -> tuple[str, dict, str]:
        st_info = peer_dict.get("stage_info") or classify_task_stage(
            db,
            str(peer_dict.get("id") or ""),
            str(peer_dict.get("flow") or "brief"),
            int(peer_dict.get("stage") or 0),
            str(peer_dict.get("status") or ""),
        )
        bkt = str(st_info.get("phase_bucket") or "executing")
        sname = str(st_info.get("stage_name") or "当前阶段")
        nname = str(st_info.get("next_stage_name") or "后续阶段")
        title_p = str(peer_dict.get("title") or peer_dict.get("id") or "")
        if bkt in ("not_started", "planning"):
            return (
                "co_design",
                st_info,
                f"主任务「{title_p}」尚在「{sname}」阶段（未开始写代码），已协同汇入「{nname if peer_dict.get('status') == 'running' else sname}」一起设计研发",
            )
        if bkt == "executing":
            return (
                "mid_exec",
                st_info,
                f"主任务「{title_p}」正在「{sname}」阶段，已作为研发中段插话同步，将在收尾前合并补改后再统一进验收",
            )
        return (
            "tail_followup",
            st_info,
            f"主任务「{title_p}」已进入「{sname}」阶段，为避免打断验收已排在验收后续跑队列，本轮通过后自动续跑",
        )

    same_owner_bot = True
    if top and top.get("id"):
        try:
            from . import bot_group as _bg_col
            ownership = _bg_col.collect_bot_source_ownership(db)
            cur_eff_owner = _bg_col.normalize_valid_owner_bot_id(db, owner_bot_id) or "master"
            top_eff_owner = ownership["effective_task_owners"].get(str(top["id"]), "master")
            same_owner_bot = cur_eff_owner == top_eff_owner
        except Exception:
            same_owner_bot = True

    if same_owner_bot and top and top.get("status") in in_flight_statuses and not explicit_new_topic:
        peer_files = _norm_file_keys(top.get("touched_files") or [])
        distinct_deliverable = _has_distinct_new_deliverable(clean_body, peer_files)
        rel_score = float(top.get("relevance_score") or top.get("score") or 0.0)
        conf_score = float(top.get("conflict_score") or 0.0)
        disjoint = bool(top.get("explicit_disjoint_files"))
        st_info = top.get("stage_info") or classify_task_stage(
            db, str(top["id"]), str(top.get("flow") or "brief"), int(top.get("stage") or 0), str(top.get("status") or "")
        )

        if not distinct_deliverable and b_is_write:
            if disjoint and conf_score < 0.40 and rel_score >= 0.48:
                return {
                    "action": "parallel_shared",
                    "integration_mode": "parallel_branch",
                    "attach_to_parent": True,
                    "anchor_stage_idx": int(st_info.get("stage_idx") or 0),
                    "stage_info": st_info,
                    "preview": preview,
                    "target": top,
                    "relevance_score": rel_score,
                    "conflict_score": conf_score,
                    "reason": f"与进行中任务「{top['title']}」同主题但改动文件无交集（低写冲突），已开并行分支独立推进与自验收",
                }
            if (
                (preview.get("decision") == "merge_into" and rel_score >= 0.58 and (conf_score >= 0.45 or not disjoint))
                or (rel_score >= 0.52 and conf_score >= 0.55)
            ):
                imode, st_meta, imode_reason = _stage_merge_mode(top)
                return {
                    "action": "merge_into",
                    "integration_mode": imode,
                    "stage_info": st_meta,
                    "preview": preview,
                    "target": top,
                    "relevance_score": rel_score,
                    "conflict_score": conf_score,
                    "reason": imode_reason,
                }

    if (
        top
        and top.get("status") in ("running", "queued", "publishing", "waiting")
        and (
            preview.get("decision") == "sequence_conflict"
            or (bool(top.get("conflicts")) and float(top.get("conflict_score") or 0.0) >= 0.70)
        )
    ):
        rel_seq = float(top.get("relevance_score") or top.get("score") or 0.0)
        return {
            "action": "sequence_conflict",
            "integration_mode": "sequence_wait",
            "attach_to_parent": bool(same_owner_bot and rel_seq >= 0.30),
            "anchor_stage_idx": int((top.get("stage_info") or {}).get("total_stages") or 4),
            "stage_info": top.get("stage_info"),
            "preview": preview,
            "target": top,
            "relevance_score": rel_seq,
            "conflict_score": float(top.get("conflict_score") or 0.0),
            "reason": preview.get("explanation") or "存在文件或目录冲突，自动排在前置任务完成后接续",
        }

    if top and float(top.get("relevance_score") or preview.get("score") or 0.0) >= 0.30 and preview.get("decision") in ("parallel_shared", "merge_into"):
        rel_par = float(top.get("relevance_score") or preview.get("score") or 0.0)
        st_info_p = top.get("stage_info") or {}
        attach_par = bool(same_owner_bot and b_is_write and top.get("status") in in_flight_statuses and rel_par >= 0.45 and float(top.get("conflict_score") or 0.0) < 0.45)
        return {
            "action": "parallel_shared",
            "integration_mode": "parallel_branch" if attach_par else "context_ref",
            "attach_to_parent": attach_par,
            "anchor_stage_idx": int(st_info_p.get("stage_idx") or 0),
            "stage_info": st_info_p,
            "preview": preview,
            "target": top,
            "relevance_score": rel_par,
            "conflict_score": float(top.get("conflict_score") or 0.0),
            "reason": "与主任务同主题且无写冲突，已并行推进并自动共享上下文" if attach_par else "自动关联同线相关上下文",
        }

    return {
        "action": "independent",
        "preview": preview,
        "target": None,
        "relevance_score": float(preview.get("relevance_score") or 0.0),
        "conflict_score": float(preview.get("conflict_score") or 0.0),
        "reason": "",
    }


def create_link(
    db,
    line: str,
    src_task: str,
    dst_task: str,
    kind: str,
    *,
    score: float = 0.0,
    reason: str = "",
    shared_entities=None,
    conflict_items=None,
) -> dict:
    if kind not in LINK_KINDS:
        raise Problem("无效的协作关系类型")
    if not src_task or not dst_task or src_task == dst_task:
        raise Problem("关联任务不能为同一任务")
    s_row = one(db, "SELECT id,line FROM tasks WHERE id=?", (src_task,))
    d_row = one(db, "SELECT id,line FROM tasks WHERE id=?", (dst_task,))
    if s_row["line"] != line or d_row["line"] != line:
        raise Problem("默认按组织线隔离，不支持跨线直接建立协作关联", 403)
    lid = uid()
    stamp = now()
    s_ent = pack(list(shared_entities or [])[:12])
    c_itm = pack(list(conflict_items or [])[:8])
    db.execute(
        """INSERT INTO task_links(id,line,src_task,dst_task,kind,score,reason,shared_entities,conflict_items,created)
           VALUES(?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(src_task,dst_task,kind) DO UPDATE SET
             score=excluded.score,
             reason=excluded.reason,
             shared_entities=excluded.shared_entities,
             conflict_items=excluded.conflict_items""",
        (lid, line, src_task, dst_task, kind, float(score or 0.0), str(reason or "")[:300], s_ent, c_itm, stamp),
    )
    stored = one(db, "SELECT * FROM task_links WHERE src_task=? AND dst_task=? AND kind=?", (src_task, dst_task, kind))
    return {
        **stored,
        "shared_entities": _json_list(stored["shared_entities"]),
        "conflict_items": _json_list(stored["conflict_items"]),
    }


def delete_link(db, line: str, src_task: str, dst_task: str) -> dict:
    cur = db.execute("DELETE FROM task_links WHERE line=? AND src_task=? AND dst_task=?", (line, src_task, dst_task))
    return {"deleted": cur.rowcount}


def merge_into_task(
    db,
    target_id: str,
    line: str,
    body: str,
    *,
    title: str = "",
    attachments=None,
    exec_mode: str = "",
    agent: str = "",
    source: str = "",
    integration_mode: str = "",
    reason: str = "",
) -> dict:
    """Merge a follow-up request directly into an active or done same-line task with stage-aware placement."""
    from . import task_queue

    t = one(db, "SELECT * FROM tasks WHERE id=?", (target_id,))
    c = one(db, "SELECT * FROM candidates WHERE id=?", (target_id,))
    if t["line"] != line or c["line"] != line:
        raise Problem("默认按组织线隔离，不可并入其他组织线的任务", 403)
    clean_body = str(body or "").strip()
    if not clean_body and attachments:
        clean_body = "结合附带文件与图片继续处理"
    if not clean_body:
        raise Problem("补充指令不能为空")

    stage_info = classify_task_stage(db, target_id, str(c.get("flow") or "brief"), int(t.get("stage") or 0), str(t.get("status") or ""))
    phase_bucket = stage_info["phase_bucket"]
    eff_imode = str(integration_mode or "").strip().lower()
    if eff_imode not in ("co_design", "mid_exec", "tail_followup"):
        if phase_bucket in ("not_started", "planning"):
            eff_imode = "co_design"
        elif phase_bucket == "executing":
            eff_imode = "mid_exec"
        else:
            eff_imode = "tail_followup"

    clean_title = str(title or "").strip()
    if not clean_title:
        first_ln = next((ln.strip() for ln in clean_body.splitlines() if ln.strip()), "")
        clean_title = first_ln[:64] or "补充协同要求"
    eff_reason = str(reason or "").strip()
    if not eff_reason:
        if eff_imode == "co_design":
            eff_reason = f"主任务尚在「{stage_info['stage_name']}」阶段，已提前协同汇入同一轮设计研发"
        elif eff_imode == "mid_exec":
            eff_reason = f"主任务正在「{stage_info['stage_name']}」阶段，将在收尾前先合并补改再统一验收"
        else:
            eff_reason = f"主任务已进入「{stage_info['stage_name']}」，排在验收通过后自动续跑"

    if t["status"] == "done":
        res = continue_task(
            db,
            target_id,
            {
                "prompt": clean_body,
                "exec_mode": exec_mode or None,
                "agent": agent or None,
                "attachment_ids": attachments or [],
                "revision": t["revision"],
            },
        )
        m_item = task_queue.record_merged_item(
            db,
            target_id,
            title=clean_title,
            body=clean_body,
            integration_mode="tail_followup",
            target_stage_idx=stage_info["total_stages"],
            target_stage_name=f"第 {res['round']} 轮续跑",
            status="running",
            source=source or "merge",
            reason=eff_reason,
            attachment_ids=attachments if isinstance(attachments, list) else None,
            round_num=res["round"],
        )
        upsert_context_card(db, target_id)
        return {
            "id": target_id,
            "merged": True,
            "mode": "followup",
            "integration_mode": "tail_followup",
            "stage_bucket": phase_bucket,
            "target_stage_idx": m_item["target_stage_idx"],
            "target_stage_name": m_item["target_stage_name"],
            "merged_item_id": m_item["id"],
            "round": res["round"],
            "target_title": c["title"],
            "target_status": "done",
        }

    if t["status"] in ("running", "publishing"):
        if eff_imode == "co_design":
            t_sidx = min(stage_info["stage_idx"] + 1, max(0, stage_info["total_stages"] - 1))
            t_sname = stage_info["phases"][t_sidx] if t_sidx < len(stage_info["phases"]) else stage_info["next_stage_name"]
        elif eff_imode == "mid_exec":
            t_sidx = stage_info["stage_idx"]
            t_sname = stage_info["stage_name"]
        else:
            t_sidx = stage_info["total_stages"]
            t_sname = "验收后续跑"

        q_items = task_queue.enqueue_message(
            db,
            target_id,
            clean_body,
            attachment_ids=attachments if isinstance(attachments, list) else None,
            source=source or "merge",
            integration_mode=eff_imode,
            title=clean_title,
            target_stage_idx=t_sidx,
            reason=eff_reason,
        )
        q_last_id = str(q_items[-1].get("id") or "") if q_items else ""
        m_item = task_queue.record_merged_item(
            db,
            target_id,
            title=clean_title,
            body=clean_body,
            integration_mode=eff_imode,
            target_stage_idx=t_sidx,
            target_stage_name=t_sname,
            status="waiting",
            queue_item_id=q_last_id,
            source=source or "merge",
            reason=eff_reason,
            attachment_ids=attachments if isinstance(attachments, list) else None,
        )
        db.execute("DELETE FROM meta WHERE key=?", ("archive:task:" + target_id,))
        upsert_context_card(db, target_id)
        return {
            "id": target_id,
            "merged": True,
            "mode": "queued",
            "integration_mode": eff_imode,
            "stage_bucket": phase_bucket,
            "target_stage_idx": t_sidx,
            "target_stage_name": t_sname,
            "merged_item_id": m_item["id"],
            "queue_size": len(q_items),
            "target_title": c["title"],
            "target_status": t["status"],
        }

    added_atts = []
    if attachments:
        from . import uploads
        added_atts = uploads.append_attachments(db, target_id, line, attachments)
    ev_id = event(db, target_id, "material", clean_body)
    if added_atts and ev_id:
        from . import uploads
        uploads.bind_message_attachments(db, "event_attachments", ev_id, added_atts)
    m_item = task_queue.record_merged_item(
        db,
        target_id,
        title=clean_title,
        body=clean_body,
        integration_mode=eff_imode,
        target_stage_idx=stage_info["stage_idx"],
        target_stage_name=stage_info["stage_name"],
        status="running" if t["status"] == "queued" else "waiting",
        source=source or "merge",
        reason=eff_reason,
        attachment_ids=attachments if isinstance(attachments, list) else None,
    )
    db.execute("DELETE FROM meta WHERE key=?", ("archive:task:" + target_id,))
    stamp = now()
    if t["status"] in ("paused", "waiting", "blocked"):
        db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + target_id, "takeover:" + target_id))
        db.execute(
            "UPDATE tasks SET status='queued',reason='',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
            (stamp, target_id),
        )
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", target_id)
        except Exception:
            pass
    else:
        db.execute("UPDATE tasks SET updated=? WHERE id=?", (stamp, target_id))
    upsert_context_card(db, target_id)
    return {
        "id": target_id,
        "merged": True,
        "mode": "supplement",
        "integration_mode": eff_imode,
        "stage_bucket": phase_bucket,
        "target_stage_idx": stage_info["stage_idx"],
        "target_stage_name": stage_info["stage_name"],
        "merged_item_id": m_item["id"],
        "target_title": c["title"],
        "target_status": t["status"],
    }


def build_peer_contexts(db, tid: str) -> list[dict]:
    """Assemble compact working-context cards from linked & same-goal same-line peers."""
    c_row = db.execute("SELECT line,goal,flow FROM candidates WHERE id=?", (tid,)).fetchone()
    if not c_row or c_row["flow"] in ("archive", "quick"):
        return []
    line = c_row["line"]
    goal = c_row["goal"] or ""

    linked = rows(
        db,
        """SELECT l.kind,l.reason,t.id,t.status,t.stage,t.updated,c.title,c.body,c.flow,c.agent
           FROM task_links l
           JOIN tasks t ON t.id=l.dst_task
           JOIN candidates c ON c.id=t.id
           WHERE l.src_task=? AND l.line=? AND l.kind IN ('context_ref','depends_on','synthesizes')
           ORDER BY l.created DESC LIMIT 4""",
        (tid, line),
    )
    linked = [
        r for r in linked
        if r.get("flow") != "quick" and not is_quick_request(r.get("title") or "", r.get("body") or "")
    ]
    seen = {r["id"] for r in linked}
    peers = list(linked)

    if goal and len(peers) < 4:
        goal_peers = rows(
            db,
            """SELECT 'goal_peer' AS kind,'同长期目标进行中/近期任务' AS reason,
                      t.id,t.status,t.stage,t.updated,c.title,c.body,c.flow,c.agent
               FROM tasks t JOIN candidates c ON c.id=t.id
               WHERE t.line=? AND c.goal=? AND c.flow!='quick' AND t.id!=?
                 AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:'||t.id)
                 AND (t.status IN ('queued','running','blocked','paused','waiting') OR t.updated>=?)
               ORDER BY t.updated DESC LIMIT 2""",
            (line, goal, tid, now() - 86400),
        )
        for gp in goal_peers:
            if gp["id"] not in seen and len(peers) < 4 and not is_quick_request(gp.get("title") or "", gp.get("body") or ""):
                seen.add(gp["id"])
                peers.append(gp)

    if not peers:
        return []

    from .agents import live_activity_brief

    cards = []
    for p in peers[:4]:
        live_cur, _ = live_activity_brief(p["id"]) if p["status"] == "running" else ("", 0)
        card = get_context_card(db, p["id"])
        summary = (card["findings"] if card else "") or live_cur or ""
        if len(summary) > 360:
            summary = summary[:359] + "…"
        art_names = [
            r["rel_path"]
            for r in rows(db, "SELECT rel_path FROM task_artifacts WHERE task=? ORDER BY updated DESC LIMIT 6", (p["id"],))
        ]
        cards.append({
            "task_id": p["id"],
            "title": p["title"],
            "relation": p["kind"],
            "status": p["status"],
            "agent": p["agent"],
            "live_activity": live_cur[:120] if live_cur else "",
            "findings": summary,
            "open_questions": (card["open_questions"][:160] if card and card.get("open_questions") else ""),
            "artifacts": art_names,
            "reason": (p.get("reason") or "")[:120],
        })
    return cards


_TASK_REF_LINE_RE = re.compile(
    r"(?:^|\n)\s*-\s*引用任务\s*(?:#(task\d+)\s*[：:]\s*)?(.+?)\s*\(task:([A-Za-z0-9_-]{4,80})\)\s*(?=\n|$)"
)
_TASK_REF_TAG_RE = re.compile(r"^#?task(\d+)$", re.I)
_TASK_REF_FOOTER_STRIP_RE = re.compile(
    r"(?:\n\n---\n(?:延续参考对话|延续参考任务|当前聚焦上下文)：[\s\S]*|\n\n\[附带上下文\]\n[\s\S]*)$"
)
TASK_REFS_META_PREFIX = "task_refs:"


def _normalize_ref_tag(raw_tag: str, fallback_index: int) -> str:
    m = _TASK_REF_TAG_RE.match(str(raw_tag or "").strip())
    if m:
        return f"#task{int(m.group(1))}"
    return f"#task{max(1, int(fallback_index))}"


def extract_task_ref_items(
    text: str = "",
    explicit_ids=None,
    *,
    exclude_task_id: str = "",
    limit: int = 6,
) -> list[dict]:
    """Extract ordered, deduplicated task references from explicit payload items and [附带上下文] text markers."""
    ex = str(exclude_task_id or "").strip()
    out: list[dict] = []
    seen: set[str] = set()
    used_nums: set[int] = set()

    def _next_num() -> int:
        n = 1
        while n in used_nums:
            n += 1
        return n

    def _add(tid: str, raw_tag: str = "", title: str = "") -> None:
        clean_id = str(tid or "").strip()
        if not clean_id or clean_id == ex or clean_id in seen or len(clean_id) > 80:
            return
        if len(out) >= limit:
            return
        tag = _normalize_ref_tag(raw_tag, _next_num()) if raw_tag else f"#task{_next_num()}"
        m = _TASK_REF_TAG_RE.match(tag)
        if m:
            num = int(m.group(1))
            if num in used_nums:
                num = _next_num()
                tag = f"#task{num}"
            used_nums.add(num)
        seen.add(clean_id)
        out.append({
            "id": clean_id,
            "tag": tag,
            "title": str(title or "").replace("\n", " ").strip()[:140],
        })

    if isinstance(explicit_ids, (list, tuple)):
        for item in explicit_ids:
            if isinstance(item, dict):
                _add(
                    item.get("id") or item.get("task_id") or item.get("taskId") or "",
                    item.get("tag") or item.get("ref_tag") or "",
                    item.get("title") or "",
                )
            elif isinstance(item, str):
                _add(item)

    raw_text = str(text or "")
    if raw_text and "(task:" in raw_text:
        # Only the legacy composer's structured footer grants a text reference.
        # Bare example lines and fenced excerpts do not opt in to a task read.
        prefix, marker, footer = raw_text.replace("\r\n", "\n").rpartition("[附带上下文]\n")
        if not marker or (prefix and not prefix.endswith("\n\n")):
            return out
        if any(len(re.findall(r"(?m)^ {0,3}" + fence, prefix)) % 2 for fence in ("~~~", "```")):
            return out
        entries = footer.partition("\n\n---\n[veeco-ui-annotations]\n")[0].rstrip()
        if not all(line.startswith("- ") for line in entries.splitlines()):
            return out
        for m in _TASK_REF_LINE_RE.finditer(entries):
            tag_part = f"#{m.group(1)}" if m.group(1) else ""
            title_part = (m.group(2) or "").strip()
            tid_part = (m.group(3) or "").strip()
            _add(tid_part, tag_part, title_part)

    return out


def load_stored_task_references(db, src_task_id: str) -> list[dict]:
    """Load persisted @-referenced tasks stored in meta for a candidate/task."""
    clean_src = str(src_task_id or "").strip()
    if not clean_src:
        return []
    row = db.execute("SELECT value FROM meta WHERE key=?", (TASK_REFS_META_PREFIX + clean_src,)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        parsed = json.loads(row["value"])
    except ValueError:
        return []
    return extract_task_ref_items("", parsed, exclude_task_id=clean_src)


def bind_task_references(
    db,
    src_task_id: str,
    line: str,
    ref_items,
    *,
    reason: str = "用户 @ 引用任务，结合其上下文继续推进",
) -> list[dict]:
    """Persist explicit @-referenced tasks on a candidate/task and add same-line task_links when applicable."""
    clean_src = str(src_task_id or "").strip()
    if not clean_src:
        return []
    existing = load_stored_task_references(db, clean_src)
    incoming = extract_task_ref_items("", ref_items, exclude_task_id=clean_src)
    merged = extract_task_ref_items("", [*existing, *incoming], exclude_task_id=clean_src, limit=6)
    valid: list[dict] = []
    for item in merged:
        dst_id = item["id"]
        c_row = db.execute("SELECT id, line, title FROM candidates WHERE id=?", (dst_id,)).fetchone()
        if not c_row:
            continue
        valid.append({
            "id": dst_id,
            "tag": item["tag"],
            "title": item.get("title") or str(c_row["title"] or "")[:140],
        })
    if not valid:
        return []
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (TASK_REFS_META_PREFIX + clean_src, pack(valid)),
    )
    src_task_row = db.execute("SELECT id, line FROM tasks WHERE id=?", (clean_src,)).fetchone()
    if src_task_row:
        src_line = str(src_task_row["line"] or line or "")
        for item in valid:
            dst_task_row = db.execute("SELECT id, line FROM tasks WHERE id=?", (item["id"],)).fetchone()
            if dst_task_row and str(dst_task_row["line"] or "") == src_line:
                try:
                    create_link(
                        db,
                        src_line,
                        clean_src,
                        item["id"],
                        "context_ref",
                        score=0.95,
                        reason=reason,
                    )
                except Exception:
                    pass
    return valid


def build_referenced_task_contexts(
    db,
    ref_items,
    *,
    exclude_task_id: str = "",
    current_line: str = "",
    max_tasks: int = 5,
) -> list[dict]:
    """Build rich, bounded context packages for tasks explicitly @-referenced by the user."""
    items = extract_task_ref_items("", ref_items, exclude_task_id=exclude_task_id, limit=max_tasks)
    if not items:
        return []
    line_names = {
        str(r["id"]): str(r["name"] or r["id"])
        for r in rows(db, "SELECT id, name FROM lines")
    }
    deliv_cap = 2200 if len(items) <= 2 else 1200
    body_cap = 700 if len(items) <= 2 else 450
    turn_cap = 500 if len(items) <= 2 else 280
    out: list[dict] = []
    for item in items:
        tid = item["id"]
        c_row = db.execute(
            "SELECT id, line, title, body, flow, agent, status, created FROM candidates WHERE id=?",
            (tid,),
        ).fetchone()
        if not c_row:
            continue
        t_row = db.execute(
            "SELECT id, line, status, stage, reason, updated FROM tasks WHERE id=?",
            (tid,),
        ).fetchone()
        t_line = str((t_row["line"] if t_row else c_row["line"]) or "")
        t_status = str((t_row["status"] if t_row else c_row["status"]) or "pending")
        phase_name = ""
        if t_row:
            try:
                phases = task_phases(db, tid, c_row["flow"])
                st_idx = int(t_row["stage"] or 0)
                if 0 <= st_idx < len(phases):
                    phase_name = str(phases[st_idx] or "")
            except Exception:
                phase_name = ""
        raw_body = _TASK_REF_FOOTER_STRIP_RE.sub("", str(c_row["body"] or "")).strip()
        if len(raw_body) > body_cap:
            raw_body = raw_body[:body_cap - 1].rstrip() + "…"

        latest_delivery = ""
        deliv_row = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
        if deliv_row and str(deliv_row["body"] or "").strip():
            latest_delivery = str(deliv_row["body"]).strip()
        else:
            step_row = db.execute(
                "SELECT output FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1",
                (tid,),
            ).fetchone()
            if step_row and str(step_row["output"] or "").strip():
                latest_delivery = str(step_row["output"]).strip()
        if len(latest_delivery) > deliv_cap:
            latest_delivery = latest_delivery[:deliv_cap - 1].rstrip() + "…"

        card = get_context_card(db, tid) if t_row else None
        findings = str(card["findings"] or "").strip() if card else ""
        if len(findings) > 500:
            findings = findings[:499].rstrip() + "…"
        open_q = str(card["open_questions"] or "").strip() if card else ""
        if len(open_q) > 240:
            open_q = open_q[:239].rstrip() + "…"

        recent_turns: list[dict] = []
        turn_rows = rows(
            db,
            "SELECT kind, body FROM events WHERE task=? AND kind IN ('turn_user','turn_assistant') ORDER BY id DESC LIMIT 6",
            (tid,),
        )
        for tr in reversed(turn_rows):
            try:
                payload = json.loads(tr["body"] or "{}")
            except ValueError:
                payload = {}
            role = "user" if tr["kind"] == "turn_user" else "assistant"
            txt = str(payload.get("prompt") if role == "user" else payload.get("body") or "").strip()
            if role == "user":
                txt = _TASK_REF_FOOTER_STRIP_RE.sub("", txt).strip()
            if not txt:
                continue
            if len(txt) > turn_cap:
                txt = txt[:turn_cap - 1].rstrip() + "…"
            recent_turns.append({
                "round": int(payload.get("round") or 1),
                "role": role,
                "text": txt,
            })

        arts = [
            {"name": str(r["name"] or ""), "rel_path": str(r["rel_path"] or ""), "kind": str(r["kind"] or "")}
            for r in rows(
                db,
                "SELECT name, rel_path, kind FROM task_artifacts WHERE task=? ORDER BY updated DESC LIMIT 8",
                (tid,),
            )
        ]

        cross_line = bool(current_line and t_line and t_line != str(current_line))
        entry = {
            "ref_tag": item["tag"],
            "task_id": tid,
            "title": str(c_row["title"] or item.get("title") or tid),
            "line": t_line,
            "line_name": line_names.get(t_line, t_line),
            "cross_line": cross_line,
            "status": t_status,
            "phase": phase_name,
            "agent": str(c_row["agent"] or ""),
            "request_body": raw_body,
        }
        if latest_delivery:
            entry["latest_delivery"] = latest_delivery
        if findings and findings not in latest_delivery:
            entry["findings"] = findings
        if open_q:
            entry["open_questions"] = open_q
        if recent_turns:
            entry["recent_turns"] = recent_turns[-4:]
        if arts:
            entry["artifacts"] = arts
        out.append(entry)
    return out


def format_referenced_tasks_prompt_block(ref_contexts: list[dict]) -> str:
    """Format explicit @-referenced task contexts into a crisp prompt block for chat/direct-model LLMs."""
    if not isinstance(ref_contexts, list) or not ref_contexts:
        return ""
    lines = [
        "【用户显式 @ 引用的任务上下文（请结合这些任务既有上下文一起往后推进）】",
        "说明：用户在消息中通过 #taskN 标签显式引用了以下关联任务，意图是基于这些任务已有的背景、讨论结论与产物继续往后推进当前工作；若标明跨项目只读参考，仅作背景参考，严禁越权修改其目录或扩展发布权限。",
    ]
    for rc in ref_contexts[:5]:
        tag = str(rc.get("ref_tag") or "#task")
        title = str(rc.get("title") or rc.get("task_id") or "")
        ln = str(rc.get("line_name") or rc.get("line") or "")
        st = str(rc.get("status") or "")
        ph = str(rc.get("phase") or "")
        cross = " · 跨项目只读参考" if rc.get("cross_line") else ""
        head = f"\n### {tag} {title}（项目：{ln} · 状态：{st}{f' / {ph}' if ph else ''}{cross}）"
        lines.append(head)
        req_b = str(rc.get("request_body") or "").strip()
        if req_b and req_b != title:
            lines.append(f"- 原始需求：{req_b}")
        deliv = str(rc.get("latest_delivery") or "").strip()
        if deliv:
            lines.append(f"- 最新交付与结论：\n{deliv}")
        elif rc.get("findings"):
            lines.append(f"- 已确认进展：{rc['findings']}")
        if rc.get("open_questions"):
            lines.append(f"- 未决问题：{rc['open_questions']}")
        turns = rc.get("recent_turns") or []
        if turns and not deliv:
            lines.append("- 近期关键轮次：")
            for tr in turns[-3:]:
                role_lbl = "用户" if tr.get("role") == "user" else "助手"
                lines.append(f"  - 第 {tr.get('round', 1)} 轮（{role_lbl}）：{tr.get('text', '')}")
        arts = rc.get("artifacts") or []
        if arts:
            art_str = "、".join(a.get("rel_path") or a.get("name") or "" for a in arts[:6] if a.get("rel_path") or a.get("name"))
            if art_str:
                lines.append(f"- 关联产物：{art_str}")
    return "\n".join(lines).strip() + "\n"


def on_task_finished(db, tid: str) -> list[str]:
    """Update final context card and auto-wake any dependent same-line tasks."""
    upsert_context_card(db, tid)
    t = db.execute("SELECT line FROM tasks WHERE id=?", (tid,)).fetchone()
    if not t:
        return []
    line = t["line"]
    waiting = rows(
        db,
        "SELECT id FROM tasks WHERE line=? AND status='waiting' AND reason=?",
        (line, "dep:" + tid),
    )
    woken = []
    stamp = now()
    for w in waiting:
        wid = w["id"]
        changed = db.execute(
            "UPDATE tasks SET status='queued',reason='',wake=0,updated=? WHERE id=? AND status='waiting' AND reason=?",
            (stamp, wid, "dep:" + tid),
        ).rowcount
        if changed:
            create_link(db, line, wid, tid, "context_ref", score=1.0, reason="前置依赖已完成，自动注入工作上下文")
            event(db, wid, "collab_wake", f"前置任务 {tid} 已完成，自动唤醒并注入其工作产物")
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "task", wid)
            except Exception:
                pass
            woken.append(wid)
    return woken


def synthesize_tasks(db, line: str, task_ids: list[str], *, title: str = "", prompt: str = "", agent: str = "auto") -> dict:
    """Create a synthesis task consolidating findings and artifacts from 1–6 same-line tasks."""
    clean_ids = []
    seen = set()
    for raw in task_ids or []:
        tid = str(raw or "").strip()
        if tid and tid not in seen:
            seen.add(tid)
            clean_ids.append(tid)
    if not 1 <= len(clean_ids) <= 6:
        raise Problem("请选择 1–6 个同线任务进行汇总合并")

    source_blocks = []
    titles = []
    for tid in clean_ids:
        row = one(db, "SELECT t.id,t.line,t.status,c.title,c.body FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?", (tid,))
        if row["line"] != line:
            raise Problem("不可跨组织线汇总任务", 403)
        card = upsert_context_card(db, tid)
        arts = [r["rel_path"] for r in rows(db, "SELECT rel_path FROM task_artifacts WHERE task=? ORDER BY updated DESC LIMIT 6", (tid,))]
        titles.append(row["title"])
        findings = (card["findings"] if card else "") or row["body"][:240]
        art_txt = ("；产物：" + "、".join(arts)) if arts else ""
        source_blocks.append(f"- 【{row['title']}】({row['status']})：{findings}{art_txt}")

    syn_title = str(title or "").strip()[:180] or ("汇总：" + " + ".join(t[:14] for t in titles[:2]) + ("…" if len(titles) > 2 else ""))
    extra_req = str(prompt or "").strip()
    syn_body = (extra_req + "\n\n" if extra_req else "") + "请汇总以下关联任务的研究结论、依据与文件产物，形成统一结论并指出任何冲突：\n" + "\n".join(source_blocks)
    req_agent = agent if agent in ("auto", "codex", "antigravity", "deepseek", "grokbot") else "auto"
    cid = create_candidate(
        db,
        {
            "line": line,
            "title": syn_title,
            "body": syn_body,
            "criteria": "完整整合各关联任务结论与产物，明确标注引用来源、分歧点与待验证事项",
            "flow": "brief",
            "agent": req_agent,
            "reviewer": req_agent,
        },
        source="collab:synthesize",
    )
    confirm(db, [{"id": cid, "version": 1}])
    for tid in clean_ids:
        create_link(db, line, cid, tid, "synthesizes", score=1.0, reason="汇总多工位结论与产物")
    upsert_context_card(db, cid)
    return {"id": cid, "sources": clean_ids, "title": syn_title}


def task_links_for(db, tid: str) -> list[dict]:
    items = rows(
        db,
        """SELECT l.*,
                  CASE WHEN l.src_task=? THEN 'outgoing' ELSE 'incoming' END AS direction,
                  CASE WHEN l.src_task=? THEN l.dst_task ELSE l.src_task END AS peer_id,
                  c.title AS peer_title,
                  c.agent AS peer_agent,
                  t.status AS peer_status
           FROM task_links l
           JOIN tasks t ON t.id = (CASE WHEN l.src_task=? THEN l.dst_task ELSE l.src_task END)
           JOIN candidates c ON c.id = t.id
           WHERE l.src_task=? OR l.dst_task=?
           ORDER BY l.created DESC""",
        (tid, tid, tid, tid, tid),
    )
    out = []
    for it in items:
        card = get_context_card(db, it["peer_id"])
        out.append({
            "id": it["id"],
            "line": it["line"],
            "src_task": it["src_task"],
            "dst_task": it["dst_task"],
            "kind": it["kind"],
            "score": float(it["score"] or 0.0),
            "reason": it["reason"] or "",
            "shared_entities": _json_list(it["shared_entities"]),
            "conflict_items": _json_list(it["conflict_items"]),
            "direction": it["direction"],
            "peer_id": it["peer_id"],
            "peer_title": it["peer_title"],
            "peer_agent": it["peer_agent"],
            "peer_status": it["peer_status"],
            "peer_findings": (card["findings"] if card else "")[:200],
            "peer_files": (card["touched_files"] if card else [])[:6],
            "created": int(it["created"] or 0),
        })
    return out


def snapshot_collab(db) -> dict:
    """Return all non-archived task links, card summaries, and per-task counts for UI & canvas."""
    link_rows = rows(
        db,
        """SELECT l.*,
                  cs.title AS src_title, ts.status AS src_status,
                  cd.title AS dst_title, td.status AS dst_status
           FROM task_links l
           JOIN tasks ts ON ts.id=l.src_task
           JOIN candidates cs ON cs.id=l.src_task
           JOIN tasks td ON td.id=l.dst_task
           JOIN candidates cd ON cd.id=l.dst_task
           WHERE NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:'||l.src_task)
             AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:'||l.dst_task)
           ORDER BY l.created DESC LIMIT 80""",
    )
    links = []
    counts: dict[str, int] = {}
    for r in link_rows:
        links.append({
            "id": r["id"],
            "line": r["line"],
            "src_task": r["src_task"],
            "dst_task": r["dst_task"],
            "kind": r["kind"],
            "score": float(r["score"] or 0.0),
            "reason": r["reason"] or "",
            "shared_entities": _json_list(r["shared_entities"]),
            "conflict_items": _json_list(r["conflict_items"]),
            "src_title": r["src_title"],
            "src_status": r["src_status"],
            "dst_title": r["dst_title"],
            "dst_status": r["dst_status"],
        })
        counts[r["src_task"]] = counts.get(r["src_task"], 0) + 1
        counts[r["dst_task"]] = counts.get(r["dst_task"], 0) + 1

    card_rows = rows(
        db,
        """SELECT cc.* FROM task_context_cards cc
           JOIN tasks t ON t.id=cc.task
           WHERE NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:'||t.id)
             AND (t.status IN ('queued','running','waiting','paused','blocked') OR cc.updated>=?)
           ORDER BY cc.updated DESC LIMIT 60""",
        (now() - 86400,),
    )
    cards = {}
    for c in card_rows:
        cards[c["task"]] = {
            "task": c["task"],
            "line": c["line"],
            "goal": c["goal"] or "",
            "intent": c["intent"] or "",
            "entities": _json_list(c["entities_json"]),
            "touched_files": _json_list(c["touched_files_json"]),
            "findings": c["findings"] or "",
            "open_questions": c["open_questions"] or "",
            "status": c["status"] or "active",
            "updated": int(c["updated"] or 0),
        }
    return {"links": links, "cards": cards, "counts": counts}
