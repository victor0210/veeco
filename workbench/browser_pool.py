"""Per-agent persistent Chrome CDP browser pool + real-time CDP Screencast takeover."""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

try:
    import websocket as _ws_mod
except ImportError:  # pragma: no cover - optional only in stripped envs
    _ws_mod = None

VIEWPORT_W = 1280
VIEWPORT_H = 820

DEFAULT_SLOTS = {
    "antigravity": {"port": 9301, "label": "Antigravity 专属浏览器"},
    "codex": {"port": 9302, "label": "Codex 专属浏览器"},
    "deepseek": {"port": 9303, "label": "DeepSeek 专属浏览器"},
    "shared": {"port": 9304, "label": "通用托管浏览器"},
    "claude": {"port": 9300, "label": "Claude Code 专属浏览器"},
}

CUSTOM_PORT_RANGE = range(9305, 9350)
SLOT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

_SPECIAL_KEYS = {
    "Enter": ("Enter", 13),
    "Return": ("Enter", 13),
    "Backspace": ("Backspace", 8),
    "Tab": ("Tab", 9),
    "Escape": ("Escape", 27),
    "Delete": ("Delete", 46),
    "ArrowLeft": ("ArrowLeft", 37),
    "ArrowUp": ("ArrowUp", 38),
    "ArrowRight": ("ArrowRight", 39),
    "ArrowDown": ("ArrowDown", 40),
    "Home": ("Home", 36),
    "End": ("End", 35),
    "PageUp": ("PageUp", 33),
    "PageDown": ("PageDown", 34),
    "Space": (" ", 32),
    " ": (" ", 32),
}


def pool_root() -> Path:
    env = (os.getenv("APLIOT_BROWSER_POOL_DIR") or "").strip()
    root = Path(env).expanduser() if env else (Path.home() / ".apliot" / "browser-pool")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root


def _ensure_dirs(root: Path | None = None) -> tuple[Path, Path, Path]:
    r = root or pool_root()
    prof = r / "profiles"
    state = r / "state"
    for d in (prof, state):
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return r, prof, state


def chrome_bin() -> str:
    env = os.getenv("APLIOT_CHROME_BIN")
    if env is not None:
        candidate = env.strip()
        if not candidate:
            return ""
        p = Path(candidate).expanduser()
        return str(p) if (p.is_file() and os.access(p, os.X_OK)) else (shutil.which(candidate) or "")
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    for item in candidates:
        if item and Path(item).is_file() and os.access(item, os.X_OK):
            return str(item)
    try:
        from . import platform_os
        return platform_os.find_chrome_binary("")
    except Exception:
        return ""


def chrome_available() -> bool:
    return bool(chrome_bin())


def _sanitize_slot(name: str) -> str:
    slot = str(name or "").strip().lower()
    if not SLOT_NAME_RE.match(slot):
        raise ValueError("无效的浏览器槽位名称（仅支持小写字母、数字、下划线或连字符，1–32 位）")
    return slot


def line_slot_name(line_id: str) -> str:
    """Map an organization line id deterministically to an isolated Chrome slot name."""
    raw = str(line_id or "").strip().lower()
    if raw.startswith("line_") and SLOT_NAME_RE.match(raw):
        return raw
    slug = re.sub(r"[^a-z0-9_-]+", "_", raw).strip("_-")
    if not slug:
        slug = "personal"
    return f"line_{slug[:26]}"


def slot_for_line(
    line_id: str,
    line_name: str = "",
    *,
    create: bool = True,
    root: Path | None = None,
) -> dict:
    """Resolve or create an org-line isolated browser slot with friendly label."""
    slot = line_slot_name(line_id)
    spec = slot_spec(slot, create_custom=create, root=root)
    clean_name = str(line_name or "").strip()[:24]
    if clean_name:
        desired_label = f"{clean_name} 浏览器"
        if spec.get("label") != desired_label:
            r, _, _ = _ensure_dirs(root)
            reg = _load_registry(r)
            if slot in reg and isinstance(reg[slot], dict):
                reg[slot]["label"] = desired_label
                _save_registry(r, reg)
                spec["label"] = desired_label
    return spec


def _load_registry(root: Path) -> dict[str, dict]:
    reg_path = root / "registry.json"
    if not reg_path.is_file():
        return {}
    try:
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_registry(root: Path, data: dict[str, dict]) -> None:
    reg_path = root / "registry.json"
    reg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        reg_path.chmod(0o600)
    except OSError:
        pass


def slot_spec(name: str, *, create_custom: bool = True, root: Path | None = None) -> dict:
    slot = _sanitize_slot(name)
    r, profiles_dir, state_dir = _ensure_dirs(root)
    if slot in DEFAULT_SLOTS:
        meta = dict(DEFAULT_SLOTS[slot])
    else:
        reg = _load_registry(r)
        if slot in reg:
            meta = dict(reg[slot])
        elif create_custom:
            used_ports = {v["port"] for v in DEFAULT_SLOTS.values()} | {
                int(v.get("port") or 0) for v in reg.values() if isinstance(v, dict)
            }
            free_port = next((p for p in CUSTOM_PORT_RANGE if p not in used_ports), None)
            if free_port is None:
                raise RuntimeError("自定义浏览器槽位已达上限（9305–9349）")
            meta = {"port": free_port, "label": f"{slot} 专属浏览器"}
            reg[slot] = meta
            _save_registry(r, reg)
        else:
            raise ValueError(f"未注册的浏览器槽位: {slot}")
    prof_dir = profiles_dir / slot
    prof_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    return {
        "slot": slot,
        "port": int(meta["port"]),
        "label": str(meta.get("label") or f"{slot} 专属浏览器"),
        "profile_dir": str(prof_dir),
        "state_file": str(state_dir / f"{slot}.json"),
        "cdp_url": f"http://127.0.0.1:{int(meta['port'])}",
        "builtin": slot in DEFAULT_SLOTS,
    }


