"""Compact task labels. The request, execution brief and acceptance criteria stay separate."""
import re
import unicodedata


TITLE_INSTRUCTION = (
    "用用户语言概括核心动作和具体对象或问题，中文约8–16字，其他语言约3–6词。"
    "保留区分任务的关键词，省去项目套话、背景、步骤与验收条件，不截取原句或加省略号"
)
_BREAK = re.compile(r"[\n，。；！？：,;!?،؛؟।]|[.:](?=\s|$)")
_ASIDE = re.compile(r"（[^（）]*）|\([^()]*\)")
_PAIRS = (("「", "」"), ("『", "』"), ("“", "”"), ("（", "）"), ("(", ")"), ("[", "]"))


def _width(text):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def _complete(text):
    return (bool(text) and any(c.isalnum() for c in text)
            and not text.endswith(("…", "..."))
            and all(text.count(a) == text.count(b) for a, b in _PAIRS))


def model_title(value):
    if not isinstance(value, str) or len(value) > 80 or "\n" in value:
        return ""
    title = " ".join(value.split()).strip("*`。！？!?").strip()
    if title.startswith(("{", "[")) and title.endswith(("}", "]")):
        return ""
    if _width(title) > 40 or _BREAK.search(title) or not _complete(title) or "…" in title or "..." in title:
        return ""
    return title


def _plain_text(text):
    text = re.sub(r"(?m)^[ \t]*(?:#{1,6}|[-*•]|\d+[.、])[ \t]*", "", text)
    return _ASIDE.sub("", text).strip() or text


def _restore_phrase(title, body):
    """Recover a legacy middle cut only from a unique matching source clause."""
    head, _, tail = title.partition("…")
    head, tail = head.rstrip(), tail.lstrip()
    if not head or not tail or "…" in tail or not body or title in body:
        return title
    matches = set()
    for part in _BREAK.split(_plain_text(body)):
        phrase = part.strip()
        if (phrase.startswith(head) and phrase.endswith(tail) and len(phrase) > len(head) + len(tail)
                and _width(phrase) > 40 and "…" not in phrase and _complete(phrase)):
            # A long paragraph is not a title, even if both ends match.
            if len(phrase) > 80:
                return title
            matches.add(phrase)
    return matches.pop() if len(matches) == 1 else title


def compact_title(source, suggestion=None, *, verbatim=False):
    """Use the same-turn model label, or extract a self-contained phrase offline."""
    suggested = model_title(suggestion)
    if suggested and (not verbatim or suggested in source):
        return suggested
    text = source.strip()[:2000]
    if _width(text) <= 40 and not _BREAK.search(text) and _complete(text):
        return text
    # A heading before a colon introduces details. Never promote a later
    # constraint, parenthetical example or acceptance check above that heading.
    main = _plain_text(text)
    heading = re.split(r"[：:]\s*(?!/)", main, maxsplit=1)[0]
    if _width(heading) >= 8:
        main = heading
    # A short first sentence can be the entire task. Only skip short lead-ins
    # within that sentence, never in favour of a later instruction.
    first = re.split(r"[\n。；！？;!?؛؟।]|\.(?=\s|$)", main, maxsplit=1)[0].strip()
    if _complete(first):
        main = first
    parts = [p.strip() for p in _BREAK.split(main) if p.strip()]
    for part in parts:
        if _width(part) >= 8 and _complete(part):
            # Preserve the whole clause up to the candidate field limit. Only
            # the view knows how much space the label actually has.
            return part[:180]
    return (next((p for p in parts if _complete(p)), main).strip("… .") or text)[:180]


def auto_source(title, body):
    """Recover only titles copied from the first line by older/direct clients."""
    if not title or not body or len(title) > 180 or (_width(title) <= 40 and not title.endswith("…")):
        return ""
    first = body[:200].lstrip(" #*-\t\n").split("\n", 1)[0].strip()
    if first == title or (title.endswith("…") and first.startswith(title[:-1])):
        return first
    return ""


def display_title(title, body, *, manual=False, goal=""):
    """Read-only projection for old tasks. Keep editable titles and goal names intact."""
    if manual:
        return title
    if goal:
        from .goals_plans import strip_goal_title_prefix
        title = strip_goal_title_prefix(title, goal)
    if "…" in title and not title.endswith("…"):
        return _restore_phrase(title, body)
    if _width(title) <= 40 and not title.endswith("…"):
        return title
    return compact_title(auto_source(title, body) or title)


def _source_hash(line, task_id, title, body):
    from .store import digest, pack
    return digest(pack([line, task_id, title, body]))


def cache_display_title(db, *, line, task_id, title, body, suggestion):
    """Optional local backfill for an explicitly selected legacy task, inside a write transaction."""
    label = model_title(suggestion)
    if not label or label == title or (len(title) <= 20 and "…" not in title):
        return False
    value = _source_hash(line, task_id, title, body) + "\n" + label
    # Compare the reviewed source atomically. Never overwrite a manual rename
    # or a previous summary, even when two maintenance jobs overlap.
    result = db.execute("""INSERT OR IGNORE INTO meta(key,value)
                           SELECT 'task_display_title:' || id, ? FROM candidates
                           WHERE id=? AND line=? AND title=? AND body=?
                             AND NOT EXISTS (SELECT 1 FROM meta WHERE key='title_manual:task:' || candidates.id)""",
                        (value, task_id, line, title, body))
    return result.rowcount == 1


def task_labels(db, ids):
    """Batch resolve canonical labels, even when a cached matter lost punctuation."""
    from .store import rows
    labels = {}
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        marks = ",".join("?" for _ in chunk)
        for row in rows(db, f"""SELECT c.id, c.line, c.title,
                                  CASE WHEN a.key IS NOT NULL OR
                                            (instr(c.title, '…') > 0 AND substr(c.title,-1) != '…')
                                       THEN c.body ELSE substr(c.body,1,200) END AS body,
                                  c.goal, g.title AS goal_title, m.key AS manual, a.value AS cached
                              FROM candidates c LEFT JOIN goals g ON g.id=c.goal
                              LEFT JOIN meta m ON m.key='title_manual:task:' || c.id
                              LEFT JOIN meta a ON a.key='task_display_title:' || c.id
                              WHERE c.id IN ({marks})""", tuple(chunk)):
            goal = row["goal_title"] or ""
            label = ""
            if row["cached"] and not row["manual"]:
                fingerprint, _, suggestion = row["cached"].partition("\n")
                if fingerprint == _source_hash(row["line"], row["id"], row["title"], row["body"]):
                    label = model_title(suggestion)
            if not label:
                label = display_title(row["title"], row["body"], manual=bool(row["manual"]), goal=goal)
            labels[(row["line"], row["id"])] = (label, row["goal"], goal)
    return labels


def attach_display_titles(db, items):
    """Add a display-only field to old long titles without changing API title semantics."""
    long_items = [it for it in items if len(it["title"]) > 20 or "…" in it["title"]]
    labels = task_labels(db, [it["id"] for it in long_items])
    for item in long_items:
        entry = labels.get((item["line"], item["id"]))
        if entry and entry[0] and entry[0] != item["title"]:
            item["display_title"] = entry[0]
