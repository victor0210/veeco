"""Persistent Codex `app-server --stdio` client pool with real-time token streaming.

Provides the same warm daemon architecture and token-by-token delta streaming used by
the Codex Desktop App (`initialize` -> `thread/start` -> `turn/start`), eliminating
per-turn CLI + MCP cold-start overhead while falling back cleanly to `codex exec`
whenever `app-server` is disabled or unavailable (e.g. unit-test CLI stubs).
"""
from __future__ import annotations

import atexit
from collections import deque
import json
import os
from pathlib import Path
import queue
import re
import signal
import subprocess
import threading
import time
from typing import Any, Callable

from .store import Problem


class CodexAppServerUnavailableError(RuntimeError):
    """Raised when the target binary does not support `app-server` or fails handshake."""


class CodexHandshakeError(CodexAppServerUnavailableError):
    """Connection setup failed before any model turn was submitted."""


_CAP_LOCK = threading.Lock()
_BINARY_CAPS: dict[tuple[str, int], bool] = {}

_POOL_LOCK = threading.Lock()
_POOL: dict[tuple[str, str, str, bool], "_CodexAppServerClient"] = {}
_CODEX_HOME_LOCKS_GUARD = threading.Lock()
_CODEX_HOME_LOCKS: dict[str, threading.Lock] = {}
_ACTIVE_TURNS_LOCK = threading.Lock()
_ACTIVE_TURNS: dict[str, tuple["_CodexAppServerClient", str, str, threading.Event]] = {}


def is_enabled() -> bool:
    raw = (os.getenv("APLIOT_CODEX_APP_SERVER") or "1").strip().lower()
    if raw in ("0", "false", "off", "no"):
        return False
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return False
    return True


def _idle_ttl_sec() -> float:
    raw = (os.getenv("APLIOT_CODEX_APP_SERVER_IDLE_SEC") or "900").strip()
    try:
        v = float(raw)
        return max(30.0, v) if v > 0 else 900.0
    except ValueError:
        return 900.0


