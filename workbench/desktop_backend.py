"""Serialize packaged desktop launches and hand off only our own idle listener."""
from __future__ import annotations

import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import time

from . import app_update


class LaunchError(Exception):
    pass


def _health(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=1.5)
    try:
        conn.request("GET", "/health")
        response = conn.getresponse()
        data = json.loads(response.read(262144))
        if response.status != 200 or not isinstance(data, dict) or data.get("ok") is not True:
            raise LaunchError("occupied")
        return data
    except ConnectionRefusedError:
        return None
    except (OSError, ValueError, http.client.HTTPException) as exc:
        raise LaunchError("occupied") from exc
    finally:
        conn.close()


def _mac_listener(port):
    # Require one exact loopback listener owned by the current account.
    out = subprocess.check_output(
        ["/usr/sbin/lsof", "-nP", "-a", "-u", str(os.getuid()), f"-iTCP:{port}",
         "-sTCP:LISTEN", "-Fpn"], text=True, timeout=3,
    ).splitlines()
    out = [line for line in out if line.startswith(("p", "n"))]
    if len(out) != 2 or out[1] != f"n127.0.0.1:{port}":
        raise LaunchError("occupied")
    pid = int(out[0].removeprefix("p"))
    cmd = subprocess.check_output(
        ["/bin/ps", "-ww", "-p", str(pid), "-o", "command="], text=True, timeout=2,
    ).strip()
    return pid, cmd


def _linux_listener(port):
    # AppImage mount points change on every launch. Match the socket inode to its owner.
    uid = os.getuid()
    sockets = [cols[9] for row in Path("/proc/net/tcp").read_text().splitlines()[1:]
               if (cols := row.split()) and cols[1] == f"0100007F:{port:04X}"
               and cols[3] == "0A" and int(cols[7]) == uid]
    if len(sockets) != 1:
        raise LaunchError("occupied")
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if proc.stat().st_uid != uid:
                continue
            if any(os.readlink(fd) == f"socket:[{sockets[0]}]" for fd in (proc / "fd").iterdir()):
                args = (proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
                if len(args) != 5 and not (len(args) == 7 and args[5:] == [b"--port", str(port).encode()]):
                    raise LaunchError("occupied")
                if args[2:4] != [b"serve", b"--data"]:
                    raise LaunchError("occupied")
                return int(proc.name), " ".join(map(os.fsdecode, args))
        except OSError:
            continue
    raise LaunchError("occupied")


def _owner(runtime, port):
    try:
        pid, command = (_mac_listener if sys.platform == "darwin" else _linux_listener)(port)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise LaunchError("occupied") from exc
    bundle = r"Veeco\.app/Contents/Resources" if sys.platform == "darwin" else "resources"
    if port != 8765:
        command = command.removesuffix(f" --port {port}")
    pattern = (r"(?:/.*/)?(?i:python)[0-9.]* /.*?/" + bundle
               + r"/backend/app\.py serve --data " + re.escape(str(runtime)))
    if pid <= 1 or not re.fullmatch(pattern, command):
        raise LaunchError("occupied")
    return pid


def _handoff(runtime, port, expected, health):
    version = health.get("version")
    if (not health.get("remote_gateway") or not isinstance(version, str)
            or not app_update._SEMVER_RE.fullmatch(version)):
        raise LaunchError("occupied")
    pid = _owner(runtime, port)
    if "desktop_backend_pid" in health:
        if health["desktop_backend_pid"] != pid:
            raise LaunchError("occupied")
        if version == expected:
            return True
    # Legacy builds re-read VERSION after the bundle was replaced. Even equality
    # cannot prove that the running Python code is current without the new marker.
    if app_update.is_newer(version, expected):
        raise LaunchError("newer")
    db_uri = (runtime / "workbench.sqlite3").as_uri() + "?mode=rw"
    # Recheck the OS listener immediately before the short SQLite write guard.
    if _owner(runtime, port) != pid:
        raise LaunchError("occupied")
    db = sqlite3.connect(db_uri, uri=True, timeout=0)
    try:
        # Block new claims between checking for active work and stopping the listener.
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM tasks WHERE status IN ('running','publishing') LIMIT 1").fetchone():
            raise LaunchError("busy")
        os.kill(pid, signal.SIGINT)
    finally:
        db.close()
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        time.sleep(0.1)
    raise LaunchError("timeout")


def ensure_backend(runtime, expected, port=8765):
    if not (app_update.ROOT / "app.py").is_file() or app_update.current_version() != expected:
        raise LaunchError("bundle")
    runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (runtime / "desktop-launch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        health = _health(port)
        if health and _handoff(runtime, port, expected, health):
            return
        # Do not run database recovery if another process took the port.
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise LaunchError("occupied") from exc
        root = app_update.ROOT
        args = [sys.executable, str(root / "app.py"), "serve", "--data", str(runtime)]
        if port != 8765:
            args.extend(["--port", str(port)])
        child = subprocess.Popen(
            args, cwd=root, env={**os.environ, "VEECO_DESKTOP_PACKAGED": "1"},
            start_new_session=True, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and child.poll() is None:
            time.sleep(0.15)
            health = _health(port)
            if health:
                if health.get("desktop_backend_pid") != child.pid or health.get("version") != expected:
                    raise LaunchError("occupied")
                return child
        raise LaunchError("startup")


if __name__ == "__main__":
    try:
        ensure_backend(Path(sys.argv[1]), sys.argv[2])
    except LaunchError as exc:
        sys.exit(str(exc))
    except sqlite3.Error:
        sys.exit("busy")
