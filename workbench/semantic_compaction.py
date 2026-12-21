"""Structured semantic compaction & background pre-generation for Veeco (v0.7.0).

Design goals:
- Preserve 5 mandatory sections across long task/thread sessions without losing constraints:
  1. 原始目标与交付契约（原文保留）
  2. 用户纠偏与硬约束（原话保留）
  3. 关键决策与已核验结论
  4. 已改动文件与产物
  5. 下一步行动与未决报错
- Pre-generate compact summaries asynchronously once context usage hits >= 70%
  (stored in SQLite meta `task_precompact:<tid>:<lane>`), keeping zero LLM calls inside SQLite tx.
- Store chat thread compact watermarks in SQLite meta `thread_compact:<tid>` (`{upto_rowid, summary, updated}`)
  so `agent_messages` row adjacency used by `intent_memory.record()` stays 100% intact.
"""
from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from .store import now, pack

PRECOMPACT_META_PREFIX = "task_precompact:"
THREAD_COMPACT_META_PREFIX = "thread_compact:"
PRECOMPACT_TRIGGER_RATIO = 0.70

_FILE_PATH_RE = re.compile(r"(?:[a-zA-Z0-9_.-]+/)+[a-zA-Z0-9_.-]+\.[a-zA-Z0-9]{1,8}")
_ERROR_LINE_RE = re.compile(r"(?:error|exception|traceback|failed|失败|报错|超时|timeout|409|429|500|assertionerror)", re.I)

_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_KEYS: set[str] = set()


def _precompact_key(tid: str, lane: str = "exec") -> str:
    return f"{PRECOMPACT_META_PREFIX}{str(tid or '').strip()}:{str(lane or 'exec').strip()}"


def thread_compact_key(thread_id: str) -> str:
    return f"{THREAD_COMPACT_META_PREFIX}{str(thread_id or '').strip()}"


def build_deterministic_summary(
    *,
    goal_text: str = "",
    messages: list[dict[str, Any]] | None = None,
    corrections: list[str] | None = None,
    artifacts: list[str] | None = None,
    max_chars: int = 3200,
) -> str:
    """Build a deterministic 5-section semantic compaction summary (zero external calls)."""
    msgs = [m for m in (messages or []) if isinstance(m, dict)]
    raw_goal = str(goal_text or "").strip()
    if not raw_goal:
        for m in msgs:
            if str(m.get("role") or "").lower() == "user" and str(m.get("content") or "").strip():
                raw_goal = str(m["content"]).strip()
                break
    goal_block = raw_goal[:900] if raw_goal else "（未提取到原始目标）"

    corr_list: list[str] = []
    seen_corr: set[str] = set()
    for c in (corrections or []):
        s = " ".join(str(c or "").split())[:220]
        if s and s not in seen_corr:
            seen_corr.add(s)
            corr_list.append(s)
    # Also capture short user follow-up turns verbatim (skip very first goal turn).
    user_seen = 0
    for m in msgs:
        if str(m.get("role") or "").lower() != "user":
            continue
        user_seen += 1
        if user_seen == 1:
            continue
        txt = " ".join(str(m.get("content") or "").split())[:220]
        if txt and txt not in seen_corr:
            seen_corr.add(txt)
            corr_list.append(txt)
    corr_list = corr_list[-6:]

    decisions: list[str] = []
    touched_files: list[str] = []
    seen_files: set[str] = set()
    errors: list[str] = []
    seen_err: set[str] = set()

    for a in (artifacts or []):
        sa = str(a or "").strip()
        if sa and sa not in seen_files:
            seen_files.add(sa)
            touched_files.append(sa)

    for m in msgs[-18:]:
        role = str(m.get("role") or "").lower()
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        for fp in _FILE_PATH_RE.findall(content):
            if fp not in seen_files and len(touched_files) < 18:
                seen_files.add(fp)
                touched_files.append(fp)
        if role == "assistant":
            first_line = " ".join(content.splitlines()[0].split())[:180]
            if first_line and len(decisions) < 6:
                decisions.append(first_line)
        for ln in content.splitlines():
            clean_ln = ln.strip()
            if clean_ln and _ERROR_LINE_RE.search(clean_ln) and clean_ln[:180] not in seen_err:
                seen_err.add(clean_ln[:180])
                errors.append(clean_ln[:180])
                if len(errors) >= 5:
                    break

    next_step = "基于上述目标、约束与已改动文件继续完成剩余验证与收口。"
    if errors:
        next_step = f"优先排查最近未决错误：{errors[-1][:140]}；修复后补齐验证。"

    sections = [
        "## 1. 原始目标与交付契约（原文保留）",
        goal_block,
        "",
        "## 2. 用户纠偏与硬约束（原话保留）",
        ("\n".join(f"- {c}" for c in corr_list) if corr_list else "- （暂无额外纠偏指令）"),
        "",
        "## 3. 关键决策与已核验结论",
        ("\n".join(f"- {d}" for d in decisions) if decisions else "- （暂无已记录阶段结论）"),
        "",
        "## 4. 已改动文件与产物",
        ("\n".join(f"- `{f}`" for f in touched_files) if touched_files else "- （暂未检测到文件路径或产物）"),
        "",
        "## 5. 下一步行动与未决报错",
        f"- 下一步：{next_step}",
    ]
    if errors:
        sections.extend(f"- 未决异常：{e}" for e in errors[-4:])
    out = "\n".join(sections)
    return out[:max_chars]


