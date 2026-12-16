"""Hardened Cloudflare Tunnel local portal for phone access without VPN apps.

All business data stays on the local Mac. Unauthenticated public traffic can only
reach static assets and POST /api/pair (rate-limited per client IP and requiring a
short-lived, single-use high-entropy pair code generated on this Mac).
"""
from __future__ import annotations

import argparse
import json
import os
import plistlib
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from app import DEFAULT_DATA, make_pair
from workbench import gateway_proxy
from workbench.bot_avatar_assets import CLOSEUP_ASSET_PATHS
from workbench.server import handler
from workbench.store import Store

PORT = 8768
CORE_UPSTREAM_URL = "http://127.0.0.1:8765"
CF_DIR = Path.home() / "Library/Application Support/Apliot/Cloudflare"
TOKEN_FILE = CF_DIR / "tunnel.token"
CONFIG_FILE = CF_DIR / "config.json"
CLOUDFLARED = Path("/opt/homebrew/bin/cloudflared")
PORTAL_LABEL = "local.apliot.cfportal"
TUNNEL_LABEL = "local.apliot.cloudflared"
ROOT = Path(__file__).resolve().parent

ALLOWED_STATIC = frozenset(
    (
        "/",
        "/i18n.js",
        "/app.js",
        "/views.js",
        "/a2ui.js",
        "/agent.js",
        "/sprites.js",
        "/office_skins.js",
        "/office.js",
        "/browser_live.js",
        "/native_bridge.js",
        "/mobile_codex.js",
        "/onboarding.js",
        "/slash_plan.js",
        "/skills.js",
        "/schema_form.js",
        "/my_workflows.js",
        "/workflow_hub.js",
        "/team.js",
        "/bot_graph.js",
        "/bot_goals.js",
        "/goal_reporting.js",
        "/goal_chat.js","/goal_journey.js","/goal_canvas.js",
        "/bot.js",
        "/debug_panel.js",
        "/app_update.js",
        "/app_update.css",
        "/app.css",
        "/manifest.json",
        "/favicon.png",
        "/icon-180.png",
        "/icon-192.png",
        "/icon-512.png",
    )
) | CLOSEUP_ASSET_PATHS


class _PairRateLimiter:
    """Sliding-window brute-force limiter for POST /api/pair keyed by client IP."""

    def __init__(self, max_failures: int = 5, window_sec: int = 900):
        self.max_failures = max_failures
        self.window_sec = window_sec
        self._lock = threading.Lock()
        self._fails: dict[str, deque[float]] = {}

    def _prune(self, ip: str, now_ts: float) -> deque[float]:
        dq = self._fails.get(ip)
        if dq is None:
            dq = deque()
            self._fails[ip] = dq
        cutoff = now_ts - self.window_sec
        while dq and dq[0] < cutoff:
            dq.popleft()
        return dq

    def is_blocked(self, ip: str) -> bool:
        now_ts = time.monotonic()
        with self._lock:
            dq = self._prune(ip, now_ts)
            return len(dq) >= self.max_failures

    def record_failure(self, ip: str) -> None:
        now_ts = time.monotonic()
        with self._lock:
            dq = self._prune(ip, now_ts)
            dq.append(now_ts)

    def reset(self, ip: str) -> None:
        with self._lock:
            self._fails.pop(ip, None)


def load_config() -> dict:
    if not CONFIG_FILE.is_file():
        return {}
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(hostname: str, *, access_aud: str = "", access_team: str = "", owner_email: str = "") -> dict:
    clean_host = str(hostname or "").strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
    if not clean_host or "." not in clean_host:
        raise ValueError("无效的 Cloudflare 域名")
    CF_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    cfg = {
        "hostname": clean_host,
        "url": f"https://{clean_host}",
        "access_aud": str(access_aud or "").strip(),
        "access_team": str(access_team or "").strip(),
        "owner_email": str(owner_email or "").strip().lower(),
    }
    tmp = CF_DIR / ".config.json.tmp"
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(CONFIG_FILE)
    _write_runtime_remote_url(cfg["url"])
    return cfg


