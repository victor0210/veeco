"""In-flight task message queue and interactive subagent Q&A cards for Veeco."""
from __future__ import annotations

import json
import re
from typing import Any

from .store import Problem, event, now, one, pack, uid

QUEUE_META_PREFIX = "task_queue:"
QUESTION_META_PREFIX = "task_question:"
MAX_QUEUE_ITEMS = 12


def _queue_key(tid: str) -> str:
    return QUEUE_META_PREFIX + str(tid or "")


def _question_key(tid: str) -> str:
    return QUESTION_META_PREFIX + str(tid or "")


def list_queue(db, tid: str) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_queue_key(tid),)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        items = json.loads(row["value"])
        if isinstance(items, list):
            return [x for x in items if isinstance(x, dict) and str(x.get("text") or "").strip()]
    except (ValueError, TypeError):
        pass
    return []


def list_queues_map(db) -> dict[str, list[dict]]:
    """Batch-load all non-empty task queues in a single query."""
    out: dict[str, list[dict]] = {}
    for row in db.execute("SELECT key, value FROM meta WHERE key LIKE ?", (QUEUE_META_PREFIX + "%",)).fetchall():
        key = str(row["key"] or "")
        tid = key[len(QUEUE_META_PREFIX):].strip()
        if not tid or not row["value"]:
            continue
        try:
            items = json.loads(row["value"])
            if isinstance(items, list):
                valid = [x for x in items if isinstance(x, dict) and str(x.get("text") or "").strip()]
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


def enqueue_message(db, tid: str, text: str) -> list[dict]:
    t = one(db, "SELECT id, status FROM tasks WHERE id=?", (tid,))
    if t["status"] not in ("running", "queued", "waiting", "publishing"):
        raise Problem("仅运行中、排队中或等待中任务支持队列追加指令，已完成任务请直接追问", 409)
    clean_text = str(text or "").strip()
    if not clean_text or len(clean_text) > 12000:
        raise Problem("追加指令长度须在 1–12000 字之间")
    items = list_queue(db, tid)
    if len(items) >= MAX_QUEUE_ITEMS:
        raise Problem(f"单任务排队指令上限为 {MAX_QUEUE_ITEMS} 条")
    stamp = now()
    items.append({"id": uid(), "text": clean_text, "created": stamp, "updated": stamp})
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
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (stamp, tid))
    return saved


def delete_queued_message(db, tid: str, msg_id: str) -> list[dict]:
    one(db, "SELECT id FROM tasks WHERE id=?", (tid,))
    items = list_queue(db, tid)
    next_items = [item for item in items if item.get("id") != msg_id]
    if len(next_items) == len(items):
        raise Problem("该排队指令已不存在", 404)
    saved = _save_queue(db, tid, next_items)
    db.execute("UPDATE tasks SET updated=? WHERE id=?", (now(), tid))
    return saved


def pop_all_queued(db, tid: str) -> list[dict]:
    items = list_queue(db, tid)
    if items:
        db.execute("DELETE FROM meta WHERE key=?", (_queue_key(tid),))
    return items


# --- Subagent Interactive Q&A Cards ---

_QUESTION_BLOCK_RE = re.compile(
    r"\[VEECO_QUESTION\]\s*(\{.*?\})\s*\[/VEECO_QUESTION\]",
    re.S | re.I,
)


def _normalize_question_obj(obj: Any, *, asked_by: str = "", stage: int = 0) -> dict | None:
    if not isinstance(obj, dict):
        return None
    q_text = str(obj.get("question") or obj.get("prompt") or "").strip()
    if not q_text:
        return None
    raw_opts = obj.get("options") or []
    options: list[dict] = []
    if isinstance(raw_opts, list):
        for idx, opt in enumerate(raw_opts[:6]):
            if isinstance(opt, str) and opt.strip():
                options.append({"label": opt.strip()[:120], "recommended": idx == 0})
            elif isinstance(opt, dict):
                lbl = str(opt.get("label") or opt.get("title") or "").strip()[:120]
                if lbl:
                    options.append({"label": lbl, "recommended": bool(opt.get("recommended"))})
    return {
        "id": uid(),
        "kind": str(obj.get("kind") or "question").strip()[:32],
        "question": q_text[:1500],
        "options": options,
        "allow_freeform": bool(obj.get("allow_freeform", True)),
        "asked_by": str(asked_by or obj.get("asked_by") or "")[:60],
        "stage": int(stage or 0),
        "created": now(),
    }


