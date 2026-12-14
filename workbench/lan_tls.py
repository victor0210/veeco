"""Shared LAN persistent-CA TLS certificate and background listener helpers.

Architecture:
- Generates a persistent local Root CA (``lan-ca.key`` / ``lan-ca.crt``) once per
  Veeco runtime directory so mobile clients can pin the CA SHA-256 fingerprint.
- Signs/re-signs a short-lived leaf certificate (``lan.crt``, chained with
  ``lan-ca.crt``) whenever the Mac's DHCP LAN IP changes, keeping the pinned CA
  fingerprint identical across Wi-Fi switches and IP drifts.
- Binds LAN HTTPS on ``0.0.0.0:8766`` with ``allow_reuse_address = True`` so
  listener reloads on IP drift are instant and never fail with EADDRINUSE.
"""

import hashlib
import ipaddress
import os
import re
import ssl
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path


class _ReuseThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def process_request_thread(self, request, client_address):
        if isinstance(request, ssl.SSLSocket):
            try:
                request.settimeout(10.0)
                request.do_handshake()
                request.settimeout(None)
            except (ssl.SSLError, OSError):
                try:
                    self.shutdown_request(request)
                except OSError:
                    pass
                return
        super().process_request_thread(request, client_address)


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


def _pem_first_cert_sha256(pem_text: str) -> str:
    match = re.search(
        r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",
        pem_text,
        flags=re.S,
    )
    if not match:
        return ""
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(match.group(0))).hexdigest()


def _ensure_local_ca(root: Path) -> tuple[Path, Path, str]:
    ca_key = root / "lan-ca.key"
    ca_cert = root / "lan-ca.crt"
    if not (ca_key.is_file() and ca_cert.is_file()):
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "3650",
                "-keyout",
                str(ca_key),
                "-out",
                str(ca_cert),
                "-subj",
                "/CN=Veeco Local LAN CA",
                "-addext",
                "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext",
                "keyUsage=critical,keyCertSign,cRLSign",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for p in (ca_key, ca_cert):
            try:
                p.chmod(0o600)
            except OSError:
                pass
    ca_fp = _pem_first_cert_sha256(ca_cert.read_text(encoding="utf-8"))
    return ca_cert, ca_key, ca_fp


