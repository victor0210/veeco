"""Loopback OpenAI Responses API <-> DeepSeek Chat Completions bridge."""
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request

from .store import Problem

DEEPSEEK_DEFAULT_BASE = "https://api.deepseek.com"
DEEPSEEK_MODELS = ("deepseek-chat", "deepseek-reasoner")


def _extract_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in ("input_text", "output_text", "text", None):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "\n".join(p for p in parts if p)
    return "" if content is None else str(content)


def _normalize_tools(tools):
    out = []
    for tool in tools or []:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
            fn = tool["function"]
            out.append({
                "type": "function",
                "function": {
                    "name": fn.get("name", ""),
                    "description": fn.get("description", ""),
                    "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                },
            })
        elif tool.get("type") == "function" and tool.get("name"):
            out.append({
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get("parameters") or {"type": "object", "properties": {}},
                },
            })
    return out


def responses_to_chat_request(payload: dict) -> dict:
    """Convert an OpenAI Responses API request payload into DeepSeek Chat Completions format."""
    if not isinstance(payload, dict):
        raise Problem("请求格式无效")
    model = str(payload.get("model") or "deepseek-chat")
    messages = []
    instructions = payload.get("instructions")
    if isinstance(instructions, str) and instructions.strip():
        messages.append({"role": "system", "content": instructions.strip()})

    raw_input = payload.get("input")
    if isinstance(raw_input, str):
        messages.append({"role": "user", "content": raw_input})
    elif isinstance(raw_input, list):
        for item in raw_input:
            if isinstance(item, str):
                messages.append({"role": "user", "content": item})
                continue
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if itype == "function_call":
                call = {
                    "id": str(item.get("call_id") or item.get("id") or f"call_{secrets.token_hex(6)}"),
                    "type": "function",
                    "function": {
                        "name": str(item.get("name") or ""),
                        "arguments": item.get("arguments") if isinstance(item.get("arguments"), str)
                        else json.dumps(item.get("arguments") or {}, ensure_ascii=False),
                    },
                }
                if messages and messages[-1].get("role") == "assistant" and "tool_calls" in messages[-1]:
                    messages[-1]["tool_calls"].append(call)
                else:
                    messages.append({"role": "assistant", "content": "", "tool_calls": [call]})
            elif itype == "function_call_output":
                messages.append({
                    "role": "tool",
                    "tool_call_id": str(item.get("call_id") or ""),
                    "content": _extract_text(item.get("output")),
                })
            elif itype == "message" or "role" in item:
                role = str(item.get("role") or "user")
                if role == "developer":
                    role = "system"
                if role not in ("system", "user", "assistant", "tool"):
                    role = "user"
                text = _extract_text(item.get("content"))
                if role == "tool":
                    messages.append({
                        "role": "tool",
                        "tool_call_id": str(item.get("tool_call_id") or item.get("call_id") or ""),
                        "content": text,
                    })
                else:
                    messages.append({"role": role, "content": text})

    if not messages:
        messages.append({"role": "user", "content": ""})

    chat_payload = {
        "model": model,
        "messages": messages,
        "stream": False,
    }
    tools = _normalize_tools(payload.get("tools"))
    if tools:
        chat_payload["tools"] = tools
    if model != "deepseek-reasoner" and isinstance(payload.get("temperature"), (int, float)):
        chat_payload["temperature"] = payload["temperature"]
    if isinstance(payload.get("max_output_tokens"), int) and payload["max_output_tokens"] > 0:
        chat_payload["max_tokens"] = payload["max_output_tokens"]
    return chat_payload