def _all_slot_specs(root: Path | None = None) -> list[dict]:
    r, _, _ = _ensure_dirs(root)
    reg = _load_registry(r)
    names = list(DEFAULT_SLOTS.keys()) + [k for k in sorted(reg) if k not in DEFAULT_SLOTS]
    return [slot_spec(n, create_custom=False, root=r) for n in names]


def _port_open(port: int, timeout: float = 0.04) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _read_state_file(path: str | Path) -> dict:
    p = Path(path)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state_file(path: str | Path, data: dict) -> None:
    p = Path(path)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        p.chmod(0o600)
    except OSError:
        pass


def _pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _http_json(url: str, *, method: str = "GET", timeout: float = 1.5):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


def _cdp_version(port: int, timeout: float = 0.6) -> dict | None:
    try:
        data = _http_json(f"http://127.0.0.1:{port}/json/version", timeout=timeout)
        return data if isinstance(data, dict) else None
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return None


def _cdp_tabs(port: int, timeout: float = 0.8) -> list[dict]:
    try:
        items = _http_json(f"http://127.0.0.1:{port}/json/list", timeout=timeout)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError):
        return []
    if not isinstance(items, list):
        return []
    pages = []
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "page":
            continue
        url = str(item.get("url") or "")
        if url.startswith(("devtools://", "chrome-extension://")):
            continue
        pages.append({
            "id": str(item.get("id") or ""),
            "title": str(item.get("title") or "") or url or "新标签页",
            "url": url,
            "ws_url": str(item.get("webSocketDebuggerUrl") or ""),
        })
    return pages


def _pick_target(tabs: list[dict], target_id: str | None = None, state: dict | None = None) -> dict | None:
    if target_id:
        for t in tabs:
            if t["id"] == target_id:
                return t
    last_id = (state or {}).get("active_tab_id")
    if last_id:
        for t in tabs:
            if t["id"] == last_id:
                return t
    return tabs[0] if tabs else None


def fast_slots_summary() -> dict:
    """Fast non-blocking snapshot summary (<5ms) suitable for /api/state polling."""
    has_chrome = chrome_available()
    slots = []
    running_count = 0
    for spec in _all_slot_specs():
        is_up = _port_open(spec["port"], timeout=0.03)
        st = _read_state_file(spec["state_file"]) if is_up else {}
        if is_up:
            running_count += 1
        slots.append({
            "slot": spec["slot"],
            "label": spec["label"],
            "port": spec["port"],
            "cdp_url": spec["cdp_url"],
            "running": is_up,
            "mode": str(st.get("mode") or ("headless" if is_up else "stopped")),
            "builtin": spec["builtin"],
        })
    return {
        "available": has_chrome,
        "running_count": running_count,
        "slots": slots,
    }


def _slot_status_for_spec(spec: dict) -> dict:
    ver = _cdp_version(spec["port"], timeout=0.35) if _port_open(spec["port"], timeout=0.05) else None
    running = ver is not None
    st = _read_state_file(spec["state_file"])
    tabs = _cdp_tabs(spec["port"], timeout=0.6) if running else []
    active = _pick_target(tabs, state=st) if tabs else None
    with _RELAYS_LOCK:
        relay = _RELAYS.get(spec["slot"])
        vw = int(relay._frame_w or VIEWPORT_W) if relay else VIEWPORT_W
        vh = int(relay._frame_h or VIEWPORT_H) if relay else VIEWPORT_H
    return {
        "slot": spec["slot"],
        "label": spec["label"],
        "port": spec["port"],
        "cdp_url": spec["cdp_url"],
        "profile_dir": spec["profile_dir"],
        "builtin": spec["builtin"],
        "running": running,
        "mode": str(st.get("mode") or "headless") if running else "stopped",
        "pid": int(st.get("pid") or 0) if running and _pid_alive(int(st.get("pid") or 0)) else 0,
        "browser": str(ver.get("Browser") or "") if ver else "",
        "tabs": tabs,
        "active_tab_id": active["id"] if active else "",
        "viewport_w": vw,
        "viewport_h": vh,
    }


def list_slots() -> list[dict]:
    """Full status of all configured slots including open page tabs for running browsers."""
    return [_slot_status_for_spec(spec) for spec in _all_slot_specs()]


def get_slot_status(slot_name: str) -> dict:
    spec = slot_spec(slot_name)
    return _slot_status_for_spec(spec)


def _cleanup_relay(slot: str) -> None:
    with _RELAYS_LOCK:
        relay = _RELAYS.pop(slot, None)
    if relay is not None:
        relay.close()


def _normalize_url(raw: str) -> str:
    s = str(raw or "").strip()
    if not s or s.startswith("about:") or "://" in s:
        return s
    host_part = s.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].lower()
    if (
        host_part == "localhost"
        or host_part.startswith("localhost:")
        or host_part == "127.0.0.1"
        or host_part.startswith("127.0.0.1:")
        or host_part == "0.0.0.0"
        or host_part.startswith("0.0.0.0:")
        or host_part == "[::1]"
        or host_part.startswith("[::1]:")
    ):
        return "http://" + s
    return "https://" + s


