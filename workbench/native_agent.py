"""Veeco Native Streaming Agent Runtime (zero external dependencies).

Provides a built-in, 0ms cold-start streaming LLM adapter (OpenAI Chat
Completions, Anthropic Messages with Prompt Caching, Gemini SSE) paired with
scoped local workspace tools (read/edit/write/glob/grep/shell), Veeco MCP Hub,
and Cua Driver desktop/browser control.
"""
from __future__ import annotations

from contextlib import nullcontext
import fnmatch
import json
import os
from pathlib import Path
import re
import subprocess
import time
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request

from . import cua, mcp_hub, providers, stream_bus
from .store import Problem, Store

_REAL_CALL_PROVIDER_CHAT = providers.call_provider_chat

MAX_TOOL_RESULT_CHARS = 12_000
MAX_FILE_READ_LINES = 400
_SKIP_DIRS = frozenset({".git", "node_modules", ".runtime", "__pycache__", ".venv", "venv", ".next", "dist", "build"})
_DANGEROUS_SHELL_RE = re.compile(
    r"(?:^|[;&|]\s*)(?:sudo\b|rm\s+-[a-zA-Z]*r[a-zA-Z]*f?\s+/|mkfs\b|dd\s+if=|shutdown\b|reboot\b|halt\b|:\(\)\s*\{)",
    re.I,
)


def is_enabled() -> bool:
    raw = (os.getenv("APLIOT_NATIVE_AGENT") or "1").strip().lower()
    return raw not in ("0", "false", "off", "no")


def _safe_resolve(root: Path, rel_or_abs: str) -> Path:
    raw = str(rel_or_abs or "").strip()
    if not raw:
        raise ValueError("路径不能为空")
    root_resolved = root.resolve()
    cand = Path(raw).expanduser()
    target = (cand if cand.is_absolute() else (root_resolved / cand)).resolve()
    try:
        target.relative_to(root_resolved)
    except ValueError:
        raise ValueError(f"路径越界（仅允许访问当前工作区 {root_resolved.name} 内文件）") from None
    return target


def _safe_resolve_read(root: Path, rel_or_abs: str, extra_roots: list[Path] | None = None) -> tuple[Path, Path]:
    """Resolve a read-only path inside workspace root or any authorized extra read root."""
    raw = str(rel_or_abs or "").strip()
    if not raw:
        raise ValueError("路径不能为空")
    root_resolved = root.resolve()
    cand = Path(raw).expanduser()
    target = (cand if cand.is_absolute() else (root_resolved / cand)).resolve()
    allowed: list[Path] = [root_resolved]
    for er in (extra_roots or ()):
        try:
            er_res = Path(er).expanduser().resolve()
        except OSError:
            continue
        if er_res.is_dir() and er_res not in allowed:
            allowed.append(er_res)
    for base in allowed:
        try:
            target.relative_to(base)
            return target, base
        except ValueError:
            continue
    raise ValueError(f"路径越界（仅允许只读访问当前工作区 {root_resolved.name} 或已登记项目目录）")


from concurrent.futures import ThreadPoolExecutor

MAX_TOOL_RESULT_CHARS = 12_000
MAX_FILE_READ_LINES = 400
MAX_LOOP_TOOL_CHARS = 60_000
KEEP_RECENT_TOOL_MSGS = 4
_READ_ONLY_PARALLEL_TOOLS = frozenset({"read_file", "glob_files", "grep_files", "veeco_read_skill", "veeco_crop_zoom"})


def _truncate_text(text: str, limit: int = MAX_TOOL_RESULT_CHARS) -> str:
    """Head(35%) + Tail(65%) truncation so trailing tracebacks and test summaries survive."""
    s = str(text or "")
    if len(s) <= limit:
        return s
    omitted = len(s) - limit
    marker = f"\n…[中间省略 {omitted} 字符，原始共 {len(s)} 字符]…\n"
    if limit <= 200:
        return s[:limit] + f"\n…[已截断，原始共 {len(s)} 字符]"
    head_len = max(1, int(limit * 0.35))
    tail_len = max(1, limit - head_len)
    return s[:head_len] + marker + s[-tail_len:]


def _fold_old_tool_results_inplace(
    messages: list[dict[str, Any]],
    *,
    char_budget: int = MAX_LOOP_TOOL_CHARS,
    keep_recent: int = KEEP_RECENT_TOOL_MSGS,
) -> int:
    """Stub bulky old role='tool' contents in-place without ever dropping messages or orphaning tool_use IDs."""
    tool_indices = [i for i, m in enumerate(messages) if isinstance(m, dict) and m.get("role") == "tool"]
    if len(tool_indices) <= keep_recent:
        return 0
    total_chars = sum(len(str(messages[i].get("content") or "")) for i in tool_indices)
    if total_chars <= char_budget:
        return 0
    folded = 0
    cutoff = len(tool_indices) - keep_recent
    for idx in tool_indices[:cutoff]:
        raw = str(messages[idx].get("content") or "")
        if len(raw) <= 420 or raw.startswith("[早期工具结果已折叠"):
            continue
        head = raw[:160].replace("\n", " ").strip()
        tail = raw[-160:].replace("\n", " ").strip()
        stub = f"[早期工具结果已折叠 ({len(raw)} 字符): {head} ... {tail}；如需细节可重新调用读取工具]"
        messages[idx] = {**messages[idx], "content": stub}
        total_chars -= (len(raw) - len(stub))
        folded += 1
        if total_chars <= char_budget:
            break
    return folded


