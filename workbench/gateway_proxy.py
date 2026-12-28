"""Stdlib HTTP/1.1, SSE, MJPEG, and WebSocket reverse proxy for remote portals.

Forwards validated remote-gateway requests (Cloudflare Tunnel / Tailscale Serve)
to the local primary ``app.py`` listener (127.0.0.1:8765) so remote phones share
the live in-process SSE bus, live activity feed, worker wakeups, task cancel
controls, warm ACP pool, and browser relays instead of running blind in a
separate process.

Security invariants:
- Always overwrites ``X-Veeco-Remote-Gateway: 1`` on upstream requests so the
  primary server strictly downgrades privileges (``local_desktop=False``,
  ``secure=True``), rejecting ``本机桌面`` cookies and hiding local paths.
- Strips hop-by-hop headers and preserves multiple ``Set-Cookie`` headers.
- Uses ``TCP_NODELAY`` and unbuffered ``read1`` loops for SSE/MJPEG so tokens
  and frames flush immediately without buffering.
"""
from __future__ import annotations

import http.client
import json
import select
import socket
import threading
import time
from urllib.parse import urlsplit

_HOP_BY_HOP = frozenset(
    (
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    )
)

_BLOCKED_REMOTE_PREFIXES = (
    "/api/internal/",
    "/api/browser/ext/",
    "/api/desktop/",
    "/api/notch/",
    "/api/peers/pair",
    "/api/peers/remove",
    "/api/peers/update",
    "/api/peers/discover",
)

_BLOCKED_REMOTE_EXACT = frozenset(
    (
        "/api/tab-bridge/snapshot",
        "/api/providers/agents/register",
    )
)


def is_blocked_remote_path(path: str) -> bool:
    clean = str(path or "")
    if clean in _BLOCKED_REMOTE_EXACT:
        return True
    if any(clean.startswith(prefix) for prefix in _BLOCKED_REMOTE_PREFIXES):
        return True
    # Block multi-hop or desktop-only subpaths nested inside `/api/peers/<id>/proxy/<subpath>`
    if clean.startswith("/api/peers/") and "/proxy/" in clean:
        _, sub = clean.split("/proxy/", 1)
        sub_path = "/" + sub.lstrip("/")
        if sub_path.startswith("/api/peers/") or any(sub_path.startswith(p) for p in _BLOCKED_REMOTE_PREFIXES) or sub_path in _BLOCKED_REMOTE_EXACT:
            return True
    return False


def _parse_upstream(upstream_url: str) -> tuple[str, int]:
    parsed = urlsplit(str(upstream_url or "").strip())
    host = parsed.hostname or "127.0.0.1"
    port = int(parsed.port or (443 if parsed.scheme == "https" else 80))
    return host, port


_UPSTREAM_CAP_LOCK = threading.Lock()
_UPSTREAM_CAP_CACHE: dict[tuple[str, int], tuple[float, bool]] = {}


def _upstream_supports_remote_gateway(host: str, port: int) -> bool:
    """Verify upstream /health explicitly advertises remote_gateway downgrade support.

    Prevents proxying remote traffic into an older in-memory app.py process that
    does not honor ``X-Veeco-Remote-Gateway: 1`` privilege downgrade.
    """
    key = (host, int(port))
    now_mono = time.monotonic()
    with _UPSTREAM_CAP_LOCK:
        cached = _UPSTREAM_CAP_CACHE.get(key)
        if cached and cached[0] > now_mono:
            return cached[1]
    supported = False
    conn = http.client.HTTPConnection(host, int(port), timeout=1.5)
    try:
        conn.request("GET", "/health", headers={"Connection": "close"})
        resp = conn.getresponse()
        raw = resp.read(65536)
        if resp.status == 200:
            payload = json.loads(raw.decode("utf-8", "replace"))
            supported = bool(isinstance(payload, dict) and payload.get("remote_gateway") is True)
    except (OSError, ValueError, http.client.HTTPException):
        supported = False
    finally:
        try:
            conn.close()
        except OSError:
            pass
    ttl = 5.0 if supported else 3.0
    with _UPSTREAM_CAP_LOCK:
        _UPSTREAM_CAP_CACHE[key] = (now_mono + ttl, supported)
    return supported


def _set_nodelay(sock: socket.socket | None) -> None:
    if sock is None:
        return
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass


