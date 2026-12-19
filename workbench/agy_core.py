"""Default Google Antigravity SDK Agent Core adapter & loopback OpenAI bridge for Veeco standalone models."""
from __future__ import annotations

import asyncio
import functools
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .store import Problem


def sdk_available() -> bool:
    """Return True when the `google-antigravity` Python package can be imported."""
    try:
        return importlib.util.find_spec("google.antigravity") is not None
    except Exception:
        return False


@functools.lru_cache(maxsize=1)
def sdk_version() -> str:
    """Return the installed `google-antigravity` package version or empty string."""
    try:
        return str(importlib.metadata.version("google-antigravity") or "")
    except Exception:
        return ""


def is_enabled() -> bool:
    """Return True when AGY SDK should serve as the default Agent Core for standalone models."""
    raw = (os.getenv("APLIOT_AGY_CORE") or "").strip().lower()
    if raw in ("0", "false", "off", "direct", "disabled"):
        return False
    return sdk_available()


def core_status() -> dict:
    """Expose runtime readiness metadata for health, providers API, and UI."""
    avail = sdk_available()
    enabled = is_enabled()
    return {
        "engine": "google-antigravity",
        "label": "Antigravity Agent Core",
        "available": avail,
        "enabled": enabled,
        "version": sdk_version() if avail else "",
    }


def _should_use_native_gemini(provider_cfg: dict) -> bool:
    if not isinstance(provider_cfg, dict):
        return False
    pid = str(provider_cfg.get("id") or "").strip().lower()
    secret = str(provider_cfg.get("_secret") or "").strip()
    base = str(provider_cfg.get("base_url") or "").strip().lower()
    if pid != "gemini" or not secret:
        return False
    return (not base) or ("generativelanguage.googleapis.com" in base)


def _should_use_direct_local_openai(provider_cfg: dict) -> bool:
    if not isinstance(provider_cfg, dict):
        return False
    proto = str(provider_cfg.get("protocol") or "openai").strip().lower()
    secret = str(provider_cfg.get("_secret") or "").strip()
    base = str(provider_cfg.get("base_url") or "").strip()
    if proto == "anthropic" or secret or not base:
        return False
    try:
        host = (urllib.parse.urlsplit(base).hostname or "").strip().lower()
        return host in ("127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def _chat_completion_to_sse_chunks(completion: dict, fallback_model: str = "model") -> bytes:
    """Convert a non-streaming OpenAI chat completion JSON object into SSE chunk lines."""
    cid = str(completion.get("id") or f"chatcmpl-{secrets.token_hex(6)}")
    created = int(completion.get("created") or time.time())
    model = str(completion.get("model") or fallback_model or "model")
    choices = completion.get("choices") or []
    ch0 = choices[0] if choices and isinstance(choices[0], dict) else {}
    msg = ch0.get("message") if isinstance(ch0.get("message"), dict) else {}
    finish_reason = ch0.get("finish_reason") or "stop"
    content = str(msg.get("content") or "")
    tool_calls = msg.get("tool_calls") or []

    chunks: list[bytes] = []

    def _emit(delta: dict, f_reason: str | None = None, usage: dict | None = None) -> None:
        obj: dict = {
            "id": cid,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": f_reason}],
        }
        if usage:
            obj["usage"] = usage
        chunks.append(f"data: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8"))

    _emit({"role": "assistant"})
    if content:
        _emit({"content": content})
    if isinstance(tool_calls, list):
        for idx, tc in enumerate(tool_calls):
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
            _emit({
                "tool_calls": [{
                    "index": idx,
                    "id": str(tc.get("id") or f"call_{secrets.token_hex(5)}"),
                    "type": "function",
                    "function": {
                        "name": str(fn.get("name") or ""),
                        "arguments": fn.get("arguments") if isinstance(fn.get("arguments"), str)
                        else json.dumps(fn.get("arguments") or {}, ensure_ascii=False),
                    },
                }],
            })
    _emit({}, f_reason=finish_reason, usage=completion.get("usage") if isinstance(completion.get("usage"), dict) else None)
    chunks.append(b"data: [DONE]\n\n")
    return b"".join(chunks)