def supports_app_server(codex_bin: str, *, timeout: float = 2.0) -> bool:
    """Fast cached capability check so unit-test CLI stubs fall back in <15ms."""
    clean = str(codex_bin or "").strip()
    if not clean:
        return False
    try:
        p = Path(clean)
        mtime_ns = p.stat().st_mtime_ns if p.exists() else 0
    except OSError:
        mtime_ns = 0
    cache_key = (clean, mtime_ns)
    with _CAP_LOCK:
        if cache_key in _BINARY_CAPS:
            return _BINARY_CAPS[cache_key]
    ok = False
    try:
        proc = subprocess.run(
            [clean, "app-server", "--help"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=min(2.0, timeout),
        )
        out = str(proc.stdout or "").lower()
        ok = proc.returncode == 0 and ("--stdio" in out or "app server" in out)
    except subprocess.TimeoutExpired:
        if timeout < 2.0:
            return False  # A short caller budget cannot establish binary capability.
        ok = False
    except Exception:
        ok = False
    with _CAP_LOCK:
        _BINARY_CAPS[cache_key] = ok
    return ok


def _normalize_codex_usage(token_usage: dict | None) -> dict[str, Any]:
    if not isinstance(token_usage, dict):
        return {}
    total_snap = token_usage.get("total") if isinstance(token_usage.get("total"), dict) else None
    last_snap = token_usage.get("last") if isinstance(token_usage.get("last"), dict) else None
    snap = total_snap or last_snap
    if not isinstance(snap, dict):
        return {}
    raw_in = max(0, int(snap.get("inputTokens") or 0))
    cached = max(0, int(snap.get("cachedInputTokens") or 0))
    out_tok = max(0, int(snap.get("outputTokens") or 0))
    tot_tok = max(0, int(snap.get("totalTokens") or (raw_in + out_tok)))
    if not (raw_in or cached or out_tok or tot_tok):
        return {}
    non_cached_in = max(0, raw_in - cached) if cached <= raw_in else raw_in
    ctx_tokens = 0
    if isinstance(last_snap, dict):
        l_in = max(0, int(last_snap.get("inputTokens") or 0))
        l_out = max(0, int(last_snap.get("outputTokens") or 0))
        l_tot = max(0, int(last_snap.get("totalTokens") or 0))
        # In Codex TokenUsageBreakdown, inputTokens includes cachedInputTokens;
        # inputTokens + outputTokens (or totalTokens) is the exact single-request context occupancy.
        ctx_tokens = max(l_in + l_out, l_tot)
    elif cached == 0:
        ctx_tokens = max(raw_in + out_tok, tot_tok)
    ctx_window = max(0, int(token_usage.get("modelContextWindow") or token_usage.get("contextWindow") or 0))
    return {
        "input_tokens": non_cached_in,
        "output_tokens": out_tok,
        "cache_read_tokens": cached,
        "cache_write_tokens": 0,
        "cache_reported": True,
        "context_tokens": ctx_tokens,
        "context_window": ctx_window,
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


_SHELL_WRAPPER_RE = re.compile(
    r"^(?:/usr/bin/env\s+)?(?:/bin/|/usr/bin/|/opt/homebrew/bin/)?(?:zsh|bash|sh)\s+-(?:lc|c)\s+(.+)$",
    re.S,
)


def _unwrap_shell_command(raw_cmd: str) -> str:
    s = str(raw_cmd or "").strip()
    if not s:
        return ""
    m = _SHELL_WRAPPER_RE.match(s)
    if m:
        inner = m.group(1).strip()
        if len(inner) >= 2 and inner[0] == "'" and inner[-1] == "'":
            inner = inner[1:-1].replace("'\\''", "'")
        elif len(inner) >= 2 and inner[0] == '"' and inner[-1] == '"':
            inner = inner[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        s = inner.strip() or s
    return s


def _format_thread_item_tool(item: dict) -> dict[str, Any] | None:
    itype = str(item.get("type") or "")
    call_id = str(item.get("id") or "")[:64]
    raw_status = str(item.get("status") or "").lower()
    ok = raw_status not in ("failed", "declined", "error")
    if itype == "commandExecution":
        raw_c = item.get("command")
        if isinstance(raw_c, list):
            if len(raw_c) >= 3 and str(raw_c[1]) in ("-lc", "-c") and str(raw_c[0]).endswith(("zsh", "bash", "sh")):
                cmd = str(raw_c[2]).strip()
            else:
                cmd = " ".join(str(x) for x in raw_c).strip()
        else:
            cmd = _unwrap_shell_command(str(raw_c or ""))
        short_cmd = " ".join(cmd.split())
        label = f"运行命令: {short_cmd[:96]}" if short_cmd else "运行命令"
        out = str(item.get("aggregatedOutput") or "").strip()
        if len(out) > 1600:
            out = out[:1597].rstrip() + "…"
        exit_code = item.get("exitCode")
        if isinstance(exit_code, int) and exit_code != 0:
            ok = False
        return {
            "call_id": call_id,
            "name": "run_shell",
            "kind": "command",
            "label": label,
            "cmd": cmd[:600],
            "cwd": _shorten_cwd(str(item.get("cwd") or "")),
            "output": out,
            "ok": ok,
        }
    if itype == "fileChange":
        changes = item.get("changes") if isinstance(item.get("changes"), list) else []
        first_path = ""
        added = 0
        removed = 0
        for ch in changes:
            if not isinstance(ch, dict):
                continue
            if not first_path and ch.get("path"):
                first_path = str(ch["path"])
            diff_txt = str(ch.get("diff") or "")
            for dl in diff_txt.splitlines():
                if dl.startswith("+") and not dl.startswith("+++"):
                    added += 1
                elif dl.startswith("-") and not dl.startswith("---"):
                    removed += 1
        disp = Path(first_path).name if first_path else "文件"
        extra = f" (+{len(changes) - 1})" if len(changes) > 1 else ""
        return {
            "call_id": call_id,
            "name": "edit_file",
            "kind": "edit",
            "label": f"修改文件 {disp}{extra}",
            "path": first_path[:240],
            "added": added,
            "removed": removed,
            "ok": ok,
        }
    if itype == "mcpToolCall":
        srv = str(item.get("server") or "").strip()
        tool = str(item.get("tool") or "").strip()
        tname = f"{srv}.{tool}".strip(".") or "mcp_tool"
        if item.get("error"):
            ok = False
        return {
            "call_id": call_id,
            "name": tname[:64],
            "kind": "mcp",
            "label": f"MCP 工具: {tname}"[:160],
            "ok": ok,
        }
    if itype == "webSearch":
        q = str(item.get("query") or "").strip()
        return {
            "call_id": call_id,
            "name": "search_web",
            "kind": "search",
            "label": f"搜索 {q[:96]}" if q else "搜索网页",
            "ok": ok,
        }
    if itype in ("collabAgentToolCall", "collabToolCall"):
        tool = str(item.get("tool") or item.get("name") or "collab").strip()
        low = tool.lower()
        lbl_map = {
            "spawn_agent": "启动子 Agent",
            "send_input": "向子 Agent 发送协作消息",
            "followup_task": "向子 Agent 追派任务",
            "wait": "等待子 Agent 响应",
            "close_agent": "回收子 Agent 实例",
        }
        base_lbl = lbl_map.get(low, f"子 Agent 协作：{tool}")
        rec_id = str(item.get("receiverThreadIds") or item.get("agentId") or "")
        if isinstance(item.get("receiverThreadIds"), list) and item["receiverThreadIds"]:
            rec_id = str(item["receiverThreadIds"][0])
        return {
            "call_id": call_id,
            "name": tool[:64],
            "kind": "collab",
            "label": base_lbl[:160],
            "has_subagents": True,
            **({"subagent_id": rec_id[:64]} if rec_id else {}),
            "ok": ok,
        }
    if itype == "imageView":
        p = str(item.get("path") or "").strip()
        disp = Path(p).name if p else "图片"
        return {
            "call_id": call_id,
            "name": "read_file",
            "kind": "read",
            "label": f"查看文件 {disp}",
            "path": p[:240],
            "ok": ok,
        }
    return None


class _CodexAppServerClient:
    """Single warm `codex app-server --stdio` JSON-RPC process."""

    def __init__(self, *, codex_bin: str, codex_home: str, full_local: bool, env: dict[str, str], lane: str) -> None:
        self.codex_bin = codex_bin
        self.codex_home = codex_home
        self.full_local = full_local
        self.env = dict(env)
        if codex_home:
            self.env["CODEX_HOME"] = codex_home
        self.lane = lane
        self.proc: subprocess.Popen | None = None
        self._turn_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._msg_q: queue.Queue = queue.Queue()
        self._stderr_tail: deque[str] = deque(maxlen=32)
        self._req_id = 0
        self._initialized = False
        self._last_used = time.monotonic()
        self._loaded_threads: set[str] = set()

    def is_alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None and self._initialized

    def is_expired(self) -> bool:
        return (time.monotonic() - self._last_used) > _idle_ttl_sec()

    def close(self) -> None:
        self._initialized = False
        self._loaded_threads.clear()
        proc = self.proc
        self.proc = None
        if proc is None:
            return
        if proc.poll() is None:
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

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _send(self, payload: dict) -> None:
        proc = self.proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise RuntimeError("Codex app-server 进程已退出")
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

        threading.Thread(target=_read_stdout, daemon=True, name=f"veeco-cdx-out-{self.lane}").start()
        threading.Thread(target=_read_stderr, daemon=True, name=f"veeco-cdx-err-{self.lane}").start()

    def _handle_server_request(self, msg: dict) -> None:
        req_id = msg.get("id")
        method = str(msg.get("method") or "")
        if req_id is None:
            return
        decision = "accept" if self.full_local else "decline"
        if method in (
            "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval",
            "execCommandApproval",
            "applyPatchApproval",
        ):
            self._send({"id": req_id, "result": {"decision": decision}})
            return
        if method == "item/permissions/requestApproval":
            self._send({"id": req_id, "result": {"permissions": {} if not self.full_local else (msg.get("params") or {}).get("permissions", {})}})
            return
        if method == "item/tool/requestUserInput":
            self._send({"id": req_id, "result": {"answers": {}}})
            return
        if method == "mcpServer/elicitation/request":
            self._send({"id": req_id, "result": {"action": "cancel"}})
            return
        self._send({"id": req_id, "error": {"code": -32601, "message": f"Unsupported client request: {method}"}})

    def _wait_response(
        self,
        req_id: int,
        *,
        timeout: float,
        abort_ev: threading.Event | None = None,
        still_owned: Callable[[], bool] | None = None,
        on_notification: Callable[[str, dict], None] | None = None,
    ) -> dict:
        deadline = time.monotonic() + max(1.0, timeout)
        while True:
            if abort_ev is not None and abort_ev.is_set():
                raise Problem("任务已暂停或领取失效", 409)
            if still_owned is not None and not still_owned():
                raise Problem("任务已暂停或领取失效", 409)
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise CodexAppServerUnavailableError(f"Codex app-server 响应超时（req={req_id}）")
            try:
                kind, payload = self._msg_q.get(timeout=min(0.25, rem))
            except queue.Empty:
                if self.proc is None or self.proc.poll() is not None:
                    err_s = " | ".join(list(self._stderr_tail)[-4:])[:220]
                    raise CodexAppServerUnavailableError(f"Codex app-server 意外退出：{err_s}")
                continue
            if kind == "eof":
                err_s = " | ".join(list(self._stderr_tail)[-4:])[:220]
                raise CodexAppServerUnavailableError(f"Codex app-server 连接已关闭：{err_s}")
            if kind == "err":
                raise CodexAppServerUnavailableError(str(payload or "stdout 读取错误"))
            if not isinstance(payload, dict):
                continue
            if "id" in payload and "method" in payload:
                self._handle_server_request(payload)
                continue
            if payload.get("id") == req_id:
                return payload
            if "method" in payload and on_notification is not None:
                params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
                on_notification(str(payload["method"]), params)

    def ensure_started(self, *, init_timeout: float = 15.0) -> tuple[bool, int]:
        if self.is_alive() and not self.is_expired():
            return True, 0
        self.close()
        self._msg_q = queue.Queue()
        self._stderr_tail.clear()
        self._req_id = 0
        args = [self.codex_bin, "app-server", "--stdio"]
        if not self.full_local:
            args[2:2] = ["--disable", "shell_tool"]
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
            raise CodexAppServerUnavailableError(f"无法启动 codex app-server: {exc}") from exc
        self.proc = proc
        self._start_threads(proc)
        try:
            rid = self._next_id()
            self._send({
                "jsonrpc": "2.0",
                "id": rid,
                "method": "initialize",
                "params": {
                    "clientInfo": {"name": "veeco", "title": "Veeco Workbench", "version": "1.0.0"},
                },
            })
            resp = self._wait_response(rid, timeout=init_timeout)
            if "error" in resp:
                err_msg = str((resp.get("error") or {}).get("message") or resp.get("error"))
                raise CodexAppServerUnavailableError(f"app-server initialize 失败：{err_msg}")
            self._send({"jsonrpc": "2.0", "method": "initialized"})
            self._initialized = True
            self._last_used = time.monotonic()
            return False, int((time.monotonic() - t0) * 1000)
        except Exception:
            self.close()
            raise

    def interrupt_turn(self, thread_id: str, turn_id: str) -> None:
        if not thread_id or not turn_id or not self.is_alive():
            return
        try:
            rid = self._next_id()
            self._send({
                "jsonrpc": "2.0",
                "id": rid,
                "method": "turn/interrupt",
                "params": {"threadId": thread_id, "turnId": turn_id},
            })
        except Exception:
            pass


def clear_task_thread(tid: str) -> None:
    """Drop any cached in-memory thread reference for a task (called on delete/compact)."""
    clean = str(tid or "").strip()
    if not clean:
        return
    with _POOL_LOCK:
        for c in _POOL.values():
            c._loaded_threads.discard(clean)


def _checkout_client(
    *,
    codex_bin: str,
    codex_home: str,
    full_local: bool,
    env: dict[str, str],
    tid: str,
    prefer_quick: bool,
    preferred_thread_id: str = "",
    still_owned: Callable[[], bool] | None = None,
) -> tuple[_CodexAppServerClient, str]:
    base_lane = "quick" if prefer_quick else "main"
    primary_key = (codex_bin, codex_home, base_lane, full_local)
    with _POOL_LOCK:
        # Prune expired idle clients
        expired_keys = [
            k for k, c in _POOL.items()
            if c.is_expired() and not c._turn_lock.locked()
        ]
        for k in expired_keys:
            victim = _POOL.pop(k, None)
            if victim is not None:
                victim.close()

        # Prefer a warm idle client that already holds preferred_thread_id in memory
        if preferred_thread_id:
            for k, cand in _POOL.items():
                if k[0] == codex_bin and k[1] == codex_home and k[3] == full_local:
                    if preferred_thread_id in cand._loaded_threads and cand.is_alive() and not cand.is_expired():
                        if cand._turn_lock.acquire(blocking=False):
                            return cand, cand.lane

        client = _POOL.get(primary_key)
        if client is None:
            client = _CodexAppServerClient(
                codex_bin=codex_bin,
                codex_home=codex_home,
                full_local=full_local,
                env=env,
                lane=base_lane,
            )
            _POOL[primary_key] = client
        if client._turn_lock.acquire(blocking=False):
            return client, base_lane

        # Primary lane is busy with another task; spin a task-scoped warm lane so tasks run in parallel.
        alt_lane = f"task-{tid or int(time.monotonic() * 1000)}"
        alt_key = (codex_bin, codex_home, alt_lane, full_local)
        alt_client = _POOL.get(alt_key)
        if alt_client is None:
            alt_client = _CodexAppServerClient(
                codex_bin=codex_bin,
                codex_home=codex_home,
                full_local=full_local,
                env=env,
                lane=alt_lane,
            )
            _POOL[alt_key] = alt_client
    while True:
        if still_owned is not None and not still_owned():
            raise Problem("任务已暂停或领取失效", 409)
        if alt_client._turn_lock.acquire(timeout=1.0):
            return alt_client, alt_lane


def get_active_thread_id(tid: str) -> str:
    clean = str(tid or "").strip()
    if not clean:
        return ""
    with _ACTIVE_TURNS_LOCK:
        entry = _ACTIVE_TURNS.get(clean)
    return str(entry[1] or "") if entry else ""


def cancel_task(tid: str) -> bool:
    clean = str(tid or "").strip()
    if not clean:
        return False
    with _ACTIVE_TURNS_LOCK:
        entry = _ACTIVE_TURNS.get(clean)
    if entry is None:
        return False
    client, thread_id, turn_id, abort_ev = entry
    abort_ev.set()
    if thread_id and turn_id:
        client.interrupt_turn(thread_id, turn_id)
    else:
        client.close()
    return True


def shutdown_all() -> None:
    with _POOL_LOCK:
        clients = list(_POOL.values())
        _POOL.clear()
    for c in clients:
        try:
            c.close()
        except Exception:
            pass


def warmup_router_async(
    codex_bin: str,
    *,
    base_dir: Path | str,
    src_codex_home: str = "",
    work_dir: str = "",
    explicit_model: str = "",
    env: dict[str, str] | None = None,
) -> None:
    """Pre-start the tool-disabled sandbox `quick` app-server worker used by lightweight multimodal routing."""
    clean_bin = str(codex_bin or "").strip()
    if not clean_bin or not is_enabled():
        return
    clean_env = dict(env) if env is not None else {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
    base_path = Path(base_dir)
    router_cwd = Path(work_dir) if str(work_dir or "").strip() else (base_path / ".veeco_router_cwd")

    def _run() -> None:
        try:
            if not supports_app_server(clean_bin):
                return
            router_cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
            src_home = str(src_codex_home or "").strip() or (os.getenv("CODEX_HOME") or "").strip() or str(Path.home() / ".codex")
            iso_home = prepare_persistent_codex_home(
                base_path,
                src_codex_home=src_home,
                store_root="",
                line="router",
                exec_mode="sandbox",
                explicit_model=str(explicit_model or "").strip(),
                full_local=False,
                include_mcp=False,
                disable_tools=True,
                work_dir=str(router_cwd),
            )
            primary_key = (clean_bin, iso_home, "quick", False)
            with _POOL_LOCK:
                client = _POOL.get(primary_key)
                if client is not None and client.is_alive() and not client.is_expired():
                    return
                if client is None:
                    client = _CodexAppServerClient(
                        codex_bin=clean_bin,
                        codex_home=iso_home,
                        full_local=False,
                        env={**clean_env, "CODEX_HOME": iso_home},
                        lane="quick",
                    )
                    _POOL[primary_key] = client
                if not client._turn_lock.acquire(blocking=False):
                    return
            try:
                if not (client.is_alive() and not client.is_expired()):
                    client.ensure_started(init_timeout=15.0)
                    client._last_used = time.monotonic()
            finally:
                try:
                    client._turn_lock.release()
                except RuntimeError:
                    pass
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True, name="veeco-codex-router-warmup").start()


atexit.register(shutdown_all)


def prepare_persistent_codex_home(
    base_dir: Path,
    *,
    src_codex_home: str = "",
    store_root: str = "",
    line: str = "",
    exec_mode: str = "full",
    explicit_model: str = "",
    full_local: bool = True,
    include_mcp: bool = True,
    disable_tools: bool = False,
    cua_bin: str = "",
    work_dir: str = "",
) -> str:
    """Maintain a persistent per-line isolated CODEX_HOME so warm daemons retain config & MCP."""
    try:
        import tomllib as _toml
    except ImportError:
        _toml = None
    import re
    import shutil
    from . import mcp_hub

    def _tv(v: Any) -> str:
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return str(v)
        return json.dumps(str(v), ensure_ascii=False)

    scope_slug = re.sub(r"[^a-zA-Z0-9_-]", "", str(line or "global"))[:36] or "global"
    mcp_tag = "notools" if disable_tools else ("mcp" if (full_local and include_mcp) else "lean")
    iso_home = Path(base_dir) / ".veeco_codex_homes" / f"{scope_slug}-{exec_mode}-{mcp_tag}"
    iso_home.mkdir(mode=0o700, parents=True, exist_ok=True)
    src_home = Path(src_codex_home).expanduser() if src_codex_home else (Path.home() / ".codex")
    shared_entries = (
        ("auth.json", "models_cache.json", "skills", "AGENTS.md", "instructions.md")
        if (full_local and include_mcp and not disable_tools)
        else ("auth.json", "models_cache.json")
    )
    for name in shared_entries:
        src_p = src_home / name
        dst_p = iso_home / name
        if src_p.exists() and not dst_p.exists():
            try:
                os.symlink(src_p, dst_p)
            except OSError:
                if src_p.is_file():
                    try:
                        shutil.copy2(src_p, dst_p)
                    except OSError:
                        pass

    toml_lines: list[str] = ["suppress_unstable_features_warning = true"]
    src_cfg = src_home / "config.toml"
    parsed: dict[str, Any] = {}
    if src_cfg.is_file() and _toml is not None:
        try:
            loaded = _toml.loads(src_cfg.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                parsed = loaded
        except Exception:
            parsed = {}

    cfg_model = str(parsed.get("model") or "").strip()
    if not explicit_model and cfg_model:
        toml_lines.append(f"model = {_tv(cfg_model)}")
    cfg_eff = "low" if disable_tools else str(parsed.get("model_reasoning_effort") or "").strip()
    if cfg_eff:
        toml_lines.append(f"model_reasoning_effort = {_tv(cfg_eff)}")
    cfg_tier = str(parsed.get("service_tier") or "").strip()
    if cfg_tier:
        toml_lines.append(f"service_tier = {_tv(cfg_tier)}")
    cfg_provider = str(parsed.get("model_provider") or "").strip()
    if cfg_provider:
        toml_lines.append(f"model_provider = {_tv(cfg_provider)}")
        mps = parsed.get("model_providers")
        if isinstance(mps, dict) and isinstance(mps.get(cfg_provider), dict):
            mp_obj = mps[cfg_provider]
            safe_sec = re.sub(r"[^A-Za-z0-9_-]", "", cfg_provider)
            if safe_sec == cfg_provider:
                toml_lines.append(f"\n[model_providers.{safe_sec}]")
                for k, v in mp_obj.items():
                    if re.fullmatch(r"[A-Za-z0-9_-]+", str(k)) and isinstance(v, (bool, int, float, str)):
                        toml_lines.append(f"{k} = {_tv(v)}")
    feats = parsed.get("features")
    feat_lines: list[str] = []
    if isinstance(feats, dict) and feats:
        skip_feats = ("hooks", "memories", "chronicle", "shell_tool") if disable_tools else ("hooks", "memories", "chronicle")
        feat_lines = [
            f"{k} = {_tv(v)}"
            for k, v in feats.items()
            if re.fullmatch(r"[A-Za-z0-9_-]+", str(k)) and isinstance(v, bool) and k not in skip_feats
        ]
    if disable_tools:
        feat_lines.append("shell_tool = false")
    if feat_lines:
        toml_lines.append("\n[features]")
        toml_lines.extend(feat_lines)

    if full_local and include_mcp and not disable_tools and store_root:
        cmd, cmd_args, cmd_env = mcp_hub.build_hub_stdio_command(
            store_root,
            line=line,
            exec_mode=exec_mode,
            runner="codex",
            task_id="",
            include_workbench_tools=True,
        )
        toml_lines.append("\n[mcp_servers.veeco_hub]")
        toml_lines.append(f"command = {_tv(cmd)}")
        toml_lines.append("args = [" + ", ".join(_tv(a) for a in cmd_args) + "]")
        if cmd_env:
            toml_lines.append("\n[mcp_servers.veeco_hub.env]")
            for k, v in cmd_env.items():
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(k)):
                    toml_lines.append(f"{k} = {_tv(v)}")

    if full_local and include_mcp and cua_bin:
        toml_lines.append("\n[mcp_servers.cua_driver]")
        toml_lines.append(f"command = {_tv(cua_bin)}")
        toml_lines.append('args = ["mcp"]')
        perm = (os.getenv("CUA_DRIVER_PERMISSION_MODE") or "standard").strip()
        if perm:
            toml_lines.append("\n[mcp_servers.cua_driver.env]")
            toml_lines.append(f"CUA_DRIVER_PERMISSION_MODE = {_tv(perm)}")

    new_cfg_text = "\n".join(toml_lines) + "\n"
    cfg_file = iso_home / "config.toml"
    lock_key = str(iso_home.resolve())
    with _CODEX_HOME_LOCKS_GUARD:
        home_lock = _CODEX_HOME_LOCKS.setdefault(lock_key, threading.Lock())
    with home_lock:
        old_cfg_text = ""
        if cfg_file.is_file():
            try:
                old_cfg_text = cfg_file.read_text(encoding="utf-8", errors="replace")
            except OSError:
                old_cfg_text = ""
        if old_cfg_text != new_cfg_text:
            cfg_file.write_text(new_cfg_text, encoding="utf-8")
    return str(iso_home)


def run_codex_app_server_turn(
    *,
    codex_bin: str,
    tid: str,
    prompt: str,
    work_dir: str,
    full_local: bool,
    env: dict[str, str],
    codex_home: str = "",
    model: str = "",
    effort: str = "",
    service_tier: str = "",
    image_paths: list[str] | None = None,
    fallback_image_paths: list[str] | None = None,
    prefer_quick: bool = False,
    resume_thread_id: str = "",
    fallback_prompt: str = "",
    persist_thread: bool = False,
    still_owned: Callable[[], bool] | None = None,
    idle_timeout: float = 0.0,
    max_wall: float = 0.0,
    request_deadline: float | None = None,
    on_live_update: Callable[[str, list[str]], None] | None = None,
    on_stream_event: Callable[[str, dict], None] | None = None,
) -> dict[str, Any]:
    """Run one turn on a warm `codex app-server` instance with live SSE delta streaming."""
    def remaining(cap):
        if request_deadline is None:
            return cap
        left = request_deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("Codex 请求已超时")
        return min(cap, left)

    if request_deadline is None:
        if not supports_app_server(codex_bin):
            raise CodexAppServerUnavailableError("当前 codex 二进制不支持 app-server 子命令")
    elif not supports_app_server(codex_bin, timeout=remaining(2.0)):
        raise CodexHandshakeError("当前 codex 二进制不支持 app-server 子命令")

    t0 = time.monotonic()
    first_mono = 0.0
    abort_ev = threading.Event()
    clean_resume_tid = str(resume_thread_id or "").strip()
    client, _lane = _checkout_client(
        codex_bin=codex_bin,
        codex_home=codex_home,
        full_local=full_local,
        env=env,
        tid=tid,
        prefer_quick=prefer_quick,
        preferred_thread_id=clean_resume_tid,
        still_owned=(still_owned if request_deadline is None else
                     lambda: time.monotonic() < request_deadline and (still_owned is None or still_owned())),
    )
    thread_id = ""
    turn_id = ""
    if tid:
        with _ACTIVE_TURNS_LOCK:
            _ACTIVE_TURNS[tid] = (client, "", "", abort_ev)

    live_lines: list[str] = []
    text_chunks: list[str] = []
    final_chunks: list[str] = []
    seen_msg_item_ids: list[str] = []
    fallback_msg_text = ""
    thought_buf: list[str] = []
    usage_norm: dict[str, Any] = {}
    effective_model = model
    turn_completed = False
    turn_failed = False
    turn_error_msg = ""
    requested_questions: list[dict[str, Any]] = []
    last_activity = time.monotonic()

    def _capture_codex_user_input(params: Any) -> None:
        if not isinstance(params, dict):
            return
        raw_qs = params.get("questions") if isinstance(params.get("questions"), list) else []
        for idx_q, raw_q in enumerate(raw_qs[:8]):
            if not isinstance(raw_q, dict):
                continue
            q_txt = str(raw_q.get("question") or raw_q.get("prompt") or raw_q.get("header") or "").strip()
            if not q_txt:
                continue
            raw_opts = raw_q.get("options") if isinstance(raw_q.get("options"), list) else []
            norm_opts: list[dict[str, Any]] = []
            for idx_o, opt in enumerate(raw_opts[:6]):
                if isinstance(opt, str) and opt.strip():
                    norm_opts.append({"label": opt.strip()[:120], "detail": "", "recommended": idx_o == 0})
                elif isinstance(opt, dict):
                    lbl = str(opt.get("label") or opt.get("title") or "").strip()[:120]
                    if lbl:
                        norm_opts.append({
                            "label": lbl,
                            "detail": str(opt.get("description") or opt.get("detail") or "").strip()[:160],
                            "recommended": bool(opt.get("recommended")) or (idx_o == 0 and "(recommended)" in lbl.lower()),
                        })
            requested_questions.append({
                "id": str(raw_q.get("id") or f"cdxq{len(requested_questions) + 1}")[:40],
                "question": q_txt[:1500],
                "context": str(raw_q.get("header") or "").strip()[:200] if raw_q.get("header") and str(raw_q.get("header")).strip() != q_txt else "",
                "options": norm_opts,
                "allow_freeform": True,
            })

    def _push_live(line_text: str) -> None:
        clean_ln = " ".join(str(line_text or "").split()).strip()[:130]
        if not clean_ln:
            return
        if not live_lines or live_lines[-1] != clean_ln:
            live_lines.append(clean_ln)
            if len(live_lines) > 20:
                del live_lines[:-20]
        if on_live_update is not None:
            try:
                on_live_update(clean_ln, list(live_lines[-12:]))
            except Exception:
                pass

    def _on_notif(method: str, params: dict) -> None:
        nonlocal first_mono, last_activity, fallback_msg_text, usage_norm
        nonlocal turn_completed, turn_failed, turn_error_msg
        if thread_id and params.get("threadId") and str(params.get("threadId")) != thread_id:
            return
        last_activity = time.monotonic()

        if method == "item/agentMessage/delta":
            delta = str(params.get("delta") or "")
            item_id = str(params.get("itemId") or "")
            if delta:
                if not first_mono:
                    first_mono = time.monotonic()
                if item_id and item_id not in seen_msg_item_ids:
                    if seen_msg_item_ids:
                        if on_stream_event is not None:
                            on_stream_event("segment_break", {"item_id": item_id})
                        if text_chunks and not "".join(text_chunks).endswith("\n\n"):
                            text_chunks.append("\n\n")
                        final_chunks.clear()
                    seen_msg_item_ids.append(item_id)
                text_chunks.append(delta)
                final_chunks.append(delta)
                if on_stream_event is not None:
                    on_stream_event("text_delta", {"delta": delta})
        elif method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
            th = str(params.get("delta") or "")
            if th:
                if not first_mono:
                    first_mono = time.monotonic()
                if on_stream_event is not None:
                    on_stream_event("thinking_delta", {"delta": th})
                if method == "item/reasoning/summaryTextDelta":
                    thought_buf.append(th)
                    joined = "".join(thought_buf)
                    if "\n" in joined:
                        parts = joined.split("\n")
                        thought_buf.clear()
                        thought_buf.append(parts[-1])
                        for ln in parts[:-1]:
                            s_ln = ln.strip().strip("*").strip()
                            if s_ln:
                                _push_live(f"**{s_ln[:80]}**")
        elif method == "item/started":
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            tinfo = _format_thread_item_tool(item)
            if tinfo:
                if not first_mono:
                    first_mono = time.monotonic()
                if final_chunks:
                    final_chunks.clear()
                _push_live(f"正在执行：{tinfo['label']}")
                if on_stream_event is not None:
                    on_stream_event("tool_start", tinfo)
        elif method == "item/completed":
            item = params.get("item") if isinstance(params.get("item"), dict) else {}
            itype = str(item.get("type") or "")
            if itype == "agentMessage" and item.get("text"):
                fallback_msg_text = str(item["text"])
            elif itype == "reasoning":
                rem_th = "".join(thought_buf).strip().strip("*").strip()
                thought_buf.clear()
                if rem_th:
                    _push_live(f"**{rem_th.splitlines()[-1].strip()[:80]}**")
                else:
                    sums = item.get("summary")
                    if isinstance(sums, list) and sums:
                        last_s = sums[-1]
                        s_txt = str(last_s.get("text") if isinstance(last_s, dict) else last_s or "").strip().strip("*").strip()
                        if s_txt:
                            _push_live(f"**{s_txt.splitlines()[-1].strip()[:80]}**")
            else:
                tinfo = _format_thread_item_tool(item)
                if tinfo:
                    _push_live(f"已完成：{tinfo['label']}")
                    if on_stream_event is not None:
                        on_stream_event("tool_end", tinfo)
        elif method == "thread/tokenUsage/updated":
            u = _normalize_codex_usage(params.get("tokenUsage"))
            if u:
                prev_win = int(usage_norm.get("context_window") or 0)
                if not u.get("context_window") and prev_win > 0:
                    u["context_window"] = prev_win
                prev_ctx = int(usage_norm.get("context_tokens") or 0)
                if not u.get("context_tokens") and prev_ctx > 0:
                    u["context_tokens"] = prev_ctx
                usage_norm = u
        elif method == "error":
            err_obj = params.get("error") if isinstance(params.get("error"), dict) else {}
            msg_s = str(err_obj.get("message") or params.get("message") or "").strip()
            if msg_s and not bool(params.get("willRetry")):
                turn_error_msg = msg_s
        elif method == "turn/completed":
            turn_obj = params.get("turn") if isinstance(params.get("turn"), dict) else {}
            if turn_id and turn_obj.get("id") and str(turn_obj["id"]) != turn_id:
                return
            turn_completed = True
            st = str(turn_obj.get("status") or "").lower()
            if st == "failed" or (request_deadline is not None and st != "completed"):
                turn_failed = True
                err_o = turn_obj.get("error") if isinstance(turn_obj.get("error"), dict) else {}
                turn_error_msg = str(err_o.get("message") or turn_error_msg or "Codex 回合执行失败")
            for it in turn_obj.get("items") or []:
                if isinstance(it, dict) and it.get("type") == "agentMessage" and it.get("text"):
                    fallback_msg_text = str(it["text"])

    session_resumed = False
    try:
        try:
            was_warm, init_ms = client.ensure_started(init_timeout=remaining(18.0))
        except CodexAppServerUnavailableError as exc:
            if request_deadline is None:
                raise
            raise CodexHandshakeError(str(exc)) from exc
        client._drain_queue()
        # Inject task-specific env vars via shell_environment_policy / cwd context when needed
        t_sess0 = time.monotonic()
        eff_prompt = prompt
        eff_image_paths = image_paths

        def _start_fresh_thread() -> str:
            nonlocal effective_model
            th_p: dict[str, Any] = {
                "cwd": work_dir,
                "approvalPolicy": "never",
                "sandbox": "danger-full-access" if full_local else "read-only",
                "ephemeral": not persist_thread,
            }
            if model:
                th_p["model"] = model
            if service_tier:
                th_p["serviceTier"] = service_tier
            remaining(15.0)
            rid_s = client._next_id()
            client._send({"jsonrpc": "2.0", "id": rid_s, "method": "thread/start", "params": th_p})
            resp_s = client._wait_response(rid_s, timeout=remaining(15.0), abort_ev=abort_ev, still_owned=still_owned)
            if "error" in resp_s:
                err_m = str((resp_s.get("error") or {}).get("message") or resp_s.get("error"))
                raise Problem(f"Codex 创建会话失败：{err_m[:220]}", 502)
            s_res = resp_s.get("result") if isinstance(resp_s.get("result"), dict) else {}
            if s_res.get("model"):
                effective_model = str(s_res["model"])
            s_obj = s_res.get("thread") if isinstance(s_res.get("thread"), dict) else {}
            new_tid = str(s_obj.get("id") or "")
            if not new_tid:
                raise CodexAppServerUnavailableError("thread/start 未返回 thread.id")
            if persist_thread:
                client._loaded_threads.add(new_tid)
            return new_tid

        if clean_resume_tid:
            if was_warm and clean_resume_tid in client._loaded_threads:
                thread_id = clean_resume_tid
                session_resumed = True
            else:
                res_p: dict[str, Any] = {
                    "threadId": clean_resume_tid,
                    "cwd": work_dir,
                    "approvalPolicy": "never",
                    "sandbox": "danger-full-access" if full_local else "read-only",
                }
                if model:
                    res_p["model"] = model
                if service_tier:
                    res_p["serviceTier"] = service_tier
                rid_r = client._next_id()
                client._send({"jsonrpc": "2.0", "id": rid_r, "method": "thread/resume", "params": res_p})
                resp_r = client._wait_response(rid_r, timeout=remaining(15.0), abort_ev=abort_ev, still_owned=still_owned)
                if "error" not in resp_r:
                    r_res = resp_r.get("result") if isinstance(resp_r.get("result"), dict) else {}
                    if r_res.get("model"):
                        effective_model = str(r_res["model"])
                    r_obj = r_res.get("thread") if isinstance(r_res.get("thread"), dict) else {}
                    thread_id = str(r_obj.get("id") or clean_resume_tid)
                    client._loaded_threads.add(thread_id)
                    session_resumed = True
                else:
                    client._loaded_threads.discard(clean_resume_tid)
                    eff_prompt = fallback_prompt or prompt
                    if fallback_image_paths is not None:
                        eff_image_paths = fallback_image_paths

        if not thread_id:
            thread_id = _start_fresh_thread()
            session_resumed = False
        session_new_ms = int((time.monotonic() - t_sess0) * 1000)

        def _build_turn_params(active_tid: str, text_prompt: str, img_list: list[str] | None = None) -> dict[str, Any]:
            in_items: list[dict[str, Any]] = [{"type": "text", "text": text_prompt}]
            for img_p in img_list or []:
                if img_p:
                    in_items.append({"type": "localImage", "path": str(img_p)})
            tp: dict[str, Any] = {
                "threadId": active_tid,
                "cwd": work_dir,
                "approvalPolicy": "never",
                "sandboxPolicy": (
                    {"type": "dangerFullAccess"}
                    if full_local
                    else {"type": "readOnly", "networkAccess": False}
                ),
                "input": in_items,
            }
            if model:
                tp["model"] = model
            if effort in ("minimal", "low", "medium", "high", "xhigh"):
                tp["effort"] = effort
            if service_tier:
                tp["serviceTier"] = service_tier
            return tp

        turn_params = _build_turn_params(thread_id, eff_prompt, eff_image_paths)
        remaining(20.0)
        rid_turn = client._next_id()
        client._send({"jsonrpc": "2.0", "id": rid_turn, "method": "turn/start", "params": turn_params})
        resp_turn = client._wait_response(
            rid_turn,
            timeout=remaining(20.0),
            abort_ev=abort_ev,
            still_owned=still_owned,
            on_notification=_on_notif,
        )
        if "error" in resp_turn and session_resumed and request_deadline is None:
            # Transparent fallback if in-memory/persisted thread was evicted server-side
            client._loaded_threads.discard(thread_id)
            thread_id = _start_fresh_thread()
            session_resumed = False
            eff_prompt = fallback_prompt or prompt
            if fallback_image_paths is not None:
                eff_image_paths = fallback_image_paths
            turn_params = _build_turn_params(thread_id, eff_prompt, eff_image_paths)
            rid_turn = client._next_id()
            client._send({"jsonrpc": "2.0", "id": rid_turn, "method": "turn/start", "params": turn_params})
            resp_turn = client._wait_response(
                rid_turn,
                timeout=remaining(20.0),
                abort_ev=abort_ev,
                still_owned=still_owned,
                on_notification=_on_notif,
            )
        if "error" in resp_turn:
            err_msg = str((resp_turn.get("error") or {}).get("message") or resp_turn.get("error"))
            raise Problem(f"Codex 启动回合失败：{err_msg[:220]}", 502)
        turn_res = resp_turn.get("result") if isinstance(resp_turn.get("result"), dict) else {}
        turn_obj = turn_res.get("turn") if isinstance(turn_res.get("turn"), dict) else {}
        turn_id = str(turn_obj.get("id") or "")
        if str(turn_obj.get("status") or "").lower() in ("completed", "failed", "interrupted"):
            _on_notif("turn/completed", {"threadId": thread_id, "turn": turn_obj})
        if tid:
            with _ACTIVE_TURNS_LOCK:
                _ACTIVE_TURNS[tid] = (client, thread_id, turn_id, abort_ev)

        last_hb = time.monotonic()
        while not turn_completed:
            if abort_ev.is_set():
                client.interrupt_turn(thread_id, turn_id)
                raise Problem("任务已暂停或领取失效", 409)
            now_mono = time.monotonic()
            if still_owned is not None and (now_mono - last_hb) >= 1.0:
                last_hb = now_mono
                if not still_owned():
                    client.interrupt_turn(thread_id, turn_id)
                    raise Problem("任务已暂停或领取失效", 409)
            if max_wall > 0 and (now_mono - t0) > max_wall:
                client.interrupt_turn(thread_id, turn_id)
                client.close()
                raise Problem(f"codex 单阶段持续超过 {round(max_wall / 3600, 1)} 小时上限，已中止并释放工位")
            if idle_timeout > 0 and (now_mono - last_activity) > idle_timeout:
                client.interrupt_turn(thread_id, turn_id)
                client.close()
                raise Problem(f"codex 连续 {max(1, round(idle_timeout / 60))} 分钟无输出或进展，已中止并释放工位")

            try:
                kind, payload = client._msg_q.get(timeout=remaining(0.25))
            except queue.Empty:
                if client.proc is None or client.proc.poll() is not None:
                    err_s = " | ".join(list(client._stderr_tail)[-4:])[:220]
                    client.close()
                    raise Problem(f"codex 进程意外退出：{err_s}", 502)
                continue

            if kind == "eof":
                err_s = " | ".join(list(client._stderr_tail)[-4:])[:220]
                client.close()
                if request_deadline is None and ("".join(text_chunks).strip() or fallback_msg_text.strip()):
                    break
                raise Problem(f"codex 连接意外断开：{err_s}", 502)
            if kind == "err":
                client.close()
                raise Problem(f"codex 通信异常：{payload}", 502)
            if not isinstance(payload, dict):
                continue
            if "id" in payload and "method" in payload:
                if str(payload.get("method") or "") == "item/tool/requestUserInput":
                    _capture_codex_user_input(payload.get("params"))
                client._handle_server_request(payload)
                continue
            if "method" in payload:
                n_params = payload.get("params") if isinstance(payload.get("params"), dict) else {}
                _on_notif(str(payload["method"]), n_params)

        client._last_used = time.monotonic()
    except Exception:
        # Never return a client with an unresolved turn to the quick pool.
        if request_deadline is not None:
            client.close()
        raise
    finally:
        if tid:
            with _ACTIVE_TURNS_LOCK:
                _ACTIVE_TURNS.pop(tid, None)
        client._turn_lock.release()

    final_text = ("".join(final_chunks).strip() or fallback_msg_text.strip() or "".join(text_chunks).strip())
    if turn_failed and (request_deadline is not None or not final_text):
        raise Problem(f"codex 执行失败：{turn_error_msg[:240]}", 502)
    if not final_text:
        detail = f"：{turn_error_msg[:200]}" if turn_error_msg else ""
        raise Problem(f"codex 未返回文本输出{detail}", 502)

    if usage_norm and on_stream_event is not None:
        on_stream_event("usage", {"usage": usage_norm, "model": effective_model})

    wall_ms = int((time.monotonic() - t0) * 1000)
    ttfo_ms = int(((first_mono or time.monotonic()) - t0) * 1000)
    return {
        "text": final_text,
        "model": effective_model,
        "usage": usage_norm,
        "session_id": thread_id,
        "session_resumed": session_resumed,
        "ttfo_ms": max(0, ttfo_ms),
        "session_new_ms": session_new_ms,
        "app_server_init_ms": init_ms,
        "app_server_warm": was_warm,
        "runner_wall_ms": max(0, wall_ms),
        **({"requested_questions": requested_questions} if requested_questions else {}),
    }