class LocalWorkspaceTools:
    """Scoped, sandbox-aware local tools for Veeco Native Agent."""

    def __init__(
        self,
        work_dir: Path,
        *,
        allow_write: bool = True,
        allow_shell: bool = True,
        store_root: str = "",
        line: str = "",
        extra_read_roots: list[Path] | None = None,
        still_owned: Callable[[], bool] | None = None,
    ) -> None:
        self.root = work_dir.resolve()
        self.allow_write = bool(allow_write)
        self.allow_shell = bool(allow_shell)
        self.store_root = str(store_root or "")
        self.line = str(line or "")
        self.extra_read_roots = [Path(p) for p in (extra_read_roots or [])]
        self.still_owned = still_owned
        self._advisor_calls = {"n": 0}

    def openai_specs(self) -> list[dict]:
        specs: list[dict] = [
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read lines from a UTF-8 text file inside the workspace.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "path": {"type": "string", "description": "Relative path inside workspace"},
                            "start_line": {"type": "integer", "description": "1-based start line (default 1)"},
                            "end_line": {"type": "integer", "description": "1-based inclusive end line (max 400 lines)"},
                        },
                        "required": ["path"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "glob_files",
                    "description": "List workspace files matching a glob pattern (e.g. '**/*.py' or 'src/*.js').",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "pattern": {"type": "string", "description": "Glob pattern (default '*')"},
                            "dir": {"type": "string", "description": "Optional workspace or registered project directory path"},
                            "limit": {"type": "integer", "description": "Max results (default 80)"},
                        },
                        "required": ["pattern"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "grep_files",
                    "description": "Search text or regex pattern across workspace files.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "pattern": {"type": "string", "description": "Search text or regex"},
                            "dir": {"type": "string", "description": "Optional workspace or registered project directory path"},
                            "glob": {"type": "string", "description": "Optional filename glob filter (e.g. '*.py')"},
                            "limit": {"type": "integer", "description": "Max matching lines (default 60)"},
                        },
                        "required": ["pattern"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "veeco_crop_zoom",
                    "description": "Crop and zoom a region of an authorized local image for fine-grained visual inspection.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "image_path": {"type": "string"},
                            "x1": {"type": "number"},
                            "y1": {"type": "number"},
                            "x2": {"type": "number"},
                            "y2": {"type": "number"},
                            "scale": {"type": "number", "description": "Zoom factor 1.0-4.0 (default 2.0)"},
                        },
                        "required": ["image_path", "x1", "y1", "x2", "y2"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "veeco_consult_advisor",
                    "description": "Consult a stronger reasoning advisor once stuck on architecture or tricky debugging (max 3/stage).",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "question": {"type": "string"},
                            "context_summary": {"type": "string"},
                        },
                        "required": ["question"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "veeco_read_skill",
                    "description": "Progressively read the full SKILL.md body for an authorized global or current-line skill slug.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "slug": {"type": "string"},
                        },
                        "required": ["slug"],
                    },
                },
            },
        ]
        if self.allow_write:
            specs.extend([
                {
                    "type": "function",
                    "function": {
                        "name": "edit_file",
                        "description": "Replace an exact text block in an existing workspace file.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "path": {"type": "string"},
                                "target": {"type": "string", "description": "Exact substring to replace"},
                                "replacement": {"type": "string", "description": "Replacement text"},
                            },
                            "required": ["path", "target", "replacement"],
                        },
                    },
                },
                {
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "description": "Create or overwrite a UTF-8 file inside the workspace.",
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "path": {"type": "string"},
                                "content": {"type": "string"},
                            },
                            "required": ["path", "content"],
                        },
                    },
                },
            ])
        if self.allow_shell:
            specs.append({
                "type": "function",
                "function": {
                    "name": "run_shell",
                    "description": "Run a bounded shell command inside the workspace directory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "command": {"type": "string"},
                            "timeout": {"type": "integer", "description": "Seconds (default 30, max 120)"},
                        },
                        "required": ["command"],
                    },
                },
            })
        return specs

    def tool_names(self) -> set[str]:
        return {s["function"]["name"] for s in self.openai_specs()}

    def describe_call(self, name: str, args: dict) -> str:
        if name == "read_file":
            return f"读取文件 {Path(str(args.get('path') or '')).name or args.get('path') or ''}"
        if name == "edit_file":
            return f"编辑文件 {Path(str(args.get('path') or '')).name or args.get('path') or ''}"
        if name == "write_file":
            return f"写入文件 {Path(str(args.get('path') or '')).name or args.get('path') or ''}"
        if name == "glob_files":
            return f"查找文件 {str(args.get('pattern') or '*')[:48]}"
        if name == "grep_files":
            return f"检索代码 {str(args.get('pattern') or '')[:48]}"
        if name == "run_shell":
            return f"执行命令 {str(args.get('command') or '')[:64]}"
        return f"调用工具 {name}"

    def execute(self, name: str, args: dict) -> tuple[bool, str]:
        try:
            if name == "read_file":
                target, matched_root = _safe_resolve_read(self.root, str(args.get("path") or ""), self.extra_read_roots)
                if not target.is_file():
                    return False, f"文件不存在: {target.name}"
                start = max(1, int(args.get("start_line") or 1))
                end = int(args.get("end_line") or (start + 199))
                end = max(start, min(end, start + MAX_FILE_READ_LINES - 1))
                lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
                sliced = lines[start - 1 : end]
                numbered = "\n".join(f"{start + i}: {ln}" for i, ln in enumerate(sliced))
                disp_path = str(target.relative_to(self.root)) if matched_root == self.root else str(target)
                header = f"{disp_path} (lines {start}-{min(end, len(lines))} / {len(lines)})"
                return True, _truncate_text(f"{header}\n{numbered}")

            if name == "glob_files":
                pat = str(args.get("pattern") or "*").strip() or "*"
                raw_dir = str(args.get("dir") or args.get("root") or "").strip()
                search_root = _safe_resolve_read(self.root, raw_dir, self.extra_read_roots)[0] if raw_dir else self.root
                if not search_root.is_dir():
                    return False, f"目录不存在: {search_root.name}"
                limit = max(1, min(200, int(args.get("limit") or 80)))
                matches: list[str] = []
                for dirpath, dirnames, filenames in os.walk(search_root):
                    dirnames[:] = [d for d in sorted(dirnames) if d not in _SKIP_DIRS]
                    rel_dir = Path(dirpath).relative_to(search_root)
                    for fn in sorted(filenames):
                        rel = str(rel_dir / fn) if str(rel_dir) != "." else fn
                        if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(fn, pat):
                            matches.append(rel)
                            if len(matches) >= limit:
                                break
                    if len(matches) >= limit:
                        break
                return True, "\n".join(matches) if matches else "(无匹配文件)"

            if name == "grep_files":
                pat_raw = str(args.get("pattern") or "").strip()
                if not pat_raw:
                    return False, "pattern 不能为空"
                raw_dir = str(args.get("dir") or args.get("root") or "").strip()
                search_root = _safe_resolve_read(self.root, raw_dir, self.extra_read_roots)[0] if raw_dir else self.root
                if not search_root.is_dir():
                    return False, f"目录不存在: {search_root.name}"
                glob_pat = str(args.get("glob") or "").strip()
                limit = max(1, min(120, int(args.get("limit") or 60)))
                try:
                    rx = re.compile(pat_raw, re.I)
                except re.error:
                    rx = re.compile(re.escape(pat_raw), re.I)
                hits: list[str] = []
                for dirpath, dirnames, filenames in os.walk(search_root):
                    dirnames[:] = [d for d in sorted(dirnames) if d not in _SKIP_DIRS]
                    rel_dir = Path(dirpath).relative_to(search_root)
                    for fn in sorted(filenames):
                        rel = str(rel_dir / fn) if str(rel_dir) != "." else fn
                        if glob_pat and not (fnmatch.fnmatch(rel, glob_pat) or fnmatch.fnmatch(fn, glob_pat)):
                            continue
                        fpath = Path(dirpath) / fn
                        try:
                            if fpath.stat().st_size > 1_000_000:
                                continue
                            raw_txt = fpath.read_text(encoding="utf-8", errors="ignore")
                        except OSError:
                            continue
                        for lno, ln in enumerate(raw_txt.splitlines(), 1):
                            if rx.search(ln):
                                hits.append(f"{rel}:{lno}: {ln.strip()[:200]}")
                                if len(hits) >= limit:
                                    break
                        if len(hits) >= limit:
                            break
                    if len(hits) >= limit:
                        break
                return True, _truncate_text("\n".join(hits) if hits else "(无匹配内容)")

            if name == "edit_file":
                if not self.allow_write:
                    return False, "当前只读/沙盒模式禁止修改文件"
                target = _safe_resolve(self.root, str(args.get("path") or ""))
                if not target.is_file():
                    return False, f"文件不存在: {target.name}"
                old = str(args.get("target") or "")
                new = str(args.get("replacement") or "")
                if not old:
                    return False, "target 不能为空"
                content = target.read_text(encoding="utf-8")
                if old not in content:
                    return False, "未找到完全匹配的 target 片段"
                count = content.count(old)
                target.write_text(content.replace(old, new, 1), encoding="utf-8")
                return True, f"已更新 {target.relative_to(self.root)}（替换 1/{count} 处）"

            if name == "write_file":
                if not self.allow_write:
                    return False, "当前只读/沙盒模式禁止写入文件"
                target = _safe_resolve(self.root, str(args.get("path") or ""))
                target.parent.mkdir(parents=True, exist_ok=True)
                content = str(args.get("content") or "")
                target.write_text(content, encoding="utf-8")
                return True, f"已写入 {target.relative_to(self.root)}（{len(content)} 字符）"

            if name == "run_shell":
                if not self.allow_shell:
                    return False, "当前只读/沙盒模式禁止执行 Shell"
                cmd = str(args.get("command") or "").strip()
                if not cmd:
                    return False, "command 不能为空"
                if _DANGEROUS_SHELL_RE.search(cmd):
                    return False, "命中安全护栏：禁止执行高危系统命令"
                timeout = max(3, min(120, int(args.get("timeout") or 30)))
                proc = subprocess.run(
                    ["/bin/sh", "-c", cmd],
                    cwd=str(self.root),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                combined = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
                return proc.returncode == 0, _truncate_text(f"exit={proc.returncode}\n{combined.strip()}")

            if name == "veeco_crop_zoom":
                from . import agent_tools
                res = agent_tools.crop_zoom_image(
                    str(args.get("image_path") or ""),
                    float(args.get("x1") or 0),
                    float(args.get("y1") or 0),
                    float(args.get("x2") or 0),
                    float(args.get("y2") or 0),
                    allowed_roots=[self.root, *self.extra_read_roots],
                    output_dir=((self.root / ".veeco_crops") if self.allow_write else (Path(tempfile.gettempdir()) / "veeco_crops")),
                    scale=float(args.get("scale") or 2.0),
                )
                return bool(res.get("ok")), json.dumps(res, ensure_ascii=False)

            if name == "veeco_consult_advisor":
                from . import agent_tools
                res = agent_tools.consult_advisor(
                    str(args.get("question") or ""),
                    str(args.get("context_summary") or ""),
                    store_root=self.store_root,
                    line=self.line,
                    call_counter=self._advisor_calls,
                    still_owned=self.still_owned,
                )
                return bool(res.get("ok")), json.dumps(res, ensure_ascii=False)

            if name == "veeco_read_skill":
                from . import agent_tools
                res = agent_tools.read_authorized_skill(
                    str(args.get("slug") or ""),
                    line=self.line,
                    store_root=self.store_root,
                )
                return bool(res.get("ok")), (str(res.get("content") or "") if res.get("ok") else str(res.get("error") or ""))

            return False, f"未知内置工具: {name}"
        except subprocess.TimeoutExpired:
            return False, "命令执行超时"
        except Exception as exc:
            return False, f"工具执行异常: {exc}"


def _build_stream_request(
    provider_cfg: dict,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    system_prompt: str = "",
    max_tokens: int = 4096,
    temperature: float | None = 0.2,
    effort: str = "",
    speed: str = "",
    thinking_budget: int | None = None,
) -> tuple[str, str, dict[str, str], dict]:
    protocol = str(provider_cfg.get("protocol") or "openai").strip().lower()
    if protocol not in providers.VALID_PROTOCOLS:
        protocol = "openai"
    secret = str(provider_cfg.get("_secret") or provider_cfg.get("api_key") or "").strip()
    if not secret and not provider_cfg.get("key_optional"):
        raise Problem(f"请先配置 {provider_cfg.get('label') or provider_cfg.get('id')} API Key", 400)

    root = str(provider_cfg.get("base_url") or "").strip().rstrip("/")
    model = str(provider_cfg.get("model") or "").strip()
    custom_key_hdr = str(provider_cfg.get("api_key_header") or "").strip()
    extra_hdrs = providers._normalize_extra_headers(provider_cfg.get("extra_headers"), strict=False)
    extra_body = providers._normalize_extra_body(provider_cfg.get("extra_body"), strict=False)

    full_messages = list(messages)
    if system_prompt and (not full_messages or full_messages[0].get("role") != "system"):
        full_messages.insert(0, {"role": "system", "content": system_prompt})

    headers = {"Content-Type": "application/json", "Accept": "text/event-stream, application/json"}
    payload: dict[str, Any] = {
        "model": model,
        "messages": full_messages,
        "max_tokens": int(max_tokens or 4096),
    }
    if temperature is not None:
        payload["temperature"] = float(temperature)
    if tools:
        payload["tools"] = tools
    if thinking_budget is not None:
        payload["_thinking_budget"] = int(thinking_budget)
    if effort:
        payload["_effort"] = effort
    if speed:
        payload["_speed"] = speed

    if protocol == "anthropic":
        endpoint = root if root.endswith("/messages") else f"{root}/messages"
        req_payload = providers._anthropic_request_from_openai(payload)
        req_payload["stream"] = True
        providers.apply_anthropic_cache_control(req_payload, cache_messages=True)
        headers["anthropic-version"] = "2023-06-01"
        if secret:
            hdr_name = custom_key_hdr or "x-api-key"
            headers[hdr_name] = f"Bearer {secret}" if hdr_name.lower() == "authorization" else secret
    elif protocol == "gemini":
        model_id = model or "gemini-2.5-flash"
        if ":streamGenerateContent" in root:
            endpoint = root
        elif ":generateContent" in root:
            endpoint = root.replace(":generateContent", ":streamGenerateContent") + ("&alt=sse" if "?" in root else "?alt=sse")
        else:
            endpoint = f"{root}/models/{urllib.parse.quote(model_id, safe='._-:@')}:streamGenerateContent?alt=sse"
        req_payload = providers._gemini_request_from_openai(payload)
        if secret:
            hdr_name = custom_key_hdr or "x-goog-api-key"
            headers[hdr_name] = f"Bearer {secret}" if hdr_name.lower() == "authorization" else secret
    else:
        # OpenAI Chat Completions (covers DeepSeek, OpenAI, GLM, Kimi, MiniMax, OpenRouter, Ollama, Custom)
        protocol = "openai"
        endpoint = root if root.endswith("/chat/completions") else f"{root}/chat/completions"
        req_payload = {k: v for k, v in payload.items() if not k.startswith("_")}
        req_payload["stream"] = True
        req_payload["stream_options"] = {"include_usage": True}
        if effort and effort != "none":
            req_payload["reasoning_effort"] = "low" if effort == "minimal" else ("high" if effort in ("xhigh", "max") else effort)
        if speed == "fast" and str(provider_cfg.get("id") or "") in ("openai", "custom"):
            req_payload["service_tier"] = "priority"
        if secret:
            hdr_name = custom_key_hdr or "Authorization"
            headers[hdr_name] = f"Bearer {secret}" if hdr_name.lower() == "authorization" else secret

    for hk, hv in extra_hdrs.items():
        headers[hk] = hv
    for bk, bv in extra_body.items():
        if bk not in ("model", "messages", "input", "contents", "stream"):
            req_payload[bk] = bv

    return protocol, endpoint, headers, req_payload


def _iter_sse_json(resp, still_owned: Callable[[], bool] | None = None):
    """Yield `(event_name, parsed_json)` tuples from an HTTP SSE response stream."""
    cur_event = ""
    data_lines: list[str] = []

    def _flush():
        nonlocal cur_event, data_lines
        if not data_lines:
            cur_event = ""
            return None
        joined = "\n".join(data_lines).strip()
        ev = cur_event
        cur_event = ""
        data_lines = []
        if not joined or joined == "[DONE]":
            return None
        try:
            return ev, json.loads(joined)
        except json.JSONDecodeError:
            return None

    while True:
        if still_owned is not None and not still_owned():
            raise Problem("任务已暂停或领取失效", 409)
        raw = resp.readline()
        if not raw:
            out = _flush()
            if out is not None:
                yield out
            break
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            out = _flush()
            if out is not None:
                yield out
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            cur_event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip(" "))