class ProviderOpenAIBridge:
    """Ephemeral loopback OpenAI Chat Completions proxy injecting auth & Anthropic translation."""

    def __init__(self, provider_cfg: dict, *, chat_fn=None, timeout: int = 120):
        self.provider_cfg = dict(provider_cfg or {})
        self.chat_fn = chat_fn
        self.timeout = timeout
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url = ""

    def __enter__(self) -> "ProviderOpenAIBridge":
        bridge = self

        class _BridgeHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):  # noqa: A002
                return

            def _send_json(self, code: int, obj: dict) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                clean_path = self.path.split("?", 1)[0]
                if clean_path in ("/v1/models", "/models"):
                    mid = str(bridge.provider_cfg.get("model") or "local-model")
                    self._send_json(200, {
                        "object": "list",
                        "data": [{"id": mid, "object": "model", "created": int(time.time()), "owned_by": "veeco"}],
                    })
                    return
                self._send_json(404, {"error": {"message": "Not found"}})

            def do_POST(self) -> None:  # noqa: N802
                clean_path = self.path.split("?", 1)[0]
                if clean_path not in ("/v1/chat/completions", "/chat/completions"):
                    self._send_json(404, {"error": {"message": "Not found"}})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    length = 0
                raw_body = self.rfile.read(max(0, min(length, 16 * 1024 * 1024)))
                try:
                    req_obj = json.loads(raw_body.decode("utf-8")) if raw_body else {}
                    if not isinstance(req_obj, dict):
                        raise ValueError("object expected")
                except Exception:
                    self._send_json(400, {"error": {"message": "Invalid JSON payload"}})
                    return
                bridge._forward_chat_request(self, req_obj)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _BridgeHandler)
        self._thread = threading.Thread(target=self._server.serve_forever, name="veeco-agy-model-bridge", daemon=True)
        self._thread.start()
        self.base_url = f"http://127.0.0.1:{self._server.server_port}/v1"
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None

    def _forward_chat_request(self, req_handler: BaseHTTPRequestHandler, req_obj: dict) -> None:
        from . import providers

        cfg = self.provider_cfg
        proto = str(cfg.get("protocol") or "openai").strip().lower()
        secret = str(cfg.get("_secret") or "").strip()
        base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
        target_model = str(cfg.get("model") or req_obj.get("model") or "gpt-4o-mini").strip()
        is_stream = bool(req_obj.get("stream"))

        forward_payload = dict(req_obj)
        forward_payload["model"] = target_model

        # Anthropic or custom test caller: translate cleanly via providers.call_provider_chat
        if proto == "anthropic" or self.chat_fn is not None:
            try:
                fn = self.chat_fn or providers.call_provider_chat
                non_stream_payload = {**forward_payload, "stream": False}
                completion = fn(cfg, non_stream_payload)
            except Problem as exc:
                msg = str(exc)
                if secret:
                    msg = msg.replace(secret, "[REDACTED]")
                code = int(getattr(exc, "status", 502) or 502)
                req_handler._send_json(code if 400 <= code < 600 else 502, {"error": {"message": msg[:200]}})
                return
            except Exception as exc:
                msg = str(exc)
                if secret:
                    msg = msg.replace(secret, "[REDACTED]")
                req_handler._send_json(502, {"error": {"message": msg[:200]}})
                return
            if is_stream:
                sse_bytes = _chat_completion_to_sse_chunks(completion, fallback_model=target_model)
                req_handler.send_response(200)
                req_handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
                req_handler.send_header("Cache-Control", "no-cache")
                req_handler.send_header("Content-Length", str(len(sse_bytes)))
                req_handler.send_header("Connection", "close")
                req_handler.end_headers()
                req_handler.wfile.write(sse_bytes)
                return
            req_handler._send_json(200, completion)
            return

        endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream" if is_stream else "application/json",
            "User-Agent": "Veeco-AGY-Core/1.0",
        }
        if secret:
            headers["Authorization"] = f"Bearer {secret}"
        body_bytes = json.dumps(forward_payload, ensure_ascii=False).encode("utf-8")
        up_req = urllib.request.Request(endpoint, data=body_bytes, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(up_req, timeout=self.timeout) as resp:
                ctype = str(resp.headers.get("Content-Type") or ("text/event-stream" if is_stream else "application/json"))
                if is_stream:
                    req_handler.send_response(resp.status or 200)
                    req_handler.send_header("Content-Type", ctype)
                    req_handler.send_header("Cache-Control", "no-cache")
                    req_handler.send_header("Transfer-Encoding", "chunked")
                    req_handler.send_header("Connection", "close")
                    req_handler.end_headers()
                    while True:
                        chunk = resp.readline()
                        if not chunk:
                            break
                        size_hex = f"{len(chunk):x}\r\n".encode("ascii")
                        req_handler.wfile.write(size_hex + chunk + b"\r\n")
                        req_handler.wfile.flush()
                    req_handler.wfile.write(b"0\r\n\r\n")
                    req_handler.wfile.flush()
                else:
                    raw = resp.read()
                    req_handler.send_response(resp.status or 200)
                    req_handler.send_header("Content-Type", ctype)
                    req_handler.send_header("Content-Length", str(len(raw)))
                    req_handler.send_header("Connection", "close")
                    req_handler.end_headers()
                    req_handler.wfile.write(raw)
        except urllib.error.HTTPError as exc:
            detail = f"HTTP {exc.code}"
            try:
                err_txt = exc.read(1024).decode("utf-8", "replace")
                if secret:
                    err_txt = err_txt.replace(secret, "[REDACTED]")
                parsed = json.loads(err_txt)
                detail = str((parsed.get("error") or {}).get("message") or err_txt[:180])
            except Exception:
                pass
            if secret:
                detail = detail.replace(secret, "[REDACTED]")
            req_handler._send_json(exc.code if 400 <= exc.code < 600 else 502, {"error": {"message": detail[:200]}})
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            req_handler._send_json(502, {"error": {"message": f"Upstream network error: {type(exc).__name__}"}})


def build_agy_agent_config(
    provider_cfg: dict,
    *,
    effective_mode: str = "full",
    work_dir: Path | str,
    app_data_dir: Path | str,
    skills_paths: list[str] | None = None,
    bridge_base_url: str = "",
    cua_bin: str = "",
    store_root: Path | str | None = None,
    line: str = "",
    runner: str = "",
    task_id: str = "",
    pre_tool_hook=None,
    lightweight: bool = False,
):
    """Build LocalAgentConfig (native Gemini) or LocalOpenAIAgentConfig for google-antigravity SDK."""
    from google.antigravity import CapabilitiesConfig, LocalAgentConfig, LocalOpenAIAgentConfig, types
    from google.antigravity.hooks import policy

    ws_abs = str(Path(work_dir).expanduser().resolve())
    data_abs = str(Path(app_data_dir).expanduser().resolve())
    valid_skills = [str(Path(p).expanduser().resolve()) for p in (skills_paths or []) if p and Path(p).expanduser().is_dir()]

    full_mode = effective_mode in ("full", "computer_use")
    if full_mode:
        pols = [policy.allow_all()]
        behavior = types.AgentBehavior.MINIMAL if lightweight else types.AgentBehavior.AUTONOMOUS
    else:
        pols = [policy.confirm_run_command()]
        behavior = types.AgentBehavior.AUTONOMOUS

    caps = CapabilitiesConfig(agent_behavior=behavior)
    mcp_servers: list = []
    if full_mode and cua_bin and provider_cfg.get("use_cua", True):
        cua_env: dict[str, str] = {}
        perm = (os.getenv("CUA_DRIVER_PERMISSION_MODE") or "standard").strip()
        if perm:
            cua_env["CUA_DRIVER_PERMISSION_MODE"] = perm
        cua_env["APLIOT_TASK_WORKSPACE"] = ws_abs
        mcp_servers.append(
            types.McpStdioServer(
                name="cua_driver",
                command=cua_bin,
                args=["mcp"],
                env=cua_env,
            )
        )
    if store_root:
        from . import mcp_hub
        hub_cmd, hub_args, hub_env = mcp_hub.build_hub_stdio_command(
            store_root,
            line=line,
            exec_mode=effective_mode,
            runner=runner or "antigravity",
            task_id=task_id,
            include_workbench_tools=True,
        )
        mcp_servers.append(
            types.McpStdioServer(
                name="veeco_hub",
                command=hub_cmd,
                args=hub_args,
                env=hub_env,
            )
        )

    hooks_list = [pre_tool_hook] if pre_tool_hook is not None else None
    common_kwargs: dict = {
        "system_instructions": (
            "你是运行在 Veeco 工作台内的 Google Antigravity Agent Core。"
            "请直接围绕用户任务目标开展工作：优先使用内置文件检索/编辑/命令行/网页与已挂载 MCP/Skills 工具核验事实并完成交付；"
            "如需启动长期运行的后台服务或守护进程，必须调用 MCP 工具 `veeco_start_daemon` / `veeco_list_daemons` / `veeco_stop_daemon` / `veeco_restart_daemon` 交由宿主托管，严禁用 `nohup`/`setsid`/`&` 逃逸；"
            "最终只给出真实核验过的结果、文件路径与清晰结论。"
        ),
        "capabilities": caps,
        "policies": pols,
        "workspaces": [ws_abs],
        "app_data_dir": data_abs,
    }
    if valid_skills:
        common_kwargs["skills_paths"] = valid_skills
    if mcp_servers:
        common_kwargs["mcp_servers"] = mcp_servers
    if hooks_list:
        common_kwargs["hooks"] = hooks_list

    model_name = str(provider_cfg.get("model") or "").strip() or "gemini-2.5-flash"
    if not bridge_base_url and _should_use_native_gemini(provider_cfg):
        return LocalAgentConfig(
            model=model_name,
            api_key=str(provider_cfg.get("_secret") or "").strip(),
            **common_kwargs,
        )

    resolved_base = (bridge_base_url or str(provider_cfg.get("base_url") or "")).strip().rstrip("/")
    return LocalOpenAIAgentConfig(
        model=model_name,
        base_url=resolved_base,
        **common_kwargs,
    )


def _extract_agy_usage(agent, model_name: str) -> dict | None:
    try:
        conv = getattr(agent, "conversation", None)
        usage = getattr(conv, "total_usage", None)
        if usage is None:
            return None
        pt = int(getattr(usage, "prompt_token_count", 0) or 0)
        ct = int(getattr(usage, "candidates_token_count", 0) or 0)
        tt = int(getattr(usage, "thoughts_token_count", 0) or 0)
        tot = int(getattr(usage, "total_token_count", 0) or (pt + ct + tt))
        if not any((pt, ct, tt, tot)):
            return None
        return {
            "input_tokens": pt,
            "output_tokens": ct,
            "thought_tokens": tt,
            "total_tokens": tot,
            "model": model_name,
        }
    except Exception:
        return None


def _run_agy_coroutine(coro, *, timeout: int = 14400):
    async def _bounded():
        if timeout and timeout > 0:
            return await asyncio.wait_for(coro, timeout=timeout)
        return await coro

    try:
        asyncio.get_running_loop()
        # Fallback when invoked inside an active event loop thread
        holder: dict = {}

        def _runner() -> None:
            try:
                holder["result"] = asyncio.run(_bounded())
            except BaseException as exc:  # noqa: BLE001
                holder["error"] = exc

        th = threading.Thread(target=_runner, name="veeco-agy-async", daemon=True)
        th.start()
        th.join(timeout=(timeout + 5) if (timeout and timeout > 0) else None)
        if th.is_alive():
            raise asyncio.TimeoutError("AGY Core coroutine timed out")
        if "error" in holder:
            raise holder["error"]
        return holder.get("result")
    except RuntimeError:
        return asyncio.run(_bounded())


def _cleanup_sdk_materialized_skills(ws_path: Path, *, had_skills_dir: bool, had_system_dir: bool) -> None:
    """Remove built-in `skills/system` files materialized by google-antigravity localharness."""
    if had_system_dir:
        return
    try:
        skills_dir = ws_path / "skills"
        system_dir = skills_dir / "system"
        if system_dir.is_dir() and not system_dir.is_symlink():
            shutil.rmtree(system_dir, ignore_errors=True)
        if not had_skills_dir and skills_dir.is_dir() and not skills_dir.is_symlink():
            try:
                if not any(skills_dir.iterdir()):
                    skills_dir.rmdir()
            except OSError:
                pass
    except OSError:
        pass


def run_model_task_stage(
    job: dict,
    prompt: str,
    last: bool,
    still_owned,
    *,
    provider_cfg: dict,
    effective_mode: str = "full",
    work_dir: Path | str | None = None,
    app_data_dir: Path | str | None = None,
    skills_paths: list[str] | None = None,
    store_root: Path | str | None = None,
    on_progress=None,
    finalize=None,
    chat_fn=None,
    timeout: int = 14400,
) -> dict:
    """Execute a Veeco standalone model task stage through the Google Antigravity SDK Agent Core."""
    if not still_owned():
        raise Problem("任务已暂停或领取失效", 409)
    if not sdk_available():
        raise Problem("未安装 google-antigravity SDK，无法启动默认 Agent Core", 500)

    from google.antigravity import Agent, types
    from google.antigravity.hooks import hooks
    from . import cua

    if finalize is None:
        from .agents import _finalize_stage_result
        finalize = _finalize_stage_result

    tid = str((job or {}).get("id") or f"task-{secrets.token_hex(4)}")
    ws_path = Path(work_dir).expanduser() if work_dir else (Path.cwd() / ".runtime" / "agy_ws" / tid)
    ws_path.mkdir(mode=0o700, parents=True, exist_ok=True)
    had_skills_dir = (ws_path / "skills").exists()
    had_system_dir = (ws_path / "skills" / "system").exists()
    data_path = Path(app_data_dir).expanduser() if app_data_dir else (ws_path.parent / "_agy_sdk" / tid)
    data_path.mkdir(mode=0o700, parents=True, exist_ok=True)

    cua_bin = cua.driver_bin() if effective_mode in ("full", "computer_use") else ""

    @hooks.pre_tool_call_decide
    async def _guard_and_report(data: types.ToolCall) -> types.HookResult:
        if not still_owned():
            return types.HookResult(allow=False, message="Task ownership expired or paused.")
        if callable(on_progress):
            try:
                on_progress(f"AGY Core · {data.name}")
            except Exception:
                pass
        return types.HookResult(allow=True)

    async def _exec(config) -> tuple[str, dict | None]:
        stop_hb = asyncio.Event()

        async def _lease_keeper():
            while not stop_hb.is_set():
                try:
                    await asyncio.wait_for(stop_hb.wait(), timeout=20.0)
                    return
                except asyncio.TimeoutError:
                    if not still_owned():
                        raise Problem("任务已暂停或领取失效", 409)

        async with Agent(config) as agent:
            hb_task = asyncio.create_task(_lease_keeper())
            chat_task = asyncio.create_task(agent.chat(prompt))
            try:
                done, pending = await asyncio.wait(
                    {hb_task, chat_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if hb_task in done:
                    chat_task.cancel()
                    try:
                        await chat_task
                    except BaseException:
                        pass
                    hb_task.result()  # re-raises Problem("任务已暂停或领取失效", 409)
                response = chat_task.result()
                text = (await response.text()).strip()
                usage = _extract_agy_usage(agent, str(provider_cfg.get("model") or ""))
                return text, usage
            finally:
                stop_hb.set()
                hb_task.cancel()
                try:
                    await hb_task
                except BaseException:
                    pass

    use_native = _should_use_native_gemini(provider_cfg) and chat_fn is None
    use_direct_local = _should_use_direct_local_openai(provider_cfg) and chat_fn is None
    bridge_http_timeout = min(timeout, 180) if (timeout and timeout > 0) else 180

    try:
        job_line = str((job or {}).get("line") or "")
        job_runner = str((job or {}).get("runner") or "")
        eff_store_root = store_root or (job or {}).get("_store_root") or ""
        if use_native or use_direct_local:
            cfg = build_agy_agent_config(
                provider_cfg,
                effective_mode=effective_mode,
                work_dir=ws_path,
                app_data_dir=data_path,
                skills_paths=skills_paths,
                bridge_base_url="" if use_native else str(provider_cfg.get("base_url") or ""),
                cua_bin=cua_bin,
                store_root=eff_store_root,
                line=job_line,
                runner=job_runner,
                task_id=tid,
                pre_tool_hook=_guard_and_report,
                lightweight=use_direct_local,
            )
            content, usage = _run_agy_coroutine(_exec(cfg), timeout=timeout)
        else:
            with ProviderOpenAIBridge(provider_cfg, chat_fn=chat_fn, timeout=bridge_http_timeout) as bridge:
                cfg = build_agy_agent_config(
                    provider_cfg,
                    effective_mode=effective_mode,
                    work_dir=ws_path,
                    app_data_dir=data_path,
                    skills_paths=skills_paths,
                    bridge_base_url=bridge.base_url,
                    cua_bin=cua_bin,
                    store_root=eff_store_root,
                    line=job_line,
                    runner=job_runner,
                    task_id=tid,
                    pre_tool_hook=_guard_and_report,
                    lightweight=False,
                )
                content, usage = _run_agy_coroutine(_exec(cfg), timeout=timeout)
    except asyncio.TimeoutError as exc:
        raise Problem("AGY Agent Core 执行超时", 504) from exc
    except Problem:
        raise
    except Exception as exc:
        secret = str(provider_cfg.get("_secret") or "").strip()
        msg = str(exc)
        if secret:
            msg = msg.replace(secret, "[REDACTED]")
        raise Problem(f"AGY Agent Core 执行失败：{msg[:220]}", 502) from exc
    finally:
        _cleanup_sdk_materialized_skills(
            ws_path,
            had_skills_dir=had_skills_dir,
            had_system_dir=had_system_dir,
        )

    if not still_owned():
        raise Problem("任务已暂停或领取失效", 409)

    fin = finalize(content, last)
    if isinstance(fin, dict):
        fin["agent_core"] = "google-antigravity"
        if provider_cfg.get("model"):
            fin["model"] = str(provider_cfg["model"])
        if usage:
            fin["usage"] = usage
    return fin
