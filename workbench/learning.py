"""Bounded, relevance-gated memory and line-local routing policy.

Signals are observations, never new permissions. Auto-injected memory is strictly
budgeted so routine or unrelated sessions do not bloat subsequent task contexts.
"""
import re

from .store import Problem, field, now, one, rows

POLICY = "line-stage-v1"
ORDER = (
    "codex", "claude", "antigravity", "deepseek", "grokbot",
    "model:openai", "model:anthropic", "model:gemini", "model:grok", "model:qwen", "model:deepseek", "model:custom",
)

# Hard budgets for automatic memory injection (explicit user refs & external KB excluded)
MAX_AUTO_MEMORY_ITEMS = 3
MAX_AUTO_MEMORY_CHARS = 500
MAX_TIP_CHARS = 160
MAX_NOTE_EXCERPT_CHARS = 170
MIN_NOTE_RELEVANCE = 0.20
MIN_FEEDBACK_RELEVANCE = 0.16
MIN_TIP_RELEVANCE = 0.14
TIP_DEDUP_SIMILARITY = 0.65
TIP_STALE_SECONDS = 45 * 86400

_STOPWORDS = frozenset({
    "的", "了", "和", "是", "在", "有", "与", "及", "对", "将", "把", "为", "以", "按", "从", "到",
    "请", "帮", "我", "你", "他", "这", "那", "一个", "需要", "进行", "完成", "任务", "处理", "查看",
    "the", "and", "for", "with", "from", "that", "this", "into", "your", "have", "will", "not", "are",
})
_PRIVATE_SIGNAL_RE = re.compile(
    r"(/Users/|/home/|[A-Za-z]:\\|https?://|[\w.+-]+@[\w-]+\.[\w.-]+|"
    r"\b20\d{2}[-/]\d{1,2}[-/]\d{1,2}\b|\b[0-9a-f]{12,}\b|"
    r"\b[\w-]+\.(?:csv|xlsx|xls|pdf|docx|pptx|sqlite3?|env|pem|key)\b)",
    re.I,
)
_TIP_PREFIX_RE = re.compile(
    r"^(?:开工前核对之前的验收缺[项陷][：:]\s*|验收结论[：:]\s*未通过\s*[（(][^）)]*[）)]\s*|"
    r"验收结论[：:]\s*未通过\s*[：:，,。]?\s*|核心问题[：:]\s*|主要缺[项陷][：:]\s*|原因[：:]\s*)+",
    re.I,
)


def tokenize_memory_text(text: str) -> set[str]:
    """Extract normalized alphanumeric words and CJK bigrams for fast relevance matching."""
    raw = str(text or "").lower()
    if not raw.strip():
        return set()
    tokens: set[str] = set()
    for word in re.findall(r"[a-z0-9_]{2,}", raw):
        if word not in _STOPWORDS:
            tokens.add(word)
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", raw):
        if len(run) == 2:
            if run not in _STOPWORDS:
                tokens.add(run)
        else:
            for i in range(len(run) - 1):
                bg = run[i : i + 2]
                if bg not in _STOPWORDS:
                    tokens.add(bg)
    return tokens


def relevance_score(query_tokens: set[str], doc_tokens: set[str]) -> float:
    """Bounded lexical overlap in [0.0, 1.0], robust to short queries vs longer notes."""
    if not query_tokens or not doc_tokens:
        return 0.0
    inter = len(query_tokens & doc_tokens)
    if inter == 0:
        return 0.0
    denom = min(len(query_tokens), len(doc_tokens))
    # Combine overlap coefficient and Dice similarity to balance precision & recall
    overlap = inter / max(1, denom)
    dice = (2.0 * inter) / max(1, len(query_tokens) + len(doc_tokens))
    return round(0.6 * overlap + 0.4 * dice, 4)


_FTS5_OK: bool | None = None


def _fts5_supported(db) -> bool:
    """Probe SQLite FTS5 compile support once and cache at module level."""
    global _FTS5_OK
    if _FTS5_OK is not None:
        return _FTS5_OK
    if db is None:
        return False
    try:
        opts = {str(r[0]) for r in db.execute("PRAGMA compile_options").fetchall()}
        _FTS5_OK = any("ENABLE_FTS5" in o for o in opts)
        return _FTS5_OK
    except Exception:
        _FTS5_OK = False
        return False


