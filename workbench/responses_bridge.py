"""Loopback OpenAI Responses API bridge for any Veeco provider (Gemini, DeepSeek, Anthropic, etc.)."""
from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
import urllib.parse

from . import deepseek_bridge, providers
from .store import Problem


def responses_to_openai_chat_request(
    payload: dict,
    *,
    raw_parts_by_call_id: dict[str, list[dict]] | None = None,
    default_model: str = "",
    thinking_effort: str = "",
) -> dict:
    """Convert an OpenAI Responses API payload to internal OpenAI chat payload with media & tool fidelity."""
    if not isinstance(payload, dict):
        raise Problem("请求格式无效")
    model = str(payload.get("model") or default_model or "gemini-2.5-flash").strip()
    messages: list[dict] = []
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
                call_id = str(item.get("call_id") or item.get("id") or f"call_{secrets.token_hex(6)}")
                call = {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": str(item.get("name") or ""),
                        "arguments": item.get("arguments")
                        if isinstance(item.get("arguments"), str)
                        else json.dumps(item.get("arguments") or {}, ensure_ascii=False),
                    },
                }
                if messages and messages[-1].get("role") == "assistant" and "tool_calls" in messages[-1]:
                    messages[-1]["tool_calls"].append(call)
                else:
                    msg_obj: dict = {"role": "assistant", "content": "", "tool_calls": [call]}
                    if raw_parts_by_call_id and call_id in raw_parts_by_call_id:
                        msg_obj["_gemini_raw_parts"] = list(raw_parts_by_call_id[call_id])
                    messages.append(msg_obj)
            elif itype == "function_call_output":
                out_raw = item.get("output")
                out_txt = out_raw if isinstance(out_raw, str) else deepseek_bridge._extract_text(out_raw)
                messages.append({
                    "role": "tool",
                    "tool_call_id": str(item.get("call_id") or ""),
                    "content": out_txt,
                })
            elif itype == "message" or "role" in item:
                role = str(item.get("role") or "user").lower()
                if role == "developer":
                    role = "system"
                if role not in ("system", "user", "assistant", "tool"):
                    role = "user"
                raw_content = item.get("content")
                if isinstance(raw_content, list) and any(
                    isinstance(p, dict) and p.get("type") == "input_image" for p in raw_content
                ):
                    norm_parts = []
                    for p in raw_content:
                        if not isinstance(p, dict):
                            continue
                        pt = p.get("type")
                        if pt in ("input_text", "output_text", "text") and isinstance(p.get("text"), str):
                            norm_parts.append({"type": "text", "text": p["text"]})
                        elif pt == "input_image":
                            url = p.get("image_url")
                            if isinstance(url, dict):
                                url = url.get("url")
                            if isinstance(url, str) and url:
                                norm_parts.append({"type": "image_url", "image_url": {"url": url}})
                    messages.append({"role": role, "content": norm_parts or ""})
                else:
                    text = deepseek_bridge._extract_text(raw_content)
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

    chat_payload: dict = {"model": model, "messages": messages, "stream": False}
    tools = deepseek_bridge._normalize_tools(payload.get("tools"))
    if tools:
        chat_payload["tools"] = tools
    if "tool_choice" in payload and payload["tool_choice"] is not None:
        chat_payload["tool_choice"] = payload["tool_choice"]
    if isinstance(payload.get("temperature"), (int, float)):
        chat_payload["temperature"] = float(payload["temperature"])
    if isinstance(payload.get("max_output_tokens"), int) and payload["max_output_tokens"] > 0:
        chat_payload["max_tokens"] = int(payload["max_output_tokens"])
    eff = thinking_effort or str(((payload.get("reasoning") or {}).get("effort") if isinstance(payload.get("reasoning"), dict) else "") or "").strip().lower()
    if eff:
        chat_payload["_effort"] = eff
    return chat_payload