def save_precompact(db, tid: str, lane: str, summary: str, *, msg_count: int = 0) -> None:
    clean_tid = str(tid or "").strip()
    clean_sum = str(summary or "").strip()
    if not clean_tid or not clean_sum:
        return
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (
            _precompact_key(clean_tid, lane),
            pack({"summary": clean_sum[:4000], "msg_count": int(msg_count or 0), "updated": now()}),
        ),
    )


def get_precompact(db, tid: str, lane: str = "exec") -> dict[str, Any] | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_precompact_key(tid, lane),)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        obj = json.loads(row["value"])
        if isinstance(obj, dict) and str(obj.get("summary") or "").strip():
            return obj
    except (ValueError, TypeError):
        pass
    return None


def consume_precompact(db, tid: str, lane: str = "exec") -> str:
    obj = get_precompact(db, tid, lane)
    if not obj:
        return ""
    db.execute("DELETE FROM meta WHERE key=?", (_precompact_key(tid, lane),))
    return str(obj.get("summary") or "").strip()


def schedule_precompact_async(
    store,
    tid: str,
    lane: str,
    *,
    goal_text: str = "",
    messages: list[dict[str, Any]] | None = None,
    corrections: list[str] | None = None,
    artifacts: list[str] | None = None,
    context_ratio: float = 0.0,
) -> bool:
    """Pre-generate a 5-section semantic compaction summary in a daemon thread when ratio >= 0.70."""
    clean_tid = str(tid or "").strip()
    clean_lane = str(lane or "exec").strip()
    if not clean_tid or float(context_ratio or 0.0) < PRECOMPACT_TRIGGER_RATIO:
        return False
    if store is None or not messages:
        return False
    ikey = f"{clean_tid}:{clean_lane}"
    with _INFLIGHT_LOCK:
        if ikey in _INFLIGHT_KEYS:
            return False
        _INFLIGHT_KEYS.add(ikey)

    msg_snapshot = [dict(m) for m in messages if isinstance(m, dict)]
    corr_snapshot = list(corrections or [])
    art_snapshot = list(artifacts or [])

    def _run() -> None:
        try:
            summary = build_deterministic_summary(
                goal_text=goal_text,
                messages=msg_snapshot,
                corrections=corr_snapshot,
                artifacts=art_snapshot,
            )
            with store.tx() as db:
                save_precompact(db, clean_tid, clean_lane, summary, msg_count=len(msg_snapshot))
        except Exception:
            pass
        finally:
            with _INFLIGHT_LOCK:
                _INFLIGHT_KEYS.discard(ikey)

    threading.Thread(target=_run, daemon=True, name=f"veeco-precompact-{clean_tid[:8]}").start()
    return True


def save_thread_compact_watermark(db, thread_id: str, upto_rowid: int, summary: str) -> dict[str, Any]:
    """Persist chat thread compaction watermark in meta without polluting agent_messages adjacency."""
    clean_tid = str(thread_id or "").strip()
    payload = {
        "upto_rowid": max(0, int(upto_rowid or 0)),
        "summary": str(summary or "").strip()[:4000],
        "updated": now(),
    }
    if clean_tid:
        db.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
            (thread_compact_key(clean_tid), pack(payload)),
        )
    return payload


def load_thread_compact_watermark(db, thread_id: str) -> dict[str, Any] | None:
    clean_tid = str(thread_id or "").strip()
    if not clean_tid:
        return None
    row = db.execute("SELECT value FROM meta WHERE key=?", (thread_compact_key(clean_tid),)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        obj = json.loads(row["value"])
        if isinstance(obj, dict) and str(obj.get("summary") or "").strip():
            return {
                "upto_rowid": max(0, int(obj.get("upto_rowid") or 0)),
                "summary": str(obj.get("summary") or "").strip(),
                "updated": int(obj.get("updated") or 0),
            }
    except (ValueError, TypeError):
        pass
    return None
