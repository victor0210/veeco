"""Native iroh QUIC P2P sidecar manager for Veeco Mac host.

Runs `veeco-p2p-helper` as a managed child process that exposes an authenticated
E2EE QUIC endpoint (`veeco/p2p/1`) forwarding verified streams to the local
workbench HTTP server (`127.0.0.1:<port>`).

Security:
- Persistent Ed25519 identity at `<data_root>/p2p_node.key` (mode 0600).
- Fresh per-boot random 32-hex auth_token passed ONLY via stdin (`--auth-stdin`)
  so it never appears in `ps` argv, and disclosed ONLY to authenticated clients.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

DEFAULT_ALPN = "veeco/p2p/1"


def _repo_helper_candidates() -> list[Path]:
    root = Path(__file__).resolve().parent.parent
    return [
        root / "p2p" / "target" / "release" / "veeco-p2p-helper",
        root / "p2p" / "target" / "debug" / "veeco-p2p-helper",
    ]


def ensure_p2p_helper(data_root: Path | None) -> str:
    """Locate `veeco-p2p-helper` in `<data_root>/bin/` or copy from local build output."""
    env_bin = str(os.getenv("VEECO_P2P_HELPER_BIN") or "").strip()
    if env_bin and Path(env_bin).is_file() and os.access(env_bin, os.X_OK):
        return env_bin
    if data_root is not None:
        installed = Path(data_root) / "bin" / "veeco-p2p-helper"
        if installed.is_file() and os.access(installed, os.X_OK):
            return str(installed)
    for cand in _repo_helper_candidates():
        if cand.is_file() and os.access(cand, os.X_OK):
            if data_root is not None:
                try:
                    dst_dir = Path(data_root) / "bin"
                    dst_dir.mkdir(parents=True, exist_ok=True)
                    dst = dst_dir / "veeco-p2p-helper"
                    shutil.copy2(cand, dst)
                    dst.chmod(0o755)
                    return str(dst)
                except OSError:
                    pass
            return str(cand)
    return ""


class P2PTunnelManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._stopping = False
        self._started_once = False
        self._data_root: Path | None = None
        self._target_port: int = 8765
        self._helper_bin: str = ""
        self._auth_token: str = ""
        self._node_id: str = ""
        self._relay_url: str = ""
        self._direct_addrs: list[str] = []
        self._alpn: str = DEFAULT_ALPN
        self._last_error: str = ""
        self._started_at: float = 0.0
        self._restarts: int = 0
        self._generation: int = 0

    def _parse_event_line(self, line: str, gen: int) -> None:
        raw = str(line or "").strip()
        if not raw or not raw.startswith("{"):
            return
        try:
            obj = json.loads(raw)
        except ValueError:
            return
        if not isinstance(obj, dict):
            return
        ev = str(obj.get("event") or "").strip().lower()
        with self._lock:
            if gen != self._generation:
                return
            if ev == "addr":
                nid = str(obj.get("node_id") or "").strip()
                if nid:
                    self._node_id = nid
                rurl = str(obj.get("relay_url") or "").strip()
                self._relay_url = rurl
                addrs = obj.get("direct_addrs")
                if isinstance(addrs, list):
                    self._direct_addrs = [str(a).strip() for a in addrs if str(a).strip()][:24]
                alpn = str(obj.get("alpn") or "").strip()
                if alpn:
                    self._alpn = alpn
                self._last_error = ""
            elif ev == "error":
                self._last_error = str(obj.get("message") or obj.get("error") or "p2p_error")[:200]

    def ensure_started(self, data_root: Path | str, *, target_port: int = 8765) -> dict[str, Any]:
        """Start `veeco-p2p-helper` sidecar asynchronously if binary is present."""
        root = Path(data_root)
        port = max(1, min(65535, int(target_port or 8765)))
        if str(os.getenv("VEECO_P2P_DISABLED") or "").strip().lower() in ("1", "true", "yes"):
            with self._lock:
                self._last_error = "disabled_by_env"
            return self.get_health_status()

        helper = ensure_p2p_helper(root)
        if not helper:
            with self._lock:
                self._data_root = root
                self._target_port = port
                self._helper_bin = ""
                self._last_error = "binary_missing"
            return self.get_health_status()

        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._target_port == port:
                return self.get_health_status()
            self._stopping = False
            self._started_once = True
            self._data_root = root
            self._target_port = port
            self._helper_bin = helper
            self._generation += 1
            gen = self._generation
            if not self._auth_token:
                self._auth_token = secrets.token_hex(16)
            auth_token = self._auth_token
            old_proc = self._proc
            self._proc = None

        if old_proc is not None:
            self._terminate_proc(old_proc)

        threading.Thread(
            target=self._supervise,
            args=(gen, root, port, helper, auth_token),
            name="veeco-p2p-sup",
            daemon=True,
        ).start()
        return self.get_health_status()

    def _supervise(self, gen: int, root: Path, port: int, helper: str, auth_token: str) -> None:
        backoff = 1.0
        key_file = root / "p2p_node.key"
        relay_override = str(os.getenv("VEECO_P2P_RELAY_URL") or "").strip()
        while True:
            with self._lock:
                if self._stopping or gen != self._generation:
                    return
            cmd = [
                helper,
                "--key-file",
                str(key_file),
                "--target",
                f"127.0.0.1:{port}",
                "--auth-stdin",
            ]
            if relay_override:
                cmd += ["--relay-url", relay_override]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                )
            except OSError as exc:
                with self._lock:
                    if gen == self._generation:
                        self._last_error = f"spawn_failed:{exc}"[:160]
                time.sleep(min(backoff, 15.0))
                backoff = min(backoff * 2.0, 15.0)
                continue

            try:
                if proc.stdin is not None:
                    proc.stdin.write(auth_token + "\n")
                    proc.stdin.flush()
                    proc.stdin.close()
            except OSError:
                pass

            with self._lock:
                if self._stopping or gen != self._generation:
                    self._terminate_proc(proc)
                    return
                self._proc = proc
                self._started_at = time.time()
                self._last_error = ""

            started_t = time.monotonic()
            stdout = proc.stdout
            try:
                if stdout is not None:
                    for line in stdout:
                        self._parse_event_line(line, gen)
            except Exception:
                pass

            rc = proc.wait()
            err_tail = ""
            try:
                if proc.stderr is not None:
                    err_tail = proc.stderr.read().strip()[-160:]
            except Exception:
                pass
            with self._lock:
                if self._proc is proc:
                    self._proc = None
                if self._stopping or gen != self._generation:
                    return
                self._restarts += 1
                if err_tail:
                    self._last_error = err_tail
                elif rc != 0:
                    self._last_error = f"exit_{rc}"
            if (time.monotonic() - started_t) > 10.0:
                backoff = 1.0
            time.sleep(min(backoff, 15.0))
            backoff = min(backoff * 2.0, 15.0)

    def _terminate_proc(self, proc: subprocess.Popen | None) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
        except Exception:
            pass
        for s in (proc.stdout, proc.stderr, proc.stdin):
            try:
                if s is not None:
                    s.close()
            except Exception:
                pass

    def stop(self) -> None:
        with self._lock:
            self._stopping = True
            self._generation += 1
            proc = self._proc
            self._proc = None
        self._terminate_proc(proc)

    def get_client_info(self) -> dict[str, Any]:
        """Full authenticated peer signaling info (includes per-boot `auth_token`)."""
        with self._lock:
            alive = self._proc is not None and self._proc.poll() is None
            ready = bool(alive and self._node_id and self._auth_token)
            return {
                "enabled": bool(self._helper_bin) and self._last_error != "disabled_by_env",
                "ready": ready,
                "node_id": self._node_id if ready else "",
                "relay_url": self._relay_url if ready else "",
                "direct_addrs": list(self._direct_addrs) if ready else [],
                "auth_token": self._auth_token if ready else "",
                "alpn": self._alpn,
                "error": "" if ready else self._last_error,
            }

    def get_health_status(self) -> dict[str, Any]:
        """Redacted subsystem status for `/health` (never exposes `auth_token`)."""
        with self._lock:
            alive = self._proc is not None and self._proc.poll() is None
            ready = bool(alive and self._node_id)
            if self._last_error == "disabled_by_env":
                return {"status": "idle", "detail": "disabled"}
            if not self._helper_bin:
                return {"status": "idle", "detail": "binary_missing"}
            if ready:
                short_id = self._node_id[:12]
                detail = f"iroh:{short_id}"
                if self._direct_addrs:
                    detail += f" ({len(self._direct_addrs)} addrs)"
                return {"status": "ok", "detail": detail}
            if alive:
                return {"status": "ok", "detail": "starting"}
            return {"status": "warn" if self._last_error else "idle", "detail": self._last_error or "stopped"}


MANAGER = P2PTunnelManager()