def chat_to_responses_object(chat_resp: dict, model: str, response_id: str | None = None) -> dict:
    """Convert a DeepSeek Chat Completions response dict into an OpenAI Responses API object."""
    choices = chat_resp.get("choices") or []
    message = choices[0].get("message", {}) if choices and isinstance(choices[0], dict) else {}
    content = message.get("content") or ""
    tool_calls = message.get("tool_calls") or []
    output = []

    if content or not tool_calls:
        output.append({
            "id": f"msg_{secrets.token_hex(8)}",
            "type": "message",
            "status": "completed",
            "role": "assistant",
            "content": [{"type": "output_text", "text": str(content), "annotations": []}],
        })

    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") or {}
        raw_args = fn.get("arguments", "{}")
        args_str = raw_args if isinstance(raw_args, str) else json.dumps(raw_args, ensure_ascii=False)
        output.append({
            "id": f"fc_{secrets.token_hex(8)}",
            "type": "function_call",
            "status": "completed",
            "call_id": str(tc.get("id") or f"call_{secrets.token_hex(6)}"),
            "name": str(fn.get("name") or ""),
            "arguments": args_str,
        })

    usage_in = chat_resp.get("usage") or {}
    return {
        "id": response_id or f"resp_{secrets.token_hex(12)}",
        "object": "response",
        "created_at": int(time.time()),
        "status": "completed",
        "model": str(chat_resp.get("model") or model),
        "output": output,
        "usage": {
            "input_tokens": int(usage_in.get("prompt_tokens") or 0),
            "output_tokens": int(usage_in.get("completion_tokens") or 0),
            "total_tokens": int(usage_in.get("total_tokens") or 0),
        },
    }


