"""In-memory per-task SSE event bus with mid-flight snapshot catch-up.

Unifies live streaming tokens, thinking deltas, tool calls, and lifecycle
signals across Veeco Native Agent, Antigravity ACP, Claude stream-json, and
standard CLI runners without polling latency.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import queue
import threading
import time
from typing import Iterator

from . import a2ui

_LOCK = threading.Lock()
_MAX_TASKS = 48
_MAX_TEXT_CHARS = 120_000
_MAX_THINKING_CHARS = 40_000
_MAX_TOOLS = 40
_MAX_BLOCKS = 64
_TTL_AFTER_DONE_SEC = 180.0


class _TaskStreamState:
    __slots__ = (
        "tid",
        "seq",
        "phase",
        "runner",
        "model",
        "transport",
        "text_parts",
        "text_len",
        "thinking_parts",
        "thinking_len",
        "tools",
        "blocks",
        "_text_closed",
        "_needs_para_sep",
        "status_line",
        "usage",
        "has_subagents",
        "todo_steps",
        "done",
        "done_at",
        "updated_at",
        "subscribers",
    )

    def __init__(self, tid: str) -> None:
        self.tid = tid
        self.seq = 0
        self.phase = ""
        self.runner = ""
        self.model = ""
        self.transport = ""
        self.text_parts: list[str] = []
        self.text_len = 0
        self.thinking_parts: list[str] = []
        self.thinking_len = 0
        self.tools: deque[dict] = deque(maxlen=_MAX_TOOLS)
        self.blocks: list[dict] = []
        self._text_closed = False
        self._needs_para_sep = False
        self.status_line = ""
        self.usage: dict = {}
        self.has_subagents: bool = False
        self.todo_steps: list[dict] = []
        self.done = False
        self.done_at = 0.0
        self.updated_at = time.monotonic()
        self.subscribers: set[queue.Queue] = set()

    def reset_for_stage(self, *, phase: str = "", runner: str = "", model: str = "", transport: str = "") -> None:
        self.phase = phase or self.phase
        self.runner = runner or self.runner
        self.model = model or self.model
        self.transport = transport or self.transport
        self.text_parts.clear()
        self.text_len = 0
        self.thinking_parts.clear()
        self.thinking_len = 0
        self.tools.clear()
        self.blocks.clear()
        self._text_closed = False
        self._needs_para_sep = False
        self.status_line = ""
        self.has_subagents = False
        self.todo_steps.clear()
        self.done = False
        self.done_at = 0.0
        self.updated_at = time.monotonic()

    def snapshot_dict(self) -> dict:
        return {
            "tid": self.tid,
            "seq": self.seq,
            "phase": self.phase,
            "runner": self.runner,
            "model": self.model,
            "transport": self.transport,
            "text": "".join(self.text_parts),
            "thinking": "".join(self.thinking_parts),
            "tools": list(self.tools),
            "blocks": a2ui.finalize_stream_blocks(self.blocks, force_done=self.done),
            "text_closed": self._text_closed,
            "status_line": self.status_line,
            "usage": dict(self.usage) if self.usage else {},
            "has_subagents": bool(self.has_subagents),
            "todo_steps": list(self.todo_steps) if self.todo_steps else [],
            "done": self.done,
            "age_sec": round(max(0.0, time.monotonic() - self.updated_at)) if self.updated_at > 0 else 0,
        }


_STREAMS: dict[str, _TaskStreamState] = {}


def _prune_locked(now_mono: float) -> None:
    expired = [
        tid for tid, st in _STREAMS.items()
        if st.done and not st.subscribers and st.done_at > 0 and (now_mono - st.done_at) > _TTL_AFTER_DONE_SEC
    ]
    for tid in expired:
        _STREAMS.pop(tid, None)
    if len(_STREAMS) > _MAX_TASKS:
        victims = sorted(
            (st for st in _STREAMS.values() if not st.subscribers),
            key=lambda s: s.updated_at,
        )
        for st in victims[: max(0, len(_STREAMS) - _MAX_TASKS)]:
            _STREAMS.pop(st.tid, None)


def _get_or_create_locked(tid: str) -> _TaskStreamState:
    st = _STREAMS.get(tid)
    if st is None:
        st = _TaskStreamState(tid)
        _STREAMS[tid] = st
    return st


def start_stage(
    tid: str,
    *,
    phase: str = "",
    runner: str = "",
    model: str = "",
    transport: str = "",
) -> None:
    clean_id = str(tid or "").strip()
    if not clean_id:
        return
    publish(
        clean_id,
        "stage_start",
        {
            "phase": str(phase or ""),
            "runner": str(runner or ""),
            "model": str(model or ""),
            "transport": str(transport or ""),
        },
        reset_stage=True,
    )


def publish(
    tid: str,
    event_type: str,
    payload: dict | None = None,
    *,
    reset_stage: bool = False,
) -> int:
    """Record a stream event for `tid` and fan it out to all active subscribers."""
    clean_id = str(tid or "").strip()
    if not clean_id:
        return 0
    etype = str(event_type or "status").strip() or "status"
    data = dict(payload or {})
    now_mono = time.monotonic()

    with _LOCK:
        _prune_locked(now_mono)
        st = _get_or_create_locked(clean_id)
        if reset_stage:
            st.reset_for_stage(
                phase=str(data.get("phase") or ""),
                runner=str(data.get("runner") or ""),
                model=str(data.get("model") or ""),
                transport=str(data.get("transport") or ""),
            )
        st.seq += 1
        seq = st.seq
        st.updated_at = now_mono

        if etype == "text_delta":
            delta = str(data.get("delta") or "")
            if delta and st.text_len < _MAX_TEXT_CHARS:
                keep = delta[: _MAX_TEXT_CHARS - st.text_len]
                if st._needs_para_sep and st.text_parts and not st.text_parts[-1].endswith("\n\n") and not keep.startswith("\n"):
                    sep = "\n\n" if not st.text_parts[-1].endswith("\n") else "\n"
                    st.text_parts.append(sep)
                    st.text_len += len(sep)
                st._needs_para_sep = False
                st.text_parts.append(keep)
                st.text_len += len(keep)
                if not st.blocks or st.blocks[-1].get("type") != "text" or st._text_closed:
                    if len(st.blocks) < _MAX_BLOCKS:
                        st.blocks.append({"type": "text", "text": keep, "role": "final"})
                    elif st.blocks and st.blocks[-1].get("type") == "text":
                        st.blocks[-1]["text"] += keep
                    st._text_closed = False
                else:
                    st.blocks[-1]["text"] += keep
        elif etype == "segment_break":
            st._text_closed = True
            if st.text_parts:
                st._needs_para_sep = True
            if st.blocks and st.blocks[-1].get("type") == "text":
                st.blocks[-1]["role"] = "commentary"
        elif etype == "text_reset":
            st.text_parts.clear()
            st.text_len = 0
            st._text_closed = True
            st._needs_para_sep = False
            if st.blocks and st.blocks[-1].get("type") == "text":
                st.blocks[-1]["role"] = "commentary"
        elif etype == "thinking_delta":
            delta = str(data.get("delta") or "")
            if delta and st.thinking_len < _MAX_THINKING_CHARS:
                keep = delta[: _MAX_THINKING_CHARS - st.thinking_len]
                st.thinking_parts.append(keep)
                st.thinking_len += len(keep)
        elif etype == "tool_start":
            call_id = str(data.get("call_id") or "")[:64]
            name = str(data.get("name") or "")[:64]
            kind = str(data.get("kind") or "")[:32]
            label = str(data.get("label") or name or "")[:160]
            extra_fields = {}
            for k, lim in (("cmd", 600), ("cwd", 120), ("output", 1600), ("path", 240), ("range", 32), ("subagent_id", 64), ("subagent_role", 64), ("subagent_type", 40)):
                val = str(data.get(k) or "").strip()
                if val:
                    extra_fields[k] = val[:lim]
            if data.get("has_subagents") or any(x in name.lower() for x in ("subagent", "send_message", "spawn_agent", "followup_task", "close_agent")) or name in ("Task", "Agent"):
                st.has_subagents = True
            if isinstance(data.get("todo_steps"), list) and data["todo_steps"]:
                st.todo_steps = [dict(x) for x in data["todo_steps"][:16] if isinstance(x, dict)]
            for k in ("added", "removed"):
                if isinstance(data.get(k), int) and data[k] > 0:
                    extra_fields[k] = data[k]
            st._text_closed = True
            if st.text_parts:
                st._needs_para_sep = True
            if st.blocks and st.blocks[-1].get("type") == "text":
                st.blocks[-1]["role"] = "commentary"
            updated = False
            if call_id:
                for item in reversed(st.tools):
                    if item.get("call_id") == call_id:
                        if label:
                            item["label"] = label
                        if kind:
                            item["kind"] = kind
                        item.update(extra_fields)
                        item["status"] = "running"
                        updated = True
                        break
            new_tool_obj = {
                "call_id": call_id,
                "name": name,
                "kind": kind,
                "label": label,
                "status": "running",
                "ts": int(time.time()),
                **extra_fields,
            }
            if not updated:
                st.tools.append(dict(new_tool_obj))
            # Sync interleaved tool_group block
            grp_updated = False
            if call_id:
                for blk in reversed(st.blocks):
                    if blk.get("type") != "tool_group":
                        continue
                    for b_item in reversed(blk.get("tools") or []):
                        if b_item.get("call_id") == call_id:
                            if label:
                                b_item["label"] = label
                            if kind:
                                b_item["kind"] = kind
                            b_item.update(extra_fields)
                            b_item["status"] = "running"
                            grp_updated = True
                            break
                    if grp_updated:
                        break
            if not grp_updated:
                if st.blocks and st.blocks[-1].get("type") == "tool_group":
                    g_tools = st.blocks[-1].setdefault("tools", [])
                    g_tools.append(dict(new_tool_obj))
                    if len(g_tools) > _MAX_TOOLS:
                        del g_tools[:-_MAX_TOOLS]
                elif len(st.blocks) < _MAX_BLOCKS:
                    st.blocks.append({"type": "tool_group", "tools": [dict(new_tool_obj)]})
            if label:
                st.status_line = label
        elif etype == "tool_end":
            call_id = str(data.get("call_id") or "")[:64]
            name = str(data.get("name") or "")[:64]
            kind = str(data.get("kind") or "")[:32]
            label = str(data.get("label") or "")[:160]
            ok = bool(data.get("ok", True))
            extra_fields = {}
            for k, lim in (("cmd", 600), ("cwd", 120), ("output", 1600), ("path", 240), ("range", 32), ("subagent_id", 64), ("subagent_role", 64), ("subagent_type", 40)):
                val = str(data.get(k) or "").strip()
                if val:
                    extra_fields[k] = val[:lim]
            if data.get("has_subagents"):
                st.has_subagents = True
            if isinstance(data.get("todo_steps"), list) and data["todo_steps"]:
                st.todo_steps = [dict(x) for x in data["todo_steps"][:16] if isinstance(x, dict)]
            for k in ("added", "removed"):
                if isinstance(data.get(k), int) and data[k] > 0:
                    extra_fields[k] = data[k]
            updated = False
            if call_id:
                for item in reversed(st.tools):
                    if item.get("call_id") == call_id:
                        item["status"] = "ok" if ok else "error"
                        if label:
                            item["label"] = label
                        if kind:
                            item["kind"] = kind
                        item.update(extra_fields)
                        updated = True
                        break
            if not updated:
                for item in reversed(st.tools):
                    if item.get("status") == "running" and (not name or item.get("name") == name):
                        item["status"] = "ok" if ok else "error"
                        if label:
                            item["label"] = label
                        if kind:
                            item["kind"] = kind
                        item.update(extra_fields)
                        updated = True
                        break
            end_tool_obj = {
                "call_id": call_id,
                "name": name,
                "kind": kind,
                "label": label or name,
                "status": "ok" if ok else "error",
                "ts": int(time.time()),
                **extra_fields,
            }
            if not updated and (label or name):
                st.tools.append(dict(end_tool_obj))
            # Sync interleaved tool_group block
            grp_updated = False
            if call_id:
                for blk in reversed(st.blocks):
                    if blk.get("type") != "tool_group":
                        continue
                    for b_item in reversed(blk.get("tools") or []):
                        if b_item.get("call_id") == call_id:
                            b_item["status"] = "ok" if ok else "error"
                            if label:
                                b_item["label"] = label
                            if kind:
                                b_item["kind"] = kind
                            b_item.update(extra_fields)
                            grp_updated = True
                            break
                    if grp_updated:
                        break
            if not grp_updated:
                for blk in reversed(st.blocks):
                    if blk.get("type") != "tool_group":
                        continue
                    for b_item in reversed(blk.get("tools") or []):
                        if b_item.get("status") == "running" and (not name or b_item.get("name") == name):
                            b_item["status"] = "ok" if ok else "error"
                            if label:
                                b_item["label"] = label
                            if kind:
                                b_item["kind"] = kind
                            b_item.update(extra_fields)
                            grp_updated = True
                            break
                    if grp_updated:
                        break
            if not grp_updated and (label or name):
                if st.blocks and st.blocks[-1].get("type") == "tool_group":
                    st.blocks[-1].setdefault("tools", []).append(dict(end_tool_obj))
                elif len(st.blocks) < _MAX_BLOCKS:
                    st.blocks.append({"type": "tool_group", "tools": [dict(end_tool_obj)]})
        elif etype == "a2ui_block":
            san = a2ui.sanitize_a2ui_surface(data, idx=len(st.blocks))
            if san and len(st.blocks) < _MAX_BLOCKS:
                st._text_closed = True
                st.blocks.append(san)
        elif etype == "status":
            line = str(data.get("line") or data.get("current") or "").strip()[:160]
            if line:
                st.status_line = line
            if data.get("phase"):
                st.phase = str(data["phase"])
            if data.get("runner"):
                st.runner = str(data["runner"])
            if data.get("model"):
                st.model = str(data["model"])
            if data.get("transport"):
                st.transport = str(data["transport"])
        elif etype == "usage":
            if isinstance(data.get("usage"), dict):
                st.usage = dict(data["usage"])
        elif etype in ("done", "error"):
            st.done = True
            st.done_at = now_mono

        envelope = {"seq": seq, "event": etype, "data": data}
        dead: list[queue.Queue] = []
        for sub_q in st.subscribers:
            try:
                sub_q.put_nowait(envelope)
            except queue.Full:
                try:
                    sub_q.get_nowait()
                    sub_q.put_nowait(envelope)
                except Exception:
                    dead.append(sub_q)
        for q_dead in dead:
            st.subscribers.discard(q_dead)
        return seq


def get_snapshot(tid: str) -> dict | None:
    clean_id = str(tid or "").strip()
    if not clean_id:
        return None
    with _LOCK:
        st = _STREAMS.get(clean_id)
        if st is None:
            return None
        if st.seq == 0 and not st.text_len and not st.thinking_len and not st.tools and not st.status_line:
            return None
        return st.snapshot_dict()


def export_stage_blocks(tid: str, *, final_body: str = "") -> list[dict]:
    """Export finalized interleaved `blocks[]` for a stage before resetting or archiving."""
    clean_id = str(tid or "").strip()
    if not clean_id:
        return a2ui.finalize_stream_blocks([], final_body=final_body, force_done=True)
    with _LOCK:
        st = _STREAMS.get(clean_id)
        raw = [dict(b) for b in st.blocks] if st is not None else []
    return a2ui.finalize_stream_blocks(raw, final_body=final_body, force_done=True)


def reset(tid: str) -> None:
    """Clear buffered text/tools/done state in-place while preserving active SSE subscribers."""
    clean_id = str(tid or "").strip()
    if not clean_id:
        return
    with _LOCK:
        st = _STREAMS.get(clean_id)
        if st is not None:
            st.reset_for_stage(phase="", runner="", model="", transport="")
            st.phase = ""
            st.runner = ""
            st.model = ""
            st.transport = ""
            st.usage = {}
            st.seq = 0


def clear(tid: str) -> None:
    clean_id = str(tid or "").strip()
    if not clean_id:
        return
    with _LOCK:
        _STREAMS.pop(clean_id, None)


@contextmanager
def subscribe(tid: str) -> Iterator[tuple[dict | None, queue.Queue]]:
    """Subscribe to live events for `tid`, yielding `(initial_snapshot, queue)`."""
    clean_id = str(tid or "").strip()
    sub_q: queue.Queue = queue.Queue(maxsize=512)
    with _LOCK:
        st = _get_or_create_locked(clean_id)
        snap = st.snapshot_dict() if (st.seq > 0 or st.text_len > 0 or st.thinking_len > 0 or st.tools or st.status_line) else None
        st.subscribers.add(sub_q)
    try:
        yield snap, sub_q
    finally:
        with _LOCK:
            st_now = _STREAMS.get(clean_id)
            if st_now is not None:
                st_now.subscribers.discard(sub_q)