def detect_agent_question(output: str, *, asked_by: str = "", stage: int = 0) -> dict | None:
    txt = str(output or "").strip()
    if not txt:
        return None
    m = _QUESTION_BLOCK_RE.search(txt)
    if m:
        try:
            return _normalize_question_obj(json.loads(m.group(1)), asked_by=asked_by, stage=stage)
        except (ValueError, TypeError):
            pass
    if txt.startswith("{") and ("need_user_answer" in txt or '"question"' in txt):
        try:
            obj = json.loads(txt)
            if isinstance(obj, dict) and (obj.get("need_user_answer") is True or obj.get("kind") == "question"):
                return _normalize_question_obj(obj, asked_by=asked_by, stage=stage)
        except (ValueError, TypeError):
            pass
    return None


def set_pending_question(db, tid: str, question_obj: dict) -> dict:
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (_question_key(tid), pack(question_obj)),
    )
    return question_obj


def get_pending_question(db, tid: str) -> dict | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_question_key(tid),)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        parsed = json.loads(row["value"])
        return parsed if isinstance(parsed, dict) and parsed.get("question") else None
    except (ValueError, TypeError):
        return None


def pending_questions_map(db) -> dict[str, dict]:
    """Batch-load all pending interactive Q&A cards in a single query."""
    out: dict[str, dict] = {}
    for row in db.execute("SELECT key, value FROM meta WHERE key LIKE ?", (QUESTION_META_PREFIX + "%",)).fetchall():
        key = str(row["key"] or "")
        tid = key[len(QUESTION_META_PREFIX):].strip()
        if not tid or not row["value"]:
            continue
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict) and parsed.get("question"):
                out[tid] = parsed
        except (ValueError, TypeError):
            continue
    return out


def answer_pending_question(
    db,
    tid: str,
    answer_text: str,
    *,
    option_index: int | None = None,
    revision: int | None = None,
) -> dict:
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    if revision is not None and int(revision) != int(t["revision"]):
        raise Problem("任务状态已更新，请刷新后重试", 409)
    q = get_pending_question(db, tid)
    if not q:
        raise Problem("当前任务没有待回答的提问卡片", 409)
    chosen = str(answer_text or "").strip()
    if not chosen and option_index is not None:
        opts = q.get("options") or []
        if 0 <= int(option_index) < len(opts):
            chosen = str(opts[int(option_index)].get("label") or "").strip()
    if not chosen or len(chosen) > 8000:
        raise Problem("请填写或选择有效答复（1–8000 字）")
    db.execute("DELETE FROM meta WHERE key=?", (_question_key(tid),))
    event(db, tid, "agent_answer", pack({"question": q["question"], "answer": chosen}))
    if str(q.get("kind") or "") == "guard_block":
        rejected = (option_index == 1) or bool(re.search(r"暂不放行|拒绝|取消|暂停", chosen))
        if rejected:
            event(db, tid, "guard_rejected", chosen[:500])
            db.execute(
                "UPDATE tasks SET status='blocked', lease='', reason=?, wake=0, updated=? WHERE id=?",
                (f"自动阻断未放行：{chosen[:200]}", now(), tid),
            )
            return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        guard_key = f"guard_approved:{tid}:{int(q.get('stage') or 0)}"
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, '1')", (guard_key,))
        event(db, tid, "guard_approved", chosen[:500])
    event(db, tid, "material", f"用户针对提问「{q['question'][:120]}」答复：{chosen}")
    db.execute(
        "UPDATE tasks SET status='queued', lease='', reason='', wake=0, updated=? WHERE id=?",
        (now(), tid),
    )
    return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
