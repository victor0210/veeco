"""Dynamic follow-up prompt placeholder generator for completed tasks.

Hybrid strategy:
1. Instant zero-token local heuristic extracted from the latest turn output.
2. Async lightweight LLM upgrade using the active configured API provider,
   cached in SQLite `meta` under `followup_hint:<tid>` keyed by turn fingerprint.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

META_PREFIX = "followup_hint:"
_LOCK = threading.Lock()
_INFLIGHT: dict[tuple[str, str], threading.Event] = {}
_ATTEMPTED: dict[tuple[str, str], float] = {}
_FAIL_COOLDOWN_SEC = 600.0
_MAX_ATTEMPTED = 500

_TRIVIAL_HINTS = {
    "好的", "好", "明白", "收到", "无", "暂无", "没有", "继续", "行", "可以",
    "ok", "okay", "yes", "no", "none", "n/a", "sure", "continue",
}

_SYSTEM_PROMPT = (
    "你是工作台输入框的下一步问题引导助手。"
    "根据任务标题、上一轮用户指令与助手最终回复，预测用户最可能直接发送的 1 句追问或下一步指令。\n"
    "严格规则：\n"
    "1. 直接输出可填入输入框的一句话，禁止引号、编号、项目符号、标签前缀或解释。\n"
    "2. 语言与上一轮回复一致（中文回复输出中文，英文回复输出英文）。\n"
    "3. 长度控制在 8 到 32 个汉字（英文 5 到 12 词），紧扣上文具体结论、改动或待办，可直接执行。\n"
    "4. 语气自然顺口，像真人在对话框里随手打的话；禁止机械模板（如「帮我把……的细节再优化一下」）或残留「看下来」「刚才」「如果觉得」等口头语片段。\n"
    "5. 只输出这一句话，不要换行。"
)


def meta_key(tid: str) -> str:
    return f"{META_PREFIX}{str(tid or '').strip()}"


def reset_runtime_state() -> None:
    """Clear in-memory inflight/cooldown state (used by tests)."""
    with _LOCK:
        _INFLIGHT.clear()
        _ATTEMPTED.clear()


def _prune_attempted_locked(ts_now: float) -> None:
    if len(_ATTEMPTED) <= _MAX_ATTEMPTED:
        return
    expired = [k for k, v in _ATTEMPTED.items() if ts_now - v > _FAIL_COOLDOWN_SEC]
    for k in expired:
        _ATTEMPTED.pop(k, None)
    if len(_ATTEMPTED) > _MAX_ATTEMPTED:
        oldest = sorted(_ATTEMPTED.items(), key=lambda kv: kv[1])[: len(_ATTEMPTED) - _MAX_ATTEMPTED // 2]
        for k, _ in oldest:
            _ATTEMPTED.pop(k, None)


def _is_cjk_dominant(text: str) -> bool:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    if cjk >= 6:
        return True
    if cjk == 0 and latin >= 20:
        return False
    return cjk * 3 >= latin


def sanitize_hint_text(raw: str) -> str:
    """Normalize a candidate follow-up hint into a clean single-line composer prompt."""
    txt = str(raw or "").strip()
    if not txt:
        return ""
    # Strip markdown code blocks if model wrapped output.
    txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", txt)
    txt = re.sub(r"\s*```$", "", txt)
    # Keep first meaningful line.
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    if not lines:
        return ""
    line = lines[0]
    def _strip_quotes(s: str) -> str:
        out = s.strip()
        changed = True
        while changed and len(out) >= 2:
            changed = False
            for left, right in (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’"), ("「", "」"), ("『", "』"), ("《", "》")):
                if len(out) >= 2 and out.startswith(left) and out.endswith(right):
                    out = out[1:-1].strip()
                    changed = True
        return out

    line = _strip_quotes(line)
    # Strip common lead-in prefixes.
    line = re.sub(
        r"^(?:[-*•·]\s*|\d+[.、)\]]\s*|(?:建议追问|追问建议|下一步建议|下一步|问题引导|引导问题|推荐追问|追问|建议|Next\s*step|Follow[- ]?up|Suggested(?:\s+prompt)?)\s*[：:]\s*)+",
        "",
        line,
        flags=re.IGNORECASE,
    ).strip()
    # Strip markdown emphasis / inline code.
    line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
    line = re.sub(r"(?:\*\*|__|~~|`+)", "", line).strip()
    line = _strip_quotes(line)
    # Strip echoed Tab suffix if present.
    line = re.sub(r"\s*[（(]\s*(?:按\s*)?Tab\s*(?:填入|填充|补全|to fill)?\s*[)）]\s*$", "", line, flags=re.IGNORECASE).strip()
    line = re.sub(r"\s+", " ", line).strip()
    if not line:
        return ""
    lower = line.lower().rstrip("。.!！?？")
    if lower in _TRIVIAL_HINTS:
        return ""
    if re.match(r"^(?:以下|这里|好的[，,。]|当然[，,。]|根据上文)", line):
        return ""
    is_cjk = _is_cjk_dominant(line)
    max_len = 44 if is_cjk else 88
    if len(line) > max_len:
        cut = line[:max_len]
        for sep in ("。", "？", "?", "；", ";", "，", ","):
            idx = cut.rfind(sep)
            if idx >= (12 if is_cjk else 24):
                cut = cut[:idx]
                break
        else:
            if not is_cjk and " " in cut:
                cut = cut.rsplit(" ", 1)[0]
        line = cut.rstrip("，,；;：:、 ")
    min_len = 4 if is_cjk else 8
    if len(line) < min_len:
        return ""
    return line


def _normalize_offer_to_user_prompt(clause: str) -> str:
    s = str(clause or "").strip().strip("？?。！!，,：: ")
    if not s:
        return ""
    # Strip trailing polite particles ("吗", "呢", "吧", "的话", "直接说").
    s = re.sub(r"(?:吗|呢|吧|的话|直接说(?:就行)?|告诉我)$", "", s).strip("，,。？? ")
    if not s:
        return ""
    # Swap perspective: "帮你..." -> "帮我...", "为你..." -> "帮我...", "给你..." -> "给我..."
    s = re.sub(r"^(?:先|再|顺手|顺便|继续)?(?:帮你|为你|替你)", lambda m: m.group(0)[:-2] + "帮我", s)
    s = re.sub(r"^给你", "给我", s)
    s = re.sub(r"^我(?:可以|来|先|再)?", "", s).strip()
    if not s:
        return ""
    if not re.match(r"^(?:帮我|给我|请|继续|直接|把|按|针对|基于|检查|修复|补|提交|运行|验证)", s):
        s = "帮我" + s
    return sanitize_hint_text(s)


_TOPIC_LEADIN_RE = re.compile(
    r"^(?:刚才|刚刚|现在|上面|上述|以上|这里|这边|目前来看|从结果看|目前|当前|整体|总体|"
    r"如果你觉得|如果觉得|如果|要是|若|觉得|感觉|你看|看下来|测下来|跑下来|试下来|用下来|"
    r"检查下来|排查下来|对比下来|综合来看|对于|关于|针对|把|将|对|这几处|这些|这个|这块)\s*"
)


def _clean_topic_phrase(raw: str) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"(?:\*\*|__|~~|`+)", "", s).strip("，,。；;：:、 ")
    prev = None
    while s and s != prev:
        prev = s
        s = _TOPIC_LEADIN_RE.sub("", s).strip("的、，, ")
    s = re.sub(r"(?:方面|部分|这块|这边|这几个|这些|这处|的)+$", "", s).strip("、，, ")
    s = re.sub(r"或者|或", "和", s)
    s = re.sub(r"\s+", " ", s).strip()
    if not (2 <= len(s) <= 20):
        return ""
    if re.search(r"(?:看下来|跑下来|测下来|有没有|是否|直接说|需要调整|哪[块个些处里])", s):
        return ""
    return s


def build_heuristic_hint(ctx: dict) -> str:
    """Derive a fast, zero-token follow-up prompt directly from the latest assistant output."""
    assistant = str((ctx or {}).get("last_assistant") or "").strip()
    if len(assistant) < 8:
        return ""
    has_changes = bool((ctx or {}).get("has_changes"))
    has_artifacts = bool((ctx or {}).get("has_artifacts"))
    is_cjk = _is_cjk_dominant(assistant)

    tail = assistant[-700:]
    # Strip code fences when scanning prose cues.
    tail_prose = re.sub(r"```[\s\S]*?```", " ", tail)
    full_prose = re.sub(r"```[\s\S]*?```", " ", assistant[-2600:])

    if is_cjk:
        # 1. Explicit offer/question from assistant at the end of the reply.
        offer_patterns = (
            r"(?:是否需要我|要不要我|需要我|可以帮你|可以继续帮你|如果你想让我|如果你需要我)([^？?\n。！!]{4,36})",
            r"(?:接下来可以|下一步可以|建议接下来)([^？?\n。！!]{4,36})",
        )
        for pat in offer_patterns:
            matches = list(re.finditer(pat, tail_prose))
            if matches:
                cand = _normalize_offer_to_user_prompt(matches[-1].group(1))
                if cand:
                    return cand

        # 2. Explicit "下一步 / 后续建议" bullet item.
        next_sec = re.search(
            r"(?:下一步|后续建议|建议后续|可选下一步|待办事项)[^\n]*\n+\s*(?:[-*•]|\d+[.、)])\s*([^\n]{6,48})",
            full_prose,
        )
        if next_sec:
            cand = sanitize_hint_text(next_sec.group(1))
            if cand:
                if not re.match(r"^(?:帮我|请|继续|直接|把|按|检查|修复|补|提交|运行|验证)", cand):
                    cand = sanitize_hint_text("按建议" + cand)
                if cand:
                    return cand

        # 3. Closing review/adjustment invitation ("刚才看下来...有哪块需要调整...").
        adj_m = re.search(
            r"([^，,。\n]{2,28}?)(?:有哪[块个些处]?需要调整|哪里需要调整|哪里要调|哪块看着别扭)",
            tail_prose,
        )
        if adj_m:
            topic = _clean_topic_phrase(adj_m.group(1))
            if topic:
                has_multi_or_detail = bool(
                    re.search(r"[、和与]", topic)
                    or re.search(r"(?:细节|排版|样式|体验|逻辑|结构|布局|交互)$", topic)
                )
                tpl = f"继续优化一下{topic}" if has_multi_or_detail else f"继续优化一下{topic}的细节"
                cand = sanitize_hint_text(tpl)
                if cand:
                    return cand
            return "帮我再过一遍上面的细节，顺手优化不顺眼的地方"

        # 4. Semantic cues from reply content.
        has_real_error = bool(
            re.search(r"(?:报错|失败|异常|Traceback|AssertionError|未通过|FAIL)", full_prose)
            and not re.search(r"(?:0\s*失败|全部通过|均通过|无报错|零报错)", full_prose)
        )
        if has_real_error:
            return "定位上述报错原因并直接修复，修完重跑验证"

        is_readonly = bool(re.search(r"(?:未修改任何文件|只读|未改动|尚未修改)", full_prose))
        has_uncommitted = bool(re.search(r"(?:未提交改动|未提交|git diff|工作区有改动)", full_prose, re.IGNORECASE))
        if is_readonly and has_uncommitted:
            return "帮我检查当前未提交改动，确认无误后整理提交"
        if is_readonly:
            return "按上面的结论直接动手修改并跑通验证"

        if has_changes:
            return "帮我复核本次代码改动并补跑相关回归测试"

        if re.search(r"(?:推荐方案|方案\s*[12AB一二]|建议采用|架构设计|改造方案|排查结论)", full_prose):
            return "按你推荐的方案直接实现并完成验证"

        if has_artifacts or re.search(r"(?:已生成|产出物|原型|报告|总结|清单)", full_prose):
            return "基于这份结果细化关键细节并补充遗漏项"

        if re.search(r"(?:原因|根因|定位到|问题在于|排查)", full_prose):
            return "按这个根因直接修复并补充防回归测试"

        return "基于上面的结果继续推进下一步，先给具体改动方案"

    # English heuristics.
    for pat in (
        r"(?:Would you like me to|Want me to|Should I|Shall I)\s+([^?.\n]{6,64})",
        r"(?:Next step|Recommended next step)\s*:\s*([^.\n]{6,64})",
    ):
        matches = list(re.finditer(pat, tail_prose, flags=re.IGNORECASE))
        if matches:
            act = matches[-1].group(1).strip().rstrip("?.!")
            cand = sanitize_hint_text(f"Please {act}")
            if cand:
                return cand
    if has_changes:
        return "Review these changes and run the relevant tests"
    if re.search(r"\b(?:error|failed|exception|traceback|bug)\b", full_prose, re.IGNORECASE):
        return "Fix the root cause above and re-run verification"
    return "Proceed with the recommended next step and verify"


def _extract_turn_context(
    db,
    tid: str,
    *,
    task_row: dict | None = None,
    turns: list[dict] | None = None,
    delivery: dict | None = None,
    turn_changes: list[dict] | None = None,
    artifacts: list[dict] | None = None,
) -> dict | None:
    clean_tid = str(tid or "").strip()
    if not clean_tid:
        return None
    t_row = task_row
    if not isinstance(t_row, dict):
        fetched = db.execute(
            "SELECT t.*, c.title, c.body, c.flow, c.agent FROM tasks t JOIN candidates c ON t.id=c.id WHERE t.id=?",
            (clean_tid,),
        ).fetchone()
        t_row = dict(fetched) if fetched else None
    if not t_row or str(t_row.get("status") or "") != "done":
        return None

    turn_list = turns
    if turn_list is None:
        from .store import task_turns
        turn_list = task_turns(db, clean_tid, task_row=t_row, candidate_row=t_row)

    last_user = ""
    last_assistant = ""
    for item in turn_list or []:
        role = str((item or {}).get("role") or "")
        if role == "user":
            txt = str((item or {}).get("prompt") or (item or {}).get("body") or "").strip()
            if txt:
                last_user = txt
        elif role == "assistant":
            txt = str((item or {}).get("body") or "").strip()
            if txt:
                last_assistant = txt

    if not last_user:
        last_user = str(t_row.get("body") or t_row.get("title") or "").strip()
    if not last_assistant:
        deliv = delivery
        if deliv is None:
            d_row = db.execute("SELECT body FROM deliveries WHERE task=?", (clean_tid,)).fetchone()
            deliv = dict(d_row) if d_row else None
        if isinstance(deliv, dict):
            last_assistant = str(deliv.get("body") or "").strip()
    if not last_assistant:
        st_row = db.execute(
            "SELECT output FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1",
            (clean_tid,),
        ).fetchone()
        if st_row:
            last_assistant = str(st_row["output"] or "").strip()

    if not last_assistant:
        return None

    turn_count = len(turn_list or [])
    fp_src = f"{turn_count}\n{last_user[-600:]}\n{last_assistant[-2000:]}"
    fp = hashlib.sha256(fp_src.encode("utf-8", "replace")).hexdigest()[:16]

    has_changes = False
    if isinstance(turn_changes, list):
        has_changes = any(
            isinstance(tc, dict) and bool(tc.get("files") or tc.get("file_count") or tc.get("changed_files"))
            for tc in turn_changes
        )
    has_artifacts = bool(artifacts)

    return {
        "tid": clean_tid,
        "title": str(t_row.get("current_title") or t_row.get("title") or "").strip(),
        "last_user": last_user,
        "last_assistant": last_assistant,
        "turn_count": turn_count,
        "fp": fp,
        "has_changes": has_changes,
        "has_artifacts": has_artifacts,
    }


def _read_cached_hint(db, tid: str) -> dict | None:
    row = db.execute("SELECT value FROM meta WHERE key=?", (meta_key(tid),)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        obj = json.loads(row["value"])
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    text = sanitize_hint_text(obj.get("text") or "")
    fp = str(obj.get("fp") or "").strip()
    source = str(obj.get("source") or "heuristic").strip().lower()
    if not text or not fp:
        return None
    return {"text": text, "fp": fp, "source": "llm" if source == "llm" else "heuristic"}


def _save_cached_hint(db, tid: str, *, fp: str, text: str, source: str) -> None:
    payload = json.dumps(
        {"fp": fp, "text": text, "source": source, "updated": int(time.time())},
        ensure_ascii=False,
    )
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (meta_key(tid), payload))


def _resolve_hint_caller(db, store_root: Path | str | None, *, chat_fn=None) -> dict | None:
    if chat_fn is not None:
        return {"model": "hint-mock", "chat_fn": chat_fn}
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return None
    from . import providers

    active_prov = providers.resolve_background_provider(db, store_root)
    if active_prov and active_prov.get("key_configured") and active_prov.get("manually_configured", True):
        model = str(active_prov.get("model") or "").strip()
        return {
            "model": model,
            "chat_fn": lambda payload, timeout=8: providers.call_provider_chat(active_prov, payload, timeout=timeout),
        }
    return None


def _is_llm_eligible(db, store_root: Path | str | None, tid: str, fp: str, *, chat_fn=None) -> bool:
    if _resolve_hint_caller(db, store_root, chat_fn=chat_fn) is None:
        return False
    key = (tid, fp)
    ts_now = time.monotonic()
    with _LOCK:
        if key in _INFLIGHT:
            return True
        prev_fail = _ATTEMPTED.get(key)
        if prev_fail is not None and (ts_now - prev_fail) < _FAIL_COOLDOWN_SEC:
            return False
    return True


def get_task_followup_hint(
    db,
    store_root: Path | str | None,
    tid: str,
    *,
    task_row: dict | None = None,
    turns: list[dict] | None = None,
    delivery: dict | None = None,
    turn_changes: list[dict] | None = None,
    artifacts: list[dict] | None = None,
    chat_fn=None,
) -> dict | None:
    """Fast, pure-DB read of the current follow-up hint (cached LLM or instant heuristic)."""
    ctx = _extract_turn_context(
        db,
        tid,
        task_row=task_row,
        turns=turns,
        delivery=delivery,
        turn_changes=turn_changes,
        artifacts=artifacts,
    )
    if not ctx:
        return None
    fp = ctx["fp"]
    cached = _read_cached_hint(db, ctx["tid"])
    if cached and cached["fp"] == fp and cached["source"] == "llm":
        return {"text": cached["text"], "source": "llm", "fp": fp, "pending": False}

    heuristic = build_heuristic_hint(ctx)
    if not heuristic:
        return None
    pending = _is_llm_eligible(db, store_root, ctx["tid"], fp, chat_fn=chat_fn)
    return {"text": heuristic, "source": "heuristic", "fp": fp, "pending": pending}


def _build_llm_messages(ctx: dict) -> list[dict]:
    title = str(ctx.get("title") or "")[:120]
    user_txt = str(ctx.get("last_user") or "").strip()[:500]
    asst = str(ctx.get("last_assistant") or "").strip()
    if len(asst) > 1800:
        asst_excerpt = asst[:600].rstrip() + "\n...\n" + asst[-1150:].lstrip()
    else:
        asst_excerpt = asst
    parts = []
    if title:
        parts.append(f"任务标题：{title}")
    if user_txt:
        parts.append(f"上一轮用户：{user_txt}")
    parts.append(f"上一轮回复：\n{asst_excerpt}")
    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def _extract_chat_text(resp: dict | str | None) -> str:
    if isinstance(resp, str):
        return resp
    if not isinstance(resp, dict):
        return ""
    choices = resp.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0] or {}
        if isinstance(first, dict):
            msg = first.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                return msg["content"]
            if isinstance(first.get("text"), str):
                return first["text"]
    if isinstance(resp.get("text"), str):
        return resp["text"]
    return ""


def _run_llm_hint_worker(store, tid: str, fp: str, caller: dict, ctx: dict, done_ev: threading.Event) -> None:
    key = (tid, fp)
    generated = ""
    try:
        payload: dict = {
            "messages": _build_llm_messages(ctx),
            "max_tokens": 64,
            "temperature": 0.3,
            "stream": False,
            "_effort": "none",
        }
        if caller.get("model"):
            payload["model"] = caller["model"]
        resp = caller["chat_fn"](payload, timeout=8)
        generated = sanitize_hint_text(_extract_chat_text(resp))
    except Exception:
        generated = ""
    finally:
        ts_now = time.monotonic()
        if generated:
            try:
                with store.tx() as db:
                    latest_ctx = _extract_turn_context(db, tid)
                    if latest_ctx and latest_ctx["fp"] == fp:
                        _save_cached_hint(db, tid, fp=fp, text=generated, source="llm")
            except Exception:
                generated = ""
        with _LOCK:
            if not generated:
                _ATTEMPTED[key] = ts_now
                _prune_attempted_locked(ts_now)
            else:
                _ATTEMPTED.pop(key, None)
            _INFLIGHT.pop(key, None)
            done_ev.set()


def schedule_followup_hint_async(store, tid: str, *, chat_fn=None) -> threading.Event | None:
    """Kick off background LLM hint generation for a completed task (deduplicated per tid+fp)."""
    clean_tid = str(tid or "").strip()
    if not clean_tid:
        return None
    try:
        with store.read() as db:
            ctx = _extract_turn_context(db, clean_tid)
            if not ctx:
                return None
            fp = ctx["fp"]
            cached = _read_cached_hint(db, clean_tid)
            if cached and cached["fp"] == fp and cached["source"] == "llm":
                return None
            caller = _resolve_hint_caller(db, store.root, chat_fn=chat_fn)
            if not caller:
                return None
    except Exception:
        return None

    key = (clean_tid, fp)
    ts_now = time.monotonic()
    with _LOCK:
        existing = _INFLIGHT.get(key)
        if existing is not None:
            return existing
        prev_fail = _ATTEMPTED.get(key)
        if prev_fail is not None and (ts_now - prev_fail) < _FAIL_COOLDOWN_SEC:
            return None
        ev = threading.Event()
        _INFLIGHT[key] = ev

    threading.Thread(
        target=_run_llm_hint_worker,
        args=(store, clean_tid, fp, caller, ctx, ev),
        daemon=True,
    ).start()
    return ev


def resolve_task_followup_hint(
    store,
    tid: str,
    *,
    wait_llm: bool = False,
    wait_timeout: float = 9.0,
    chat_fn=None,
) -> dict:
    """Return current follow-up hint; optionally wait for in-flight/triggered LLM upgrade outside SQLite tx."""
    clean_tid = str(tid or "").strip()
    if not clean_tid:
        return {"hint": None}
    with store.read() as db:
        cur = get_task_followup_hint(db, store.root, clean_tid, chat_fn=chat_fn)
    if not cur:
        return {"hint": None}
    if cur["source"] == "llm" or not cur.get("pending") or not wait_llm:
        return {"hint": cur}

    ev = schedule_followup_hint_async(store, clean_tid, chat_fn=chat_fn)
    if ev is not None:
        ev.wait(timeout=max(0.5, float(wait_timeout or 9.0)))

    with store.read() as db:
        latest = get_task_followup_hint(db, store.root, clean_tid, chat_fn=chat_fn)
    if latest and wait_llm:
        # Once the caller waited on this turn, don't ask it to immediately re-request.
        latest = {**latest, "pending": False}
    return {"hint": latest}
