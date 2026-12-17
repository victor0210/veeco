"""Runtime guards extracted from deepseek-ai/deepseek-harness.

Implements five orthogonal runtime safeguards for NativeToolLoopBackend:
1. RepeatToolReminder: canonical recursive JSON key-sort loop detector with
   configurable thresholds, `restart_count_after`, `include`/`exclude` wildcards,
   user-turn reset, and non-vetoing tiered gentle -> detailed reminders.
2. SpillStore / SpillPolicy + `read_spill_slice`: session-scoped private (0700/0600)
   out-of-band storage for oversized tool results with head/tail preview, byte
   accounting, and path-traversal-safe offset/limit/query retrieval.
3. ToolResultPruner: deterministic head/tail middle pruning with shadow-price
   accounting that preserves functionCall/functionResponse pairing.
4. ToolTimeoutGuard: per-tool / default cooperative deadline wrapper returning
   structured `TOOL_TIMEOUT` error payloads inside the loop instead of aborting.
5. `execute_tool_batch`: contiguous `is_concurrency_safe` parallel dispatch with
   barrier ordering for exclusive calls and model-ordered result emission.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
from typing import Any, Callable, Sequence


TOOL_TIMEOUT = "TOOL_TIMEOUT"
PRUNE_MARKER = "\n\n[... tool result middle pruned ...]\n\n"

_GENTLE_REMINDER = (
    "You are repeating the exact same tool call with identical arguments. "
    "Carefully analyze the previous result before calling again: if the task is "
    "not complete, try a different approach or different arguments instead of "
    "repeating the call."
)


def _detailed_reminder(tool_name: str, count: int, canonical_preview: str) -> str:
    return (
        "Repeated tool call detected:\n"
        f"- tool: {tool_name}\n"
        f"- consecutive_calls: {count}\n"
        f"- arguments: {canonical_preview}\n"
        "The repeated calls are not making progress. Do not call this tool with "
        "these exact arguments again. Inspect the latest result and choose a "
        "different action, different arguments, or finish the task if enough "
        "evidence has been gathered."
    )


def sort_json_value(value: Any) -> Any:
    """Recursively sort dict keys so argument objects canonicalize identically."""
    if isinstance(value, list):
        return [sort_json_value(v) for v in value]
    if isinstance(value, tuple):
        return [sort_json_value(v) for v in value]
    if isinstance(value, dict):
        return {str(k): sort_json_value(value[k]) for k in sorted(value.keys(), key=lambda x: str(x))}
    return value


def canonicalize_args(args: Any) -> str:
    """Return deterministic canonical JSON representation of tool arguments."""
    try:
        return json.dumps(sort_json_value(args), separators=(",", ":"), ensure_ascii=False)
    except Exception:
        return str(args)


def _wildcard_to_regex(pattern: str) -> re.Pattern[str]:
    escaped = re.escape(pattern).replace(r"\*", ".*")
    return re.compile(f"^{escaped}$")


def _preview_arguments(canonical: str, cap: int) -> str:
    if len(canonical) <= cap:
        return canonical
    return f"{canonical[:cap]}… (+{len(canonical) - cap} more chars)"


@dataclass(frozen=True)
class RepeatReminderNotice:
    """Advisory notice emitted when a consecutive repeat threshold is reached."""

    tool_name: str
    count: int
    tier: str  # "gentle" | "detailed"
    text: str
    summary: str


class RepeatToolReminder:
    """Advisory consecutive identical tool-call detector (never vetoes calls)."""

    def __init__(
        self,
        *,
        thresholds: Sequence[int] = (3, 5, 8),
        include: Sequence[str] = (),
        exclude: Sequence[str] = (),
        restart_count_after: Sequence[str] = (),
        arguments_preview_chars: int = 500,
    ) -> None:
        raw_t = list(thresholds)
        if not raw_t:
            raise ValueError("repeat-tool-reminder: `thresholds` must not be empty")
        for val in raw_t:
            if isinstance(val, bool) or not isinstance(val, int) or val < 2:
                raise ValueError(
                    f"repeat-tool-reminder: invalid threshold {val!r} — every threshold must be an integer >= 2"
                )
        if len(set(raw_t)) != len(raw_t):
            raise ValueError("repeat-tool-reminder: `thresholds` must not contain duplicates")
        if isinstance(arguments_preview_chars, bool) or not isinstance(arguments_preview_chars, int) or arguments_preview_chars < 1:
            raise ValueError(
                f"repeat-tool-reminder: invalid arguments_preview_chars {arguments_preview_chars!r} — must be >= 1"
            )

        self.thresholds: tuple[int, ...] = tuple(sorted(raw_t))
        self._threshold_set: frozenset[int] = frozenset(self.thresholds)
        self._include = tuple(_wildcard_to_regex(str(p)) for p in include)
        self._exclude = tuple(_wildcard_to_regex(str(p)) for p in exclude)
        self._restart = tuple(_wildcard_to_regex(str(p)) for p in restart_count_after)
        self.arguments_preview_chars = arguments_preview_chars

        self._chain_key: str | None = None
        self._chain_count: int = 0
        self.triggers: list[dict[str, Any]] = []

    def reset(self) -> None:
        """Reset consecutive repeat chain (e.g. on new user turn)."""
        self._chain_key = None
        self._chain_count = 0

    def on_user_turn(self) -> None:
        """Reset chain when user interjects or starts a new turn."""
        self.reset()

    def _is_tracked(self, tool_name: str) -> bool:
        if self._include and not any(p.match(tool_name) for p in self._include):
            return False
        if any(p.match(tool_name) for p in self._exclude):
            return False
        return True

    def observe(
        self,
        tool_name: str,
        args: Any,
        *,
        is_error: bool = False,
    ) -> RepeatReminderNotice | None:
        """Advance repeat chain for one tool execution and emit notice if at threshold."""
        if not is_error and any(p.match(tool_name) for p in self._restart):
            self.reset()
            return None
        if not self._is_tracked(tool_name):
            return None

        canonical = canonicalize_args(args)
        key = json.dumps([tool_name, canonical], ensure_ascii=False)
        if self._chain_key == key:
            self._chain_count += 1
        else:
            self._chain_key = key
            self._chain_count = 1

        if self._chain_count not in self._threshold_set:
            return None

        if self._chain_count == self.thresholds[0]:
            tier = "gentle"
            msg = _GENTLE_REMINDER
        else:
            tier = "detailed"
            msg = _detailed_reminder(
                tool_name,
                self._chain_count,
                _preview_arguments(canonical, self.arguments_preview_chars),
            )
        summary = f"{tool_name} × {self._chain_count}"
        notice = RepeatReminderNotice(
            tool_name=tool_name,
            count=self._chain_count,
            tier=tier,
            text=msg,
            summary=summary,
        )
        self.triggers.append(
            {
                "tool": tool_name,
                "count": self._chain_count,
                "tier": tier,
                "summary": summary,
            }
        )
        return notice


def encode_segment(raw: str) -> str:
    """Injective filesystem-safe path segment encoding neutralizing traversal and NUL."""
    if raw == "":
        return "~"
    if raw == ".":
        return "~002E"
    if raw == "..":
        return "~002E~002E"
    out: list[str] = []
    for ch in raw:
        code = ord(ch)
        if ch != "~" and ("A" <= ch <= "Z" or "a" <= ch <= "z" or "0" <= ch <= "9" or ch in "._-"):
            out.append(ch)
        else:
            out.append(f"~{code:04X}")
    return "".join(out)


@dataclass(frozen=True)
class SpillRef:
    spill_id: str
    locator: str
    bytes: int
    chars: int
    lines: int
    sha256: str
    retrieval_hint: str


class SpillStore:
    """Session-scoped private local storage for oversized tool results."""

    def __init__(self, root: Path | str | None = None) -> None:
        if root is None:
            self._owns_root = True
            self.root = Path(tempfile.mkdtemp(prefix="veeco-dsh-spill-")).resolve()
            os.chmod(self.root, 0o700)
        else:
            self._owns_root = False
            self.root = Path(root).resolve()
            self.root.mkdir(parents=True, exist_ok=True)
            os.chmod(self.root, 0o700)
        self._by_id: dict[str, Path] = {}

    def session_dir(self, session_id: str) -> Path:
        digest = hashlib.sha256(session_id.encode("utf-8", errors="replace")).hexdigest()[:12]
        return self.root / f"session-{digest}"

    def save_text(
        self,
        *,
        session_id: str,
        tool_name: str,
        call_id: str,
        content: str,
    ) -> SpillRef:
        sdir = self.session_dir(session_id)
        sdir.mkdir(parents=True, exist_ok=True)
        os.chmod(sdir, 0o700)
        rand = secrets.token_hex(6)
        spill_id = f"spill_{rand}"
        filename = f"{rand}-{encode_segment(tool_name or 'tool')}.txt"
        path = (sdir / filename).resolve()
        if not path.is_relative_to(sdir.resolve()):
            raise ValueError(f"Spill path escaped session directory: {path}")
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(content)
        except Exception:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        self._by_id[spill_id] = path
        self._by_id[str(path)] = path
        encoded_bytes = len(content.encode("utf-8", errors="replace"))
        sha = hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()
        return SpillRef(
            spill_id=spill_id,
            locator=str(path),
            bytes=encoded_bytes,
            chars=len(content),
            lines=content.count("\n") + (1 if content else 0),
            sha256=sha,
            retrieval_hint=(
                f'Use read_spill_slice(locator="{path}", offset_chars=..., limit_chars=..., query=...) to inspect.'
            ),
        )

    def resolve_locator(self, locator: str) -> Path:
        raw = str(locator or "").strip()
        if not raw:
            raise ValueError("Spill locator must not be empty")
        if raw in self._by_id:
            cand = self._by_id[raw]
        else:
            cand = Path(raw).resolve()
        if not cand.is_relative_to(self.root):
            raise ValueError(f"Spill locator outside spill root: {locator}")
        if not cand.is_file():
            raise FileNotFoundError(f"Spill file not found: {locator}")
        return cand

    def read_slice(
        self,
        locator: str,
        *,
        offset_chars: int = 0,
        limit_chars: int = 4000,
        query: str = "",
    ) -> dict[str, Any]:
        """Read a bounded slice or grep matching lines from a spilled file."""
        try:
            path = self.resolve_locator(locator)
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        text = path.read_text(encoding="utf-8", errors="replace")
        total_chars = len(text)
        off = max(0, min(int(offset_chars or 0), total_chars))
        lim = max(1, min(int(limit_chars or 4000), 16000))
        q = str(query or "").strip()
        if q:
            matches: list[dict[str, Any]] = []
            q_low = q.lower()
            text_low = text.lower()
            search_from = 0
            while len(matches) < 20:
                pos = text_low.find(q_low, search_from)
                if pos < 0:
                    break
                lineno = text.count("\n", 0, pos) + 1
                win_start = max(0, pos - 160)
                win_end = min(total_chars, pos + len(q) + 320)
                matches.append(
                    {
                        "line": lineno,
                        "offset_chars": pos,
                        "window_start_chars": win_start,
                        "snippet": text[win_start:win_end],
                    }
                )
                search_from = pos + max(1, len(q))
            return {
                "ok": True,
                "locator": str(path),
                "total_chars": total_chars,
                "query": q,
                "match_count": len(matches),
                "matches": matches,
            }
        chunk = text[off : off + lim]
        return {
            "ok": True,
            "locator": str(path),
            "total_chars": total_chars,
            "offset_chars": off,
            "returned_chars": len(chunk),
            "has_more": (off + len(chunk)) < total_chars,
            "next_offset_chars": off + len(chunk),
            "content": chunk,
        }


@dataclass(frozen=True)
class SpillOutcome:
    spilled: bool
    content: str
    ref: SpillRef | None = None
    omitted_bytes: int = 0
    omitted_chars: int = 0


class SpillPolicy:
    """Bounds oversized tool outputs into recoverable SpillStore files with head/tail preview."""

    def __init__(
        self,
        *,
        max_inline_chars: int = 4096,
        exclude_tools: Sequence[str] = ("read_spill_slice",),
    ) -> None:
        if isinstance(max_inline_chars, bool) or not isinstance(max_inline_chars, int) or max_inline_chars < 0:
            raise ValueError(f"spill-policy: max_inline_chars must be a non-negative integer (got {max_inline_chars!r})")
        self.max_inline_chars = max_inline_chars
        self.exclude_tools = frozenset(exclude_tools)
        self.spills: list[dict[str, Any]] = []

    def maybe_spill(
        self,
        store: SpillStore | None,
        *,
        session_id: str,
        tool_name: str,
        call_id: str,
        content: str,
    ) -> SpillOutcome:
        if store is None or tool_name in self.exclude_tools or len(content) <= self.max_inline_chars:
            return SpillOutcome(spilled=False, content=content)

        ref = store.save_text(session_id=session_id, tool_name=tool_name, call_id=call_id, content=content)
        gap = "\n\n[...]\n\n"
        worst_notice = (
            f"(Omitted {ref.bytes} bytes. Full formatted result stored at: {ref.locator}. "
            f"{ref.retrieval_hint})"
        )
        reserved = len(gap) + len("\n\n") + len(worst_notice)
        if len(worst_notice) > self.max_inline_chars:
            # Budget smaller than notice itself: emit notice only without blowing budget
            self.spills.append({"tool": tool_name, "call_id": call_id, "locator": ref.locator, "bytes": ref.bytes})
            return SpillOutcome(
                spilled=True,
                content=worst_notice,
                ref=ref,
                omitted_bytes=ref.bytes,
                omitted_chars=ref.chars,
            )

        avail = max(0, self.max_inline_chars - reserved)
        head_len = (avail + 1) // 2
        tail_len = avail // 2
        head = content[:head_len] if head_len > 0 else ""
        tail = content[len(content) - tail_len :] if tail_len > 0 else ""
        omitted_bytes = max(
            0,
            ref.bytes
            - len(head.encode("utf-8", errors="replace"))
            - len(tail.encode("utf-8", errors="replace")),
        )
        omitted_chars = max(0, ref.chars - len(head) - len(tail))
        notice = (
            f"(Omitted {omitted_bytes} bytes. Full formatted result stored at: {ref.locator}. "
            f"{ref.retrieval_hint})"
        )
        if not head and not tail:
            rendered = notice
        else:
            rendered = f"{head}{gap}{tail}\n\n{notice}"
        self.spills.append(
            {
                "tool": tool_name,
                "call_id": call_id,
                "locator": ref.locator,
                "bytes": ref.bytes,
                "omitted_bytes": omitted_bytes,
            }
        )
        return SpillOutcome(
            spilled=True,
            content=rendered,
            ref=ref,
            omitted_bytes=omitted_bytes,
            omitted_chars=omitted_chars,
        )


def make_read_spill_slice_spec():
    """Return a ToolSpec-compatible descriptor for `read_spill_slice`."""
    from . import brain_harness

    return brain_harness.ToolSpec(
        name="read_spill_slice",
        description=(
            "Read a character slice or search matching lines inside an out-of-band spilled tool result file."
        ),
        parameters={
            "type": "object",
            "properties": {
                "locator": {"type": "string", "description": "Exact locator path returned in the spill notice."},
                "offset_chars": {"type": "integer", "minimum": 0, "description": "Starting character offset (default 0)."},
                "limit_chars": {"type": "integer", "minimum": 1, "maximum": 16000, "description": "Max characters to read (default 4000)."},
                "query": {"type": "string", "description": "Optional case-insensitive substring to locate matching lines + offsets."},
            },
            "required": ["locator"],
        },
        mutating=False,
        terminal=False,
    )


@dataclass
class PruneReport:
    pruned_indices: list[int] = field(default_factory=list)
    chars_before: int = 0
    chars_after: int = 0
    chars_removed: int = 0
    estimated_tokens_saved: int = 0
    prefix_mutated: bool = False


class ToolResultPruner:
    """Deterministic head/middle/tail pruner with shadow-price accounting and pairing safety."""

    def __init__(
        self,
        *,
        threshold_chars: int = 8192,
        head_chars: int = 4096,
        tail_chars: int = 1024,
        prune_marker: str = PRUNE_MARKER,
    ) -> None:
        for nm, val, min_v in (
            ("threshold_chars", threshold_chars, 1),
            ("head_chars", head_chars, 0),
            ("tail_chars", tail_chars, 0),
        ):
            if isinstance(val, bool) or not isinstance(val, int) or val < min_v:
                raise ValueError(f"ToolResultPruneConfig: {nm} ({val!r}) must be an int >= {min_v}")
        emitted = head_chars + len(prune_marker) + tail_chars
        if emitted > threshold_chars:
            raise ValueError(
                f"ToolResultPruneConfig: head_chars + marker + tail_chars ({emitted}) "
                f"must be at most threshold_chars ({threshold_chars})"
            )
        self.threshold_chars = threshold_chars
        self.head_chars = head_chars
        self.tail_chars = tail_chars
        self.prune_marker = prune_marker
        self.history: list[PruneReport] = []

    def prune_text(self, text: str) -> str | None:
        """Replace middle of over-threshold text; return None when within threshold."""
        if len(text) <= self.threshold_chars:
            return None
        head = text[: self.head_chars] if self.head_chars > 0 else ""
        tail = text[len(text) - self.tail_chars :] if self.tail_chars > 0 else ""
        pruned = f"{head}{self.prune_marker}{tail}"
        if len(pruned) > self.threshold_chars or len(pruned) >= len(text):
            raise RuntimeError("tool-result prune: replacement must be smaller and within threshold")
        return pruned

    def prune_messages(
        self,
        messages: list[dict[str, Any]],
        *,
        keep_recent_tool_messages: int = 0,
    ) -> PruneReport:
        """Prune historical tool-result messages in place while preserving call/response pairing."""
        tool_indices = [
            idx
            for idx, msg in enumerate(messages)
            if isinstance(msg, dict)
            and (
                msg.get("role") == "tool"
                or (
                    msg.get("role") == "user"
                    and isinstance(msg.get("content"), str)
                    and msg["content"].startswith("Observations:\n")
                )
            )
        ]
        if keep_recent_tool_messages > 0 and len(tool_indices) > keep_recent_tool_messages:
            candidates = tool_indices[:-keep_recent_tool_messages]
        elif keep_recent_tool_messages > 0:
            candidates = []
        else:
            candidates = tool_indices

        report = PruneReport()
        for idx in candidates:
            raw = messages[idx].get("content")
            if not isinstance(raw, str):
                continue
            pruned = self.prune_text(raw)
            if pruned is None:
                continue
            cb = len(raw)
            ca = len(pruned)
            messages[idx] = {**messages[idx], "content": pruned}
            report.pruned_indices.append(idx)
            report.chars_before += cb
            report.chars_after += ca
            report.chars_removed += cb - ca
            report.prefix_mutated = True
        report.estimated_tokens_saved = report.chars_removed // 4
        if report.pruned_indices:
            self.history.append(report)
        return report


class ToolTimeoutGuard:
    """Per-tool cooperative deadline guard returning structured TOOL_TIMEOUT errors."""

    def __init__(
        self,
        *,
        default_timeout_sec: float | None = None,
        per_tool_timeout_sec: dict[str, float] | None = None,
    ) -> None:
        self.default_timeout_sec = default_timeout_sec
        self.per_tool_timeout_sec = dict(per_tool_timeout_sec or {})
        self.timeouts: list[dict[str, Any]] = []

    def timeout_for(self, tool_name: str) -> float | None:
        if tool_name in self.per_tool_timeout_sec:
            return self.per_tool_timeout_sec[tool_name]
        return self.default_timeout_sec

    def execute(
        self,
        tool_name: str,
        fn: Callable[[], dict[str, Any]],
        *,
        timeout_sec: float | None = None,
    ) -> dict[str, Any]:
        eff = self.timeout_for(tool_name) if timeout_sec is None else timeout_sec
        if eff is None or eff <= 0:
            try:
                return fn()
            except TimeoutError:
                return self._timeout_payload(tool_name, 0.0)
        pool = ThreadPoolExecutor(max_workers=1)
        try:
            fut = pool.submit(fn)
            try:
                return fut.result(timeout=float(eff))
            except (FutureTimeoutError, TimeoutError):
                return self._timeout_payload(tool_name, float(eff))
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _timeout_payload(self, tool_name: str, timeout_sec: float) -> dict[str, Any]:
        ms = int(round(timeout_sec * 1000))
        msg = (
            f"Error: tool call `{tool_name}` timed out after {ms}ms"
            if ms > 0
            else f"Error: tool call `{tool_name}` timed out"
        )
        self.timeouts.append({"tool": tool_name, "timeout_ms": ms, "code": TOOL_TIMEOUT})
        return {
            "ok": False,
            "isError": True,
            "error": {
                "name": "ToolTimeoutError",
                "code": TOOL_TIMEOUT,
                "message": msg,
            },
        }


def execute_tool_batch(
    calls: Sequence[Any],
    *,
    is_concurrency_safe: Callable[[Any], bool],
    execute_fn: Callable[[Any], Any],
    max_parallel: int = 10,
) -> list[Any]:
    """Run contiguous concurrency-safe calls in parallel; exclusive calls form barriers.

    Results are always returned in the exact caller/model order.
    """
    if max_parallel < 1:
        raise ValueError("max_parallel must be >= 1")
    n = len(calls)
    if n == 0:
        return []
    results: list[Any] = [None] * n
    idx = 0
    while idx < n:
        if not is_concurrency_safe(calls[idx]):
            results[idx] = execute_fn(calls[idx])
            idx += 1
            continue
        end = idx + 1
        while end < n and is_concurrency_safe(calls[end]):
            end += 1
        if end - idx == 1 or max_parallel == 1:
            for k in range(idx, end):
                results[k] = execute_fn(calls[k])
        else:
            workers = min(max_parallel, end - idx)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = {k: pool.submit(execute_fn, calls[k]) for k in range(idx, end)}
                for k in range(idx, end):
                    results[k] = futs[k].result()
        idx = end
    return results


@dataclass
class DshRuntimeConfig:
    """Opt-in runtime guard configuration attached to NativeToolLoopBackend."""

    repeat_reminder: RepeatToolReminder | None = None
    spill_store: SpillStore | None = None
    spill_policy: SpillPolicy | None = None
    result_pruner: ToolResultPruner | None = None
    timeout_guard: ToolTimeoutGuard | None = None
    enable_parallel_reads: bool = False
    concurrency_safe_tools: frozenset[str] = field(default_factory=frozenset)
    session_id: str = "default"
    prune_keep_recent: int = 0
    max_parallel_tools: int = 8
