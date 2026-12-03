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

_LOCK = threading.Lock()
_MAX_TASKS = 48
_MAX_TEXT_CHARS = 120_000
_MAX_THINKING_CHARS = 40_000
_MAX_TOOLS = 40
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
        "status_line",
        "usage",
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
        self.status_line = ""
        self.usage: dict = {}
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
        self.status_line = ""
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
            "status_line": self.status_line,
            "usage": dict(self.usage) if self.usage else {},
            "done": self.done,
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
                st.text_parts.append(keep)
                st.text_len += len(keep)
        elif etype == "text_reset":
            st.text_parts.clear()
            st.text_len = 0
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
            for k, lim in (("cmd", 600), ("cwd", 120), ("output", 1600), ("path", 240), ("range", 32)):
                val = str(data.get(k) or "").strip()
                if val:
                    extra_fields[k] = val[:lim]
            for k in ("added", "removed"):
                if isinstance(data.get(k), int) and data[k] > 0:
                    extra_fields[k] = data[k]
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
            if not updated:
                st.tools.append({
                    "call_id": call_id,
                    "name": name,
                    "kind": kind,
                    "label": label,
                    "status": "running",
                    "ts": int(time.time()),
                    **extra_fields,
                })
            if label:
                st.status_line = label
        elif etype == "tool_end":
            call_id = str(data.get("call_id") or "")[:64]
            name = str(data.get("name") or "")[:64]
            kind = str(data.get("kind") or "")[:32]
            label = str(data.get("label") or "")[:160]
            ok = bool(data.get("ok", True))
            extra_fields = {}
            for k, lim in (("cmd", 600), ("cwd", 120), ("output", 1600), ("path", 240), ("range", 32)):
                val = str(data.get(k) or "").strip()
                if val:
                    extra_fields[k] = val[:lim]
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
            if not updated and (label or name):
                st.tools.append({
                    "call_id": call_id,
                    "name": name,
                    "kind": kind,
                    "label": label or name,
                    "status": "ok" if ok else "error",
                    "ts": int(time.time()),
                    **extra_fields,
                })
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
