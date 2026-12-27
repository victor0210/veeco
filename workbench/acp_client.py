"""Persistent Agent Client Protocol (ACP) stdio client pool for warm Antigravity execution."""
from __future__ import annotations

import atexit
import collections
import contextlib
import json
import os
import queue
import re
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .store import Problem


class AcpUnavailableError(RuntimeError):
    """Raised when the target binary does not support ACP or fails initial handshake."""


_ACP_INLINE_FATAL_RE = re.compile(
    r"^\s*⚠\s*(?:"
    r"failed to construct executor:[^\n]*"
    r"|There was a network issue connecting to the server[^\n]*"
    r")\s*$",
    re.IGNORECASE,
)


_LIGHT_MODEL = "gemini-4-hydrogen-low"


class _ImageModelRejected(Problem):
    """Explicit pre-output rejection of image input on a tool-free turn."""

    def __init__(self, fallback: str):
        super().__init__("当前轻量模型不支持图片输入")
        self.fallback = fallback


def _accepts_images(entry: dict) -> bool:
    # Some ACP servers only advertise a model ID. Unknown means try the actual image.
    if entry.get("supportsVision") is False or entry.get("supportsImages") is False:
        return False
    modalities = entry.get("inputModalities")
    if isinstance(modalities, list) and modalities and all(isinstance(m, str) for m in modalities):
        return "image" in {m.lower() for m in modalities}
    return True


def _image_rejected(error: dict) -> bool:
    # Inspect RPC errors only. Neither assistant prose nor malformed image data can trigger replay.
    data = error.get("data")
    codes = [error.get("code")]
    if isinstance(data, dict):
        codes.extend([data.get("code"), data.get("reason")])
    if any(str(code).lower() in ("model_does_not_support_images", "image_input_not_supported",
                                 "unsupported_image_input", "vision_not_supported") for code in codes):
        return True
    return bool(re.fullmatch(
        r"(?:this |the )?model(?: [\w.-]+)? (?:does not|doesn't) support (?:image inputs?|images|vision)"
        r"|(?:image inputs?|images|vision) (?:is |are )?not supported (?:by|for) (?:this |the )?model(?: [\w.-]+)?",
        str(error.get("message") or "").strip().rstrip("."), re.I,
    ))


class _AcpRetryablePreToolError(Problem):
    """Raised when a warm ACP worker fails with an inline fatal banner before executing any tools."""


class _AcpResumeFallbackError(Problem):
    """Raised when a resumed ACP session fails before tool execution so caller can retry fresh."""


def is_agy_acp_enabled() -> bool:
    raw = (os.getenv("APLIOT_AGY_ACP") or "1").strip().lower()
    if raw in ("0", "false", "off", "no"):
        return False
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return False
    return True


# Keep at most one bootstrapped quick sandbox past the normal 15 minute TTL.
_ROUTER_IDLE_SEC = 2 * 60 * 60
_WARMUP_JOIN_SEC = 8.0


def _idle_ttl_sec() -> float:
    raw = (os.getenv("APLIOT_AGY_ACP_IDLE_SEC") or "900").strip()
    try:
        v = float(raw)
        return max(30.0, v) if v > 0 else 900.0
    except ValueError:
        return 900.0


def _normalize_acp_usage(
    raw_usage: dict | None,
    *,
    context_tokens: int = 0,
    context_window: int = 0,
) -> dict | None:
    ctx_tok = max(0, int(context_tokens or 0))
    ctx_win = max(0, int(context_window or 0))
    if not isinstance(raw_usage, dict) or not raw_usage:
        if ctx_tok > 0:
            return {
                "input_tokens": ctx_tok,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "total_tokens": ctx_tok,
                "cache_reported": False,
                "context_tokens": ctx_tok,
                "context_window": ctx_win,
                "estimated": False,
            }
        return None
    in_tok = max(0, int(raw_usage.get("inputTokens") or raw_usage.get("input_tokens") or 0))
    out_tok = max(0, int(raw_usage.get("outputTokens") or raw_usage.get("output_tokens") or 0))
    cr_tok = max(0, int(raw_usage.get("cachedReadTokens") or raw_usage.get("cache_read_tokens") or 0))
    cw_tok = max(0, int(raw_usage.get("cachedWriteTokens") or raw_usage.get("cache_write_tokens") or 0))
    tot_tok = max(0, int(raw_usage.get("totalTokens") or raw_usage.get("total_tokens") or (in_tok + out_tok + cr_tok + cw_tok)))
    if not (in_tok or out_tok or cr_tok or cw_tok or tot_tok or ctx_tok):
        return None
    cache_reported = any(
        k in raw_usage
        for k in ("cachedReadTokens", "cachedWriteTokens", "cache_read_tokens", "cache_write_tokens")
    )
    # Single-call fallback when usage_update wasn't emitted: safe only when no multi-step cache accumulation occurred
    if ctx_tok <= 0 and cr_tok == 0 and cw_tok == 0:
        ctx_tok = max(in_tok + out_tok, tot_tok)
    return {
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cache_read_tokens": cr_tok,
        "cache_write_tokens": cw_tok,
        "total_tokens": tot_tok,
        "cache_reported": bool(cache_reported),
        "context_tokens": ctx_tok,
        "context_window": ctx_win,
        "estimated": False,
    }


def _shorten_cwd(raw_cwd: str) -> str:
    s = str(raw_cwd or "").strip()
    if not s:
        return ""
    home = str(Path.home())
    if s.startswith(home):
        s = "~" + s[len(home):]
    parts = [p for p in s.split("/") if p]
    if len(parts) > 3:
        prefix = "~/" if s.startswith("~") else "/"
        return f"{prefix}.../{parts[-2]}/{parts[-1]}"
    return s


def _extract_tool_output_text(upd: dict) -> str:
    chunks: list[str] = []
    raw_out = upd.get("rawOutput")
    if isinstance(raw_out, str) and raw_out.strip():
        chunks.append(raw_out.strip())
    elif isinstance(raw_out, dict):
        for k in ("output", "stdout", "text", "content", "result"):
            v = raw_out.get(k)
            if isinstance(v, str) and v.strip():
                chunks.append(v.strip())
                break
    content = upd.get("content")
    if not chunks and isinstance(content, list):
        for blk in content:
            if not isinstance(blk, dict):
                continue
            btype = str(blk.get("type") or "").lower()
            if btype == "content" and isinstance(blk.get("content"), dict):
                txt = str(blk["content"].get("text") or "").strip()
                if txt:
                    chunks.append(txt)
            elif btype == "text":
                txt = str(blk.get("text") or "").strip()
                if txt:
                    chunks.append(txt)
    out = "\n".join(chunks).strip()
    if len(out) > 1600:
        out = out[:1597].rstrip() + "…"
    return out


def _extract_tool_diff_stats(upd: dict, raw_in: dict) -> tuple[int, int]:
    added = 0
    removed = 0
    content = upd.get("content")
    if isinstance(content, list):
        for blk in content:
            if isinstance(blk, dict) and str(blk.get("type") or "").lower() == "diff":
                old_t = str(blk.get("oldText") or "")
                new_t = str(blk.get("newText") or "")
                old_lines = old_t.splitlines() if old_t else []
                new_lines = new_t.splitlines() if new_t else []
                if old_lines or new_lines:
                    common = min(len(old_lines), len(new_lines))
                    # Quick line-level delta approximation matching edit summaries
                    diff_add = max(0, len(new_lines) - len(old_lines))
                    diff_del = max(0, len(old_lines) - len(new_lines))
                    changed = sum(1 for idx in range(common) if old_lines[idx] != new_lines[idx])
                    added += diff_add + changed
                    removed += diff_del + changed
    if not (added or removed) and isinstance(raw_in, dict):
        tgt = raw_in.get("Target") or raw_in.get("old_string") or raw_in.get("oldText")
        rep = raw_in.get("Replacement") or raw_in.get("new_string") or raw_in.get("newText")
        if isinstance(tgt, str) and isinstance(rep, str):
            ol = tgt.splitlines()
            nl = rep.splitlines()
            added = max(0, len(nl) - len(ol)) + sum(1 for a, b in zip(ol, nl) if a != b)
            removed = max(0, len(ol) - len(nl)) + sum(1 for a, b in zip(ol, nl) if a != b)
    return added, removed