def _write_runtime_remote_url(url: str) -> None:
    try:
        DEFAULT_DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
        target = DEFAULT_DATA / "remote-url"
        tmp = DEFAULT_DATA / ".remote-url.tmp"
        tmp.write_text(url.strip() + "\n", encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(target)
    except OSError:
        pass


def cloudflare_handler(
    store: Store,
    allowed_host: str,
    *,
    rate_limiter: _PairRateLimiter | None = None,
    upstream_url: str | None = None,
):
    clean_host = str(allowed_host or "").strip().lower()
    if not clean_host:
        raise ValueError("需要指定允许访问的公网域名")
    limiter = rate_limiter or _PairRateLimiter()
    base = handler(store, secure=True, local_desktop=False)

    class CloudflarePortalHandler(base):
        timeout = 30

        def _client_ip(self) -> str:
            cf_ip = str(self.headers.get("CF-Connecting-IP") or "").strip()
            if cf_ip:
                return cf_ip[:64]
            return str(self.client_address[0] if self.client_address else "unknown")

        def _forward_or_local(self, post: bool) -> int | None:
            if upstream_url:
                proxied = gateway_proxy.proxy_request(
                    self,
                    upstream_url,
                    method="POST" if post else "GET",
                )
                if proxied is not None:
                    return proxied
            status_box = {"code": 200}
            orig_reply = self.reply

            def _tracked_reply(code, *args, **kwargs):
                status_box["code"] = int(code)
                return orig_reply(code, *args, **kwargs)

            self.reply = _tracked_reply
            try:
                super().dispatch(post)
            finally:
                self.reply = orig_reply
            return status_box["code"]

        def dispatch(self, post: bool):
            req_host = str(self.headers.get("Host") or "").strip().lower().split(":")[0]
            if req_host != clean_host:
                self.reply(403, {"error": "非法 Host 访问"})
                return

            path = urlsplit(self.path).path
            if path == "/health":
                # Minimal health check without leaking subsystem or local host details
                from workbench import app_update, device_identity
                ident = device_identity.get_device_identity(store.root)
                self.reply(200, {
                    "ok": True,
                    "version": app_update.current_version(),
                    "remote_gateway": True,
                    "device_id": ident["device_id"],
                    "device_name": ident["display_name"],
                })
                return

            if gateway_proxy.is_blocked_remote_path(path):
                self.reply(404, {"error": "手机入口无此资源"})
                return

            is_vendor_svg = (
                path.startswith("/icons/vendors/")
                and path.endswith(".svg")
                and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in path[len("/icons/vendors/") : -4])
            )
            if not (path in ALLOWED_STATIC or is_vendor_svg or path.startswith("/api/")):
                self.reply(404, {"error": "手机入口无此资源"})
                return

            if post and self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.reply(403, {"error": "需要同源操作"})
                return

            if post and path == "/api/pair":
                ip = self._client_ip()
                if limiter.is_blocked(ip):
                    self.reply(429, {"error": "配对失败次数过多，请 15 分钟后重试"})
                    return
                code = self._forward_or_local(post)
                if code is not None and 200 <= code < 300:
                    limiter.reset(ip)
                elif code in (400, 401, 403):
                    limiter.record_failure(ip)
                return

            self._forward_or_local(post)

        def do_HEAD(self):
            req_host = str(self.headers.get("Host") or "").strip().lower().split(":")[0]
            if req_host != clean_host:
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            path = urlsplit(self.path).path
            if gateway_proxy.is_blocked_remote_path(path) or not (path in ALLOWED_STATIC or path.startswith("/api/")):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if upstream_url:
                proxied = gateway_proxy.proxy_request(self, upstream_url, method="HEAD")
                if proxied is not None:
                    return
            super().do_HEAD()

        def end_headers(self):
            self.send_header("Strict-Transport-Security", "max-age=31536000")
            self.send_header("X-Robots-Tag", "noindex, nofollow, noarchive")
            super().end_headers()

    return CloudflarePortalHandler


def _install_launch_agent(label: str, settings: dict) -> None:
    CF_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path.home() / "Library/LaunchAgents"
    folder.mkdir(exist_ok=True)
    plist_file = folder / f"{label}.plist"
    content = plistlib.dumps(settings)
    plist_file.write_bytes(content)
    plist_file.chmod(0o600)
    svc = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{svc}/{label}"], capture_output=True)
    subprocess.run(["launchctl", "bootstrap", svc, str(plist_file)], check=True)


def install_services() -> None:
    cfg = load_config()
    if not cfg.get("hostname"):
        raise RuntimeError("请先配置 Cloudflare 域名")
    if not TOKEN_FILE.is_file():
        raise RuntimeError(f"未找到 Tunnel 凭据文件：{TOKEN_FILE}")
    if not CLOUDFLARED.is_file():
        raise RuntimeError(f"未找到 cloudflared：{CLOUDFLARED}")

    portal_settings = {
        "Label": PORTAL_LABEL,
        "ProgramArguments": [sys.executable, str(ROOT / "cf_tunnel.py"), "serve"],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 15,
        "Umask": 0o077,
        "EnvironmentVariables": {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONUNBUFFERED": "1"},
        "StandardOutPath": str(CF_DIR / "portal.log"),
        "StandardErrorPath": str(CF_DIR / "portal.log"),
    }
    tunnel_settings = {
        "Label": TUNNEL_LABEL,
        "ProgramArguments": [sys.executable, str(ROOT / "cf_tunnel.py"), "run-connector"],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 15,
        "Umask": 0o077,
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "PYTHONUNBUFFERED": "1"},
        "StandardOutPath": str(CF_DIR / "cloudflared.log"),
        "StandardErrorPath": str(CF_DIR / "cloudflared.log"),
    }
    _install_launch_agent(PORTAL_LABEL, portal_settings)
    _install_launch_agent(TUNNEL_LABEL, tunnel_settings)


_EDGE_STALL_MARKERS = (
    "TLS handshake with edge error",
    "there are no free edge addresses left to resolve to",
    "Unable to establish connection with Cloudflare edge",
)