def ensure_slot(
    slot_name: str,
    *,
    mode: str = "headless",
    timeout: float = 8.0,
    initial_url: str = "about:blank",
) -> dict:
    """Start or attach to a persistent Chrome CDP instance for *slot_name*."""
    norm_mode = "visible" if str(mode or "").strip().lower() == "visible" else "headless"
    raw_url = str(initial_url or "").strip()
    start_url = raw_url if raw_url.startswith(("http://", "https://")) else "about:blank"
    spec = slot_spec(slot_name, create_custom=True)
    port = spec["port"]
    if _port_open(port, timeout=0.06) and _cdp_version(port, timeout=0.6):
        tabs = _cdp_tabs(port)
        if not tabs:
            try:
                _http_json(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
            except (urllib.error.URLError, OSError, ValueError):
                pass
        return get_slot_status(spec["slot"])

    binary = chrome_bin()
    if not binary:
        raise RuntimeError("本机未检测到 Google Chrome / Chromium（可设置 APLIOT_CHROME_BIN）")

    # Remove stale Chromium singleton lock left by an unclean exit while port is closed.
    prof = Path(spec["profile_dir"])
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lp = prof / lock_name
        if lp.is_symlink() or lp.exists():
            try:
                lp.unlink()
            except OSError:
                pass

    args = [
        binary,
        f"--user-data-dir={spec['profile_dir']}",
        f"--remote-debugging-port={port}",
        "--remote-debugging-address=127.0.0.1",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-background-networking",
        "--disable-default-apps",
        "--disable-features=Translate",
        "--use-mock-keychain",
        f"--window-size={VIEWPORT_W},{VIEWPORT_H}",
    ]
    if norm_mode == "headless":
        args.append("--headless=new")
        args.append("--force-device-scale-factor=2")
    args.append(start_url)

    log_path = pool_root() / "state" / f"{spec['slot']}.log"
    with open(os.devnull, "rb") as devnull, open(log_path, "ab") as logf:
        proc = subprocess.Popen(
            args,
            stdin=devnull,
            stdout=logf,
            stderr=logf,
            start_new_session=True,
        )

    _write_state_file(spec["state_file"], {
        "slot": spec["slot"],
        "port": port,
        "pid": proc.pid,
        "mode": norm_mode,
        "started_at": int(time.time()),
    })

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None and not _port_open(port, timeout=0.05):
            raise RuntimeError(f"启动 {spec['label']} 失败（Chrome 提前退出，退出码 {proc.returncode}）")
        if _cdp_version(port, timeout=0.4) is not None:
            tabs = _cdp_tabs(port)
            if not tabs:
                try:
                    _http_json(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
                except (urllib.error.URLError, OSError, ValueError):
                    pass
            return get_slot_status(spec["slot"])
        time.sleep(0.15)
    raise RuntimeError(f"等待 {spec['label']} CDP 端口 {port} 就绪超时")


def stop_slot(slot_name: str, *, timeout: float = 4.0) -> dict:
    spec = slot_spec(slot_name, create_custom=False)
    _cleanup_relay(spec["slot"])
    port = spec["port"]
    st = _read_state_file(spec["state_file"])
    pid = int(st.get("pid") or 0)

    # Try graceful CDP Browser.close first if websocket-client is available.
    ver = _cdp_version(port, timeout=0.35) if _port_open(port, timeout=0.05) else None
    ws_browser = str((ver or {}).get("webSocketDebuggerUrl") or "")
    if ws_browser and _ws_mod is not None:
        try:
            ws = _ws_mod.create_connection(ws_browser, timeout=1.5, suppress_origin=True)
            ws.send(json.dumps({"id": 1, "method": "Browser.close", "params": {}}))
            ws.close()
        except Exception:
            pass

    if pid and _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _port_open(port, timeout=0.05) and not _pid_alive(pid):
            break
        time.sleep(0.1)
    if pid and _pid_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    _write_state_file(spec["state_file"], {**st, "pid": 0, "mode": "stopped", "stopped_at": int(time.time())})
    return get_slot_status(spec["slot"])


def switch_mode(slot_name: str, mode: str) -> dict:
    target_mode = "visible" if str(mode or "").strip().lower() == "visible" else "headless"
    cur = get_slot_status(slot_name)
    if cur["running"] and cur["mode"] == target_mode:
        return cur
    active_url = "about:blank"
    if cur["running"]:
        tabs = cur.get("tabs") or []
        active_id = cur.get("active_tab_id") or ""
        chosen = next((t for t in tabs if t.get("id") == active_id), None) or next(
            (t for t in tabs if str(t.get("url") or "").startswith(("http://", "https://"))),
            None,
        )
        candidate_url = str((chosen or {}).get("url") or "").strip()
        if candidate_url.startswith(("http://", "https://")):
            active_url = candidate_url
        stop_slot(slot_name)
    return ensure_slot(slot_name, mode=target_mode, initial_url=active_url)


def reset_profile(slot_name: str) -> dict:
    spec = slot_spec(slot_name, create_custom=False)
    stop_slot(spec["slot"])
    prof = Path(spec["profile_dir"])
    if prof.exists():
        shutil.rmtree(prof, ignore_errors=True)
    prof.mkdir(parents=True, exist_ok=True, mode=0o700)
    return get_slot_status(spec["slot"])


class CdpSlotSession:
    """Thread-safe CDP target WebSocket session supporting live screencast + input forwarding."""

    def __init__(self, slot: str, port: int, state_file: str):
        if _ws_mod is None:
            raise RuntimeError("缺少 websocket-client 依赖，无法建立 CDP 实时视图")
        self.slot = slot
        self.port = int(port)
        self.state_file = state_file
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._ws = None
        self._target_id = ""
        self._ws_url = ""
        self._reader_thread = None
        self._next_id = 1
        self._pending: dict[int, dict] = {}
        self._pending_ev: dict[int, threading.Event] = {}
        self._viewers = 0
        self._screencasting = False
        self._frame_seq = 0
        self._frame_bytes = b""
        st_init = _read_state_file(state_file)
        init_w = int(st_init.get("viewport_w") or VIEWPORT_W)
        init_h = int(st_init.get("viewport_h") or VIEWPORT_H)
        if init_w < 360:
            init_w = VIEWPORT_W
        if init_h < 320:
            init_h = VIEWPORT_H
        self._frame_w = init_w
        self._frame_h = init_h
        self._target_w = init_w
        self._target_h = init_h
        self._target_dpr = 1.0
        self._quality_mode = "smooth"
        self._last_frame_at = 0.0
        self._last_auto_heal_at = 0.0
        self._auto_healing = False
        self._last_used = time.monotonic()

    def _connect_target(self, target_id: str | None = None) -> str:
        tabs = _cdp_tabs(self.port, timeout=1.0)
        if not tabs:
            created = _http_json(f"http://127.0.0.1:{self.port}/json/new?about:blank", method="PUT")
            if isinstance(created, dict) and created.get("id"):
                tabs = _cdp_tabs(self.port, timeout=1.0)
        st = _read_state_file(self.state_file)
        tab = _pick_target(tabs, target_id=target_id, state=st)
        if not tab or not tab.get("ws_url"):
            raise RuntimeError(f"槽位 {self.slot} 没有可用标签页")

        with self._lock:
            if self._ws is not None and self._target_id == tab["id"] and self._ws_url == tab["ws_url"]:
                return self._target_id
            self._close_ws_locked()
            ws = _ws_mod.create_connection(tab["ws_url"], timeout=4.0, suppress_origin=True)
            ws.settimeout(None)
            self._ws = ws
            self._target_id = tab["id"]
            self._ws_url = tab["ws_url"]
            self._screencasting = False
            st["active_tab_id"] = tab["id"]
            _write_state_file(self.state_file, st)
            t = threading.Thread(target=self._reader_loop, args=(ws,), daemon=True)
            self._reader_thread = t
            t.start()
        try:
            self.call("Page.enable", {}, timeout=2.5)
            self.call("Runtime.enable", {}, timeout=2.5)
            if str(st.get("mode") or "headless") != "visible":
                self._apply_headless_viewport(self._target_w, self._target_h, self._target_dpr)
            metrics = self.call("Page.getLayoutMetrics", {}, timeout=2.5)
            clv = metrics.get("cssLayoutViewport") or metrics.get("layoutViewport") or {}
            cw = int(clv.get("clientWidth") or 0)
            ch = int(clv.get("clientHeight") or 0)
            if cw > 0 and ch > 0:
                with self._lock:
                    self._frame_w = cw
                    self._frame_h = ch
        except Exception:
            pass
        if self._viewers > 0:
            self._ensure_screencast()
            try:
                self.capture_frame()
            except Exception:
                pass
        return tab["id"]

    def _close_ws_locked(self) -> None:
        ws = self._ws
        self._ws = None
        self._screencasting = False
        for ev in self._pending_ev.values():
            ev.set()
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def close(self) -> None:
        with self._lock:
            self._viewers = 0
            self._close_ws_locked()
            self._cond.notify_all()

    def _reader_loop(self, ws) -> None:
        while True:
            try:
                raw = ws.recv()
            except Exception:
                break
            if not raw:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            mid = msg.get("id")
            if mid is not None:
                with self._lock:
                    self._pending[mid] = msg
                    ev = self._pending_ev.get(mid)
                    if ev is not None:
                        ev.set()
                continue
            method = msg.get("method")
            if method == "Page.screencastFrame":
                params = msg.get("params") or {}
                sid = params.get("sessionId")
                b64 = params.get("data") or ""
                meta = params.get("metadata") or {}
                if sid is not None:
                    self._send_nowait("Page.screencastFrameAck", {"sessionId": sid}, ws=ws)
                if b64:
                    try:
                        jpg = base64.b64decode(b64)
                    except ValueError:
                        continue
                    dw = int(meta.get("deviceWidth") or 0)
                    dh = int(meta.get("deviceHeight") or 0)
                    heal_args = None
                    with self._cond:
                        self._frame_seq += 1
                        self._frame_bytes = jpg
                        if dw > 0 and dh > 0:
                            if (
                                self._target_dpr > 1.0
                                and abs(dw - round(self._target_w * self._target_dpr)) <= 4
                                and abs(dh - round(self._target_h * self._target_dpr)) <= 4
                            ):
                                self._frame_w = self._target_w
                                self._frame_h = self._target_h
                            else:
                                self._frame_w = dw
                                self._frame_h = dh
                        else:
                            self._frame_w = self._target_w or VIEWPORT_W
                            self._frame_h = self._target_h or VIEWPORT_H
                        now_mono = time.monotonic()
                        self._last_frame_at = now_mono
                        if (
                            self._viewers > 0
                            and self._target_w >= 360
                            and self._target_h >= 320
                            and not self._auto_healing
                            and (abs(self._frame_w - self._target_w) > 24 or abs(self._frame_h - self._target_h) > 24)
                            and (now_mono - self._last_auto_heal_at) >= 1.5
                        ):
                            self._auto_healing = True
                            self._last_auto_heal_at = now_mono
                            heal_args = (self._target_w, self._target_h, self._target_dpr)
                        self._cond.notify_all()
                    if heal_args is not None:
                        threading.Thread(
                            target=self._auto_heal_viewport,
                            args=heal_args,
                            daemon=True,
                        ).start()
        with self._cond:
            if self._ws is ws:
                self._close_ws_locked()
                self._cond.notify_all()

    def _send_nowait(self, method: str, params: dict | None = None, *, ws=None) -> None:
        with self._lock:
            target_ws = ws or self._ws
            if target_ws is None:
                return
            cid = self._next_id
            self._next_id += 1
            payload = json.dumps({"id": cid, "method": method, "params": params or {}})
            try:
                target_ws.send(payload)
            except Exception:
                pass

    def call(self, method: str, params: dict | None = None, *, timeout: float = 5.0, target_id: str | None = None) -> dict:
        self._last_used = time.monotonic()
        self._connect_target(target_id=target_id)
        ev = threading.Event()
        with self._lock:
            ws = self._ws
            if ws is None:
                raise RuntimeError("CDP WebSocket 未连接")
            cid = self._next_id
            self._next_id += 1
            self._pending_ev[cid] = ev
            try:
                ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
            except Exception as exc:
                self._pending_ev.pop(cid, None)
                raise RuntimeError(f"CDP 发送失败: {exc}") from exc
        if not ev.wait(timeout):
            with self._lock:
                self._pending_ev.pop(cid, None)
            raise TimeoutError(f"CDP {method} 超时")
        with self._lock:
            self._pending_ev.pop(cid, None)
            msg = self._pending.pop(cid, {})
        if "error" in msg:
            err = msg["error"]
            raise RuntimeError(str(err.get("message") or err))
        return msg.get("result") or {}

    def set_quality_mode(self, mode: str) -> str:
        norm = "hd" if str(mode or "").strip().lower() == "hd" else "smooth"
        restart = False
        with self._lock:
            if self._quality_mode != norm:
                self._quality_mode = norm
                restart = bool(self._screencasting and self._viewers > 0)
        if restart:
            self._ensure_screencast(force_restart=True)
        return norm

    def _ensure_screencast(self, *, force_restart: bool = False) -> None:
        stop_first = False
        with self._lock:
            if self._screencasting:
                if not force_restart:
                    return
                self._screencasting = False
                stop_first = True
            self._screencasting = True
            is_hd = self._quality_mode == "hd"
            jpeg_q = 86 if is_hd else 74
            raw_w = self._target_w * self._target_dpr
            raw_h = self._target_h * self._target_dpr
            cap_w = 1920.0 if is_hd else 1280.0
            scale_down = min(1.0, cap_w / raw_w) if raw_w > cap_w else 1.0
            max_w = int(round(raw_w * scale_down))
            max_h = int(round(raw_h * scale_down))
        if stop_first:
            try:
                self._send_nowait("Page.stopScreencast", {})
            except Exception:
                pass
        try:
            self.call(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": jpeg_q,
                    "maxWidth": max(360, max_w),
                    "maxHeight": max(320, max_h),
                    "everyNthFrame": 1,
                },
                timeout=3.0,
            )
        except Exception:
            with self._lock:
                self._screencasting = False

    def _apply_headless_viewport(self, w: int, h: int, scale: float) -> None:
        self.call(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": w,
                "height": h,
                "deviceScaleFactor": scale,
                "mobile": False,
                "screenWidth": w,
                "screenHeight": h,
            },
            timeout=2.5,
        )
        try:
            win = self.call("Browser.getWindowForTarget", {}, timeout=1.5)
            wid = int((win or {}).get("windowId") or 0)
            if wid > 0:
                self.call(
                    "Browser.setWindowBounds",
                    {
                        "windowId": wid,
                        "bounds": {"width": w, "height": h + 88, "windowState": "normal"},
                    },
                    timeout=1.5,
                )
        except Exception:
            pass

    def ensure_viewport(self, width: int, height: int, dpr: float = 1.0) -> None:
        if int(width or 0) < 360 or int(height or 0) < 320:
            return
        w = max(360, min(2560, int(width)))
        h = max(320, min(1440, int(height)))
        scale = max(1.0, min(2.0, round(float(dpr or 1.0), 2)))
        with self._lock:
            same = (
                self._target_w == w
                and self._target_h == h
                and abs(self._target_dpr - scale) <= 0.05
            )
        if same:
            return
        st = _read_state_file(self.state_file)
        if str(st.get("mode") or "headless") == "visible":
            return
        self.set_viewport(w, h, scale)

    def current_seq(self) -> int:
        with self._lock:
            return self._frame_seq

    def _auto_heal_viewport(self, w: int, h: int, dpr: float) -> None:
        try:
            st = _read_state_file(self.state_file)
            if str(st.get("mode") or "headless") == "visible":
                return
            with self._lock:
                if self._viewers <= 0 or self._ws is None:
                    return
            self._apply_headless_viewport(w, h, dpr)
            self._ensure_screencast(force_restart=True)
        except Exception:
            pass
        finally:
            with self._lock:
                self._auto_healing = False

    def set_viewport(self, width: int, height: int, dpr: float = 1.0) -> None:
        w = max(360, min(2560, int(width or VIEWPORT_W)))
        h = max(320, min(1440, int(height or VIEWPORT_H)))
        scale = max(1.0, min(2.0, round(float(dpr or 1.0), 2)))
        with self._lock:
            self._target_w = w
            self._target_h = h
            self._target_dpr = scale
        st = _read_state_file(self.state_file)
        if isinstance(st, dict):
            st["viewport_w"] = w
            st["viewport_h"] = h
            try:
                _write_state_file(self.state_file, st)
            except OSError:
                pass
        if str(st.get("mode") or "headless") == "visible":
            return
        self._connect_target()
        self._apply_headless_viewport(w, h, scale)
        with self._lock:
            self._frame_w = w
            self._frame_h = h
            active_stream = self._viewers > 0 or self._screencasting
        if active_stream:
            self._ensure_screencast(force_restart=True)
            try:
                self.capture_frame()
            except Exception:
                pass

    def attach_viewer(self) -> None:
        with self._lock:
            self._viewers += 1
        self._connect_target()
        self._ensure_screencast()

    def detach_viewer(self) -> None:
        stop_needed = False
        with self._lock:
            self._viewers = max(0, self._viewers - 1)
            if self._viewers == 0 and self._screencasting:
                self._screencasting = False
                stop_needed = True
        if stop_needed:
            try:
                self._send_nowait("Page.stopScreencast", {})
            except Exception:
                pass

    def capture_frame(self, target_id: str | None = None) -> tuple[bytes, int, int]:
        res = self.call("Page.captureScreenshot", {"format": "jpeg", "quality": 88}, timeout=5.0, target_id=target_id)
        data = base64.b64decode(res.get("data") or "")
        with self._lock:
            if data:
                self._frame_seq += 1
                self._frame_bytes = data
                self._last_frame_at = time.monotonic()
            return data, self._frame_w, self._frame_h

    def wait_frame(self, after_seq: int, timeout: float = 0.8) -> tuple[int, bytes, int, int]:
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._frame_seq <= after_seq and self._ws is not None:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    break
                self._cond.wait(rem)
            return self._frame_seq, self._frame_bytes, self._frame_w, self._frame_h