def _unwrap_acp_arg(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    s = value.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "[" and s[-1] == "]") or (s[0] == "{" and s[-1] == "}")):
        try:
            return json.loads(s)
        except (ValueError, TypeError):
            return value
    return value


def _extract_tool_event(upd: dict) -> dict:
    call_id = str(upd.get("toolCallId") or upd.get("id") or "").strip()[:64]
    raw_title = str(upd.get("title") or upd.get("name") or upd.get("toolName") or "").strip()
    title = re.sub(r"^Run\s+", "", raw_title, flags=re.I).strip() if raw_title else ""
    kind = str(upd.get("kind") or "").strip()
    status = str(upd.get("status") or "").strip().lower()
    is_done = status in ("completed", "done", "failed", "error", "cancelled")
    ok = status not in ("failed", "error", "cancelled")
    raw_in = upd.get("rawInput") if isinstance(upd.get("rawInput"), dict) else {}

    cmd = str(_unwrap_acp_arg(raw_in.get("CommandLine") or raw_in.get("command") or raw_in.get("cmd")) or "").strip()[:600]
    cwd = _shorten_cwd(str(_unwrap_acp_arg(raw_in.get("Cwd") or raw_in.get("cwd")) or ""))[:120]
    fpath = str(_unwrap_acp_arg(raw_in.get("Path") or raw_in.get("path") or raw_in.get("file_path")) or "").strip()
    line_range = ""
    locs = upd.get("locations")
    if isinstance(locs, list) and locs and isinstance(locs[0], dict):
        loc0 = locs[0]
        if not fpath:
            fpath = str(loc0.get("path") or "").strip()
        ln = loc0.get("line")
        if isinstance(ln, int) and ln > 0:
            line_range = f"#L{ln}"
    if not line_range:
        s_ln = raw_in.get("StartLine") or raw_in.get("start_line")
        e_ln = raw_in.get("EndLine") or raw_in.get("end_line")
        if isinstance(s_ln, int) and s_ln > 0:
            line_range = f"#L{s_ln}-{e_ln}" if isinstance(e_ln, int) and e_ln >= s_ln else f"#L{s_ln}"
    added, removed = _extract_tool_diff_stats(upd, raw_in)
    output = _extract_tool_output_text(upd) if is_done else ""

    prefix = "正在执行" if status in ("", "pending", "in_progress") else ("已完成" if status in ("completed", "done") else status)
    low_t = title.lower()
    extra_meta: dict[str, Any] = {}
    if low_t == "update_steps":
        raw_steps = _unwrap_acp_arg(raw_in.get("steps"))
        clean_steps: list[dict[str, str]] = []
        if isinstance(raw_steps, list):
            for st_it in raw_steps[:16]:
                if isinstance(st_it, dict) and str(st_it.get("title") or "").strip():
                    clean_steps.append({
                        "title": str(st_it["title"]).strip()[:120],
                        "status": str(st_it.get("status") or "pending").strip().lower(),
                    })
        if clean_steps:
            extra_meta["todo_steps"] = clean_steps
        title = "update_steps"
        label = f"{prefix}：更新执行清单"
    elif low_t == "update_focus":
        foc = str(_unwrap_acp_arg(raw_in.get("focus")) or "").strip()
        label = f"{prefix}：{foc[:72]}" if foc else f"{prefix}：更新当前焦点"
    elif low_t == "define_subagent":
        sub_nm = str(_unwrap_acp_arg(raw_in.get("Name")) or "").strip()
        label = f"{prefix}：定义子 Agent · {sub_nm[:40]}" if sub_nm else f"{prefix}：定义子 Agent"
        extra_meta["has_subagents"] = True
    elif low_t == "invoke_subagent":
        sub_role = str(_unwrap_acp_arg(raw_in.get("Role")) or "").strip()
        sub_type = str(_unwrap_acp_arg(raw_in.get("TypeName")) or "").strip()
        conv_id = ""
        if output:
            m_cid = re.search(r'"conversationId"\s*:\s*"([0-9a-f-]{36})"', output, re.I)
            if m_cid:
                conv_id = m_cid.group(1)
        label = f"{prefix}：启动子 Agent · {(sub_role or sub_type)[:48]}" if (sub_role or sub_type) else f"{prefix}：启动子 Agent"
        extra_meta["has_subagents"] = True
        if conv_id:
            extra_meta["subagent_id"] = conv_id
        if sub_role:
            extra_meta["subagent_role"] = sub_role[:64]
        if sub_type:
            extra_meta["subagent_type"] = sub_type[:40]
    elif low_t == "send_message":
        rec = str(_unwrap_acp_arg(raw_in.get("Recipient")) or "").strip()
        label = f"{prefix}：向子 Agent 发送协作消息"
        extra_meta["has_subagents"] = True
        if rec:
            extra_meta["subagent_id"] = rec[:64]
    elif low_t == "manage_subagents":
        act = str(_unwrap_acp_arg(raw_in.get("Action")) or "").strip().lower()
        label = f"{prefix}：{'回收子 Agent 实例' if 'kill' in act else '核对子 Agent 状态'}"
        extra_meta["has_subagents"] = True
    elif title:
        label = f"{prefix}：{title[:120]}"
    elif kind:
        label = f"调用工具：{kind[:80]}"
    else:
        label = ""
    return {
        "call_id": call_id,
        "title": title[:120],
        "kind": kind[:32],
        "status": status,
        "is_done": is_done,
        "ok": ok,
        "label": label,
        "cmd": cmd,
        "cwd": cwd,
        "output": output,
        "path": fpath[:240],
        "range": line_range[:32],
        "added": added,
        "removed": removed,
        **extra_meta,
    }


def _extract_tool_label(upd: dict) -> str:
    return _extract_tool_event(upd)["label"]


_COLD_SESSION_BOOT_LOCK = threading.Lock()