def ensure_lan_cert(root: Path, ip: str, *, allow_loopback: bool = False) -> tuple[ssl.SSLContext, str, Path, Path]:
    """Generate/reuse a CA-chained X.509 cert bound to *ip* in *root*.

    Returns ``(ctx, ca_sha256, cert_chain_path, leaf_key_path)``.
    The returned fingerprint is the persistent Root CA SHA-256 hex digest so
    mobile devices stay trusted even when DHCP assigns a new LAN IP.
    """
    is_loopback_ok = allow_loopback and str(ip or "").strip() == "127.0.0.1"
    if not is_loopback_ok and not is_valid_lan_ip(ip):
        raise ValueError(f"无效局域网 IP: {ip}")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    ca_cert, ca_key, ca_fp = _ensure_local_ca(root)

    key = root / "lan.key"
    cert = root / "lan.crt"
    addr = root / "lan-address"
    chain_ver = root / "lan-ca-ver"
    cached_ip = addr.read_text(encoding="utf-8").strip() if addr.is_file() else ""
    cached_ca = chain_ver.read_text(encoding="utf-8").strip() if chain_ver.is_file() else ""

    if not (key.is_file() and cert.is_file() and cached_ip == ip and cached_ca == ca_fp):
        with tempfile.TemporaryDirectory(dir=str(root), prefix=".lan-csr-") as tmpd:
            tmp_dir = Path(tmpd)
            csr = tmp_dir / "leaf.csr"
            leaf_only = tmp_dir / "leaf.crt"
            ext_file = tmp_dir / "leaf.ext"
            ext_file.write_text(
                "basicConstraints=critical,CA:FALSE\n"
                "keyUsage=critical,digitalSignature,keyEncipherment\n"
                "extendedKeyUsage=serverAuth\n"
                f"subjectAltName=IP:{ip}\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-keyout",
                    str(key),
                    "-out",
                    str(csr),
                    "-subj",
                    f"/CN={ip}",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [
                    "openssl",
                    "x509",
                    "-req",
                    "-in",
                    str(csr),
                    "-CA",
                    str(ca_cert),
                    "-CAkey",
                    str(ca_key),
                    "-CAcreateserial",
                    "-out",
                    str(leaf_only),
                    "-days",
                    "365",
                    "-sha256",
                    "-extfile",
                    str(ext_file),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            chain_pem = (
                leaf_only.read_text(encoding="utf-8").strip()
                + "\n"
                + ca_cert.read_text(encoding="utf-8").strip()
                + "\n"
            )
            cert.write_text(chain_pem, encoding="utf-8")
        for p in (key, cert):
            try:
                p.chmod(0o600)
            except OSError:
                pass
        addr.write_text(ip, encoding="utf-8")
        chain_ver.write_text(ca_fp, encoding="utf-8")

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    return ctx, ca_fp, cert, key


def start_lan_https_thread(
    ip: str,
    port: int,
    ctx: ssl.SSLContext,
    handler_cls,
) -> tuple[ThreadingHTTPServer | None, str, str]:
    """Bind 0.0.0.0:*port* with TLS and serve in a daemon thread; returns (server, url, error)."""
    if not is_valid_lan_ip(ip):
        return None, "", "无可用局域网 IP"
    try:
        server = _ReuseThreadingHTTPServer(("0.0.0.0", int(port)), handler_cls)
        server.socket = ctx.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    except OSError as exc:
        return None, "", f"端口 {port} 启动失败：{exc}"
    url = f"https://{ip}:{int(port)}"
    thread = threading.Thread(target=server.serve_forever, name="apliot-lan-https", daemon=True)
    thread.start()
    return server, url, ""


def read_lan_cert_fingerprint(root: Path) -> str:
    """Return persistent LAN CA SHA-256 hex digest (falls back to leaf lan.crt if legacy)."""
    root = Path(root)
    for fname in ("lan-ca.crt", "lan.crt"):
        cert = root / fname
        if cert.is_file():
            try:
                fp = _pem_first_cert_sha256(cert.read_text(encoding="utf-8"))
                if fp:
                    return fp
            except (OSError, ValueError):
                continue
    return ""


def read_lan_ca_pem(root: Path) -> str:
    """Return persistent LAN Root CA PEM certificate text (`lan-ca.crt`) for cryptographic pinning."""
    root = Path(root)
    ca_cert = root / "lan-ca.crt"
    if ca_cert.is_file():
        try:
            txt = ca_cert.read_text(encoding="utf-8").strip()
            if "-----BEGIN CERTIFICATE-----" in txt:
                return txt + "\n"
        except OSError:
            pass
    return ""


def start_bonjour_advertiser(hostname: str, port: int, *, fp: str = "", device_id: str = "") -> subprocess.Popen | None:
    """Advertise _veeco._tcp over mDNS via macOS dns-sd (best-effort, shell=False)."""
    if os.getenv("APLIOT_DISABLE_BONJOUR", "").strip() == "1":
        return None
    if sys.platform != "darwin":
        return None
    dns_sd = Path("/usr/bin/dns-sd")
    if not dns_sd.is_file():
        return None
    safe_host = re.sub(r"[^A-Za-z0-9._-]+", "-", str(hostname or "mac").strip()).strip("-.")[:36] or "mac"
    service_name = f"Veeco-{safe_host}"
    clean_fp = re.sub(r"[^0-9a-fA-F]", "", str(fp or "")).lower()[:64]
    clean_id = re.sub(r"[^A-Za-z0-9_-]", "", str(device_id or "")).strip()[:40]
    txt = ["proto=https", f"port={int(port)}"]
    if clean_fp:
        txt.append(f"fp={clean_fp}")
    if clean_id:
        txt.append(f"id={clean_id}")
    try:
        return subprocess.Popen(
            [str(dns_sd), "-R", service_name, "_veeco._tcp", "local", str(int(port)), *txt],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return None