def _is_ws_upgrade(headers) -> bool:
    upg = str(headers.get("Upgrade") or "").strip().lower()
    conn = str(headers.get("Connection") or "").strip().lower()
    return upg == "websocket" and "upgrade" in conn


def _proxy_websocket(handler, host: str, port: int) -> int | None:
    try:
        upstream = socket.create_connection((host, port), timeout=5.0)
    except OSError:
        return None
    _set_nodelay(upstream)
    _set_nodelay(getattr(handler, "connection", None))
    try:
        req_lines = [f"{handler.command} {handler.path} HTTP/1.1"]
        for k, v in handler.headers.items():
            kl = k.lower()
            if kl in ("x-veeco-remote-gateway",):
                continue
            req_lines.append(f"{k}: {v}")
        req_lines.append("X-Veeco-Remote-Gateway: 1")
        req_lines.append("")
        req_lines.append("")
        upstream.sendall("\r\n".join(req_lines).encode("latin-1", "replace"))

        # Read upstream response headers up to \r\n\r\n
        buf = b""
        upstream.settimeout(10.0)
        while b"\r\n\r\n" not in buf and len(buf) < 16384:
            chunk = upstream.recv(4096)
            if not chunk:
                break
            buf += chunk
        if not buf:
            return 502
        client_sock = handler.connection
        client_sock.sendall(buf)
        status_line = buf.split(b"\r\n", 1)[0].decode("latin-1", "replace")
        parts = status_line.split()
        status_code = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 502
        handler.close_connection = True
        if status_code != 101:
            return status_code

        upstream.settimeout(None)
        client_sock.settimeout(None)
        sockets = [client_sock, upstream]
        while True:
            readable, _, errored = select.select(sockets, [], sockets, 60.0)
            if errored:
                break
            if not readable:
                continue
            for src in readable:
                dst = upstream if src is client_sock else client_sock
                try:
                    data = src.recv(16384)
                except OSError:
                    return status_code
                if not data:
                    return status_code
                try:
                    dst.sendall(data)
                except OSError:
                    return status_code
    except OSError:
        return 502
    finally:
        try:
            upstream.close()
        except OSError:
            pass


def _parse_content_length(handler, path: str) -> int | None:
    raw_len = handler.headers.get("Content-Length")
    if raw_len is None or str(raw_len).strip() == "":
        return 0
    try:
        n = int(raw_len)
    except ValueError:
        handler.reply(400, {"error": "无效的 Content-Length"})
        return None
    if n < 0:
        handler.reply(400, {"error": "无效的 Content-Length"})
        return None
    limit = (
        130_000_000 if path == "/api/office/upload"
        else (35_000_000 if path == "/api/artifact/upload" else 350_000)
    )
    if n > limit:
        handler.reply(413, {"error": "请求体超过大小限制"})
        return None
    return n