class _AcpWorker:
    """Single long-lived `agy acp` stdio process with threaded JSON-RPC reader."""

    def __init__(
        self,
        agy_bin: str,
        mode_key: str,
        *,
        full_local: bool,
        env: dict[str, str],
        include_default_customizations: bool = True,
    ):
        self.agy_bin = agy_bin
        self.mode_key = mode_key
        self.full_local = full_local
        self.include_default_customizations = bool(include_default_customizations)
        self.env = dict(env)
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self._msg_q: queue.Queue = queue.Queue()
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=40)
        self._stderr_thread: threading.Thread | None = None
        self._req_id = 0
        self._initialized = False
        self._mcp_booted = False
        self._last_used = 0.0
        self._router_standby = False
        self._warming_until = 0.0
        self._agent_info: dict[str, Any] = {}
        self._open_session_id: str = ""
        self._last_session_meta: dict[str, Any] = {}
        self._write_lock = threading.Lock()

    @contextlib.contextmanager
    def _cold_session_boot_guard(self, timeout: float = 15.0):
        """Serialize only the first session creation on a cold `agy acp` process.

        `agy acp` writes `~/.gemini/antigravity-cli/mcp/<server>/<tool>.json.tmp` without random
        suffixes during its initial MCP bootstrap; serializing cold workers avoids `.tmp` rename
        races and remote HTTP MCP handshake bursts while keeping warm workers completely lock-free.
        """
        if self._mcp_booted:
            yield
            return
        acquired = _COLD_SESSION_BOOT_LOCK.acquire(timeout=max(0.5, float(timeout or 15.0)))
        try:
            yield
        finally:
            if acquired:
                _COLD_SESSION_BOOT_LOCK.release()

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None and self._initialized

    def is_expired(self) -> bool:
        if not self.is_alive():
            return True
        ttl = _idle_ttl_sec()
        if (self._router_standby and not self._open_session_id and self._mcp_booted
                and not (os.getenv("APLIOT_AGY_ACP_IDLE_SEC") or "").strip()):
            ttl = _ROUTER_IDLE_SEC
        return (time.monotonic() - self._last_used) > ttl

    def close(self) -> None:
        proc = self.proc
        self.proc = None
        self._router_standby = False
        self._initialized = False
        self._mcp_booted = False
        self._open_session_id = ""
        self._last_session_meta = {}
        if proc is not None:
            if proc.poll() is None:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                except OSError:
                    pass
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except OSError:
                    try:
                        proc.terminate()
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=2)
                except Exception:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        try:
                            proc.kill()
                        except OSError:
                            pass
                    try:
                        proc.wait(timeout=1)
                    except Exception:
                        pass
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except OSError:
                        pass

    def _stderr_summary(self) -> str:
        # Only fixed categories cross the provider boundary. Regex redaction alone
        # cannot guarantee that arbitrary stderr does not contain private payloads.
        raw = "\n".join(self._stderr_tail)
        if not raw.strip():
            return ""
        categories = []
        for code in (401, 403, 421, 426, 429, 500, 502, 503, 504):
            if re.search(rf"(?:HTTP\s+|status(?:_code)?[=: ]+|error\s+code[=: ]+|\()({code})\b", raw, re.I):
                categories.append(f"HTTP {code}")
        if "include-default-customizations" in raw and "flags provided but not defined" in raw:
            categories.append("flags provided but not defined: -include-default-customizations")
        return "；".join(categories) or "提供方标准错误输出存在（原文未披露）"

    def _manual_recovery_problem(self, *, stop_reason="", saw_tool=False, thought_events=0,
                                 tool_events=0, completed_events=0, elapsed_ms=0, timeout=False) -> Problem:
        # Never label an absent/partial tool event as evidence that nothing changed.
        known_reasons = {"end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled"}
        stop = stop_reason if stop_reason in known_reasons else ("unknown" if stop_reason else "empty")
        err_hint = self._stderr_summary()
        provider_hint = f"；提供方诊断：{err_hint}" if err_hint else ""
        return Problem(
            "ACP 需人工恢复：" + ("执行超时" if timeout else "未返回文本输出")
            + f"（stopReason={stop}；{max(0, elapsed_ms)}ms；思考事件={thought_events}；"
            + f"工具事件={tool_events}；结束状态事件={completed_events}；"
            + ("已观察到工具活动" if saw_tool else "未收到工具活动事件")
            + f"）{provider_hint}。实际副作用尚未核实，已保留阶段产物与计划；请检查现场，再明确恢复原节点或停止运行。",
            504 if timeout else 502,
        )

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _send(self, payload: dict) -> None:
        proc = self.proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise RuntimeError("ACP 进程已退出")
        raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with self._write_lock:
            proc.stdin.write(raw)
            proc.stdin.flush()

    def _drain_queue(self) -> None:
        while True:
            try:
                self._msg_q.get_nowait()
            except queue.Empty:
                break

    def _start_threads(self, proc: subprocess.Popen) -> None:
        q = self._msg_q
        err_tail = self._stderr_tail

        def _read_stdout():
            try:
                assert proc.stdout is not None
                for raw in proc.stdout:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    q.put(("msg", msg))
            except Exception as exc:
                q.put(("err", str(exc)))
            finally:
                q.put(("eof", None))

        def _read_stderr():
            try:
                assert proc.stderr is not None
                for raw in proc.stderr:
                    line = raw.decode("utf-8", "replace").strip()
                    if line:
                        err_tail.append(line[:240])
            except Exception:
                pass

        threading.Thread(target=_read_stdout, daemon=True, name=f"veeco-acp-out-{self.mode_key}").start()
        err_thread = threading.Thread(target=_read_stderr, daemon=True, name=f"veeco-acp-err-{self.mode_key}")
        self._stderr_thread = err_thread
        err_thread.start()

    def ensure_started(
        self,
        *,
        init_timeout: float = 20.0,
        still_owned: Callable[[], bool] | None = None,
    ) -> tuple[bool, int]:
        """Ensure warm process is initialized. Returns (was_warm, init_ms)."""
        if self.is_alive() and not self.is_expired():
            return True, 0
        self.close()
        self._msg_q = queue.Queue()
        self._stderr_tail.clear()
        self._stderr_thread = None
        self._req_id = 0
        args = [self.agy_bin, "acp", "--disable-telemetry"]
        if self.full_local:
            args.append("--dangerously-skip-permissions")
        else:
            args.append("--sandbox")
        if not self.include_default_customizations:
            args.append("--include-default-customizations=false")
        t0 = time.monotonic()
        try:
            proc = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.env,
                start_new_session=True,
            )
        except OSError as exc:
            raise AcpUnavailableError(f"无法启动 ACP 进程：{exc}") from exc
        self.proc = proc
        self._start_threads(proc)
        try:
            rid = self._next_id()
            self._send({
                "jsonrpc": "2.0",
                "id": rid,
                "method": "initialize",
                "params": {
                    "protocolVersion": 1,
                    "clientCapabilities": {},
                    "clientInfo": {"name": "veeco", "version": "1.0.0"},
                },
            })
            resp = self._wait_response(
                rid,
                timeout=init_timeout,
                still_owned=still_owned,
                allow_abort=(still_owned is not None),
            )
            if "error" in resp:
                err_msg = str((resp.get("error") or {}).get("message") or resp.get("error"))
                raise AcpUnavailableError(f"ACP initialize 失败：{err_msg}")
            self._agent_info = (resp.get("result") or {}).get("agentInfo") or {}
            self._initialized = True
            self._last_used = time.monotonic()
            return False, int((time.monotonic() - t0) * 1000)
        except Exception as exc:
            err_thread = self._stderr_thread
            self.close()
            if err_thread is not None:
                err_thread.join(timeout=0.3)
            self._stderr_thread = None
            detail = self._stderr_summary()
            if (
                not self.include_default_customizations
                and "include-default-customizations" in f"{exc} {detail}".lower()
            ):
                self.include_default_customizations = True
                return self.ensure_started(init_timeout=init_timeout, still_owned=still_owned)
            if isinstance(exc, (AcpUnavailableError, Problem)):
                raise
            raise AcpUnavailableError(f"ACP 初始化异常：{exc}" + (f" ({detail})" if detail else "")) from exc

    def _handle_server_request(self, msg: dict, *, allow_tools: bool) -> None:
        rid = msg.get("id")
        method = str(msg.get("method") or "")
        params = msg.get("params") or {}
        if method == "session/request_permission":
            options = params.get("options") if isinstance(params.get("options"), list) else []
            chosen = ""
            if allow_tools:
                for opt in options:
                    if isinstance(opt, dict) and str(opt.get("kind") or "") in ("allow_always", "allow_once"):
                        chosen = str(opt.get("optionId") or "")
                        break
                if not chosen and options and isinstance(options[0], dict):
                    chosen = str(options[0].get("optionId") or "allow_once")
                self._send({"jsonrpc": "2.0", "id": rid, "result": {"outcome": {"outcome": "selected", "optionId": chosen or "allow_once"}}})
            else:
                self._send({"jsonrpc": "2.0", "id": rid, "result": {"outcome": {"outcome": "cancelled"}}})
            return
        self._send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Unsupported client method: {method}"}})

    def _wait_response(
        self,
        req_id: int,
        *,
        timeout: float = 30.0,
        idle_timeout: float = 0.0,
        still_owned: Callable[[], bool] | None = None,
        on_notification: Callable[[dict], None] | None = None,
        allow_tools: bool = False,
        allow_abort: bool = True,
        session_id: str = "",
    ) -> dict:
        t_start = time.monotonic()
        last_activity = t_start
        while True:
            now_mono = time.monotonic()
            if timeout > 0 and (now_mono - t_start) > timeout:
                if session_id:
                    self.send_cancel(session_id)
                raise TimeoutError(f"ACP 请求超时 ({int(timeout)}s)")
            if idle_timeout > 0 and (now_mono - last_activity) > idle_timeout:
                if session_id:
                    self.send_cancel(session_id)
                idle_mins = max(1, round(idle_timeout / 60))
                raise Problem(f"antigravity (ACP) 连续 {idle_mins} 分钟无输出或进展，已中止并释放工位")
            if allow_abort and still_owned is not None and not still_owned():
                if session_id:
                    self.send_cancel(session_id)
                raise Problem("任务已暂停或领取失效", 409)
            try:
                kind, payload = self._msg_q.get(timeout=0.5)
            except queue.Empty:
                if self.proc is None or self.proc.poll() is not None:
                    detail = self._stderr_summary()
                    raise RuntimeError("ACP 进程意外退出" + (f"：{detail}" if detail else ""))
                continue
            if kind == "eof":
                detail = self._stderr_summary()
                raise RuntimeError("ACP 连接关闭" + (f"：{detail}" if detail else ""))
            if kind == "err":
                raise RuntimeError(f"ACP 读取异常：{payload}")
            msg = payload
            last_activity = time.monotonic()
            if "id" in msg and msg["id"] == req_id and ("result" in msg or "error" in msg):
                return msg
            if "id" in msg and "method" in msg:
                req_sid = str(((msg.get("params") or {}).get("sessionId")) or "")
                eff_allow_tools = allow_tools and not (session_id and req_sid and req_sid != session_id)
                self._handle_server_request(msg, allow_tools=eff_allow_tools)
                continue
            if on_notification is not None:
                on_notification(msg)

    def send_cancel(self, session_id: str) -> None:
        if not session_id:
            return
        try:
            self._send({
                "jsonrpc": "2.0",
                "method": "session/cancel",
                "params": {"sessionId": session_id},
            })
        except Exception:
            pass

    def close_session_best_effort(self, session_id: str, *, timeout: float = 5.0) -> bool:
        if session_id and session_id == self._open_session_id:
            self._open_session_id = ""
            self._last_session_meta = {}
        if not session_id:
            return True
        if not self.is_alive():
            return False
        try:
            rid = self._next_id()
            self._send({
                "jsonrpc": "2.0",
                "id": rid,
                "method": "session/close",
                "params": {"sessionId": session_id},
            })
            resp = self._wait_response(rid, timeout=max(0.5, float(timeout or 5.0)), allow_abort=False, allow_tools=False)
            return isinstance(resp, dict) and "error" not in resp
        except Exception:
            return False

    def run_turn(
        self,
        *,
        tid: str,
        prompt: str,
        work_dir: str,
        model: str = "",
        effort: str = "",
        prefer_fast_model: bool = False,
        plan_readonly: bool = False,
        no_tools: bool = False,
        resume_session_id: str = "",
        fallback_prompt: str = "",
        keep_session_open: bool = False,
        image_blocks: list[dict[str, Any]] | None = None,
        fallback_image_blocks: list[dict[str, Any]] | None = None,
        mcp_servers: list[dict] | None = None,
        still_owned: Callable[[], bool] | None = None,
        idle_timeout: float = 0.0,
        max_wall: float = 0.0,
        request_deadline: float | None = None,
        on_live_update: Callable[[str, list[str]], None] | None = None,
        on_stream_event: Callable[[str, dict], None] | None = None,
        _lock_held: bool = False,
        lock_poll_sec: float = 1.0,
    ) -> dict[str, Any]:
        poll = max(0.05, float(lock_poll_sec or 1.0))
        if not _lock_held:
            while True:
                if still_owned is not None and not still_owned():
                    raise Problem("任务已暂停或领取失效", 409)
                if self.lock.acquire(timeout=poll):
                    break
        try:
            turn_deadline = (time.monotonic() + float(max_wall)) if max_wall and max_wall > 0 else 0.0
            if request_deadline is not None:
                turn_deadline = min(turn_deadline or request_deadline, request_deadline)

            def _wall_timeout(cap: float) -> float:
                if turn_deadline <= 0:
                    return cap
                rem = turn_deadline - time.monotonic()
                if rem <= 0.25:
                    raise Problem("antigravity (ACP) 执行超时", 504)
                return min(cap, rem)

            was_warm, init_ms = self.ensure_started(
                init_timeout=_wall_timeout(25.0),
                still_owned=still_owned,
            )
            self._router_standby = False
            self._drain_queue()
            t_turn0 = time.monotonic()

            # 1. Reuse open session, resume persisted session, or fall back to session/new
            t_snew = time.monotonic()
            eff_prompt = prompt
            eff_image_blocks = image_blocks
            clean_resume_sid = str(resume_session_id or "").strip()
            session_id = ""
            session_resumed = False
            s_res: dict[str, Any] = {}

            if clean_resume_sid and was_warm and self._open_session_id == clean_resume_sid:
                session_id = clean_resume_sid
                session_resumed = True
                s_res = dict(self._last_session_meta or {})
            elif clean_resume_sid:
                if self._open_session_id and self._open_session_id != clean_resume_sid:
                    self.close_session_best_effort(self._open_session_id)
                try:
                    with self._cold_session_boot_guard(timeout=_wall_timeout(15.0)):
                        rid_res = self._next_id()
                        self._send({
                            "jsonrpc": "2.0",
                            "id": rid_res,
                            "method": "session/resume",
                            "params": {
                                "sessionId": clean_resume_sid,
                                "cwd": str(work_dir),
                                "mcpServers": list(mcp_servers or []),
                            },
                        })
                        r_resp = self._wait_response(rid_res, timeout=_wall_timeout(25.0), still_owned=still_owned, allow_tools=False, session_id=clean_resume_sid)
                    if "error" not in r_resp:
                        s_res = r_resp.get("result") or {}
                        session_id = str(s_res.get("sessionId") or clean_resume_sid)
                        session_resumed = True
                        self._mcp_booted = True
                        self._open_session_id = session_id
                        self._last_session_meta = dict(s_res)
                    else:
                        eff_prompt = fallback_prompt or prompt
                        if fallback_image_blocks is not None:
                            eff_image_blocks = fallback_image_blocks
                except Problem:
                    raise
                except Exception:
                    eff_prompt = fallback_prompt or prompt
                    if fallback_image_blocks is not None:
                        eff_image_blocks = fallback_image_blocks

            if not session_id:
                if self._open_session_id:
                    self.close_session_best_effort(self._open_session_id)
                with self._cold_session_boot_guard(timeout=_wall_timeout(15.0)):
                    rid_new = self._next_id()
                    self._send({
                        "jsonrpc": "2.0",
                        "id": rid_new,
                        "method": "session/new",
                        "params": {"cwd": str(work_dir), "mcpServers": list(mcp_servers or [])},
                    })
                    s_resp = self._wait_response(rid_new, timeout=_wall_timeout(30.0), still_owned=still_owned, allow_tools=False)
                if "error" in s_resp:
                    err_msg = str((s_resp.get("error") or {}).get("message") or s_resp.get("error"))
                    raise Problem(f"antigravity (ACP) 创建会话失败：{err_msg}")
                s_res = s_resp.get("result") or {}
                session_id = str(s_res.get("sessionId") or "")
                if not session_id:
                    raise Problem("antigravity (ACP) 未返回有效 sessionId")
                self._mcp_booted = True
                self._open_session_id = session_id
                self._last_session_meta = dict(s_res)
            session_new_ms = int((time.monotonic() - t_snew) * 1000)

            # 2. Configure model / thought_level / mode if requested
            avail_models = {
                str(m.get("modelId") or "")
                for m in ((s_res.get("models") or {}).get("availableModels") or [])
                if isinstance(m, dict) and m.get("modelId")
            }
            cur_model = str((s_res.get("models") or {}).get("currentModelId") or "")
            clean_model = str(model or "").strip()
            clean_effort = str(effort or "").strip().lower()
            if clean_effort == "max":
                clean_effort = "xhigh"
            effective_model = cur_model

            # Restrict fresh secretary calls, including text checks after a screenshot.
            # Task workers and resumed sessions keep their own model policy.
            secretary_low = (no_tools and not self.full_local and clean_effort == "low"
                             and not tid and not clean_resume_sid and not keep_session_open
                             and request_deadline is not None)
            image_fallback = ""
            if secretary_low:
                advertised = (s_res.get("models") or {}).get("availableModels") or []
                capable = {m["modelId"] for m in advertised
                           if isinstance(m, dict) and isinstance(m.get("modelId"), str)
                           and (not eff_image_blocks or _accepts_images(m))}
                # Missing capability metadata is common. Try the actual image once.
                preferred = [_LIGHT_MODEL] if prefer_fast_model else []
                requested = clean_model if clean_model.endswith("-low") else clean_model + "-low"
                candidates = preferred + [requested, "gemini-4-neon-low", "gemini-4-carbon-low"]
                choices = [m for m in dict.fromkeys(candidates) if m in capable]
                if not avail_models and clean_model:
                    choices = [requested]
                if not choices:
                    self.close_session_best_effort(session_id, timeout=1)
                    raise Problem("没有可用的低推理档模型")
                clean_model = choices[0]
                if eff_image_blocks and prefer_fast_model and clean_model == _LIGHT_MODEL and len(choices) > 1:
                    image_fallback = choices[1]

            try:
                if plan_readonly:
                    rid_mode = self._next_id()
                    self._send({
                        "jsonrpc": "2.0", "id": rid_mode, "method": "session/set_config_option",
                        "params": {"sessionId": session_id, "configId": "mode", "value": "plan"},
                    })
                    self._wait_response(rid_mode, timeout=_wall_timeout(10.0), allow_abort=False, allow_tools=False, session_id=session_id)

                target_model_id = ""
                # Only the no-tool secretary can opt into a lighter advertised sibling.
                # Keep the requested low model when the installation lacks Hydrogen.
                if secretary_low:
                    target_model_id = clean_model
                elif (prefer_fast_model and no_tools and not self.full_local
                        and clean_effort == "low" and not eff_image_blocks
                        and _LIGHT_MODEL in avail_models):
                    target_model_id = _LIGHT_MODEL
                elif clean_model:
                    base_clean_m = clean_model
                    for suf in ("-xhigh", "-high", "-medium", "-low", "-max"):
                        if base_clean_m.endswith(suf):
                            base_clean_m = base_clean_m[:-len(suf)]
                            break
                    cand_combined = f"{clean_model}-{clean_effort}" if clean_effort else clean_model
                    cand_rebased = f"{base_clean_m}-{clean_effort}" if (clean_effort and base_clean_m != clean_model) else ""
                    if cand_rebased and cand_rebased in avail_models:
                        target_model_id = cand_rebased
                    elif cand_combined in avail_models:
                        target_model_id = cand_combined
                    elif clean_model in avail_models:
                        target_model_id = clean_model
                    elif no_tools and clean_effort == "low" and avail_models:
                        for fast_cand in ("gemini-4-carbon-low", "gemini-4-neon-low", "gemini-4-hydrogen-low", "gemini-4-hydrogen-medium"):
                            if fast_cand in avail_models:
                                target_model_id = fast_cand
                                break
                elif prefer_fast_model and avail_models:
                    for fast_cand in ("gemini-4-hydrogen-low", "gemini-4-hydrogen-medium", "gemini-4-neon-low"):
                        if fast_cand in avail_models:
                            target_model_id = fast_cand
                            break
                elif clean_effort in ("low", "medium", "high", "xhigh") and cur_model:
                    base_m = cur_model
                    for suf in ("-xhigh", "-high", "-medium", "-low", "-max"):
                        if base_m.endswith(suf):
                            base_m = base_m[:-len(suf)]
                            break
                    cand_same_base = f"{base_m}-{clean_effort}"
                    if cand_same_base in avail_models:
                        target_model_id = cand_same_base

                if target_model_id:
                    if target_model_id != cur_model:
                        rid_m = self._next_id()
                        self._send({
                            "jsonrpc": "2.0", "id": rid_m, "method": "session/set_model",
                            "params": {"sessionId": session_id, "modelId": target_model_id},
                        })
                        m_resp = self._wait_response(rid_m, timeout=_wall_timeout(10.0), allow_abort=False, allow_tools=False, session_id=session_id)
                        if "error" not in m_resp:
                            effective_model = target_model_id
                            if isinstance(self._last_session_meta.get("models"), dict):
                                self._last_session_meta["models"] = {
                                    **self._last_session_meta["models"],
                                    "currentModelId": target_model_id,
                                }
                    else:
                        effective_model = target_model_id
                    if (
                        clean_effort in ("low", "medium", "high", "xhigh")
                        and not (effective_model or target_model_id).endswith(f"-{clean_effort}")
                        and "orchestrator" not in (effective_model or clean_model).lower()
                    ):
                        rid_e = self._next_id()
                        self._send({
                            "jsonrpc": "2.0", "id": rid_e, "method": "session/set_config_option",
                            "params": {"sessionId": session_id, "configId": "thought_level", "value": clean_effort},
                        })
                        self._wait_response(rid_e, timeout=_wall_timeout(10.0), allow_abort=False, allow_tools=False, session_id=session_id)
                else:
                    fallback_m = clean_model or ("gemini-4-neon-high" if (not avail_models and not cur_model) else "")
                    set_ok = False
                    if fallback_m and not avail_models:
                        rid_sm = self._next_id()
                        self._send({
                            "jsonrpc": "2.0", "id": rid_sm, "method": "session/set_model",
                            "params": {"sessionId": session_id, "modelId": fallback_m},
                        })
                        sm_resp = self._wait_response(rid_sm, timeout=_wall_timeout(10.0), allow_abort=False, allow_tools=False, session_id=session_id)
                        if "error" not in sm_resp:
                            effective_model = fallback_m
                            set_ok = True
                    if not set_ok and clean_model:
                        rid_m = self._next_id()
                        self._send({
                            "jsonrpc": "2.0", "id": rid_m, "method": "session/set_config_option",
                            "params": {"sessionId": session_id, "configId": "model", "value": clean_model},
                        })
                        m_resp = self._wait_response(rid_m, timeout=_wall_timeout(10.0), allow_abort=False, allow_tools=False, session_id=session_id)
                        if "error" not in m_resp:
                            effective_model = clean_model
                    if (
                        clean_effort in ("low", "medium", "high", "xhigh")
                        and "orchestrator" not in (effective_model or clean_model).lower()
                    ):
                        rid_e = self._next_id()
                        self._send({
                            "jsonrpc": "2.0", "id": rid_e, "method": "session/set_config_option",
                            "params": {"sessionId": session_id, "configId": "thought_level", "value": clean_effort},
                        })
                        self._wait_response(rid_e, timeout=_wall_timeout(10.0), allow_abort=False, allow_tools=False, session_id=session_id)
            except Exception:
                # Config option failure is non-fatal; proceed with server default model
                pass

            if secretary_low and effective_model != clean_model:
                self.close_session_best_effort(session_id, timeout=1)
                raise Problem("低推理档切换失败，未向默认模型发送请求")

            # 3. session/prompt with streaming updates
            closed_ok = False
            text_chunks: list[str] = []
            final_chunks: list[str] = []
            live_lines: list[str] = []
            thought_buf: list[str] = []
            first_output_mono = 0.0
            last_ctx_used = 0
            last_ctx_size = 0
            saw_tool_call = False
            thought_events = tool_events = completed_events = 0
            t_prompt0 = time.monotonic()

            def _push_live(line_text: str, *, replace_title: str = "") -> None:
                norm = " ".join(str(line_text or "").split()).strip()
                clean_ln = (norm[:199].rstrip() + "…") if len(norm) > 200 else norm
                if not clean_ln:
                    return
                replaced = False
                if replace_title:
                    running_prefixes = (f"正在执行：{replace_title}", f"正在执行: {replace_title}")
                    for idx in range(len(live_lines) - 1, -1, -1):
                        if live_lines[idx] in running_prefixes:
                            live_lines[idx] = clean_ln
                            replaced = True
                            break
                if not replaced and (not live_lines or live_lines[-1] != clean_ln):
                    live_lines.append(clean_ln)
                    if len(live_lines) > 30:
                        del live_lines[:-30]
                if on_live_update is not None:
                    try:
                        on_live_update(clean_ln, list(live_lines[-18:]))
                    except Exception:
                        pass

            def _on_notif(msg: dict) -> None:
                nonlocal first_output_mono, last_ctx_used, last_ctx_size, saw_tool_call, thought_events, tool_events, completed_events
                if msg.get("method") != "session/update":
                    return
                params_n = msg.get("params") or {}
                notif_sid = str(params_n.get("sessionId") or "")
                if notif_sid and notif_sid != session_id:
                    return
                upd = params_n.get("update") or {}
                if not isinstance(upd, dict):
                    return
                kind = str(upd.get("sessionUpdate") or upd.get("type") or "")
                if kind == "agent_message_chunk":
                    content = upd.get("content") or {}
                    if isinstance(content, dict) and content.get("type") == "text":
                        txt = str(content.get("text") or "")
                        if txt:
                            if not first_output_mono:
                                first_output_mono = time.monotonic()
                            text_chunks.append(txt)
                            final_chunks.append(txt)
                            if on_stream_event is not None:
                                try:
                                    on_stream_event("text_delta", {"delta": txt})
                                except Exception:
                                    pass
                elif kind == "agent_thought_chunk":
                    thought_events += 1
                    content = upd.get("content") or {}
                    if isinstance(content, dict) and content.get("type") == "text":
                        txt = str(content.get("text") or "")
                        if txt:
                            if not first_output_mono:
                                first_output_mono = time.monotonic()
                            if on_stream_event is not None:
                                try:
                                    on_stream_event("thinking_delta", {"delta": txt})
                                except Exception:
                                    pass
                            thought_buf.append(txt)
                            joined = "".join(thought_buf)
                            if "\n" in joined:
                                parts = joined.split("\n")
                                thought_buf.clear()
                                thought_buf.append(parts[-1])
                                for ln in parts[:-1]:
                                    s_ln = ln.strip()
                                    if not s_ln:
                                        continue
                                    if s_ln.startswith("**") and s_ln.endswith("**") and 4 < len(s_ln) <= 96:
                                        _push_live(s_ln.strip("*").strip())
                                    elif len(s_ln) <= 48 and any("\u4e00" <= ch <= "\u9fff" for ch in s_ln):
                                        _push_live(s_ln)
                elif kind == "usage_update":
                    try:
                        used_v = int(upd.get("used") or 0)
                    except (ValueError, TypeError):
                        used_v = 0
                    try:
                        size_v = int(upd.get("size") or 0)
                    except (ValueError, TypeError):
                        size_v = 0
                    if used_v > 0:
                        last_ctx_used = used_v
                    if size_v > 0:
                        last_ctx_size = size_v
                elif kind in ("tool_call", "tool_call_update"):
                    saw_tool_call = True
                    tool_events += 1
                    if str(upd.get("status") or "") in ("completed", "failed"):
                        completed_events += 1
                    if not first_output_mono:
                        first_output_mono = time.monotonic()
                    # Text emitted BEFORE a subsequent tool call is intermediate progress
                    # commentary (e.g. "我会先核对已有付费流程..."), preserved as an interleaved
                    # commentary block in stream_bus while final_chunks stays clean for delivery.
                    if final_chunks:
                        final_chunks.clear()
                        if on_stream_event is not None:
                            try:
                                on_stream_event("segment_break", {})
                            except Exception:
                                pass
                    tev = _extract_tool_event(upd)
                    lbl = tev["label"]
                    if lbl:
                        _push_live(lbl, replace_title=tev["title"] if tev["is_done"] else "")
                        if on_stream_event is not None:
                            try:
                                ev_name = "tool_end" if tev["is_done"] else "tool_start"
                                on_stream_event(ev_name, {
                                    "call_id": tev["call_id"],
                                    "name": tev["title"][:64],
                                    "kind": tev["kind"],
                                    "label": lbl,
                                    "ok": tev["ok"],
                                    **({"cmd": tev["cmd"]} if tev["cmd"] else {}),
                                    **({"cwd": tev["cwd"]} if tev["cwd"] else {}),
                                    **({"output": tev["output"]} if tev["output"] else {}),
                                    **({"path": tev["path"]} if tev["path"] else {}),
                                    **({"range": tev["range"]} if tev["range"] else {}),
                                    **({"added": tev["added"]} if tev["added"] else {}),
                                    **({"removed": tev["removed"]} if tev["removed"] else {}),
                                    **({"todo_steps": tev["todo_steps"]} if tev.get("todo_steps") else {}),
                                    **({"has_subagents": True} if tev.get("has_subagents") else {}),
                                    **({"subagent_id": tev["subagent_id"]} if tev.get("subagent_id") else {}),
                                    **({"subagent_role": tev["subagent_role"]} if tev.get("subagent_role") else {}),
                                    **({"subagent_type": tev["subagent_type"]} if tev.get("subagent_type") else {}),
                                })
                            except Exception:
                                pass

            if tid:
                with _ACTIVE_SESSIONS_LOCK:
                    _ACTIVE_SESSIONS[tid] = (self, session_id)
            recycle_worker = False
            turn_ok = False
            prompt_sent = False
            rid_p = 0

            def _settle_cancelled_prompt(*, already_cancelled: bool) -> bool:
                if not self.is_alive():
                    return True
                if not prompt_sent:
                    return False
                if not already_cancelled:
                    self.send_cancel(session_id)
                try:
                    self._wait_response(
                        rid_p,
                        timeout=2.0,
                        allow_abort=False,
                        allow_tools=False,
                        session_id=session_id,
                    )
                    return not self.is_alive()
                except Exception:
                    return True

            try:
                rid_p = self._next_id()
                prompt_blocks: list[dict[str, Any]] = [{"type": "text", "text": eff_prompt}]
                for ib in (eff_image_blocks or []):
                    if isinstance(ib, dict) and ib.get("type") == "image" and ib.get("data") and ib.get("mimeType"):
                        prompt_blocks.append({
                            "type": "image",
                            "data": str(ib["data"]),
                            "mimeType": str(ib["mimeType"]),
                        })
                wait_cap = _wall_timeout(max_wall if max_wall > 0 else 14400.0)
                self._send({
                    "jsonrpc": "2.0",
                    "id": rid_p,
                    "method": "session/prompt",
                    "params": {
                        "sessionId": session_id,
                        "prompt": prompt_blocks,
                    },
                })
                prompt_sent = True
                p_resp = self._wait_response(
                    rid_p,
                    timeout=wait_cap,
                    idle_timeout=idle_timeout,
                    still_owned=still_owned,
                    on_notification=_on_notif,
                    allow_tools=(self.full_local and not plan_readonly and not no_tools),
                    session_id=session_id,
                )
                turn_ok = (
                    isinstance(p_resp, dict) and "error" not in p_resp
                    and bool("".join(final_chunks).strip() or "".join(text_chunks).strip())
                )
            except Problem as exc:
                # On graceful task pause/interrupt (409) or pre-tool timeout (504), settle the
                # cancelled turn so the warm ACP worker stays reusable across retries.
                if exc.status == 409:
                    recycle_worker = _settle_cancelled_prompt(already_cancelled=True)
                elif exc.status == 504 and not saw_tool_call:
                    recycle_worker = _settle_cancelled_prompt(already_cancelled=False)
                else:
                    recycle_worker = True
                if exc.status == 504:
                    raise self._manual_recovery_problem(saw_tool=saw_tool_call,
                        thought_events=thought_events, tool_events=tool_events,
                        completed_events=completed_events, elapsed_ms=int((time.monotonic()-t_prompt0)*1000),
                        timeout=True) from exc
                raise
            except TimeoutError as exc:
                if not saw_tool_call:
                    recycle_worker = _settle_cancelled_prompt(already_cancelled=True)
                else:
                    recycle_worker = True
                raise self._manual_recovery_problem(saw_tool=saw_tool_call,
                    thought_events=thought_events, tool_events=tool_events,
                    completed_events=completed_events, elapsed_ms=int((time.monotonic()-t_prompt0)*1000),
                    timeout=True) from exc
            except Exception as exc:
                recycle_worker = True
                raise Problem(f"antigravity (ACP) 执行异常：{exc}") from exc
            finally:
                if tid:
                    with _ACTIVE_SESSIONS_LOCK:
                        cur = _ACTIVE_SESSIONS.get(tid)
                        if cur and cur[1] == session_id:
                            _ACTIVE_SESSIONS.pop(tid, None)
                if recycle_worker:
                    self.close()
                elif keep_session_open and turn_ok:
                    self._open_session_id = session_id
                    self._last_used = time.monotonic()
                else:
                    closed_ok = self.close_session_best_effort(session_id, timeout=5.0 if turn_ok else 1.5)
                    if not turn_ok and not closed_ok:
                        self.close()
                    else:
                        self._last_used = time.monotonic()

            if "error" in p_resp:
                err_obj = p_resp.get("error") or {}
                if (image_fallback and not first_output_mono and not saw_tool_call
                        and isinstance(err_obj, dict) and _image_rejected(err_obj)):
                    raise _ImageModelRejected(image_fallback)
                err_msg = str(err_obj.get("message") or err_obj)
                if session_resumed and not saw_tool_call:
                    self.close_session_best_effort(session_id)
                    if on_stream_event is not None:
                        try:
                            on_stream_event("text_reset", {})
                        except Exception:
                            pass
                    raise _AcpResumeFallbackError(f"antigravity (ACP) 续接会话失败：{err_msg}")
                raise Problem(f"antigravity (ACP) 返回错误：{err_msg}")

            p_res = p_resp.get("result") or {}
            out_text = "".join(final_chunks).strip() or "".join(text_chunks).strip()
            if out_text and _ACP_INLINE_FATAL_RE.match(out_text):
                self.close()
                clean_fatal = out_text.strip().lstrip("⚠").strip()
                if not saw_tool_call:
                    if on_stream_event is not None:
                        try:
                            on_stream_event("text_reset", {})
                        except Exception:
                            pass
                    raise _AcpRetryablePreToolError(f"antigravity (ACP) 执行异常：{clean_fatal}")
                raise Problem(f"antigravity (ACP) 连接中断：{clean_fatal}")
            if not out_text:
                stop_reason = str(p_res.get("stopReason") or "")
                raise self._manual_recovery_problem(stop_reason=stop_reason,
                    saw_tool=saw_tool_call, thought_events=thought_events, tool_events=tool_events,
                    completed_events=completed_events, elapsed_ms=int((time.monotonic()-t_prompt0)*1000))

            usage_norm = _normalize_acp_usage(
                p_res.get("usage"),
                context_tokens=last_ctx_used,
                context_window=last_ctx_size,
            )
            if usage_norm and on_stream_event is not None:
                try:
                    on_stream_event("usage", {"usage": usage_norm, "model": effective_model})
                except Exception:
                    pass
            if secretary_low and closed_ok:
                _retain_router(self)
            now_mono = time.monotonic()
            wall_ms = int((now_mono - t_turn0) * 1000)
            ttfo_ms = int((first_output_mono - t_prompt0) * 1000) if first_output_mono else int((now_mono - t_prompt0) * 1000)
            return {
                "text": out_text,
                "usage": usage_norm,
                "model": effective_model,
                "stop_reason": str(p_res.get("stopReason") or ""),
                "session_id": session_id,
                "session_resumed": session_resumed,
                "acp_warm": was_warm,
                "acp_init_ms": init_ms,
                "session_new_ms": session_new_ms,
                "ttfo_ms": max(0, ttfo_ms),
                "runner_wall_ms": max(0, wall_ms),
            }
        finally:
            if not _lock_held:
                _release_worker(self)


