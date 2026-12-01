"""On-demand, idle-expiring low-FPS single-window / desktop remote takeover."""
from __future__ import annotations

import secrets
import tempfile
import threading
import time
from pathlib import Path

from . import platform_os
from .store import Problem

IDLE_TIMEOUT_SEC = 120.0
MIN_FRAME_INTERVAL = 0.5  # <= 2 FPS cap to protect bandwidth and battery


class RemoteScreenManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}

    def _prune_locked(self, now_ts: float) -> None:
        expired = [sid for sid, s in self._sessions.items() if float(s.get("expires_at") or 0) <= now_ts]
        for sid in expired:
            self._sessions.pop(sid, None)

    def start_session(
        self,
        *,
        task_id: str = "",
        line_id: str = "personal",
        mode: str = "window",
        window_title: str = "",
        ttl_seconds: float = IDLE_TIMEOUT_SEC,
    ) -> dict:
        clean_mode = "desktop" if str(mode or "").strip().lower() == "desktop" else "window"
        ttl = max(15.0, min(float(ttl_seconds or IDLE_TIMEOUT_SEC), 600.0))
        now_ts = time.time()
        with self._lock:
            self._prune_locked(now_ts)
            sid = secrets.token_hex(8)
            sess = {
                "session_id": sid,
                "task_id": str(task_id or "").strip(),
                "line_id": str(line_id or "personal").strip() or "personal",
                "mode": clean_mode,
                "window_title": str(window_title or "").strip()[:160],
                "created": int(now_ts),
                "last_activity": now_ts,
                "expires_at": now_ts + ttl,
                "ttl": ttl,
                "last_frame_ts": 0.0,
                "last_frame_bytes": b"",
                "active": True,
            }
            self._sessions[sid] = sess
            return self._public(sess, now_ts)

    def stop_session(self, session_id: str) -> dict:
        sid = str(session_id or "").strip()
        with self._lock:
            sess = self._sessions.pop(sid, None)
        if not sess:
            raise Problem("远程屏幕接管会话已结束或不存在", 404)
        return {"session_id": sid, "active": False, "stopped": True}

    def list_sessions(self) -> list[dict]:
        now_ts = time.time()
        with self._lock:
            self._prune_locked(now_ts)
            return [self._public(s, now_ts) for s in self._sessions.values()]

    def _public(self, s: dict, now_ts: float) -> dict:
        return {
            "session_id": s["session_id"],
            "task_id": s["task_id"],
            "line_id": s["line_id"],
            "mode": s["mode"],
            "window_title": s["window_title"],
            "created": s["created"],
            "expires_at": int(s["expires_at"]),
            "remaining_sec": max(0, int(s["expires_at"] - now_ts)),
            "active": True,
        }

    def capture_frame(self, session_id: str, *, capture_fn=None) -> bytes:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._lock:
            self._prune_locked(now_ts)
            sess = self._sessions.get(sid)
            if not sess:
                raise Problem("远程接管会话已超时断开，请重新按需开启", 410)
            sess["last_activity"] = now_ts
            sess["expires_at"] = now_ts + sess["ttl"]
            if sess["last_frame_bytes"] and (now_ts - float(sess["last_frame_ts"] or 0.0)) < MIN_FRAME_INTERVAL:
                return sess["last_frame_bytes"]
            win_title = sess["window_title"] if sess["mode"] == "window" else ""

        if capture_fn is not None:
            raw = capture_fn(win_title)
        else:
            with tempfile.TemporaryDirectory(prefix="veeco-rscreen-") as td:
                out_png = Path(td) / "frame.png"
                ok = platform_os.capture_screen_png(out_png, window_title=win_title)
                if not ok or not out_png.is_file():
                    raise Problem("系统屏幕录制权限未授权或当前环境不支持抓屏", 503)
                raw = out_png.read_bytes()

        with self._lock:
            if sid in self._sessions:
                self._sessions[sid]["last_frame_ts"] = time.time()
                self._sessions[sid]["last_frame_bytes"] = raw
        return raw

    def forward_input(self, session_id: str, action: dict, *, driver_fn=None) -> dict:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        with self._lock:
            self._prune_locked(now_ts)
            sess = self._sessions.get(sid)
            if not sess:
                raise Problem("远程接管会话已超时断开", 410)
            sess["last_activity"] = now_ts
            sess["expires_at"] = now_ts + sess["ttl"]
        kind = str((action or {}).get("kind") or "").strip().lower()
        if kind not in ("click", "type", "key"):
            raise Problem("仅支持 click / type / key 受控输入")
        if driver_fn is not None:
            return driver_fn(kind, action)
        return {"ok": True, "kind": kind, "forwarded": True}


MANAGER = RemoteScreenManager()
