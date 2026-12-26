"""Claude Code CLI streaming client (`--output-format stream-json`) with
per-task `--resume` session reuse and non-destructive external model injection.
"""
from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import threading
import time
from typing import Any, Callable

from .store import Problem

_LOCK = threading.Lock()
_ACTIVE_PROCS: dict[str, subprocess.Popen] = {}
_TASK_SESSIONS: dict[str, str] = {}
_MAX_SESSION_CACHE = 128


class ClaudeStreamUnavailableError(RuntimeError):
    """Raised when Claude CLI cannot run in stream-json mode; caller may fall back."""


def is_enabled() -> bool:
    raw = (os.getenv("APLIOT_CLAUDE_STREAM") or "1").strip().lower()
    return raw not in ("0", "false", "off", "no")


def get_task_session(tid: str) -> str:
    clean = str(tid or "").strip()
    if not clean:
        return ""
    with _LOCK:
        return _TASK_SESSIONS.get(clean, "")


def set_task_session(tid: str, session_id: str) -> None:
    clean = str(tid or "").strip()
    sid = str(session_id or "").strip()
    if not clean or not sid:
        return
    with _LOCK:
        _TASK_SESSIONS[clean] = sid
        if len(_TASK_SESSIONS) > _MAX_SESSION_CACHE:
            oldest = next(iter(_TASK_SESSIONS))
            _TASK_SESSIONS.pop(oldest, None)


def clear_task_session(tid: str) -> None:
    clean = str(tid or "").strip()
    if not clean:
        return
    with _LOCK:
        _TASK_SESSIONS.pop(clean, None)


def build_claude_env_for_provider(
    base_env: dict[str, str],
    external_provider_cfg: dict | None = None,
) -> dict[str, str]:
    """Return a subprocess env dict with optional Anthropic-compatible external model injection.

    Never mutates `~/.claude/settings.json`; overrides stay strictly scoped to the child process.
    """
    env = dict(base_env or os.environ)
    if not isinstance(external_provider_cfg, dict):
        return env
    proto = str(external_provider_cfg.get("protocol") or "anthropic").strip().lower()
    if proto != "anthropic":
        return env
    base_url = str(external_provider_cfg.get("base_url") or "").strip().rstrip("/")
    secret = str(external_provider_cfg.get("_secret") or external_provider_cfg.get("api_key") or "").strip()
    model = str(external_provider_cfg.get("model") or "").strip()
    if base_url:
        if base_url.endswith("/v1/messages"):
            base_url = base_url[: -len("/v1/messages")]
        elif base_url.endswith("/messages"):
            base_url = base_url[: -len("/messages")]
        env["ANTHROPIC_BASE_URL"] = base_url
    if secret:
        env["ANTHROPIC_AUTH_TOKEN"] = secret
        env["ANTHROPIC_API_KEY"] = secret
    if model:
        env["ANTHROPIC_MODEL"] = model
        env["ANTHROPIC_SMALL_FAST_MODEL"] = model
    return env


def cancel_task(tid: str) -> bool:
    clean = str(tid or "").strip()
    if not clean:
        return False
    with _LOCK:
        proc = _ACTIVE_PROCS.get(clean)
    if proc is None or proc.poll() is not None:
        return False
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        try:
            proc.terminate()
        except OSError:
            pass
    return True


def _extract_usage(raw_usage: dict | None) -> dict[str, Any]:
    if not isinstance(raw_usage, dict):
        return {}
    in_tok = int(raw_usage.get("input_tokens") or 0)
    out_tok = int(raw_usage.get("output_tokens") or 0)
    cache_read = int(raw_usage.get("cache_read_input_tokens") or 0)
    cache_write = int(raw_usage.get("cache_creation_input_tokens") or 0)
    if not (in_tok or out_tok or cache_read or cache_write):
        return {}
    return {
        "input_tokens": max(0, in_tok),
        "output_tokens": max(0, out_tok),
        "cache_read_tokens": max(0, cache_read),
        "cache_write_tokens": max(0, cache_write),
        "cache_reported": bool("cache_read_input_tokens" in raw_usage or "cache_creation_input_tokens" in raw_usage),
    }