_POOL_LOCK = threading.Lock()
_POOL_COND = threading.Condition(_POOL_LOCK)
_POOL: dict[tuple[str, str, str], list[_AcpWorker]] = {}
_MAX_POOL_WORKERS: int | None = None
_WORKER_SEQ = 0
_REAPER_STARTED = False
_ACTIVE_SESSIONS_LOCK = threading.Lock()
_ACTIVE_SESSIONS: dict[str, tuple[_AcpWorker, str]] = {}


def _max_pool_workers() -> int | None:
    """Return optional ACP pool cap from APLIOT_AGY_ACP_MAX_WORKERS, or None (unlimited by default)."""
    raw_override = (os.getenv("APLIOT_AGY_ACP_MAX_WORKERS") or "").strip().lower()
    if not raw_override or raw_override in ("0", "none", "unlimited", "inf", "off", "false"):
        return _MAX_POOL_WORKERS
    try:
        v = int(raw_override)
        return v if v > 0 else None
    except ValueError:
        return _MAX_POOL_WORKERS


def reap_expired_workers() -> int:
    """Close and remove idle expired/dead ACP workers so concurrency bursts do not leak processes."""
    victims: list[_AcpWorker] = []
    with _POOL_COND:
        empty_keys: list[tuple[str, str, str]] = []
        for key, bucket in _POOL.items():
            kept: list[_AcpWorker] = []
            for w in bucket:
                if w.is_expired() and w.lock.acquire(blocking=False):
                    victims.append(w)
                else:
                    kept.append(w)
            if kept:
                _POOL[key] = kept
            else:
                empty_keys.append(key)
        for key in empty_keys:
            _POOL.pop(key, None)
        if victims:
            _POOL_COND.notify_all()
    for w in victims:
        try:
            w.close()
        except Exception:
            pass
        finally:
            try:
                w.lock.release()
            except RuntimeError:
                pass
    return len(victims)


