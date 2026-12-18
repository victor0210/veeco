"""In-flight task message queue and interactive subagent Q&A cards for Veeco."""
from __future__ import annotations

import json
import re
from typing import Any

from .store import Problem, event, now, one, pack, uid

QUEUE_META_PREFIX = "task_queue:"
STEER_META_PREFIX = "task_steer:"
MERGED_ITEMS_META_PREFIX = "task_merged_items:"
QUESTION_META_PREFIX = "task_question:"
MAX_QUEUE_ITEMS = 12
MAX_MERGED_ITEMS = 24
VALID_INTEGRATION_MODES = ("co_design", "mid_exec", "tail_followup", "parallel_branch", "sequence_wait")


def _queue_key(tid: str) -> str:
    return QUEUE_META_PREFIX + str(tid or "")


def _steer_key(tid: str) -> str:
    return STEER_META_PREFIX + str(tid or "")


def _merged_items_key(tid: str) -> str:
    return MERGED_ITEMS_META_PREFIX + str(tid or "")


def _question_key(tid: str) -> str:
    return QUESTION_META_PREFIX + str(tid or "")


def list_merged_items(db, tid: str) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_merged_items_key(tid),)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        items = json.loads(row["value"])
        if isinstance(items, list):
            return [x for x in items if isinstance(x, dict) and str(x.get("id") or "").strip()]
    except (ValueError, TypeError):
        pass
    return []


def _save_merged_items(db, tid: str, items: list[dict]) -> list[dict]:
    clean = [x for x in (items or []) if isinstance(x, dict) and str(x.get("id") or "").strip()][-MAX_MERGED_ITEMS:]
    if not clean:
        db.execute("DELETE FROM meta WHERE key=?", (_merged_items_key(tid),))
    else:
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (_merged_items_key(tid), pack(clean)))
    return clean


def record_merged_item(
    db,
    tid: str,
    *,
    title: str,
    body: str,
    integration_mode: str = "tail_followup",
    target_stage_idx: int = 0,
    target_stage_name: str = "",
    status: str = "waiting",
    queue_item_id: str = "",
    source: str = "auto_merge",
    reason: str = "",
    attachment_ids: list[str] | None = None,
    round_num: int = 1,
) -> dict:
    """Persist a merged follow-up requirement across queue -> active -> done so DAG/tree stays truthful."""
    imode = str(integration_mode or "tail_followup").strip().lower()
    if imode not in VALID_INTEGRATION_MODES:
        imode = "tail_followup"
    st = str(status or "waiting").strip().lower()
    if st not in ("waiting", "running", "done"):
        st = "waiting"
    stamp = now()
    clean_body = str(body or "").strip()[:4000]
    raw_title = str(title or "").strip()
    if not raw_title:
        first_ln = next((ln.strip() for ln in clean_body.splitlines() if ln.strip()), "")
        raw_title = first_ln or "补充协同要求"
    entry: dict[str, Any] = {
        "id": f"mrg_{uid()[:10]}",
        "title": raw_title[:80],
        "body": clean_body,
        "integration_mode": imode,
        "target_stage_idx": max(0, int(target_stage_idx or 0)),
        "target_stage_name": str(target_stage_name or "")[:40],
        "status": st,
        "queue_item_id": str(queue_item_id or "").strip(),
        "source": str(source or "auto_merge").strip()[:32],
        "reason": str(reason or "").strip()[:240],
        "attachment_ids": _clean_attachment_ids(attachment_ids),
        "round": max(1, int(round_num or 1)),
        "created_at": stamp,
        "activated_at": stamp if st == "running" else 0,
        "finished_at": stamp if st == "done" else 0,
    }
    items = list_merged_items(db, tid)
    items.append(entry)
    _save_merged_items(db, tid, items)
    return entry


def mark_merged_items_by_queue_ids(
    db,
    tid: str,
    queue_ids: set[str] | list[str],
    status: str,
    *,
    stage_idx: int | None = None,
    round_num: int | None = None,
) -> list[dict]:
    qset = {str(x or "").strip() for x in (queue_ids or ()) if str(x or "").strip()}
    if not qset:
        return list_merged_items(db, tid)
    items = list_merged_items(db, tid)
    if not items:
        return []
    stamp = now()
    changed = False
    for it in items:
        if str(it.get("queue_item_id") or "") in qset:
            it["status"] = status
            if stage_idx is not None:
                it["target_stage_idx"] = max(0, int(stage_idx))
            if round_num is not None:
                it["round"] = max(1, int(round_num))
            if status == "running" and not int(it.get("activated_at") or 0):
                it["activated_at"] = stamp
            if status == "done":
                it["finished_at"] = stamp
            changed = True
    return _save_merged_items(db, tid, items) if changed else items