def _kill_proc(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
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


def run_claude_stream_turn(
    *,
    claude_bin: str,
    tid: str,
    prompt: str,
    work_dir: str,
    full_local: bool,
    env: dict[str, str],
    model: str = "",
    effort: str = "",
    context_window: str = "",
    mcp_cfg_file: str = "",
    external_provider_cfg: dict | None = None,
    resume_session: bool = True,
    resume_session_id: str = "",
    fallback_prompt: str = "",
    still_owned: Callable[[], bool] | None = None,
    idle_timeout: float = 0.0,
    max_wall: float = 0.0,
    on_live_update: Callable[[str, list[str]], None] | None = None,
    on_stream_event: Callable[[str, dict], None] | None = None,
    is_review: bool = False,
) -> dict[str, Any]:
    """Execute one Claude Code turn in streaming NDJSON mode (`stream-json`)."""
    t0 = time.monotonic()
    first_mono = 0.0
    prev_sid = str(resume_session_id or "").strip() if resume_session else ""
    if not prev_sid and resume_session:
        prev_sid = get_task_session(tid)

    args: list[str] = [
        claude_bin,
        "-p",
        "--output-format", "stream-json",
        "--verbose",
        "--include-partial-messages",
    ]
    if full_local:
        args.extend(["--permission-mode", "bypassPermissions"])
        if mcp_cfg_file:
            args.extend(["--strict-mcp-config", "--mcp-config", mcp_cfg_file])
    else:
        args.extend(["--tools", ""])
    if prev_sid:
        args.extend(["--resume", prev_sid])
    if model:
        args.extend(["--model", model])
    if effort in ("minimal", "low", "medium", "high", "xhigh", "max"):
        args.extend(["--effort", effort])
    if context_window:
        args.extend(["--autocompact", context_window])

    proc_env = build_claude_env_for_provider(env, external_provider_cfg)
    try:
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=work_dir,
            env=proc_env,
            start_new_session=True,
        )
    except OSError as exc:
        raise ClaudeStreamUnavailableError(f"无法启动 claude stream-json: {exc}") from exc

    if tid:
        with _LOCK:
            _ACTIVE_PROCS[tid] = proc

    msg_q: queue.Queue = queue.Queue()
    err_tail: deque[str] = deque(maxlen=24)

    def _read_stdout():
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                ln = raw.decode("utf-8", "replace").strip()
                if not ln:
                    continue
                try:
                    obj = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                msg_q.put(("msg", obj))
        except Exception as exc:
            msg_q.put(("err", str(exc)))
        finally:
            msg_q.put(("eof", None))

    def _read_stderr():
        try:
            assert proc.stderr is not None
            for raw in proc.stderr:
                ln = raw.decode("utf-8", "replace").strip()
                if ln:
                    err_tail.append(ln[:240])
        except Exception:
            pass

    threading.Thread(target=_read_stdout, daemon=True, name="claude-stream-out").start()
    threading.Thread(target=_read_stderr, daemon=True, name="claude-stream-err").start()

    try:
        if proc.stdin is not None:
            proc.stdin.write(prompt.encode("utf-8"))
            proc.stdin.close()
    except OSError:
        pass

    text_chunks: list[str] = []
    final_chunks: list[str] = []
    active_tool_blocks: dict[int, dict[str, Any]] = {}
    fallback_text = ""
    live_lines: list[str] = []
    thought_buf: list[str] = []
    session_id = prev_sid
    effective_model = model
    usage_norm: dict[str, Any] = {}
    last_step_ctx = 0
    reported_ctx_window = 0
    is_error_result = False
    error_detail = ""
    last_activity = time.monotonic()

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

    try:
        while True:
            if still_owned is not None and not still_owned():
                _kill_proc(proc)
                raise Problem("任务已暂停或领取失效", 409)
            now_mono = time.monotonic()
            if max_wall > 0 and (now_mono - t0) > max_wall:
                _kill_proc(proc)
                raise Problem(f"Claude 执行超过最大时长 {int(max_wall)} 秒", 504)
            if idle_timeout > 0 and (now_mono - last_activity) > idle_timeout:
                _kill_proc(proc)
                raise Problem(f"Claude 连续 {int(idle_timeout)} 秒无输出，已自动中止", 504)

            try:
                kind, payload = msg_q.get(timeout=0.35)
            except queue.Empty:
                if proc.poll() is not None:
                    break
                continue

            if kind == "eof":
                break
            if kind == "err":
                error_detail = str(payload or "")
                break
            if not isinstance(payload, dict):
                continue

            last_activity = time.monotonic()
            mtype = str(payload.get("type") or "")
            if payload.get("session_id"):
                session_id = str(payload["session_id"])

            if mtype == "system":
                if payload.get("model"):
                    effective_model = str(payload["model"])
            elif mtype == "stream_event":
                ev = payload.get("event") or {}
                if not isinstance(ev, dict):
                    continue
                etype = str(ev.get("type") or "")
                blk_idx = int(ev.get("index") or 0)
                if etype == "content_block_start":
                    blk = ev.get("content_block") or {}
                    if isinstance(blk, dict) and blk.get("type") == "tool_use":
                        tname = str(blk.get("name") or "")
                        call_id = str(blk.get("id") or f"claude_{blk_idx}")[:64]
                        if tname:
                            if not first_mono:
                                first_mono = time.monotonic()
                            if final_chunks:
                                final_chunks.clear()
                                if on_stream_event is not None:
                                    on_stream_event("segment_break", {})
                            active_tool_blocks[blk_idx] = {"id": call_id, "name": tname, "json_parts": []}
                            lbl = f"调用工具 {tname}"
                            _push_live(lbl)
                            if on_stream_event is not None:
                                on_stream_event("tool_start", {"call_id": call_id, "name": tname, "label": lbl})
                elif etype == "content_block_delta":
                    delta = ev.get("delta") or {}
                    if not isinstance(delta, dict):
                        continue
                    dtype = str(delta.get("type") or "")
                    if dtype == "text_delta":
                        txt = str(delta.get("text") or "")
                        if txt:
                            if not first_mono:
                                first_mono = time.monotonic()
                            text_chunks.append(txt)
                            final_chunks.append(txt)
                            if on_stream_event is not None:
                                on_stream_event("text_delta", {"delta": txt})
                    elif dtype == "input_json_delta":
                        pj = str(delta.get("partial_json") or "")
                        tb = active_tool_blocks.get(blk_idx)
                        if pj and tb is not None and sum(len(x) for x in tb["json_parts"]) < 4096:
                            tb["json_parts"].append(pj)
                    elif dtype == "thinking_delta":
                        th = str(delta.get("thinking") or "")
                        if th:
                            if not first_mono:
                                first_mono = time.monotonic()
                            if on_stream_event is not None:
                                on_stream_event("thinking_delta", {"delta": th})
                            thought_buf.append(th)
                            joined = "".join(thought_buf)
                            if "\n" in joined:
                                parts = joined.split("\n")
                                thought_buf.clear()
                                thought_buf.append(parts[-1])
                                for ln in parts[:-1]:
                                    if ln.strip():
                                        _push_live(ln)
                elif etype == "content_block_stop":
                    tb = active_tool_blocks.pop(blk_idx, None)
                    if tb is not None and tb.get("json_parts") and on_stream_event is not None:
                        try:
                            inp = json.loads("".join(tb["json_parts"]))
                        except json.JSONDecodeError:
                            inp = {}
                        if isinstance(inp, dict):
                            extra: dict[str, Any] = {"call_id": tb["id"], "name": tb["name"]}
                            fpath = str(inp.get("file_path") or inp.get("path") or "").strip()
                            cmd_s = str(inp.get("command") or "").strip()
                            desc_s = str(inp.get("description") or inp.get("query") or inp.get("pattern") or "").strip()
                            if fpath:
                                extra["path"] = fpath[:240]
                            if cmd_s:
                                extra["cmd"] = cmd_s[:600]
                            if tb["name"] in ("Task", "Agent"):
                                sub_type = str(inp.get("subagent_type") or "").strip()
                                extra["has_subagents"] = True
                                if sub_type:
                                    extra["subagent_type"] = sub_type[:40]
                                if desc_s or sub_type:
                                    extra["subagent_role"] = (desc_s or sub_type)[:64]
                                extra["label"] = f"启动子 Agent · {(desc_s or sub_type)[:80]}" if (desc_s or sub_type) else "启动子 Agent"
                            elif tb["name"] == "TodoWrite" and isinstance(inp.get("todos"), list):
                                clean_todos = [
                                    {
                                        "title": str(it.get("content") or it.get("title") or "").strip()[:120],
                                        "status": "done" if it.get("status") == "completed" else str(it.get("status") or "pending").strip().lower(),
                                    }
                                    for it in inp["todos"][:16]
                                    if isinstance(it, dict) and str(it.get("content") or it.get("title") or "").strip()
                                ]
                                if clean_todos:
                                    extra["todo_steps"] = clean_todos
                                extra["label"] = "更新执行清单"
                            elif desc_s:
                                extra["label"] = desc_s[:140]
                            elif fpath:
                                extra["label"] = f"{tb['name']} {Path(fpath).name}"[:140]
                            elif cmd_s:
                                extra["label"] = cmd_s[:140]
                            if len(extra) > 2:
                                on_stream_event("tool_start", extra)
            elif mtype == "user":
                u_msg = payload.get("message") or {}
                if isinstance(u_msg, dict) and on_stream_event is not None:
                    for blk in u_msg.get("content") or []:
                        if isinstance(blk, dict) and blk.get("type") == "tool_result":
                            t_id = str(blk.get("tool_use_id") or "")[:64]
                            is_err = bool(blk.get("is_error"))
                            out_txt = ""
                            rc = blk.get("content")
                            if isinstance(rc, str):
                                out_txt = rc.strip()
                            elif isinstance(rc, list):
                                out_txt = "\n".join(str(x.get("text") or "").strip() for x in rc if isinstance(x, dict) and x.get("text")).strip()
                            if t_id:
                                ev_payload: dict[str, Any] = {"call_id": t_id, "ok": not is_err}
                                if out_txt:
                                    ev_payload["output"] = out_txt[:1200]
                                on_stream_event("tool_end", ev_payload)
            elif mtype == "assistant":
                msg_obj = payload.get("message") or {}
                if isinstance(msg_obj, dict):
                    if msg_obj.get("model"):
                        effective_model = str(msg_obj["model"])
                    u = _extract_usage(msg_obj.get("usage"))
                    if u:
                        step_ctx = u["input_tokens"] + u["cache_read_tokens"] + u["cache_write_tokens"] + u["output_tokens"]
                        if step_ctx > 0:
                            last_step_ctx = step_ctx
                        usage_norm = {
                            **u,
                            "context_tokens": last_step_ctx,
                            "context_window": reported_ctx_window,
                        }
                    for blk in msg_obj.get("content") or []:
                        if not isinstance(blk, dict):
                            continue
                        if blk.get("type") == "text" and blk.get("text") and not text_chunks:
                            fallback_text = str(blk["text"])
                        elif blk.get("type") == "tool_use" and blk.get("name"):
                            lbl = f"调用工具 {blk['name']}"
                            _push_live(lbl)
            elif mtype == "rate_limit_event":
                rl_info = payload.get("rate_limit_info") if isinstance(payload.get("rate_limit_info"), dict) else payload
                try:
                    from . import agent_quota as _aq
                    _aq.record_passive_claude_rate_limit(rl_info, store_root=os.getenv("APLIOT_DATA_DIR") or None)
                except Exception:
                    pass
            elif mtype == "result":
                if payload.get("is_error"):
                    is_error_result = True
                    error_detail = str(payload.get("result") or payload.get("error") or "Claude 返回错误")
                elif payload.get("result") and not text_chunks:
                    fallback_text = str(payload["result"])
                model_usage = payload.get("modelUsage")
                if isinstance(model_usage, dict):
                    for mu in model_usage.values():
                        if isinstance(mu, dict):
                            cw_v = int(mu.get("contextWindow") or mu.get("context_window") or 0)
                            if cw_v > 0:
                                reported_ctx_window = cw_v
                                break
                u = _extract_usage(payload.get("usage"))
                if u:
                    ctx_v = last_step_ctx
                    if ctx_v <= 0 and not u.get("cache_read_tokens"):
                        ctx_v = u["input_tokens"] + u["cache_write_tokens"] + u["output_tokens"]
                    usage_norm = {
                        **u,
                        "context_tokens": ctx_v,
                        "context_window": reported_ctx_window,
                    }
                elif usage_norm and reported_ctx_window > 0:
                    usage_norm["context_window"] = reported_ctx_window

        rc = proc.wait(timeout=5)
        if full_local:
            from . import task_background
            task_background.track_after_exit(env, getattr(proc, "pid", 0))
    finally:
        if tid:
            with _LOCK:
                if _ACTIVE_PROCS.get(tid) is proc:
                    _ACTIVE_PROCS.pop(tid, None)
        _kill_proc(proc)
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass

    final_text = ("".join(final_chunks).strip() or "".join(text_chunks).strip() or fallback_text.strip())
    if rc != 0 or is_error_result:
        err_msg = error_detail or " | ".join(list(err_tail)[-4:]) or final_text
        if prev_sid and (not final_text or is_error_result) and ("session" in err_msg.lower() or "resume" in err_msg.lower() or "not found" in err_msg.lower()):
            clear_task_session(tid)
            if fallback_prompt:
                return run_claude_stream_turn(
                    claude_bin=claude_bin,
                    tid=tid,
                    prompt=fallback_prompt,
                    work_dir=work_dir,
                    full_local=full_local,
                    env=env,
                    model=model,
                    effort=effort,
                    context_window=context_window,
                    mcp_cfg_file=mcp_cfg_file,
                    external_provider_cfg=external_provider_cfg,
                    resume_session=False,
                    resume_session_id="",
                    fallback_prompt="",
                    still_owned=still_owned,
                    idle_timeout=idle_timeout,
                    max_wall=max_wall,
                    on_live_update=on_live_update,
                    on_stream_event=on_stream_event,
                    is_review=is_review,
                )
        if (not final_text or is_error_result) and ("unknown option" in err_msg.lower() or "stream-json" in err_msg.lower()):
            raise ClaudeStreamUnavailableError(err_msg)
        from .agents import classify_provider_error, sanitize_provider_error_text
        combined_err = "\n".join(x for x in (error_detail, final_text, " | ".join(list(err_tail)[-4:])) if x)
        prov_err = classify_provider_error(
            combined_err,
            runner="claude",
            is_review=is_review,
            is_error=True,
            returncode=int(rc or 0),
        )
        if prov_err is not None:
            raise Problem(prov_err["message"], prov_err["http_status"])
        if is_error_result:
            safe_detail = sanitize_provider_error_text(error_detail or final_text) or "提供方返回错误"
            raise Problem(f"Claude 执行失败：{safe_detail}", 502)
        if rc != 0 and not final_text:
            safe_detail = sanitize_provider_error_text(err_msg) or "进程异常退出"
            raise Problem(f"Claude 执行失败（exit {rc}）：{safe_detail}", 502)

    if session_id and tid:
        set_task_session(tid, session_id)
    if usage_norm and on_stream_event is not None:
        on_stream_event("usage", {"usage": usage_norm, "model": effective_model})

    wall_ms = int((time.monotonic() - t0) * 1000)
    ttfo_ms = int(((first_mono or time.monotonic()) - t0) * 1000)
    return {
        "text": final_text,
        "session_id": session_id,
        "resumed": bool(prev_sid and session_id == prev_sid),
        "model": effective_model,
        "usage": usage_norm,
        "ttfo_ms": ttfo_ms,
        "runner_wall_ms": wall_ms,
    }