def _ensure_reaper_started_locked() -> None:
    global _REAPER_STARTED
    if _REAPER_STARTED:
        return
    _REAPER_STARTED = True

    def _reaper_loop() -> None:
        while True:
            interval = min(60.0, max(5.0, _idle_ttl_sec() / 2.0))
            time.sleep(interval)
            try:
                reap_expired_workers()
            except Exception:
                pass

    threading.Thread(target=_reaper_loop, daemon=True, name="veeco-acp-reaper").start()


def _retain_router(worker: _AcpWorker) -> None:
    # Retain the process, never a conversation. Concurrent bursts still shrink to one.
    if worker.full_local or worker.include_default_customizations or worker._open_session_id:
        return
    with _POOL_COND:
        for bucket in _POOL.values():
            for other in bucket:
                other._router_standby = other is worker


def _release_worker(worker: _AcpWorker) -> None:
    with _POOL_COND:
        worker._warming_until = 0.0
        worker.lock.release()
        _POOL_COND.notify_all()


def clear_open_session(session_id: str) -> None:
    """Close/evict any idle ACP worker currently holding `session_id` open in memory."""
    clean = str(session_id or "").strip()
    if not clean:
        return
    with _POOL_COND:
        for bucket in _POOL.values():
            for w in bucket:
                if w._open_session_id == clean and w.lock.acquire(blocking=False):
                    try:
                        w.close_session_best_effort(clean)
                    finally:
                        w.lock.release()