def mark_active_merged_items_done(
    db,
    tid: str,
    *,
    stage_idx: int | None = None,
    is_last: bool = False,
) -> list[dict]:
    items = list_merged_items(db, tid)
    if not items:
        return []
    stamp = now()
    changed = False
    for it in items:
        if str(it.get("status") or "") != "running":
            continue
        it_sidx = int(it.get("target_stage_idx") or 0)
        if is_last or (stage_idx is not None and it_sidx <= int(stage_idx)):
            it["status"] = "done"
            it["finished_at"] = stamp
            changed = True
    return _save_merged_items(db, tid, items) if changed else items


def list_queue(db, tid: str) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_queue_key(tid),)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        items = json.loads(row["value"])
        if isinstance(items, list):
            return [
                x for x in items
                if isinstance(x, dict) and (str(x.get("text") or "").strip() or x.get("attachment_ids"))
            ]
    except (ValueError, TypeError):
        pass
    return []


def list_queues_map(db) -> dict[str, list[dict]]:
    """Batch-load all non-empty task queues in a single query."""
    from .store import meta_prefix_rows

    out: dict[str, list[dict]] = {}
    for row in meta_prefix_rows(db, QUEUE_META_PREFIX):
        key = str(row["key"] or "")
        tid = key[len(QUEUE_META_PREFIX):].strip()
        if not tid or not row["value"]:
            continue
        try:
            items = json.loads(row["value"])
            if isinstance(items, list):
                valid = [
                    x for x in items
                    if isinstance(x, dict) and (str(x.get("text") or "").strip() or x.get("attachment_ids"))
                ]
                if valid:
                    out[tid] = valid
        except (ValueError, TypeError):
            continue
    return out


def _save_queue(db, tid: str, items: list[dict]) -> list[dict]:
    clean = items[:MAX_QUEUE_ITEMS]
    if not clean:
        db.execute("DELETE FROM meta WHERE key=?", (_queue_key(tid),))
    else:
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (_queue_key(tid), pack(clean)))
    return clean


def _clean_attachment_ids(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        aid = str(item or "").strip()
        if aid and aid not in seen:
            seen.add(aid)
            out.append(aid)
        if len(out) >= 12:
            break
    return out


def enqueue_message(
    db,
    tid: str,
    text: str,
    *,
    attachment_ids: list[str] | None = None,
    source: str = "",
    integration_mode: str = "",
    title: str = "",
    target_stage_idx: int | None = None,
    reason: str = "",
) -> list[dict]:
    t = one(db, "SELECT id, status FROM tasks WHERE id=?", (tid,))
    if t["status"] not in ("running", "queued", "waiting", "publishing", "remote"):
        raise Problem("仅运行中、排队中或等待中任务支持队列追加指令，已完成任务请直接追问", 409)
    from . import turn_grant
    if db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + str(tid or ""),)).fetchone():
        raise Problem("该免确认任务正受单轮授权保护，暂不支持中途插队或排队；请等待本轮完成后再发起新对话", 409)
    clean_atts = _clean_attachment_ids(attachment_ids)
    clean_text = str(text or "").strip()
    if not clean_text and clean_atts:
        clean_text = "结合附带文件与图片继续处理"
    if not clean_text or len(clean_text) > 12000:
        raise Problem("追加指令长度须在 1–12000 字之间")
    items = list_queue(db, tid)
    if len(items) >= MAX_QUEUE_ITEMS:
        raise Problem(f"单任务排队指令上限为 {MAX_QUEUE_ITEMS} 条")
    stamp = now()
    entry: dict[str, Any] = {"id": uid(), "text": clean_text, "created": stamp, "updated": stamp}
    if clean_atts:
        entry["attachment_ids"] = clean_atts
    clean_src = str(source or "").strip()[:32]
    if clean_src:
        entry["source"] = clean_src
    clean_imode = str(integration_mode or "").strip().lower()
    if clean_imode in VALID_INTEGRATION_MODES:
        entry["integration_mode"] = clean_imode
    if str(title or "").strip():
        entry["title"] = str(title).strip()[:80]
    if target_stage_idx is not None:
        entry["target_stage_idx"] = max(0, int(target_stage_idx))
    if str(reason or "").strip():
        entry["reason"] = str(reason).strip()[:240]
    items.append(entry)
    saved = _save_queue(db, tid, items)
    event(db, tid, "queue_add", clean_text[:300])
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (stamp, tid))
    return saved


