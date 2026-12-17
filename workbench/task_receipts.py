"""Project secretary draft receipts from persisted candidates and tasks.

The bubble records an event. Only the card shows mutable execution state.
"""
from __future__ import annotations

import json


def receipt(cid, name, *, confirmed, inferred=False):
    where = f"在「{name}」" if name else ""
    event = "确认任务并加入执行队列" if confirmed else "起草任务"
    kind = "task" if confirmed else "candidate"
    card = {"kind": kind, "id": cid}
    if confirmed and inferred and name:
        card["project_inferred"] = True
        return f"根据本对话已确认的任务，推断项目为「{name}」。已按本轮原话入队，沿用项目现有流程做必要准备和验证。", [card]
    return f"已{where}{event}。", [card]


def project(db, messages):
    """Refresh only system receipts, including those stored before chat confirmation.

    Match the original user message, secretary decision and single action card.
    Never rewrite an assistant's free-form answer or a passive task reference.
    """
    by_reply = {}
    multi_by_reply = {}
    for msg in messages:
        if msg.get("role") != "assistant" or not msg.get("cards") or msg["cards"] == "[]":
            continue
        try:
            cards = json.loads(msg["cards"])
        except (TypeError, ValueError):
            continue
        if not isinstance(cards, list) or not cards:
            continue
        if len(cards) == 1 and isinstance(cards[0], dict):
            card = cards[0]
            if (card.get("kind") in ("candidate", "task") and isinstance(card.get("id"), str)
                    and not card.get("passive") and not card.get("attention")):
                by_reply[msg["id"]] = (msg, card)
        elif len(cards) > 1 and all(
            isinstance(c, dict)
            and c.get("kind") in ("candidate", "task")
            and isinstance(c.get("id"), str)
            and not c.get("passive")
            and not c.get("attention")
            for c in cards
        ):
            multi_by_reply[msg["id"]] = (msg, cards)
    for reply_m, (msg_m, cards_m) in multi_by_reply.items():
        cids_m = [str(c["id"]) for c in cards_m]
        ph_m = ",".join("?" for _ in cids_m)
        live_m = {
            str(r[0]): (str(r[1]), bool(r[2]))
            for r in db.execute(
                f"""SELECT c.id, c.status, t.id IS NOT NULL
                    FROM candidates c LEFT JOIN tasks t ON t.id=c.id AND t.line=c.line
                    WHERE c.id IN ({ph_m})""",
                tuple(cids_m),
            )
        }
        kept_m = []
        changed_m = False
        for c_obj in cards_m:
            st_pair = live_m.get(str(c_obj["id"]))
            if not st_pair:
                changed_m = True
                continue
            cand_st, has_task = st_pair
            if has_task or cand_st == "pending":
                want_kind = "task" if has_task else "candidate"
                if c_obj.get("kind") != want_kind:
                    c_obj = {**c_obj, "kind": want_kind}
                    changed_m = True
                kept_m.append(c_obj)
            else:
                changed_m = True
        if changed_m:
            msg_m["cards"] = json.dumps(kept_m, ensure_ascii=False)
            if not kept_m:
                msg_m["content"] = "这些任务草案已关闭。"
    # Bound parameters for large conversations. Both keys have primary-key indexes.
    replies = list(by_reply)
    for offset in range(0, len(replies), 300):
        batch = replies[offset:offset + 300]
        pairs = ",".join("(?,?)" for _ in batch)
        params = [v for reply in batch for v in (reply, by_reply[reply][1]["id"])]
        for reply, cid, line, name, status, task, origin in db.execute(f"""
            WITH links(reply,cid) AS (VALUES {pairs})
            SELECT x.reply,c.id,c.line,l.name,c.status,t.id,s.line FROM links x
            JOIN candidates c ON c.id=x.cid
            LEFT JOIN secretary_turns s ON s.reply=x.reply AND s.intent='execute'
                AND c.source='Agent 起草' AND c.external='agent-'||s.question
            JOIN lines l ON l.id=c.line
            LEFT JOIN tasks t ON t.id=c.id AND t.line=c.line
        """, params):
            msg, card = by_reply[reply]
            routed = card.get("line") == line and card.get("line_name") == name
            local = routed and msg.get("runtime") == "local-deterministic" and card["kind"] == "candidate"
            if not local and (origin is None or (origin != line and not routed)):
                continue
            if task or status == "pending":
                inferred = card.get("project_inferred") is True and origin == line
                msg["content"], cards = receipt(cid, name, confirmed=bool(task), inferred=inferred)
                card.update(cards[0])
                card.pop("note", None)
                msg["cards"] = json.dumps([card], ensure_ascii=False)
            else:
                msg["content"], msg["cards"] = "这份任务草案已关闭。", "[]"
