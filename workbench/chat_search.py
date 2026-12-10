"""Full-text chat history search across agent threads, task turns, candidates, and deliveries."""
from __future__ import annotations

import json
import re
from typing import Any

from . import turn_distill
from .store import _SYSTEM_CONTEXT_FOOTER_RE, archive_map, resolve_task_titles, rows

_UI_ANN_BLOCK_RE = re.compile(
    r"(?:^|\n)(?:---\n)?\[veeco-ui-annotations\]\s*\n[\s\S]*?\n\[/veeco-ui-annotations\]"
)
_CTX_ATTACH_BLOCK_RE = re.compile(
    r"(?:^|\n{1,2})\[附带上下文\]\n(?:[^\n]+(?:\n- [^\n]+)*)"
)
_SKIP_MATERIAL_PREFIXES = (
    "验收返工：",
    "【用户已批准执行方案】",
    "【中枢预检已自动拍板】",
    "【未竟事项自审已自动续做】",
)
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_MD_FENCE_RE = re.compile(r"```+[a-zA-Z0-9_-]*\s*")
_MD_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_MD_QUOTE_RE = re.compile(r"(?m)^\s{0,3}>\s?")


def _sql_like_pattern(tok: str) -> str:
    escaped = tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _is_sql_like_safe(tok: str, *, json_col: bool = False) -> bool:
    if not tok:
        return False
    if json_col and ('"' in tok or "\\" in tok):
        return False
    for ch in tok:
        if ord(ch) >= 128 and ch.lower() != ch.upper():
            return False
    return True


def _clean_user_text(raw: Any) -> str:
    s = str(raw or "")
    if not s.strip():
        return ""
    s = _SYSTEM_CONTEXT_FOOTER_RE.sub("", s)
    s = _UI_ANN_BLOCK_RE.sub("\n", s)
    s = _CTX_ATTACH_BLOCK_RE.sub("\n", s)
    return s.strip()


def _clean_assistant_text(raw: Any) -> str:
    s = str(raw or "")
    if not s.strip():
        return ""
    return turn_distill.strip_protocol_blocks(s).strip()