def _try_claim_worker_locked(
    key: tuple[str, str, str],
    agy_bin: str,
    mode_key: str,
    clean_lane: str,
    *,
    full_local: bool,
    env: dict[str, str],
    preferred_session_id: str = "",
) -> _AcpWorker | None:
    global _WORKER_SEQ
    bucket = _POOL.setdefault(key, [])
    want_customizations = bool(full_local or clean_lane != "quick")
    # Prefer the warm idle worker that already holds this task's open session in memory (0ms resume + warm MCPs),
    # including across sibling lanes (`main` <-> `quick`) sharing the same `(agy_bin, mode_key)`.
    if preferred_session_id:
        for w in bucket:
            if w._open_session_id == preferred_session_id and w.is_alive() and not w.is_expired() and w.lock.acquire(blocking=False):
                return w
        for (b_bin, b_mode, _), sib_bucket in _POOL.items():
            if b_bin == str(agy_bin) and b_mode == mode_key and sib_bucket is not bucket:
                for w in sib_bucket:
                    if (
                        w.include_default_customizations == want_customizations
                        and w._open_session_id == preferred_session_id
                        and w.is_alive()
                        and not w.is_expired()
                        and w.lock.acquire(blocking=False)
                    ):
                        return w
    # Next prefer a warm idle worker not holding another task's open session (avoids evicting hot sessions).
    for w in bucket:
        if not w._open_session_id and w.is_alive() and not w.is_expired() and w.lock.acquire(blocking=False):
            return w
    # Fallback to any already-warm idle worker; if all warm workers are busy, spawn a parallel worker.
    for w in bucket:
        if w.is_alive() and not w.is_expired() and w.lock.acquire(blocking=False):
            return w
    # A second cold process would just queue behind the first session bootstrap.
    # Only join an actual warmup. Real parallel turns retain their normal concurrency.
    if any(w._warming_until > time.monotonic() for w in bucket):
        return None
    for w in bucket:
        if w.lock.acquire(blocking=False):
            return w
    cap = _max_pool_workers()
    if cap is None or len(bucket) < cap:
        _WORKER_SEQ += 1
        w = _AcpWorker(
            str(agy_bin),
            f"{mode_key}-{clean_lane}-{_WORKER_SEQ}",
            full_local=full_local,
            env=env,
            include_default_customizations=want_customizations,
        )
        bucket.append(w)
        w.lock.acquire()
        _ensure_reaper_started_locked()
        return w
    return None