def _sse(event_type: str, data: dict) -> bytes:
    return (f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n").encode("utf-8")


def responses_to_sse_bytes(resp_obj: dict) -> bytes:
    """Serialize a completed Responses API object into OpenAI Responses SSE frames."""
    chunks = []
    base = {
        "id": resp_obj["id"],
        "object": "response",
        "created_at": resp_obj["created_at"],
        "status": "in_progress",
        "model": resp_obj["model"],
        "output": [],
    }
    chunks.append(_sse("response.created", {"type": "response.created", "response": base}))
    chunks.append(_sse("response.in_progress", {"type": "response.in_progress", "response": base}))

    for idx, item in enumerate(resp_obj.get("output") or []):
        itype = item.get("type")
        if itype == "message":
            text = ""
            parts = item.get("content") or []
            if parts and isinstance(parts[0], dict):
                text = str(parts[0].get("text") or "")
            shell_item = {
                "id": item["id"],
                "type": "message",
                "status": "in_progress",
                "role": "assistant",
                "content": [],
            }
            chunks.append(_sse("response.output_item.added", {
                "type": "response.output_item.added", "output_index": idx, "item": shell_item,
            }))
            chunks.append(_sse("response.content_part.added", {
                "type": "response.content_part.added",
                "item_id": item["id"],
                "output_index": idx,
                "content_index": 0,
                "part": {"type": "output_text", "text": "", "annotations": []},
            }))
            if text:
                chunks.append(_sse("response.output_text.delta", {
                    "type": "response.output_text.delta",
                    "item_id": item["id"],
                    "output_index": idx,
                    "content_index": 0,
                    "delta": text,
                }))
            chunks.append(_sse("response.output_text.done", {
                "type": "response.output_text.done",
                "item_id": item["id"],
                "output_index": idx,
                "content_index": 0,
                "text": text,
            }))
            chunks.append(_sse("response.content_part.done", {
                "type": "response.content_part.done",
                "item_id": item["id"],
                "output_index": idx,
                "content_index": 0,
                "part": {"type": "output_text", "text": text, "annotations": []},
            }))
            chunks.append(_sse("response.output_item.done", {
                "type": "response.output_item.done", "output_index": idx, "item": item,
            }))
        elif itype == "function_call":
            args = str(item.get("arguments") or "")
            shell_fc = {
                "id": item["id"],
                "type": "function_call",
                "status": "in_progress",
                "call_id": item["call_id"],
                "name": item["name"],
                "arguments": "",
            }
            chunks.append(_sse("response.output_item.added", {
                "type": "response.output_item.added", "output_index": idx, "item": shell_fc,
            }))
            if args:
                chunks.append(_sse("response.function_call_arguments.delta", {
                    "type": "response.function_call_arguments.delta",
                    "item_id": item["id"],
                    "output_index": idx,
                    "delta": args,
                }))
            chunks.append(_sse("response.function_call_arguments.done", {
                "type": "response.function_call_arguments.done",
                "item_id": item["id"],
                "output_index": idx,
                "arguments": args,
            }))
            chunks.append(_sse("response.output_item.done", {
                "type": "response.output_item.done", "output_index": idx, "item": item,
            }))

    chunks.append(_sse("response.completed", {"type": "response.completed", "response": resp_obj}))
    return b"".join(chunks)


def call_deepseek_chat(payload: dict, *, api_key: str | None = None, base_url: str | None = None, timeout: int = 90) -> dict:
    """Call DeepSeek Chat Completions API cleanly without leaking keys into logs or errors."""
    secret = (api_key if api_key is not None else os.environ.get("DEEPSEEK_API_KEY", "")).strip()
    if not secret:
        raise Problem("未配置 DEEPSEEK_API_KEY 环境变量", 400)
    root = (base_url if base_url is not None else os.environ.get("DEEPSEEK_BASE_URL", DEEPSEEK_DEFAULT_BASE)).strip().rstrip("/")
    endpoint = root if root.endswith("/chat/completions") else f"{root}/chat/completions"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {secret}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err_body = exc.read(1024).decode("utf-8", "replace")
            parsed = json.loads(err_body)
            detail = str((parsed.get("error") or {}).get("message") or err_body[:160])
        except Exception:
            detail = f"HTTP {exc.code}"
        detail = detail.replace(secret, "[REDACTED]")
        raise Problem(f"DeepSeek 接口返回错误 ({exc.code})：{detail[:180]}", 502) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Problem(f"DeepSeek 网络请求失败：{type(exc).__name__}", 502) from None
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise Problem("DeepSeek 返回了无法解析的 JSON", 502) from None
    if not isinstance(parsed, dict) or not parsed.get("choices"):
        raise Problem("DeepSeek 返回缺少有效回复内容", 502)
    return parsed


class DeepSeekResponsesBridge:
    """Ephemeral loopback HTTP bridge exposing /v1/responses backed by DeepSeek /chat/completions."""

    def __init__(self, chat_fn=None, *, api_key: str | None = None, base_url: str | None = None):
        self.chat_fn = chat_fn or call_deepseek_chat
        self.api_key = api_key
        self.base_url_upstream = base_url
        self.bridge_token = secrets.token_urlsafe(24)
        self._server = None
        self._thread = None
        self.base_url = ""

    def handle_post(self, path: str, auth_header: str, raw_body: bytes):
        """Authenticate bearer token, adapt Responses payload -> DeepSeek Chat, and serialize response."""
        if path not in ("/v1/responses", "/responses"):
            return 404, "application/json", b'{"error":"not_found"}'
        token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
        if not hmac.compare_digest(token, self.bridge_token):
            return 401, "application/json", b'{"error":"unauthorized"}'
        if not 0 < len(raw_body) <= 2_000_000:
            return 413, "application/json", b'{"error":"payload_too_large"}'
        try:
            payload = json.loads(raw_body.decode("utf-8"))
            chat_req = responses_to_chat_request(payload)
            chat_resp = self.chat_fn(
                chat_req,
                api_key=self.api_key,
                base_url=self.base_url_upstream,
            )
            resp_obj = chat_to_responses_object(chat_resp, chat_req["model"])
        except Problem as exc:
            err = json.dumps({"error": {"message": str(exc)}}, ensure_ascii=False).encode("utf-8")
            return (exc.status if 400 <= exc.status < 600 else 502), "application/json", err
        except Exception as exc:
            err = json.dumps({"error": {"message": f"bridge error: {type(exc).__name__}"}}).encode("utf-8")
            return 500, "application/json", err
        if payload.get("stream"):
            return 200, "text/event-stream; charset=utf-8", responses_to_sse_bytes(resp_obj)
        return 200, "application/json; charset=utf-8", json.dumps(resp_obj, ensure_ascii=False).encode("utf-8")

    def __enter__(self):
        bridge = self

        class BridgeHandler(BaseHTTPRequestHandler):
            server_version = "ApliotBridge"

            def log_message(self, *args):
                pass

            def _send(self, code: int, body: bytes, mime: str):
                self.send_response(code)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send(400, b'{"error":"invalid_length"}', "application/json")
                    return
                if not 0 < length <= 2_000_000:
                    self._send(413, b'{"error":"payload_too_large"}', "application/json")
                    return
                raw = self.rfile.read(length)
                code, mime, body = bridge.handle_post(self.path, self.headers.get("Authorization", ""), raw)
                self._send(code, body, mime)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), BridgeHandler)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        return False