def edit_queued_message(db, tid: str, msg_id: str, text: str) -> list[dict]:
    one(db, "SELECT id FROM tasks WHERE id=?", (tid,))
    clean_text = str(text or "").strip()
    if not clean_text or len(clean_text) > 12000:
        raise Problem("指令内容须在 1–12000 字之间")
    items = list_queue(db, tid)
    found = False
    stamp = now()
    for item in items:
        if item.get("id") == msg_id:
            item["text"] = clean_text
            item["updated"] = stamp
            found = True
            break
    if not found:
        raise Problem("该排队指令已被执行或移除", 404)
    saved = _save_queue(db, tid, items)
    merged = list_merged_items(db, tid)
    if merged:
        m_changed = False
        for mi in merged:
            if mi.get("queue_item_id") == msg_id:
                mi["body"] = clean_text[:4000]
                first_ln = next((ln.strip() for ln in clean_text.splitlines() if ln.strip()), "")
                if first_ln:
                    mi["title"] = first_ln[:80]
                m_changed = True
        if m_changed:
            _save_merged_items(db, tid, merged)
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (stamp, tid))
    return saved


def delete_queued_message(db, tid: str, msg_id: str) -> list[dict]:
    one(db, "SELECT id FROM tasks WHERE id=?", (tid,))
    items = list_queue(db, tid)
    next_items = [item for item in items if item.get("id") != msg_id]
    if len(next_items) == len(items):
        raise Problem("该排队指令已不存在", 404)
    saved = _save_queue(db, tid, next_items)
    merged = list_merged_items(db, tid)
    if merged:
        next_merged = [mi for mi in merged if mi.get("queue_item_id") != msg_id]
        if len(next_merged) != len(merged):
            _save_merged_items(db, tid, next_merged)
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (now(), tid))
    return saved


def remove_queued_message_only(db, tid: str, msg_id: str) -> tuple[dict, list[dict]]:
    """Pop one queued item by ID without deleting any linked `task_merged_items` record."""
    one(db, "SELECT id FROM tasks WHERE id=?", (tid,))
    items = list_queue(db, tid)
    target = next((item for item in items if item.get("id") == msg_id), None)
    if target is None:
        raise Problem("该排队指令已不存在", 404)
    next_items = [item for item in items if item.get("id") != msg_id]
    saved = _save_queue(db, tid, next_items)
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (now(), tid))
    return target, saved


def set_steer_feedback(
    db,
    tid: str,
    *,
    state: str,
    text: str = "",
    source: str = "",
    stage: int = 0,
    revision: int = 0,
) -> dict:
    clean_tid = str(tid or "").strip()
    st = str(state or "").strip().lower()
    if st not in ("restarting", "injected", "appended"):
        st = "restarting"
    preview = " ".join(str(text or "").strip().split())[:80]
    entry: dict[str, Any] = {
        "state": st,
        "text": preview,
        "source": str(source or "").strip()[:32],
        "stage": max(0, int(stage or 0)),
        "revision": max(0, int(revision or 0)),
        "at": now(),
    }
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (_steer_key(clean_tid), pack(entry)))
    return entry


