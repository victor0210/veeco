"""Stdlib outbound WebSocket tunnel client for Veeco Multi-Tenant HTTPS Relay.

Connects this Mac's Veeco backend to a shared or self-hosted Veeco Relay server
(CN by default for new desktop nodes) over WSS without requiring any third-party
Python packages, inbound router port forwarding, or manual VPN setup.

Security invariants:
- Persistent high-entropy ``node_id`` + ``node_secret`` stored only in local
  ``.runtime/relay-node.json`` (mode 0600, gitignored).
- Every tunneled request forwarded to local ``127.0.0.1:8765`` forcibly injects
  ``X-Veeco-Remote-Gateway: 1`` and ``X-Veeco-Remote-Relay: 1`` so ``app.py``
  enforces mobile privilege downgrade.
- Live browser/screen streaming paths and desktop-only paths are rejected at the
  client side as well (defense in depth alongside relay server rules).
- Request and response bodies stream in 64 KB binary frames so large photos
  (up to 25 MB) and videos (up to 120 MB) transfer with low memory usage.
"""
from __future__ import annotations

import base64
from collections import deque
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import re
import secrets
import socket
import ssl
import struct
import tempfile
import threading
import time
from urllib.parse import urlsplit

from .gateway_proxy import is_blocked_remote_path

RELAY_REGIONS = {"CN": "https://veeco-test.oneday.xin", "US": "https://m.veeco.dev"}
DEFAULT_RELAY_BASE_URL = RELAY_REGIONS["CN"]


def relay_region(url: str) -> str:
    """Match the whole host, including when passed a registered node URL."""
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    return next((k for k, origin in RELAY_REGIONS.items() if urlsplit(origin).hostname == host), "")

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_OP_CONT = 0x0
_OP_TEXT = 0x1
_OP_BIN = 0x2
_OP_CLOSE = 0x8
_OP_PING = 0x9
_OP_PONG = 0xA

_BIN_KIND_REQ_BODY = 0x01
_BIN_KIND_RES_BODY = 0x02
_BIN_KIND_LIVE_FRAME = 0x03
_BIN_HEADER_LEN = 17
_MAX_CHUNK_BYTES = 256 * 1024
_MAX_WS_FRAME_BYTES = 2 * 1024 * 1024

_NODE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{16,64}$")

_BLOCKED_RELAY_PREFIXES = (
    "/api/browser/stream/",
    "/api/browser/ws/",
    "/api/browser/frame/",
    "/api/remote-screen/",
    "/api/peers/pair",
    "/api/peers/remove",
    "/api/peers/update",
    "/api/peers/discover",
)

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
        "host",
        "x-veeco-remote-gateway",
        "x-veeco-remote-relay",
    )
)

_STRIP_RESP_HEADERS = frozenset(
    (
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "server",
        "date",
    )
)


def is_blocked_relay_path(path: str) -> bool:
    clean = str(path or "/")
    if is_blocked_remote_path(clean):
        return True
    if any(clean.startswith(prefix) for prefix in _BLOCKED_RELAY_PREFIXES):
        return True
    if clean.startswith("/api/peers/") and "/proxy/" in clean:
        _, sub = clean.split("/proxy/", 1)
        sub_path = "/" + sub.lstrip("/")
        if sub_path.startswith("/api/peers/") or any(sub_path.startswith(p) for p in _BLOCKED_RELAY_PREFIXES):
            return True
    if clean == "/health" or clean.startswith("/api/"):
        return False
    return True


def normalize_relay_base_url(raw: str) -> str:
    val = str(raw or "").strip().rstrip("/")
    if not val:
        return ""
    parsed = urlsplit(val)
    if parsed.scheme not in ("https", "http") or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")


def is_default_relay_url(raw: str) -> bool:
    clean = normalize_relay_base_url(raw)
    return (not clean) or clean == DEFAULT_RELAY_BASE_URL