def escape_fts5_query(tokens: set[str] | list[str]) -> str:
    """Quote and escape alphanumeric/CJK-bigram tokens into a safe FTS5 OR MATCH query."""
    safe = []
    for raw in list(tokens or [])[:16]:
        clean = re.sub(r'["\'*():^~\\]', "", str(raw or "").strip())
        if len(clean) >= 2:
            safe.append(f'"{clean}"')
    return " OR ".join(safe)


def hybrid_rank_documents(
    db,
    query: str,
    docs: list[dict],
    *,
    text_fn=None,
    limit: int = 8,
) -> list[tuple[float, dict]]:
    """Hybrid FTS5 BM25 (when available) + CJK bigram lexical recall with zero cross-line bleed."""
    q_tokens = tokenize_memory_text(query)
    if not q_tokens or not docs:
        return []
    bm25_scores: dict[int, float] = {}
    if _fts5_supported(db) and len(docs) >= 2:
        match_q = escape_fts5_query(q_tokens)
        if match_q:
            try:
                # Ephemeral in-memory FTS5 virtual table inside a fresh sqlite3 :memory: connection
                # keeps zero persistent migration/write lock on the live WAL database!
                import sqlite3
                mem = sqlite3.connect(":memory:")
                try:
                    mem.execute("CREATE VIRTUAL TABLE _mem_fts USING fts5(idx UNINDEXED, tok)")
                    batch = []
                    for i, d in enumerate(docs):
                        d_txt = str(text_fn(d) if callable(text_fn) else (d.get("text") or d.get("summary") or d.get("advice") or ""))
                        d_toks = " ".join(sorted(tokenize_memory_text(d_txt)))
                        batch.append((str(i), d_toks))
                    mem.executemany("INSERT INTO _mem_fts(idx, tok) VALUES(?, ?)", batch)
                    rows_hit = mem.execute(
                        "SELECT idx, -bm25(_mem_fts) AS score FROM _mem_fts WHERE _mem_fts MATCH ? ORDER BY bm25(_mem_fts) ASC LIMIT ?",
                        (match_q, max(limit * 2, 16)),
                    ).fetchall()
                    if rows_hit:
                        mx = max(max(float(r[1] or 0.0), 0.001) for r in rows_hit)
                        for r in rows_hit:
                            bm25_scores[int(r[0])] = max(0.0, float(r[1] or 0.0)) / mx
                finally:
                    mem.close()
            except Exception:
                bm25_scores = {}

    ranked: list[tuple[float, dict]] = []
    for i, d in enumerate(docs):
        d_txt = str(text_fn(d) if callable(text_fn) else (d.get("text") or d.get("summary") or d.get("advice") or ""))
        lex = relevance_score(q_tokens, tokenize_memory_text(d_txt))
        fts = bm25_scores.get(i, 0.0)
        score = round(0.55 * fts + 0.45 * lex, 4) if bm25_scores else lex
        if score > 0:
            ranked.append((score, d))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return ranked[: max(1, int(limit or 8))]


def jaccard_similarity(a_text: str, b_text: str) -> float:
    ta = tokenize_memory_text(a_text)
    tb = tokenize_memory_text(b_text)
    if not ta or not tb:
        return 0.0
    union = len(ta | tb)
    return len(ta & tb) / union if union else 0.0


def distill_tip_advice(raw: str) -> str:
    """Strip noisy rejection boilerplate into a concise, reusable rule."""
    s = str(raw or "").strip()
    if not s:
        return ""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"[*_`>#~]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(4):
        cleaned = _TIP_PREFIX_RE.sub("", s).strip()
        if cleaned == s:
            break
        s = cleaned
    s = re.sub(r"\s+", " ", s).strip(" ：:;；-—")
    if len(s) > MAX_TIP_CHARS:
        s = s[: MAX_TIP_CHARS - 1].rstrip(" ，,；;:") + "…"
    return s


def is_shareable_generic_advice(advice: str) -> bool:
    """Only clean, non-identifying rules may be promoted across lines that opt in to share=1."""
    clean = distill_tip_advice(advice)
    if len(clean) < 8:
        return False
    return _PRIVATE_SIGNAL_RE.search(clean) is None


