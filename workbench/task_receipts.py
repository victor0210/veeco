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
    for msg in messages:
        if msg.get("role") != "assistant" or not msg.get("cards") or msg["cards"] == "[]":
            continue
        try:
            cards = json.loads(msg["cards"])
        except (TypeError, ValueError):
            continue
        if not isinstance(cards, list) or len(cards) != 1 or not isinstance(cards[0], dict):
            continue
        card = cards[0]
        if (card.get("kind") in ("candidate", "task") and isinstance(card.get("id"), str)
                and not card.get("passive") and not card.get("attention")):
            by_reply[msg["id"]] = (msg, card)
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
