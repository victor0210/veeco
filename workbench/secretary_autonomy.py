"""Veeco Secretary (Veeco Bot v4) — L2 Cooldown Executor & Self-Iteration Engine.

Implements:
1. L2 Cooldown Queue with 5-gate verification before executing outside SQLite tx:
   - auto_paused == False
   - matching bot_upgrade_proposals.status == 'approved'
   - atomic revision claim (pending -> executing)
   - restart grace protection (overdue > 600s -> paused, never silently fires stale outbound)
   - Feishu echo-loop breaker via feishu_proxy_echo_log
2. Dual-Track Self-Iteration:
   - Track A (auto-effective): filter rules + tone habits (up to 5 injected into prompts)
   - Track B (manual approval only): L2 whitelist upgrade proposals starting empty (0 approved)
"""
from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path
from typing import Any, Callable

from . import secretary_store as ss
from .secretary_store import maybe_one as one
from .store import Problem, now, pack, rows, uid

RESTART_GRACE_SECONDS = 600
TRACK_B_ZERO_EDIT_THRESHOLD = 5
VALID_COOLDOWN_SECONDS = (30, 120, 300)

_AUTONOMY_WAKE = threading.Event()


def wake_autonomy_loop() -> None:
    _AUTONOMY_WAKE.set()


def _get_bot_config_raw(db) -> dict[str, Any]:
    row = one(db, "SELECT value FROM meta WHERE key='veeco_bot:config'")
    if not row or not row.get("value"):
        return {}
    return ss.json_loads(row["value"], {})


def get_autonomy_settings(db) -> dict[str, Any]:
    raw = _get_bot_config_raw(db)
    cd = int(raw.get("cooldown_seconds") or 120)
    if cd not in VALID_COOLDOWN_SECONDS:
        cd = 120
    return {
        "cooldown_seconds": cd,
        "auto_paused": bool(raw.get("auto_paused", False)),
        "default_model": str(raw.get("default_model") or "").strip(),
        "default_agent": str(raw.get("default_agent") or "").strip(),
        "default_model_params": raw.get("default_model_params") if isinstance(raw.get("default_model_params"), dict) else {},
    }


def _check_feishu_echo_conflict(db, chat_id: str, text: str, *, window_seconds: int = 300) -> bool:
    """Return True if an auto-sent or identical outbound Feishu message was logged recently."""
    cid = str(chat_id or "").strip()
    body = str(text or "").strip()
    if not cid or not body:
        return False
    try:
        cutoff = now() - max(30, int(window_seconds))
        msg_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()[:24]
        recent = rows(
            db,
            "SELECT msg_hash, auto_sent FROM feishu_proxy_echo_log WHERE chat_id=? AND created_at>=? ORDER BY created_at DESC LIMIT 20",
            (cid, cutoff),
        )
        for r in recent:
            if int(r.get("auto_sent") or 0) == 1 or str(r.get("msg_hash") or "") == msg_hash:
                return True
    except Exception:
        return False
    return False


def _record_feishu_echo(db, chat_id: str, text: str, *, auto_sent: int = 1) -> None:
    try:
        body = str(text or "").strip()
        msg_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()[:24]
        db.execute(
            """INSERT INTO feishu_proxy_echo_log(chat_id, msg_hash, auto_sent, created_at)
               VALUES(?,?,?,?)""",
            (str(chat_id or ""), msg_hash, int(auto_sent), now()),
        )
    except Exception:
        pass


# ── L2 Cooldown Queue ────────────────────────────────────────────────────────

def list_cooldown(db, *, line: str = "", include_history: bool = False) -> dict[str, Any]:
    ts = now()
    where: list[str] = []
    params: list[Any] = []
    if line:
        where.append("(line='' OR line=?)")
        params.append(str(line).strip())
    if not include_history:
        where.append("status IN ('pending', 'paused', 'executing')")
    sql = "SELECT * FROM bot_cooldown_queue"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'paused' THEN 1 WHEN 'executing' THEN 2 ELSE 3 END, execute_at ASC LIMIT 80"
    items = [ss.hydrate_cooldown(r, current_ts=ts) for r in rows(db, sql, tuple(params))]
    active = [it for it in items if it and it["status"] in ("pending", "paused")]
    pending = [it for it in items if it and it["status"] == "pending"]
    next_rem = min((int(it["remaining_seconds"]) for it in pending), default=0)
    settings = get_autonomy_settings(db)
    return {
        "items": items,
        "active_count": len(active),
        "pending_count": len(pending),
        "paused_count": sum(1 for it in active if it["status"] == "paused"),
        "next_remaining_seconds": next_rem,
        "auto_paused": settings["auto_paused"],
        "cooldown_seconds": settings["cooldown_seconds"],
    }