def proxy_request(
    handler,
    upstream_url: str,
    *,
    method: str,
    extra_response_headers: dict[str, str] | None = None,
) -> int | None:
    """Proxy a validated request to ``upstream_url``.

    Returns the upstream HTTP status code if proxied, or ``None`` if the
    upstream could not be reached before writing any bytes to the client
    (allowing the caller to fall back cleanly).
    """
    host, port = _parse_upstream(upstream_url)
    path = urlsplit(handler.path).path

    if not _upstream_supports_remote_gateway(host, port):
        return None

    if method == "GET" and _is_ws_upgrade(handler.headers):
        return _proxy_websocket(handler, host, port)

    is_stream_path = (
        (path.startswith("/api/task/") and path.endswith("/stream"))
        or (path.startswith("/api/bot/matters/") and path.endswith("/graph-stream"))
        or path.startswith("/api/browser/stream/")
        or path.startswith("/api/live-stage/stream")
    )
    req_timeout = (
        300.0
        if (
            path == "/api/office/upload"
            or path.startswith("/api/office/upload/")
            or path.startswith("/api/artifact/")
            or path.startswith("/api/agent/chat")
            or path.startswith("/api/providers/")
            or path.startswith("/api/mcp/probe")
            or path.startswith("/api/goal/propose")
            or path.startswith("/api/goal/pm-chat")
            or path.startswith("/api/workflow/hub/discover")
        )
        else 45.0
    )

    conn = http.client.HTTPConnection(host, port, timeout=5.0)
    try:
        try:
            conn.connect()
        except OSError:
            return None

        content_len = 0
        if method == "POST":
            parsed_len = _parse_content_length(handler, path)
            if parsed_len is None:
                return 400
            content_len = parsed_len

        fwd_headers: dict[str, str] = {}
        cookies: list[str] = []
        for k, v in handler.headers.items():
            kl = k.lower()
            if kl in _HOP_BY_HOP or kl in ("x-veeco-remote-gateway", "content-length"):
                continue
            if kl == "cookie":
                if str(v or "").strip():
                    cookies.append(str(v).strip())
                continue
            fwd_headers[k] = v
        if cookies:
            fwd_headers["Cookie"] = "; ".join(cookies)
        fwd_headers["X-Veeco-Remote-Gateway"] = "1"
        fwd_headers["Connection"] = "close"
        if method == "POST":
            fwd_headers["Content-Length"] = str(content_len)

        _set_nodelay(conn.sock)
        _set_nodelay(getattr(handler, "connection", None))
        if conn.sock is not None:
            conn.sock.settimeout(None if is_stream_path else req_timeout)
        try:
            if method == "POST" and content_len > 512 * 1024:
                # Stream large POST bodies (e.g. mobile videos) directly in 256KB chunks without RAM buffering.
                conn.putrequest(method, handler.path, skip_accept_encoding=True)
                for k, v in fwd_headers.items():
                    conn.putheader(k, v)
                conn.endheaders()
                remaining = content_len
                while remaining > 0:
                    chunk = handler.rfile.read(min(256 * 1024, remaining))
                    if not chunk:
                        break
                    conn.send(chunk)
                    remaining -= len(chunk)
                handler._body_consumed = True
            else:
                body = b""
                if method == "POST" and content_len > 0:
                    body = handler.rfile.read(content_len)
                    handler._body_consumed = True
                elif method == "POST":
                    handler._body_consumed = True
                conn.request(method, handler.path, body=body if method == "POST" else None, headers=fwd_headers)
            resp = conn.getresponse()
        except OSError:
            if method == "POST":
                handler.reply(502, {"error": "主服务连接中断，请重试"})
                return 502
            return None

        status = int(resp.status)
        ctype = str(resp.getheader("Content-Type") or "").lower()
        content_length_hdr = resp.getheader("Content-Length")
        is_media_resp = (status == 206 or ctype.startswith(("video/", "audio/"))) and method != "HEAD" and status not in (204, 304)
        is_streaming_resp = (
            is_stream_path
            or "text/event-stream" in ctype
            or "multipart/x-mixed-replace" in ctype
            or (content_length_hdr is None and status not in (204, 304) and method != "HEAD")
        )

        # Collect response headers (preserving multi-value Set-Cookie)
        raw_hdrs: list[tuple[str, str]] = []
        seen_lower: set[str] = set()
        for k, v in resp.getheaders():
            kl = k.lower()
            if kl in _HOP_BY_HOP or kl in ("server", "date", "content-length"):
                continue
            raw_hdrs.append((k, v))
            seen_lower.add(kl)
        for k, v in (extra_response_headers or {}).items():
            if k.lower() not in seen_lower:
                raw_hdrs.append((k, v))

        if is_streaming_resp or is_media_resp:
            handler.send_response(status)
            for k, v in raw_hdrs:
                handler.send_header(k, v)
            if is_media_resp and content_length_hdr is not None:
                handler.send_header("Content-Length", str(content_length_hdr))
            if "text/event-stream" in ctype and "x-accel-buffering" not in seen_lower:
                handler.send_header("X-Accel-Buffering", "no")
            handler.send_header("Connection", "close")
            handler.close_connection = True
            handler.end_headers()
            chunk_sz = 65536 if is_media_resp else 4096
            try:
                while True:
                    chunk = resp.read1(chunk_sz)
                    if not chunk:
                        break
                    handler.wfile.write(chunk)
                    handler.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            return status

        payload = b"" if (method == "HEAD" or status in (204, 304)) else resp.read()
        handler.send_response(status)
        for k, v in raw_hdrs:
            handler.send_header(k, v)
        if method == "HEAD":
            if content_length_hdr is not None:
                handler.send_header("Content-Length", str(content_length_hdr))
        elif status not in (204, 304):
            handler.send_header("Content-Length", str(len(payload)))
        handler.end_headers()
        if payload:
            try:
                handler.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
        return status
    finally:
        try:
            conn.close()
        except OSError:
            pass