def _flatten_for_snippet(raw: str) -> str:
    s = str(raw or "")
    if not s:
        return ""
    s = _MD_IMAGE_RE.sub("[图片]", s)
    s = _MD_LINK_RE.sub(r"\1", s)
    s = _MD_FENCE_RE.sub(" ", s)
    s = _MD_HEADING_RE.sub("", s)
    s = _MD_QUOTE_RE.sub("", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _make_snippet(text: str, terms: list[str], q_lower: str = "", *, max_len: int = 116) -> str:
    flat = _flatten_for_snippet(text)
    if not flat:
        return ""
    if len(flat) <= max_len:
        return flat
    low = flat.lower()
    pos = -1
    if q_lower:
        pos = low.find(q_lower)
    if pos < 0:
        positions = [low.find(t) for t in terms if t and low.find(t) >= 0]
        if positions:
            pos = min(positions)
    if pos < 0 or pos < max_len - 24:
        return flat[: max_len - 1].rstrip() + "…"
    start = max(0, pos - 36)
    end = start + max_len
    if end > len(flat):
        end = len(flat)
        start = max(0, end - max_len)
    core = flat[start:end].strip()
    if start > 0:
        core = "…" + core
    if end < len(flat):
        core = core.rstrip() + "…"
    return core


def _score_text(clean_text: str, title: str, q_lower: str, terms: list[str], *, is_body: bool) -> int:
    if not terms:
        return 0
    if is_body:
        body_low = clean_text.lower()
        if all(t in body_low for t in terms):
            return 120 if (q_lower and q_lower in body_low) else 95
        if title:
            combined_low = f"{title}\n{clean_text}".lower()
            if all(t in combined_low for t in terms):
                return 70
        return 0
    title_low = str(title or "").lower()
    if not title_low:
        return 0
    if all(t in title_low for t in terms):
        return 115 if (q_lower and q_lower in title_low) else 90
    return 0


def _extract_turn_event_parts(kind: str, raw_body: Any) -> tuple[str, int]:
    raw_str = str(raw_body or "")
    stripped = raw_str.strip()
    if not stripped:
        return "", 1
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            obj = json.loads(stripped)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            key = "prompt" if kind == "turn_user" else "text"
            val = obj.get(key)
            text = str(val) if isinstance(val, str) else ""
            try:
                rno = int(obj.get("round") or 1)
            except (TypeError, ValueError):
                rno = 1
            return text, max(1, rno)
    return raw_str, 1


def _build_like_clauses(
    cols: str,
    tokens: list[str],
    *,
    json_col: bool = False,
) -> tuple[list[str], list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for tok in tokens:
        if _is_sql_like_safe(tok, json_col=json_col):
            clauses.append(f"{cols} LIKE ? ESCAPE '\\'")
            params.append(_sql_like_pattern(tok))
    return clauses, params


def search_chats(
    db,
    query: str,
    *,
    line: str = "",
    limit: int = 20,
    include_archived: bool = True,
) -> dict[str, Any]:
    """Search chat messages and titles across agent threads, tasks, and pending candidates."""
    clean_line = str(line or "").strip()
    raw_q = str(query or "").strip()[:200]
    try:
        eff_limit = max(1, min(int(limit or 20), 50))
    except (TypeError, ValueError):
        eff_limit = 20

    q_lower = raw_q.lower()
    tokens = list(dict.fromkeys(t for t in re.split(r"\s+", q_lower) if t))[:6]
    if not tokens:
        return {
            "query": raw_q,
            "line": clean_line,
            "terms": [],
            "total": 0,
            "truncated": False,
            "items": [],
        }

    line_names = {r["id"]: r["name"] for r in rows(db, "SELECT id, name FROM lines")}
    arch = archive_map(db)

    conversations: dict[tuple[str, str], dict[str, Any]] = {}
    seen_body_fp: dict[tuple[str, str], set[tuple[str, str]]] = {}

    def _record_hit(
        kind: str,
        item_id: str,
        *,
        line_id: str,
        title: str,
        score: int,
        role: str,
        snippet: str,
        source: str,
        message_id: str,
        anchor: str,
        round_no: int,
        at: int,
        updated: int,
        is_body: bool,
        dedup_text: str = "",
    ) -> None:
        if score <= 0 or not item_id:
            return
        archived = bool(arch.get((kind, item_id), 0))
        if not include_archived and archived:
            return
        ckey = (kind, item_id)
        fp_added = False
        if is_body:
            fp_set = seen_body_fp.setdefault(ckey, set())
            fp = (role, _flatten_for_snippet(dedup_text or snippet)[:180])
            if fp in fp_set:
                return
            fp_set.add(fp)
            fp_added = True

        existing = conversations.get(ckey)
        if existing is None:
            conversations[ckey] = {
                "kind": kind,
                "id": item_id,
                "line": line_id,
                "line_name": line_names.get(line_id, line_id) if line_id else "",
                "title": title or "未命名会话",
                "role": role,
                "snippet": snippet,
                "source": source,
                "message_id": message_id,
                "anchor": anchor,
                "round": round_no,
                "match_count": 1,
                "at": at,
                "updated": updated,
                "archived": archived,
                "_score": score,
                "_has_body": is_body,
            }
            return

        if fp_added:
            existing["match_count"] = (int(existing.get("match_count") or 0) + 1) if existing["_has_body"] else 1
        if title and (not existing["title"] or existing["title"] == "未命名会话"):
            existing["title"] = title
        if updated > existing["updated"]:
            existing["updated"] = updated

        # Prefer showing an actual body snippet over a title-only hit when scores are close.
        cur_score = int(existing["_score"])
        cur_has_body = bool(existing["_has_body"])
        replace_display = False
        if is_body and not cur_has_body:
            replace_display = score >= cur_score - 25
        elif not is_body and cur_has_body:
            replace_display = False
        else:
            replace_display = (score, at) > (cur_score, existing["at"])

        if score > cur_score:
            existing["_score"] = score
        if replace_display:
            existing["role"] = role
            existing["snippet"] = snippet
            existing["source"] = source
            existing["message_id"] = message_id
            existing["anchor"] = anchor
            existing["round"] = round_no
            existing["at"] = at
            existing["_has_body"] = is_body

    # A. Agent thread messages (skipping briefing cards, empty messages & internal Bot/Secretary threads)
    has_bot_matters = bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone())
    not_bot_th = "NOT EXISTS (SELECT 1 FROM meta mb WHERE mb.key = 'bot:thread:' || th.id)"
    if has_bot_matters:
        not_bot_th += " AND NOT EXISTS (SELECT 1 FROM bot_matters bm WHERE bm.thread_id = th.id)"
    msg_where = ["m.runtime <> 'briefing'", "trim(m.content) <> ''", not_bot_th]
    msg_params: list[Any] = []
    if clean_line:
        msg_where.append("th.line = ?")
        msg_params.append(clean_line)
    msg_expr = "m.content" if len(tokens) == 1 else "(th.title || ' ' || m.content)"
    like_cls, like_prm = _build_like_clauses(msg_expr, tokens, json_col=False)
    msg_where.extend(like_cls)
    msg_params.extend(like_prm)
    msg_rows = rows(
        db,
        f"""SELECT m.id, m.thread, m.role, m.content, m.created,
                   th.line, th.title, th.updated
            FROM agent_messages m
            JOIN agent_threads th ON th.id = m.thread
            WHERE {' AND '.join(msg_where)}
            ORDER BY m.created DESC, m.rowid DESC
            LIMIT 500""",
        tuple(msg_params),
    )
    for mr in msg_rows:
        role = "user" if str(mr["role"] or "") == "user" else "assistant"
        clean_txt = _clean_user_text(mr["content"]) if role == "user" else _clean_assistant_text(mr["content"])
        if not clean_txt:
            continue
        score = _score_text(clean_txt, str(mr["title"] or ""), q_lower, tokens, is_body=True)
        if score <= 0:
            continue
        _record_hit(
            "thread",
            str(mr["thread"]),
            line_id=str(mr["line"] or ""),
            title=str(mr["title"] or ""),
            score=score,
            role=role,
            snippet=_make_snippet(clean_txt, tokens, q_lower),
            source="agent_message",
            message_id=str(mr["id"] or ""),
            anchor="",
            round_no=0,
            at=int(mr["created"] or mr["updated"] or 0),
            updated=int(mr["updated"] or mr["created"] or 0),
            is_body=True,
            dedup_text=clean_txt,
        )

    # B. Agent thread titles
    not_bot_plain = "NOT EXISTS (SELECT 1 FROM meta mb WHERE mb.key = 'bot:thread:' || agent_threads.id)"
    if has_bot_matters:
        not_bot_plain += " AND NOT EXISTS (SELECT 1 FROM bot_matters bm WHERE bm.thread_id = agent_threads.id)"
    th_where = ["trim(title) <> ''", not_bot_plain]
    th_params: list[Any] = []
    if clean_line:
        th_where.append("line = ?")
        th_params.append(clean_line)
    like_cls, like_prm = _build_like_clauses("title", tokens, json_col=False)
    th_where.extend(like_cls)
    th_params.extend(like_prm)
    th_rows = rows(
        db,
        f"""SELECT id, line, title, created, updated
            FROM agent_threads
            WHERE {' AND '.join(th_where)}
            ORDER BY updated DESC, rowid DESC
            LIMIT 200""",
        tuple(th_params),
    )
    for tr in th_rows:
        th_title = str(tr["title"] or "")
        score = _score_text("", th_title, q_lower, tokens, is_body=False)
        if score <= 0:
            continue
        _record_hit(
            "thread",
            str(tr["id"]),
            line_id=str(tr["line"] or ""),
            title=th_title,
            score=score,
            role="",
            snippet=_make_snippet(th_title, tokens, q_lower),
            source="thread_title",
            message_id="",
            anchor="",
            round_no=0,
            at=int(tr["updated"] or tr["created"] or 0),
            updated=int(tr["updated"] or tr["created"] or 0),
            is_body=False,
        )

    # C. Task conversation events (turn_user, turn_assistant, user material supplements)
    ev_where = ["e.kind IN ('turn_user', 'turn_assistant', 'material')", "trim(e.body) <> ''"]
    ev_params: list[Any] = []
    if clean_line:
        ev_where.append("t.line = ?")
        ev_params.append(clean_line)
    ev_expr = "e.body" if len(tokens) == 1 else "(c.title || ' ' || e.body)"
    like_cls, like_prm = _build_like_clauses(ev_expr, tokens, json_col=True)
    ev_where.extend(like_cls)
    ev_params.extend(like_prm)
    ev_rows = rows(
        db,
        f"""SELECT e.id, e.task, e.kind, e.body, e.created,
                   t.line, t.updated, c.title
            FROM events e
            JOIN tasks t ON t.id = e.task
            JOIN candidates c ON c.id = t.id
            WHERE {' AND '.join(ev_where)}
            ORDER BY e.created DESC, e.id DESC
            LIMIT 600""",
        tuple(ev_params),
    )
    for er in ev_rows:
        ev_kind = str(er["kind"] or "")
        raw_body = str(er["body"] or "")
        if ev_kind == "material":
            if raw_body.startswith(_SKIP_MATERIAL_PREFIXES):
                continue
            clean_txt = _clean_user_text(raw_body)
            role = "user"
            source = "supplement"
            round_no = 0
            anchor = f"ses-sup-{er['id']}"
        elif ev_kind == "turn_user":
            extracted, round_no = _extract_turn_event_parts("turn_user", raw_body)
            clean_txt = _clean_user_text(extracted)
            role = "user"
            source = "turn_user"
            anchor = f"ses-r-{round_no}"
        else:
            extracted, round_no = _extract_turn_event_parts("turn_assistant", raw_body)
            clean_txt = _clean_assistant_text(extracted)
            role = "assistant"
            source = "turn_assistant"
            anchor = f"ses-r-{round_no}"
        if not clean_txt:
            continue
        c_title = str(er["title"] or "")
        score = _score_text(clean_txt, c_title, q_lower, tokens, is_body=True)
        if score <= 0:
            continue
        _record_hit(
            "task",
            str(er["task"]),
            line_id=str(er["line"] or ""),
            title=c_title,
            score=score,
            role=role,
            snippet=_make_snippet(clean_txt, tokens, q_lower),
            source=source,
            message_id="",
            anchor=anchor,
            round_no=round_no,
            at=int(er["created"] or er["updated"] or 0),
            updated=int(er["updated"] or er["created"] or 0),
            is_body=True,
            dedup_text=clean_txt,
        )

    # D. Task candidate title/body and delivery fallback
    t_where = ["1=1"]
    t_params: list[Any] = []
    if clean_line:
        t_where.append("t.line = ?")
        t_params.append(clean_line)
    like_cls, like_prm = _build_like_clauses("(c.title || ' ' || c.body || ' ' || COALESCE(d.body, ''))", tokens, json_col=False)
    t_where.extend(like_cls)
    t_params.extend(like_prm)
    task_rows = rows(
        db,
        f"""SELECT t.id, t.line, t.created, t.updated,
                   c.title, c.body,
                   d.body AS delivery_body, d.created AS delivered_at
            FROM tasks t
            JOIN candidates c ON c.id = t.id
            LEFT JOIN deliveries d ON d.task = t.id
            WHERE {' AND '.join(t_where)}
            ORDER BY t.updated DESC, t.rowid DESC
            LIMIT 300""",
        tuple(t_params),
    )
    task_row_meta: dict[str, dict[str, Any]] = {}
    for tr in task_rows:
        tid = str(tr["id"])
        t_title = str(tr["title"] or "")
        task_row_meta[tid] = {"id": tid, "title": t_title, "body": str(tr["body"] or "")}
        t_updated = int(tr["updated"] or tr["created"] or 0)
        clean_c_body = _clean_user_text(tr["body"])
        if clean_c_body:
            score_cb = _score_text(clean_c_body, t_title, q_lower, tokens, is_body=True)
            if score_cb > 0:
                _record_hit(
                    "task",
                    tid,
                    line_id=str(tr["line"] or ""),
                    title=t_title,
                    score=score_cb,
                    role="user",
                    snippet=_make_snippet(clean_c_body, tokens, q_lower),
                    source="candidate_body",
                    message_id="",
                    anchor="ses-r-1",
                    round_no=1,
                    at=int(tr["created"] or t_updated),
                    updated=t_updated,
                    is_body=True,
                    dedup_text=clean_c_body,
                )
        clean_deliv = _clean_assistant_text(tr["delivery_body"])
        if clean_deliv:
            score_db = _score_text(clean_deliv, t_title, q_lower, tokens, is_body=True)
            if score_db > 0:
                _record_hit(
                    "task",
                    tid,
                    line_id=str(tr["line"] or ""),
                    title=t_title,
                    score=score_db,
                    role="assistant",
                    snippet=_make_snippet(clean_deliv, tokens, q_lower),
                    source="delivery",
                    message_id="",
                    anchor="",
                    round_no=0,
                    at=int(tr["delivered_at"] or t_updated),
                    updated=t_updated,
                    is_body=True,
                    dedup_text=clean_deliv,
                )
        score_title = _score_text("", t_title, q_lower, tokens, is_body=False)
        if score_title > 0:
            _record_hit(
                "task",
                tid,
                line_id=str(tr["line"] or ""),
                title=t_title,
                score=score_title,
                role="",
                snippet=_make_snippet(t_title, tokens, q_lower),
                source="task_title",
                message_id="",
                anchor="",
                round_no=0,
                at=t_updated,
                updated=t_updated,
                is_body=False,
            )

    # E. Pending candidates (excluding ignored/withdrawn/processed and rows already in tasks)
    c_where = [
        "c.status = 'pending'",
        "NOT EXISTS (SELECT 1 FROM tasks t WHERE t.id = c.id)",
    ]
    c_params: list[Any] = []
    if clean_line:
        c_where.append("c.line = ?")
        c_params.append(clean_line)
    like_cls, like_prm = _build_like_clauses("(c.title || ' ' || c.body)", tokens, json_col=False)
    c_where.extend(like_cls)
    c_params.extend(like_prm)
    cand_rows = rows(
        db,
        f"""SELECT c.id, c.line, c.title, c.body, c.created
            FROM candidates c
            WHERE {' AND '.join(c_where)}
            ORDER BY c.created DESC, c.rowid DESC
            LIMIT 200""",
        tuple(c_params),
    )
    for cr in cand_rows:
        cid = str(cr["id"])
        c_title = str(cr["title"] or "")
        c_created = int(cr["created"] or 0)
        clean_cb = _clean_user_text(cr["body"])
        if clean_cb:
            score_cb = _score_text(clean_cb, c_title, q_lower, tokens, is_body=True)
            if score_cb > 0:
                _record_hit(
                    "candidate",
                    cid,
                    line_id=str(cr["line"] or ""),
                    title=c_title,
                    score=score_cb,
                    role="user",
                    snippet=_make_snippet(clean_cb, tokens, q_lower),
                    source="candidate_body",
                    message_id="",
                    anchor="",
                    round_no=0,
                    at=c_created,
                    updated=c_created,
                    is_body=True,
                    dedup_text=clean_cb,
                )
        score_ct = _score_text("", c_title, q_lower, tokens, is_body=False)
        if score_ct > 0:
            _record_hit(
                "candidate",
                cid,
                line_id=str(cr["line"] or ""),
                title=c_title,
                score=score_ct,
                role="",
                snippet=_make_snippet(c_title, tokens, q_lower),
                source="candidate_title",
                message_id="",
                anchor="",
                round_no=0,
                at=c_created,
                updated=c_created,
                is_body=False,
            )

    all_items = list(conversations.values())
    all_items.sort(
        key=lambda it: (
            -(int(it["_score"]) - (6 if it["archived"] else 0)),
            -int(it["at"] or 0),
            -int(it["updated"] or 0),
        )
    )
    total = len(all_items)
    truncated = total > eff_limit
    sliced = all_items[:eff_limit]

    # Resolve canonical session titles for matched tasks in the returned slice.
    task_ids_to_resolve = [it["id"] for it in sliced if it["kind"] == "task"]
    if task_ids_to_resolve:
        missing_ids = [tid for tid in task_ids_to_resolve if tid not in task_row_meta]
        if missing_ids:
            ph = ",".join("?" for _ in missing_ids)
            extra = rows(
                db,
                f"SELECT id, title, body FROM candidates WHERE id IN ({ph})",
                tuple(missing_ids),
            )
            for er in extra:
                task_row_meta[str(er["id"])] = {
                    "id": str(er["id"]),
                    "title": str(er["title"] or ""),
                    "body": str(er["body"] or ""),
                }
        resolve_input = [task_row_meta[tid] for tid in task_ids_to_resolve if tid in task_row_meta]
        title_map = resolve_task_titles(db, resolve_input)
        for it in sliced:
            if it["kind"] == "task":
                tinfo = title_map.get(it["id"])
                if tinfo and tinfo.get("session_title"):
                    it["title"] = tinfo["session_title"]

    for it in sliced:
        it.pop("_score", None)
        it.pop("_has_body", None)

    return {
        "query": raw_q,
        "line": clean_line,
        "terms": tokens,
        "total": total,
        "truncated": truncated,
        "items": sliced,
    }