def enqueue_cooldown(
    db,
    *,
    matter_id: str,
    line: str,
    proposal_id: str,
    action_kind: str,
    target_ref: str,
    title: str,
    payload: dict[str, Any] | None = None,
    cooldown_seconds: int | None = None,
) -> dict[str, Any]:
    """Enqueue an L2 action into the cooldown buffer.

    Hard guard (VEECO-PROD-001): ONLY allowed when `proposal_id` points to an
    explicitly user-approved proposal matching this organization line.
    """
    prop = ss.get_proposal(db, proposal_id)
    if not prop or prop["status"] != "approved":
        raise Problem("该自动执行场景尚未获批准，禁止进入自动执行冷静期队列", 403)
    if prop["line"] and line and prop["line"] != line:
        raise Problem("跨组织线越权：提案不属于当前工作线", 403)

    settings = get_autonomy_settings(db)
    cd_sec = int(cooldown_seconds if cooldown_seconds is not None else settings["cooldown_seconds"])
    cd_sec = max(5, min(cd_sec, 900))
    stamp = now()
    cid = f"cd_{uid()[:12]}"
    init_status = "paused" if settings["auto_paused"] else "pending"
    db.execute(
        """INSERT INTO bot_cooldown_queue(
             id, matter_id, line, proposal_id, action_kind, target_ref, title,
             payload_json, status, execute_at, cancelled_reason, revision, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
        (
            cid,
            str(matter_id or ""),
            str(line or ""),
            prop["id"],
            str(action_kind or "feishu_reply"),
            str(target_ref or ""),
            str(title or "自动执行"),
            pack(payload or {}),
            init_status,
            stamp + cd_sec,
            "",
            stamp,
            stamp,
        ),
    )
    wake_autonomy_loop()
    return ss.hydrate_cooldown(one(db, "SELECT * FROM bot_cooldown_queue WHERE id=?", (cid,)))  # type: ignore[return-value]


def mutate_cooldown(
    db,
    item_id: str,
    op: str,
    *,
    expected_revision: int | None = None,
    reason: str = "",
) -> dict[str, Any]:
    cid = str(item_id or "").strip()
    clean_op = str(op or "").strip().lower()
    if clean_op not in ("pause", "resume", "cancel", "send_now"):
        raise Problem(f"不支持的冷静期操作：{clean_op}")
    cur = one(db, "SELECT * FROM bot_cooldown_queue WHERE id=?", (cid,))
    if not cur:
        raise Problem("未找到冷静期任务", 404)
    cur_rev = int(cur["revision"] or 1)
    if expected_revision is not None and int(expected_revision) != cur_rev:
        raise Problem("冷静期任务状态已变化，请刷新后重试", 409)
    cur_status = str(cur["status"] or "")
    stamp = now()

    if clean_op == "pause":
        if cur_status not in ("pending", "paused"):
            raise Problem("当前状态不可暂停", 409)
        res = db.execute(
            "UPDATE bot_cooldown_queue SET status='paused', revision=revision+1, updated_at=? WHERE id=? AND revision=?",
            (stamp, cid, cur_rev),
        )
    elif clean_op == "resume":
        if cur_status not in ("paused", "pending"):
            raise Problem("当前状态不可恢复", 409)
        settings = get_autonomy_settings(db)
        next_exec = max(int(cur["execute_at"] or 0), stamp + max(15, settings["cooldown_seconds"]))
        res = db.execute(
            "UPDATE bot_cooldown_queue SET status='pending', execute_at=?, cancelled_reason='', revision=revision+1, updated_at=? WHERE id=? AND revision=?",
            (next_exec, stamp, cid, cur_rev),
        )
    elif clean_op == "cancel":
        if cur_status in ("executed", "cancelled"):
            return ss.hydrate_cooldown(cur)  # type: ignore[return-value]
        res = db.execute(
            "UPDATE bot_cooldown_queue SET status='cancelled', cancelled_reason=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
            (str(reason or "user_cancelled")[:120], stamp, cid, cur_rev),
        )
    else:  # send_now
        if cur_status not in ("pending", "paused"):
            raise Problem("当前状态不可立即执行", 409)
        prop = ss.get_proposal(db, str(cur["proposal_id"] or ""))
        if not prop or prop["status"] != "approved":
            raise Problem("关联白名单规则未处于批准状态，无法执行", 403)
        res = db.execute(
            "UPDATE bot_cooldown_queue SET status='pending', execute_at=?, revision=revision+1, updated_at=? WHERE id=? AND revision=?",
            (stamp, stamp, cid, cur_rev),
        )

    if res.rowcount == 0:
        raise Problem("冷静期任务并发冲突，请刷新后重试", 409)
    wake_autonomy_loop()
    return ss.hydrate_cooldown(one(db, "SELECT * FROM bot_cooldown_queue WHERE id=?", (cid,)))  # type: ignore[return-value]


def _default_execute_cooldown_item(store, item: dict[str, Any]) -> dict[str, Any]:
    """Execute one claimed cooldown item OUTSIDE any SQLite write transaction."""
    kind = str(item.get("action_kind") or "")
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    if kind == "feishu_reply":
        proxy_item_id = str(payload.get("proxy_item_id") or item.get("target_ref") or "").strip()
        reply_text = str(payload.get("reply_text") or "").strip()
        if proxy_item_id and reply_text:
            from . import feishu_proxy
            res = feishu_proxy.send_item_reply(
                store,
                proxy_item_id,
                reply_text=reply_text,
                revision=payload.get("proxy_revision"),
            )
            return {"ok": True, "kind": kind, "result": res}
        return {"ok": True, "kind": kind, "simulated": True}
    if kind == "team_reply":
        inq_id = str(payload.get("inquiry_id") or item.get("target_ref") or "").strip()
        answer = str(payload.get("answer") or "").strip()
        if inq_id and answer:
            from . import team
            with store.tx() as db:
                res = team.answer_inbound_inquiry(db, inq_id, answer=answer)
            return {"ok": True, "kind": kind, "result": res}
        return {"ok": True, "kind": kind, "simulated": True}
    # readonly_research or generic safe action
    return {"ok": True, "kind": kind, "executed_at": now()}


def process_due_cooldowns(
    store,
    *,
    current_ts: int | None = None,
    executor: Callable[[Any, dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Process all due L2 cooldown queue items with 5-gate verification."""
    ts = now() if current_ts is None else int(current_ts)
    executed: list[str] = []
    paused_stale: list[str] = []
    cancelled: list[str] = []
    failed: list[str] = []

    with store.read() as db:
        settings = get_autonomy_settings(db)
        if settings["auto_paused"]:
            return {"executed": [], "paused_stale": [], "cancelled": [], "failed": [], "auto_paused": True}
        due_rows = rows(
            db,
            "SELECT * FROM bot_cooldown_queue WHERE status='pending' AND execute_at<=? ORDER BY execute_at ASC LIMIT 20",
            (ts,),
        )

    exec_fn = executor or _default_execute_cooldown_item

    for raw in due_rows:
        cid = str(raw["id"])
        rev = int(raw["revision"] or 1)
        exec_at = int(raw["execute_at"] or 0)
        payload = ss.json_loads(raw.get("payload_json"), {})
        claimed_item: dict[str, Any] | None = None

        with store.tx() as db:
            # Gate 1: auto_paused recheck inside tx
            if get_autonomy_settings(db)["auto_paused"]:
                break
            # Gate 2: restart grace protection (>600s overdue -> pause, never silent fire)
            if ts - exec_at > RESTART_GRACE_SECONDS:
                res = db.execute(
                    """UPDATE bot_cooldown_queue
                       SET status='paused', cancelled_reason='restart_grace_exceeded', revision=revision+1, updated_at=?
                       WHERE id=? AND status='pending' AND revision=?""",
                    (ts, cid, rev),
                )
                if res.rowcount:
                    paused_stale.append(cid)
                continue
            # Gate 3: proposal must still be approved & line-scoped
            prop = ss.get_proposal(db, str(raw.get("proposal_id") or ""))
            if not prop or prop["status"] != "approved" or (prop["line"] and raw.get("line") and prop["line"] != raw.get("line")):
                res = db.execute(
                    """UPDATE bot_cooldown_queue
                       SET status='cancelled', cancelled_reason='proposal_not_approved', revision=revision+1, updated_at=?
                       WHERE id=? AND status='pending' AND revision=?""",
                    (ts, cid, rev),
                )
                if res.rowcount:
                    cancelled.append(cid)
                continue
            # Gate 4: Feishu echo loop breaker
            if str(raw.get("action_kind") or "") == "feishu_reply":
                chat_id = str(payload.get("chat_id") or "")
                reply_text = str(payload.get("reply_text") or "")
                if _check_feishu_echo_conflict(db, chat_id, reply_text):
                    res = db.execute(
                        """UPDATE bot_cooldown_queue
                           SET status='cancelled', cancelled_reason='echo_loop_blocked', revision=revision+1, updated_at=?
                           WHERE id=? AND status='pending' AND revision=?""",
                        (ts, cid, rev),
                    )
                    if res.rowcount:
                        cancelled.append(cid)
                    continue
            # Gate 5: Atomic optimistic-lock claim
            res = db.execute(
                """UPDATE bot_cooldown_queue
                   SET status='executing', revision=revision+1, updated_at=?
                   WHERE id=? AND status='pending' AND revision=?""",
                (ts, cid, rev),
            )
            if res.rowcount == 0:
                continue
            claimed_item = ss.hydrate_cooldown(one(db, "SELECT * FROM bot_cooldown_queue WHERE id=?", (cid,)), current_ts=ts)

        if not claimed_item:
            continue

        # Execute OUTSIDE SQLite transaction
        try:
            exec_fn(store, claimed_item)
            with store.tx() as db:
                db.execute(
                    "UPDATE bot_cooldown_queue SET status='executed', revision=revision+1, updated_at=? WHERE id=?",
                    (now(), cid),
                )
                if claimed_item["action_kind"] == "feishu_reply":
                    _record_feishu_echo(
                        db,
                        str(payload.get("chat_id") or ""),
                        str(payload.get("reply_text") or ""),
                    )
            executed.append(cid)
        except Exception as exc:
            with store.tx() as db:
                db.execute(
                    "UPDATE bot_cooldown_queue SET status='failed', cancelled_reason=?, revision=revision+1, updated_at=? WHERE id=?",
                    (f"exec_error:{type(exc).__name__}"[:120], now(), cid),
                )
            failed.append(cid)

    return {
        "executed": executed,
        "paused_stale": paused_stale,
        "cancelled": cancelled,
        "failed": failed,
        "auto_paused": False,
    }


def autonomy_loop(store, stop_event: threading.Event | None = None) -> None:
    """Precision wake-on-next-execute_at daemon loop (0 CPU when queue is empty)."""
    last_sync_at = 0
    while not (stop_event and stop_event.is_set()):
        cur_ts = now()
        if cur_ts - last_sync_at >= 45:
            try:
                from . import secretary_prep
                with store.tx() as db:
                    secretary_prep.sync_matters_from_sources(db, store_root=getattr(store, "root", None))
                last_sync_at = cur_ts
            except Exception:
                pass
        try:
            process_due_cooldowns(store)
        except Exception:
            pass
        wait_sec = 30.0
        try:
            with store.read() as db:
                if not get_autonomy_settings(db)["auto_paused"]:
                    nxt = one(
                        db,
                        "SELECT MIN(execute_at) AS next_at FROM bot_cooldown_queue WHERE status='pending'",
                    )
                    if nxt and nxt.get("next_at"):
                        delta = int(nxt["next_at"]) - now()
                        wait_sec = max(0.5, min(float(delta), 30.0))
        except Exception:
            wait_sec = 10.0
        _AUTONOMY_WAKE.wait(timeout=wait_sec)
        _AUTONOMY_WAKE.clear()


# ── Self-Iteration: Track A (Auto Habits) & Track B (Manual Proposals) ───────

def learn_filter_habit(
    db,
    *,
    line: str = "",
    keywords: list[str],
    action: str,
    title: str = "",
    sender_kind: str = "",
    source: str = "",
    origin: str = "auto_learned",
) -> dict[str, Any] | None:
    clean_kws = [str(k).strip() for k in (keywords or []) if str(k).strip()][:8]
    clean_act = action if action in ("mute", "digest", "urgent", "promote_action") else "digest"
    act_lbl = {
        "mute": "自动静默",
        "digest": "折叠摘要",
        "urgent": "强制置顶急件",
        "promote_action": "升格待处理",
    }[clean_act]
    kw_str = " / ".join(clean_kws[:3]) if clean_kws else (sender_kind or "指定来源")
    final_title = title.strip() if title.strip() else f"含「{kw_str}」→ {act_lbl}"
    fp = hashlib.sha256(f"{line}|{source}|{sender_kind}|{','.join(sorted(k.lower() for k in clean_kws))}".encode("utf-8")).hexdigest()[:10]
    hid = f"hab_flt_{fp}"
    cand_payload = {
        "id": hid,
        "line": line,
        "kind": "filter",
        "title": final_title,
        "match": {
            "keywords": clean_kws,
            "action": clean_act,
            "sender_kind": sender_kind,
            "source": source,
        },
        "instruction_text": f"命中「{kw_str}」时执行：{act_lbl}",
        "origin": origin,
        "enabled": True,
    }
    if origin in ("auto_learned", "rescue_feedback"):
        existing = ss.get_habit(db, hid)
        if existing and str(existing.get("origin") or "") in ("user_explicit", "user_corrected"):
            return None
        pat = ss.compute_prevent_pattern(cand_payload)
        if pat and ss.is_prevent_pattern_active(db, pat, line=line):
            return None
    return ss.create_habit(db, cand_payload, record_revision=(origin == "user_explicit"))


def learn_tone_from_edit(
    db,
    *,
    line: str = "",
    draft_body: str,
    sent_body: str,
    audience: str = "内部同事",
) -> list[dict[str, Any]]:
    """Compare secretary draft vs user's actual edited send and learn tone habits."""
    d = str(draft_body or "").strip()
    s = str(sent_body or "").strip()
    if not d or not s or d == s:
        return []
    candidates: list[dict[str, Any]] = []
    # 1. Shorter / conclusion-first preference
    if len(d) >= 40 and len(s) <= int(len(d) * 0.65):
        candidates.append(
            {
                "id": f"hab_tone_concise_{line or 'global'}",
                "line": line,
                "kind": "tone",
                "title": f"对{audience}：结论先行、控制篇幅",
                "match": {"audience": audience, "trait": "concise"},
                "instruction_text": f"回复{audience}时保持精炼直接，先给结论再给必要事实，去掉多余铺垫。",
                "origin": "auto_learned",
                "enabled": True,
            }
        )
    # 2. Fewer exclamation marks / de-fluff politeness
    if (d.count("！") + d.count("!")) >= 2 and (s.count("！") + s.count("!")) == 0:
        candidates.append(
            {
                "id": f"hab_tone_calm_{line or 'global'}",
                "line": line,
                "kind": "tone",
                "title": f"对{audience}：去客套、少感叹号",
                "match": {"audience": audience, "trait": "calm_direct"},
                "instruction_text": f"回复{audience}时避免感叹号和客套话，使用平实克制的书面口吻。",
                "origin": "auto_learned",
                "enabled": True,
            }
        )
    # 3. Greeting stripped
    if re.match(r"^(?:你好|您好|Hi|Hello|麻烦|辛苦)", d, re.I) and not re.match(r"^(?:你好|您好|Hi|Hello|麻烦|辛苦)", s, re.I):
        candidates.append(
            {
                "id": f"hab_tone_nogreet_{line or 'global'}",
                "line": line,
                "kind": "tone",
                "title": f"对{audience}：直奔主题、免开场白",
                "match": {"audience": audience, "trait": "no_greeting"},
                "instruction_text": f"回复{audience}时无需寒暄开场，直接进入事项结论与下一步。",
                "origin": "auto_learned",
                "enabled": True,
            }
        )
    learned: list[dict[str, Any]] = []
    for cand in candidates:
        existing = ss.get_habit(db, cand["id"])
        if existing and str(existing.get("origin") or "") in ("user_explicit", "user_corrected"):
            continue
        pat = ss.compute_prevent_pattern(cand)
        if pat and ss.is_prevent_pattern_active(db, pat, line=line):
            continue
        learned.append(ss.create_habit(db, cand))
    return learned


def get_active_tone_instructions(db, *, line: str = "", bot_id: str = "", limit: int = 5) -> list[str]:
    """Return at most 5 enabled tone habits for prompt injection (per-Bot habits prioritized, then global)."""
    habits = ss.list_habits(db, line=line, bot_id=bot_id, include_global_bot=True, kind="tone", enabled_only=True)
    out: list[str] = []
    seen: set[str] = set()
    for h in habits:
        txt = str(h.get("instruction_text") or h.get("title") or "").strip()
        if txt and txt not in seen:
            seen.add(txt)
            out.append(txt)
            if len(out) >= max(1, min(limit, 5)):
                break
    return out


def _extract_tokens(text: str) -> set[str]:
    s = str(text or "").lower()
    words = {w for w in re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2,6}", s) if w}
    return words


def _classify_filter_verb(verb: str) -> tuple[str, str]:
    v = str(verb or "")
    if re.search(r"静默|屏蔽|忽略|过滤", v):
        return "mute", "自动静默"
    if re.search(r"急件|置顶", v):
        return "urgent", "强制置顶急件"
    if re.search(r"升格|待处理|待拍板|捞回", v):
        return "promote_action", "升格待处理"
    return "digest", "折叠摘要"


def _split_filter_keywords(kw_raw: str) -> list[str]:
    clean = str(kw_raw or "").strip("「」\"' ")
    kws = [k.strip("「」\"' ") for k in re.split(r"[,，、/和与\s]+", clean) if k.strip("「」\"' ")][:6]
    return [k for k in kws if k not in ("所有", "全部", "这些", "那些", "同类")]


def get_active_lesson_instructions(
    db,
    *,
    line: str = "",
    bot_id: str = "",
    query_text: str = "",
    limit: int = 5,
    max_chars: int = 600,
) -> list[str]:
    """Return at most `limit` enabled counter-example lessons ranked by on-demand relevance."""
    max_n = max(1, min(int(limit or 5), 5))
    char_budget = max(160, int(max_chars or 600))
    clean_bot_id = str(bot_id or "").strip()
    lessons = ss.list_habit_lessons(db, line=line, bot_id=clean_bot_id, include_global_bot=True, enabled_only=True, limit=40)
    if not lessons:
        return []
    q_low = str(query_text or "").strip().lower()
    q_tokens = _extract_tokens(q_low) if q_low else set()

    scored: list[tuple[int, int, int, str]] = []
    for idx, item in enumerate(lessons):
        # Secretary routing feedback is read only through intent_memory's exact scope.
        if item.get("target_kind") == "intent":
            continue
        txt = str(item.get("lesson_text") or "").strip()
        if not txt:
            continue
        op = str(item.get("op") or "")
        op_bonus = 3 if op in ("correct", "revoke", "proposal_revoke") else (1 if op in ("edit", "proposal_ignore") else 0)
        if clean_bot_id and str(item.get("bot_id") or "") == clean_bot_id:
            op_bonus += 2
        b = item.get("before") if isinstance(item.get("before"), dict) else {}
        a = item.get("after") if isinstance(item.get("after"), dict) else {}
        lesson_kind = str(a.get("kind") or b.get("kind") or "").strip().lower()

        hit = 0
        if q_low:
            hay_parts = [
                txt,
                str(item.get("reason") or ""),
                str(b.get("title") or ""),
                str(a.get("title") or ""),
                " ".join(str(k) for k in ((b.get("match") or {}).get("keywords") or [])),
                " ".join(str(k) for k in ((a.get("match") or {}).get("keywords") or [])),
            ]
            hay = " ".join(hay_parts).lower()
            for kw in ((b.get("match") or {}).get("keywords") or []) + ((a.get("match") or {}).get("keywords") or []):
                ks = str(kw or "").strip().lower()
                if ks and ks in q_low:
                    hit += 6
            if q_tokens:
                l_tokens = _extract_tokens(hay)
                hit += len(q_tokens & l_tokens) * 2
            # On-demand read gate: when query_text is present, drop unrelated filter/routing/proposal lessons
            # while still allowing direct matches (hit > 0) and general tone lessons as low-priority fallback.
            if hit == 0 and lesson_kind != "tone":
                continue

        tier = 2 if hit > 0 else (1 if not q_low else 0)
        scored.append((tier, hit + op_bonus, -idx, txt))

    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    out: list[str] = []
    seen: set[str] = set()
    used_chars = 0
    for _, _, _, txt in scored:
        if txt in seen:
            continue
        if out and used_chars + len(txt) > char_budget:
            continue
        seen.add(txt)
        out.append(txt)
        used_chars += len(txt)
        if len(out) >= max_n:
            break
    return out


def parse_natural_habit_input(db, text: str, *, line: str = "", bot_id: str = "") -> dict[str, Any]:
    """Parse natural-language rule / correction input into a preview draft without writing DB."""
    raw = " ".join(str(text or "").split()).strip()
    if not raw:
        raise Problem("请输入习惯或规则内容")
    clean_line = str(line or "").strip()[:80]
    clean_bot_id = str(bot_id or "").strip()[:64]
    existing_habits = ss.list_habits(db, line=clean_line, bot_id=clean_bot_id, include_global_bot=True)

    # Check if user is explicitly correcting an existing habit (e.g. "别把 Staging 静默，改折叠摘要")
    matched_existing: dict[str, Any] | None = None
    is_correction_phrase = bool(re.search(r"(?:改成|改为|调整为|修正|别再|不要再|不要把|别把|改回|换成)", raw, re.I))
    if is_correction_phrase and existing_habits:
        r_low = raw.lower()
        best_score = 0
        for h in existing_habits:
            sc = 0
            kws = (h.get("match") or {}).get("keywords") or []
            for kw in kws:
                ks = str(kw or "").strip().lower()
                if ks and len(ks) >= 2 and ks in r_low:
                    sc += 5
            t_norm = str(h.get("title") or "").strip().lower()
            if t_norm and len(t_norm) >= 4 and t_norm in r_low:
                sc += 8
            elif t_norm:
                overlap = len(_extract_tokens(t_norm) & _extract_tokens(r_low))
                sc += overlap * 2
            if sc > best_score:
                best_score = sc
                matched_existing = h if sc >= 4 else None

    _ACT_PATTERN = r"(静默|屏蔽|忽略|过滤掉|折叠(?:到|进)?摘要|归入摘要|放进摘要|置顶急件|强制置顶|升格(?:为)?急件|升格(?:到)?待处理|升格待拍板)"

    # 1a. Explicit correction clause: "别把 Staging 静默，改成折叠摘要" / "不要把周报静默，改为置顶急件"
    m_corr_flt = re.search(
        rf"(?:不要|别再?)(?:把|将)\s*([^\s，。！？,!?]{{1,36}}?)\s*(?:的)?(?:应用|机器人|飞书|告警|监控)?(?:通知|提醒|消息|告警|推送)?\s*(?:都|全部|统一|直接)?\s*{_ACT_PATTERN}[^，。！？,;；]*[，。！？,;；\s]*(?:改为|改成|改回|调整为|换成|改)\s*{_ACT_PATTERN}",
        raw,
        re.I,
    )
    if m_corr_flt:
        kws = _split_filter_keywords(m_corr_flt.group(1))
        if kws:
            act, lbl = _classify_filter_verb(m_corr_flt.group(3))
            kw_str = " / ".join(kws[:3])
            draft = {
                "kind": "filter",
                "line": clean_line,
                "title": f"含「{kw_str}」→ {lbl}",
                "instruction_text": raw,
                "match": {"keywords": kws, "action": act, "source": "", "sender_kind": ""},
                "origin": "user_explicit",
                "enabled": True,
            }
            return {
                "draft": draft,
                "mode": "correct" if matched_existing else "create",
                "matched_existing": matched_existing,
            }

    # 1b. Standalone negation of mute/digest without replacement verb: "别再把 Staging 静默了"
    m_neg_flt = re.search(
        r"(?:不要|别再?)(?:把|将)\s*([^\s，。！？,!?]{1,36}?)\s*(?:的)?(?:应用|机器人|飞书|告警|监控)?(?:通知|提醒|消息|告警|推送)?\s*(?:都|全部|统一|直接)?\s*(静默|屏蔽|忽略|过滤掉)",
        raw,
        re.I,
    )
    if m_neg_flt:
        kws = _split_filter_keywords(m_neg_flt.group(1))
        if kws:
            act, lbl = "promote_action", "升格待处理"
            kw_str = " / ".join(kws[:3])
            draft = {
                "kind": "filter",
                "line": clean_line,
                "title": f"含「{kw_str}」→ {lbl}",
                "instruction_text": raw,
                "match": {"keywords": kws, "action": act, "source": "", "sender_kind": ""},
                "origin": "user_explicit",
                "enabled": True,
            }
            return {
                "draft": draft,
                "mode": "correct" if matched_existing else "create",
                "matched_existing": matched_existing,
            }

    # 1c. Standard positive filter pattern: "以后把周报通知静默" / "把 Staging 和 压测 折叠摘要"
    m_flt = re.search(
        rf"(?:以后|之后|默认|请)?(?:帮我)?(?:把|将)\s*([^，。！？,!?]{{1,36}}?)\s*(?:的)?(?:应用|机器人|飞书|告警|监控)?(?:通知|提醒|消息|告警|推送)?\s*(?:都|全部|统一|直接|改成|改为|改回|调整为)?\s*{_ACT_PATTERN}",
        raw,
        re.I,
    )
    if m_flt:
        kws = _split_filter_keywords(m_flt.group(1))
        if kws:
            act, lbl = _classify_filter_verb(m_flt.group(2))
            kw_str = " / ".join(kws[:3])
            draft = {
                "kind": "filter",
                "line": clean_line,
                "title": f"含「{kw_str}」→ {lbl}",
                "instruction_text": raw,
                "match": {"keywords": kws, "action": act, "source": "", "sender_kind": ""},
                "origin": "user_explicit",
                "enabled": True,
            }
            return {
                "draft": draft,
                "mode": "correct" if matched_existing else "create",
                "matched_existing": matched_existing,
            }

    # 2. Tone pattern: require explicit boundary (时/都/统一/请/punctuation OR leading style cue) so target is never 1-char truncated
    m_tone = re.search(
        r"(?:以后|之后|记住|默认)?(?:回复?|对|给|向|汇报)\s*([^：:，,\s。！？]{1,14}?)(?:(?:时|都|统一|请|的消息|消息)[：:，,\s]*|[：:，,\s]+|(?=(?:直接|先|不要|别|少|必|保留|保持|控制|用|采用|去掉|避免|简洁|结论)))(.{2,80})",
        raw,
        re.I,
    )
    report_style = re.fullmatch(
        r"(?:以后|之后|默认)?汇报\s*(先给.{2,36}|直接给.{2,36}|结论先行|不要客套|简洁一点)[。！]?",
        raw,
    )
    if report_style or m_tone:
        target = "汇报" if report_style else (m_tone.group(1).strip(" ：:，,") or "同事")
        style_rule = (report_style.group(1) if report_style else m_tone.group(2)).strip(" 。！")
        draft = {
            "kind": "tone",
            "line": clean_line,
            "bot_id": clean_bot_id,
            "title": f"汇报{style_rule[:42]}" if report_style else f"对{target}：{style_rule[:42]}",
            "instruction_text": raw,
            "match": {"target": target},
            "origin": "user_explicit",
            "enabled": True,
        }
        return {
            "draft": draft,
            "mode": "correct" if matched_existing else "create",
            "matched_existing": matched_existing,
        }

    # 3. Routing pattern
    if re.search(r"(?:路由|分派|派发|指派|转交|归类到|归到|分配给|走.*审批|走.*流程)", raw, re.I):
        draft = {
            "kind": "routing",
            "line": clean_line,
            "title": raw[:56],
            "instruction_text": raw,
            "match": {},
            "origin": "user_explicit",
            "enabled": True,
        }
        return {
            "draft": draft,
            "mode": "correct" if matched_existing else "create",
            "matched_existing": matched_existing,
        }

    # 4. Graceful freeform fallback -> tone / general instruction
    fb_kind = matched_existing["kind"] if matched_existing else "tone"
    draft = {
        "kind": fb_kind,
        "line": clean_line,
        "bot_id": clean_bot_id if fb_kind == "tone" else "",
        "title": raw[:56],
        "instruction_text": raw,
        "match": dict(matched_existing.get("match") or {}) if matched_existing else {},
        "origin": "user_explicit",
        "enabled": True,
    }
    return {
        "draft": draft,
        "mode": "correct" if matched_existing else "create",
        "matched_existing": matched_existing,
    }


def try_parse_secretary_instruction(db, text: str, *, line: str = "", bot_id: str = "") -> dict[str, Any] | None:
    """Detect natural-language habit instructions in Secretary chat and apply immediately."""
    raw = str(text or "").strip()
    if not raw or len(raw) > 180:
        return None
    clean_bot_id = str(bot_id or "").strip()[:64]
    # Filter rule: 以后把 XXX 静默/折叠/置顶急件
    m_flt = re.search(
        r"(?:以后|之后|默认|请)?(?:帮我)?(?:把|将)\s*([^\s，。！？,!?]{2,32}?)\s*(?:的)?(?:应用|机器人|飞书|告警|监控)?(?:通知|提醒|消息|告警|推送)?\s*(?:都|全部|统一|直接)?\s*(静默|屏蔽|忽略|过滤掉|折叠(?:到|进)?摘要|归入摘要|放进摘要|置顶急件|强制置顶|升格(?:为)?急件|升格(?:到)?待处理)",
        raw,
        re.I,
    )
    if m_flt:
        kw = m_flt.group(1).strip("「」\"' ")
        verb = m_flt.group(2)
        if kw and kw not in ("所有", "全部", "这些", "那些"):
            if re.search(r"静默|屏蔽|忽略|过滤", verb):
                act, lbl = "mute", "自动静默"
            elif re.search(r"急件|置顶|升格", verb):
                act, lbl = "urgent", "强制置顶急件"
            else:
                act, lbl = "digest", "折叠摘要"
            hab = learn_filter_habit(db, line=line, keywords=[kw], action=act, origin="user_explicit")
            return {
                "habit": hab,
                "reply": f"已记住：**含「{kw}」→ {lbl}**。左侧列表已按新规则重算，随时可在「设置 → Bot 习惯 → 全局规则」撤销或编辑。",
            }

    # Tone rule: 回同事直接给结论 / 汇报故障必附影响订单占比
    m_tone = re.search(
        r"(?:以后|之后|记住|默认)?(?:回复?|对|汇报)(.{1,16}?)(?:时|都|统一|请)?[：:，,\s]*(直接给结论|结论先行|不要客套|去掉客套(?:话)?|去掉寒暄|少用?感叹号|简洁一点|控制[在到].{1,8}字|必[附带].{2,24}|先(?:提炼|给|列).{2,24})",
        raw,
        re.I,
    )
    if m_tone:
        target = m_tone.group(1).strip(" ：:，,") or "同事"
        style_rule = m_tone.group(2).strip(" 。！")
        title = f"对{target}：{style_rule}"
        fp = hashlib.sha256(f"{clean_bot_id}|{line}|{title}".encode("utf-8")).hexdigest()[:10]
        hab = ss.create_habit(
            db,
            {
                "id": f"hab_tone_{fp}",
                "line": line,
                "bot_id": clean_bot_id,
                "kind": "tone",
                "title": title,
                "match": {"target": target},
                "instruction_text": raw,
                "origin": "user_explicit",
                "enabled": True,
            },
            record_revision=True,
        )
        return {
            "habit": hab,
            "reply": f"已记住风格习惯：**{hab['title']}**。后续对话与汇报将自动生效，可在「设置 → Bot 习惯」随时编辑或撤销。",
        }
    return None


def record_zero_edit_approval(
    db,
    *,
    line: str,
    action_kind: str,
    scope_fingerprint: str,
    title: str,
    scope_desc: str,
    match_dict: dict[str, Any] | None = None,
    was_zero_edit: bool = True,
    threshold: int = TRACK_B_ZERO_EDIT_THRESHOLD,
) -> dict[str, Any]:
    """Track consecutive zero-edit approvals; generate a PENDING L2 proposal at threshold.

    Never auto-approves (VEECO-PROD-001).
    """
    fp = str(scope_fingerprint or "").strip()
    if not fp:
        return {"tracked": False, "proposal": None}
    meta_key = f"sec_track_b:{line or 'global'}:{action_kind}:{fp}"
    row = one(db, "SELECT value FROM meta WHERE key=?", (meta_key,))
    stats = ss.json_loads(row["value"], {}) if row else {}
    zero_cnt = int(stats.get("zero_edit_count") or 0)
    total_cnt = int(stats.get("total_count") or 0) + 1
    revoke_cnt = int(stats.get("revoke_count") or 0)
    if was_zero_edit:
        zero_cnt += 1
    else:
        zero_cnt = 0
    stats = {
        "zero_edit_count": zero_cnt,
        "total_count": total_cnt,
        "revoke_count": revoke_cnt,
        "updated_at": now(),
    }
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (meta_key, pack(stats)))

    if zero_cnt < max(1, int(threshold)) or revoke_cnt > 0:
        return {"tracked": True, "zero_edit_count": zero_cnt, "proposal": None}

    pid = f"prop_{hashlib.sha256(meta_key.encode('utf-8')).hexdigest()[:10]}"
    existing = ss.get_proposal(db, pid)
    if existing:
        return {"tracked": True, "zero_edit_count": zero_cnt, "proposal": existing}

    prop = ss.create_proposal(
        db,
        {
            "id": pid,
            "line": line,
            "action_kind": action_kind,
            "title": title,
            "scope_desc": scope_desc or f"近期 {zero_cnt}/{total_cnt} 零改稿直发",
            "match": match_dict or {"fingerprint": fp},
            "evidence_stats": stats,
            "status": "pending",
        },
    )
    return {"tracked": True, "zero_edit_count": zero_cnt, "proposal": prop}


