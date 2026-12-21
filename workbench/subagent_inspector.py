"""Subagent collaboration inspector for Antigravity, Claude Code, and Codex tasks.

Discovers subagents strictly from task-owned session IDs / transcripts and
interleaved `stream_bus` / `stage_blocks` records (zero arbitrary host path input).
Strips `<SYSTEM_MESSAGE>` / `<subagent_reminder>` wrappers, unwraps double-JSON
encoded Antigravity CLI tool arguments, deduplicates `send_message` replies, and
redacts `/Users/<username>/` absolute paths.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_CONV_ID_RE = re.compile(r'"conversationId"\s*:\s*"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"', re.I)
_SYS_MSG_SENDER_RE = re.compile(r"sender=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
_SYS_MSG_CONTENT_RE = re.compile(r"content=([\s\S]*?)(?:\n?</SYSTEM_MESSAGE>|$)")
_TAG_STRIP_RE = re.compile(r"</?(?:SYSTEM_MESSAGE|USER_REQUEST|subagent_reminder)[^>]*>", re.I)
_SUBAGENT_REMINDER_BLOCK_RE = re.compile(r"<subagent_reminder>[\s\S]*?</subagent_reminder>", re.I)
_HOME_PATH_RE = re.compile(r"/Users/[^/\s\"')]+/")
_SUBAGENT_TOOL_NAME_RE = re.compile(
    r"(?:invoke_subagent|define_subagent|send_message|manage_subagents|spawn_agent|send_input|followup_task|close_agent|collab|^task$|^agent$)",
    re.I,
)


def unwrap_json_str(value: Any) -> Any:
    """Decode Antigravity CLI's double-serialized JSON string tool arguments."""
    if not isinstance(value, str):
        return value
    s = value.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "[" and s[-1] == "]") or (s[0] == "{" and s[-1] == "}")):
        try:
            return json.loads(s)
        except (ValueError, TypeError):
            return value
    return value


def _redact_paths(text: str) -> str:
    return _HOME_PATH_RE.sub("~/", str(text or ""))


def _clean_message_text(raw: Any, *, max_len: int = 1200) -> str:
    val = unwrap_json_str(raw)
    txt = str(val if val is not None else "").strip()
    txt = _SUBAGENT_REMINDER_BLOCK_RE.sub("", txt)
    txt = _TAG_STRIP_RE.sub("", txt)
    # Strip trailing system-message header marker if unwrapped content retained it
    txt = re.sub(r"^\s*The following is a\s+not actually sent by the user\.[^\n]*\n*", "", txt, flags=re.I)
    txt = _redact_paths(txt).strip()
    if len(txt) > max_len:
        txt = txt[: max_len - 1].rstrip() + "…"
    return txt


def _extract_sys_msg_body(raw_content: str) -> tuple[str, str]:
    """Return (sender_uuid, cleaned_body) from an Antigravity SYSTEM_MESSAGE."""
    src = str(raw_content or "")
    m_sender = _SYS_MSG_SENDER_RE.search(src)
    sender = m_sender.group(1).lower() if m_sender else ""
    m_body = _SYS_MSG_CONTENT_RE.search(src)
    body = m_body.group(1) if m_body else src
    return sender, _clean_message_text(body)


def _brain_roots() -> list[Path]:
    home = Path.home()
    return [
        home / ".gemini" / "antigravity-cli" / "brain",
        home / ".gemini" / "antigravity" / "brain",
    ]


def _find_transcript(session_id: str, roots: list[Path] | None = None) -> tuple[Path | None, Path | None]:
    clean_sid = str(session_id or "").strip().lower()
    if not _UUID_RE.match(clean_sid):
        return None, None
    for root in (roots if roots is not None else _brain_roots()):
        tf = root / clean_sid / ".system_generated" / "logs" / "transcript.jsonl"
        if tf.is_file():
            return root, tf
    return None, None