def get_steer_feedback(db, tid: str) -> dict | None:
    clean_tid = str(tid or "").strip()
    if not clean_tid:
        return None
    row = db.execute("SELECT value FROM meta WHERE key=?", (_steer_key(clean_tid),)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        obj = json.loads(row["value"])
        if isinstance(obj, dict) and str(obj.get("state") or "") in ("restarting", "injected", "appended"):
            return obj
    except (ValueError, TypeError):
        pass
    return None


def list_steer_map(db) -> dict[str, dict]:
    """Batch-load all active steer feedback entries in a single query."""
    from .store import meta_prefix_rows

    out: dict[str, dict] = {}
    for row in meta_prefix_rows(db, STEER_META_PREFIX):
        key = str(row["key"] or "")
        tid = key[len(STEER_META_PREFIX):].strip()
        if not tid or not row["value"]:
            continue
        try:
            obj = json.loads(row["value"])
            if isinstance(obj, dict) and str(obj.get("state") or "") in ("restarting", "injected", "appended"):
                out[tid] = obj
        except (ValueError, TypeError):
            continue
    return out


def clear_steer_feedback(db, tid: str) -> None:
    clean_tid = str(tid or "").strip()
    if clean_tid:
        db.execute("DELETE FROM meta WHERE key=?", (_steer_key(clean_tid),))


def pop_all_queued(db, tid: str) -> list[dict]:
    items = list_queue(db, tid)
    if items:
        db.execute("DELETE FROM meta WHERE key=?", (_queue_key(tid),))
    return items


def pop_selected_queued(db, tid: str, predicate) -> tuple[list[dict], list[dict]]:
    """Pop only queued items matching `predicate(item)`, preserving the rest in order."""
    items = list_queue(db, tid)
    if not items:
        return [], []
    popped: list[dict] = []
    kept: list[dict] = []
    for it in items:
        if predicate(it):
            popped.append(it)
        else:
            kept.append(it)
    if popped:
        _save_queue(db, tid, kept)
    return popped, kept


# --- Subagent Interactive Q&A Cards ---


def _normalize_question_options(raw_opts: Any) -> list[dict]:
    options: list[dict] = []
    if isinstance(raw_opts, list):
        for idx, opt in enumerate(raw_opts[:6]):
            if isinstance(opt, str) and opt.strip():
                options.append({"label": opt.strip()[:120], "detail": "", "recommended": idx == 0})
            elif isinstance(opt, dict):
                lbl = str(opt.get("label") or opt.get("title") or "").strip()[:120]
                if lbl:
                    det = str(opt.get("detail") or opt.get("desc") or opt.get("description") or "").strip()[:160]
                    ent = {
                        "label": lbl,
                        "detail": det,
                        "recommended": bool(opt.get("recommended")),
                    }
                    oid = str(opt.get("option_id") or "").strip()[:48]
                    if oid:
                        ent["option_id"] = oid
                    options.append(ent)
    return options


def _normalize_question_obj(
    obj: Any,
    *,
    asked_by: str = "",
    stage: int = 0,
    fallback_context: str = "",
    fallback_bullets: list[str] | None = None,
    fallback_detail: str = "",
    source: str = "structured",
) -> dict | None:
    if not isinstance(obj, dict):
        return None
    raw_items = obj.get("questions") if isinstance(obj.get("questions"), list) else None
    questions_list: list[dict] = []
    if raw_items:
        for idx, item in enumerate(raw_items[:8]):
            if isinstance(item, str) and item.strip():
                questions_list.append({
                    "id": f"q{idx + 1}",
                    "question": item.strip()[:1500],
                    "context": "",
                    "options": [],
                    "allow_freeform": True,
                })
            elif isinstance(item, dict):
                qt = str(item.get("question") or item.get("prompt") or item.get("title") or "").strip()
                if not qt:
                    continue
                questions_list.append({
                    "id": str(item.get("id") or f"q{idx + 1}")[:40],
                    "question": qt[:1500],
                    "context": str(item.get("context") or item.get("summary") or "").strip()[:400],
                    "options": _normalize_question_options(item.get("options")),
                    "allow_freeform": bool(item.get("allow_freeform", True)),
                })
    if not questions_list:
        q_text = str(obj.get("question") or obj.get("prompt") or "").strip()
        if not q_text:
            return None
        questions_list.append({
            "id": "q1",
            "question": q_text[:1500],
            "context": str(obj.get("context") or obj.get("summary") or "").strip()[:400],
            "options": _normalize_question_options(obj.get("options")),
            "allow_freeform": bool(obj.get("allow_freeform", True)),
        })
    first_q = questions_list[0]
    context_txt = str(obj.get("context") or obj.get("summary") or first_q.get("context") or fallback_context or "").strip()[:400]
    raw_bullets = obj.get("bullets") if isinstance(obj.get("bullets"), list) else (fallback_bullets or [])
    bullets = [str(b or "").strip()[:140] for b in raw_bullets[:3] if str(b or "").strip()]
    detail_body = str(obj.get("detail_body") or fallback_detail or "").strip()[:12000]
    out: dict[str, Any] = {
        "id": uid(),
        "kind": str(obj.get("kind") or "question").strip()[:32],
        "question": first_q["question"],
        "context": context_txt,
        "bullets": bullets,
        "detail_body": detail_body,
        "options": first_q["options"],
        "questions": questions_list,
        "allow_freeform": bool(obj.get("allow_freeform", True)),
        "asked_by": str(asked_by or obj.get("asked_by") or "")[:60],
        "stage": int(stage or 0),
        "source": str(obj.get("source") or source or "structured")[:24],
        "created": now(),
    }
    for key in ("category", "risk", "cost"):
        val = str(obj.get(key) or "").strip().lower()[:24]
        if val:
            out[key] = val
    for b_key in ("domain", "url", "local_browser_name"):
        b_val = str(obj.get(b_key) or "").strip()[:500]
        if b_val:
            out[b_key] = b_val
    if "local_browser_ready" in obj:
        out["local_browser_ready"] = bool(obj.get("local_browser_ready"))
    if "reversible" in obj and isinstance(obj.get("reversible"), bool):
        out["reversible"] = obj["reversible"]
    from . import turn_distill
    out["triage"] = turn_distill.evaluate_question_preflight(out)
    return out


def detect_agent_question(output: str, *, asked_by: str = "", stage: int = 0) -> dict | None:
    from . import turn_distill
    txt = str(output or "").strip()
    if not txt:
        return None
    extracted = turn_distill.extract_question_block(txt)
    if extracted is not None:
        obj, b_start, b_end = extracted
        before = txt[:b_start].strip()
        after = turn_distill.strip_protocol_blocks(txt[b_end:]).strip()
        surrounding = "\n\n".join(part for part in (before, after) if part)
        fb_ctx = ""
        fb_bullets: list[str] = []
        fb_detail = ""
        if surrounding:
            dist = turn_distill.distill_turn_output(surrounding)
            fb_ctx = str(dist.get("headline") or "")
            fb_bullets = list(dist.get("bullets") or [])[:3]
            fb_detail = turn_distill.strip_protocol_blocks(surrounding)
        norm = _normalize_question_obj(
            obj,
            asked_by=asked_by,
            stage=stage,
            fallback_context=fb_ctx,
            fallback_bullets=fb_bullets,
            fallback_detail=fb_detail,
            source="structured",
        )
        if norm is not None:
            return norm
    if txt.startswith("{") and ("need_user_answer" in txt or '"question"' in txt):
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict) and (obj.get("need_user_answer") is True or obj.get("kind") == "question"):
                return _normalize_question_obj(obj, asked_by=asked_by, stage=stage, source="structured")
        except (ValueError, TypeError):
            pass
    nl_q = turn_distill.detect_natural_language_question(txt, asked_by=asked_by, stage=stage)
    if nl_q:
        return _normalize_question_obj(nl_q, asked_by=asked_by, stage=stage, source="heuristic")
    return None


