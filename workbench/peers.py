"""Bidirectional Peer-to-Peer Veeco Host Mesh, LAN mDNS Discovery & Zero-Redirect Streaming Proxy (`M2`)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import device_identity, gateway_proxy, lan_tls
from .store import Problem, Store, now, one, rows

_SECRETS_LOCK = threading.RLock()
_CA_CTX_LOCK = threading.Lock()
_CA_CTX_CACHE: dict[tuple[str, str], tuple[float, ssl.SSLContext]] = {}
_OVERVIEW_LOCK = threading.Lock()
_OVERVIEW_CACHE: tuple[float, dict[str, Any]] = (0.0, {})
_PEER_ETAG_CACHE: dict[str, tuple[str, dict[str, Any]]] = {}
_PEER_LAST_SUCCESS: dict[str, int] = {}

_HOP_BY_HOP = frozenset({
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
})

_STRIP_REQ_HEADERS = _HOP_BY_HOP | frozenset({
    "cookie",
    "authorization",
    "host",
    "origin",
    "referer",
    "content-length",
    "x-veeco-remote-gateway",
    "x-veeco-remote-relay",
    "x-veeco-peer-proxy",
    "x-veeco-media-token-only",
})

_STRIP_RESP_HEADERS = _HOP_BY_HOP | frozenset({
    "set-cookie",
    "server",
    "date",
    "content-Security-policy",
    "content-security-policy",
})


def _allow_test_loopback() -> bool:
    return os.getenv("VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST", "").strip() == "1"


# ── `0o600` Peer Secret Storage (`VEECO-ENG-005`) ────────────────────────────

def _secrets_file(store_root: Path | str) -> Path:
    return Path(store_root) / "peer_secrets.json"


def _load_secrets_locked(store_root: Path | str) -> dict[str, str]:
    sf = _secrets_file(store_root)
    if not sf.is_file():
        return {}
    try:
        raw = json.loads(sf.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if k and v}
    except (OSError, ValueError, TypeError):
        pass
    return {}


def _save_secrets_locked(store_root: Path | str, data: dict[str, str]) -> None:
    root = Path(store_root)
    root.mkdir(parents=True, exist_ok=True)
    sf = _secrets_file(root)
    tmp = root / f".peer_secrets.{os.getpid()}.tmp"
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)
    os.replace(str(tmp), str(sf))


def get_peer_token(store_root: Path | str, peer_id: str) -> str:
    with _SECRETS_LOCK:
        return _load_secrets_locked(store_root).get(str(peer_id or "").strip(), "")


def set_peer_token(store_root: Path | str, peer_id: str, token: str) -> None:
    pid = str(peer_id or "").strip()
    tok = str(token or "").strip()
    if not pid or not tok:
        return
    with _SECRETS_LOCK:
        cur = _load_secrets_locked(store_root)
        cur[pid] = tok
        _save_secrets_locked(store_root, cur)


def delete_peer_token(store_root: Path | str, peer_id: str) -> None:
    pid = str(peer_id or "").strip()
    if not pid:
        return
    with _SECRETS_LOCK:
        cur = _load_secrets_locked(store_root)
        if pid in cur:
            cur.pop(pid, None)
            _save_secrets_locked(store_root, cur)


def invalidate_overview_cache() -> None:
    global _OVERVIEW_CACHE
    with _OVERVIEW_LOCK:
        _OVERVIEW_CACHE = (0.0, {})


# ── SSRF & Endpoint Validator (`P0-5`) ───────────────────────────────────────

def validate_peer_endpoint_url(
    raw_url: str,
    *,
    channel: str = "lan",
    allow_test_loopback: bool | None = None,
) -> str:
    """Validate and normalize a peer HTTPS base URL; block loopback, link-local, metadata & Fake-IP SSRF."""
    s = str(raw_url or "").strip().rstrip("/")
    if not s:
        return ""
    if "://" not in s:
        # Convenience normalization: bare LAN IP -> https://<ip>:8766
        host_guess = s.split("/", 1)[0].split(":", 1)[0]
        try:
            ipaddress.ip_address(host_guess)
            s = f"https://{s}" if ":" in s.split("/", 1)[0] else f"https://{s}:8766"
        except ValueError:
            s = f"https://{s}"
    parts = urlsplit(s)
    if (parts.scheme or "").lower() != "https":
        raise Problem("对端设备连接仅支持 HTTPS 加密传输")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise Problem("对端地址不可包含认证参数或查询串")
    host = (parts.hostname or "").strip().lower()
    if not host:
        raise Problem("对端地址缺少主机名或 IP")
    port = parts.port or 443
    if not (1 <= int(port) <= 65535):
        raise Problem("对端端口无效")

    loopback_ok = _allow_test_loopback() if allow_test_loopback is None else bool(allow_test_loopback)

    def _check_ip_obj(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
        if ip_obj.is_unspecified or ip_obj.is_multicast or ip_obj.is_link_local:
            raise Problem(f"禁止连接链路本地或保留地址：{ip_obj}", 403)
        if ip_obj.is_loopback and not loopback_ok:
            raise Problem("禁止将本机回环地址添加为远端对等设备", 403)
        if isinstance(ip_obj, ipaddress.IPv4Address) and ip_obj in ipaddress.IPv4Network("198.18.0.0/15"):
            raise Problem(f"禁止连接代理虚拟网段地址：{ip_obj}", 403)

    if channel == "lan":
        try:
            ip_v4 = ipaddress.IPv4Address(host)
        except ipaddress.AddressValueError as exc:
            raise Problem("局域网通道地址须为有效的局域网 IPv4 地址") from exc
        _check_ip_obj(ip_v4)
        if not (loopback_ok and ip_v4.is_loopback) and not lan_tls.is_valid_lan_ip(host):
            raise Problem(f"无效的局域网私有 IP：{host}", 403)
    else:
        try:
            ip_lit = ipaddress.ip_address(host)
            _check_ip_obj(ip_lit)
        except ValueError:
            if host in ("localhost", "localhost.localdomain") and not loopback_ok:
                raise Problem("禁止将 localhost 添加为远端对等设备", 403)
            try:
                infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
            except socket.gaierror as exc:
                raise Problem(f"无法解析对端域名 {host}：{exc}", 502) from exc
            for info in infos:
                sockaddr = info[4]
                if sockaddr and sockaddr[0]:
                    try:
                        _check_ip_obj(ipaddress.ip_address(sockaddr[0].split("%", 1)[0]))
                    except ValueError:
                        continue

    clean_path = parts.path.rstrip("/")
    netloc = f"{host}:{port}" if (parts.port and parts.port != 443) else host
    return f"https://{netloc}{clean_path}"


# ── Root CA Cryptographic Chain Pinning (`P0-3`) ─────────────────────────────

def _extract_first_cert_pem(raw_text: str) -> str:
    m = re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", str(raw_text or ""), flags=re.S)
    return (m.group(0).strip() + "\n") if m else ""


def fetch_and_verify_lan_ca(
    base_url: str,
    expected_sha256: str = "",
    *,
    timeout: float = 3.0,
) -> tuple[ssl.SSLContext, str]:
    """Fetch `/api/lan-ca.pem` without credentials, verify SHA-256 against `expected_sha256`, and return `CERT_REQUIRED` SSLContext (`P0-3`)."""
    clean_fp = str(expected_sha256 or "").strip().lower()
    now_m = time.monotonic()
    if clean_fp:
        with _CA_CTX_LOCK:
            hit = _CA_CTX_CACHE.get((base_url, clean_fp))
        if hit is not None and hit[0] > now_m:
            return hit[1], clean_fp

    parts = urlsplit(base_url)
    host = parts.hostname or ""
    port = int(parts.port or 443)
    prefix = parts.path.rstrip("/")

    # Bootstrap fetch sends ZERO credentials/cookies/secrets (`P0-3`)
    boot_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    boot_ctx.check_hostname = False
    boot_ctx.verify_mode = ssl.CERT_NONE
    conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=boot_ctx)
    try:
        conn.request("GET", f"{prefix}/api/lan-ca.pem", headers={"Connection": "close", "Accept": "application/x-pem-file"})
        resp = conn.getresponse()
        raw_pem = resp.read(16384).decode("utf-8", "replace")
        if resp.status != 200:
            raise Problem(f"无法获取对端局域网 TLS 根证书（HTTP {resp.status}）", 502)
    except Problem:
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
        raise Problem(f"连接对端局域网 HTTPS 失败：{exc}", 502) from exc
    finally:
        try:
            conn.close()
        except OSError:
            pass

    cert_pem = _extract_first_cert_pem(raw_pem)
    if not cert_pem:
        raise Problem("对端返回的局域网根证书格式无效", 502)
    got_fp = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert_pem)).hexdigest().lower()
    if clean_fp and not hmac.compare_digest(got_fp, clean_fp):
        raise Problem("对端局域网 TLS 根证书指纹校验不匹配（已拦截连接以防中间人攻击）", 502)

    verified_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    verified_ctx.check_hostname = True
    verified_ctx.verify_mode = ssl.CERT_REQUIRED
    verified_ctx.load_verify_locations(cadata=cert_pem)

    with _CA_CTX_LOCK:
        if len(_CA_CTX_CACHE) > 32:
            _CA_CTX_CACHE.clear()
        _CA_CTX_CACHE[(base_url, got_fp)] = (now_m + 300.0, verified_ctx)
    return verified_ctx, got_fp


def _open_peer_https_connection(
    base_url: str,
    *,
    channel: str,
    cert_sha256: str = "",
    timeout: float = 5.0,
) -> tuple[http.client.HTTPSConnection, str, str]:
    """Open a verified no-redirect `HTTPSConnection` and return `(conn, base_path_prefix, verified_cert_sha256)`."""
    validated = validate_peer_endpoint_url(base_url, channel=channel)
    parts = urlsplit(validated)
    host = parts.hostname or ""
    port = int(parts.port or 443)
    prefix = parts.path.rstrip("/")
    verified_fp = str(cert_sha256 or "").strip().lower()
    if channel == "lan":
        ssl_ctx, verified_fp = fetch_and_verify_lan_ca(validated, expected_sha256=verified_fp, timeout=min(timeout, 3.5))
    elif verified_fp and _allow_test_loopback() and host == "127.0.0.1":
        ssl_ctx, verified_fp = fetch_and_verify_lan_ca(validated, expected_sha256=verified_fp, timeout=min(timeout, 3.5))
    else:
        ssl_ctx = ssl.create_default_context()
    conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl_ctx)
    return conn, prefix, verified_fp


def _peer_json_request(
    base_url: str,
    *,
    channel: str,
    method: str,
    subpath: str,
    cert_sha256: str = "",
    token: str = "",
    json_body: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
    timeout: float = 6.0,
) -> tuple[int, dict[str, Any], dict[str, str], str]:
    """Execute one zero-redirect JSON request against a peer and return `(status, data, resp_headers, verified_fp)`."""
    conn, prefix, verified_fp = _open_peer_https_connection(
        base_url,
        channel=channel,
        cert_sha256=cert_sha256,
        timeout=timeout,
    )
    try:
        conn.connect()
        try:
            if conn.sock is not None:
                conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        hdrs: dict[str, str] = {
            "Accept": "application/json",
            "X-Veeco-Remote-Gateway": "1",
            "X-Veeco-Peer-Proxy": "1",
            "Connection": "close",
        }
        if token:
            hdrs["Authorization"] = f"Bearer {token}"
            hdrs["Cookie"] = f"apliot={token}"
        if extra_headers:
            hdrs.update(extra_headers)
        body_bytes = None
        if json_body is not None:
            body_bytes = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(body_bytes))
        conn.request(method.upper(), f"{prefix}{subpath}", body=body_bytes, headers=hdrs)
        resp = conn.getresponse()
        status = int(resp.status)
        if 300 <= status < 400 and status != 304:
            raise Problem(f"对端返回了不安全的重定向响应（HTTP {status}），已阻断", 502)
        raw = resp.read(4 * 1024 * 1024)
        resp_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        if status == 304 or not raw:
            return status, {}, resp_hdrs, verified_fp
        try:
            parsed = json.loads(raw.decode("utf-8", "replace"))
            return status, (parsed if isinstance(parsed, dict) else {"items": parsed}), resp_hdrs, verified_fp
        except ValueError:
            return status, {"error": raw.decode("utf-8", "replace")[:300]}, resp_hdrs, verified_fp
    finally:
        try:
            conn.close()
        except OSError:
            pass


# ── Pair URI Parsing & LAN Bonjour Discovery ─────────────────────────────────

def parse_pair_input(payload: dict[str, Any]) -> dict[str, str]:
    """Parse `veeco://pair?...` URI or explicit `{address/lan_url/remote_url/relay_url, code, cert_sha256}`."""
    raw_uri = str(payload.get("uri") or payload.get("pair_uri") or "").strip()
    code = str(payload.get("code") or "").strip()
    lan_url = str(payload.get("lan_url") or "").strip()
    remote_url = str(payload.get("remote_url") or "").strip()
    relay_url = str(payload.get("relay_url") or "").strip()
    cert_fp = str(payload.get("cert_sha256") or payload.get("fp") or "").strip().lower()
    host_name = str(payload.get("name") or payload.get("host") or "").strip()

    raw_addr = str(payload.get("address") or payload.get("url") or "").strip()
    if raw_addr.startswith("veeco://"):
        raw_uri = raw_addr
        raw_addr = ""
    if code.startswith("veeco://"):
        raw_uri = code
        code = ""

    if raw_uri.startswith("veeco://"):
        parts = urlsplit(raw_uri)
        qs = parse_qs(parts.query)
        code = code or str((qs.get("code") or [""])[0]).strip()
        host_name = host_name or str((qs.get("host") or [""])[0]).strip()
        lan_url = lan_url or str((qs.get("lan") or [""])[0]).strip()
        ts_val = str((qs.get("ts") or [""])[0]).strip()
        if ts_val:
            if "/t/" in ts_val or "m.veeco.dev" in ts_val:
                relay_url = relay_url or ts_val
            else:
                remote_url = remote_url or ts_val
        cert_fp = cert_fp or str((qs.get("fp") or [""])[0]).strip().lower()

    if raw_addr and not (lan_url or remote_url or relay_url):
        addr_clean = raw_addr.strip().rstrip("/")
        probe_host = urlsplit(addr_clean if "://" in addr_clean else f"https://{addr_clean}").hostname or ""
        try:
            ip_obj = ipaddress.ip_address(probe_host)
            if lan_tls.is_valid_lan_ip(str(ip_obj)) or (_allow_test_loopback() and ip_obj.is_loopback):
                lan_url = addr_clean
            else:
                remote_url = addr_clean
        except ValueError:
            if "/t/" in addr_clean or "m.veeco.dev" in addr_clean:
                relay_url = addr_clean
            else:
                remote_url = addr_clean

    if lan_url:
        lan_url = validate_peer_endpoint_url(lan_url, channel="lan")
    if remote_url:
        remote_url = validate_peer_endpoint_url(remote_url, channel="remote")
    if relay_url:
        relay_url = validate_peer_endpoint_url(relay_url, channel="relay")

    if not code:
        raise Problem("请输入一次性配对码或粘贴 veeco://pair 配对链接")
    if not (lan_url or remote_url or relay_url):
        raise Problem("请填写对端电脑的局域网 IP、Tailscale 地址或云中继地址")

    return {
        "code": code,
        "name": host_name[:64],
        "lan_url": lan_url,
        "remote_url": remote_url,
        "relay_url": relay_url,
        "cert_sha256": cert_fp,
    }


def discover_lan_peers(store: Store, *, timeout_sec: float = 1.2) -> list[dict[str, Any]]:
    """Best-effort mDNS (`_veeco._tcp`) browse on macOS (`dns-sd -B` / `-L`), filtering out self & paired peers."""
    if sys.platform != "darwin" or os.getenv("APLIOT_DISABLE_BONJOUR", "").strip() == "1":
        return []
    dns_sd = Path("/usr/bin/dns-sd")
    if not dns_sd.is_file():
        return []
    local_ident = device_identity.get_device_identity(store.root)
    with store.read() as db:
        paired_ids = {str(r["id"]) for r in rows(db, "SELECT id FROM peer_hosts")}
        paired_lans = {str(r["lan_url"]).rstrip("/") for r in rows(db, "SELECT lan_url FROM peer_hosts") if r["lan_url"]}

    proc = None
    lines_out: list[str] = []
    try:
        proc = subprocess.Popen(
            [str(dns_sd), "-B", "_veeco._tcp", "local"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        deadline = time.monotonic() + max(0.4, min(timeout_sec, 2.5))
        import select
        while time.monotonic() < deadline and proc.stdout is not None:
            rdy, _, _ = select.select([proc.stdout], [], [], 0.15)
            if not rdy:
                if lines_out:
                    break
                continue
            ln = proc.stdout.readline()
            if not ln:
                break
            lines_out.append(ln)
    except OSError:
        return []
    finally:
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1)
            except Exception:
                pass

    instance_names: list[str] = []
    for ln in lines_out:
        if "Add" in ln and "_veeco._tcp." in ln:
            inst = ln.split("_veeco._tcp.", 1)[-1].strip()
            if inst and inst not in instance_names:
                instance_names.append(inst)

    discovered: list[dict[str, Any]] = []
    for inst in instance_names[:8]:
        p_res = None
        res_lines: list[str] = []
        try:
            p_res = subprocess.Popen(
                [str(dns_sd), "-L", inst, "_veeco._tcp", "local"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            import select
            dl2 = time.monotonic() + 0.6
            while time.monotonic() < dl2 and p_res.stdout is not None:
                rdy, _, _ = select.select([p_res.stdout], [], [], 0.12)
                if not rdy:
                    if res_lines:
                        break
                    continue
                ln2 = p_res.stdout.readline()
                if not ln2:
                    break
                res_lines.append(ln2)
                if "txtvers=" in ln2 or "proto=" in ln2:
                    break
        except OSError:
            continue
        finally:
            if p_res is not None and p_res.poll() is None:
                try:
                    p_res.terminate()
                    p_res.wait(timeout=1)
                except Exception:
                    pass
        joined = " ".join(res_lines)
        m_reach = re.search(r"can be reached at\s+([^\s:]+):(\d+)", joined)
        if not m_reach:
            continue
        raw_host, raw_port = m_reach.group(1).rstrip("."), int(m_reach.group(2))
        m_id = re.search(r"\bid=([A-Za-z0-9_-]+)", joined)
        m_fp = re.search(r"\bfp=([0-9a-fA-F]+)", joined)
        dev_id = m_id.group(1) if m_id else ""
        if dev_id and dev_id == local_ident["device_id"]:
            continue
        try:
            ip_resolved = socket.gethostbyname(raw_host)
        except OSError:
            continue
        if not lan_tls.is_valid_lan_ip(ip_resolved):
            continue
        lan_u = f"https://{ip_resolved}:{raw_port}"
        if dev_id in paired_ids or lan_u in paired_lans:
            continue
        discovered.append({
            "instance": inst,
            "device_id": dev_id,
            "name": inst.removeprefix("Veeco-"),
            "lan_url": lan_u,
            "cert_sha256": (m_fp.group(1).lower() if m_fp else ""),
        })
    return discovered


# ── Peer CRUD & 1-Step Bidirectional Pairing (`VEECO-ENG-003` & `P0-5`) ──────

def _serialize_peer_row(row: dict[str, Any]) -> dict[str, Any]:
    try:
        allowed_lines = json.loads(row.get("allowed_lines_json") or "[]")
        if not isinstance(allowed_lines, list):
            allowed_lines = []
    except (ValueError, TypeError):
        allowed_lines = []
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "platform": str(row.get("platform") or ""),
        "lan_url": str(row.get("lan_url") or ""),
        "remote_url": str(row.get("remote_url") or ""),
        "relay_url": str(row.get("relay_url") or ""),
        "cert_sha256": str(row.get("cert_sha256") or ""),
        "access_scope": str(row.get("access_scope") or "full"),
        "allowed_lines": [str(x) for x in allowed_lines if x],
        "paired_direction": str(row.get("paired_direction") or "outbound"),
        "status": str(row.get("status") or "unknown"),
        "last_seen_at": int(row.get("last_seen_at") or 0),
        "last_latency_ms": int(row.get("last_latency_ms") or 0),
        "created_at": int(row.get("created_at") or 0),
        "updated_at": int(row.get("updated_at") or 0),
    }


def list_peers(db) -> list[dict[str, Any]]:
    return [_serialize_peer_row(r) for r in rows(db, "SELECT * FROM peer_hosts ORDER BY updated_at DESC, created_at DESC")]


def upsert_peer_host(
    db,
    *,
    peer_id: str,
    name: str,
    platform: str = "",
    lan_url: str = "",
    remote_url: str = "",
    relay_url: str = "",
    cert_sha256: str = "",
    access_scope: str = "full",
    allowed_lines: list[str] | None = None,
    paired_direction: str = "outbound",
    status: str = "online",
    latency_ms: int = 0,
) -> dict[str, Any]:
    pid = str(peer_id or "").strip()
    if not pid:
        raise Problem("缺少对端设备 ID")
    stamp = now()
    existing = db.execute("SELECT * FROM peer_hosts WHERE id=?", (pid,)).fetchone()
    ex_dict = dict(existing) if existing else {}
    eff_dir = paired_direction
    if ex_dict.get("paired_direction") == "mutual":
        eff_dir = "mutual"
    clean_name = str(name or ex_dict.get("name") or pid).strip()[:64]
    clean_scope = str(access_scope or ex_dict.get("access_scope") or "full").strip().lower()
    if clean_scope not in ("full", "lines"):
        clean_scope = "full"
    lines_json = json.dumps([str(x) for x in (allowed_lines or []) if str(x or "").strip()], ensure_ascii=False)
    db.execute(
        """INSERT INTO peer_hosts(
             id, name, platform, lan_url, remote_url, relay_url, cert_sha256,
             access_scope, allowed_lines_json, paired_direction, status,
             last_seen_at, last_latency_ms, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(id) DO UPDATE SET
             name=excluded.name,
             platform=CASE WHEN excluded.platform!='' THEN excluded.platform ELSE peer_hosts.platform END,
             lan_url=CASE WHEN excluded.lan_url!='' THEN excluded.lan_url ELSE peer_hosts.lan_url END,
             remote_url=CASE WHEN excluded.remote_url!='' THEN excluded.remote_url ELSE peer_hosts.remote_url END,
             relay_url=CASE WHEN excluded.relay_url!='' THEN excluded.relay_url ELSE peer_hosts.relay_url END,
             cert_sha256=CASE WHEN excluded.cert_sha256!='' THEN excluded.cert_sha256 ELSE peer_hosts.cert_sha256 END,
             access_scope=excluded.access_scope,
             allowed_lines_json=excluded.allowed_lines_json,
             paired_direction=excluded.paired_direction,
             status=excluded.status,
             last_seen_at=excluded.last_seen_at,
             last_latency_ms=excluded.last_latency_ms,
             updated_at=excluded.updated_at""",
        (
            pid,
            clean_name,
            str(platform or ex_dict.get("platform") or "")[:24],
            str(lan_url or ex_dict.get("lan_url") or ""),
            str(remote_url or ex_dict.get("remote_url") or ""),
            str(relay_url or ex_dict.get("relay_url") or ""),
            str(cert_sha256 or ex_dict.get("cert_sha256") or "").lower(),
            clean_scope,
            lines_json,
            eff_dir,
            status,
            stamp,
            max(0, int(latency_ms or 0)),
            int(ex_dict.get("created_at") or stamp),
            stamp,
        ),
    )
    invalidate_overview_cache()
    return _serialize_peer_row(one(db, "SELECT * FROM peer_hosts WHERE id=?", (pid,)))


def remove_peer_host(store: Store, peer_id: str, *, revoke_inbound_sessions: bool = True) -> dict[str, Any]:
    pid = str(peer_id or "").strip()
    if not pid:
        raise Problem("缺少对端设备 ID")
    with store.tx() as db:
        row = db.execute("SELECT * FROM peer_hosts WHERE id=?", (pid,)).fetchone()
        db.execute("DELETE FROM peer_hosts WHERE id=?", (pid,))
        revoked_sessions = 0
        if revoke_inbound_sessions:
            toks = [r[0] for r in db.execute("SELECT token FROM session_meta WHERE peer_device_id=?", (pid,)).fetchall()]
            for th in toks:
                revoked_sessions += db.execute("DELETE FROM sessions WHERE token=?", (th,)).rowcount
                db.execute("DELETE FROM session_meta WHERE token=?", (th,))
    delete_peer_token(store.root, pid)
    _PEER_ETAG_CACHE.pop(pid, None)
    _PEER_LAST_SUCCESS.pop(pid, None)
    invalidate_overview_cache()
    return {"ok": True, "removed": bool(row), "id": pid, "revoked_inbound_sessions": revoked_sessions}


def _ordered_channels_for_dict(info: dict[str, Any]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for ch, key in (("lan", "lan_url"), ("remote", "remote_url"), ("relay", "relay_url")):
        u = str(info.get(key) or "").strip().rstrip("/")
        if u and u not in seen:
            seen.add(u)
            out.append((ch, u))
    return out


def pair_with_remote_peer(
    store: Store,
    payload: dict[str, Any],
    *,
    local_terminal_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Pair this computer with a remote computer outside `store.tx()`, optionally offering 1-step mutual pairing."""
    parsed = parse_pair_input(payload)
    local_ident = device_identity.get_device_identity(store.root)
    want_mutual = bool(payload.get("bidirectional", True))
    rec_scope = str(payload.get("reciprocal_scope") or "full").strip().lower()
    rec_lines = payload.get("reciprocal_lines") if isinstance(payload.get("reciprocal_lines"), list) else []

    reciprocal_offer: dict[str, Any] | None = None
    if want_mutual and local_terminal_info:
        loc_lan = str(local_terminal_info.get("lan_url") or "").strip()
        loc_rem = str(local_terminal_info.get("remote_url") or "").strip()
        loc_rel = str(local_terminal_info.get("relay_url") or "").strip()
        if loc_lan or loc_rem or loc_rel:
            with store.tx() as db:
                issued = device_identity.issue_scoped_pair_code(
                    db,
                    lifetime=120,
                    access_scope=rec_scope if rec_scope in ("full", "lines") else "full",
                    allowed_lines=rec_lines,
                    allow_reciprocal=False,
                    label=f"双向互配:{parsed['name'] or '对端电脑'}"[:64],
                )
            reciprocal_offer = {
                "code": issued["code"],
                "device_id": local_ident["device_id"],
                "device_name": local_ident["display_name"],
                "platform": local_ident["platform"],
                "lan_url": loc_lan,
                "remote_url": loc_rem,
                "relay_url": loc_rel,
                "cert_sha256": str(local_terminal_info.get("lan_cert_sha256") or "").strip().lower(),
            }

    channels = _ordered_channels_for_dict(parsed)
    last_err: Exception | None = None
    resp_data: dict[str, Any] | None = None
    verified_fp = parsed["cert_sha256"]
    latency_ms = 0
    for ch, base_u in channels:
        t0 = time.monotonic()
        try:
            req_body: dict[str, Any] = {
                "code": parsed["code"],
                "client_kind": "desktop_peer",
                "device_id": local_ident["device_id"],
                "device_name": local_ident["display_name"],
                "platform": local_ident["platform"],
            }
            if reciprocal_offer:
                req_body["reciprocal_offer"] = reciprocal_offer
            status, body, _, fp_used = _peer_json_request(
                base_u,
                channel=ch,
                method="POST",
                subpath="/api/pair",
                cert_sha256=parsed["cert_sha256"],
                json_body=req_body,
                timeout=8.0,
            )
            latency_ms = int((time.monotonic() - t0) * 1000)
            if status == 200 and body.get("ok") and body.get("token"):
                resp_data = body
                if fp_used:
                    verified_fp = fp_used
                break
            err_msg = str(body.get("error") or f"HTTP {status}")
            if status == 403 and "配对码" in err_msg:
                raise Problem(err_msg, 403)
            last_err = Problem(err_msg, status if 400 <= status < 600 else 502)
        except Problem as exc:
            if exc.status == 403 and "配对码" in str(exc):
                raise
            if "中间人攻击" in str(exc) or "根证书指纹" in str(exc):
                raise
            last_err = exc

    if resp_data is None:
        if last_err is not None:
            raise last_err if isinstance(last_err, Problem) else Problem(str(last_err), 502)
        raise Problem("无法连接到对端电脑完成配对", 502)

    term = resp_data.get("terminal") if isinstance(resp_data.get("terminal"), dict) else {}
    remote_dev_id = str(resp_data.get("device_id") or term.get("device_id") or "").strip()
    if not remote_dev_id:
        raise Problem("对端版本过旧（未返回 device_id），请先将对端升级至 Veeco v0.5.0+", 409)
    if remote_dev_id == local_ident["device_id"]:
        raise Problem("禁止将当前本机与自身配对", 400)

    remote_name = str(parsed["name"] or resp_data.get("device_name") or term.get("device_name") or term.get("hostname") or remote_dev_id)
    remote_plat = str(term.get("platform") or "")
    term_lan = str(term.get("lan_url") or "").strip() if term.get("lan_listening") else ""
    term_rem = str(term.get("remote_url") or "").strip() if term.get("remote_kind") != "relay" else ""
    term_rel = str(term.get("relay_url") or "").strip() if term.get("relay_connected") else ""
    adv_lan = str(parsed["lan_url"] or term_lan).strip()
    adv_rem = str(parsed["remote_url"] or term_rem).strip()
    adv_rel = str(parsed["relay_url"] or term_rel).strip()
    # Validate advertised URLs before storing; ignore any malformed advertised endpoint (`P0-5`)
    safe_lan = ""
    safe_rem = ""
    safe_rel = ""
    for cand_ch, cand_u, setter in (("lan", adv_lan, "lan"), ("remote", adv_rem, "rem"), ("relay", adv_rel, "rel")):
        if not cand_u:
            continue
        try:
            v_u = validate_peer_endpoint_url(cand_u, channel=cand_ch)
            if setter == "lan":
                safe_lan = v_u
            elif setter == "rem":
                safe_rem = v_u
            else:
                safe_rel = v_u
        except Problem:
            pass

    adv_fp = str(verified_fp or term.get("lan_cert_sha256") or "").strip().lower()
    grant_scope = str(resp_data.get("access_scope") or "full").strip().lower()
    grant_lines = resp_data.get("allowed_lines") if isinstance(resp_data.get("allowed_lines"), list) else []
    mutual_done = bool(resp_data.get("reciprocal_paired"))

    set_peer_token(store.root, remote_dev_id, str(resp_data["token"]))
    with store.tx() as db:
        peer_rec = upsert_peer_host(
            db,
            peer_id=remote_dev_id,
            name=remote_name,
            platform=remote_plat,
            lan_url=safe_lan,
            remote_url=safe_rem,
            relay_url=safe_rel,
            cert_sha256=adv_fp,
            access_scope=grant_scope,
            allowed_lines=grant_lines,
            paired_direction="mutual" if mutual_done else "outbound",
            status="online",
            latency_ms=latency_ms,
        )
    return {"ok": True, "peer": peer_rec, "reciprocal_paired": mutual_done}


def accept_reciprocal_offer(store: Store, offer: dict[str, Any]) -> bool:
    """Redeem an inbound `reciprocal_offer` OUTSIDE `store.tx()` ONLY when local consumed code allowed it (`P0-5`)."""
    if not isinstance(offer, dict):
        return False
    code = str(offer.get("code") or "").strip()
    remote_id = str(offer.get("device_id") or "").strip()
    local_ident = device_identity.get_device_identity(store.root)
    if not code or not remote_id or remote_id == local_ident["device_id"]:
        return False

    safe_eps: dict[str, str] = {"lan_url": "", "remote_url": "", "relay_url": ""}
    for ch, key in (("lan", "lan_url"), ("remote", "remote_url"), ("relay", "relay_url")):
        raw_u = str(offer.get(key) or "").strip()
        if raw_u:
            try:
                safe_eps[key] = validate_peer_endpoint_url(raw_u, channel=ch)
            except Problem:
                pass
    channels = _ordered_channels_for_dict(safe_eps)
    if not channels:
        return False

    fp_hint = str(offer.get("cert_sha256") or "").strip().lower()
    for ch, base_u in channels:
        t0 = time.monotonic()
        try:
            status, body, _, fp_used = _peer_json_request(
                base_u,
                channel=ch,
                method="POST",
                subpath="/api/pair",
                cert_sha256=fp_hint,
                json_body={
                    "code": code,
                    "client_kind": "desktop_peer",
                    "device_id": local_ident["device_id"],
                    "device_name": local_ident["display_name"],
                    "platform": local_ident["platform"],
                },
                timeout=5.0,
            )
            if status == 200 and body.get("ok") and body.get("token"):
                got_id = str(body.get("device_id") or remote_id).strip()
                if got_id == local_ident["device_id"]:
                    return False
                set_peer_token(store.root, got_id, str(body["token"]))
                with store.tx() as db:
                    upsert_peer_host(
                        db,
                        peer_id=got_id,
                        name=str(offer.get("device_name") or body.get("device_name") or got_id),
                        platform=str(offer.get("platform") or ""),
                        lan_url=safe_eps["lan_url"],
                        remote_url=safe_eps["remote_url"],
                        relay_url=safe_eps["relay_url"],
                        cert_sha256=fp_used or fp_hint,
                        access_scope=str(body.get("access_scope") or "full"),
                        allowed_lines=body.get("allowed_lines") if isinstance(body.get("allowed_lines"), list) else [],
                        paired_direction="mutual",
                        status="online",
                        latency_ms=int((time.monotonic() - t0) * 1000),
                    )
                return True
        except Exception:
            continue
    return False


# ── Aggregated Multi-Peer Overview (`M2` Action Deck) ────────────────────────

def _extract_peer_attention_items(peer: dict[str, Any], snap: dict[str, Any]) -> dict[str, Any]:
    pid = peer["id"]
    pname = peer["name"]
    cands = snap.get("candidates") if isinstance(snap.get("candidates"), list) else []
    tasks = snap.get("tasks") if isinstance(snap.get("tasks"), list) else []

    running_cnt = 0
    review_cnt = 0
    items: list[dict[str, Any]] = []

    for c in cands:
        if not isinstance(c, dict) or c.get("archived_at"):
            continue
        items.append({
            "peer_id": pid,
            "peer_name": pname,
            "kind": "candidate",
            "id": str(c.get("id") or ""),
            "line": str(c.get("line") or "personal"),
            "title": str(c.get("title") or "待确认交办"),
            "flow": str(c.get("flow") or "brief"),
            "version": int(c.get("version") or 1),
            "updated": int(c.get("created") or 0),
            "badge": "待确认启动",
        })

    for t in tasks:
        if not isinstance(t, dict) or t.get("archived_at"):
            continue
        st = str(t.get("status") or "")
        if st in ("running", "queued", "publishing", "remote"):
            running_cnt += 1
        elif st == "waiting":
            pq = t.get("pending_question") if isinstance(t.get("pending_question"), dict) else None
            items.append({
                "peer_id": pid,
                "peer_name": pname,
                "kind": "question" if pq else "waiting",
                "id": str(t.get("id") or ""),
                "line": str(t.get("line") or "personal"),
                "title": str(t.get("title") or ""),
                "question": str((pq or {}).get("question") or t.get("reason") or "等待确认"),
                "options": (pq or {}).get("options") or [],
                "question_kind": str((pq or {}).get("kind") or "question"),
                "domain": str((pq or {}).get("domain") or ""),
                "revision": int(t.get("revision") or 0),
                "updated": int(t.get("updated") or 0),
                "badge": "待回答提问" if pq else "等待处理",
            })
        elif st == "blocked":
            to_info = t.get("takeover") if isinstance(t.get("takeover"), dict) else None
            pq = t.get("pending_question") if isinstance(t.get("pending_question"), dict) else None
            items.append({
                "peer_id": pid,
                "peer_name": pname,
                "kind": "takeover" if to_info else "blocked",
                "id": str(t.get("id") or ""),
                "line": str(t.get("line") or "personal"),
                "title": str(t.get("title") or ""),
                "reason": str((to_info or {}).get("reason") or (pq or {}).get("question") or t.get("reason") or "任务受阻"),
                "options": (pq or {}).get("options") or [],
                "revision": int(t.get("revision") or 0),
                "updated": int(t.get("updated") or 0),
                "badge": "需浏览器接管" if to_info else "受阻待拍板",
            })
        elif st == "done" and not t.get("acked_at"):
            review_cnt += 1

    items.sort(key=lambda x: int(x.get("updated") or 0), reverse=True)
    return {
        "running_count": running_cnt,
        "review_count": review_cnt,
        "attention_count": len(items),
        "attention_items": items[:20],
    }


def _poll_one_peer_summary(store: Store, peer: dict[str, Any]) -> dict[str, Any]:
    pid = peer["id"]
    tok = get_peer_token(store.root, pid)
    if not tok:
        return {
            **peer,
            "status": "unauthorized",
            "active_channel": "",
            "running_count": 0,
            "review_count": 0,
            "attention_count": 0,
            "attention_items": [],
        }
    channels = _ordered_channels_for_dict(peer)
    cached_etag, cached_snap = _PEER_ETAG_CACHE.get(pid, ("", {}))
    extra = {"If-None-Match": cached_etag} if cached_etag and cached_snap else {}

    errors = set()
    for ch, base_u in channels:
        t0 = time.monotonic()
        try:
            status, body, resp_hdrs, _ = _peer_json_request(
                base_u, channel=ch, method="GET", subpath="/api/state?scope=mobile&lite=1",
                cert_sha256=peer["cert_sha256"], token=tok, extra_headers=extra,
                timeout=2.5 if ch == "lan" else 4.5,
            )
            lat = int((time.monotonic() - t0) * 1000)
            if status == 304 and cached_snap:
                snap = cached_snap
            elif status == 200 and isinstance(body.get("tasks"), list):
                snap = body
                new_etag = str(resp_hdrs.get("etag") or "").strip()
                _PEER_ETAG_CACHE[pid] = (new_etag, snap)
            elif status in (401, 403):
                errors.add("unauthorized")
                continue
            else:
                # HTTP failures or a malformed/partial response aren't an offline device.
                errors.add("timeout" if status in (408, 504) else "unavailable")
                continue
            stamp = now()
            _PEER_LAST_SUCCESS[pid] = stamp
            summary = _extract_peer_attention_items(peer, snap)
            return {
                **peer, "status": "online", "active_channel": ch,
                "last_latency_ms": lat, "last_success_at": stamp, "checked_at": stamp,
                **summary,
            }
        except (TimeoutError, socket.timeout):
            errors.add("timeout")
        except (ssl.SSLError, Problem):
            errors.add("unavailable")
        except OSError:
            errors.add("unreachable")
        except Exception:
            errors.add("unavailable")

    # Only report what the probe knows. A timeout, a failed authentication,
    # and an unreachable service do not prove that the remote computer is off.
    state = next((e for e in ("unauthorized", "timeout", "unavailable", "unreachable") if e in errors), "unknown")
    return {
        **peer, "status": state, "active_channel": "",
        "last_success_at": _PEER_LAST_SUCCESS.get(pid, 0), "checked_at": now(),
        "running_count": 0, "review_count": 0, "attention_count": 0, "attention_items": [],
    }


def get_peers_overview(store: Store, *, force: bool = False) -> dict[str, Any]:
    """Return all paired peer computers with live reachability, latency, and aggregated attention cards."""
    global _OVERVIEW_CACHE
    now_m = time.monotonic()
    if not force:
        with _OVERVIEW_LOCK:
            exp, cached = _OVERVIEW_CACHE
            if exp > now_m and cached:
                return cached

    with store.read() as db:
        peers_list = list_peers(db)
    local_ident = device_identity.get_device_identity(store.root)
    if not peers_list:
        empty_res = {
            "self": local_ident,
            "peers": [],
            "attention_items": [],
            "total_attention": 0,
            "online_count": 0,
        }
        with _OVERVIEW_LOCK:
            _OVERVIEW_CACHE = (now_m + 3.0, empty_res)
        return empty_res

    with ThreadPoolExecutor(max_workers=min(4, len(peers_list))) as pool:
        enriched = list(pool.map(lambda p: _poll_one_peer_summary(store, p), peers_list))

    all_items: list[dict[str, Any]] = []
    online_cnt = 0
    for ep in enriched:
        if ep["status"] == "online":
            online_cnt += 1
        all_items.extend(ep.get("attention_items") or [])
    all_items.sort(key=lambda x: int(x.get("updated") or 0), reverse=True)

    res = {
        "self": local_ident,
        "peers": enriched,
        "attention_items": all_items[:40],
        "total_attention": sum(int(ep.get("attention_count") or 0) for ep in enriched),
        "online_count": online_cnt,
    }
    with _OVERVIEW_LOCK:
        _OVERVIEW_CACHE = (time.monotonic() + 3.0, res)
    return res


# ── Zero-Redirect Streaming, Media & JSON Reverse Proxy (`P0-5`, `P1-1`) ─────

def is_blocked_peer_proxy_subpath(subpath: str) -> bool:
    clean = urlsplit(str(subpath or "/")).path or "/"
    if clean.startswith("/api/peers/"):
        return True
    if gateway_proxy.is_blocked_remote_path(clean):
        return True
    if clean == "/health" or clean.startswith("/api/"):
        return False
    return True


def proxy_peer_request(
    store: Store,
    handler_obj,
    peer_id: str,
    subpath_with_query: str,
    *,
    method: str = "GET",
    media_token_only: bool = False,
) -> None:
    """Proxy a local Computer A UI request to paired Computer B over verified HTTPS (`P0-5`, `P1-1`)."""
    pid = str(peer_id or "").strip()
    target_subpath = "/" + str(subpath_with_query or "").lstrip("/")
    clean_path = urlsplit(target_subpath).path or "/"
    if is_blocked_peer_proxy_subpath(clean_path):
        handler_obj.reply(403, {"error": "禁止通过跨端代理访问该宿主本地专享或递归代理接口"})
        return

    verb = str(method or "GET").upper()
    if media_token_only and verb not in ("GET", "HEAD"):
        handler_obj.reply(403, {"error": "媒体预览令牌仅允许 GET/HEAD 读取"})
        return

    with store.read() as db:
        row = db.execute("SELECT * FROM peer_hosts WHERE id=?", (pid,)).fetchone()
    if not row:
        handler_obj.reply(404, {"error": "未找到该已配对电脑"})
        return
    peer = _serialize_peer_row(dict(row))
    tok = get_peer_token(store.root, pid)
    if not tok:
        handler_obj.reply(401, {"error": "对端电脑访问令牌不存在或已移除，请重新配对"})
        return

    channels = _ordered_channels_for_dict(peer)
    if not channels:
        handler_obj.reply(502, {"error": "对端电脑未配置可用的连接地址"})
        return

    is_upload = clean_path in ("/api/office/upload", "/api/artifact/upload")
    is_html_preview = clean_path.startswith("/api/artifact/") and clean_path.endswith("/html-preview")
    max_body = 135 * 1024 * 1024 if is_upload else 4 * 1024 * 1024
    req_body = b""
    if verb in ("POST", "PUT", "PATCH", "DELETE"):
        try:
            clen = int(handler_obj.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            clen = 0
        if clen > max_body:
            handler_obj.reply(413, {"error": "跨端请求体超出大小上限"})
            return
        if clen > 0:
            req_body = handler_obj.rfile.read(clen)
            handler_obj._body_consumed = True

    is_stream = (
        (clean_path.startswith("/api/task/") and clean_path.endswith("/stream"))
        or (clean_path.startswith("/api/bot/matters/") and clean_path.endswith("/graph-stream"))
        or clean_path.startswith("/api/browser/stream/")
    )

    fwd_headers: dict[str, str] = {}
    for k, v in handler_obj.headers.items():
        kl = str(k or "").strip().lower()
        if not kl or kl in _STRIP_REQ_HEADERS or kl.startswith("sec-fetch-"):
            continue
        if (is_stream or is_html_preview) and kl == "accept-encoding":
            continue
        fwd_headers[str(k)] = str(v)
    if is_html_preview:
        fwd_headers["Accept-Encoding"] = "identity"
    fwd_headers["Authorization"] = f"Bearer {tok}"
    fwd_headers["Cookie"] = f"apliot={tok}"
    fwd_headers["X-Veeco-Remote-Gateway"] = "1"
    fwd_headers["X-Veeco-Peer-Proxy"] = "1"
    if media_token_only:
        fwd_headers["X-Veeco-Media-Token-Only"] = "1"
    fwd_headers["Connection"] = "close"
    if verb in ("POST", "PUT", "PATCH") or req_body:
        fwd_headers["Content-Length"] = str(len(req_body))

    req_timeout = (
        300.0
        if (
            is_upload
            or clean_path.startswith("/api/office/upload/")
            or clean_path.startswith("/api/artifact/")
            or clean_path.startswith("/api/agent/chat")
            or clean_path.startswith("/api/goal/propose")
        )
        else 45.0
    )

    last_err: Exception | None = None
    for idx_ch, (ch, base_u) in enumerate(channels):
        has_fallback = idx_ch < (len(channels) - 1)
        conn: http.client.HTTPSConnection | None = None
        try:
            conn_timeout = 2.5 if ch == "lan" else 6.0
            conn, prefix, _ = _open_peer_https_connection(
                base_u,
                channel=ch,
                cert_sha256=peer["cert_sha256"],
                timeout=conn_timeout,
            )
            conn.connect()
            if conn.sock is not None:
                try:
                    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    conn.sock.settimeout(None if is_stream else req_timeout)
                except OSError:
                    pass

            conn.putrequest(verb, f"{prefix}{target_subpath}", skip_host=False, skip_accept_encoding=True)
            for hk, hv in fwd_headers.items():
                conn.putheader(hk, hv)
            conn.endheaders()
            if req_body:
                conn.send(req_body)

            resp = conn.getresponse()
            status = int(resp.status)
            if 300 <= status < 400 and status != 304:
                raise Problem(f"对端返回不安全重定向（HTTP {status}），已阻断", 502)
            if has_fallback and status in (502, 503, 504):
                conn.close()
                conn = None
                continue
            if has_fallback and status in (401, 403) and ch != "lan":
                # E.g. Tailscale gateway layer rejected before reaching Veeco; try Relay fallback (`P2-2`)
                conn.close()
                conn = None
                continue

            if verb.startswith("POST") and 200 <= status < 300:
                invalidate_overview_cache()

            ctype = str(resp.getheader("Content-Type") or "application/octet-stream")
            ctype_base = ctype.split(";", 1)[0].strip().lower()
            if media_token_only and 200 <= status < 300:
                from . import artifacts as _art_proxy
                if not _art_proxy.is_inline_media_or_image_mime(ctype_base):
                    handler_obj.reply(403, {"error": "媒体预览令牌拒绝非媒体响应"})
                    return
            is_sse = is_stream or ("text/event-stream" in ctype.lower())
            if (
                is_html_preview
                and status == 200
                and str(resp.getheader("X-Veeco-Html-Preview") or "").strip() == "1"
                and "text/html" in ctype.lower()
            ):
                from . import html_preview as _hp_proxy
                raw_html = resp.read(2_500_000)
                rewritten = _hp_proxy.rewrite_proxied_html_preview(
                    raw_html,
                    store_root=store.root,
                    peer_id=pid,
                )
                eff_sec = bool(getattr(handler_obj, "_req_flags", lambda: (False, False))()[0])
                csp_val = _hp_proxy.build_html_preview_csp(handler_obj, store.root, secure=eff_sec)
                handler_obj.send_response(200)
                handler_obj.send_header("Content-Type", "text/html; charset=utf-8")
                handler_obj.send_header("Content-Length", str(len(rewritten)))
                handler_obj.send_header("Cache-Control", "no-store")
                handler_obj.send_header("Content-Security-Policy", csp_val)
                handler_obj.send_header("X-Veeco-Html-Preview", "1")
                handler_obj.send_header("X-Content-Type-Options", "nosniff")
                handler_obj.send_header("Referrer-Policy", "no-referrer")
                handler_obj.send_header("X-Veeco-Proxied-Peer", pid)
                handler_obj.send_header("X-Veeco-Proxied-Channel", ch)
                handler_obj.end_headers()
                if verb != "HEAD" and rewritten:
                    handler_obj.wfile.write(rewritten)
                return

            handler_obj.send_response(status)
            has_cache_ctl = False
            sent_clen = False
            for rk, rv in resp.getheaders():
                rkl = str(rk or "").strip().lower()
                if not rkl or rkl in _STRIP_RESP_HEADERS:
                    continue
                if rkl == "cache-control":
                    has_cache_ctl = True
                if is_sse and rkl == "content-length":
                    continue
                if rkl == "content-length":
                    sent_clen = True
                handler_obj.send_header(rk, rv)
            if not has_cache_ctl:
                handler_obj.send_header("Cache-Control", "no-cache" if is_sse else "no-store")
            # The proxy deliberately drops upstream CSP for JSON/UI responses.
            # A raw artifact, however, must retain a sandbox at this origin.
            if clean_path.startswith("/api/artifact/") and clean_path.endswith("/raw"):
                handler_obj.send_header("Content-Security-Policy", "sandbox")
            handler_obj.send_header("X-Content-Type-Options", "nosniff")
            handler_obj.send_header("Referrer-Policy", "no-referrer")
            handler_obj.send_header("X-Veeco-Proxied-Peer", pid)
            handler_obj.send_header("X-Veeco-Proxied-Channel", ch)

            if verb == "HEAD" or status in (204, 304):
                if not sent_clen and status != 304:
                    handler_obj.send_header("Content-Length", "0")
                handler_obj.end_headers()
                return

            if is_sse:
                handler_obj.close_connection = True
                handler_obj.end_headers()
                handler_obj.wfile.flush()
                raw_fp = getattr(resp, "fp", None)
                while True:
                    chunk = raw_fp.read1(16384) if (raw_fp is not None and hasattr(raw_fp, "read1")) else resp.read(4096)
                    if not chunk:
                        break
                    handler_obj.wfile.write(chunk)
                    handler_obj.wfile.flush()
                return

            if not sent_clen:
                # Buffer bounded payload when upstream used chunked transfer-encoding so HTTP/1.1 framing stays exact
                buffered = resp.read(max_body)
                handler_obj.send_header("Content-Length", str(len(buffered)))
                handler_obj.end_headers()
                if buffered:
                    handler_obj.wfile.write(buffered)
                return

            handler_obj.end_headers()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                handler_obj.wfile.write(chunk)
            return
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            last_err = exc
            if isinstance(exc, Problem) and ("中间人攻击" in str(exc) or "根证书指纹" in str(exc)):
                break
            continue
        finally:
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass

    if isinstance(last_err, Problem):
        handler_obj.reply(last_err.status, {"error": str(last_err)})
    else:
        handler_obj.reply(502, {"error": f"对端电脑「{peer['name']}」当前离线或不可达：{last_err or '连接超时'}"})