def _mask_bytes(data: bytes, mask: bytes) -> bytes:
    n = len(data)
    if n == 0:
        return b""
    pad = (-n) & 3
    padded = data + (b"\x00" * pad) if pad else data
    mask_full = mask * (len(padded) // 4)
    xored = int.from_bytes(padded, "big") ^ int.from_bytes(mask_full, "big")
    out = xored.to_bytes(len(padded), "big")
    return out[:n] if pad else out


def _encode_client_frame(opcode: int, payload: bytes, fin: bool = True) -> bytes:
    mask = os.urandom(4)
    n = len(payload)
    b0 = (0x80 if fin else 0x00) | (opcode & 0x0F)
    if n < 126:
        header = struct.pack("!BB", b0, 0x80 | n)
    elif n < 65536:
        header = struct.pack("!BBH", b0, 0x80 | 126, n)
    else:
        header = struct.pack("!BBQ", b0, 0x80 | 127, n)
    return header + mask + _mask_bytes(payload, mask)


class _LatestFrameSlot:
    """1-slot Latest-Frame-Wins mailbox for real-time live-stage streaming.

    A reader thread drains the local loopback stream immediately into `put()`,
    overwriting any unsent stale frame so uplink congestion never builds a
    multi-second FIFO backlog.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._frame: bytes | None = None
        self._closed = False
        self.dropped = 0

    def put(self, frame: bytes) -> None:
        with self._cond:
            if self._frame is not None:
                self.dropped += 1
            self._frame = frame
            self._cond.notify()

    def get(self, timeout: float = 0.5) -> bytes | None:
        with self._cond:
            if self._frame is None and not self._closed:
                self._cond.wait(timeout=timeout)
            frame = self._frame
            self._frame = None
            return frame

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closed


class _H264FrameMailbox:
    """GOP-aware mailbox for `0x03` Live Stage frames.

    - For JPEG frames: identical 1-slot Latest-Frame-Wins behavior.
    - For V264 H.264 frames: keeps ordered P-frames within a GOP up to
      `max_frames`, resets cleanly to any incoming IDR keyframe, and on
      overflow drops orphan P-frames and triggers `on_overflow()` to request
      an immediate fresh keyframe instead of corrupting the decoder.
    """

    def __init__(self, max_frames: int = 18, on_overflow=None) -> None:
        self._cond = threading.Condition()
        self._q: deque[bytes] = deque()
        self._max_frames = max(4, int(max_frames))
        self._on_overflow = on_overflow
        self._need_keyframe = False
        self._closed = False
        self.dropped = 0

    def put(self, framed_pkt: bytes) -> None:
        trigger_overflow = False
        is_v264 = len(framed_pkt) >= 12 and framed_pkt[4:8] == b"V264"
        with self._cond:
            if self._closed:
                return
            if not is_v264:
                if self._q:
                    self.dropped += len(self._q)
                    self._q.clear()
                self._need_keyframe = False
                self._q.append(framed_pkt)
                self._cond.notify()
                return

            is_key = bool(framed_pkt[8] & 0x01)
            if is_key:
                if self._q:
                    self.dropped += len(self._q)
                    self._q.clear()
                self._need_keyframe = False
                self._q.append(framed_pkt)
                self._cond.notify()
                return

            if self._need_keyframe:
                self.dropped += 1
                return

            if len(self._q) >= self._max_frames:
                self.dropped += len(self._q) + 1
                self._q.clear()
                self._need_keyframe = True
                trigger_overflow = True
            else:
                self._q.append(framed_pkt)
                self._cond.notify()
        if trigger_overflow and callable(self._on_overflow):
            try:
                self._on_overflow()
            except Exception:
                pass

    def get(self, timeout: float = 0.5) -> bytes | None:
        with self._cond:
            if not self._q and not self._closed:
                self._cond.wait(timeout=timeout)
            if not self._q:
                return None
            return self._q.popleft()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closed


def _extract_live_stage_sid(req_path: str) -> str:
    parsed = urlsplit(req_path)
    p = parsed.path or ""
    if p.startswith("/api/live-stage/stream/"):
        return p.removeprefix("/api/live-stage/stream/").strip("/")
    for pair in (parsed.query or "").split("&"):
        if pair.startswith("session_id="):
            return pair.removeprefix("session_id=").strip()
    return ""


def _request_local_keyframe(sid: str) -> None:
    if not sid:
        return
    try:
        from . import remote_screen
        remote_screen.MANAGER.request_keyframe(sid)
    except Exception:
        pass


def _report_local_delivery(sid: str, send_ms: float, *, overflow: bool = False) -> None:
    if not sid:
        return
    try:
        from . import remote_screen
        remote_screen.MANAGER.report_stream_delivery(sid, send_ms, overflow=overflow)
    except Exception:
        pass


def _pack_res_binary(req_id: str, chunk: bytes, kind: int = _BIN_KIND_RES_BODY) -> bytes:
    return bytes((kind,)) + req_id.encode("ascii")[:16] + chunk


class _StdlibWSClient:
    """Minimal RFC 6455 client over Python stdlib socket/ssl."""

    def __init__(self, ws_url: str, *, timeout: float = 15.0, ssl_context: ssl.SSLContext | None = None):
        parsed = urlsplit(ws_url)
        if parsed.scheme not in ("ws", "wss") or not parsed.hostname:
            raise ValueError(f"无效 WebSocket 地址: {ws_url}")
        self.scheme = parsed.scheme
        self.host = parsed.hostname
        self.port = int(parsed.port or (443 if parsed.scheme == "wss" else 80))
        self.path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        self.timeout = float(timeout)
        self.ssl_context = ssl_context
        self.sock: socket.socket | None = None
        self._buf = bytearray()
        self._buf_pos = 0
        self._send_lock = threading.Lock()
        self._send_cond = threading.Condition(self._send_lock)
        self._ctrl_waiters = 0
        self.closed = False
        self.last_rx_ts = time.monotonic()

    def connect(self) -> None:
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        try:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        if self.scheme == "wss":
            ctx = self.ssl_context or ssl.create_default_context()
            sock = ctx.wrap_socket(raw, server_hostname=self.host)
        else:
            sock = raw
        sock.settimeout(self.timeout)
        self.sock = sock

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_hdr = self.host if self.port in (80, 443) else f"{self.host}:{self.port}"
        req = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {host_hdr}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "User-Agent: Veeco-Desktop-RelayClient/1.0\r\n"
            "\r\n"
        )
        sock.sendall(req.encode("ascii"))

        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("中继握手提前关闭")
            resp += chunk
            if len(resp) > 16384:
                raise ConnectionError("中继握手响应头过长")

        head, rest = resp.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1", "replace").split("\r\n")
        status_line = lines[0] if lines else ""
        if " 101 " not in status_line:
            raise ConnectionError(f"中继握手失败: {status_line[:80]}")

        hdrs: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                hdrs[k.strip().lower()] = v.strip()
        expected = base64.b64encode(
            hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        if hdrs.get("sec-websocket-accept") != expected:
            raise ConnectionError("中继握手 Accept 校验失败")

        if rest:
            self._buf.extend(rest)
            self._buf_pos = 0
        self.last_rx_ts = time.monotonic()
        sock.settimeout(20.0)

    def _read_exact(self, n: int) -> bytes:
        assert self.sock is not None
        while (len(self._buf) - self._buf_pos) < n:
            if self._buf_pos > 0:
                if self._buf_pos == len(self._buf):
                    self._buf.clear()
                    self._buf_pos = 0
                elif self._buf_pos >= 262144:
                    del self._buf[: self._buf_pos]
                    self._buf_pos = 0
            need = n - (len(self._buf) - self._buf_pos)
            chunk = self.sock.recv(max(65536, min(262144, need)))
            if not chunk:
                raise EOFError("WebSocket 连接已关闭")
            self.last_rx_ts = time.monotonic()
            self._buf.extend(chunk)
        start = self._buf_pos
        end = start + n
        out = bytes(self._buf[start:end])
        self._buf_pos = end
        if self._buf_pos == len(self._buf):
            self._buf.clear()
            self._buf_pos = 0
        elif self._buf_pos >= 262144:
            del self._buf[: self._buf_pos]
            self._buf_pos = 0
        return out

    def recv_message(self) -> tuple[int, bytes] | None:
        """Read next complete text/binary message; handles ping/pong/close automatically."""
        frag_op: int | None = None
        frag_parts: list[bytes] = []
        frag_len = 0

        while not self.closed:
            b0, b1 = self._read_exact(2)
            fin = bool(b0 & 0x80)
            op = b0 & 0x0F
            masked = bool(b1 & 0x80)
            plen = b1 & 0x7F
            if plen == 126:
                (plen,) = struct.unpack("!H", self._read_exact(2))
            elif plen == 127:
                (plen,) = struct.unpack("!Q", self._read_exact(8))
            if plen > _MAX_WS_FRAME_BYTES:
                raise ValueError("WebSocket 帧超出大小限制")
            mask_key = self._read_exact(4) if masked else b""
            payload = self._read_exact(plen) if plen else b""
            if masked and payload:
                payload = _mask_bytes(payload, mask_key)

            if op == _OP_PING:
                self.send_pong(payload)
                continue
            if op == _OP_PONG:
                continue
            if op == _OP_CLOSE:
                self.close()
                return None

            if op == _OP_CONT:
                if frag_op is None:
                    raise ValueError("意外的续传帧")
                frag_len += len(payload)
                if frag_len > _MAX_WS_FRAME_BYTES:
                    raise ValueError("分片消息过大")
                frag_parts.append(payload)
                if fin:
                    return frag_op, b"".join(frag_parts)
                continue

            if not fin:
                frag_op = op
                frag_parts = [payload]
                frag_len = len(payload)
            else:
                return op, payload
        return None

    def send_text(self, text: str) -> None:
        self._send_frame(_OP_TEXT, text.encode("utf-8"))

    def send_json(self, obj: dict) -> None:
        self.send_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))

    def send_binary(self, data: bytes, *, droppable_media: bool = False) -> None:
        self._send_frame(_OP_BIN, data, droppable_media=droppable_media)

    def send_ping(self, payload: bytes = b"") -> None:
        self._send_frame(_OP_PING, payload)

    def send_pong(self, payload: bytes = b"") -> None:
        self._send_frame(_OP_PONG, payload)

    def _send_frame(self, opcode: int, payload: bytes, *, droppable_media: bool = False) -> None:
        sock = self.sock
        if self.closed or sock is None:
            return
        frame = _encode_client_frame(opcode, payload, fin=True)
        if not droppable_media:
            with self._send_cond:
                self._ctrl_waiters += 1
                try:
                    if not self.closed and self.sock is not None:
                        self.sock.sendall(frame)
                finally:
                    self._ctrl_waiters -= 1
                    if self._ctrl_waiters == 0:
                        self._send_cond.notify_all()
        else:
            with self._send_cond:
                while self._ctrl_waiters > 0 and not self.closed:
                    self._send_cond.wait(timeout=0.05)
                if not self.closed and self.sock is not None:
                    self.sock.sendall(frame)

    def interrupt(self) -> None:
        # Keep the descriptor alive until the reader leaves recv(). On macOS,
        # closing it from another thread can leave TLS blocked for the full timeout.
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        sock = self.sock
        self.sock = None
        if sock is not None:
            try:
                with self._send_lock:
                    sock.sendall(_encode_client_frame(_OP_CLOSE, struct.pack("!H", 1000)))
            except OSError:
                pass
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass


def _config_path(root: Path) -> Path:
    return Path(root) / "relay-node.json"


_CONFIG_LOCK = threading.Lock()


def load_or_create_node_config(root: Path) -> dict:
    """The startup tunnel and first snapshot must share the same node identity."""
    with _CONFIG_LOCK:
        return _load_node_config_locked(root)


def _load_node_config_locked(root: Path) -> dict:
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = _config_path(root)
    cfg: dict = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg = raw
        except (OSError, ValueError):
            cfg = {}

    changed = False
    node_id = str(cfg.get("node_id") or "").strip()
    legacy_node = bool(_NODE_ID_RE.fullmatch(node_id)) and "region" not in cfg
    if not _NODE_ID_RE.match(node_id):
        node_id = "v" + secrets.token_hex(12)
        cfg["node_id"] = node_id
        changed = True

    node_secret = str(cfg.get("node_secret") or "").strip()
    if len(node_secret) < 24:
        node_secret = secrets.token_hex(24)
        cfg["node_secret"] = node_secret
        changed = True

    if "enabled" not in cfg:
        cfg["enabled"] = True
        changed = True

    # Old installations with a blank origin already handed US node URLs to phones.
    # Pin them on upgrade. A new installation or explicit reset defaults to CN.
    stored_url = normalize_relay_base_url(str(cfg.get("relay_base_url") or ""))
    if not stored_url and legacy_node:
        stored_url = RELAY_REGIONS["US"]
    stored_region = relay_region(stored_url or DEFAULT_RELAY_BASE_URL)
    if cfg.get("region") != stored_region or cfg.get("relay_base_url") != stored_url:
        cfg.update(region=stored_region, relay_base_url=stored_url)
        changed = True

    if changed:
        _write_node_config(path, cfg)

    env_url = normalize_relay_base_url(os.getenv("APLIOT_RELAY_URL", ""))
    effective_url = env_url or stored_url or DEFAULT_RELAY_BASE_URL
    region = relay_region(effective_url)
    if region:
        effective_url = RELAY_REGIONS[region]
    custom_url = "" if region else effective_url
    effective_enabled = bool(cfg.get("enabled", True)) and os.getenv("APLIOT_DISABLE_RELAY", "").strip() != "1"
    return {
        "enabled": effective_enabled,
        "stored_enabled": bool(cfg.get("enabled", True)),
        "relay_base_url": effective_url,
        "custom_relay_url": custom_url,
        "stored_relay_url": stored_url,
        "stored_custom_relay_url": "" if stored_region else stored_url,
        "region": region,
        "managed": bool(env_url),
        "is_custom_relay": bool(custom_url),
        "node_id": node_id,
        "node_secret": node_secret,
    }


def _write_node_config(path: Path, cfg: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


class _InflightRequest:
    def __init__(self, req_id: str, method: str, path: str, headers: list, content_length: int | None):
        self.req_id = req_id
        self.method = method
        self.path = path
        self.headers = headers
        self.content_length = content_length
        self.body_queue: queue.Queue = queue.Queue(maxsize=64)
        self.aborted = threading.Event()


class RelayTunnelClient:
    """Maintains an outbound WSS tunnel to the Veeco Relay and forwards requests to local app.py."""

    def __init__(
        self,
        data_root: Path,
        *,
        local_host: str = "127.0.0.1",
        local_port: int = 8765,
        ssl_context: ssl.SSLContext | None = None,
    ):
        self.data_root = Path(data_root)
        self.local_host = local_host
        self.local_port = int(local_port)
        self.ssl_context = ssl_context
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._ws: _StdlibWSClient | None = None
        self._inflight: dict[str, _InflightRequest] = {}
        self._status = {
            "enabled": False,
            "connected": False,
            "relay_base_url": DEFAULT_RELAY_BASE_URL,
            "custom_relay_url": "",
            "is_custom_relay": False,
            "node_id": "",
            "public_url": "",
            "last_error": "",
            "connected_at": 0,
        }
        self._refresh_config_snapshot()

    def _refresh_config_snapshot(self) -> dict:
        cfg = load_or_create_node_config(self.data_root)
        with self._lock:
            if (cfg["relay_base_url"], cfg["enabled"]) != (self._status["relay_base_url"], self._status["enabled"]):
                self._status.update(connected=False, connected_at=0, last_error="")
            self._status["managed"] = cfg["managed"]
            self._status["enabled"] = bool(cfg["enabled"])
            self._status["relay_base_url"] = cfg["relay_base_url"]
            self._status["custom_relay_url"] = cfg["custom_relay_url"]
            self._status["is_custom_relay"] = bool(cfg["is_custom_relay"])
            self._status["node_id"] = cfg["node_id"]
            if cfg["enabled"] and cfg["relay_base_url"] and cfg["node_id"]:
                self._status["public_url"] = f"{cfg['relay_base_url']}/t/{cfg['node_id']}"
            else:
                self._status["public_url"] = ""
        return cfg

    def status_snapshot(self) -> dict:
        with self._lock:
            return dict(self._status)

    def notify_config_changed(self) -> None:
        self._refresh_config_snapshot()
        with self._lock:
            self._wake.set()
            ws = self._ws
        if ws is not None:
            ws.interrupt()

    def run_forever(self, stop: threading.Event) -> None:
        backoff = 1.0
        while not stop.is_set():
            self._wake.clear()
            cfg = self._refresh_config_snapshot()
            if not cfg["enabled"]:
                with self._lock:
                    self._status["connected"] = False
                    self._status["last_error"] = ""
                self._wait_or_wake(stop, 15.0)
                backoff = 1.0
                continue

            ws_url = self._build_ws_url(cfg["relay_base_url"])
            ws: _StdlibWSClient | None = None
            connected_ok = False
            try:
                ws = _StdlibWSClient(ws_url, timeout=15.0, ssl_context=self.ssl_context)
                ws.connect()
                with self._lock:
                    if self._wake.is_set():
                        continue
                    self._ws = ws

                hostname = socket.gethostname().removesuffix(".local")[:64]
                ws.send_json(
                    {
                        "type": "register",
                        "node_id": cfg["node_id"],
                        "node_secret": cfg["node_secret"],
                        "hostname": hostname,
                        "version": 2,
                        "capabilities": {"live_stage": True, "binary_live_frame": True},
                    }
                )

                reg_msg = ws.recv_message()
                if not reg_msg or reg_msg[0] != _OP_TEXT:
                    raise ConnectionError("中继未返回注册确认")
                reg = json.loads(reg_msg[1].decode("utf-8", "replace"))
                if reg.get("type") != "registered":
                    raise ConnectionError(str(reg.get("error") or "中继注册被拒绝"))

                public_url = str(reg.get("public_url") or f"{cfg['relay_base_url']}/t/{cfg['node_id']}").rstrip("/")
                peer_version = int(reg.get("version") or 1)
                peer_caps = reg.get("capabilities") if isinstance(reg.get("capabilities"), dict) else {}
                connected_ok = True
                backoff = 1.0
                with self._lock:
                    if self._wake.is_set() or cfg["relay_base_url"] != self._status["relay_base_url"]:
                        continue
                    self._peer_version = peer_version
                    self._status["connected"] = True
                    self._status["public_url"] = public_url
                    self._status["relay_version"] = peer_version
                    self._status["capabilities"] = peer_caps
                    self._status["last_error"] = ""
                    self._status["connected_at"] = int(time.time())

                self._serve_ws(ws, stop)
            except Exception as exc:
                err_text = str(exc) or type(exc).__name__
                with self._lock:
                    self._status["connected"] = False
                    if not self._wake.is_set():
                        self._status["last_error"] = err_text[:180]
            finally:
                with self._lock:
                    self._ws = None
                    self._status["connected"] = False
                    inflight_list = list(self._inflight.values())
                    self._inflight.clear()
                for req in inflight_list:
                    req.aborted.set()
                    try:
                        req.body_queue.put_nowait(None)
                    except queue.Full:
                        pass
                if ws is not None:
                    ws.close()

            if stop.is_set():
                break
            wait_s = 1.0 if (connected_ok or self._wake.is_set()) else backoff
            self._wait_or_wake(stop, wait_s)
            if not connected_ok and not self._wake.is_set():
                backoff = min(30.0, backoff * 2.0)

    def _wait_or_wake(self, stop: threading.Event, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while not stop.is_set() and not self._wake.is_set():
            rem = deadline - time.monotonic()
            if rem <= 0:
                break
            time.sleep(min(0.25, rem))

    @staticmethod
    def _build_ws_url(base_url: str) -> str:
        parsed = urlsplit(base_url)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        prefix = parsed.path.rstrip("/")
        return f"{ws_scheme}://{parsed.netloc}{prefix}/_relay/connect"

    def _serve_ws(self, ws: _StdlibWSClient, stop: threading.Event) -> None:
        while not stop.is_set() and not ws.closed and not self._wake.is_set():
            try:
                item = ws.recv_message()
            except socket.timeout:
                if (time.monotonic() - ws.last_rx_ts) > 55.0:
                    raise TimeoutError("中继心跳超时，正在重连")
                ws.send_ping(b"hb")
                continue
            if item is None:
                break
            op, payload = item
            if op == _OP_TEXT:
                self._on_control(ws, payload)
            elif op == _OP_BIN:
                self._on_binary(payload)

    def _on_control(self, ws: _StdlibWSClient, payload: bytes) -> None:
        try:
            msg = json.loads(payload.decode("utf-8", "replace"))
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        mtype = str(msg.get("type") or "")
        if mtype == "ping":
            ws.send_json({"type": "pong", "ts": int(time.time() * 1000)})
            return
        if mtype == "pong":
            return

        req_id = str(msg.get("id") or "")
        if not req_id:
            return

        if mtype == "req_start":
            method = str(msg.get("method") or "GET").upper()
            req_path = str(msg.get("path") or "/")
            headers = msg.get("headers") if isinstance(msg.get("headers"), list) else []
            raw_cl = msg.get("content_length")
            content_length = int(raw_cl) if isinstance(raw_cl, (int, float)) and raw_cl >= 0 else None
            req = _InflightRequest(req_id, method, req_path, headers, content_length)
            with self._lock:
                self._inflight[req_id] = req
            threading.Thread(
                target=self._handle_request,
                args=(ws, req),
                name=f"veeco-relay-req-{req_id[:6]}",
                daemon=True,
            ).start()
            return

        with self._lock:
            req = self._inflight.get(req_id)
        if req is None:
            return

        if mtype == "req_end":
            req.body_queue.put(None)
        elif mtype == "req_abort":
            req.aborted.set()
            try:
                req.body_queue.put_nowait(None)
            except queue.Full:
                pass

    def _on_binary(self, payload: bytes) -> None:
        if len(payload) < _BIN_HEADER_LEN or payload[0] != _BIN_KIND_REQ_BODY:
            return
        req_id = payload[1:_BIN_HEADER_LEN].decode("ascii", "replace")
        with self._lock:
            req = self._inflight.get(req_id)
        if req is None or req.aborted.is_set():
            return
        chunk = payload[_BIN_HEADER_LEN:]
        if chunk:
            req.body_queue.put(chunk)

    def _handle_request(self, ws: _StdlibWSClient, req: _InflightRequest) -> None:
        conn: http.client.HTTPConnection | None = None
        spool = None
        try:
            pathname = urlsplit(req.path).path or "/"
            if is_blocked_relay_path(pathname):
                self._send_json_response(
                    ws,
                    req.req_id,
                    403,
                    {"error": "该实时推流或桌面专享接口已在中继模式禁用"},
                )
                return

            is_live_stream = pathname.startswith("/api/live-stage/stream")
            is_stream_path = (
                is_live_stream
                or (pathname.startswith("/api/task/") and pathname.endswith("/stream"))
                or (pathname.startswith("/api/bot/matters/") and pathname.endswith("/graph-stream"))
            )
            req_timeout = (
                300.0
                if (
                    pathname == "/api/office/upload"
                    or pathname.startswith("/api/office/upload/")
                    or pathname.startswith("/api/artifact/")
                    or pathname.startswith("/api/agent/chat")
                    or pathname.startswith("/api/providers/")
                    or pathname.startswith("/api/mcp/probe")
                    or pathname.startswith("/api/goal/propose")
                    or pathname.startswith("/api/goal/pm-chat")
                )
                else 60.0
            )

            fwd_headers: list[tuple[str, str]] = []
            cookies: list[str] = []
            for pair in req.headers:
                if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                    continue
                k = str(pair[0] or "").strip()
                v = str(pair[1] or "")
                kl = k.lower()
                if not k or kl in _HOP_BY_HOP or kl == "content-length":
                    continue
                if kl == "cookie":
                    if v.strip():
                        cookies.append(v.strip())
                    continue
                fwd_headers.append((k, v))
            if cookies:
                fwd_headers.append(("Cookie", "; ".join(cookies)))
            fwd_headers.append(("Host", f"{self.local_host}:{self.local_port}"))
            fwd_headers.append(("X-Veeco-Remote-Gateway", "1"))
            fwd_headers.append(("X-Veeco-Remote-Relay", "1"))
            fwd_headers.append(("Connection", "close"))

            body_len = req.content_length
            if body_len is None and req.method in ("POST", "PUT", "PATCH"):
                spool = tempfile.SpooledTemporaryFile(max_size=1024 * 1024)
                total = 0
                while not req.aborted.is_set():
                    try:
                        chunk = req.body_queue.get(timeout=30.0)
                    except queue.Empty:
                        raise TimeoutError("等待上传数据超时")
                    if chunk is None:
                        break
                    spool.write(chunk)
                    total += len(chunk)
                if req.aborted.is_set():
                    return
                spool.seek(0)
                body_len = total

            conn = http.client.HTTPConnection(self.local_host, self.local_port, timeout=10.0)
            conn.connect()
            try:
                if conn.sock is not None:
                    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    conn.sock.settimeout(None if is_stream_path else req_timeout)
            except OSError:
                pass

            conn.putrequest(req.method, req.path, skip_host=True, skip_accept_encoding=True)
            for k, v in fwd_headers:
                conn.putheader(k, v)
            if body_len is not None and (body_len > 0 or req.method in ("POST", "PUT", "PATCH")):
                conn.putheader("Content-Length", str(int(body_len)))
            conn.endheaders()

            if spool is not None:
                while not req.aborted.is_set():
                    piece = spool.read(_MAX_CHUNK_BYTES)
                    if not piece:
                        break
                    conn.send(piece)
            elif body_len is not None and body_len > 0:
                sent = 0
                while sent < body_len and not req.aborted.is_set():
                    try:
                        chunk = req.body_queue.get(timeout=45.0)
                    except queue.Empty:
                        raise TimeoutError("上传请求体传输超时")
                    if chunk is None:
                        break
                    conn.send(chunk)
                    sent += len(chunk)
            else:
                # Drain any empty sentinel without blocking forever
                pass

            if req.aborted.is_set():
                return

            resp = conn.getresponse()
            status = int(resp.status)
            ctype = str(resp.getheader("Content-Type") or "").lower()
            is_sse = is_stream_path or "text/event-stream" in ctype

            resp_headers: list[list[str]] = []
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in _STRIP_RESP_HEADERS:
                    continue
                if is_sse and kl == "content-length":
                    continue
                resp_headers.append([k, v])

            ws.send_json(
                {
                    "type": "res_start",
                    "id": req.req_id,
                    "status": status,
                    "headers": resp_headers,
                }
            )

            if req.method != "HEAD" and status not in (204, 304):
                with self._lock:
                    pv = int(getattr(self, "_peer_version", 1) or 1)
                if is_live_stream and pv >= 2 and "application/octet-stream" in ctype:
                    # Send complete self-contained [4-byte BE len + frame bytes] per 0x03 WS message
                    # using a 1-slot Latest-Frame-Wins mailbox so uplink stalls drop stale frames
                    # instead of building a multi-second FIFO backlog.
                    import struct as _struct
                    if conn is not None and conn.sock is not None:
                        try:
                            conn.sock.settimeout(None)
                        except OSError:
                            pass
                    live_sid = _extract_live_stage_sid(req.path)

                    def _on_live_overflow() -> None:
                        _report_local_delivery(live_sid, 500.0, overflow=True)
                        _request_local_keyframe(live_sid)

                    slot = _H264FrameMailbox(
                        max_frames=8,
                        on_overflow=_on_live_overflow,
                    )

                    def _drain_live_frames() -> None:
                        try:
                            while not req.aborted.is_set() and not ws.closed:
                                hdr = resp.read(4)
                                if len(hdr) < 4:
                                    break
                                flen = _struct.unpack(">I", hdr)[0]
                                if flen <= 0 or flen > 8 * 1024 * 1024:
                                    break
                                payload = resp.read(flen)
                                if len(payload) < flen:
                                    break
                                slot.put(hdr + payload)
                        except Exception:
                            pass
                        finally:
                            slot.close()

                    reader = threading.Thread(
                        target=_drain_live_frames,
                        name=f"veeco-relay-live-{req.req_id[:8]}",
                        daemon=True,
                    )
                    reader.start()
                    try:
                        while not req.aborted.is_set() and not ws.closed:
                            frame = slot.get(timeout=0.5)
                            if frame is None:
                                if slot.closed:
                                    break
                                continue
                            t_send = time.monotonic()
                            ws.send_binary(
                                _pack_res_binary(req.req_id, frame, kind=_BIN_KIND_LIVE_FRAME),
                                droppable_media=True,
                            )
                            _report_local_delivery(live_sid, (time.monotonic() - t_send) * 1000.0, overflow=False)
                    finally:
                        slot.close()
                        try:
                            if conn is not None and conn.sock is not None:
                                conn.sock.shutdown(socket.SHUT_RD)
                        except OSError:
                            pass
                        reader.join(timeout=0.5)
                else:
                    read_sz = 65536 if is_live_stream else (4096 if is_sse else _MAX_CHUNK_BYTES)
                    if is_live_stream and conn is not None and conn.sock is not None:
                        try:
                            conn.sock.settimeout(None)
                        except OSError:
                            pass
                    while not req.aborted.is_set() and not ws.closed:
                        chunk = resp.read1(read_sz)
                        if not chunk:
                            break
                        ws.send_binary(_pack_res_binary(req.req_id, chunk, kind=_BIN_KIND_RES_BODY))

            if not req.aborted.is_set() and not ws.closed:
                ws.send_json({"type": "res_end", "id": req.req_id})
        except Exception as exc:
            if not req.aborted.is_set() and not ws.closed:
                ws.send_json(
                    {
                        "type": "res_abort",
                        "id": req.req_id,
                        "status": 502,
                        "reason": f"本机 Veeco 服务暂不可用：{exc}",
                    }
                )
        finally:
            if spool is not None:
                try:
                    spool.close()
                except OSError:
                    pass
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
            with self._lock:
                self._inflight.pop(req.req_id, None)

    @staticmethod
    def _send_json_response(ws: _StdlibWSClient, req_id: str, status: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        ws.send_json(
            {
                "type": "res_start",
                "id": req_id,
                "status": status,
                "headers": [
                    ["Content-Type", "application/json; charset=utf-8"],
                    ["Content-Length", str(len(raw))],
                ],
            }
        )
        ws.send_binary(_pack_res_binary(req_id, raw))
        ws.send_json({"type": "res_end", "id": req_id})


_ACTIVE_CLIENT_LOCK = threading.Lock()
_ACTIVE_CLIENT: RelayTunnelClient | None = None


def get_relay_tunnel_status(root: Path | None = None) -> dict:
    with _ACTIVE_CLIENT_LOCK:
        client = _ACTIVE_CLIENT
    if client is not None:
        return client.status_snapshot()
    if root is not None:
        cfg = load_or_create_node_config(root)
        pub = f"{cfg['relay_base_url']}/t/{cfg['node_id']}" if (cfg["enabled"] and cfg["relay_base_url"]) else ""
        return {
            "enabled": bool(cfg["enabled"]),
            "managed": cfg["managed"],
            "connected": False,
            "relay_base_url": cfg["relay_base_url"],
            "custom_relay_url": cfg["custom_relay_url"],
            "is_custom_relay": bool(cfg["is_custom_relay"]),
            "node_id": cfg["node_id"],
            "public_url": pub,
            "last_error": "",
            "connected_at": 0,
        }
    return {
        "enabled": False,
        "connected": False,
        "relay_base_url": DEFAULT_RELAY_BASE_URL,
        "custom_relay_url": "",
        "is_custom_relay": False,
        "node_id": "",
        "public_url": "",
        "last_error": "",
        "connected_at": 0,
    }


def format_relay_ui_status(status: dict) -> dict:
    """Show an official region or a user-supplied origin, never an internal URL."""
    region = relay_region(status.get("relay_base_url") or status.get("public_url") or "")
    is_custom = not region and bool(status.get("is_custom_relay"))
    custom_url = str(status.get("custom_relay_url") or "").strip() if is_custom else ""
    return {
        "enabled": bool(status.get("enabled")),
        "connected": bool(status.get("connected")),
        "region": region,
        "regions": list(RELAY_REGIONS),
        "managed": bool(status.get("managed")),
        "is_custom_relay": is_custom,
        "custom_relay_url": custom_url,
        "relay_base_url": custom_url,
        "public_url": str(status.get("public_url") or "") if is_custom else "",
        "last_error": "中继连接失败" if status.get("last_error") else "",
        "connected_at": int(status.get("connected_at") or 0),
    }


def update_relay_tunnel_config(
    root: Path,
    *,
    enabled: bool | None = None,
    relay_base_url: str | None = None,
    region: str | None = None,
) -> dict:
    with _CONFIG_LOCK:
        _update_config_locked(root, enabled, relay_base_url, region)
    with _ACTIVE_CLIENT_LOCK:
        client = _ACTIVE_CLIENT
    if client is not None:
        client.notify_config_changed()
    return get_relay_tunnel_status(root)


def _update_config_locked(
    root: Path, enabled: bool | None, relay_base_url: str | None, region: str | None
) -> None:
    cfg = _load_node_config_locked(root)
    next_enabled = cfg["stored_enabled"] if enabled is None else bool(enabled)
    next_url = cfg["stored_relay_url"]
    if region is not None:
        code = region.strip().upper()
        if code not in RELAY_REGIONS or relay_base_url is not None:
            raise ValueError("请选择一个有效的中继区域")
        relay_base_url = RELAY_REGIONS[code]
    if cfg["managed"] and relay_base_url is not None:
        raise ValueError("中继地址由环境变量管理")
    if relay_base_url is not None:
        raw_text = str(relay_base_url).strip()
        if not raw_text:
            next_url = ""
        else:
            clean = normalize_relay_base_url(raw_text)
            if not clean:
                raise ValueError("请输入有效的 https:// 中继服务地址，或留空使用默认云中继")
            builtin = relay_region(clean)
            if builtin:
                parts = urlsplit(raw_text)
                if (
                    parts.scheme != "https" or parts.username is not None or parts.password is not None
                    or parts.port not in (None, 443) or parts.path.strip("/") or parts.query or parts.fragment
                ):
                    raise ValueError("内置中继请直接选择区域")
                clean = RELAY_REGIONS[builtin]
            next_url = "" if is_default_relay_url(clean) else clean

    stored = {
        "enabled": next_enabled,
        "relay_base_url": next_url,
        "region": relay_region(next_url or DEFAULT_RELAY_BASE_URL),
        "node_id": cfg["node_id"],
        "node_secret": cfg["node_secret"],
    }
    _write_node_config(_config_path(root), stored)


def relay_loop(store, stop: threading.Event, *, local_host: str = "127.0.0.1", local_port: int = 8765) -> None:
    global _ACTIVE_CLIENT
    client = RelayTunnelClient(store.root, local_host=local_host, local_port=local_port)
    with _ACTIVE_CLIENT_LOCK:
        _ACTIVE_CLIENT = client
    try:
        client.run_forever(stop)
    finally:
        with _ACTIVE_CLIENT_LOCK:
            if _ACTIVE_CLIENT is client:
                _ACTIVE_CLIENT = None