_RELAYS: dict[str, CdpSlotSession] = {}
_RELAYS_LOCK = threading.Lock()


def _get_existing_relay(slot_name: str) -> CdpSlotSession | None:
    slot = _sanitize_slot(slot_name)
    with _RELAYS_LOCK:
        relay = _RELAYS.get(slot)
        if relay is not None and relay._ws is not None:
            return relay
    return None


def _get_relay(slot_name: str, *, target_id: str | None = None, auto_start: bool = True) -> CdpSlotSession:
    st = get_slot_status(slot_name)
    if not st["running"]:
        if not auto_start:
            raise RuntimeError(f"{st['label']} 尚未启动")
        st = ensure_slot(slot_name, mode="headless")
    with _RELAYS_LOCK:
        relay = _RELAYS.get(st["slot"])
        if relay is None:
            relay = CdpSlotSession(st["slot"], st["port"], spec_file_for(st["slot"]))
            _RELAYS[st["slot"]] = relay
    if target_id:
        relay._connect_target(target_id=target_id)
    return relay


def spec_file_for(slot_name: str) -> str:
    return slot_spec(slot_name, create_custom=False)["state_file"]


def resize_viewport(slot_name: str, width: int, height: int, dpr: float = 1.0) -> dict:
    st = get_slot_status(slot_name)
    if not st["running"]:
        return st
    relay = _get_relay(slot_name, auto_start=False)
    relay.set_viewport(width, height, dpr)
    return get_slot_status(slot_name)