def stream_provider_turn(
    provider_cfg: dict,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    system_prompt: str = "",
    max_tokens: int = 4096,
    temperature: float | None = 0.2,
    effort: str = "",
    speed: str = "",
    thinking_budget: int | None = None,
    timeout: int = 90,
    still_owned: Callable[[], bool] | None = None,
    on_text_delta: Callable[[str], None] | None = None,
    on_thinking_delta: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Execute one streaming LLM turn, returning normalized text, thinking, tool_calls, usage, ttfo_ms."""
    t0 = time.monotonic()
    first_mono = 0.0

    # Respect unit-test monkeypatches on providers.call_provider_chat cleanly
    if providers.call_provider_chat is not _REAL_CALL_PROVIDER_CHAT:
        p = {
            "model": provider_cfg.get("model") or "",
            "messages": list(messages),
            "max_tokens": max_tokens,
        }
        if temperature is not None:
            p["temperature"] = temperature
        if tools:
            p["tools"] = tools
        resp = providers.call_provider_chat(provider_cfg, p)
        msg = ((resp.get("choices") or [{}])[0] or {}).get("message") or {}
        txt = str(msg.get("content") or "")
        if txt and on_text_delta:
            on_text_delta(txt)
        return {
            "text": txt,
            "thinking": "",
            "tool_calls": list(msg.get("tool_calls") or []),
            "usage": resp.get("usage") if isinstance(resp.get("usage"), dict) else {},
            "ttfo_ms": int((time.monotonic() - t0) * 1000),
            "streamed": False,
        }

    protocol, endpoint, headers, req_payload = _build_stream_request(
        provider_cfg,
        messages,
        tools=tools,
        system_prompt=system_prompt,
        max_tokens=max_tokens,
        temperature=temperature,
        effort=effort,
        speed=speed,
        thinking_budget=thinking_budget,
    )
    eff_timeout = provider_cfg.get("timeout_sec")
    req_timeout = max(10, min(900, int(eff_timeout))) if isinstance(eff_timeout, (int, float)) and int(eff_timeout) >= 10 else timeout
    label = str(provider_cfg.get("label") or provider_cfg.get("id") or "AI 提供方")

    def _open_stream(body_obj: dict):
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(body_obj, ensure_ascii=False).encode("utf-8"),
            method="POST",
            headers=headers,
        )
        return urllib.request.urlopen(req, timeout=req_timeout)

    try:
        resp_ctx = _open_stream(req_payload)
    except urllib.error.HTTPError as exc:
        if exc.code == 400 and ("stream_options" in req_payload or "reasoning_effort" in req_payload or "service_tier" in req_payload):
            fallback_body = {
                k: v for k, v in req_payload.items()
                if k not in ("stream_options", "reasoning_effort", "service_tier")
            }
            try:
                resp_ctx = _open_stream(fallback_body)
            except Exception:
                resp_ctx = None
        else:
            resp_ctx = None
        if resp_ctx is None:
            # Graceful fallback to non-streaming call_provider_chat (handles proxies that reject stream=True)
            full_msgs = list(messages)
            if system_prompt and (not full_msgs or full_msgs[0].get("role") != "system"):
                full_msgs.insert(0, {"role": "system", "content": system_prompt})
            p = {"model": provider_cfg.get("model") or "", "messages": full_msgs, "max_tokens": max_tokens}
            if temperature is not None:
                p["temperature"] = temperature
            if tools:
                p["tools"] = tools
            fb = providers.call_provider_chat(provider_cfg, p, timeout=req_timeout)
            msg = ((fb.get("choices") or [{}])[0] or {}).get("message") or {}
            txt = str(msg.get("content") or "")
            if txt and on_text_delta:
                on_text_delta(txt)
            return {
                "text": txt,
                "thinking": "",
                "tool_calls": list(msg.get("tool_calls") or []),
                "usage": fb.get("usage") if isinstance(fb.get("usage"), dict) else {},
                "ttfo_ms": int((time.monotonic() - t0) * 1000),
                "streamed": False,
            }
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Problem(f"{label} 流式请求失败：{type(exc).__name__}", 502) from None

    text_parts: list[str] = []
    thinking_parts: list[str] = []
    tool_calls_map: dict[int, dict] = {}
    usage_out: dict[str, Any] = {}

    with resp_ctx as resp:
        ctype = str(resp.headers.get("Content-Type") or "").lower()
        if "application/json" in ctype and "text/event-stream" not in ctype:
            raw_body = resp.read()
            parsed = json.loads(raw_body.decode("utf-8", "replace"))
            if protocol == "anthropic":
                parsed = providers._openai_response_from_anthropic(parsed)
            elif protocol == "gemini":
                parsed = providers._openai_response_from_gemini(parsed)
            msg = ((parsed.get("choices") or [{}])[0] or {}).get("message") or {}
            txt = str(msg.get("content") or "")
            if txt and on_text_delta:
                on_text_delta(txt)
            return {
                "text": txt,
                "thinking": "",
                "tool_calls": list(msg.get("tool_calls") or []),
                "usage": parsed.get("usage") if isinstance(parsed.get("usage"), dict) else {},
                "ttfo_ms": int((time.monotonic() - t0) * 1000),
                "streamed": False,
            }

        ant_blocks: dict[int, dict] = {}
        for ev_name, chunk in _iter_sse_json(resp, still_owned=still_owned):
            if not isinstance(chunk, dict):
                continue
            if protocol == "anthropic":
                ctype_ev = str(chunk.get("type") or ev_name or "")
                if ctype_ev == "message_start":
                    u = ((chunk.get("message") or {}).get("usage") or {})
                    if isinstance(u, dict):
                        usage_out["prompt_tokens"] = int(u.get("input_tokens") or 0)
                        if u.get("cache_read_input_tokens") is not None:
                            usage_out["cache_read_input_tokens"] = int(u.get("cache_read_input_tokens") or 0)
                        if u.get("cache_creation_input_tokens") is not None:
                            usage_out["cache_creation_input_tokens"] = int(u.get("cache_creation_input_tokens") or 0)
                elif ctype_ev == "content_block_start":
                    idx = int(chunk.get("index") or 0)
                    blk = chunk.get("content_block") or {}
                    btype = str(blk.get("type") or "")
                    ant_blocks[idx] = {"type": btype, "id": blk.get("id") or f"call_{idx}", "name": blk.get("name") or "", "args": []}
                elif ctype_ev == "content_block_delta":
                    idx = int(chunk.get("index") or 0)
                    delta = chunk.get("delta") or {}
                    dtype = str(delta.get("type") or "")
                    if dtype == "text_delta":
                        txt = str(delta.get("text") or "")
                        if txt:
                            if not first_mono:
                                first_mono = time.monotonic()
                            text_parts.append(txt)
                            if on_text_delta:
                                on_text_delta(txt)
                    elif dtype == "thinking_delta":
                        th = str(delta.get("thinking") or "")
                        if th:
                            if not first_mono:
                                first_mono = time.monotonic()
                            thinking_parts.append(th)
                            if on_thinking_delta:
                                on_thinking_delta(th)
                    elif dtype == "input_json_delta":
                        part = str(delta.get("partial_json") or "")
                        if idx in ant_blocks and part:
                            ant_blocks[idx]["args"].append(part)
                elif ctype_ev == "message_delta":
                    u = chunk.get("usage") or {}
                    if isinstance(u, dict) and u.get("output_tokens") is not None:
                        usage_out["completion_tokens"] = int(u.get("output_tokens") or 0)
            elif protocol == "gemini":
                um = chunk.get("usageMetadata")
                if isinstance(um, dict):
                    usage_out["prompt_tokens"] = int(um.get("promptTokenCount") or 0)
                    usage_out["completion_tokens"] = int(um.get("candidatesTokenCount") or 0)
                    if um.get("cachedContentTokenCount") is not None:
                        usage_out["prompt_tokens_details"] = {"cached_tokens": int(um.get("cachedContentTokenCount") or 0)}
                for cand in chunk.get("candidates") or []:
                    parts = ((cand.get("content") or {}).get("parts") or [])
                    for p_idx, part in enumerate(parts):
                        if not isinstance(part, dict):
                            continue
                        if part.get("thought") and part.get("text"):
                            th = str(part["text"])
                            if not first_mono:
                                first_mono = time.monotonic()
                            thinking_parts.append(th)
                            if on_thinking_delta:
                                on_thinking_delta(th)
                        elif "text" in part and part["text"]:
                            txt = str(part["text"])
                            if not first_mono:
                                first_mono = time.monotonic()
                            text_parts.append(txt)
                            if on_text_delta:
                                on_text_delta(txt)
                        elif isinstance(part.get("functionCall"), dict):
                            fc = part["functionCall"]
                            tc_idx = len(tool_calls_map)
                            tool_calls_map[tc_idx] = {
                                "id": f"call_gem_{tc_idx}",
                                "type": "function",
                                "function": {
                                    "name": str(fc.get("name") or ""),
                                    "arguments": json.dumps(fc.get("args") or {}, ensure_ascii=False),
                                },
                            }
            else:
                # OpenAI Chat Completions SSE
                if isinstance(chunk.get("usage"), dict):
                    usage_out.update(chunk["usage"])
                for ch in chunk.get("choices") or []:
                    if not isinstance(ch, dict):
                        continue
                    delta = ch.get("delta") or {}
                    if not isinstance(delta, dict):
                        continue
                    th = delta.get("reasoning_content") or delta.get("reasoning") or ""
                    if th:
                        th_s = str(th)
                        if not first_mono:
                            first_mono = time.monotonic()
                        thinking_parts.append(th_s)
                        if on_thinking_delta:
                            on_thinking_delta(th_s)
                    txt = delta.get("content") or ""
                    if txt:
                        txt_s = str(txt)
                        if not first_mono:
                            first_mono = time.monotonic()
                        text_parts.append(txt_s)
                        if on_text_delta:
                            on_text_delta(txt_s)
                    for tc in delta.get("tool_calls") or []:
                        if not isinstance(tc, dict):
                            continue
                        idx = int(tc.get("index") or 0)
                        entry = tool_calls_map.setdefault(
                            idx,
                            {"id": f"call_{idx}", "type": "function", "function": {"name": "", "arguments": ""}},
                        )
                        if tc.get("id"):
                            entry["id"] = str(tc["id"])
                        fn = tc.get("function") or {}
                        if isinstance(fn, dict):
                            if fn.get("name"):
                                entry["function"]["name"] += str(fn["name"])
                            if fn.get("arguments"):
                                entry["function"]["arguments"] += str(fn["arguments"])

        if protocol == "anthropic":
            for idx in sorted(ant_blocks):
                blk = ant_blocks[idx]
                if blk["type"] == "tool_use" and blk["name"]:
                    tool_calls_map[idx] = {
                        "id": blk["id"],
                        "type": "function",
                        "function": {
                            "name": blk["name"],
                            "arguments": "".join(blk["args"]) or "{}",
                        },
                    }

    tool_calls = [tool_calls_map[i] for i in sorted(tool_calls_map)]
    joined_text = "".join(text_parts)
    if "<" in joined_text:
        from . import brain_harness

        if brain_harness.has_inline_tool_markup(joined_text):
            if not tool_calls and tools:
                allowed_s: set[str] = set()
                schemas_s: dict[str, dict[str, Any]] = {}
                for t_spec in tools:
                    if not isinstance(t_spec, dict):
                        continue
                    fn_s = t_spec.get("function") if isinstance(t_spec.get("function"), dict) else t_spec
                    nm_s = str(fn_s.get("name") or "").strip()
                    if nm_s:
                        allowed_s.add(nm_s)
                        if isinstance(fn_s.get("parameters"), dict):
                            schemas_s[nm_s] = fn_s["parameters"]
                in_calls_s, cleaned_s, _ = brain_harness.parse_inline_tool_calls(
                    joined_text, allowed_names=allowed_s, param_schemas=schemas_s
                )
                if in_calls_s:
                    tool_calls = [
                        {
                            "id": f"call_stream_dsml_{idx_s}",
                            "type": "function",
                            "function": {
                                "name": c_s["name"],
                                "arguments": json.dumps(c_s["arguments"], ensure_ascii=False),
                            },
                        }
                        for idx_s, c_s in enumerate(in_calls_s)
                    ]
                joined_text = cleaned_s
            else:
                joined_text = brain_harness.strip_inline_tool_markup(joined_text)
    return {
        "text": joined_text,
        "thinking": "".join(thinking_parts),
        "tool_calls": tool_calls,
        "usage": usage_out,
        "ttfo_ms": int(((first_mono or time.monotonic()) - t0) * 1000),
        "streamed": True,
    }


def _merge_usage(acc: dict[str, int], u: dict[str, Any]) -> None:
    if not isinstance(u, dict) or not u:
        return
    from . import usage as usage_mod
    norm = usage_mod.extract_usage_from_response({"usage": u})
    if not norm:
        return
    acc["input_tokens"] = acc.get("input_tokens", 0) + norm["input_tokens"]
    acc["output_tokens"] = acc.get("output_tokens", 0) + norm["output_tokens"]
    acc["cache_read_tokens"] = acc.get("cache_read_tokens", 0) + norm["cache_read_tokens"]
    acc["cache_write_tokens"] = acc.get("cache_write_tokens", 0) + norm["cache_write_tokens"]
    if norm.get("cache_reported"):
        acc["cache_reported"] = 1
    step_ctx = int(norm.get("context_tokens") or 0)
    if step_ctx > 0:
        acc["context_tokens"] = step_ctx


def run_native_agent_stage(
    job: dict,
    prompt: str,
    last: bool,
    still_owned: Callable[[], bool],
    *,
    provider_cfg: dict,
    effective_mode: str = "full",
    work_dir: Path | str | None = None,
    use_cua: bool = False,
    store_root: str = "",
    runner: str = "",
    effort: str = "",
    speed: str = "",
    max_tokens: int = 4096,
    on_progress: Callable[[str], None] | None = None,
    finalize: Callable[[str, bool], dict] | None = None,
    max_steps: int = 16,
    max_wall_sec: float = 1800.0,
    session_messages: list[dict[str, Any]] | None = None,
    delta_prompt: str = "",
) -> dict[str, Any]:
    """Run a streaming native Agent stage with local tools + MCP Hub + optional Cua."""
    tid = str(job.get("id") or "")
    phase = str(job.get("phase") or "")
    flow = str(job.get("flow") or "brief")
    model_name = str(provider_cfg.get("model") or "")
    prov_label = str(provider_cfg.get("label") or runner or "Native Agent")
    t_start = time.monotonic()

    stream_bus.start_stage(tid, phase=phase, runner=runner or "native", model=model_name, transport="native_stream")
    if callable(on_progress):
        on_progress(f"正在流式连接 {prov_label} ({model_name})…")

    # Determine whether to expose local workspace tools
    ws_path: Path | None = None
    if work_dir:
        try:
            cand_p = Path(work_dir).expanduser().resolve()
            if cand_p.is_dir():
                ws_path = cand_p
        except OSError:
            ws_path = None
    allow_write = effective_mode in ("full", "computer_use") and not last
    allow_shell = effective_mode in ("full", "computer_use") and not last
    _att_roots: list[Path] = []
    for _att in (job.get("current_turn_attachments") or job.get("attachments") or []):
        if isinstance(_att, dict) and _att.get("path"):
            try:
                _ap = Path(str(_att["path"])).expanduser().resolve()
                _att_roots.append(_ap.parent if _ap.is_file() else _ap)
            except OSError:
                pass
    is_direct_proxy = bool(job.get("direct_proxy")) or flow == "direct"
    if is_direct_proxy:
        for _proj in (job.get("direct_projects_index") or []):
            if isinstance(_proj, dict) and _proj.get("root_path"):
                try:
                    _pr = Path(str(_proj["root_path"])).expanduser().resolve()
                    if _pr.is_dir() and _pr not in _att_roots:
                        _att_roots.append(_pr)
                except OSError:
                    pass
    local_tools = (
        LocalWorkspaceTools(
            ws_path,
            allow_write=allow_write,
            allow_shell=allow_shell,
            store_root=str(store_root or ""),
            line=str(job.get("line") or ""),
            extra_read_roots=_att_roots,
            still_owned=still_owned,
        )
        if (effective_mode != "sandbox" and ws_path and flow != "quick" and not last)
        else None
    )

    hub_store = Store(store_root) if store_root and effective_mode != "sandbox" else None
    has_hub = bool(hub_store and job.get("_mcp_has_hub_tools"))
    eff_runner = str(runner or job.get("runner") or "")
    cua_bin = cua.driver_bin() if (effective_mode != "sandbox" and use_cua and not last) else ""
    cua_ws_dir: str | None = str(ws_path) if ws_path else None
    if cua_ws_dir is None:
        raw_job_ws = str(job.get("workspace_dir") or "").strip()
        if raw_job_ws:
            try:
                cand_ws = Path(raw_job_ws).expanduser().resolve()
                if cand_ws.is_dir():
                    cua_ws_dir = str(cand_ws)
            except OSError:
                cua_ws_dir = None
    cua_ctx = (
        cua.CuaMcpSession(
            cua_bin,
            workspace_dir=cua_ws_dir,
        )
        if cua_bin
        else nullcontext(None)
    )

    system_prompt = (
        "你是 Veeco 内置高速智能执行引擎。直接、准确、简洁地回应用户要求；"
        "涉及本地文件或命令时优先调用工具核实，不要臆造不存在的文件或结果。"
    )
    if last:
        system_prompt = "你是 Veeco 验收复核员，严格按要求输出 JSON 验收结论。"
    elif is_direct_proxy:
        system_prompt = "直接、准确地回应用户要求；需要项目或文件上下文时自行使用工具按需查阅。"
    elif flow == "quick":
        system_prompt = "你是 Veeco 内置高速助手，直接、自然、简洁地回答用户问题。"

    used_session_resume = bool(isinstance(session_messages, list) and session_messages and delta_prompt)
    if used_session_resume:
        messages: list[dict[str, Any]] = [dict(m) for m in session_messages if isinstance(m, dict)]
        messages.append({"role": "user", "content": delta_prompt})
    else:
        messages = [{"role": "user", "content": prompt}]
    usage_acc: dict[str, int] = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cache_reported": 0,
        "context_tokens": 0,
    }
    first_ttfo_ms = 0
    final_text = ""

    with cua_ctx as cua_sess:
        tools_specs: list[dict] = []
        local_names: set[str] = set()
        cua_names: set[str] = set()
        hub_names: set[str] = set()
        if local_tools is not None:
            tools_specs.extend(local_tools.openai_specs())
            local_names = local_tools.tool_names()
        if cua_sess is not None:
            cua_specs = cua.mcp_tools_to_openai(cua_sess.list_tools())
            tools_specs.extend(cua_specs)
            cua_names = {s["function"]["name"] for s in cua_specs}
        if has_hub and hub_store is not None and not last:
            try:
                hub_raw = mcp_hub.list_hub_tools(
                    hub_store,
                    line=str(job.get("line") or ""),
                    exec_mode=effective_mode,
                    runner=eff_runner,
                    prompt_text=prompt,
                )
                hub_specs = cua.mcp_tools_to_openai(hub_raw)
                tools_specs.extend(hub_specs)
                hub_names = {s["function"]["name"] for s in hub_specs}
            except Exception:
                pass

        eff_max_steps = max(1, int(max_steps))
        eff_max_wall = max(30.0, float(max_wall_sec or 1800.0))
        for step_idx in range(eff_max_steps):
            if not still_owned():
                raise Problem("任务已暂停或领取失效", 409)
            elapsed_s = time.monotonic() - t_start
            rem_wall = eff_max_wall - elapsed_s
            if step_idx > 0 and rem_wall <= 0:
                final_text = final_text or f"已达到阶段时间上限（{int(eff_max_wall)}s），请基于已有进度继续或拆小任务。"
                break
            _fold_old_tool_results_inplace(messages)
            step_http_timeout = max(15.0, min(90.0, rem_wall))

            turn_res = stream_provider_turn(
                provider_cfg,
                messages,
                tools=tools_specs if tools_specs else None,
                system_prompt=system_prompt,
                max_tokens=max_tokens,
                temperature=float(provider_cfg["temperature"]) if provider_cfg.get("temperature") is not None else 0.2,
                effort=effort,
                speed=speed,
                thinking_budget=int(provider_cfg["thinking_budget"]) if isinstance(provider_cfg.get("thinking_budget"), int) else None,
                timeout=step_http_timeout,
                still_owned=still_owned,
                on_text_delta=lambda d: stream_bus.publish(tid, "text_delta", {"delta": d}),
                on_thinking_delta=lambda d: stream_bus.publish(tid, "thinking_delta", {"delta": d}),
            )
            if not first_ttfo_ms:
                first_ttfo_ms = int(turn_res.get("ttfo_ms") or 0)
            _merge_usage(usage_acc, turn_res.get("usage") or {})
            tcalls = turn_res.get("tool_calls") or []
            if not tcalls:
                final_text = str(turn_res.get("text") or "").strip()
                break

            messages.append({
                "role": "assistant",
                "content": turn_res.get("text") or "",
                "tool_calls": tcalls,
            })

            parsed_calls: list[tuple[dict, str, dict, str]] = []
            for tc in tcalls:
                fn_obj = tc.get("function") or {}
                tname = str(fn_obj.get("name") or "")
                raw_args = fn_obj.get("arguments") or "{}"
                try:
                    targs = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args if isinstance(raw_args, dict) else {})
                except json.JSONDecodeError:
                    targs = {}
                call_id = str(tc.get("id") or f"call_{step_idx}_{tname}")[:64]
                parsed_calls.append((tc, tname, targs, call_id))

            def _exec_single_local_ro(name: str, args: dict) -> tuple[bool, str]:
                assert local_tools is not None
                return local_tools.execute(name, args)

            ro_batch = (
                local_tools is not None
                and len(parsed_calls) >= 2
                and all(tn in local_names and tn in _READ_ONLY_PARALLEL_TOOLS for _, tn, _, _ in parsed_calls)
            )
            step_results: list[tuple[str, str]] = []
            if ro_batch:
                if not still_owned():
                    raise Problem("任务已暂停或领取失效", 409)
                labels = [local_tools.describe_call(tn, ta) for _, tn, ta, _ in parsed_calls]
                for (_, tn, _, cid), lbl in zip(parsed_calls, labels):
                    stream_bus.publish(tid, "tool_start", {"call_id": cid, "name": tn, "label": lbl})
                    if callable(on_progress):
                        on_progress(lbl)
                with ThreadPoolExecutor(max_workers=min(6, len(parsed_calls))) as pool:
                    futs = [pool.submit(_exec_single_local_ro, tn, ta) for _, tn, ta, _ in parsed_calls]
                    outcomes = []
                    for f in futs:
                        try:
                            outcomes.append(f.result())
                        except Exception as _ro_exc:
                            outcomes.append((False, f"工具并行执行异常: {_ro_exc}"))
                if not still_owned():
                    raise Problem("任务已暂停或领取失效", 409)
                for (tc, tn, _, cid), lbl, (ok, out_txt) in zip(parsed_calls, labels, outcomes):
                    stream_bus.publish(tid, "tool_end", {"call_id": cid, "name": tn, "label": lbl, "ok": ok})
                    step_results.append((str(tc.get("id") or f"call_{step_idx}"), out_txt))
            else:
                for tc, tname, targs, call_id in parsed_calls:
                    if not still_owned():
                        raise Problem("任务已暂停或领取失效", 409)
                    if local_tools is not None and tname in local_names:
                        lbl = local_tools.describe_call(tname, targs)
                        stream_bus.publish(tid, "tool_start", {"call_id": call_id, "name": tname, "label": lbl})
                        if callable(on_progress):
                            on_progress(lbl)
                        ok, out_txt = local_tools.execute(tname, targs)
                        stream_bus.publish(tid, "tool_end", {"call_id": call_id, "name": tname, "label": lbl, "ok": ok})
                    elif cua_sess is not None and tname in cua_names:
                        lbl = f"桌面/浏览器 {tname}"
                        stream_bus.publish(tid, "tool_start", {"call_id": call_id, "name": tname, "kind": "browser", "label": lbl})
                        if callable(on_progress):
                            on_progress(lbl)
                        try:
                            res_obj = cua_sess.call_tool(tname, targs)
                            if isinstance(res_obj, dict):
                                out_txt = cua.sanitize_mcp_result(res_obj)
                                ok = not bool(res_obj.get("isError"))
                            else:
                                out_txt = _truncate_text(str(res_obj or ""), cua.MAX_TOOL_TEXT_BYTES)
                                ok = not out_txt.lstrip().startswith("[MCP_TOOL_ERROR]")
                        except Exception as exc:
                            ok, out_txt = False, f"Cua 调用失败: {exc}"
                        stream_bus.publish(tid, "tool_end", {"call_id": call_id, "name": tname, "kind": "browser", "label": lbl, "ok": ok})
                    elif hub_store is not None and (
                        tname in hub_names
                        or (has_hub and (tname.startswith("mcp__") or tname in ("veeco_mcp_discover", "veeco_mcp_call")))
                    ):
                        lbl = f"MCP 工具 {tname}"
                        stream_bus.publish(tid, "tool_start", {"call_id": call_id, "name": tname, "label": lbl})
                        if callable(on_progress):
                            on_progress(lbl)
                        try:
                            res_obj = mcp_hub.call_hub_tool(
                                hub_store,
                                line=str(job.get("line") or ""),
                                exec_mode=effective_mode,
                                runner=eff_runner,
                                task_id=tid,
                                full_tool_name=tname,
                                arguments=targs,
                            )
                            if isinstance(res_obj, dict) and "content" in res_obj:
                                out_txt = _truncate_text(cua.sanitize_mcp_result(res_obj))
                                ok = not bool(res_obj.get("isError"))
                            else:
                                out_txt = _truncate_text(
                                    json.dumps(res_obj, ensure_ascii=False)
                                    if not isinstance(res_obj, str)
                                    else res_obj
                                )
                                ok = not (isinstance(res_obj, dict) and bool(res_obj.get("isError")))
                        except Exception as exc:
                            ok, out_txt = False, f"MCP 调用失败: {exc}"
                        stream_bus.publish(tid, "tool_end", {"call_id": call_id, "name": tname, "label": lbl, "ok": ok})
                    else:
                        ok, out_txt = False, f"未注册工具: {tname}"
                    step_results.append((str(tc.get("id") or f"call_{step_idx}"), out_txt))

            # Append Stop+Signal pacing suffix to the very last tool result (cache-prefix friendly).
            elapsed_after = int(time.monotonic() - t_start)
            rem_after = eff_max_wall - (time.monotonic() - t_start)
            pacing = f"\n\n[elapsed {elapsed_after}s | step {step_idx + 1}/{eff_max_steps}]"
            if (step_idx + 1) >= eff_max_steps - 1 or rem_after < 45.0:
                pacing += " 提示：即将到达步骤或时间上限，请立即收敛并给出当前结论、已完成改动与未尽项。"
            for r_i, (tool_call_id, out_txt) in enumerate(step_results):
                content_out = (out_txt + pacing) if r_i == len(step_results) - 1 else out_txt
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call_id,
                    "content": content_out,
                })

            if step_idx == eff_max_steps - 1 and not final_text:
                final_text = str(turn_res.get("text") or "").strip() or "已完成工具步骤执行。"

    if final_text:
        messages.append({"role": "assistant", "content": final_text})

    wall_ms = int((time.monotonic() - t_start) * 1000)
    norm_usage: dict[str, Any] = {}
    if usage_acc["input_tokens"] or usage_acc["output_tokens"] or usage_acc["cache_read_tokens"]:
        norm_usage = {
            "input_tokens": usage_acc["input_tokens"],
            "output_tokens": usage_acc["output_tokens"],
            "cache_read_tokens": usage_acc["cache_read_tokens"],
            "cache_write_tokens": usage_acc["cache_write_tokens"],
            "cache_reported": bool(usage_acc["cache_reported"]),
            "context_tokens": usage_acc["context_tokens"],
        }
        stream_bus.publish(tid, "usage", {"usage": norm_usage, "model": model_name})

    fin = finalize(final_text, last) if callable(finalize) else ({"pass": True, "output": final_text} if last else {"output": final_text})
    if isinstance(fin, dict):
        if norm_usage:
            fin["usage"] = norm_usage
        if model_name:
            fin["model"] = model_name
        fin["_session_messages"] = messages
        fin["_session_resumed"] = used_session_resume
        fin["_perf"] = {
            "transport": "native_stream_resumed" if used_session_resume else "native_stream",
            "prompt_chars": len(delta_prompt if used_session_resume else prompt),
            "ttfo_ms": first_ttfo_ms,
            "runner_wall_ms": wall_ms,
            "model": model_name,
            "effort": effort,
            "mcp_isolated": True,
            "exit_code": 0,
            "output_chars": len(str(fin.get("output") or "")),
        }
    return fin


def _build_direct_messages(job: dict, prompt_atts: list[dict] | None = None) -> list[dict[str, Any]]:
    """Build clean multi-turn chat messages for direct model I/O without Agent Core prompt bloat."""
    messages: list[dict[str, Any]] = []
    conv = job.get("conversation")
    if isinstance(conv, list) and conv:
        for item in conv[-24:]:
            if not isinstance(item, dict):
                continue
            role = "assistant" if str(item.get("role") or "").strip().lower() == "assistant" else "user"
            txt = str(item.get("text") or "").strip()
            if txt:
                messages.append({"role": role, "content": txt})

    body_txt = str(job.get("body") or job.get("title") or "").strip()
    extra_parts: list[str] = []
    quotes = job.get("quoted_turns")
    if isinstance(quotes, list) and quotes:
        q_lines: list[str] = []
        for q in quotes[:4]:
            if not isinstance(q, dict):
                continue
            excerpt = str(q.get("excerpt") or q.get("assistant_reply") or q.get("user_prompt") or "").strip()
            if excerpt:
                q_lines.append(f"[引用第 {int(q.get('round') or 1)} 轮]\n{excerpt[:1600]}")
        if q_lines:
            extra_parts.append("\n\n".join(q_lines))

    ref_tasks = job.get("referenced_tasks")
    if isinstance(ref_tasks, list) and ref_tasks:
        from . import collab
        ref_block = collab.format_referenced_tasks_prompt_block(ref_tasks).strip()
        if ref_block:
            extra_parts.append(ref_block)

    atts = [a for a in (prompt_atts or []) if isinstance(a, dict)]
    if atts:
        att_lines = [
            f"- {a.get('filename') or 'attachment'} ({a.get('mime') or 'application/octet-stream'}, {a.get('path') or a.get('url') or ''})"
            for a in atts
        ]
        extra_parts.append("[附带文件]\n" + "\n".join(att_lines))

    mats: list[str] = []
    for m in (job.get("materials") or []):
        m_txt = str(m.get("body") if isinstance(m, dict) else m or "").strip()
        if m_txt:
            mats.append(m_txt)

    if mats:
        if not conv:
            extra_parts.append("[补充说明]\n" + "\n".join(f"- {m}" for m in mats[-6:]))
        else:
            existing_user_text = "\n".join(m["content"] for m in messages if m["role"] == "user")
            missing_mats = [m for m in mats[-6:] if m not in existing_user_text]
            if missing_mats:
                extra_parts.append("[补充说明]\n" + "\n".join(f"- {m}" for m in missing_mats))

    prior_qa = job.get("prior_stage_progress")
    if isinstance(prior_qa, dict):
        qa_body = str(prior_qa.get("detail_body") or prior_qa.get("context") or "").strip()
        qa_q = str(prior_qa.get("question") or "").strip()
        qa_asst = "\n\n".join(p for p in (qa_body[:4000], f"【待确认问题】{qa_q}" if qa_q else "") if p).strip()
        if qa_asst:
            # Ensure prior Q&A assistant progress sits as an assistant turn before the user's answer
            if not messages:
                if body_txt:
                    messages.append({"role": "user", "content": body_txt})
            if messages and messages[-1]["role"] == "user":
                messages.append({"role": "assistant", "content": qa_asst})
                if extra_parts:
                    messages.append({"role": "user", "content": "\n\n".join(extra_parts)})
                    return messages
            elif messages and messages[-1]["role"] == "assistant" and qa_asst not in messages[-1]["content"]:
                messages[-1]["content"] = (messages[-1]["content"] + "\n\n" + qa_asst).strip()

    if messages and messages[-1]["role"] == "assistant":
        body_already_present = bool(body_txt) and any(body_txt in m["content"] for m in messages if m["role"] == "user")
        if body_already_present and extra_parts:
            messages.append({"role": "user", "content": "\n\n".join(extra_parts)})
        else:
            user_content = (body_txt + ("\n\n" + "\n\n".join(extra_parts) if extra_parts else "")).strip() or "你好"
            messages.append({"role": "user", "content": user_content})
    elif messages and messages[-1]["role"] == "user":
        cur_last = str(messages[-1]["content"] or "").strip()
        if not cur_last:
            user_content = (body_txt + ("\n\n" + "\n\n".join(extra_parts) if extra_parts else "")).strip() or "你好"
            messages[-1]["content"] = user_content
        elif extra_parts:
            messages[-1]["content"] = (cur_last + "\n\n" + "\n\n".join(extra_parts)).strip()
    else:
        user_content = (body_txt + ("\n\n" + "\n\n".join(extra_parts) if extra_parts else "")).strip() or "你好"
        messages.append({"role": "user", "content": user_content})
    return messages


def run_direct_model_stage(
    job: dict,
    last: bool,
    still_owned: Callable[[], bool],
    *,
    provider_cfg: dict,
    prompt_atts: list[dict] | None = None,
    runner: str = "",
    effort: str = "",
    speed: str = "",
    max_tokens: int = 4096,
    on_progress: Callable[[str], None] | None = None,
    finalize: Callable[[str, bool], dict] | None = None,
    fallback_prompt: str = "",
) -> dict[str, Any]:
    """Execute direct single-turn streaming LLM I/O without local tools, MCP, Cua, or Agent Core prompt."""
    tid = str(job.get("id") or "")
    phase = str(job.get("phase") or "")
    model_name = str(provider_cfg.get("model") or "")
    prov_label = str(provider_cfg.get("label") or runner or "Direct Model")
    t_start = time.monotonic()

    if tid:
        stream_bus.start_stage(tid, phase=phase, runner=runner or "model", model=model_name, transport="model_direct")
    if callable(on_progress):
        on_progress(f"正在直连 {prov_label} ({model_name})…")

    if not still_owned():
        raise Problem("任务已暂停或领取失效", 409)

    if last and fallback_prompt:
        messages: list[dict[str, Any]] = [{"role": "user", "content": fallback_prompt}]
    else:
        messages = _build_direct_messages(job, prompt_atts)

    prompt_chars = sum(len(str(m.get("content") or "")) for m in messages)
    turn_res = stream_provider_turn(
        provider_cfg,
        messages,
        tools=None,
        system_prompt="",
        max_tokens=max_tokens,
        temperature=float(provider_cfg["temperature"]) if provider_cfg.get("temperature") is not None else 0.2,
        effort=effort,
        speed=speed,
        thinking_budget=int(provider_cfg["thinking_budget"]) if isinstance(provider_cfg.get("thinking_budget"), int) else None,
        still_owned=still_owned,
        on_text_delta=(lambda d: stream_bus.publish(tid, "text_delta", {"delta": d})) if tid else None,
        on_thinking_delta=(lambda d: stream_bus.publish(tid, "thinking_delta", {"delta": d})) if tid else None,
    )
    if not still_owned():
        raise Problem("任务已暂停或领取失效", 409)

    usage_acc: dict[str, int] = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cache_reported": 0,
        "context_tokens": 0,
    }
    _merge_usage(usage_acc, turn_res.get("usage") or {})
    final_text = str(turn_res.get("text") or "").strip()
    wall_ms = int((time.monotonic() - t_start) * 1000)
    ttfo_ms = int(turn_res.get("ttfo_ms") or wall_ms)
    norm_usage: dict[str, Any] = {}
    if usage_acc["input_tokens"] or usage_acc["output_tokens"] or usage_acc["cache_read_tokens"]:
        norm_usage = {
            "input_tokens": usage_acc["input_tokens"],
            "output_tokens": usage_acc["output_tokens"],
            "cache_read_tokens": usage_acc["cache_read_tokens"],
            "cache_write_tokens": usage_acc["cache_write_tokens"],
            "cache_reported": bool(usage_acc["cache_reported"]),
            "context_tokens": usage_acc["context_tokens"],
        }
        if tid:
            stream_bus.publish(tid, "usage", {"usage": norm_usage, "model": model_name})

    fin = finalize(final_text, last) if callable(finalize) else ({"pass": True, "output": final_text} if last else {"output": final_text})
    if isinstance(fin, dict):
        if norm_usage:
            fin["usage"] = norm_usage
        if model_name:
            fin["model"] = model_name
        fin["_perf"] = {
            "transport": "model_direct",
            "prompt_chars": prompt_chars,
            "ttfo_ms": ttfo_ms,
            "runner_wall_ms": wall_ms,
            "model": model_name,
            "effort": effort,
            "mcp_isolated": True,
            "exit_code": 0,
            "output_chars": len(str(fin.get("output") or "")),
        }
    return fin