def build_tool_questions(
    raw_questions: Any,
    *,
    asked_by: str = "",
    stage: int = 0,
    output: str = "",
    kind: str = "question",
) -> dict | None:
    """Normalize structured question items from tool requests (e.g. Codex requestUserInput) or review JSON."""
    if not isinstance(raw_questions, list) or not raw_questions:
        return None
    from . import turn_distill

    clean_out = turn_distill.strip_protocol_blocks(output).strip()
    fb_ctx = ""
    fb_bullets: list[str] = []
    if clean_out:
        dist = turn_distill.distill_turn_output(clean_out)
        fb_ctx = str(dist.get("headline") or "")
        fb_bullets = list(dist.get("bullets") or [])[:3]
    return _normalize_question_obj(
        {"kind": kind, "questions": raw_questions},
        asked_by=asked_by,
        stage=stage,
        fallback_context=fb_ctx,
        fallback_bullets=fb_bullets,
        fallback_detail=clean_out,
        source="structured",
    )


def build_review_block_question(
    output: str,
    *,
    asked_by: str = "",
    stage: int = 0,
    need_input: bool = False,
    raw_questions: Any = None,
) -> dict | None:
    """Model-agnostic extractor turning any blocked review output into an interactive approve/handle checklist."""
    if isinstance(raw_questions, list) and raw_questions:
        structured = build_tool_questions(
            raw_questions,
            asked_by=asked_by,
            stage=stage,
            output=output,
            kind="review_block",
        )
        if structured:
            return structured
    detected = detect_agent_question(output, asked_by=asked_by, stage=stage)
    if detected:
        detected["kind"] = "review_block"
        return detected
    from . import turn_distill

    extracted = turn_distill.extract_review_block_question(
        output,
        asked_by=asked_by,
        stage=stage,
        need_input=need_input,
    )
    if extracted:
        return _normalize_question_obj(
            extracted,
            asked_by=asked_by,
            stage=stage,
            source="heuristic",
        )
    return None


def set_pending_question(db, tid: str, question_obj: dict) -> dict:
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (_question_key(tid), pack(question_obj)),
    )
    return question_obj