def navigate(slot_name: str, url: str, target_id: str | None = None) -> dict:
    raw = _normalize_url(url)
    if not raw:
        raise ValueError("请输入网址")
    parsed = urllib.parse.urlsplit(raw)
    if parsed.scheme not in ("http", "https", "about", "file"):
        raise ValueError("仅支持 http / https / about / file 地址")
    relay = _get_relay(slot_name, target_id=target_id)
    relay.call("Page.navigate", {"url": raw}, timeout=8.0, target_id=target_id)
    return get_slot_status(slot_name)


def new_tab(slot_name: str, url: str = "about:blank") -> dict:
    st = get_slot_status(slot_name)
    if not st["running"]:
        st = ensure_slot(slot_name, mode="headless")
    safe_url = _normalize_url(url) or "about:blank"
    q = urllib.parse.quote(safe_url, safe=":/?&=#")
    created = _http_json(f"http://127.0.0.1:{st['port']}/json/new?{q}", method="PUT")
    tid = str((created or {}).get("id") or "")
    if tid:
        sf = spec_file_for(slot_name)
        sdata = _read_state_file(sf)
        sdata["active_tab_id"] = tid
        _write_state_file(sf, sdata)
        relay = _get_relay(slot_name, target_id=tid)
        relay._connect_target(target_id=tid)
    return get_slot_status(slot_name)


