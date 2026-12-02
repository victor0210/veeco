"""Unified Cua Driver (MIT) MCP bridge & bounded tool-calling loop for Apliot."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from . import deepseek_bridge, mcp_hub
from .store import Problem, Store

MAX_TOOL_TEXT_BYTES = 14000


def driver_bin() -> str:
    """Resolve the installed `cua-driver` executable path, honoring `APLIOT_CUA_DRIVER`."""
    if "APLIOT_CUA_DRIVER" in os.environ:
        override = (os.environ.get("APLIOT_CUA_DRIVER") or "").strip()
        if not override or override.lower() in ("0", "false", "off", "none"):
            return ""
        hit = shutil.which(override)
        if hit:
            return hit
        p = Path(override)
        return str(p) if (p.is_file() and os.access(p, os.X_OK)) else ""
    hit = shutil.which("cua-driver")
    if hit:
        return hit
    for cand in (
        Path.home() / ".local" / "bin" / "cua-driver",
        Path("/opt/homebrew/bin/cua-driver"),
        Path("/usr/local/bin/cua-driver"),
        Path("/Applications/CuaDriver.app/Contents/MacOS/cua-driver"),
    ):
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return ""


def sanitize_mcp_result(result: dict) -> str:
    """Flatten MCP `tools/call` output into compact text safe for pure-text LLMs."""
    if not isinstance(result, dict):
        return str(result or "")
    parts = []
    if result.get("isError"):
        parts.append("[MCP_TOOL_ERROR]")
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            parts.append(str(item))
            continue
        itype = item.get("type")
        if itype == "text":
            parts.append(str(item.get("text") or ""))
        elif itype == "image":
            mime = str(item.get("mimeType") or "image/png")
            size = len(str(item.get("data") or ""))
            parts.append(f"[image {mime} ~{size} b64 chars omitted; prefer accessibility elements]")
        else:
            parts.append(json.dumps(item, ensure_ascii=False))
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and structured:
        try:
            parts.append("structuredContent: " + json.dumps(structured, ensure_ascii=False))
        except (TypeError, ValueError):
            pass
    text = "\n".join(p for p in parts if p).strip() or json.dumps(result, ensure_ascii=False)
    if len(text) > MAX_TOOL_TEXT_BYTES:
        text = text[:MAX_TOOL_TEXT_BYTES] + "\n…（输出过长已截断）"
    return text


def mcp_tools_to_openai(mcp_tools: list) -> list[dict]:
    """Convert MCP `tools/list` descriptors into DeepSeek/OpenAI function tool schemas."""
    out = []
    for tool in mcp_tools or []:
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        raw_schema = tool.get("inputSchema")
        if isinstance(raw_schema, dict):
            params = {k: v for k, v in raw_schema.items() if k != "$schema"}
        else:
            params = {}
        params.setdefault("type", "object")
        params.setdefault("properties", {})
        out.append({
            "type": "function",
            "function": {
                "name": str(tool["name"]),
                "description": str(tool.get("description") or "").strip()[:1024],
                "parameters": params,
            },
        })
    return out


class CuaMcpSession:
    """Manage a persistent newline-delimited JSON-RPC session with `cua-driver mcp`."""

    def __init__(
        self,
        bin_path: str | None = None,
        *,
        permission_mode: str | None = None,
        timeout: int = 30,
        workspace_dir: str | None = None,
    ):
        self.bin_path = bin_path or driver_bin()
        self.permission_mode = (permission_mode or os.getenv("CUA_DRIVER_PERMISSION_MODE") or "standard").strip()
        self.timeout = timeout
        self.workspace_dir = str(workspace_dir or "").strip()
        self.proc = None
        self._next_id = 1
        self.instructions = ""

    def __enter__(self):
        if not self.bin_path:
            raise Problem("未检测到可用的 cua-driver 可执行文件", 409)
        env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
        env["CUA_DRIVER_PERMISSION_MODE"] = self.permission_mode
        if self.workspace_dir:
            env["APLIOT_TASK_WORKSPACE"] = self.workspace_dir
        self.proc = subprocess.Popen(
            [self.bin_path, "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.workspace_dir or None,
            env=env,
        )
        init_res = self._rpc("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "apliot-cua-bridge", "version": "1.0"},
        })
        if isinstance(init_res, dict):
            self.instructions = str(init_res.get("instructions") or "")
        self._notify("notifications/initialized", {})
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.proc is None:
            return
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except OSError:
            pass
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        self.proc = None

    def _notify(self, method: str, params: dict | None = None) -> None:
        if not self.proc or not self.proc.stdin:
            raise Problem("Cua Driver MCP 会话未就绪", 502)
        frame = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            frame["params"] = params
        self.proc.stdin.write((json.dumps(frame, ensure_ascii=False) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def _rpc(self, method: str, params: dict | None = None) -> dict:
        if not self.proc or not self.proc.stdin or not self.proc.stdout:
            raise Problem("Cua Driver MCP 会话未就绪", 502)
        req_id = self._next_id
        self._next_id += 1
        frame = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            frame["params"] = params
        try:
            self.proc.stdin.write((json.dumps(frame, ensure_ascii=False) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except BrokenPipeError as exc:
            raise Problem("Cua Driver MCP 管道已断开", 502) from exc

        deadline = time.monotonic() + self.timeout
        while True:
            if time.monotonic() > deadline:
                raise Problem(f"Cua Driver MCP 调用超时（{method}）", 504)
            raw = self.proc.stdout.readline()
            if not raw:
                err_tail = ""
                if self.proc.stderr:
                    try:
                        err_tail = self.proc.stderr.read(400).decode("utf-8", "replace").strip()
                    except OSError:
                        pass
                raise Problem("Cua Driver MCP 提前退出" + (f"：{err_tail}" if err_tail else ""), 502)
            text = raw.decode("utf-8", "replace").strip()
            if not text:
                continue
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            if msg.get("id") != req_id:
                continue
            if "error" in msg and msg["error"]:
                err = msg["error"]
                raise Problem(f"Cua Driver MCP 错误：{err.get('message') or err}", 502)
            return msg.get("result") or {}

    def list_tools(self) -> list[dict]:
        res = self._rpc("tools/list", {})
        return list(res.get("tools") or [])

    def call_tool(self, name: str, arguments: dict | None = None) -> str:
        res = self._rpc("tools/call", {"name": name, "arguments": arguments or {}})
        return sanitize_mcp_result(res)


_DEEPSEEK_CUA_SYSTEM = (
    "你正在用户授权的 macOS 电脑上执行 Computer-Use 任务，可通过 Cua Driver MCP 工具操控本机应用与浏览器。\n"
    "工作规范：\n"
    "1. 【浏览器隔离必守】除非用户在任务中明确指定要操作其个人日常 Chrome，严禁传 `existing_profile` 或个人 Chrome `pid`（以免触发个人 Chrome「Allow remote debugging?」弹窗）；"
    "浏览器任务必须传 `allow_launch: true` 与 `profile: {\"mode\": \"isolated_named\", \"name\": \"apliot-deepseek\"}` 调用 `browser_prepare`，或连接 Apliot 专属 CDP 槽位，再用 `browser_navigate` / `browser_click` / `browser_type` / `get_browser_state` 操作；"
    "原生软件优先使用 list_apps / list_windows / get_window_state（用 element_token 交互，无需视觉截图猜坐标）。\n"
    "2. 若任何工具返回 permissions_pending 或权限/登录缺失，必须立即如实汇报缺失的 macOS「辅助功能 / 屏幕录制」权限或登录要求，绝不允许编造已操作或伪造结果。\n"
    "3. 严格限定在当前任务范围内操作；未经用户明确指令，禁止修改密码/凭据、删除无关个人文件、对外发消息、发布或触发付费操作。\n"
    "4. 拿到实测工具结果后，停止调用工具并严格按输入要求的 Markdown 或 JSON 格式输出最终答复。"
)


def _safe_progress(cb, text: str) -> None:
    if cb is None:
        return
    try:
        cb(text)
    except Exception:
        pass


def _tool_hint(targs: dict) -> str:
    for key in ("url", "app", "window", "query", "path", "selector", "slot"):
        val = targs.get(key)
        if isinstance(val, str) and val.strip():
            s = " ".join(val.strip().split())
            return (s[:47] + "…") if len(s) > 48 else s
    return ""


def run_provider_computer_use(
    job,
    prompt: str,
    last: bool,
    still_owned,
    *,
    provider_cfg: dict | None = None,
    model: str = "",
    call_chat=None,
    session_factory=None,
    finalize=None,
    on_progress=None,
    max_steps: int = 12,
    use_cua: bool = True,
    store_root: Path | str | None = None,
    exec_mode: str = "full",
    runner: str = "",
) -> dict:
    """Execute a standalone model provider task stage with Cua Driver and/or Veeco MCP Hub tools."""
    if call_chat is not None:
        chat_fn = call_chat
    elif provider_cfg is not None:
        from . import providers
        chat_fn = lambda payload: providers.call_provider_chat(
            provider_cfg, {**payload, "max_tokens": payload.get("max_tokens") or 4096}
        )
    else:
        chat_fn = deepseek_bridge.call_deepseek_chat
    mk_session = session_factory or CuaMcpSession
    if finalize is None:
        from .agents import _finalize_stage_result
        finalize = _finalize_stage_result

    model = model or (provider_cfg or {}).get("model") or os.getenv("APLIOT_DEEPSEEK_MODEL") or "deepseek-chat"
    ws_dir = str(job.get("workspace_dir") or "").strip() if isinstance(job, dict) else ""
    line = str(job.get("line") or "") if isinstance(job, dict) else ""
    tid = str(job.get("id") or "") if isinstance(job, dict) else ""
    eff_runner = runner or (str(job.get("runner") or "") if isinstance(job, dict) else "")
    hub_store = Store(Path(store_root)) if store_root else None
    hub_tools = []
    if hub_store is not None:
        try:
            hub_tools = mcp_hub.list_hub_tools(
                hub_store,
                line=line,
                exec_mode=exec_mode,
                runner=eff_runner,
                prompt_text=prompt,
            )
        except Exception:
            hub_tools = []
    hub_tool_names = {str(t.get("name") or "") for t in hub_tools if isinstance(t, dict)}

    sess_cm = (
        (mk_session(workspace_dir=ws_dir) if session_factory is None else mk_session())
        if use_cua
        else nullcontext(None)
    )
    with sess_cm as sess:
        cua_tools = sess.list_tools() if sess is not None else []
        openai_tools = mcp_tools_to_openai([*cua_tools, *hub_tools])
        if cua_tools and hub_tools:
            _safe_progress(on_progress, f"已加载 {len(cua_tools)} 项 Cua 工具 + {len(hub_tools)} 项 Veeco MCP Hub 工具")
        elif hub_tools:
            _safe_progress(on_progress, f"已加载 {len(hub_tools)} 项 Veeco MCP Hub 工具")
        else:
            _safe_progress(on_progress, f"已加载 {len(openai_tools)} 项 Cua 桌面/浏览器工具")
        sys_msg = (
            _DEEPSEEK_CUA_SYSTEM
            if use_cua
            else "你正在 Veeco 工作台内执行任务，可调用已授权的 Veeco MCP Hub 工具获取实时信息或执行受控操作，最终用清晰简洁的中文给出核验结果。\n"
        )
        if hub_tools:
            sys_msg += "\n已挂载当前组织线授权的 Veeco MCP Hub 外部工具；如遇需要人工确认的写操作提案，请在回复中明确告知提案编号。\n"
        if ws_dir:
            sys_msg += f"\n本任务持久化产物目录：`{ws_dir}`（请将需保留给用户的文件写入该目录）。"
        if sess is not None and getattr(sess, "instructions", ""):
            sys_msg += "\n\nDriver 指引摘要：\n" + sess.instructions[:1200]
        messages: list[dict] = [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": prompt},
        ]

        final_content = ""
        for step_idx in range(max_steps):
            if not still_owned():
                raise Problem("任务已暂停或领取失效", 409)
            _safe_progress(on_progress, f"第 {step_idx + 1} 步 · 正在思考下一步操作…")
            chat_req = {
                "model": model,
                "messages": messages,
                "temperature": 0.2,
            }
            if openai_tools:
                chat_req["tools"] = openai_tools
                chat_req["tool_choice"] = "auto"
            resp = chat_fn(chat_req)
            choices = resp.get("choices") or []
            msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
            if not isinstance(msg, dict):
                msg = {}
            tool_calls = msg.get("tool_calls") or []
            content = str(msg.get("content") or "")
            if not tool_calls:
                final_content = content
                break

            messages.append({
                "role": "assistant",
                "content": content or None,
                "tool_calls": tool_calls,
            })
            for tc in tool_calls:
                if not still_owned():
                    raise Problem("任务已暂停或领取失效", 409)
                tc_id = str(tc.get("id") or "")
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or "")
                raw_args = fn.get("arguments")
                try:
                    targs = raw_args if isinstance(raw_args, dict) else json.loads(raw_args or "{}")
                    if not isinstance(targs, dict):
                        targs = {}
                except ValueError:
                    targs = {}
                hint = _tool_hint(targs)
                is_hub = hub_store is not None and (tname in hub_tool_names or tname.startswith("mcp__") or tname in ("veeco_mcp_discover", "veeco_mcp_call"))
                _safe_progress(on_progress, f"调用 {'MCP Hub' if is_hub else 'Cua'} 工具：{tname}" + (f" ({hint})" if hint else ""))
                try:
                    if is_hub and hub_store is not None:
                        raw_res = mcp_hub.call_hub_tool(
                            hub_store,
                            line=line,
                            exec_mode=exec_mode,
                            runner=eff_runner,
                            task_id=tid,
                            full_tool_name=tname,
                            arguments=targs,
                        )
                        tool_out = sanitize_mcp_result(raw_res) if isinstance(raw_res, dict) and "content" in raw_res else json.dumps(raw_res, ensure_ascii=False)
                    elif sess is not None:
                        tool_out = sess.call_tool(tname, targs)
                    else:
                        tool_out = json.dumps({"error": f"工具不可用：{tname}"}, ensure_ascii=False)
                except Exception as exc:
                    tool_out = json.dumps({"error": str(exc)}, ensure_ascii=False)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "content": tool_out,
                })
        else:
            if not still_owned():
                raise Problem("任务已暂停或领取失效", 409)
            messages.append({
                "role": "user",
                "content": "已达本阶段工具调用次数上限，请直接基于目前已取得的工具观测结果给出最终答复（不要再调用工具）。",
            })
            resp = chat_fn({
                "model": model,
                "messages": messages,
                "temperature": 0.2,
            })
            choices = resp.get("choices") or []
            msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
            final_content = str(msg.get("content") or "") if isinstance(msg, dict) else ""

    return finalize(final_content, last)


def run_deepseek_computer_use(
    job,
    prompt: str,
    last: bool,
    still_owned,
    *,
    call_chat=None,
    session_factory=None,
    finalize=None,
    on_progress=None,
    max_steps: int = 12,
    use_cua: bool = True,
    store_root: Path | str | None = None,
    exec_mode: str = "full",
    runner: str = "deepseek",
) -> dict:
    """Backward-compatible alias for DeepSeek Cua / MCP Hub execution."""
    return run_provider_computer_use(
        job,
        prompt,
        last,
        still_owned,
        call_chat=call_chat,
        session_factory=session_factory,
        finalize=finalize,
        on_progress=on_progress,
        max_steps=max_steps,
        use_cua=use_cua,
        store_root=store_root,
        exec_mode=exec_mode,
        runner=runner,
    )