class ProviderResponsesBridge:
    """Thread-safe ephemeral loopback /v1/responses server backed by providers.call_provider_chat."""

    def __init__(
        self,
        provider_cfg: dict,
        *,
        chat_fn=None,
        timeout: int = 90,
        thinking_effort: str = "",
        force_stream: bool = False,
    ):
        self.provider_cfg = dict(provider_cfg or {})
        self.chat_fn = chat_fn or providers.call_provider_chat
        self.timeout = timeout
        self.thinking_effort = thinking_effort
        self.force_stream = force_stream
        self.bridge_token = secrets.token_urlsafe(24)
        self._lock = threading.Lock()
        self._raw_parts_by_call_id: dict[str, list[dict]] = {}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.base_url = ""
        self.calls: list[dict] = []
        self.errors: list[str] = []

    def handle_post(self, raw_path: str, auth_header: str, raw_body: bytes):
        clean_path = urllib.parse.urlsplit(raw_path).path
        if clean_path not in ("/v1/responses", "/responses"):
            return 404, "application/json", b'{"error":{"message":"not_found"}}'
        token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""
        if not hmac.compare_digest(token, self.bridge_token):
            return 401, "application/json", b'{"error":{"message":"unauthorized"}}'
        if not 0 < len(raw_body) <= 8_000_000:
            return 413, "application/json", b'{"error":{"message":"payload_too_large"}}'
        try:
            payload = json.loads(raw_body.decode("utf-8"))
            with self._lock:
                cached_parts = dict(self._raw_parts_by_call_id)
            chat_req = responses_to_openai_chat_request(
                payload,
                raw_parts_by_call_id=cached_parts,
                default_model=str(self.provider_cfg.get("model") or ""),
                thinking_effort=self.thinking_effort,
            )
            chat_resp = self.chat_fn(self.provider_cfg, chat_req, timeout=self.timeout)
            choices = chat_resp.get("choices") or []
            msg = choices[0].get("message", {}) if choices and isinstance(choices[0], dict) else {}
            raw_parts = msg.get("_gemini_raw_parts")
            tool_calls = msg.get("tool_calls") or []
            if isinstance(raw_parts, list) and tool_calls:
                with self._lock:
                    for tc in tool_calls:
                        tc_id = str(tc.get("id") or "")
                        if tc_id:
                            self._raw_parts_by_call_id[tc_id] = list(raw_parts)
            resp_obj = deepseek_bridge.chat_to_responses_object(chat_resp, chat_req["model"])
            with self._lock:
                self.calls.append({
                    "model": chat_req["model"],
                    "tools_count": len(chat_req.get("tools") or []),
                    "usage": resp_obj.get("usage") or {},
                    "output_types": [o.get("type") for o in (resp_obj.get("output") or [])],
                })
        except Problem as exc:
            with self._lock:
                self.errors.append(f"Problem({exc.status}): {str(exc)[:120]}")
            err = json.dumps({"error": {"message": str(exc)}}, ensure_ascii=False).encode("utf-8")
            return (exc.status if 400 <= exc.status < 600 else 502), "application/json", err
        except Exception as exc:
            with self._lock:
                self.errors.append(f"Exc({type(exc).__name__})")
            err = json.dumps({"error": {"message": f"bridge error: {type(exc).__name__}"}}).encode("utf-8")
            return 500, "application/json", err
        if payload.get("stream") or self.force_stream:
            return 200, "text/event-stream; charset=utf-8", deepseek_bridge.responses_to_sse_bytes(resp_obj)
        return 200, "application/json; charset=utf-8", json.dumps(resp_obj, ensure_ascii=False).encode("utf-8")

    def __enter__(self) -> "ProviderResponsesBridge":
        bridge = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            server_version = "VeecoResponsesBridge"

            def log_message(self, *args):
                return

            def _send(self, code: int, body: bytes, mime: str):
                self.send_response(code)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):  # noqa: N802
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    self._send(400, b'{"error":{"message":"invalid_length"}}', "application/json")
                    return
                if not 0 < length <= 8_000_000:
                    self._send(413, b'{"error":{"message":"payload_too_large"}}', "application/json")
                    return
                raw = self.rfile.read(length)
                code, mime, body = bridge.handle_post(self.path, self.headers.get("Authorization", ""), raw)
                self._send(code, body, mime)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.base_url = f"http://127.0.0.1:{self._server.server_port}/v1"
        self._thread = threading.Thread(target=self._server.serve_forever, name="veeco-responses-bridge", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        return False
