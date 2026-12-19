"""Veeco v0.7.0 Live Stage — Full-Screen (`desktop`), `window`, and `browser` CDP streaming + Freefall-inspired Pilot.

Hard invariants:
- `list_sessions()` reads ONLY in-memory state (zero subprocess/network/DB I/O on `/api/state`).
- Helper binary (`macos_screen_helper.swift`) compiles lazily OUTSIDE SQLite transactions.
- Full-screen (`mode="desktop"`) is enabled and default when starting Live Stage.
- Secret input (`secret_type`) never logs payload text and never touches the clipboard.
- Pilot checks `!secure_input` and pauses if physical HID idle `< 1200ms`.
- Modifier keys and mouse buttons are always released on stop/expiry.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

from . import platform_os
from .store import Problem

IDLE_TIMEOUT_SEC = 300.0  # 5 min so switching out for SMS OTP never drops the session
MIN_FRAME_INTERVAL = 0.033  # up to ~30 FPS adaptive GPU JPEG
HID_IDLE_PAUSE_MS = 1200
MAX_ACTIVE_SESSIONS = 4
SPATIAL_CACHE_TTL_SEC = 45.0
MAX_STREAM_FRAME_BYTES = 8 * 1024 * 1024
VALID_MODES = ("desktop", "window", "browser")
VALID_QUALITIES = ("auto", "ultra", "hd", "smooth")
VALID_INPUT_KINDS = (
    "click",
    "double_click",
    "right_click",
    "mouse_down",
    "mouse_drag",
    "mouse_up",
    "drag",
    "move",
    "scroll",
    "key",
    "hotkey",
    "type",
    "type_atomic",
    "secret_type",
    "focus_window",
    "locate_input",
    "release_modifiers",
)

_HELPER_SRC = Path(__file__).with_name("macos_screen_helper.swift")
_COMPILE_LOCK = threading.Lock()
_COMPILED_BIN: str = ""
_COMPILED_DIGEST: str = ""
_DESTRUCTIVE_RE_WORDS = ("删除", "rm -rf", "清空", "格式化", "转账", "付款", "提交发布", "git push --force", "drop table")


def _quality_profile(quality: str) -> dict[str, Any]:
    q = str(quality or "auto").strip().lower()
    if q == "ultra":
        return {"fps": 24.0, "max_dim": 1440, "quality": 0.68}
    if q == "hd":
        return {"fps": 15.0, "max_dim": 2048, "quality": 0.82}
    if q == "smooth":
        return {"fps": 12.0, "max_dim": 1080, "quality": 0.54}
    return {"fps": 20.0, "max_dim": 1520, "quality": 0.70}


def ensure_screen_helper(data_root: Path | None = None, *, compile_if_missing: bool = False) -> str:
    """Return path to compiled macOS helper binary matching current source digest."""
    global _COMPILED_BIN, _COMPILED_DIGEST
    if sys.platform != "darwin" or not _HELPER_SRC.is_file():
        return ""
    digest = hashlib.sha256(_HELPER_SRC.read_bytes()).hexdigest()[:8]
    if _COMPILED_BIN and _COMPILED_DIGEST == digest and Path(_COMPILED_BIN).is_file():
        return _COMPILED_BIN
    if data_root is None:
        return ""
    out_dir = Path(data_root) / "bin"
    out_bin = out_dir / f"veeco-screen-helper-{digest}"
    if out_bin.is_file() and os.access(out_bin, os.X_OK):
        _COMPILED_BIN = str(out_bin)
        _COMPILED_DIGEST = digest
        return _COMPILED_BIN
    if not compile_if_missing:
        return ""
    swiftc = shutil.which("swiftc")
    if not swiftc:
        return ""
    with _COMPILE_LOCK:
        if out_bin.is_file() and os.access(out_bin, os.X_OK):
            _COMPILED_BIN = str(out_bin)
            _COMPILED_DIGEST = digest
            return _COMPILED_BIN
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            res = subprocess.run(
                [swiftc, "-O", str(_HELPER_SRC), "-o", str(out_bin)],
                capture_output=True,
                text=True,
                timeout=45,
                check=False,
            )
            if res.returncode == 0 and out_bin.is_file():
                os.chmod(out_bin, 0o755)
                _COMPILED_BIN = str(out_bin)
                _COMPILED_DIGEST = digest
                return _COMPILED_BIN
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def run_preflight(data_root: Path | None = None, *, relay_health: dict | None = None, compile_if_missing: bool = False) -> dict[str, Any]:
    """Check Screen Recording, Accessibility, Keep-Awake, displays/windows, and Cloud Relay v2 capability."""
    helper = ensure_screen_helper(data_root, compile_if_missing=compile_if_missing)
    cua_bin = shutil.which("cua-driver") or (str(Path.home() / ".local/bin/cua-driver") if (Path.home() / ".local/bin/cua-driver").is_file() else "")
    info: dict[str, Any] = {
        "ok": True,
        "platform": sys.platform,
        "screen_recording": False,
        "accessibility": False,
        "secure_input": False,
        "hid_idle_ms": 0,
        "keep_awake_supported": bool(shutil.which("caffeinate")),
        "helper_compiled": bool(helper),
        "cua_driver_available": bool(cua_bin),
        "codec_caps": ["jpeg"],
        "displays": [],
        "windows": [],
        "relay": {
            "version": int((relay_health or {}).get("version") or 1),
            "live_stage": bool(((relay_health or {}).get("capabilities") or {}).get("live_stage", False)),
        } if isinstance(relay_health, dict) else {"version": 0, "live_stage": False},
    }
    if helper:
        try:
            res = subprocess.run([helper, "preflight"], capture_output=True, text=True, timeout=6, check=False)
            if res.returncode == 0 and res.stdout.strip():
                parsed = json.loads(res.stdout.strip().splitlines()[-1])
                if isinstance(parsed, dict):
                    for k in ("screen_recording", "accessibility", "secure_input", "hid_idle_ms", "codec_caps", "displays", "windows"):
                        if k in parsed:
                            info[k] = parsed[k]
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    if (not info.get("accessibility") or not info.get("screen_recording")) and cua_bin:
        try:
            res = subprocess.run([cua_bin, "permissions", "status", "--json"], capture_output=True, text=True, timeout=3, check=False)
            if res.returncode == 0 and res.stdout.strip():
                pst = json.loads(res.stdout.strip())
                if isinstance(pst, dict):
                    if pst.get("accessibility"):
                        info["accessibility"] = True
                    if pst.get("screen_recording"):
                        info["screen_recording"] = True
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    return info


def _terminate_proc(proc: subprocess.Popen | None, timeout: float = 1.0) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)
    except Exception:
        pass
    for stream in (proc.stdout, proc.stderr, proc.stdin):
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass


def _read_exact(stream, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return b""
        buf.extend(chunk)
    return bytes(buf)


class RemoteScreenManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._sessions: dict[str, dict[str, Any]] = {}
        self._pilots: dict[str, dict[str, Any]] = {}
        self._spatial_cache: dict[str, dict[str, Any]] = {}
        self._cua_metrics: tuple[float, float, float, float] = (0.0, 1728.0, 1117.0, 2.0)  # (ts, w, h, scale)
        self._win_bounds_cache: dict[str, tuple[float, float, float, float, float, int]] = {}  # wid -> (ts, x, y, w, h, pid)

    def _pop_expired_locked(self, now_ts: float) -> list[dict[str, Any]]:
        expired_ids = [sid for sid, s in self._sessions.items() if float(s.get("expires_at") or 0) <= now_ts]
        expired: list[dict[str, Any]] = []
        for sid in expired_ids:
            sess = self._sessions.pop(sid, None)
            if sess is not None:
                sess["active"] = False
                expired.append(sess)
            self._pilots.pop(sid, None)
        if self._spatial_cache:
            stale_ck = [k for k, v in self._spatial_cache.items() if (now_ts - float(v.get("ts") or 0.0)) >= SPATIAL_CACHE_TTL_SEC]
            for k in stale_ck:
                self._spatial_cache.pop(k, None)
        return expired

    def _cleanup_many(self, expired: list[dict[str, Any]]) -> None:
        for sess in expired:
            self._cleanup_session_resources(sess)

    def _cleanup_session_resources(self, sess: dict[str, Any] | None) -> None:
        if not isinstance(sess, dict):
            return
        _terminate_proc(sess.pop("_stream_proc", None), timeout=1.0)
        _terminate_proc(sess.pop("_caffeinate_proc", None), timeout=1.0)
        helper = str(sess.get("_helper_bin") or "")
        if helper and sess.get("_had_input"):
            try:
                subprocess.run(
                    [helper, "input", "--stdin"],
                    input='{"kind":"release_modifiers"}',
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                )
            except Exception:
                pass

    def _start_or_restart_helper_stream(self, sid: str) -> None:
        """Spawn persistent `veeco-screen-helper stream` outside lock for desktop/window modes."""
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return
            old_proc = sess.pop("_stream_proc", None)
            helper = str(sess.get("_helper_bin") or "")
            mode = str(sess.get("mode") or "desktop")
            display_id = str(sess.get("display_id") or "")
            window_id = str(sess.get("window_id") or "")
            quality = str(sess.get("quality") or "auto")
            gen = int(sess.get("_stream_gen") or 0) + 1
            sess["_stream_gen"] = gen
        if old_proc is not None:
            _terminate_proc(old_proc, timeout=1.0)
        if not helper or not Path(helper).is_file() or mode not in ("desktop", "window"):
            return
        prof = _quality_profile(quality)
        cmd = [
            helper,
            "stream",
            "--mode",
            mode,
            "--fps",
            str(prof["fps"]),
            "--max-dim",
            str(prof["max_dim"]),
            "--quality",
            str(prof["quality"]),
        ]
        if display_id:
            cmd += ["--display", display_id]
        if mode == "window" and window_id:
            cmd += ["--window", window_id]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
        except OSError:
            return
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active") or int(sess.get("_stream_gen") or 0) != gen:
                stale = True
            else:
                sess["_stream_proc"] = proc
                stale = False
        if stale:
            _terminate_proc(proc, timeout=1.0)
            return

        def _reader() -> None:
            stdout = proc.stdout
            if stdout is None:
                return
            try:
                while True:
                    hdr = _read_exact(stdout, 4)
                    if len(hdr) < 4:
                        break
                    (flen,) = struct.unpack(">I", hdr)
                    if flen <= 0 or flen > MAX_STREAM_FRAME_BYTES:
                        break
                    jpg = _read_exact(stdout, flen)
                    if len(jpg) < flen:
                        break
                    with self._cond:
                        cur = self._sessions.get(sid)
                        if not cur or not cur.get("active") or int(cur.get("_stream_gen") or 0) != gen:
                            break
                        cur["last_frame_bytes"] = jpg
                        cur["last_frame_mime"] = "image/jpeg"
                        cur["last_frame_ts"] = time.time()
                        cur["frame_seq"] = int(cur.get("frame_seq") or 0) + 1
                        self._cond.notify_all()
            except Exception:
                pass
            finally:
                with self._lock:
                    cur = self._sessions.get(sid)
                    if cur and cur.get("_stream_proc") is proc:
                        cur.pop("_stream_proc", None)
                _terminate_proc(proc, timeout=0.5)

        threading.Thread(target=_reader, name=f"veeco-ls-{sid[:6]}-{gen}", daemon=True).start()

    def _public(self, s: dict[str, Any], now_ts: float) -> dict[str, Any]:
        pilot = self._pilots.get(s["session_id"])
        return {
            "session_id": s["session_id"],
            "task_id": s["task_id"],
            "line_id": s["line_id"],
            "mode": s["mode"],
            "display_id": s.get("display_id", ""),
            "window_id": s.get("window_id", ""),
            "window_title": s["window_title"],
            "slot": s.get("slot", "shared"),
            "quality": s.get("quality", "auto"),
            "codec": s.get("codec", "jpeg"),
            "keep_awake": bool(s.get("keep_awake")),
            "frame_seq": int(s.get("frame_seq") or 0),
            "created": s["created"],
            "expires_at": int(s["expires_at"]),
            "remaining_sec": max(0, int(s["expires_at"] - now_ts)),
            "pilot_active": bool(pilot and pilot.get("active")),
            "pilot_status": str((pilot or {}).get("status") or "idle"),
            "pilot_summary": str((pilot or {}).get("summary") or ""),
            "stream_active": s.get("_stream_proc") is not None,
            "active": True,
        }

    def start_session(
        self,
        *,
        task_id: str = "",
        line_id: str = "personal",
        mode: str = "desktop",
        display_id: str = "",
        window_id: str = "",
        window_title: str = "",
        slot: str = "shared",
        quality: str = "auto",
        codec: str = "jpeg",
        keep_awake: bool = False,
        ttl_seconds: float = IDLE_TIMEOUT_SEC,
        data_root: Path | None = None,
        auto_stream: bool = True,
    ) -> dict[str, Any]:
        raw_mode = str(mode or "desktop").strip().lower()
        clean_mode = raw_mode if raw_mode in VALID_MODES else "desktop"
        raw_q = str(quality or "auto").strip().lower()
        clean_q = raw_q if raw_q in VALID_QUALITIES else "auto"
        ttl = max(15.0, min(float(ttl_seconds or IDLE_TIMEOUT_SEC), 1800.0))
        now_ts = time.time()
        caff_proc = None
        if keep_awake and sys.platform == "darwin" and shutil.which("caffeinate"):
            try:
                caff_proc = subprocess.Popen(["caffeinate", "-di"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                caff_proc = None
        helper_bin = ensure_screen_helper(data_root, compile_if_missing=bool(data_root)) if data_root else ""
        with self._cond:
            expired = self._pop_expired_locked(now_ts)
            if len(self._sessions) >= MAX_ACTIVE_SESSIONS:
                if caff_proc is not None:
                    expired.append({"_caffeinate_proc": caff_proc})
                too_many = True
                sid = ""
                pub = None
            else:
                too_many = False
                sid = secrets.token_hex(8)
                sess: dict[str, Any] = {
                    "session_id": sid,
                    "task_id": str(task_id or "").strip(),
                    "line_id": str(line_id or "personal").strip() or "personal",
                    "mode": clean_mode,
                    "display_id": str(display_id or "").strip()[:40],
                    "window_id": str(window_id or "").strip()[:40],
                    "window_title": str(window_title or "").strip()[:160],
                    "slot": str(slot or "shared").strip()[:40] or "shared",
                    "quality": clean_q,
                    "codec": "jpeg",
                    "keep_awake": bool(keep_awake and caff_proc is not None),
                    "created": int(now_ts),
                    "last_activity": now_ts,
                    "expires_at": now_ts + ttl,
                    "ttl": ttl,
                    "last_frame_ts": 0.0,
                    "last_frame_bytes": b"",
                    "last_frame_mime": "image/jpeg",
                    "frame_seq": 0,
                    "active": True,
                    "_helper_bin": helper_bin,
                    "_data_root": str(data_root) if data_root else "",
                    "_caffeinate_proc": caff_proc,
                    "_stream_proc": None,
                    "_stream_gen": 0,
                    "_had_input": False,
                }
                self._sessions[sid] = sess
                pub = self._public(sess, now_ts)
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if too_many:
            raise Problem(f"同时开启的实时界面会话已达上限（{MAX_ACTIVE_SESSIONS}）", 429)
        if auto_stream and helper_bin and clean_mode in ("desktop", "window"):
            self._start_or_restart_helper_stream(sid)
        if auto_stream and clean_mode == "window" and str(window_id or "").strip():
            self._focus_session_window_async(sid)
        assert pub is not None
        return pub

    def switch_session(
        self,
        session_id: str,
        *,
        mode: str | None = None,
        display_id: str | None = None,
        window_id: str | None = None,
        window_title: str | None = None,
        slot: str | None = None,
        quality: str | None = None,
        auto_stream: bool = True,
    ) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        restart_stream = False
        with self._cond:
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            if not sess:
                pub = None
            else:
                if mode is not None and str(mode).strip().lower() in VALID_MODES:
                    next_mode = str(mode).strip().lower()
                    if next_mode != sess["mode"]:
                        sess["mode"] = next_mode
                        restart_stream = True
                if display_id is not None:
                    next_disp = str(display_id).strip()[:40]
                    if next_disp != sess["display_id"]:
                        sess["display_id"] = next_disp
                        restart_stream = True
                if window_id is not None:
                    next_wid = str(window_id).strip()[:40]
                    if next_wid != sess["window_id"]:
                        sess["window_id"] = next_wid
                        restart_stream = True
                if window_title is not None:
                    sess["window_title"] = str(window_title).strip()[:160]
                if slot is not None:
                    sess["slot"] = str(slot).strip()[:40] or "shared"
                if quality is not None and str(quality).strip().lower() in VALID_QUALITIES:
                    next_q = str(quality).strip().lower()
                    if next_q != sess["quality"]:
                        sess["quality"] = next_q
                        restart_stream = True
                sess["last_frame_ts"] = 0.0
                sess["last_frame_bytes"] = b""
                sess["last_activity"] = now_ts
                sess["expires_at"] = now_ts + sess["ttl"]
                self._cond.notify_all()
                pub = self._public(sess, now_ts)
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if pub is None:
            raise Problem("实时界面会话已结束或不存在", 404)
        if auto_stream and restart_stream:
            self._start_or_restart_helper_stream(sid)
        if auto_stream and pub["mode"] == "window" and str(pub.get("window_id") or "").strip():
            self._focus_session_window_async(sid)
        return pub

    def _focus_session_window_async(self, sid: str) -> None:
        def _run() -> None:
            try:
                self.forward_input(sid, {"kind": "focus_window"})
            except Exception:
                pass
        threading.Thread(target=_run, name=f"veeco-ls-focus-{sid[:6]}", daemon=True).start()

    def stop_session(self, session_id: str) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        with self._cond:
            sess = self._sessions.pop(sid, None)
            if sess is not None:
                sess["active"] = False
            self._pilots.pop(sid, None)
            self._cond.notify_all()
        if not sess:
            raise Problem("远程屏幕接管会话已结束或不存在", 404)
        self._cleanup_session_resources(sess)
        return {"session_id": sid, "active": False, "stopped": True}

    def list_sessions(self) -> list[dict[str, Any]]:
        """Pure in-memory session list for `/api/state` (zero subprocess or disk I/O)."""
        now_ts = time.time()
        with self._lock:
            expired = self._pop_expired_locked(now_ts)
            out = [self._public(s, now_ts) for s in self._sessions.values()]
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        return out

    def touch_session(self, session_id: str) -> bool:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return False
            sess["last_activity"] = now_ts
            sess["expires_at"] = now_ts + sess["ttl"]
            return True

    def publish_frame(self, session_id: str, frame_bytes: bytes, *, mime: str = "image/jpeg") -> int:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._cond:
            sess = self._sessions.get(sid)
            if not sess:
                return 0
            sess["last_frame_bytes"] = frame_bytes
            sess["last_frame_mime"] = mime
            sess["last_frame_ts"] = now_ts
            sess["frame_seq"] = int(sess.get("frame_seq") or 0) + 1
            seq = sess["frame_seq"]
            self._cond.notify_all()
            return seq

    def wait_next_frame(self, session_id: str, after_seq: int, timeout: float = 1.5) -> tuple[int, bytes, str]:
        sid = str(session_id or "").strip()
        deadline = time.monotonic() + max(0.05, min(float(timeout or 1.5), 10.0))
        with self._cond:
            while True:
                sess = self._sessions.get(sid)
                if not sess or not sess.get("active"):
                    raise Problem("实时界面会话已结束", 410)
                cur_seq = int(sess.get("frame_seq") or 0)
                if cur_seq > after_seq and sess.get("last_frame_bytes"):
                    now_ts = time.time()
                    sess["last_activity"] = now_ts
                    sess["expires_at"] = now_ts + sess["ttl"]
                    return cur_seq, bytes(sess["last_frame_bytes"]), str(sess.get("last_frame_mime") or "image/jpeg")
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return cur_seq, b"", str(sess.get("last_frame_mime") or "image/jpeg")
                self._cond.wait(timeout=rem)

    def current_frame_seq(self, session_id: str) -> int:
        with self._lock:
            sess = self._sessions.get(str(session_id or "").strip())
            return int(sess.get("frame_seq") or 0) if sess else 0

    def capture_frame(self, session_id: str, *, capture_fn=None) -> bytes:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._cond:
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            if not sess:
                missing = True
                cached_bytes = b""
                stream_running = False
                helper = ""
                mode = ""
                display_id = ""
                window_id = ""
                win_title = ""
                slot_val = "shared"
                quality = "auto"
            else:
                missing = False
                sess["last_activity"] = now_ts
                sess["expires_at"] = now_ts + sess["ttl"]
                stream_running = sess.get("_stream_proc") is not None
                helper = str(sess.get("_helper_bin") or "")
                mode = str(sess.get("mode") or "desktop")
                display_id = str(sess.get("display_id") or "")
                window_id = str(sess.get("window_id") or "")
                win_title = str(sess.get("window_title") or "") if mode == "window" else ""
                slot_val = str(sess.get("slot") or "shared")
                quality = str(sess.get("quality") or "auto")
                if stream_running and not sess.get("last_frame_bytes"):
                    self._cond.wait(timeout=0.9)
                prof = _quality_profile(quality)
                min_interval = 1.0 / float(prof["fps"])
                fresh_window = 2.0 if stream_running else min(MIN_FRAME_INTERVAL, min_interval)
                cached_bytes = (
                    bytes(sess["last_frame_bytes"])
                    if (sess.get("last_frame_bytes") and (stream_running or (now_ts - float(sess.get("last_frame_ts") or 0.0)) < fresh_window))
                    else b""
                )
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if missing:
            raise Problem("远程接管会话已超时断开，请重新按需开启", 410)
        if cached_bytes:
            return cached_bytes

        if capture_fn is not None:
            raw = capture_fn(win_title)
            mime = "image/jpeg" if raw[:2] == b"\xff\xd8" else "image/png"
        elif mode == "browser":
            raw = b""
            mime = "image/jpeg"
            try:
                from . import browser_pool
                if hasattr(browser_pool, "capture_slot_jpeg"):
                    raw = browser_pool.capture_slot_jpeg(slot_val) or b""
            except Exception:
                raw = b""
            if not raw and helper and Path(helper).is_file():
                prof = _quality_profile(quality)
                try:
                    res = subprocess.run(
                        [helper, "snapshot", "--mode", "desktop", "--max-dim", str(prof["max_dim"]), "--quality", str(prof["quality"])],
                        capture_output=True,
                        timeout=4,
                        check=False,
                    )
                    if res.returncode == 0 and res.stdout[:2] == b"\xff\xd8":
                        raw = res.stdout
                        mime = "image/jpeg"
                except (OSError, subprocess.TimeoutExpired):
                    raw = b""
            if not raw:
                with tempfile.TemporaryDirectory(prefix="veeco-rscreen-") as td:
                    out_png = Path(td) / "frame.png"
                    ok = platform_os.capture_screen_png(out_png, window_title="")
                    if not ok or not out_png.is_file():
                        raise Problem("系统屏幕录制权限未授权或浏览器实时帧暂不可用", 503)
                    raw = out_png.read_bytes()
                    mime = "image/png"
        else:
            raw = b""
            mime = "image/jpeg"
            if helper and Path(helper).is_file():
                prof = _quality_profile(quality)
                cmd = [helper, "snapshot", "--mode", mode, "--max-dim", str(prof["max_dim"]), "--quality", str(prof["quality"])]
                if display_id:
                    cmd += ["--display", display_id]
                if mode == "window" and window_id:
                    cmd += ["--window", window_id]
                try:
                    res = subprocess.run(cmd, capture_output=True, timeout=4, check=False)
                    if res.returncode == 0 and res.stdout[:2] == b"\xff\xd8":
                        raw = res.stdout
                        mime = "image/jpeg"
                except (OSError, subprocess.TimeoutExpired):
                    raw = b""
            if not raw:
                with tempfile.TemporaryDirectory(prefix="veeco-rscreen-") as td:
                    out_png = Path(td) / "frame.png"
                    ok = platform_os.capture_screen_png(out_png, window_title=win_title)
                    if not ok or not out_png.is_file():
                        raise Problem("系统屏幕录制权限未授权或当前环境不支持抓屏", 503)
                    raw = out_png.read_bytes()
                    mime = "image/png"

        self.publish_frame(sid, raw, mime=mime)
        return raw

    def _cua_bin(self) -> str:
        hit = shutil.which("cua-driver")
        if hit:
            return hit
        cand = Path.home() / ".local" / "bin" / "cua-driver"
        return str(cand) if cand.is_file() and os.access(cand, os.X_OK) else ""

    def _get_cua_screen_metrics(self, cua_bin: str) -> tuple[float, float, float]:
        now_ts = time.time()
        with self._lock:
            ts, w, h, sf = self._cua_metrics
        if (now_ts - ts) < 30.0 and w > 10 and h > 10:
            return w, h, sf
        try:
            res = subprocess.run([cua_bin, "call", "get_screen_size"], capture_output=True, text=True, timeout=3, check=False)
            if res.returncode == 0 and res.stdout.strip():
                obj = json.loads(res.stdout.strip())
                if isinstance(obj, dict):
                    nw = float(obj.get("width") or 1728.0)
                    nh = float(obj.get("height") or 1117.0)
                    nsf = float(obj.get("scale_factor") or 2.0)
                    with self._lock:
                        self._cua_metrics = (now_ts, nw, nh, nsf)
                    return nw, nh, nsf
        except Exception:
            pass
        return w, h, sf

    def _get_window_meta_cached(
        self,
        helper: str,
        window_id: str,
        cua_bin: str = "",
    ) -> tuple[float, float, float, float, int] | None:
        if not window_id:
            return None
        now_ts = time.time()
        with self._lock:
            cached = self._win_bounds_cache.get(window_id)
        if cached and (now_ts - cached[0]) < 5.0 and cached[5] > 0:
            return cached[1], cached[2], cached[3], cached[4], cached[5]
        if helper and Path(helper).is_file():
            try:
                res = subprocess.run([helper, "preflight"], capture_output=True, text=True, timeout=4, check=False)
                if res.returncode == 0 and res.stdout.strip():
                    obj = json.loads(res.stdout.strip().splitlines()[-1])
                    for win in obj.get("windows") or []:
                        wid = str(win.get("id") or "")
                        if wid and "x" in win and "y" in win:
                            bx = float(win.get("x") or 0)
                            by = float(win.get("y") or 0)
                            bw = float(win.get("width") or 0)
                            bh = float(win.get("height") or 0)
                            pid = int(win.get("pid") or 0)
                            with self._lock:
                                self._win_bounds_cache[wid] = (now_ts, bx, by, bw, bh, pid)
                    with self._lock:
                        hit = self._win_bounds_cache.get(window_id)
                    if hit and hit[5] > 0:
                        return hit[1], hit[2], hit[3], hit[4], hit[5]
            except Exception:
                pass
        if cua_bin:
            try:
                res = subprocess.run([cua_bin, "call", "list_windows"], capture_output=True, text=True, timeout=4, check=False)
                if res.returncode == 0 and res.stdout.strip():
                    parsed = json.loads(res.stdout.strip())
                    wins = parsed.get("windows") if isinstance(parsed, dict) else parsed
                    if isinstance(wins, list):
                        for win in wins:
                            if not isinstance(win, dict):
                                continue
                            wid = str(win.get("window_id") or win.get("id") or "")
                            if not wid:
                                continue
                            bounds = win.get("bounds") if isinstance(win.get("bounds"), dict) else win
                            bx = float(bounds.get("x") or bounds.get("X") or 0)
                            by = float(bounds.get("y") or bounds.get("Y") or 0)
                            bw = float(bounds.get("width") or bounds.get("Width") or 0)
                            bh = float(bounds.get("height") or bounds.get("Height") or 0)
                            pid = int(win.get("pid") or 0)
                            with self._lock:
                                self._win_bounds_cache[wid] = (now_ts, bx, by, bw, bh, pid)
                        with self._lock:
                            hit = self._win_bounds_cache.get(window_id)
                        if hit:
                            return hit[1], hit[2], hit[3], hit[4], hit[5]
            except Exception:
                pass
        if cached and (now_ts - cached[0]) < 5.0:
            return cached[1], cached[2], cached[3], cached[4], cached[5]
        return None

    def _get_window_bounds_cached(self, helper: str, window_id: str) -> tuple[float, float, float, float] | None:
        meta = self._get_window_meta_cached(helper, window_id)
        if not meta:
            return None
        return meta[0], meta[1], meta[2], meta[3]

    def _forward_via_cua_driver(self, sid: str, kind: str, payload: dict, helper: str) -> dict[str, Any] | None:
        cua_bin = self._cua_bin()
        if not cua_bin:
            return None
        sw, sh, sf = self._get_cua_screen_metrics(cua_bin)
        mode = str(payload.get("mode") or "desktop").lower()
        win_id = str(payload.get("window_id") or "").strip()
        bx, by, bw, bh = 0.0, 0.0, sw, sh
        win_pid = 0
        if mode == "window" and win_id:
            meta = self._get_window_meta_cached(helper, win_id, cua_bin=cua_bin)
            if meta:
                bx, by, bw, bh, win_pid = meta

        def _bring_window_front_via_cua() -> bool:
            if not (mode == "window" and win_id and win_pid > 0):
                return False
            try:
                wid_int = int(win_id)
            except ValueError:
                return False
            try:
                res = subprocess.run(
                    [cua_bin, "call", "bring_to_front"],
                    input=json.dumps({"pid": win_pid, "window_id": wid_int}),
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                with self._lock:
                    sess = self._sessions.get(sid)
                    if sess:
                        sess["_cua_focused_wid"] = win_id
                        sess["_cua_focused_ts"] = time.time()
                return res.returncode == 0
            except (OSError, subprocess.TimeoutExpired):
                return False

        def _to_px(ox, oy) -> tuple[int, int]:
            nx = float(ox if ox is not None else 0.0)
            ny = float(oy if oy is not None else 0.0)
            if 0.0 <= nx <= 1.0 and 0.0 <= ny <= 1.0:
                pt_x = bx + nx * bw
                pt_y = by + ny * bh
            else:
                pt_x, pt_y = nx, ny
            return int(round(pt_x * sf)), int(round(pt_y * sf))

        if kind == "focus_window":
            ok = _bring_window_front_via_cua()
            return {"ok": ok, "kind": kind, "backend": "cua_driver"}

        if mode == "window" and win_id and kind in (
            "click", "double_click", "right_click", "drag", "mouse_down",
            "scroll", "key", "hotkey", "type_atomic", "secret_type"
        ):
            now_focus = time.time()
            with self._lock:
                sess = self._sessions.get(sid)
                need_focus = (
                    not sess
                    or sess.get("_cua_focused_wid") != win_id
                    or (now_focus - float(sess.get("_cua_focused_ts") or 0.0)) > 3.0
                )
            if need_focus and win_pid > 0:
                _bring_window_front_via_cua()

        tool = ""
        args: dict[str, Any] = {}
        if kind in ("click", "double_click", "right_click"):
            px, py = _to_px(payload.get("x"), payload.get("y"))
            tool = "click"
            args = {
                "scope": "desktop",
                "x": px,
                "y": py,
                "button": "right" if kind == "right_click" else "left",
                "count": 2 if kind == "double_click" else 1,
                "post_action_wait": "none",
            }
        elif kind == "move":
            px, py = _to_px(payload.get("x"), payload.get("y"))
            tool = "move_cursor"
            args = {"scope": "desktop", "delivery_mode": "foreground", "x": px, "y": py}
        elif kind == "drag":
            sx, sy = _to_px(payload.get("from_x", payload.get("x")), payload.get("from_y", payload.get("y")))
            ex, ey = _to_px(payload.get("to_x", payload.get("x")), payload.get("to_y", payload.get("y")))
            tool = "drag"
            args = {
                "scope": "desktop",
                "from_x": sx,
                "from_y": sy,
                "to_x": ex,
                "to_y": ey,
                "duration_ms": 150,
                "steps": 8,
                "post_action_wait": "none",
            }
        elif kind == "mouse_down":
            px, py = _to_px(payload.get("x"), payload.get("y"))
            with self._lock:
                sess = self._sessions.get(sid)
                if sess:
                    sess["_drag_start"] = (px, py)
            return {"ok": True, "kind": kind, "backend": "cua_driver_queued"}
        elif kind == "mouse_drag":
            px, py = _to_px(payload.get("x"), payload.get("y"))
            tool = "move_cursor"
            args = {"scope": "desktop", "delivery_mode": "foreground", "x": px, "y": py}
        elif kind == "mouse_up":
            px, py = _to_px(payload.get("x"), payload.get("y"))
            with self._lock:
                sess = self._sessions.get(sid)
                start = sess.pop("_drag_start", None) if sess else None
            if not start:
                return {"ok": True, "kind": kind, "backend": "cua_driver_noop"}
            tool = "drag"
            args = {
                "scope": "desktop",
                "from_x": start[0],
                "from_y": start[1],
                "to_x": px,
                "to_y": py,
                "duration_ms": 160,
                "steps": 10,
                "post_action_wait": "none",
            }
        elif kind == "scroll":
            dx = float(payload.get("dx") or 0.0)
            dy = float(payload.get("dy") or 0.0)
            if abs(dy) >= abs(dx):
                direction = "up" if dy > 0 else "down"
                dom = abs(dy)
            else:
                direction = "left" if dx > 0 else "right"
                dom = abs(dx)
            if dom <= 0.5:
                return {"ok": True, "kind": kind, "backend": "cua_driver_noop"}
            px, py = _to_px(payload.get("x", 0.5), payload.get("y", 0.5))
            tool = "scroll"
            args = {
                "scope": "desktop",
                "x": px,
                "y": py,
                "direction": direction,
                "amount": max(2, min(18, int(round(dom / 22.0)))),
                "post_action_wait": "none",
            }
        elif kind == "key":
            tool = "press_key"
            args = {"scope": "desktop", "key": str(payload.get("key") or ""), "post_action_wait": "none"}
        elif kind == "hotkey":
            mods = [str(m) for m in (payload.get("modifiers") or []) if m]
            kname = str(payload.get("key") or "")
            if mods and kname:
                tool = "hotkey"
                args = {"scope": "desktop", "keys": [*mods, kname], "post_action_wait": "none"}
            else:
                tool = "press_key"
                args = {"scope": "desktop", "key": kname, "post_action_wait": "none"}
        elif kind in ("type_atomic", "secret_type"):
            tool = "type_text"
            args = {"scope": "desktop", "text": str(payload.get("text") or ""), "post_action_wait": "none"}
        elif kind == "release_modifiers":
            with self._lock:
                sess = self._sessions.get(sid)
                if sess:
                    sess.pop("_drag_start", None)
            return {"ok": True, "kind": kind, "backend": "cua_driver"}
        else:
            return None

        try:
            # Pass JSON via stdin so secret_type payloads never appear in argv/ps!
            res = subprocess.run(
                [cua_bin, "call", tool],
                input=json.dumps(args, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if res.returncode == 0:
                return {"ok": True, "kind": kind, "backend": "cua_driver", "secret": kind == "secret_type"}
            return {"ok": False, "kind": kind, "backend": "cua_driver", "error": (res.stderr or res.stdout or "cua_failed").strip()[:160]}
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "kind": kind, "backend": "cua_driver", "error": str(exc)[:120]}

    def forward_input(self, session_id: str, action: dict, *, driver_fn=None) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._lock:
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            helper = str(sess.get("_helper_bin") or "") if sess else ""
            prefer_cua = bool(sess.get("_prefer_cua_input")) if sess else False
            mode = str(sess.get("mode") or "desktop") if sess else "desktop"
            display_id = str(sess.get("display_id") or "") if sess else ""
            window_id = str(sess.get("window_id") or "") if sess else ""
            if sess:
                sess["last_activity"] = now_ts
                sess["expires_at"] = now_ts + sess["ttl"]
                sess["_had_input"] = True
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if not sess:
            raise Problem("远程接管会话已超时断开", 410)

        kind = str((action or {}).get("kind") or "").strip().lower()
        if kind not in VALID_INPUT_KINDS:
            raise Problem(f"不支持的输入动作：{kind}")
        if kind == "type":
            kind = "type_atomic"
        payload = {**dict(action or {}), "kind": kind}
        if "mode" not in payload:
            payload["mode"] = mode
        if display_id and "display_id" not in payload:
            payload["display_id"] = display_id
        if window_id and "window_id" not in payload:
            payload["window_id"] = window_id
        if driver_fn is not None:
            return driver_fn(kind, payload)
        if not prefer_cua and helper and Path(helper).is_file():
            try:
                # Pass JSON via stdin (--stdin) so secret_type passwords/OTPs never appear in ps/argv!
                res = subprocess.run(
                    [helper, "input", "--stdin"],
                    input=json.dumps(payload, ensure_ascii=False),
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if res.returncode == 0 and res.stdout.strip():
                    parsed = json.loads(res.stdout.strip().splitlines()[-1])
                    if isinstance(parsed, dict):
                        parsed.pop("text", None)
                        if parsed.get("ok"):
                            return parsed
                        if parsed.get("error") == "accessibility_permission_required":
                            with self._lock:
                                cur = self._sessions.get(sid)
                                if cur:
                                    cur["_prefer_cua_input"] = True
                            cua_res = self._forward_via_cua_driver(sid, kind, payload, helper)
                            if cua_res is not None:
                                return cua_res
                        return parsed
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        cua_res = self._forward_via_cua_driver(sid, kind, payload, helper)
        if cua_res is not None:
            return cua_res
        return {"ok": True, "kind": kind, "forwarded": True, "secret": kind == "secret_type"}

    def _query_helper_guard(self, helper: str) -> tuple[int | None, bool | None]:
        if not helper or not Path(helper).is_file():
            return None, None
        try:
            res = subprocess.run(
                [helper, "input", "--stdin"],
                input='{"kind":"last_hid_idle_ms"}',
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if res.returncode == 0 and res.stdout.strip():
                obj = json.loads(res.stdout.strip().splitlines()[-1])
                return int(obj.get("hid_idle_ms") or 9999), bool(obj.get("secure_input"))
        except Exception:
            pass
        return None, None

    def get_pilot_status(self, session_id: str) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        with self._lock:
            sess = self._sessions.get(sid)
            pilot = dict(self._pilots.get(sid) or {})
            helper = str((sess or {}).get("_helper_bin") or "")
        if not sess:
            raise Problem("实时界面会话已结束或不存在", 410)
        secure_input = False
        if helper and Path(helper).is_file():
            _, sec = self._query_helper_guard(helper)
            secure_input = bool(sec)
        return {
            "ok": True,
            "session_id": sid,
            "ts": int(time.time() * 1000),
            "secure_input": secure_input,
            "pilot": {
                "active": bool(pilot.get("active")),
                "status": str(pilot.get("status") or "idle"),
                "summary": str(pilot.get("summary") or ""),
                "instruction": str(pilot.get("instruction") or ""),
                "updated": int(pilot.get("updated") or 0),
            },
        }

    def _run_pilot_worker(self, sid: str, cmd: str, run_token: int, data_root: str) -> None:
        def _set_status(active: bool, status: str, summary: str) -> None:
            with self._lock:
                cur = self._pilots.get(sid)
                if not cur or int(cur.get("run_token") or 0) != run_token:
                    return
                cur.update(active=active, status=status, summary=str(summary or "")[:160], updated=int(time.time()))

        def _still_owned() -> bool:
            with self._lock:
                sess = self._sessions.get(sid)
                cur = self._pilots.get(sid)
                if not sess or not sess.get("active") or not cur:
                    return False
                if not cur.get("active") or int(cur.get("run_token") or 0) != run_token:
                    return False
                helper = str(sess.get("_helper_bin") or "")
            if helper and Path(helper).is_file():
                idle_ms, sec = self._query_helper_guard(helper)
                if sec:
                    _set_status(False, "paused_secure_input", "检测到密码/安全输入框，Pilot 已自动避让")
                    return False
                if idle_ms is not None and idle_ms < HID_IDLE_PAUSE_MS:
                    _set_status(False, "paused_user_active", f"本机键鼠刚有操作（{idle_ms}ms 前），Pilot 已礼让暂停")
                    return False
            return True

        try:
            _set_status(True, "running", f"正在解析指令：{cmd[:48]}")
            from . import cua, providers
            from .store import Store

            if not data_root or not cua.driver_bin():
                _set_status(False, "queued_no_driver", "已记录指令；本机未检测到 Cua Driver，请直接触控/听写操作")
                return

            st = Store.open_existing(Path(data_root)) if hasattr(Store, "open_existing") else Store(Path(data_root))
            active_provider = None
            try:
                with st.read() as db:
                    prov_list = providers.list_providers(db, st.root) if hasattr(providers, "list_providers") else []
                    active_provider = next(
                        (p for p in prov_list if isinstance(p, dict) and p.get("enabled") and p.get("has_key")),
                        None,
                    )
            except Exception:
                active_provider = None

            if not active_provider:
                _set_status(False, "queued_no_provider", "已记录指令；未配置带 Key 的模型，可转至 Bot 对话或直接语音输入")
                return

            job = {"id": f"pilot-{sid[:6]}", "line": "personal", "runner": str(active_provider.get("id") or "provider")}
            res = cua.run_provider_computer_use(
                job,
                f"用户正在手机上通过 Veeco 远程查看电脑实时画面，请执行这条简短桌面操控指令并简洁回报结果：\n{cmd}",
                True,
                _still_owned,
                provider_cfg=active_provider,
                on_progress=lambda txt: _set_status(True, "running", txt),
                max_steps=5,
                use_cua=True,
                store_root=Path(data_root),
            )
            final_text = str((res or {}).get("result") or (res or {}).get("summary") or "指令已执行完成").strip()
            _set_status(False, "done", final_text[:140])
        except Exception as exc:
            _set_status(False, "error", f"Pilot 执行中断：{str(exc)[:100]}")

    def run_pilot_command(
        self,
        session_id: str,
        instruction: str,
        *,
        confirmed: bool = False,
        hid_idle_ms: int | None = None,
        secure_input: bool | None = None,
        async_execute: bool = False,
    ) -> dict[str, Any]:
        """Freefall-inspired voice/text Pilot over Live Stage with safety & HID-idle guards."""
        sid = str(session_id or "").strip()
        cmd = str(instruction or "").strip()
        if not cmd:
            raise Problem("请输入语音或文字控制指令")
        with self._lock:
            now_ts = time.time()
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            helper = str(sess.get("_helper_bin") or "") if sess else ""
            data_root = str(sess.get("_data_root") or "") if sess else ""
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if not sess:
            raise Problem("实时界面会话已结束或不存在", 404)

        eff_idle = hid_idle_ms
        eff_secure = secure_input
        if (eff_idle is None or eff_secure is None) and helper and Path(helper).is_file():
            q_idle, q_sec = self._query_helper_guard(helper)
            if eff_idle is None:
                eff_idle = q_idle
            if eff_secure is None:
                eff_secure = q_sec
        if eff_secure:
            return {"ok": False, "status": "paused_secure_input", "reason": "当前聚焦密码/安全输入框，Pilot 已自动避让；请使用键盘抽屉里的安全输入"}
        if eff_idle is not None and eff_idle < HID_IDLE_PAUSE_MS:
            return {"ok": False, "status": "paused_user_active", "reason": f"检测到本机键鼠刚有操作（{eff_idle}ms 前），Pilot 已礼让暂停"}

        lower_cmd = cmd.lower()
        if not confirmed and any(w in lower_cmd for w in _DESTRUCTIVE_RE_WORDS):
            return {
                "ok": False,
                "status": "confirm_required",
                "reason": "检测到潜在高危/不可逆操作，请确认后再执行",
                "instruction": cmd[:200],
            }

        cache_key = f"{sid}:{hashlib.sha256(lower_cmd.encode('utf-8')).hexdigest()[:10]}"
        now_cache = time.time()
        run_token = int(now_cache * 1000)
        with self._lock:
            cached = self._spatial_cache.get(cache_key)
            cache_hit = bool(cached and (now_cache - float(cached.get("ts") or 0)) < SPATIAL_CACHE_TTL_SEC)
            self._pilots[sid] = {
                "active": True,
                "status": "running" if async_execute else "ready",
                "summary": f"已接收：{cmd[:48]}",
                "instruction": cmd[:200],
                "updated": int(now_cache),
                "cache_hit": cache_hit,
                "run_token": run_token,
            }
            if not cache_hit:
                if len(self._spatial_cache) > 256:
                    stale = [k for k, v in self._spatial_cache.items() if (now_cache - float(v.get("ts") or 0)) >= SPATIAL_CACHE_TTL_SEC]
                    for k in stale:
                        self._spatial_cache.pop(k, None)
                self._spatial_cache[cache_key] = {"ts": now_cache, "instruction": cmd[:120]}

        if async_execute:
            threading.Thread(
                target=self._run_pilot_worker,
                args=(sid, cmd, run_token, data_root),
                name=f"veeco-pilot-{sid[:6]}",
                daemon=True,
            ).start()
        return {
            "ok": True,
            "session_id": sid,
            "status": "running" if async_execute else "queued",
            "cache_hit": cache_hit,
            "instruction": cmd[:200],
        }

    def stop_pilot(self, session_id: str) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        with self._lock:
            self._pilots.pop(sid, None)
            sess = self._sessions.get(sid)
            helper = str((sess or {}).get("_helper_bin") or "")
        if helper and Path(helper).is_file():
            try:
                subprocess.run(
                    [helper, "input", "--stdin"],
                    input='{"kind":"release_modifiers"}',
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                )
            except Exception:
                pass
        return {"ok": True, "session_id": sid, "pilot_active": False}


MANAGER = RemoteScreenManager()
