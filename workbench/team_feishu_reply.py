"""Personal `lark-cli` DM reply tracker & two-stage semantic delegation router.

Design invariants:
- Strictly zero-overhead when no active outbound delegations carry a `feishu_peer_open_id`.
- All `lark-cli` subprocess calls and optional fast LLM classification run OUTSIDE SQLite transactions.
- Never auto-completes (`done`) a delegation from natural language alone: `delivered` intent ALWAYS
  transitions to `waiting_review` so the user verifies via the 1-click Goal Tree confirmation card.
- Unrelated casual DM messages are classified `irrelevant` and discarded (never persisted or uploaded).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any

from . import ceo_channels, providers, team, team_sanitizer
from .deepseek_bridge import call_deepseek_chat
from .store import now, one, pack, rows

_ACCEPT_RE = re.compile(
    r"(?:收到|好的|没问题|ok|okay|我来做|我来跟|我接了|已接单|马上处理|下午弄|明天弄|安排上了|开始做了)",
    re.IGNORECASE,
)
_DELIVER_RE = re.compile(
    r"(?:做完了|完成了|搞定了|已提交|已发你|已更新|跑完了|通过了|已核对|结论如下|已经好了|发给你了|看下文档|链接在这|https://[a-z0-9.-]*feishu\.cn/)",
    re.IGNORECASE,
)
_REJECT_RE = re.compile(
    r"(?:做不了|没法接|接不了|非我负责|不是我负责|找别人|转给|排期满了|暂时无法承接|拒绝)",
    re.IGNORECASE,
)
_BLOCK_RE = re.compile(
    r"(?:卡住了|缺权限|缺资料|没有权限|权限不够|需要你确认|请问一下|前提不明确|阻塞了|跑不通)",
    re.IGNORECASE,
)
_PROGRESS_RE = re.compile(
    r"(?:进展|进行中|正在做|做到一半|预计今天|预计明天|先同步一下|目前进度|还在跑|联调中)",
    re.IGNORECASE,
)
_CHITCHAT_RE = re.compile(
    r"^(?:哈哈+|嗯+|哦+|好的呀|吃啥|中午|晚饭|午饭|谢谢|辛苦|早安|晚安|收到啦?[！!~～]*)$",
    re.IGNORECASE,
)


def extract_feishu_msg_text(msg: dict[str, Any]) -> str:
    """Extract clean readable text from a Feishu message object returned by `lark-cli`."""
    if not isinstance(msg, dict):
        return ""
    body = msg.get("body")
    content = msg.get("content")
    if isinstance(body, dict) and body.get("content") is not None:
        content = body.get("content")
    if isinstance(content, str):
        raw = content.strip()
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    content = parsed
            except ValueError:
                return raw[:1200]
        else:
            return raw[:1200]
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"].strip()[:1200]
        # Post / rich text blocks
        parts: list[str] = []
        title = str(content.get("title") or "").strip()
        if title:
            parts.append(title)
        blocks = content.get("content")
        if isinstance(blocks, list):
            for para in blocks:
                if not isinstance(para, list):
                    continue
                line_bits = []
                for el in para:
                    if not isinstance(el, dict):
                        continue
                    t = str(el.get("text") or el.get("href") or "").strip()
                    if t:
                        line_bits.append(t)
                if line_bits:
                    parts.append(" ".join(line_bits))
        if parts:
            return "\n".join(parts).strip()[:1200]
    for k in ("text", "plain_text", "summary"):
        if isinstance(msg.get(k), str) and msg[k].strip():
            return msg[k].strip()[:1200]
    return ""


def _parse_msg_timestamp(msg: dict[str, Any]) -> int:
    raw = msg.get("create_time") or msg.get("created_at") or msg.get("timestamp") or 0
    if isinstance(raw, (int, float)):
        val = int(raw)
        return val // 1000 if val > 10_000_000_000 else val
    s = str(raw or "").strip()
    if s.isdigit():
        val = int(s)
        return val // 1000 if val > 10_000_000_000 else val
    return 0


def _extract_sender_open_id(msg: dict[str, Any]) -> str:
    sender = msg.get("sender")
    if isinstance(sender, dict):
        sid = sender.get("id")
        if isinstance(sid, dict):
            return str(sid.get("open_id") or "").strip()
        if isinstance(sid, str):
            return sid.strip()
        return str(sender.get("open_id") or sender.get("sender_id") or "").strip()
    return str(msg.get("sender_open_id") or msg.get("open_id") or "").strip()


def fetch_p2p_recent_messages(
    peer_open_id: str,
    *,
    chat_id: str = "",
    page_size: int = 8,
) -> dict[str, Any]:
    """Fetch latest messages in a P2P chat via local `lark-cli` (strictly outside SQLite tx)."""
    cli_bin = ceo_channels._find_lark_cli()
    if not cli_bin:
        return {"ok": False, "chat_id": chat_id, "items": [], "reason": "lark_cli_not_installed"}
    clean_cid = str(chat_id or "").strip()
    clean_oid = str(peer_open_id or "").strip()
    if not clean_cid and not clean_oid:
        return {"ok": False, "chat_id": "", "items": [], "reason": "missing_target"}
    args = [
        cli_bin,
        "im",
        "+chat-messages-list",
        "--as",
        "user",
        "--order",
        "desc",
        "--page-size",
        str(max(1, min(20, int(page_size or 8)))),
        "--no-reactions",
        "--format",
        "json",
    ]
    if clean_cid:
        args.extend(["--chat-id", clean_cid])
    else:
        args.extend(["--user-id", clean_oid])
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            env=ceo_channels._lark_cli_env(),
        )
    except Exception as exc:
        return {"ok": False, "chat_id": clean_cid, "items": [], "reason": str(exc)[:160]}
    parsed = ceo_channels._parse_lark_cli_json(proc.stdout) or ceo_channels._parse_lark_cli_json(proc.stderr)
    if proc.returncode != 0:
        return {"ok": False, "chat_id": clean_cid, "items": [], "reason": str(parsed.get("msg") or proc.stderr or f"exit_{proc.returncode}")[:160]}
    data = parsed.get("data") if isinstance(parsed.get("data"), dict) else parsed
    raw_items = data.get("items") or data.get("messages") or []
    items = [m for m in raw_items if isinstance(m, dict)] if isinstance(raw_items, list) else []
    resolved_cid = str(data.get("chat_id") or clean_cid or (items[0].get("chat_id") if items else "") or "").strip()
    return {"ok": True, "chat_id": resolved_cid, "items": items, "reason": ""}


def _keyword_relevance(delegation: dict[str, Any], reply_text: str) -> bool:
    title = str(delegation.get("title") or "")
    brief = str(delegation.get("brief") or "")
    tokens = set(re.findall(r"[\u4e00-\u9fff]{2,4}|[A-Za-z0-9_]{3,}", f"{title} {brief}"))
    if not tokens:
        return False
    low = reply_text.lower()
    return any(tok.lower() in low for tok in tokens if tok not in ("任务", "确认", "推进", "处理", "委派"))


def _fast_llm_classify_reply(
    delegation: dict[str, Any],
    reply_text: str,
    *,
    is_quoted: bool,
    fast_provider_cfg: dict[str, Any] | None = None,
    has_deepseek_key: bool = False,
) -> dict[str, Any] | None:
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return None
    if not fast_provider_cfg and not has_deepseek_key:
        return None
    prompt = (
        "你是 Veeco 协作状态分类器。请判断同事在飞书私聊中的回复是否与下面这项跨人委派任务直接相关，并输出严格 JSON（不要附加解释）：\n"
        '{"intent":"accepted|progress|delivered|blocked|rejected|irrelevant","confidence":0.0,"summary":"一句话脱敏摘要"}\n'
        "规则：\n"
        "- 若只是闲聊或无关话题，必须输出 irrelevant。\n"
        "- 仅当明确给出完成结果/结论/文档链接时输出 delivered；说「在做了/晚上给」输出 accepted 或 progress。\n"
        f"上下文：{pack({'委派标题': delegation.get('title', ''), '验收口径': delegation.get('criteria', ''), '是否引用原消息': is_quoted, '同事回复': reply_text[:600]})}"
    )
    payload: dict[str, Any] = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.1, "max_tokens": 240}
    try:
        if fast_provider_cfg:
            payload["model"] = fast_provider_cfg["model"]
            resp = providers.call_provider_chat(fast_provider_cfg, payload, timeout=10)
        else:
            payload["model"] = os.getenv("APLIOT_DEEPSEEK_MODEL") or "deepseek-chat"
            resp = call_deepseek_chat(payload, timeout=10)
        choices = resp.get("choices") or []
        msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
        content = str(msg.get("content") or "") if isinstance(msg, dict) else ""
        first = content.find("{")
        last = content.rfind("}")
        if first == -1 or last <= first:
            return None
        obj = json.loads(content[first : last + 1])
        intent = str(obj.get("intent") or "irrelevant").strip().lower()
        if intent not in ("accepted", "progress", "delivered", "blocked", "rejected", "irrelevant"):
            return None
        conf = max(0.0, min(1.0, float(obj.get("confidence") or 0.0)))
        summary, _, _ = team_sanitizer.sanitize_text(str(obj.get("summary") or reply_text), limit=400)
        return {"intent": intent, "confidence": conf, "summary": summary}
    except Exception:
        return None


def classify_delegation_reply(
    delegation: dict[str, Any],
    reply_text: str,
    *,
    is_quoted: bool = False,
    fast_provider_cfg: dict[str, Any] | None = None,
    has_deepseek_key: bool = False,
) -> dict[str, Any]:
    """Two-stage classifier: deterministic anchor rules + optional fast LLM semantic check."""
    clean_txt, _, _ = team_sanitizer.sanitize_text(reply_text, limit=800)
    if not clean_txt:
        return {"intent": "irrelevant", "confidence": 0.0, "summary": ""}

    # Unquoted short chitchat is immediately discarded
    if not is_quoted and _CHITCHAT_RE.match(clean_txt.strip()):
        return {"intent": "irrelevant", "confidence": 0.95, "summary": ""}

    # Try fast LLM when configured for nuanced semantic understanding
    llm_res = _fast_llm_classify_reply(
        delegation,
        clean_txt,
        is_quoted=is_quoted,
        fast_provider_cfg=fast_provider_cfg,
        has_deepseek_key=has_deepseek_key,
    )
    if llm_res is not None:
        return llm_res

    # Deterministic fallback (requires either direct quote/thread anchor OR keyword relevance + strong intent)
    relevant = is_quoted or _keyword_relevance(delegation, clean_txt)
    if _REJECT_RE.search(clean_txt) and (relevant or len(clean_txt) >= 6):
        return {"intent": "rejected", "confidence": 0.88 if is_quoted else 0.78, "summary": clean_txt[:360]}
    if _BLOCK_RE.search(clean_txt) and (relevant or len(clean_txt) >= 6):
        return {"intent": "blocked", "confidence": 0.85 if is_quoted else 0.76, "summary": clean_txt[:360]}
    if _DELIVER_RE.search(clean_txt) and (relevant or "http" in clean_txt or len(clean_txt) >= 8):
        return {"intent": "delivered", "confidence": 0.90 if is_quoted else 0.80, "summary": clean_txt[:360]}
    if _PROGRESS_RE.search(clean_txt) and relevant:
        return {"intent": "progress", "confidence": 0.82 if is_quoted else 0.72, "summary": clean_txt[:360]}
    if _ACCEPT_RE.search(clean_txt) and (is_quoted or relevant):
        return {"intent": "accepted", "confidence": 0.88 if is_quoted else 0.72, "summary": clean_txt[:360]}
    return {"intent": "irrelevant", "confidence": 0.2, "summary": ""}


def poll_cli_delegation_replies(store, *, fast_provider_cfg=None, has_deepseek_key: bool = False) -> dict[str, Any]:
    """Poll P2P replies for active outbound CLI delegations and safely advance status/Goal Tree."""
    with store.read() as db:
        team.ensure_team_delegation_columns(db)
        active = rows(
            db,
            """SELECT * FROM team_delegations
               WHERE direction='outbound'
                 AND status IN ('pending_accept', 'accepted', 'running')
                 AND feishu_peer_open_id != ''
               ORDER BY updated_at DESC LIMIT 12""",
        )
        if not active:
            return {"checked": 0, "updated": 0}
        if fast_provider_cfg is None and not has_deepseek_key:
            try:
                active_prov = providers.resolve_background_provider(db, store.root)
                fast_provider_cfg = active_prov if (active_prov and active_prov.get("key_configured")) else None
                ds_row = next((p for p in providers.list_providers(db, store.root).get("items", []) if p["id"] == "deepseek"), None)
                has_deepseek_key = bool(ds_row and ds_row.get("manually_configured") and ds_row.get("ready") and ds_row.get("key_configured"))
            except Exception:
                pass

    # Group by (chat_id, peer_open_id) to avoid duplicate CLI calls
    cache: dict[tuple[str, str], dict[str, Any]] = {}
    updates: list[tuple[dict[str, Any], str, str, dict[str, Any]]] = []

    for dl in active:
        cid = str(dl.get("feishu_chat_id") or "").strip()
        oid = str(dl.get("feishu_peer_open_id") or "").strip()
        key = (cid, oid)
        if key not in cache:
            cache[key] = fetch_p2p_recent_messages(oid, chat_id=cid, page_size=8)
        fetched = cache[key]
        if not fetched.get("ok"):
            continue
        resolved_cid = str(fetched.get("chat_id") or cid)
        sent_msg_id = str(dl.get("feishu_message_id") or "").strip()
        last_reply_id = str(dl.get("feishu_last_reply_id") or "").strip()
        created_at = int(dl.get("created_at") or 0)

        # Pick newest unseen message from target colleague
        candidates: list[tuple[int, bool, str, str]] = []
        for msg in fetched.get("items") or []:
            mid = str(msg.get("message_id") or "").strip()
            if not mid or mid == sent_msg_id or mid == last_reply_id:
                continue
            sender_oid = _extract_sender_open_id(msg)
            if sender_oid and sender_oid != oid:
                continue
            ts = _parse_msg_timestamp(msg)
            if ts and created_at and ts + 5 < created_at:
                continue
            txt = extract_feishu_msg_text(msg)
            if not txt:
                continue
            parent_id = str(msg.get("parent_id") or msg.get("root_id") or "").strip()
            is_quoted = bool(sent_msg_id and parent_id == sent_msg_id)
            candidates.append((ts, is_quoted, mid, txt))
        if not candidates:
            if resolved_cid and resolved_cid != cid:
                updates.append((dl, resolved_cid, "", {"intent": "irrelevant", "confidence": 0.0, "summary": ""}))
            continue

        # Prefer quoted replies first, then newest timestamp
        candidates.sort(key=lambda x: (1 if x[1] else 0, x[0]), reverse=True)
        _, is_quoted, chosen_mid, chosen_txt = candidates[0]
        cls = classify_delegation_reply(
            dl,
            chosen_txt,
            is_quoted=is_quoted,
            fast_provider_cfg=fast_provider_cfg,
            has_deepseek_key=has_deepseek_key,
        )
        updates.append((dl, resolved_cid, chosen_mid, cls))

    applied = 0
    if updates:
        with store.tx() as db:
            for dl, resolved_cid, chosen_mid, cls in updates:
                cur = db.execute("SELECT * FROM team_delegations WHERE id=?", (dl["id"],)).fetchone()
                if not cur or cur["status"] in team.TERMINAL_DELEGATION_STATUSES:
                    continue
                stamp = now()
                intent = cls.get("intent", "irrelevant")
                conf = float(cls.get("confidence") or 0.0)
                summary = str(cls.get("summary") or "").strip()

                if intent == "irrelevant" or conf < 0.65:
                    if (resolved_cid and resolved_cid != cur["feishu_chat_id"]) or (chosen_mid and chosen_mid != cur["feishu_last_reply_id"]):
                        db.execute(
                            "UPDATE team_delegations SET feishu_chat_id=?, feishu_last_reply_id=? WHERE id=?",
                            (resolved_cid or cur["feishu_chat_id"], chosen_mid or cur["feishu_last_reply_id"], dl["id"]),
                        )
                    continue

                next_status = cur["status"]
                delivery_summary = cur["delivery_summary"]
                reject_reason = cur["reject_reason"]
                note = ""

                if intent == "accepted" and cur["status"] == "pending_accept":
                    next_status = "accepted"
                    note = summary
                elif intent == "progress":
                    next_status = "running"
                    note = summary
                elif intent == "delivered":
                    # Hard guardrail: NEVER auto-complete to `done`; ALWAYS route through `waiting_review` verification card
                    next_status = "waiting_review"
                    delivery_summary = summary or "同事已在飞书回复完成，请核对验收"
                elif intent == "rejected":
                    next_status = "rejected"
                    reject_reason = summary or "同事在飞书私聊中表示暂无法承接"
                elif intent == "blocked":
                    next_status = "rejected" if False else cur["status"]
                    reject_reason = summary
                    note = f"对方反馈卡点：{summary}"

                db.execute(
                    """UPDATE team_delegations
                       SET status=?, delivery_summary=?, reject_reason=?,
                           feishu_chat_id=?, feishu_last_reply_id=?,
                           revision=revision+1, updated_at=?
                       WHERE id=?""",
                    (
                        next_status,
                        delivery_summary,
                        reject_reason,
                        resolved_cid or cur["feishu_chat_id"],
                        chosen_mid or cur["feishu_last_reply_id"],
                        stamp,
                        dl["id"],
                    ),
                )
                updated_row = dict(one(db, "SELECT * FROM team_delegations WHERE id=?", (dl["id"],)))
                applied += 1
                if updated_row.get("goal_id"):
                    try:
                        from . import goals_plans
                        goals_plans.on_goal_delegation_updated(
                            db,
                            updated_row,
                            actor_name=str(updated_row.get("peer_display_name") or "同事"),
                            via="lark_cli_reply",
                            note=note,
                        )
                    except Exception:
                        pass

    return {"checked": len(active), "updated": applied}