class _EdgeStallDetector:
    """Detect cloudflared getting wedged on stale proxy/Fake-IP edge caches."""

    def __init__(self, *, threshold: int = 4, min_span_sec: float = 20.0):
        self.threshold = max(1, int(threshold))
        self.min_span_sec = max(0.0, float(min_span_sec))
        self.fail_count = 0
        self.first_fail_ts: float | None = None

    def reset(self) -> None:
        self.fail_count = 0
        self.first_fail_ts = None

    def observe(self, line: str, *, now_ts: float | None = None) -> bool:
        ts = time.monotonic() if now_ts is None else float(now_ts)
        if "Registered tunnel connection" in line:
            self.reset()
            return False
        if any(marker in line for marker in _EDGE_STALL_MARKERS):
            if self.first_fail_ts is None:
                self.first_fail_ts = ts
            self.fail_count += 1
            if self.fail_count >= self.threshold and (ts - self.first_fail_ts) >= self.min_span_sec:
                return True
        return False


def _terminate_child(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
            proc.wait(timeout=3)
        except OSError:
            pass
    except OSError:
        pass


def run_connector() -> None:
    if not CLOUDFLARED.is_file():
        raise RuntimeError(f"未找到 cloudflared：{CLOUDFLARED}")
    if not TOKEN_FILE.is_file():
        raise RuntimeError(f"未找到 Tunnel 凭据文件：{TOKEN_FILE}")
    token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not token:
        raise RuntimeError("Tunnel 凭据为空")
    env = dict(os.environ)
    env["TUNNEL_TOKEN"] = token
    cmd = [str(CLOUDFLARED), "tunnel", "--no-autoupdate", "--protocol", "http2", "run"]

    stop_flag = False
    active_proc: list[subprocess.Popen | None] = [None]

    def _on_signal(_signum, _frame):
        nonlocal stop_flag
        stop_flag = True
        _terminate_child(active_proc[0])

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    backoff = 2.0
    while not stop_flag:
        detector = _EdgeStallDetector(threshold=4, min_span_sec=20.0)
        started_at = time.monotonic()
        stalled = False
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        active_proc[0] = proc
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
                if detector.observe(line):
                    stalled = True
                    print(
                        "[veeco-tunnel] 检测到边缘 TLS/DNS 持续异常（常见于代理 Fake-IP 刷新后缓存失效），正在自动重启 cloudflared…",
                        flush=True,
                    )
                    _terminate_child(proc)
                    break
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            _terminate_child(proc)
        finally:
            active_proc[0] = None

        if stop_flag:
            break
        ran_for = time.monotonic() - started_at
        if stalled or ran_for >= 60.0:
            backoff = 2.0
        time.sleep(backoff)
        if not stalled:
            backoff = min(15.0, backoff * 2.0)


def _core_watch(stop: threading.Event) -> None:
    health = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    child = None
    try:
        while not stop.is_set():
            try:
                with health.open("http://127.0.0.1:8765/health", timeout=2) as resp:
                    healthy = json.load(resp).get("ok") is True
            except (OSError, ValueError):
                healthy = False
            if not healthy and (child is None or child.poll() is not None):
                child = subprocess.Popen([sys.executable, str(ROOT / "app.py"), "serve"])
            stop.wait(10)
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            child.wait(timeout=8)


def serve() -> None:
    cfg = load_config()
    host = str(cfg.get("hostname") or "").strip()
    if not host:
        raise RuntimeError("请先运行 cf_tunnel.py configure --hostname <domain>")
    _write_runtime_remote_url(f"https://{host}")
    stop = threading.Event()
    threading.Thread(target=_core_watch, args=(stop,), daemon=True).start()
    with ThreadingHTTPServer(
        ("127.0.0.1", PORT),
        cloudflare_handler(Store(DEFAULT_DATA), host, upstream_url=CORE_UPSTREAM_URL),
    ) as http:
        print(f"Veeco Cloudflare 手机入口 https://{host} -> 127.0.0.1:{PORT}", flush=True)
        try:
            http.serve_forever()
        finally:
            stop.set()


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("configure", "install", "serve", "run-connector", "pair", "status"))
    parser.add_argument("--hostname", default="")
    args = parser.parse_args()
    if args.command == "configure":
        cfg = save_config(args.hostname)
        print("已保存 Cloudflare 入口配置：", cfg["url"], flush=True)
    elif args.command == "install":
        install_services()
        print("已安装并启动 Cloudflare 后台守护与本地网关", flush=True)
    elif args.command == "serve":
        serve()
    elif args.command == "run-connector":
        run_connector()
    elif args.command == "pair":
        cfg = load_config()
        if not cfg.get("url"):
            raise RuntimeError("请先配置 Cloudflare 域名")
        make_pair(Store(DEFAULT_DATA), cfg["url"])
    else:
        cfg = load_config()
        print(json.dumps({"url": cfg.get("url", ""), "token_ready": TOKEN_FILE.is_file()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