def _decode_pending_question(value: str) -> dict | None:
    from . import turn_distill

    try:
        card = json.loads(value)
    except (ValueError, TypeError):
        return None
    if not isinstance(card, dict) or not card.get("question"):
        return None
    # Older versions persisted unparsed protocol JSON as one optionless question title.
    title = card["question"]
    if (
        card.get("kind", "question") != "question"
        or card.get("options")
        or not isinstance(title, str)
        or not re.match(r'^\s*\{\s*"(?:questions?|prompt)"\s*:', title)
    ):
        return card
    items = card.get("questions")
    if items and not (
        isinstance(items, list) and len(items) == 1 and isinstance(items[0], dict)
        and items[0].get("question") == title and not items[0].get("options")
    ):
        return card
    payload = turn_distill.parse_veeco_question_payload(title)
    recovered = _normalize_question_obj(payload, fallback_context=card.get("context", ""))
    if recovered:
        for key in ("question", "questions", "options", "context", "category", "risk", "cost", "triage"):
            if key in recovered:
                card[key] = recovered[key]
    return card


def get_pending_question(db, tid: str) -> dict | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_question_key(tid),)).fetchone()
    return _decode_pending_question(row["value"]) if row and row["value"] else None


_REVIEW_REASON_HINT_RE = re.compile(
    r"(?:未通过|不通过|验收|未满足|缺项|缺失项|待验收|待验证|返工|缺少参数|需用户|需要你处理)",
    re.I,
)


