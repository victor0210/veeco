"""Shared LAN self-signed TLS certificate and background listener helpers."""

import hashlib
import ipaddress
import os
import ssl
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path


def is_valid_lan_ip(addr: str) -> bool:
    try:
        obj = ipaddress.IPv4Address(str(addr or "").strip())
    except ipaddress.AddressValueError:
        return False
    if obj.is_loopback or obj.is_link_local:
        return False
    if obj in ipaddress.IPv4Network("198.18.0.0/15"):
        return False
    if obj in ipaddress.IPv4Network("100.64.0.0/10"):
        return False
    return obj.is_private


def ensure_lan_cert(root: Path, ip: str) -> tuple[ssl.SSLContext, str, Path, Path]:
    """Generate/reuse a self-signed X.509 cert bound to *ip* in *root* and return (ctx, sha256, cert, key)."""
    if not is_valid_lan_ip(ip):
        raise ValueError(f"无效局域网 IP: {ip}")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    key = root / "lan.key"
    cert = root / "lan.crt"
    addr = root / "lan-address"
    cached_ip = addr.read_text(encoding="utf-8").strip() if addr.is_file() else ""
    if not (key.is_file() and cert.is_file() and cached_ip == ip):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "180",
                "-keyout",
                str(key),
                "-out",
                str(cert),
                "-subj",
                "/CN=Apliot LAN",
                "-addext",
                f"subjectAltName=IP:{ip}",
                "-addext",
                "basicConstraints=critical,CA:FALSE",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            key.chmod(0o600)
            cert.chmod(0o600)
        except OSError:
            pass
        addr.write_text(ip, encoding="utf-8")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    fp = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text(encoding="utf-8"))).hexdigest()
    return ctx, fp, cert, key


def start_lan_https_thread(
    ip: str,
    port: int,
    ctx: ssl.SSLContext,
    handler_cls,
) -> tuple[ThreadingHTTPServer | None, str, str]:
    """Bind *ip*:*port* with TLS and serve in a daemon thread; returns (server, url, error)."""
    if not is_valid_lan_ip(ip):
        return None, "", "无可用局域网 IP"
    try:
        server = ThreadingHTTPServer((ip, int(port)), handler_cls)
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
    except OSError as exc:
        return None, "", f"端口 {port} 启动失败：{exc}"
    url = f"https://{ip}:{int(port)}"
    thread = threading.Thread(target=server.serve_forever, name="apliot-lan-https", daemon=True)
    thread.start()
    return server, url, ""