def summarize_note_for_memory(body: str) -> str:
    """Compress an archived delivery note into a short takeaway without execution boilerplate."""
    lines = [ln.strip() for ln in str(body or "").splitlines() if ln.strip()]
    kept: list[str] = []
    for ln in lines:
        if ln.startswith(("阶段执行者：", "验收依据：", "独立核验依据")):
            continue
        clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", ln)
        clean = re.sub(r"[*_`>#~]", "", clean).strip()
        if clean:
            kept.append(clean)
        if sum(len(x) for x in kept) >= MAX_NOTE_EXCERPT_CHARS:
            break
    joined = " · ".join(kept)
    if len(joined) > MAX_NOTE_EXCERPT_CHARS:
        joined = joined[: MAX_NOTE_EXCERPT_CHARS - 1].rstrip() + "…"
    return joined


def _task_query_text(task: dict) -> str:
    parts = [
        str(task.get("title") or ""),
        str(task.get("body") or "")[:400],
        str(task.get("criteria") or "")[:200],
    ]
    return " ".join(p for p in parts if p).strip()


def _retire_stale_tips(db, stamp: int) -> None:
    cutoff = stamp - TIP_STALE_SECONDS
    db.execute(
        """UPDATE tips SET state='retired'
           WHERE state='trial' AND created < ?
             AND NOT EXISTS (SELECT 1 FROM trials t WHERE t.lesson = tips.id AND t.first_pass IS NOT NULL)""",
        (cutoff,),
    )


def choose(db,line,flow,stage,available):
    choices = [a for a in ORDER if a in available]
    if not choices:
        return None
    if not one(db,"SELECT learn FROM lines WHERE id=?",(line,))["learn"]:
        return choices[0]
    history = rows(db,"""SELECT agent,ok FROM observations WHERE line=? AND flow=? AND stage=?
                         ORDER BY id DESC LIMIT 40""",(line,flow,stage))
    def score(agent):
        sample=[r["ok"] for r in history if r["agent"]==agent]
        return (2+sum(sample))/(3+len(sample))
    return max(choices,key=score)