def activate_tab(slot_name: str, target_id: str) -> dict:
    spec = slot_spec(slot_name, create_custom=False)
    try:
        _http_json(f"http://127.0.0.1:{spec['port']}/json/activate/{urllib.parse.quote(target_id)}")
    except (urllib.error.URLError, OSError, ValueError):
        pass
    sf = spec["state_file"]
    sdata = _read_state_file(sf)
    sdata["active_tab_id"] = target_id
    _write_state_file(sf, sdata)
    relay = _get_relay(slot_name, target_id=target_id)
    relay._connect_target(target_id=target_id)
    return get_slot_status(slot_name)


def close_tab(slot_name: str, target_id: str) -> dict:
    spec = slot_spec(slot_name, create_custom=False)
    tabs = _cdp_tabs(spec["port"])
    if len(tabs) <= 1:
        return navigate(slot_name, "about:blank", target_id=tabs[0]["id"] if tabs else None)
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{spec['port']}/json/close/{urllib.parse.quote(target_id)}", method="GET")
        urllib.request.urlopen(req, timeout=1.5).read()
    except (urllib.error.URLError, OSError):
        pass
    time.sleep(0.1)
    rem = _cdp_tabs(spec["port"])
    if rem:
        return activate_tab(slot_name, rem[0]["id"])
    return get_slot_status(slot_name)


def reload_tab(slot_name: str, target_id: str | None = None) -> dict:
    relay = _get_relay(slot_name, target_id=target_id)
    relay.call("Page.reload", {"ignoreCache": False}, timeout=5.0, target_id=target_id)
    return get_slot_status(slot_name)


def history_go(slot_name: str, delta: int, target_id: str | None = None) -> dict:
    relay = _get_relay(slot_name, target_id=target_id)
    hist = relay.call("Page.getNavigationHistory", {}, timeout=3.0, target_id=target_id)
    entries = hist.get("entries") or []
    cur = int(hist.get("currentIndex") or 0)
    nxt = cur + int(delta)
    if 0 <= nxt < len(entries):
        relay.call("Page.navigateToHistoryEntry", {"entryId": entries[nxt]["id"]}, timeout=5.0, target_id=target_id)
    return get_slot_status(slot_name)


def capture_frame(slot_name: str, target_id: str | None = None) -> tuple[bytes, int, int]:
    relay = _get_relay(slot_name, target_id=target_id)
    return relay.capture_frame(target_id=target_id)


def capture_preview_frame(slot_name: str, max_age: float = 2.0) -> tuple[bytes, int, int] | None:
    """Return cached or lightweight JPEG thumbnail for a running slot without auto-launching Chrome."""
    try:
        st = get_slot_status(slot_name)
    except Exception:
        return None
    if not st.get("running"):
        return None
    try:
        relay = _get_relay(slot_name, auto_start=False)
    except Exception:
        return None
    with relay._lock:
        if relay._frame_bytes and (time.monotonic() - relay._last_frame_at) <= max_age:
            return relay._frame_bytes, relay._frame_w, relay._frame_h
    try:
        res = relay.call("Page.captureScreenshot", {"format": "jpeg", "quality": 45}, timeout=2.5)
        data = base64.b64decode(res.get("data") or "")
        with relay._lock:
            if data:
                relay._frame_seq += 1
                relay._frame_bytes = data
                relay._last_frame_at = time.monotonic()
                return data, relay._frame_w, relay._frame_h
            return (relay._frame_bytes, relay._frame_w, relay._frame_h) if relay._frame_bytes else None
    except Exception:
        with relay._lock:
            return (relay._frame_bytes, relay._frame_w, relay._frame_h) if relay._frame_bytes else None