def _acquire_worker(
    agy_bin: str,
    *,
    full_local: bool,
    env: dict[str, str],
    lane: str = "main",
    preferred_session_id: str = "",
    still_owned: Callable[[], bool] | None = None,
    on_live_update: Callable[[str, list[str]], None] | None = None,
    wait_poll_sec: float = 1.0,
    deadline: float = 0.0,
) -> _AcpWorker:
    mode_key = "full" if full_local else "sandbox"
    clean_lane = "quick" if str(lane or "").strip().lower() == "quick" else "main"
    key = (str(agy_bin), mode_key, clean_lane)
    poll = max(0.05, float(wait_poll_sec or 1.0))
    notified_wait = False
    while True:
        if deadline and time.monotonic() >= deadline:
            raise Problem("antigravity (ACP) 等待连接超时", 504)
        if still_owned is not None and not still_owned():
            raise Problem("任务已暂停或领取失效", 409)
        with _POOL_COND:
            w = _try_claim_worker_locked(
                key, agy_bin, mode_key, clean_lane,
                full_local=full_local, env=env, preferred_session_id=preferred_session_id,
            )
            if w is not None:
                return w
        if not notified_wait and on_live_update is not None:
            notified_wait = True
            try:
                on_live_update("等待空闲 ACP 常驻通道…", ["等待空闲 ACP 常驻通道…"])
            except Exception:
                pass
        with _POOL_COND:
            w = _try_claim_worker_locked(
                key, agy_bin, mode_key, clean_lane,
                full_local=full_local, env=env, preferred_session_id=preferred_session_id,
            )
            if w is not None:
                return w
            _POOL_COND.wait(timeout=min(poll, max(0.0, deadline - time.monotonic())) if deadline else poll)