def observe(db,job,ok,why):
    db.execute("""INSERT INTO observations(line,flow,stage,agent,ok,reason,task,created,policy)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
               (job["line"],job["flow"],job["stage"],job["runner"],int(ok),why[:300],job["id"],now(),POLICY))


def compare(db,task):
    t = one(db,"SELECT tasks.*,c.flow FROM tasks JOIN candidates c ON c.id=tasks.id WHERE tasks.id=?",(task,))
    forecast=db.execute("SELECT * FROM forecasts WHERE task=?",(task,)).fetchone()
    rejected=db.execute("SELECT count(*) FROM events WHERE task=? AND kind='rejected'",(task,)).fetchone()[0]
    return {"expected":forecast["prediction"] if forecast else None,"signal":forecast["signal"] if forecast else "",
            "actual":("需要返工" if rejected else "一次通过") if t["status"]=="done" else "尚未交付",
            "rejected":rejected}


def feedback(db,data):
    task=field(data,"id",64)
    t=one(db,"SELECT * FROM tasks WHERE id=?",(task,))
    if t["status"]!="done":
        raise Problem("交付后可记录反馈")
    rating=data.get("rating")
    if rating not in ("useful","revise"):
        raise Problem("请选择使用结果")
    lesson=str(data.get("lesson","")).strip()[:1000]
    old=db.execute("SELECT version FROM feedback WHERE task=?",(task,)).fetchone()
    version=old[0] if old else 0
    if data.get("version",0)!=version:
        raise Problem("反馈已更新，请刷新",409)
    db.execute("INSERT OR REPLACE INTO feedback VALUES(?,?,?,?,?)",(task,rating,lesson,version+1,now()))


def prompt_tip(db,task):
    """Latch at most one relevant trial/active tip per confirmed task, restart-idempotent."""
    existing=db.execute("SELECT lesson FROM trials WHERE task=?",(task["id"],)).fetchone()
    if existing:
        tip=db.execute("SELECT id,line,advice,state FROM tips WHERE id=? AND state IN ('trial','active')",(existing[0],)).fetchone()
        if not tip:
            return None
        clean = distill_tip_advice(tip["advice"]) or str(tip["advice"]).strip()
        return {
            "id": tip["id"],
            "kind": "tip",
            "shared": tip["line"] != task["line"],
            "summary": clean,
            "body": "沿用任务原有范围和验收标准。可参考的历史检查项：" + clean,
        }

    stamp = now()
    _retire_stale_tips(db, stamp)

    line_row = db.execute("SELECT learn, share FROM lines WHERE id=?", (task["line"],)).fetchone()
    if line_row and not line_row["learn"]:
        return None
    allow_shared = bool(line_row and line_row["share"])

    q_tokens = tokenize_memory_text(_task_query_text(task))
    candidates = rows(
        db,
        """SELECT p.id, p.line, p.flow, p.origin, p.advice, p.state, p.created,
                  COALESCE(c.title, '') AS origin_title,
                  COALESCE(c.body, '') AS origin_body,
                  COALESCE(c.criteria, '') AS origin_criteria,
                  COALESCE(l.share, 0) AS origin_share,
                  COUNT(tr.first_pass) AS evaluated,
                  COALESCE(SUM(tr.first_pass), 0) AS first_pass
           FROM tips p
           LEFT JOIN candidates c ON c.id = p.origin
           LEFT JOIN lines l ON l.id = p.line
           LEFT JOIN trials tr ON tr.lesson = p.id
           WHERE p.flow = ? AND COALESCE(p.origin, '') != ? AND p.state IN ('trial', 'active')
             AND (p.line = ? OR (? = 1 AND p.state = 'active' AND COALESCE(l.share, 0) = 1))
           GROUP BY p.id
           ORDER BY p.created DESC, p.rowid DESC
           LIMIT 24""",
        (task["flow"], task["id"], task["line"], 1 if allow_shared else 0),
    )

    best = None
    best_score = -1.0
    for idx, row in enumerate(candidates):
        is_cross_line = row["line"] != task["line"]
        if is_cross_line:
            if int(row["first_pass"] or 0) < 2 or not is_shareable_generic_advice(row["advice"]):
                continue
        doc_text = " ".join([
            distill_tip_advice(row["advice"]),
            str(row["origin_title"] or ""),
            str(row["origin_body"] or "")[:240],
            str(row["origin_criteria"] or "")[:120],
        ])
        rel = relevance_score(q_tokens, tokenize_memory_text(doc_text))
        if q_tokens and rel < MIN_TIP_RELEVANCE:
            continue
        pass_bonus = 0.08 if row["state"] == "active" else 0.0
        recency_bonus = max(0.0, 0.05 - idx * 0.004)
        local_bonus = 0.0 if is_cross_line else 0.06
        total_score = rel + pass_bonus + recency_bonus + local_bonus
        if total_score > best_score:
            best_score = total_score
            best = row

    if not best:
        return None
    db.execute("INSERT OR IGNORE INTO trials(task,lesson) VALUES(?,?)",(task["id"],best["id"]))
    clean = distill_tip_advice(best["advice"]) or str(best["advice"]).strip()
    return {
        "id": best["id"],
        "kind": "tip",
        "shared": best["line"] != task["line"],
        "summary": clean,
        "body": "沿用任务原有范围和验收标准。可参考的历史检查项：" + clean,
    }


def select_task_memory(db, task: dict, *, stage: int = 0, phase_name: str = "") -> tuple[list[dict], list[dict]]:
    """Select relevance-gated, strictly budgeted automatic memory for a task stage.

    Returns (injected_note_dicts, trace_meta_items).
    Explicit user references and external KB documents are handled separately.
    """
    line_row = db.execute("SELECT learn FROM lines WHERE id=?", (task["line"],)).fetchone()
    learn_enabled = bool(line_row["learn"]) if line_row else True
    q_tokens = tokenize_memory_text(_task_query_text(task))

    selected: list[dict] = []
    trace_items: list[dict] = []
    used_chars = 0

    def try_add(item_id: str, kind: str, summary: str, body: str, *, shared: bool = False, score: float = 0.0) -> bool:
        nonlocal used_chars
        if len(selected) >= MAX_AUTO_MEMORY_ITEMS:
            return False
        text = str(body or "").strip()
        if not text:
            return False
        remaining = MAX_AUTO_MEMORY_CHARS - used_chars
        if remaining < 32:
            return False
        if len(text) > remaining:
            text = text[: remaining - 1].rstrip() + "…"
        selected.append({"id": item_id, "body": text})
        trace_items.append({
            "id": item_id,
            "kind": kind,
            "summary": summary[:120],
            "shared": bool(shared),
            "score": round(score, 3),
        })
        used_chars += len(text)
        return True

    # 1) Relevant distilled tip (at most 1, latched per task)
    if learn_enabled:
        tip = prompt_tip(db, task)
        if tip:
            try_add(tip["id"], "tip", tip.get("summary") or tip["body"], tip["body"], shared=bool(tip.get("shared")), score=1.0)

    # 2) Relevant explicit user feedback from same line + flow
    if learn_enabled and q_tokens and len(selected) < MAX_AUTO_MEMORY_ITEMS:
        fb_rows = rows(
            db,
            """SELECT f.task AS id, f.lesson AS body, COALESCE(c.title, '') AS title
               FROM feedback f
               JOIN tasks t ON t.id = f.task
               JOIN candidates c ON c.id = t.id
               WHERE t.line = ? AND c.flow = ? AND f.lesson != '' AND t.id != ?
               ORDER BY f.updated DESC
               LIMIT 15""",
            (task["line"], task["flow"], task["id"]),
        )
        scored_fb = [
            (rel, r)
            for rel, r in hybrid_rank_documents(
                db,
                _task_query_text(task),
                fb_rows,
                text_fn=lambda row: f"{row['title']} {row['body']}",
                limit=3,
            )
            if rel >= MIN_FEEDBACK_RELEVANCE
        ]
        for rel, r in scored_fb[:1]:
            clean = distill_tip_advice(r["body"]) or str(r["body"]).strip()[:MAX_TIP_CHARS]
            try_add(f"fb:{r['id']}", "feedback", clean, f"历史使用反馈：{clean}", score=rel)

    # 3) Relevance-gated archived notes (never blindly stuff unrelated recent sessions)
    if q_tokens and len(selected) < MAX_AUTO_MEMORY_ITEMS:
        note_rows = rows(
            db,
            """SELECT id, body FROM notes
               WHERE line = ? AND COALESCE(task, '') != ?
               ORDER BY created DESC
               LIMIT 60""",
            (task["line"], task["id"]),
        )
        scored_notes = []
        for r in note_rows:
            excerpt = summarize_note_for_memory(r["body"])
            if not excerpt:
                continue
            rel = relevance_score(q_tokens, tokenize_memory_text(excerpt))
            if rel >= MIN_NOTE_RELEVANCE:
                scored_notes.append((rel, r["id"], excerpt))
        scored_notes.sort(key=lambda x: x[0], reverse=True)
        for rel, nid, excerpt in scored_notes[:2]:
            try_add(nid, "note", excerpt, f"相关历史结论：{excerpt}", score=rel)

    return selected, trace_items


def settle_tip(db,task):
    from . import workflow_hub
    from .store import uid
    if not workflow_hub.get_stage_runtime(db, "distill").get("enabled", True):
        return
    line=one(db,"SELECT c.line,c.flow,l.learn FROM candidates c JOIN lines l ON l.id=c.line WHERE c.id=?",(task,))
    if not line["learn"]:
        return
    rejection=db.execute("SELECT body FROM events WHERE task=? AND kind='rejected' ORDER BY id DESC LIMIT 1",(task,)).fetchone()
    trial=db.execute("SELECT lesson FROM trials WHERE task=?",(task,)).fetchone()
    if trial:
        db.execute("UPDATE trials SET first_pass=? WHERE task=?",(int(not rejection),task))
        outcomes=[r[0] for r in db.execute("SELECT first_pass FROM trials WHERE lesson=? AND first_pass IS NOT NULL ORDER BY rowid DESC LIMIT 5",(trial[0],))]
        state="retired" if outcomes[:2]==[0,0] else ("active" if len(outcomes)>=3 and all(outcomes[:3]) else None)
        if state:
            db.execute("UPDATE tips SET state=? WHERE id=? AND state IN ('trial','active')",(state,trial[0]))
    if rejection:
        clean = distill_tip_advice(rejection[0])
        if not clean:
            return
        stamp = now()
        # Deduplicate against existing active/trial tips in same line + flow
        existing_tips = rows(
            db,
            "SELECT id, advice FROM tips WHERE line=? AND flow=? AND state IN ('trial','active') ORDER BY created DESC LIMIT 20",
            (line["line"], line["flow"]),
        )
        for ex in existing_tips:
            if jaccard_similarity(clean, distill_tip_advice(ex["advice"])) >= TIP_DEDUP_SIMILARITY:
                db.execute("UPDATE tips SET created=? WHERE id=?", (stamp, ex["id"]))
                return
        db.execute("""INSERT OR IGNORE INTO tips(id,line,flow,origin,advice,state,created)
                   VALUES(?,?,?,?,?,'trial',?)""",(uid(),line["line"],line["flow"],task,clean,stamp))

