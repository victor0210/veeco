"""Multi-agent live working context cards, smart A/B task routing, dependency wakeup & synthesis."""
import json
import re

from .store import Problem, confirm, continue_task, create_candidate, event, is_quick_request, now, one, pack, rows, uid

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

_DOMAIN_RE = re.compile(r"(?:https?://)?([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)(?::\d+)?(?:/[^\s`\"')\]>]+)?")
_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_])([A-Za-z0-9_./-]+\.(?:csv|tsv|md|markdown|json|jsonl|py|js|mjs|cjs|ts|tsx|jsx|css|html|htm|xml|yaml|yml|toml|sql|sh|zsh|swift|rs|go|c|h|cpp|xlsx|pdf|png|jpg|jpeg|webp|gif|txt|svg))(?![A-Za-z0-9_])",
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
    "顺便", "再查", "进一步", "整理成", "转成", "合并到", "并入", "补一列", "补充一下", "补充一",
)


def _json_list(raw) -> list[str]:
    if isinstance(raw, list):
        return [str(x) for x in raw if str(x).strip()]
    try:
        parsed = json.loads(raw or "[]")
        return [str(x) for x in parsed if str(x).strip()] if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def extract_signals(title: str, body: str, extra_files: list[str] | None = None) -> dict:
    """Extract normalized domains, file paths, lexical tokens, and display entities."""
    text = f"{title or ''}\n{body or ''}"
    domains: list[str] = []
    seen_dom = set()
    for m in _DOMAIN_RE.finditer(text):
        host = m.group(1).lower().removeprefix("www.")
        # Avoid confusing filenames like foo.csv with web domains unless multi-part/tld is non-file
        if re.search(r"\.(csv|tsv|md|py|js|ts|css|html|json|txt|png|jpg|webp|gif|pdf|xlsx|swift|sql|sh)$", host):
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
        base = f.rsplit("/", 1)[-1].lower()
        tokens.add(base)
        for seg in re.split(r"[_.\-/]+", base):
            if len(seg) >= 2 and seg not in _STOPWORDS:
                tokens.add(seg)
        _add_entity(f)

    for m in _ASCII_RE.finditer(text):
        tok = m.group(0).lower()
        if len(tok) >= 2 and tok not in _STOPWORDS:
            tokens.add(tok)
            if "-" in tok or "_" in tok:
                for sub in re.split(r"[-_]+", tok):
                    if len(sub) >= 2 and sub not in _STOPWORDS:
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
    sigs = extract_signals(row["title"], row["body"], extra_files=extra_files)
    deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
    step = db.execute("SELECT output FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1", (tid,)).fetchone()
    body_text = (deliv["body"] if deliv else "") or (step["output"] if step else "")
    findings, open_q = extract_findings(body_text, live_summary=live_summary)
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
    sigs_b = extract_signals(title, body)
    b_tok = sigs_b["tokens"]
    b_files = _norm_file_keys(sigs_b["files"])
    low_text = f"{title or ''}\n{body or ''}".lower()
    refinement_cue = any(cue in low_text for cue in _REFINEMENT_CUES)

    from . import line_context
    line_ctx = line_context.get_line_context(db, clean_line)
    serial_root_guard = bool(
        line_ctx.get("root_path")
        and line_ctx.get("path_exists")
        and line_ctx.get("git_mode") == "serial"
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
        sigs_a = extract_signals(p["title"], f"{p['body'] or ''}\n{findings}", extra_files=p_files_raw)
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

        if score < 0.16 and not conflicts and not goal_bonus:
            continue

        matches.append({
            "id": p["id"],
            "title": p["title"],
            "status": p["status"],
            "agent": p["agent"],
            "stage": int(p["stage"] or 0),
            "updated": int(p["updated"] or 0),
            "findings": findings[:220],
            "touched_files": (card["touched_files"] if card else sigs_a["files"])[:8],
            "shared_entities": shared_display,
            "conflicts": conflicts,
            "score": score,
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
            "explanation": "未检测到高关联或文件冲突，可独立新建工位并行执行。",
            "recommended_agent": "",
            "top_match": None,
            "matches": [],
            "conflicts": [],
        }

    top_age = stamp - int(top["updated"] or 0)
    if (
        top["score"] >= 0.58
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
        "explanation": explanation,
        "recommended_agent": rec_agent,
        "top_match": top,
        "matches": matches[:3],
        "conflicts": top["conflicts"],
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
    attachments=None,
    exec_mode: str = "",
    agent: str = "",
) -> dict:
    """Merge a follow-up request directly into an active or done same-line task."""
    t = one(db, "SELECT * FROM tasks WHERE id=?", (target_id,))
    c = one(db, "SELECT * FROM candidates WHERE id=?", (target_id,))
    if t["line"] != line or c["line"] != line:
        raise Problem("默认按组织线隔离，不可并入其他组织线的任务", 403)
    clean_body = str(body or "").strip()
    if not clean_body:
        raise Problem("补充指令不能为空")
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
        upsert_context_card(db, target_id)
        return {"id": target_id, "merged": True, "mode": "followup", "round": res["round"]}

    added_atts = []
    if attachments:
        from . import uploads
        added_atts = uploads.append_attachments(db, target_id, line, attachments)
    ev_id = event(db, target_id, "material", clean_body)
    if added_atts and ev_id:
        from . import uploads
        uploads.bind_message_attachments(db, "event_attachments", ev_id, added_atts)
    db.execute("DELETE FROM meta WHERE key=?", ("archive:task:" + target_id,))
    stamp = now()
    if t["status"] in ("paused", "waiting", "blocked"):
        db.execute(
            "UPDATE tasks SET status='queued',reason='',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
            (stamp, target_id),
        )
    else:
        db.execute("UPDATE tasks SET updated=? WHERE id=?", (stamp, target_id))
    upsert_context_card(db, target_id)
    return {"id": target_id, "merged": True, "mode": "supplement"}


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