@contextmanager
def live_viewer(slot_name: str):
    relay = _get_relay(slot_name, auto_start=True)
    relay.attach_viewer()
    try:
        yield relay
    finally:
        relay.detach_viewer()


def dispatch_input(slot_name: str, payload: dict) -> dict:
    relay = _get_existing_relay(slot_name)
    if relay is None:
        relay = _get_relay(slot_name, auto_start=False)
    kind = str(payload.get("type") or "").strip().lower()
    fw = float(relay._frame_w or VIEWPORT_W)
    fh = float(relay._frame_h or VIEWPORT_H)

    def _resolve_xy():
        if payload.get("rx") is not None and payload.get("ry") is not None:
            rx = max(0.0, min(1.0, float(payload.get("rx"))))
            ry = max(0.0, min(1.0, float(payload.get("ry"))))
            return round(rx * fw, 2), round(ry * fh, 2)
        return (
            max(0.0, min(fw, float(payload.get("x") or 0))),
            max(0.0, min(fh, float(payload.get("y") or 0))),
        )

    def _finalize_interaction(res_extra=None):
        time.sleep(0.05)
        after_tabs = _cdp_tabs(relay.port, timeout=0.5)
        new_tabs = [t for t in after_tabs if t["id"] not in before_ids] if before_ids is not None else []
        out = {"ok": True, **(res_extra or {})}
        if new_tabs:
            picked = new_tabs[-1]
            slot_status = activate_tab(slot_name, picked["id"])
            try:
                relay.capture_frame()
            except Exception:
                pass
            out["switched_tab"] = picked["id"]
            out["slot"] = slot_status
        return out

    key_val = str(payload.get("key") or "")
    track_tabs = kind in ("click", "dblclick", "mouseup") or (kind == "key" and key_val in ("Enter", "Return"))
    before_ids = {t["id"] for t in _cdp_tabs(relay.port, timeout=0.4)} if track_tabs else None

    if kind in ("click", "dblclick", "mousedown", "mouseup", "mousemove"):
        x, y = _resolve_xy()
        button = str(payload.get("button") or "left")
        if button not in ("left", "right", "middle"):
            button = "left"
        buttons_mask = 1 if button == "left" else (2 if button == "right" else 4)
        if kind in ("click", "dblclick"):
            clicks = max(1, min(3, int(payload.get("clickCount") or (2 if kind == "dblclick" else 1))))
            relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": clicks})
            relay.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": clicks})
            return _finalize_interaction({"x": x, "y": y})
        if kind == "mousedown":
            relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": 1})
            return {"ok": True, "x": x, "y": y}
        if kind == "mouseup":
            relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": button, "buttons": buttons_mask})
            relay.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": 1})
            return _finalize_interaction({"x": x, "y": y})
        btns = int(payload.get("buttons") or 0)
        relay.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": btns})
        return {"ok": True}
    if kind == "wheel":
        x, y = _resolve_xy() if (payload.get("rx") is not None or payload.get("x") is not None) else (fw / 2.0, fh / 2.0)
        dx = max(-800.0, min(800.0, float(payload.get("deltaX") or 0)))
        dy = max(-800.0, min(800.0, float(payload.get("deltaY") or 0)))
        relay.call("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy})
        return {"ok": True}
    if kind == "text":
        txt = str(payload.get("text") or "")
        if txt:
            relay.call("Input.insertText", {"text": txt})
        return {"ok": True}
    if kind == "key":
        key = key_val
        mods = int(payload.get("modifiers") or 0)
        if key in _SPECIAL_KEYS:
            code, vk = _SPECIAL_KEYS[key]
            relay.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1 and mods:
            vk = ord(key.upper())
            relay.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1:
            relay.call("Input.insertText", {"text": key})
        return _finalize_interaction() if track_tabs else {"ok": True}
    raise ValueError(f"不支持的输入类型: {kind}")


def dispatch_input_fast(slot_name: str, payload: dict) -> dict:
    """Low-latency non-blocking CDP input dispatch for WebSocket interactive takeover (<1ms)."""
    relay = _get_existing_relay(slot_name)
    if relay is None:
        relay = _get_relay(slot_name, auto_start=False)
    relay._last_used = time.monotonic()
    kind = str(payload.get("type") or "").strip().lower()
    fw = float(relay._frame_w or VIEWPORT_W)
    fh = float(relay._frame_h or VIEWPORT_H)

    def _resolve_xy():
        if payload.get("rx") is not None and payload.get("ry") is not None:
            rx = max(0.0, min(1.0, float(payload.get("rx"))))
            ry = max(0.0, min(1.0, float(payload.get("ry"))))
            return round(rx * fw, 2), round(ry * fh, 2)
        return (
            max(0.0, min(fw, float(payload.get("x") or 0))),
            max(0.0, min(fh, float(payload.get("y") or 0))),
        )

    if kind in ("click", "dblclick", "mousedown", "mouseup", "mousemove"):
        x, y = _resolve_xy()
        button = str(payload.get("button") or "left")
        if button not in ("left", "right", "middle"):
            button = "left"
        buttons_mask = 1 if button == "left" else (2 if button == "right" else 4)
        if kind in ("click", "dblclick"):
            clicks = max(1, min(3, int(payload.get("clickCount") or (2 if kind == "dblclick" else 1))))
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": clicks})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": clicks})
            return {"ok": True, "x": x, "y": y, "track_tabs": True}
        if kind == "mousedown":
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": button, "buttons": buttons_mask, "clickCount": 1})
            return {"ok": True, "x": x, "y": y}
        if kind == "mouseup":
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": button, "buttons": buttons_mask})
            relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": button, "buttons": 0, "clickCount": 1})
            return {"ok": True, "x": x, "y": y, "track_tabs": True}
        btns = int(payload.get("buttons") or 0)
        relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": btns})
        return {"ok": True}
    if kind == "wheel":
        x, y = _resolve_xy() if (payload.get("rx") is not None or payload.get("x") is not None) else (fw / 2.0, fh / 2.0)
        dx = max(-1200.0, min(1200.0, float(payload.get("deltaX") or 0)))
        dy = max(-1200.0, min(1200.0, float(payload.get("deltaY") or 0)))
        relay._send_nowait("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": dx, "deltaY": dy})
        return {"ok": True}
    if kind == "text":
        txt = str(payload.get("text") or "")
        if txt:
            relay._send_nowait("Input.insertText", {"text": txt})
        return {"ok": True}
    if kind == "key":
        key = str(payload.get("key") or "")
        mods = int(payload.get("modifiers") or 0)
        if key in _SPECIAL_KEYS:
            code, vk = _SPECIAL_KEYS[key]
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1 and mods:
            vk = ord(key.upper())
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyDown", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
            relay._send_nowait("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "windowsVirtualKeyCode": vk, "modifiers": mods})
        elif len(key) == 1:
            relay._send_nowait("Input.insertText", {"text": key})
        return {"ok": True, "track_tabs": key in ("Enter", "Return")}
    raise ValueError(f"不支持的输入类型: {kind}")


def cleanup_idle_slots(max_idle_sec: float = 1800.0) -> list[str]:
    """Stop idle headless browser slots with zero active viewers to conserve host RAM."""
    stopped: list[str] = []
    cutoff = time.monotonic() - max(60.0, float(max_idle_sec))
    with _RELAYS_LOCK:
        candidates = [
            (slot, relay)
            for slot, relay in list(_RELAYS.items())
            if relay._viewers <= 0 and relay._last_used < cutoff
        ]
    for slot, relay in candidates:
        st = _read_state_file(relay.state_file)
        if str(st.get("mode") or "headless") == "visible":
            continue
        try:
            stop_slot(slot)
            stopped.append(slot)
        except Exception:
            pass
    return stopped


def is_challenge_url(url: str) -> bool:
    """Return True when URL points to blank or a CAPTCHA/login verification gate."""
    raw = str(url or "").strip().lower()
    if not raw or raw == "about:blank" or not raw.startswith(("http://", "https://")):
        return True
    parsed = urllib.parse.urlsplit(raw)
    host_path = f"{parsed.netloc}{parsed.path}"
    return any(
        tok in host_path
        for tok in (
            "/sorry/",
            "/sorry",
            "captcha",
            "recaptcha",
            "hcaptcha",
            "turnstile",
            "cdn-cgi/challenge",
            "/challenge",
            "security-check",
            "/login",
            "/signin",
            "/sign-in",
            "accounts.google.com",
            "passport.",
        )
    )


def get_slot_active_url(slot_name: str, *, timeout: float = 0.5) -> str:
    """Best-effort lightweight read of a slot's active tab URL without auto-starting Chrome."""
    try:
        spec = slot_spec(slot_name, create_custom=False)
        tabs = _cdp_tabs(spec["port"], timeout=timeout)
        if not tabs:
            return ""
        st = _read_state_file(spec["state_file"])
        tab = _pick_target(tabs, state=st)
        return str((tab or {}).get("url") or "").strip()
    except Exception:
        return ""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="apliot-browser", description="Per-agent persistent Chrome CDP pool manager")
    sub = p.add_subparsers(dest="cmd", required=True)

    st_p = sub.add_parser("status", help="Show all browser pool slots")
    st_p.add_argument("--json", action="store_true")

    en_p = sub.add_parser("ensure", help="Ensure slot Chrome is running and print CDP URL")
    en_p.add_argument("slot")
    en_p.add_argument("--visible", action="store_true", help="Launch visible native window instead of headless")

    for name in ("stop", "visible", "headless", "tabs", "reset"):
        sp = sub.add_parser(name)
        sp.add_argument("slot")

    go_p = sub.add_parser("goto", help="Navigate active tab of slot to URL")
    go_p.add_argument("slot")
    go_p.add_argument("url")

    sh_p = sub.add_parser("shot", help="Save JPEG screenshot of slot active tab")
    sh_p.add_argument("slot")
    sh_p.add_argument("out")

    args = p.parse_args(argv)
    if args.cmd == "status":
        data = {"available": chrome_available(), "slots": list_slots()}
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            for s in data["slots"]:
                state = f"RUNNING ({s['mode']})" if s["running"] else "stopped"
                print(f"{s['slot']:12} port={s['port']} {state:18} cdp={s['cdp_url']} profile={s['profile_dir']}")
        return 0
    if args.cmd == "ensure":
        res = ensure_slot(args.slot, mode="visible" if args.visible else "headless")
    elif args.cmd == "stop":
        res = stop_slot(args.slot)
    elif args.cmd == "visible":
        res = switch_mode(args.slot, "visible")
    elif args.cmd == "headless":
        res = switch_mode(args.slot, "headless")
    elif args.cmd == "reset":
        res = reset_profile(args.slot)
    elif args.cmd == "tabs":
        res = get_slot_status(args.slot)
    elif args.cmd == "goto":
        res = navigate(args.slot, args.url)
    elif args.cmd == "shot":
        jpg, w, h = capture_frame(args.slot)
        out_p = Path(args.out).expanduser()
        out_p.write_bytes(jpg)
        print(json.dumps({"ok": True, "path": str(out_p), "bytes": len(jpg), "width": w, "height": h}, ensure_ascii=False))
        return 0
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