def mutate_proposal(
    db,
    proposal_id: str,
    op: str,
    *,
    expected_revision: int | None = None,
    reason: str = "",
) -> dict[str, Any]:
    pid = str(proposal_id or "").strip()
    clean_op = str(op or "").strip().lower()
    status_map = {
        "approve": "approved",
        "ignore": "ignored",
        "pause": "paused",
        "revoke": "revoked",
    }
    if clean_op not in status_map:
        raise Problem(f"不支持的提案操作：{clean_op}")
    cur = one(db, "SELECT * FROM bot_upgrade_proposals WHERE id=?", (pid,))
    if not cur:
        raise Problem("未找到对应自动执行提案", 404)
    cur_rev = int(cur["revision"] or 1)
    if expected_revision is not None and int(expected_revision) != cur_rev:
        raise Problem("提案状态已更新，请刷新后重试", 409)
    next_status = status_map[clean_op]
    stamp = now()
    approved_at = stamp if next_status == "approved" else int(cur["approved_at"] or 0)
    res = db.execute(
        """UPDATE bot_upgrade_proposals
           SET status=?, approved_at=?, revision=revision+1, updated_at=?
           WHERE id=? AND revision=?""",
        (next_status, approved_at, stamp, pid, cur_rev),
    )
    if res.rowcount == 0:
        raise Problem("提案并发冲突，请刷新后重试", 409)
    if next_status in ("paused", "revoked", "ignored"):
        # Cancel/pause any pending cooldown items bound to this proposal
        db.execute(
            """UPDATE bot_cooldown_queue
               SET status='paused', cancelled_reason=?, revision=revision+1, updated_at=?
               WHERE proposal_id=? AND status='pending'""",
            (f"proposal_{next_status}", stamp, pid),
        )
    if clean_op in ("ignore", "revoke"):
        cur_match = ss.json_loads(cur.get("match_json"), {})
        ss.record_habit_revision(
            db,
            habit_id=pid,
            target_kind="proposal",
            line=str(cur.get("line") or ""),
            op=f"proposal_{clean_op}",
            source_origin="auto_learned",
            before={
                "id": pid,
                "title": str(cur.get("title") or ""),
                "scope_desc": str(cur.get("scope_desc") or ""),
                "action_kind": str(cur.get("action_kind") or ""),
                "match": cur_match,
            },
            after={"status": next_status},
            reason=str(reason or "").strip(),
            prevent_pattern=f"proposal:{cur.get('line') or ''}:{cur.get('action_kind') or ''}:{pid}",
            lesson_enabled=True,
        )
    return ss.get_proposal(db, pid)  # type: ignore[return-value]
