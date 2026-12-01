"""Zero-dependency RFC 6455 WebSocket server connection helper (stdlib only)."""
from __future__ import annotations

import base64
import hashlib
import socket
import struct
import threading

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


def compute_accept_key(sec_key: str) -> str:
    raw = (str(sec_key or "").strip() + WS_GUID).encode("ascii")
    return base64.b64encode(hashlib.sha1(raw).digest()).decode("ascii")


def is_ws_upgrade(headers) -> bool:
    if not headers:
        return False
    upg = str(headers.get("Upgrade") or "").strip().lower()
    conn = str(headers.get("Connection") or "").strip().lower()
    key = str(headers.get("Sec-WebSocket-Key") or "").strip()
    return upg == "websocket" and "upgrade" in conn and bool(key)


def encode_server_frame(opcode: int, payload: bytes) -> bytes:
    """Encode a single unmasked server->client RFC 6455 frame."""
    first = 0x80 | (opcode & 0x0F)
    n = len(payload)
    if n < 126:
        header = struct.pack("!BB", first, n)
    elif n < 65536:
        header = struct.pack("!BBH", first, 126, n)
    else:
        header = struct.pack("!BBQ", first, 127, n)
    return header + payload


def decode_masked_payload(data: bytes, mask_key: bytes) -> bytes:
    if not data or len(mask_key) != 4:
        return data
    m0, m1, m2, m3 = mask_key[0], mask_key[1], mask_key[2], mask_key[3]
    out = bytearray(data)
    n = len(out)
    for i in range(0, n, 4):
        out[i] ^= m0
        if i + 1 < n:
            out[i + 1] ^= m1
        if i + 2 < n:
            out[i + 2] ^= m2
        if i + 3 < n:
            out[i + 3] ^= m3
    return bytes(out)


class WebSocketConn:
    """Thread-safe full-duplex RFC 6455 WebSocket wrapper over BaseHTTPRequestHandler socket."""

    def __init__(self, conn: socket.socket, rfile) -> None:
        self._conn = conn
        self._rfile = rfile
        self._send_lock = threading.Lock()
        self._closed = False

    @classmethod
    def accept(cls, handler) -> "WebSocketConn":
        sec_key = str(handler.headers.get("Sec-WebSocket-Key") or "").strip()
        if not sec_key:
            raise ValueError("Missing Sec-WebSocket-Key")
        accept_key = compute_accept_key(sec_key)
        resp = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_key}\r\n"
            "Cache-Control: no-store\r\n"
            "\r\n"
        ).encode("ascii")
        handler.wfile.write(resp)
        handler.wfile.flush()
        handler.close_connection = True
        try:
            handler.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        return cls(handler.connection, handler.rfile)

    @property
    def closed(self) -> bool:
        return self._closed

    def _read_exact(self, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = self._rfile.read(n - len(buf))
            if not chunk:
                raise EOFError("WebSocket EOF")
            buf.extend(chunk)
        return bytes(buf)

    def _send_raw(self, opcode: int, payload: bytes) -> None:
        frame = encode_server_frame(opcode, payload)
        with self._send_lock:
            if self._closed:
                raise OSError("WebSocket already closed")
            self._conn.sendall(frame)

    def send_text(self, text: str) -> None:
        self._send_raw(OP_TEXT, text.encode("utf-8"))

    def send_binary(self, data: bytes) -> None:
        self._send_raw(OP_BINARY, data)

    def send_pong(self, payload: bytes = b"") -> None:
        self._send_raw(OP_PONG, payload[:125])

    def send_close(self, code: int = 1000) -> None:
        with self._send_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._conn.sendall(encode_server_frame(OP_CLOSE, struct.pack("!H", code)))
            except OSError:
                pass

    def close(self) -> None:
        self._closed = True
        try:
            self._conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def recv_frame(self, *, max_bytes: int = 262144) -> tuple[int, bytes] | None:
        """Read next complete text/binary frame. Returns None on close/EOF."""
        frag_op: int | None = None
        frag_buf = bytearray()
        while not self._closed:
            try:
                hdr = self._read_exact(2)
            except (EOFError, OSError, TimeoutError):
                self._closed = True
                return None
            b0, b1 = hdr[0], hdr[1]
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            try:
                if length == 126:
                    length = struct.unpack("!H", self._read_exact(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", self._read_exact(8))[0]
                if length > max_bytes:
                    self.send_close(1009)
                    return None
                mask_key = self._read_exact(4) if masked else b""
                payload = self._read_exact(length) if length else b""
            except (EOFError, OSError, TimeoutError):
                self._closed = True
                return None
            if masked:
                payload = decode_masked_payload(payload, mask_key)

            if opcode == OP_CLOSE:
                self.send_close(1000)
                return None
            if opcode == OP_PING:
                try:
                    self.send_pong(payload)
                except OSError:
                    self._closed = True
                    return None
                continue
            if opcode == OP_PONG:
                continue

            if opcode in (OP_TEXT, OP_BINARY):
                if fin:
                    return opcode, payload
                frag_op = opcode
                frag_buf = bytearray(payload)
            elif opcode == OP_CONT and frag_op is not None:
                if len(frag_buf) + len(payload) > max_bytes:
                    self.send_close(1009)
                    return None
                frag_buf.extend(payload)
                if fin:
                    out_op = frag_op
                    frag_op = None
                    return out_op, bytes(frag_buf)
        return None