def _read_jsonl(path: Path, *, max_lines: int = 400) -> list[dict[str, Any]]:
    try:
        raw_lines = path.read_text("utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for ln in raw_lines[-max_lines:]:
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except ValueError:
            continue
    return out


def _short_tool_summary(name: str, args: dict[str, Any]) -> str:
    clean_name = re.sub(r"^run\s+", "", str(name or "").strip(), flags=re.I).strip()
    low = clean_name.lower()
    if low == "run_command":
        ts = unwrap_json_str(args.get("toolSummary")) or ""
        if ts:
            return f"执行：{str(ts)[:60]}"
        cmd = str(unwrap_json_str(args.get("CommandLine")) or "").strip()
        return f"执行命令：{cmd[:52]}" if cmd else "执行终端命令"
    if low in ("read_file", "view_file"):
        p = str(unwrap_json_str(args.get("Path") or args.get("file_path")) or "").strip()
        base = Path(p).name if p else "文件"
        return f"查看文件：{base[:48]}"
    if low in ("edit_file", "write_file"):
        p = str(unwrap_json_str(args.get("Path") or args.get("file_path")) or "").strip()
        base = Path(p).name if p else "文件"
        return f"更新文件：{base[:48]}"
    if low == "search_web":
        q = str(unwrap_json_str(args.get("query")) or "").strip()
        return f"检索网页：{q[:48]}" if q else "检索网页"
    return _redact_paths(clean_name)[:64]


def _is_trivial_ack(text: str) -> bool:
    s = re.sub(r"[。！!.\s]", "", str(text or "").strip().lower())
    return s in ("已回复", "已发送", "done", "sent", "ok", "replied", "completed")


def _parse_child_transcript(
    child_tf: Path,
    parent_sid: str,
    *,
    include_timeline: bool,
) -> dict[str, Any]:
    steps = _read_jsonl(child_tf, max_lines=300)
    model = ""
    tool_count = 0
    incoming_turns = 0
    reply_count = 0
    latest_activity = ""
    timeline: list[dict[str, Any]] = []
    last_sent_reply = ""
    last_step_kind = ""
    last_step_status = ""
    pending_tool_names: list[str] = []

    parent_low = str(parent_sid or "").strip().lower()

    for st in steps:
        stype = str(st.get("type") or "").upper()
        sstatus = str(st.get("status") or "").upper()
        created_at = str(st.get("created_at") or "")
        if st.get("model"):
            model = str(st["model"])
        last_step_kind = stype
        last_step_status = sstatus

        if stype == "SYSTEM_MESSAGE":
            sender, body = _extract_sys_msg_body(str(st.get("content") or ""))
            if body:
                incoming_turns += 1
                last_sent_reply = ""
                if include_timeline:
                    timeline.append({
                        "kind": "delegated",
                        "text": body,
                        "at": created_at,
                        "from": "parent" if (not sender or sender == parent_low) else "peer",
                    })
                latest_activity = body.replace("\n", " ")[:110]
        elif stype == "USER_INPUT":
            body = _clean_message_text(str(st.get("content") or ""))
            if body:
                incoming_turns += 1
                last_sent_reply = ""
                if include_timeline:
                    timeline.append({"kind": "delegated", "text": body, "at": created_at, "from": "parent"})
                latest_activity = body.replace("\n", " ")[:110]
        elif stype == "PLANNER_RESPONSE":
            thinking = _clean_message_text(st.get("thinking") or "", max_len=280)
            if thinking and include_timeline:
                timeline.append({"kind": "thinking", "text": thinking, "at": created_at})
            tcs = st.get("tool_calls") if isinstance(st.get("tool_calls"), list) else []
            sent_reply_this_step = False
            for tc in tcs:
                if not isinstance(tc, dict):
                    continue
                tname = str(tc.get("name") or "").strip()
                targs = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                low = tname.lower()
                if low == "send_message":
                    rec = str(unwrap_json_str(targs.get("Recipient")) or "").strip().lower()
                    msg = _clean_message_text(targs.get("Message") or "")
                    if msg and (not rec or rec == parent_low):
                        reply_count += 1
                        last_sent_reply = msg
                        sent_reply_this_step = True
                        latest_activity = msg.replace("\n", " ")[:110]
                        if include_timeline:
                            timeline.append({"kind": "reply", "text": msg, "at": created_at})
                    else:
                        tool_count += 1
                        pending_tool_names.append("send_message")
                        if include_timeline:
                            timeline.append({"kind": "tool", "text": "向协作方发送消息", "at": created_at})
                else:
                    tool_count += 1
                    summary = _short_tool_summary(tname, targs)
                    pending_tool_names.append(tname)
                    latest_activity = summary
                    if include_timeline:
                        timeline.append({"kind": "tool", "text": summary, "at": created_at})
            content = _clean_message_text(st.get("content") or "")
            if content and not sent_reply_this_step:
                # Deduplicate trivial ack ("已回复。") or exact echo right after send_message
                if last_sent_reply and (_is_trivial_ack(content) or content == last_sent_reply):
                    pass
                else:
                    if not tcs:
                        reply_count += 1
                        latest_activity = content.replace("\n", " ")[:110]
                    if include_timeline:
                        timeline.append({"kind": "reply", "text": content, "at": created_at})
        elif stype == "GENERIC":
            # Skip raw "Message sent to ..." receipt noise from send_message
            txt = str(st.get("content") or "")
            if pending_tool_names:
                pending_tool_names.pop(0)
            if "Message sent to " in txt:
                continue

    return {
        "step_count": len(steps),
        "tool_count": tool_count,
        "incoming_turns": incoming_turns,
        "reply_count": reply_count,
        "model": model,
        "latest_activity": latest_activity,
        "timeline": timeline[-120:] if include_timeline else [],
        "last_step_kind": last_step_kind,
        "last_step_status": last_step_status,
    }


def _parse_antigravity_subagents(
    parent_sid: str,
    *,
    task_status: str,
    detail_sub_id: str = "",
    brain_roots: list[Path] | None = None,
) -> list[dict[str, Any]]:
    brain_root, parent_tf = _find_transcript(parent_sid, roots=brain_roots)
    if brain_root is None or parent_tf is None:
        return []
    steps = _read_jsonl(parent_tf, max_lines=500)
    if not steps:
        return []

    type_defs: dict[str, str] = {}
    children: dict[str, dict[str, Any]] = {}
    child_order: list[str] = []
    pending_invokes: list[dict[str, Any]] = []

    for st in steps:
        stype = str(st.get("type") or "").upper()
        created_at = str(st.get("created_at") or "")
        if stype == "PLANNER_RESPONSE":
            for tc in (st.get("tool_calls") or []):
                if not isinstance(tc, dict):
                    continue
                tname = str(tc.get("name") or "").strip().lower()
                args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
                if tname == "define_subagent":
                    nm = str(unwrap_json_str(args.get("Name")) or "").strip()
                    desc = _clean_message_text(args.get("Description") or "", max_len=240)
                    if nm:
                        type_defs[nm] = desc
                elif tname == "invoke_subagent":
                    pending_invokes.append({
                        "type_name": str(unwrap_json_str(args.get("TypeName")) or "subagent").strip(),
                        "role": str(unwrap_json_str(args.get("Role")) or "").strip(),
                        "model": str(unwrap_json_str(args.get("Model")) or "").strip(),
                        "prompt": _clean_message_text(args.get("Prompt") or ""),
                        "at": created_at,
                    })
                elif tname == "send_message":
                    rec = str(unwrap_json_str(args.get("Recipient")) or "").strip().lower()
                    msg = _clean_message_text(args.get("Message") or "")
                    if rec in children and msg:
                        children[rec]["parent_sent"] += 1
                        children[rec]["parent_turns"].append({"kind": "delegated", "text": msg, "at": created_at, "from": "parent"})
                        children[rec]["latest_activity"] = msg.replace("\n", " ")[:110]
                elif tname == "manage_subagents":
                    action = str(unwrap_json_str(args.get("Action")) or "").strip().lower()
                    if action == "kill_all":
                        for c in children.values():
                            c["killed"] = True
                    elif action == "kill":
                        cids = unwrap_json_str(args.get("ConversationIds"))
                        if isinstance(cids, list):
                            for cid in cids:
                                cl = str(cid or "").strip().lower()
                                if cl in children:
                                    children[cl]["killed"] = True
        elif stype == "GENERIC" and pending_invokes:
            raw_content = str(st.get("content") or "")
            m_cid = _CONV_ID_RE.search(raw_content)
            if m_cid:
                cid = m_cid.group(1).lower()
                inv = pending_invokes.pop(0)
                if cid not in children:
                    child_order.append(cid)
                    children[cid] = {
                        "id": cid,
                        "role": inv["role"] or inv["type_name"] or "子 Agent",
                        "type_name": inv["type_name"],
                        "description": type_defs.get(inv["type_name"], ""),
                        "model": inv["model"] if inv["model"] and inv["model"] != "inherit" else "",
                        "started_at": inv["at"],
                        "parent_sent": 1,
                        "parent_replies": 0,
                        "parent_turns": [{"kind": "delegated", "text": inv["prompt"], "at": inv["at"], "from": "parent"}] if inv["prompt"] else [],
                        "latest_activity": inv["prompt"].replace("\n", " ")[:110] if inv["prompt"] else "",
                        "killed": False,
                    }
        elif stype == "SYSTEM_MESSAGE":
            sender, body = _extract_sys_msg_body(str(st.get("content") or ""))
            if sender in children and body:
                children[sender]["parent_replies"] += 1
                children[sender]["parent_turns"].append({"kind": "reply", "text": body, "at": created_at})
                children[sender]["latest_activity"] = body.replace("\n", " ")[:110]

    items: list[dict[str, Any]] = []
    want_all = detail_sub_id == "*"
    want_id = str(detail_sub_id or "").strip().lower()
    for cid in child_order:
        meta = children[cid]
        include_tl = want_all or (bool(want_id) and want_id == cid)
        _, child_tf = _find_transcript(cid, roots=[brain_root])
        child_info = (
            _parse_child_transcript(child_tf, parent_sid, include_timeline=include_tl)
            if child_tf is not None
            else None
        )
        turn_count = max(
            int(meta["parent_sent"]),
            int(child_info["incoming_turns"]) if child_info else 0,
        )
        reply_count = max(
            int(meta["parent_replies"]),
            int(child_info["reply_count"]) if child_info else 0,
        )
        step_count = int(child_info["step_count"]) if child_info else (turn_count + reply_count)
        tool_count = int(child_info["tool_count"]) if child_info else 0
        eff_model = (child_info["model"] if child_info and child_info["model"] else "") or meta["model"]
        latest_act = (child_info["latest_activity"] if child_info and child_info["latest_activity"] else "") or meta["latest_activity"]

        if task_status == "done" or meta["killed"]:
            status = "done"
        elif meta["parent_sent"] > reply_count:
            status = "running"
        elif child_info and child_info["last_step_kind"] == "PLANNER_RESPONSE" and child_info["last_step_status"] == "DONE" and reply_count >= meta["parent_sent"]:
            status = "done" if task_status != "running" else "idle"
        else:
            status = "running" if task_status == "running" else "done"

        timeline: list[dict[str, Any]] = []
        if include_tl:
            if child_info and child_info["timeline"]:
                timeline = child_info["timeline"]
            else:
                timeline = meta["parent_turns"]

        items.append({
            "id": cid,
            "role": meta["role"],
            "type_name": meta["type_name"],
            "description": meta["description"],
            "model": eff_model,
            "status": status,
            "lifecycle": "released" if meta["killed"] else ("done" if status == "done" else "active"),
            "turn_count": turn_count,
            "reply_count": reply_count,
            "step_count": step_count,
            "tool_count": tool_count,
            "latest_activity": latest_act,
            "started_at": meta["started_at"],
            "timeline_loaded": include_tl,
            "timeline": timeline,
            "source": "antigravity",
        })
    return items


def _parse_block_fallback_subagents(
    blocks: list[dict[str, Any]] | None,
    stream_tools: list[dict[str, Any]] | None,
    *,
    task_status: str,
    detail_sub_id: str = "",
) -> list[dict[str, Any]]:
    """Fallback for Claude Code / Codex / generic runners using live `stream_bus` + `stage_blocks`."""
    all_tools: list[dict[str, Any]] = []
    for t in (stream_tools or []):
        if isinstance(t, dict):
            all_tools.append(t)
    if not all_tools:
        for blk in (blocks or []):
            if isinstance(blk, dict) and blk.get("type") == "tool_group":
                for t in (blk.get("tools") or []):
                    if isinstance(t, dict):
                        all_tools.append(t)

    items_by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for idx, t in enumerate(all_tools):
        name = re.sub(r"^run\s+", "", str(t.get("name") or "").strip(), flags=re.I).strip()
        low = name.lower()
        if not _SUBAGENT_TOOL_NAME_RE.search(low) or low in ("define_subagent", "manage_subagents"):
            continue
        sid = str(t.get("subagent_id") or t.get("call_id") or f"sub-{idx}").strip()
        if sid not in items_by_id:
            order.append(sid)
            role = str(t.get("subagent_role") or t.get("label") or name).strip()
            role = re.sub(r"^(?:正在执行|已完成|启动子 Agent|调用)[:：\s·]*", "", role).strip() or "子 Agent"
            items_by_id[sid] = {
                "id": sid,
                "role": role[:64],
                "type_name": str(t.get("subagent_type") or low).strip()[:40],
                "description": "",
                "model": "",
                "status": "running" if (t.get("status") == "running" and task_status == "running") else "done",
                "lifecycle": "active" if (t.get("status") == "running" and task_status == "running") else "done",
                "turn_count": 0,
                "reply_count": 0,
                "step_count": 0,
                "tool_count": 0,
                "latest_activity": "",
                "started_at": "",
                "timeline": [],
                "source": "blocks",
            }
        rec = items_by_id[sid]
        rec["turn_count"] += 1
        rec["step_count"] += 1
        if t.get("status") == "running" and task_status == "running":
            rec["status"] = "running"
            rec["lifecycle"] = "active"
        out_txt = _clean_message_text(t.get("output") or "", max_len=1000)
        lbl_txt = _clean_message_text(t.get("label") or name, max_len=160)
        rec["latest_activity"] = (out_txt or lbl_txt).replace("\n", " ")[:110]
        rec["timeline"].append({"kind": "delegated", "text": lbl_txt, "at": ""})
        if out_txt:
            rec["reply_count"] += 1
            rec["timeline"].append({"kind": "reply", "text": out_txt, "at": ""})

    want_all = detail_sub_id == "*"
    want_id = str(detail_sub_id or "").strip()
    out: list[dict[str, Any]] = []
    for sid in order:
        rec = items_by_id[sid]
        inc = want_all or (bool(want_id) and want_id == sid)
        out.append({
            **rec,
            "timeline_loaded": inc,
            "timeline": rec["timeline"] if inc else [],
        })
    return out


def inspect_task_subagents(
    tid: str,
    *,
    task_status: str = "",
    session_meta: dict[str, Any] | None = None,
    blocks: list[dict[str, Any]] | None = None,
    detail_sub_id: str = "",
    brain_roots: list[Path] | None = None,
) -> dict[str, Any]:
    """Return desensitized subagent progress summaries (and optional transcript timeline) for `tid`."""
    clean_tid = str(tid or "").strip()
    clean_status = str(task_status or "").strip().lower()
    parent_sids: list[str] = []

    try:
        from . import acp_client
        live_sid = acp_client.get_active_session_id(clean_tid)
        if live_sid:
            parent_sids.append(live_sid)
    except Exception:
        pass

    lanes = (session_meta or {}).get("lanes") if isinstance(session_meta, dict) else None
    if isinstance(lanes, dict):
        for lane_val in lanes.values():
            if isinstance(lane_val, dict) and lane_val.get("session_id"):
                sid_s = str(lane_val["session_id"]).strip()
                if sid_s and sid_s not in parent_sids:
                    parent_sids.append(sid_s)

    items: list[dict[str, Any]] = []
    for psid in parent_sids:
        found = _parse_antigravity_subagents(
            psid,
            task_status=clean_status,
            detail_sub_id=detail_sub_id,
            brain_roots=brain_roots,
        )
        if found:
            items = found
            break

    if not items:
        stream_tools: list[dict[str, Any]] = []
        stream_blocks: list[dict[str, Any]] = list(blocks or [])
        try:
            from . import stream_bus
            snap = stream_bus.get_snapshot(clean_tid)
            if isinstance(snap, dict):
                stream_tools = list(snap.get("tools") or [])
                if not stream_blocks and isinstance(snap.get("blocks"), list):
                    stream_blocks = list(snap["blocks"])
        except Exception:
            pass
        items = _parse_block_fallback_subagents(
            stream_blocks,
            stream_tools,
            task_status=clean_status,
            detail_sub_id=detail_sub_id,
        )

    running_count = sum(1 for it in items if it.get("status") == "running")
    total_turns = sum(int(it.get("turn_count") or 0) for it in items)
    return {
        "ok": True,
        "task_id": clean_tid,
        "has_subagents": bool(items),
        "total": len(items),
        "running_count": running_count,
        "total_turns": total_turns,
        "items": items,
    }