def run_agy_acp_turn(
    *,
    agy_bin: str,
    tid: str,
    prompt: str,
    work_dir: str,
    full_local: bool,
    env: dict[str, str],
    model: str = "",
    effort: str = "",
    lane: str = "main",
    prefer_fast_model: bool = False,
    allow_replay: bool = True,
    plan_readonly: bool = False,
    no_tools: bool = False,
    resume_session_id: str = "",
    fallback_prompt: str = "",
    keep_session_open: bool = False,
    image_blocks: list[dict[str, Any]] | None = None,
    fallback_image_blocks: list[dict[str, Any]] | None = None,
    mcp_servers: list[dict] | None = None,
    still_owned: Callable[[], bool] | None = None,
    idle_timeout: float = 0.0,
    max_wall: float = 0.0,
    request_deadline: float | None = None,
    on_live_update: Callable[[str, list[str]], None] | None = None,
    on_stream_event: Callable[[str, dict], None] | None = None,
) -> dict[str, Any]:
    outer_deadline = (time.monotonic() + float(max_wall)) if max_wall and max_wall > 0 else 0.0
    if request_deadline is not None:
        outer_deadline = min(outer_deadline or request_deadline, request_deadline)
    cur_resume_sid = str(resume_session_id or "").strip()
    cur_prompt = prompt
    cur_image_blocks = image_blocks
    for attempt in range(2):
        rem_wall = 0.0
        if outer_deadline > 0:
            rem_wall = outer_deadline - time.monotonic()
            if rem_wall < (3.0 if attempt > 0 else 0.5):
                raise Problem("antigravity (ACP) 执行超时", 504)
        worker = _acquire_worker(
            agy_bin,
            full_local=full_local,
            env=env,
            lane=lane,
            preferred_session_id=cur_resume_sid,
            still_owned=still_owned,
            deadline=outer_deadline if request_deadline is not None else 0.0,
            on_live_update=on_live_update,
        )
        try:
            if request_deadline is not None:
                rem_wall = outer_deadline - time.monotonic()
                if rem_wall < 0.5:
                    raise Problem("antigravity (ACP) 执行超时", 504)
            return worker.run_turn(
                tid=tid,
                prompt=cur_prompt,
                work_dir=work_dir,
                model=model,
                effort=effort,
                prefer_fast_model=prefer_fast_model,
                plan_readonly=plan_readonly,
                no_tools=no_tools,
                resume_session_id=cur_resume_sid,
                fallback_prompt=fallback_prompt,
                keep_session_open=keep_session_open,
                image_blocks=cur_image_blocks,
                fallback_image_blocks=fallback_image_blocks,
                mcp_servers=mcp_servers,
                still_owned=still_owned,
                idle_timeout=idle_timeout,
                max_wall=rem_wall if outer_deadline > 0 else max_wall,
                **({"request_deadline": outer_deadline} if request_deadline is not None else {}),
                on_live_update=on_live_update,
                on_stream_event=on_stream_event,
                _lock_held=True,
            )
        except _ImageModelRejected as exc:
            # One fresh session, same image blocks and absolute deadline. No generic retry.
            if attempt or not allow_replay or not prefer_fast_model or not no_tools or request_deadline is None:
                raise
            model = exc.fallback
            prefer_fast_model = False
            continue
        except (_AcpRetryablePreToolError, _AcpResumeFallbackError):
            # An inline model error is already a submitted prompt, even with no tools.
            if request_deadline is not None or not allow_replay:
                raise
            if attempt == 0 and (outer_deadline <= 0 or (outer_deadline - time.monotonic()) >= 3.0):
                if cur_resume_sid:
                    cur_resume_sid = ""
                    cur_prompt = fallback_prompt or prompt
                    if fallback_image_blocks is not None:
                        cur_image_blocks = fallback_image_blocks
                continue
            raise
        finally:
            _release_worker(worker)
    raise Problem("antigravity (ACP) 重试后仍未成功")


def get_active_session_id(tid: str) -> str:
    clean = str(tid or "").strip()
    if not clean:
        return ""
    with _ACTIVE_SESSIONS_LOCK:
        pair = _ACTIVE_SESSIONS.get(clean)
    return str(pair[1] or "") if pair else ""


def cancel_task(tid: str) -> bool:
    clean = str(tid or "").strip()
    if not clean:
        return False
    with _ACTIVE_SESSIONS_LOCK:
        pair = _ACTIVE_SESSIONS.get(clean)
    if not pair:
        return False
    worker, session_id = pair
    worker.send_cancel(session_id)
    return True


def _warmup_single_lane(agy_bin: str, *, full_local: bool, env: dict[str, str], work_dir: str, lane: str) -> None:
    mode_key = "full" if full_local else "sandbox"
    clean_lane = "quick" if str(lane or "").strip().lower() == "quick" else "main"
    key = (str(agy_bin), mode_key, clean_lane)
    with _POOL_COND:
        bucket = _POOL.setdefault(key, [])
        # A user turn may already own the slot before its subprocess is alive.
        if any(w.lock.locked() or (w.is_alive() and not w.is_expired()) for w in bucket):
            return
        worker = _try_claim_worker_locked(key, agy_bin, mode_key, clean_lane, full_local=full_local, env=env)
        if worker is not None and not full_local and clean_lane == "quick":
            worker._warming_until = time.monotonic() + _WARMUP_JOIN_SEC
    if worker is None:
        return
    try:
        if worker.is_alive() and not worker.is_expired():
            return
        worker.ensure_started(init_timeout=25.0)
        worker._drain_queue()
        with worker._cold_session_boot_guard(timeout=15.0):
            rid = worker._next_id()
            worker._send({
                "jsonrpc": "2.0",
                "id": rid,
                "method": "session/new",
                "params": {"cwd": str(work_dir), "mcpServers": []},
            })
            resp = worker._wait_response(rid, timeout=30.0, allow_abort=False, allow_tools=False)
        sid = str(((resp.get("result") or {}).get("sessionId")) or "")
        if not sid or not worker.close_session_best_effort(sid):
            worker.close()
            return
        worker._mcp_booted = True
        worker._last_used = time.monotonic()
        _retain_router(worker)
    except Exception:
        worker.close()
    finally:
        _release_worker(worker)


def warmup_pool_async(
    agy_bin: str,
    *,
    full_local: bool = True,
    env: dict[str, str] | None = None,
    work_dir: str = "",
    lanes: tuple[str, ...] = ("quick", "main"),
) -> None:
    """Pre-start only the requested lanes using an empty session, never a prompt."""
    if not is_agy_acp_enabled() or not str(agy_bin or "").strip():
        return
    clean_env = dict(env) if env is not None else {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    cwd = str(work_dir or Path.home())

    def _run():
        for ln in lanes:
            _warmup_single_lane(str(agy_bin), full_local=full_local, env=clean_env, work_dir=cwd, lane=ln)

    threading.Thread(target=_run, daemon=True, name="veeco-acp-warmup").start()


def pool_status() -> list[dict[str, Any]]:
    with _POOL_LOCK:
        workers = [w for bucket in _POOL.values() for w in bucket]
    out = []
    for w in workers:
        out.append({
            "bin": w.agy_bin,
            "mode": w.mode_key,
            "alive": w.is_alive(),
            "agent_info": dict(w._agent_info),
            "idle_sec": round(max(0.0, time.monotonic() - w._last_used), 1) if w._last_used else 0.0,
        })
    return out


def shutdown_all() -> None:
    with _POOL_COND:
        workers = [w for bucket in _POOL.values() for w in bucket]
        _POOL.clear()
        _POOL_COND.notify_all()
    for w in workers:
        try:
            w.close()
        except Exception:
            pass


atexit.register(shutdown_all)
