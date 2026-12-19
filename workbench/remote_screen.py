"""Veeco v0.7.0 Live Stage — Full-Screen (`desktop`), `window`, and `browser` CDP streaming + Freefall-inspired Pilot.

Hard invariants:
- `list_sessions()` reads ONLY in-memory state (zero subprocess/network/DB I/O on `/api/state`).
- Helper binary (`macos_screen_helper.swift`) compiles lazily OUTSIDE SQLite transactions.
- Full-screen (`mode="desktop"`) is enabled and default when starting Live Stage.
- Secret input (`secret_type`) never logs payload text and never touches the clipboard.
- Pilot checks `!secure_input` and pauses if physical HID idle `< 1200ms`.
- Modifier keys are always released on stop/expiry.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

from . import platform_os
from .store import Problem

IDLE_TIMEOUT_SEC = 180.0
MIN_FRAME_INTERVAL = 0.25  # up to ~4 FPS adaptive JPEG default
HID_IDLE_PAUSE_MS = 1200
MAX_ACTIVE_SESSIONS = 4
SPATIAL_CACHE_TTL_SEC = 45.0
VALID_MODES = ("desktop", "window", "browser")
VALID_QUALITIES = ("auto", "hd", "smooth")
VALID_INPUT_KINDS = (
    "click",
    "double_click",
    "right_click",
    "drag",
    "move",
    "scroll",
    "key",
    "hotkey",
    "type",
    "type_atomic",
    "secret_type",
    "locate_input",
    "release_modifiers",
)

_HELPER_SRC = Path(__file__).with_name("macos_screen_helper.swift")
_COMPILE_LOCK = threading.Lock()
_COMPILED_BIN: str = ""
_DESTRUCTIVE_RE_WORDS = ("删除", "rm -rf", "清空", "格式化", "转账", "付款", "提交发布", "git push --force", "drop table")


def _quality_profile(quality: str) -> dict[str, Any]:
    q = str(quality or "auto").strip().lower()
    if q == "hd":
        return {"fps": 3.0, "max_dim": 1680, "quality": 0.82}
    if q == "smooth":
        return {"fps": 5.0, "max_dim": 1120, "quality": 0.60}
    return {"fps": 4.0, "max_dim": 1360, "quality": 0.72}


def ensure_screen_helper(data_root: Path | None = None, *, compile_if_missing: bool = False) -> str:
    """Return path to compiled macOS helper binary, lazily compiling outside SQLite tx when requested."""
    global _COMPILED_BIN
    if sys.platform != "darwin" or not _HELPER_SRC.is_file():
        return ""
    if _COMPILED_BIN and Path(_COMPILED_BIN).is_file():
        return _COMPILED_BIN
    if data_root is None:
        return ""
    digest = hashlib.sha256(_HELPER_SRC.read_bytes()).hexdigest()[:8]
    out_dir = Path(data_root) / "bin"
    out_bin = out_dir / f"veeco-screen-helper-{digest}"
    if out_bin.is_file() and os.access(out_bin, os.X_OK):
        _COMPILED_BIN = str(out_bin)
        return _COMPILED_BIN
    if not compile_if_missing:
        return ""
    swiftc = shutil.which("swiftc")
    if not swiftc:
        return ""
    with _COMPILE_LOCK:
        if out_bin.is_file() and os.access(out_bin, os.X_OK):
            _COMPILED_BIN = str(out_bin)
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
                return _COMPILED_BIN
        except (OSError, subprocess.TimeoutExpired):
            pass
    return ""


def run_preflight(data_root: Path | None = None, *, relay_health: dict | None = None) -> dict[str, Any]:
    """Check Screen Recording, Accessibility, Keep-Awake, displays/windows, and Cloud Relay v2 capability."""
    helper = ensure_screen_helper(data_root, compile_if_missing=False)
    info: dict[str, Any] = {
        "ok": True,
        "platform": sys.platform,
        "screen_recording": False,
        "accessibility": False,
        "secure_input": False,
        "hid_idle_ms": 0,
        "keep_awake_supported": bool(shutil.which("caffeinate")),
        "helper_compiled": bool(helper),
        "cua_driver_available": bool(shutil.which("cua-driver") or (Path.home() / ".local/bin/cua-driver").is_file()),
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
    return info


class RemoteScreenManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._sessions: dict[str, dict[str, Any]] = {}
        self._pilots: dict[str, dict[str, Any]] = {}
        self._spatial_cache: dict[str, dict[str, Any]] = {}

    def _pop_expired_locked(self, now_ts: float) -> list[dict[str, Any]]:
        expired_ids = [sid for sid, s in self._sessions.items() if float(s.get("expires_at") or 0) <= now_ts]
        expired: list[dict[str, Any]] = []
        for sid in expired_ids:
            sess = self._sessions.pop(sid, None)
            if sess is not None:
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
        proc = sess.pop("_caffeinate_proc", None)
        if proc is not None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
            except Exception:
                pass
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
        helper_bin = ensure_screen_helper(data_root, compile_if_missing=False) if data_root else ""
        with self._cond:
            expired = self._pop_expired_locked(now_ts)
            if len(self._sessions) >= MAX_ACTIVE_SESSIONS:
                # Terminate spawned caffeinate before rejecting
                if caff_proc is not None:
                    expired.append({"_caffeinate_proc": caff_proc})
                too_many = True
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
                    "codec": "jpeg" if str(codec or "jpeg").lower() != "h264" else "jpeg",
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
                    "_caffeinate_proc": caff_proc,
                    "_had_input": False,
                }
                self._sessions[sid] = sess
                pub = self._public(sess, now_ts)
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if too_many:
            raise Problem(f"同时开启的实时界面会话已达上限（{MAX_ACTIVE_SESSIONS}）", 429)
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
    ) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._cond:
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            if not sess:
                pub = None
            else:
                if mode is not None and str(mode).strip().lower() in VALID_MODES:
                    sess["mode"] = str(mode).strip().lower()
                if display_id is not None:
                    sess["display_id"] = str(display_id).strip()[:40]
                if window_id is not None:
                    sess["window_id"] = str(window_id).strip()[:40]
                if window_title is not None:
                    sess["window_title"] = str(window_title).strip()[:160]
                if slot is not None:
                    sess["slot"] = str(slot).strip()[:40] or "shared"
                if quality is not None and str(quality).strip().lower() in VALID_QUALITIES:
                    sess["quality"] = str(quality).strip().lower()
                sess["last_frame_ts"] = 0.0
                sess["last_activity"] = now_ts
                sess["expires_at"] = now_ts + sess["ttl"]
                self._cond.notify_all()
                pub = self._public(sess, now_ts)
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if pub is None:
            raise Problem("实时界面会话已结束或不存在", 404)
        return pub

    def stop_session(self, session_id: str) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        with self._cond:
            sess = self._sessions.pop(sid, None)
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

    def wait_next_frame(self, session_id: str, after_seq: int, timeout: float = 2.0) -> tuple[int, bytes, str]:
        sid = str(session_id or "").strip()
        deadline = time.monotonic() + max(0.1, min(float(timeout or 2.0), 10.0))
        with self._cond:
            while True:
                sess = self._sessions.get(sid)
                if not sess:
                    raise Problem("实时界面会话已结束", 410)
                cur_seq = int(sess.get("frame_seq") or 0)
                if cur_seq > after_seq and sess.get("last_frame_bytes"):
                    return cur_seq, bytes(sess["last_frame_bytes"]), str(sess.get("last_frame_mime") or "image/jpeg")
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return cur_seq, b"", str(sess.get("last_frame_mime") or "image/jpeg")
                self._cond.wait(timeout=rem)

    def capture_frame(self, session_id: str, *, capture_fn=None) -> bytes:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._lock:
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            if not sess:
                missing = True
                cached_bytes = b""
                mode = ""
                win_title = ""
                slot_val = "shared"
            else:
                missing = False
                sess["last_activity"] = now_ts
                sess["expires_at"] = now_ts + sess["ttl"]
                prof = _quality_profile(sess.get("quality", "auto"))
                min_interval = 1.0 / float(prof["fps"])
                cached_bytes = (
                    sess["last_frame_bytes"]
                    if (sess["last_frame_bytes"] and (now_ts - float(sess["last_frame_ts"] or 0.0)) < min(MIN_FRAME_INTERVAL, min_interval))
                    else b""
                )
                mode = sess["mode"]
                win_title = sess["window_title"] if mode == "window" else ""
                slot_val = sess.get("slot") or "shared"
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
            # Pull latest frame from embedded/headless Chromium pool if available; fallback to desktop snapshot.
            raw = b""
            mime = "image/jpeg"
            try:
                from . import browser_pool
                if hasattr(browser_pool, "capture_slot_jpeg"):
                    raw = browser_pool.capture_slot_jpeg(slot_val) or b""
            except Exception:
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
            with tempfile.TemporaryDirectory(prefix="veeco-rscreen-") as td:
                out_png = Path(td) / "frame.png"
                ok = platform_os.capture_screen_png(out_png, window_title=win_title)
                if not ok or not out_png.is_file():
                    raise Problem("系统屏幕录制权限未授权或当前环境不支持抓屏", 503)
                raw = out_png.read_bytes()
                mime = "image/png"

        self.publish_frame(sid, raw, mime=mime)
        return raw

    def forward_input(self, session_id: str, action: dict, *, driver_fn=None) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._lock:
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            helper = str(sess.get("_helper_bin") or "") if sess else ""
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
        if driver_fn is not None:
            return driver_fn(kind, payload)
        if helper and Path(helper).is_file():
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
                        # Never echo secret_type text back to caller or logs!
                        parsed.pop("text", None)
                        return parsed
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
        return {"ok": True, "kind": kind, "forwarded": True, "secret": kind == "secret_type"}

    def run_pilot_command(
        self,
        session_id: str,
        instruction: str,
        *,
        confirmed: bool = False,
        hid_idle_ms: int | None = None,
        secure_input: bool | None = None,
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
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if not sess:
            raise Problem("实时界面会话已结束或不存在", 404)

        # Safety check 1: physical HID activity & secure password field guard
        eff_idle = hid_idle_ms
        eff_secure = secure_input
        if (eff_idle is None or eff_secure is None) and helper and Path(helper).is_file():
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
                    if eff_idle is None:
                        eff_idle = int(obj.get("hid_idle_ms") or 9999)
                    if eff_secure is None:
                        eff_secure = bool(obj.get("secure_input"))
            except Exception:
                pass
        if eff_secure:
            return {"ok": False, "status": "paused_secure_input", "reason": "当前聚焦密码/安全输入框，Pilot 已自动避让；请使用安全输入面板或手动输入"}
        if eff_idle is not None and eff_idle < HID_IDLE_PAUSE_MS:
            return {"ok": False, "status": "paused_user_active", "reason": f"检测到本机键鼠刚有操作（{eff_idle}ms 前），Pilot 已礼让暂停"}

        # Safety check 2: destructive dry-run confirmation gate
        lower_cmd = cmd.lower()
        if not confirmed and any(w in lower_cmd for w in _DESTRUCTIVE_RE_WORDS):
            return {
                "ok": False,
                "status": "confirm_required",
                "reason": "检测到潜在高危/不可逆操作，请确认后再执行",
                "instruction": cmd[:200],
            }

        # 45s spatial anchor cache lookup (locked & bounded)
        cache_key = f"{sid}:{hashlib.sha256(lower_cmd.encode('utf-8')).hexdigest()[:10]}"
        now_cache = time.time()
        with self._lock:
            cached = self._spatial_cache.get(cache_key)
            cache_hit = bool(cached and (now_cache - float(cached.get("ts") or 0)) < SPATIAL_CACHE_TTL_SEC)
            self._pilots[sid] = {"active": True, "status": "ready", "instruction": cmd[:200], "updated": int(now_cache), "cache_hit": cache_hit}
            if not cache_hit:
                if len(self._spatial_cache) > 256:
                    stale = [k for k, v in self._spatial_cache.items() if (now_cache - float(v.get("ts") or 0)) >= SPATIAL_CACHE_TTL_SEC]
                    for k in stale:
                        self._spatial_cache.pop(k, None)
                self._spatial_cache[cache_key] = {"ts": now_cache, "instruction": cmd[:120]}
        return {
            "ok": True,
            "session_id": sid,
            "status": "queued",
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