def get_effective_pending_question(db, tid: str, task_row: dict | None = None) -> dict | None:
    """Return stored pending_question, or lazily synthesize a review_block checklist for legacy blocked tasks."""
    q = get_pending_question(db, tid)
    if q:
        return q
    t = task_row
    if t is None:
        row = db.execute("SELECT id, status, stage, reason FROM tasks WHERE id=?", (tid,)).fetchone()
        t = dict(row) if row else None
    if not t or str(t.get("status") or "") != "blocked":
        return None
    # Skip if active browser takeover owns this blocked state
    if db.execute("SELECT 1 FROM meta WHERE key=?", ("takeover:" + tid,)).fetchone():
        return None
    reason = str(t.get("reason") or "").strip()
    if not reason:
        return None
    from . import answer_grant
    recovery = answer_grant.recovery_question(db,t)
    if recovery:
        return recovery
    has_review_reject = bool(_REVIEW_REASON_HINT_RE.search(reason))
    if not has_review_reject:
        last_reset = db.execute(
            "SELECT id FROM events WHERE task=? AND kind IN ('turn_user','resume','agent_answer','delivered') ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        min_id = int(last_reset["id"]) if last_reset else 0
        rej_row = db.execute(
            "SELECT 1 FROM events WHERE task=? AND kind='rejected' AND id>? LIMIT 1",
            (tid, min_id),
        ).fetchone()
        has_review_reject = bool(rej_row)
    if not has_review_reject:
        return None
    return build_review_block_question(
        reason,
        asked_by=str(t.get("reviewer") or t.get("agent") or ""),
        stage=int(t.get("stage") or 0),
        need_input=bool(re.search(r"缺少(?:参数|凭据|账号|配置)|需用户|请补充", reason)),
    )


def pending_questions_map(db) -> dict[str, dict]:
    """Batch-load all pending interactive Q&A cards in a single query."""
    from .store import meta_prefix_rows

    out: dict[str, dict] = {}
    for row in meta_prefix_rows(db, QUESTION_META_PREFIX):
        key = str(row["key"] or "")
        tid = key[len(QUESTION_META_PREFIX):].strip()
        if not tid or not row["value"]:
            continue
        card = _decode_pending_question(row["value"])
        if card:
            out[tid] = card
    return out


def _sync_work_track(db, tid: str) -> None:
    try:
        from . import work_tracks
        work_tracks.auto_sync_entity(db, "task", tid)
    except Exception:
        pass
    try:
        from . import secretary_graph
        secretary_graph.notify_task_graph_change(db, tid, reason="question_answer")
    except Exception:
        pass


_ACCEPT_CURRENT_RESULT_RE = re.compile(
    r"(?:保留当前结果|暂不继续修改|不用继续修改|无需继续修改|不需要继续修改|不再继续修改|不用再改|不用改了?|不再修改|不用继续|接受现状|直接交付当前结果|直接采纳当前结果|直接交付|直接结单|先按当前可测范围收口|按当前结果收口|暂不修改|先就这样)",
    re.I,
)
_NEGATED_REWORK_PREFIX_RE = re.compile(
    r"(?:不用|无需|不需要|不要|不再|别|不必|无须|免得)(?:再|去)?$",
    re.I,
)
_REWORK_INTENT_RE = re.compile(
    r"(?:继续修复|继续补齐|重新验收|重新运行|重新测试|返工|立即修复|现在补充|补充环境|补充条件|继续执行|按我下方补充|继续推进|按默认.*推进)",
    re.I,
)


def _is_accept_current_result_answer(text: str) -> bool:
    s = str(text or "").strip()
    if not s:
        return False
    for m in _REWORK_INTENT_RE.finditer(s):
        prefix = s[max(0, m.start() - 8):m.start()].strip()
        if not _NEGATED_REWORK_PREFIX_RE.search(prefix):
            return False
    return bool(_ACCEPT_CURRENT_RESULT_RE.search(s))


def answer_pending_question(
    db,
    tid: str,
    answer_text: str,
    *,
    option_index: int | None = None,
    option_id: str = "",
    revision: int | None = None,
    answers: list[dict] | None = None,
    dismissed: bool = False,
) -> dict:
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    if revision is not None and int(revision) != int(t["revision"]):
        raise Problem("任务状态已更新，请刷新后重试", 409)
    q = get_effective_pending_question(db, tid, task_row=t)
    if not q:
        raise Problem("当前任务没有待回答的提问卡片", 409)
    if q.get("kind") == "question" and db.execute(
        "SELECT 1 FROM meta WHERE key=?", ("turn_grant:"+tid,)).fetchone():
        raise Problem("这项操作需要核对本轮答复，请从原任务的提问卡提交。",409)
    q_items = q.get("questions") if isinstance(q.get("questions"), list) and q.get("questions") else [
        {"question": q["question"], "options": q.get("options") or []}
    ]
    chosen = str(answer_text or "").strip()
    formatted_pairs: list[tuple[str, str]] = []
    if dismissed:
        chosen = "跳过当前提问，请直接按默认推荐方案继续推进。"
    elif isinstance(answers, list) and answers:
        for idx, item in enumerate(answers[:8]):
            if not isinstance(item, dict):
                continue
            q_lbl = str(item.get("question") or (q_items[idx].get("question") if idx < len(q_items) else f"问题 {idx + 1}")).strip()
            a_val = str(item.get("answer") or "").strip()
            if item.get("skipped") and not a_val:
                continue
            if a_val:
                formatted_pairs.append((q_lbl[:300], a_val[:1200]))
        if formatted_pairs:
            chosen = "\n\n".join(f"{ql}\n{av}" for ql, av in formatted_pairs)
        elif not chosen:
            chosen = "跳过当前提问，请直接按默认推荐方案继续推进。"
    if not chosen and option_index is not None:
        opts = q.get("options") or []
        if 0 <= int(option_index) < len(opts):
            chosen = str(opts[int(option_index)].get("label") or "").strip()
    if not chosen or len(chosen) > 8000:
        raise Problem("请填写或选择有效答复（1–8000 字）")
    db.execute("DELETE FROM meta WHERE key=?", (_question_key(tid),))
    event(db, tid, "agent_answer", pack({
        "question": q["question"],
        "answer": chosen,
        **({"pairs": [{"question": ql, "answer": av} for ql, av in formatted_pairs]} if formatted_pairs else {}),
        **({"dismissed": True} if dismissed else {}),
    }))
    if str(q.get("kind") or "") == "browser_auth":
        from . import browser_auth
        opts = [o for o in (q.get("options") or []) if isinstance(o, dict)]
        sel_oid = str(option_id or "").strip()
        if not sel_oid and option_index is not None and 0 <= int(option_index) < len(opts):
            sel_oid = str(opts[int(option_index)].get("option_id") or "").strip()
        if not sel_oid and not dismissed and chosen:
            for o in opts:
                if str(o.get("label") or "").strip() == chosen:
                    sel_oid = str(o.get("option_id") or "").strip()
                    break
        q_dom = str(q.get("domain") or "").strip()
        q_url = str(q.get("url") or (f"https://{q_dom}" if q_dom else "")).strip()
        if not dismissed and sel_oid in ("opt_local_once", "opt_local_remember") and q_dom:
            mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
            if mode_row and str(mode_row[0] or "").strip() == "sandbox":
                raise Problem("受限沙盒任务不支持授权访问本机个人浏览器", 403)
            remember = sel_oid == "opt_local_remember"
            browser_auth.grant_task_local_browser(
                db,
                task_id=tid,
                line=str(t["line"] or "personal"),
                domains=[q_dom],
                remember_in_line=remember,
                granted_by="question_card",
            )
            event(
                db,
                tid,
                "browser_grant",
                f"已授权使用本机浏览器访问 {q_dom}" + ("（已在当前工作线记住）" if remember else "（仅限本任务）"),
            )
            mat_grant = (
                f"用户已授权本任务通过受控本机浏览器标签组桥接（`apliot-browser ext-*` / `veeco_local_browser_*`）访问 `{q_dom}`"
                + ("（并已在当前工作线记住该域名）" if remember else "（仅限本任务）")
                + "。请直接使用已登录会话继续完成后续操作。"
            )
            event(db, tid, "material", mat_grant)
            db.execute(
                "UPDATE tasks SET status='queued', lease='', reason='', wake=0, updated=? WHERE id=?",
                (now(), tid),
            )
            _sync_work_track(db, tid)
            return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        if not dismissed and sel_oid == "opt_builtin_login":
            browser_auth.revoke_task_grant(db, tid)
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (
                    "takeover:" + tid,
                    json.dumps(
                        {
                            "slot": "shared",
                            "blocked_url": q_url,
                            "blocked_at": now(),
                            "reason": f"请在 Veeco 右栏内置隔离浏览器登录 {q_dom or '目标网站'} 后点击完成接管继续",
                            "local_browser_domain": q_dom,
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            event(db, tid, "takeover", f"已切换至右栏内置隔离浏览器手动登录 {q_dom or q_url}")
            db.execute(
                "UPDATE tasks SET status='blocked', lease='', reason=?, wake=0, updated=? WHERE id=?",
                (f"等待在 Veeco 右栏内置隔离浏览器完成 {q_dom or '网站'} 登录", now(), tid),
            )
            _sync_work_track(db, tid)
            return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        if dismissed or sel_oid == "opt_skip":
            browser_auth.revoke_task_grant(db, tid)
            mat_skip = f"用户选择暂不授权使用本机日常浏览器访问 {q_dom or '该网站'}。请不要尝试连接个人浏览器，直接在不访问该登录态页面的前提下按当前已完成范围收口。"
            event(db, tid, "material", mat_skip)
            db.execute(
                "UPDATE tasks SET status='queued', lease='', reason='', wake=0, updated=? WHERE id=?",
                (now(), tid),
            )
            _sync_work_track(db, tid)
            return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        # Custom freeform note without structured option click: NEVER auto-grant personal browser (`P1-3`)
        db.execute("DELETE FROM meta WHERE key=?", (browser_auth.AUTH_REQ_PREFIX + tid,))
    if str(q.get("kind") or "") == "guard_block":
        rejected = dismissed or (option_index == 1) or bool(re.search(r"暂不放行|拒绝|取消|暂停", chosen))
        if rejected:
            event(db, tid, "guard_rejected", chosen[:500])
            db.execute(
                "UPDATE tasks SET status='blocked', lease='', reason=?, wake=0, updated=? WHERE id=?",
                (f"自动阻断未放行：{chosen[:200]}", now(), tid),
            )
            _sync_work_track(db, tid)
            return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        guard_key = f"guard_approved:{tid}:{int(q.get('stage') or 0)}"
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, '1')", (guard_key,))
        event(db, tid, "guard_approved", chosen[:500])
    q_kind = str(q.get("kind") or "")
    if q_kind != "guard_block" and not dismissed:
        answer_values = [av for _, av in formatted_pairs] if formatted_pairs else [chosen]
        if answer_values and all(_is_accept_current_result_answer(av) for av in answer_values):
            has_draft = q_kind == "review_block" or bool(
                db.execute(
                    "SELECT 1 FROM steps WHERE task=? AND trim(coalesce(output,''))!='' LIMIT 1",
                    (tid,),
                ).fetchone()
            )
            if has_draft:
                from . import store as _store
                return _store.finalize_preserved_draft(db, tid, accept_note=chosen)
    mat_body = chosen if formatted_pairs else (
        "用户跳过了当前提问，请直接按默认推荐方案继续推进。"
        if dismissed
        else f"用户针对提问「{q['question'][:120]}」答复：{chosen}"
    )
    event(db, tid, "material", mat_body)
    db.execute(
        "UPDATE tasks SET status='queued', lease='', reason='', wake=0, updated=? WHERE id=?",
        (now(), tid),
    )
    if not dismissed and q_kind != "guard_block":
        answer_for_esc = "\n".join(av for _, av in formatted_pairs) if formatted_pairs else chosen
        from . import store as _store
        _store._promote_supplement_and_escalate(db, tid, answer_for_esc, source="interject")
    _sync_work_track(db, tid)
    return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
