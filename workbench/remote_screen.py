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

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import secrets
import select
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
DEFAULT_FPS = 20
VALID_FPS_RANGE = (1, 30)
MIN_FRAME_INTERVAL = 0.033  # up to ~30 FPS adaptive GPU JPEG
HID_IDLE_PAUSE_MS = 1200
MAX_ACTIVE_SESSIONS = 4
SPATIAL_CACHE_TTL_SEC = 45.0
MAX_STREAM_FRAME_BYTES = 8 * 1024 * 1024
VALID_MODES = ("desktop", "window", "browser")
VALID_QUALITIES = ("auto", "ultra", "hd", "smooth")
VALID_CODECS = ("jpeg", "h264")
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
_DESTRUCTIVE_RE_WORDS = (
    "删除", "删掉", "移除", "清空", "格式化", "销毁", "卸载", "擦除", "覆盖写入",
    "转账", "付款", "支付", "购买", "下单", "提交发布", "发版",
    "发消息", "发邮件", "发送消息", "发送邮件", "群发",
    "修改密码", "重置密码", "关机", "重启电脑",
    "rm ", "rm -", "rmdir", "unlink", "trash", "delete ", "remove ",
    "wipe ", "format ", "erase", "overwrite", "factory reset",
    "send email", "send message", "drop table", "git reset --hard", "git clean",
    "git push --force", "force push", "shutdown", "reboot",
)

_IGNORED_WINDOW_OWNERS = {
    "cua driver",
    "window server",
    "dock",
    "control center",
    "notification center",
    "systemuiserver",
    "spotlight",
    "wallpaper",
    "cursoruiviewservice",
    "textinputmenuagent",
    "autofill",
    "universalaccessauthwarn",
    "osduihelper",
    "axvisualsupportagent",
}

_SAFE_FAST_KEYS = {
    "enter", "return", "escape", "esc", "tab", "space",
    "up", "down", "left", "right", "page_up", "page_down", "home", "end",
}

_SAFE_FAST_MODS = {"cmd", "command", "ctrl", "control", "alt", "option", "shift"}

_BLOCKED_FAST_HOTKEYS = {
    ("cmd", "q"),
    ("cmd", "backspace"),
    ("cmd", "delete"),
    ("cmd", "shift", "backspace"),
    ("cmd", "option", "esc"),
    ("cmd", "option", "escape"),
}

_INSTALLED_APPS_CACHE: tuple[float, list[str]] = (0.0, [])


def _filter_capturable_windows(windows: Any) -> list[dict[str, Any]]:
    """Defensively strip overlay/daemon ghost windows (such as Cua Driver)."""
    if not isinstance(windows, list):
        return []
    out: list[dict[str, Any]] = []
    for w in windows:
        if not isinstance(w, dict):
            continue
        wid = str(w.get("id") or "").strip()
        owner = str(w.get("owner") or "").strip()
        if not wid or not owner:
            continue
        if owner.lower() in _IGNORED_WINDOW_OWNERS:
            continue
        out.append(w)
    return out


def _pick_frontmost_window(pf_obj: dict[str, Any] | None) -> dict[str, Any] | None:
    """Pick the frontmost capturable window, preferring `frontmost_pid` over raw z-order."""
    if not isinstance(pf_obj, dict):
        return None
    wins = _filter_capturable_windows(pf_obj.get("windows"))
    if not wins:
        return None
    try:
        front_pid = int(pf_obj.get("frontmost_pid") or 0)
    except (TypeError, ValueError):
        front_pid = 0
    if front_pid > 0:
        for w in wins:
            try:
                if int(w.get("pid") or 0) == front_pid:
                    return w
            except (TypeError, ValueError):
                continue
    return wins[0]


def _list_installed_mac_apps(limit: int = 120) -> list[str]:
    """Return cached list of installed macOS `.app` names for fast routing."""
    global _INSTALLED_APPS_CACHE
    now_ts = time.time()
    cached_ts, cached_apps = _INSTALLED_APPS_CACHE
    if cached_apps and (now_ts - cached_ts) < 60.0:
        return cached_apps
    if sys.platform != "darwin":
        return []
    names: set[str] = set()
    for base in (Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"):
        if not base.is_dir():
            continue
        try:
            for entry in base.iterdir():
                if entry.suffix == ".app":
                    names.add(entry.stem)
                elif entry.is_dir() and entry.name == "Utilities":
                    for sub in entry.iterdir():
                        if sub.suffix == ".app":
                            names.add(sub.stem)
        except OSError:
            continue
    apps = sorted(names)[:limit]
    _INSTALLED_APPS_CACHE = (now_ts, apps)
    return apps


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    """Strip optional markdown fences and parse the first balanced JSON object."""
    text = str(raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        parts = text.split("\n", 1)
        if len(parts) == 2:
            text = parts[1].rsplit("```", 1)[0].strip()
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(text[start : idx + 1])
                    return parsed if isinstance(parsed, dict) else None
                except ValueError:
                    return None
    return None


def _normalize_hotkey_tuple(modifiers: list[str], key: str) -> tuple[str, ...]:
    alias = {"command": "cmd", "control": "ctrl", "alt": "option", "return": "enter", "escape": "esc"}
    mods = sorted({alias.get(m.lower(), m.lower()) for m in modifiers if m})
    k = alias.get(key.lower(), key.lower())
    return (*mods, k)


def _run_pilot_fast_router(
    cmd: str,
    *,
    sid: str,
    engine: dict[str, Any],
    mode: str,
    win_title: str,
    windows: list[dict[str, Any]],
    installed_apps: list[str],
    confirmed: bool,
    barge_in: bool,
    pending_confirm: str = "",
    data_root: str,
    still_owned,
) -> dict[str, Any] | None:
    """Brain 1: Freefall-inspired ultra-fast cross-lingual semantic router (no tools)."""
    win_brief = [
        {
            "id": str(w.get("id") or ""),
            "owner": str(w.get("owner") or "")[:32],
            "title": str(w.get("title") or "")[:56],
        }
        for w in windows[:12]
        if isinstance(w, dict)
    ]
    pending_clean = str(pending_confirm or "").strip()[:240]
    route_union = '"fast_actions"|"full_agent"|"confirm_required"|"interrupt_stop"'
    pending_rules = ""
    if pending_clean:
        route_union = '"confirm_approve"|"confirm_cancel"|"fast_actions"|"full_agent"|"confirm_required"|"interrupt_stop"'
        pending_rules = (
            f"\nPENDING HIGH-RISK CONFIRMATION: {pending_clean!r}\n"
            "- confirm_approve: ONLY if the user unambiguously approves/confirms executing the pending high-risk action above (in ANY language). Return actions=[].\n"
            "- confirm_cancel: ONLY if the user unambiguously declines/cancels/aborts the pending high-risk action above (in ANY language). Return actions=[].\n"
        )
    router_prompt = (
        "You are Brain 1, the fast intent router for Veeco Live Stage Pilot controlling a macOS desktop.\n"
        "Respond with ONLY one compact JSON object (no markdown fences, no prose):\n"
        f'{{"route":{route_union},"summary":"<=40 chars in user language","confirm_reason":"<=60 chars if confirm_required","actions":[...]}}\n\n'
        "Routing rules (works in ANY language):"
        + pending_rules + "\n"
        "- interrupt_stop: ONLY if the user clearly asks to stop, cancel, pause, or abort the currently running action"
        f" (barge_in={str(bool(barge_in)).lower()}). Return actions=[].\n"
        "- confirm_required: if confirmed=false and the request involves deletion, irreversible change, system quit/shutdown, payment, password change, or sending external messages/emails.\n"
        "- fast_actions: if the request can be completed directly with 1 to 4 simple actions from this exact list:\n"
        '  * {"op":"open_app","app":"<exact installed app name>"}\n'
        '  * {"op":"focus_window","window_id":"<id from open windows>"}\n'
        '  * {"op":"open_url","url":"https://..."}\n'
        '  * {"op":"scroll","dx":<int>,"dy":<int>} (dy>0 scrolls up, dy<0 scrolls down)\n'
        '  * {"op":"key","key":"enter|escape|tab|space|up|down|left|right|page_up|page_down|home|end"}\n'
        '  * {"op":"hotkey","modifiers":["cmd|ctrl|option|shift"],"key":"<single letter/digit/safe key>"}\n'
        '  * {"op":"type_text","text":"<text>"}\n'
        '  * {"op":"switch_stage","mode":"desktop|window|browser"}\n'
        "- full_agent: anything requiring visual inspection, clicking specific UI elements, multi-step reading/reasoning, file operations, or uncertain app names.\n\n"
        f"State: mode={mode}, window_title={win_title!r}, confirmed={str(bool(confirmed)).lower()}, barge_in={str(bool(barge_in)).lower()}\n"
        f"Open windows: {json.dumps(win_brief, ensure_ascii=False)}\n"
        f"Installed apps: {json.dumps(installed_apps[:120], ensure_ascii=False)}\n"
        f"User instruction: {cmd}"
    )
    try:
        raw_text = ""
        kind = str(engine.get("kind") or "")
        eid = str(engine.get("id") or "")
        if kind == "cli" and eid == "antigravity" and data_root:
            from . import acp_client, providers
            if not acp_client.is_agy_acp_enabled():
                return None
            agy_bin = (os.getenv("APLIOT_AGY_BIN") or providers.cli_override_bin("antigravity") or "agy").strip() or "agy"
            agy_bin = shutil.which(agy_bin) or agy_bin
            ws_dir = str(Path(data_root) / "pilot_scratch")
            Path(ws_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
            env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
            res = acp_client.run_agy_acp_turn(
                agy_bin=agy_bin,
                tid=f"pilot-fast-{sid[:6]}",
                prompt=router_prompt,
                work_dir=ws_dir,
                full_local=False,
                env=env,
                lane="quick",
                prefer_fast_model=True,
                no_tools=True,
                keep_session_open=True,
                still_owned=still_owned,
                idle_timeout=8,
                max_wall=12,
            )
            raw_text = str((res or {}).get("text") or "").strip()
        elif kind == "provider" and isinstance(engine.get("provider_cfg"), dict):
            from . import providers
            pcfg = engine["provider_cfg"]
            resp = providers.call_provider_chat(
                pcfg,
                {
                    "model": pcfg.get("model") or "",
                    "messages": [{"role": "user", "content": router_prompt}],
                    "temperature": 0,
                    "max_tokens": 260,
                },
            )
            choices = (resp or {}).get("choices") or []
            msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
            raw_text = str((msg or {}).get("content") or "").strip()
        else:
            return None
        parsed = _extract_json_object(raw_text)
        if not parsed:
            return None
        route = str(parsed.get("route") or "").strip().lower()
        valid_routes = ("fast_actions", "full_agent", "confirm_required", "interrupt_stop")
        if pending_clean:
            valid_routes = valid_routes + ("confirm_approve", "confirm_cancel")
        if route not in valid_routes:
            return None
        return {
            "route": route,
            "summary": str(parsed.get("summary") or "").strip()[:120],
            "confirm_reason": str(parsed.get("confirm_reason") or "").strip()[:140],
            "actions": parsed.get("actions") if isinstance(parsed.get("actions"), list) else [],
        }
    except Exception:
        return None


def _clamp_fps(fps: int | float | str | None, fallback: int = DEFAULT_FPS) -> int:
    if fps is None or fps == "":
        return fallback
    try:
        v = int(round(float(fps)))
    except (TypeError, ValueError):
        return fallback
    return max(VALID_FPS_RANGE[0], min(VALID_FPS_RANGE[1], v))


def _quality_profile(quality: str, fps: int | float | None = None, codec: str = "jpeg") -> dict[str, Any]:
    q = str(quality or "auto").strip().lower()
    is_h264 = str(codec or "jpeg").strip().lower() == "h264"
    if q == "hd":
        max_dim, jpg_q, bitrate_kbps = 1920, 0.80, 4200
    elif q == "smooth":
        max_dim, jpg_q, bitrate_kbps = (1152 if is_h264 else 1080), 0.50, 950
    else:
        max_dim, jpg_q, bitrate_kbps = (1440 if is_h264 else 1344), 0.60, 2200
    eff_fps = float(_clamp_fps(fps, fallback=DEFAULT_FPS))
    return {"fps": eff_fps, "max_dim": max_dim, "quality": jpg_q, "bitrate_kbps": bitrate_kbps}


def _is_high_risk_instruction(cmd: str) -> str | None:
    lower = str(cmd or "").strip().lower()
    if not lower:
        return None
    for kw in _DESTRUCTIVE_RE_WORDS:
        if kw in lower:
            return "该指令涉及删除、不可逆或高危变更，请二次确认后再执行"
    return None


_QUOTA_ERR_RE_WORDS = (
    "quota", "billing", "insufficient", "exceeded", "rate limit", "rate_limit",
    "credit", "arrears", "out of credits", "usage limit", "payment required",
    "欠费", "额度", "余额不足", "配额", "超出限制", "限流",
)
_BILLING_ERR_RE_WORDS = (
    "billing", "credit", "arrears", "out of credits", "insufficient_quota",
    "insufficient balance", "payment required", "402", "欠费", "余额不足", "余额",
)


def _classify_pilot_quota_error(err_text: str) -> tuple[bool, bool]:
    """Return (is_quota_or_rate_error, is_billing_error) for Pilot error text."""
    low = str(err_text or "").strip().lower()
    if not low:
        return False, False
    is_billing = any(w in low for w in _BILLING_ERR_RE_WORDS)
    is_quota = is_billing or any(w in low for w in _QUOTA_ERR_RE_WORDS) or " 429" in low or "status 429" in low or "http 429" in low
    return is_quota, is_billing


def _strip_engine_prefix(raw: str) -> str:
    s = str(raw or "").strip().lower()
    if s.startswith("cli:"):
        return s[4:].strip()
    if s.startswith("model:"):
        return s[6:].strip()
    return s


def _pilot_quota_restrictions(db) -> dict[str, str]:
    """Zero-I/O read of active cooldowns + cached `usage:agent_quotas:v1` exhausted states."""
    out: dict[str, str] = {}
    if db is None:
        return out
    try:
        from . import agent_quota
        for eng, info in (agent_quota.get_active_cooldowns(db) or {}).items():
            eid = _strip_engine_prefix(eng)
            if eid:
                out[eid] = str((info or {}).get("reason") or "暂时冷却受限")[:80]
        row = db.execute("SELECT value FROM meta WHERE key=?", (agent_quota.QUOTA_CACHE_META_KEY,)).fetchone()
        raw_val = row["value"] if row and row["value"] else ""
        if raw_val:
            parsed = json.loads(raw_val)
            items = parsed.get("items") if isinstance(parsed, dict) else []
            for it in (items or []):
                if not isinstance(it, dict):
                    continue
                aid = _strip_engine_prefix(str(it.get("agent_id") or it.get("id") or ""))
                if not aid or aid in out:
                    continue
                status = str(it.get("status") or "").strip().lower()
                min_pct = it.get("min_remaining_pct")
                credits = it.get("credits") if isinstance(it.get("credits"), dict) else None
                exhausted = status == "exhausted"
                if not exhausted and min_pct is not None:
                    try:
                        if float(min_pct) <= 0:
                            exhausted = True
                    except (TypeError, ValueError):
                        pass
                if not exhausted and credits and not credits.get("unlimited") and credits.get("amount") is not None:
                    try:
                        if float(credits["amount"]) <= 0:
                            exhausted = True
                    except (TypeError, ValueError):
                        pass
                if exhausted:
                    out[aid] = "额度已耗尽"
    except Exception:
        pass
    return out


def _read_bot_composer_agent(db, line_id: str) -> str:
    """Return configured Bot composer agent for `line_id` (falling back to `master`)."""
    if db is None:
        return ""
    member_ids: list[str] = []
    clean_line = str(line_id or "").strip()
    if clean_line:
        try:
            row = db.execute(
                "SELECT id FROM bot_group_members WHERE line=? AND archived=0 ORDER BY is_master ASC, sort_order ASC LIMIT 1",
                (clean_line,),
            ).fetchone()
            if row and row["id"]:
                member_ids.append(str(row["id"]))
        except Exception:
            pass
    if "master" not in member_ids:
        member_ids.append("master")
    for mid in member_ids:
        try:
            r = db.execute("SELECT config FROM composer_bot_models WHERE member=?", (mid,)).fetchone()
            if r and r["config"]:
                cfg = json.loads(r["config"])
                ag = str((cfg or {}).get("agent") or "").strip()
                if ag:
                    return ag
        except Exception:
            continue
    return ""


def list_pilot_engines(data_root: Path | str | None, *, line_id: str = "personal") -> dict[str, Any]:
    """List Computer-Use-capable Pilot engines with dual-source quota/cooldown status."""
    root_path = Path(data_root) if data_root else None
    try:
        from . import agents, providers
        from .store import Store
    except Exception as exc:
        return {"items": [], "bot_agent": "", "default_agent": "", "reason": str(exc)[:100]}

    prov_info: dict[str, Any] = {}
    restrictions: dict[str, str] = {}
    bot_pref_agent = ""
    if root_path and root_path.exists():
        try:
            st = Store.open_existing(root_path) if hasattr(Store, "open_existing") else Store(root_path)
            with st.read() as db:
                prov_info = providers.list_providers(db, st.root) or {}
                restrictions = _pilot_quota_restrictions(db)
                bot_pref_agent = _read_bot_composer_agent(db, line_id)
        except Exception:
            prov_info = {}
            restrictions = {}
            bot_pref_agent = ""

    caps = agents.computer_use_capabilities()
    supported = list(caps.get("supported") or [])
    cua_avail = bool((caps.get("driver") or {}).get("available"))
    label_map = {"codex": "Codex", "claude": "Claude Code", "antigravity": "Antigravity"}
    default_agent = str(((prov_info.get("default_engine") or {}).get("agent")) or "").strip()

    enabled_cli_raw = list(prov_info.get("enabled_cli_agents") or [])
    if prov_info:
        cli_pool = [a for a in enabled_cli_raw if a in supported]
    else:
        cli_pool = list(supported)

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    cli_order = ("antigravity", "claude", "codex")
    for cand in cli_order:
        if cand in cli_pool and cand not in seen:
            seen.add(cand)
            r_msg = restrictions.get(cand, "")
            items.append({
                "ready": True,
                "kind": "cli",
                "id": cand,
                "label": label_map.get(cand, cand),
                "restricted": bool(r_msg),
                "restrict_reason": r_msg,
                "cua_available": cua_avail,
            })
    for cand in cli_pool:
        if cand not in seen:
            seen.add(cand)
            r_msg = restrictions.get(cand, "")
            items.append({
                "ready": True,
                "kind": "cli",
                "id": cand,
                "label": label_map.get(cand, cand),
                "restricted": bool(r_msg),
                "restrict_reason": r_msg,
                "cua_available": cua_avail,
            })

    for p in (prov_info.get("items") or []):
        if isinstance(p, dict) and p.get("enabled") and p.get("ready"):
            pid = str(p.get("id") or "").strip()
            if not pid or pid in seen:
                continue
            seen.add(pid)
            r_msg = restrictions.get(_strip_engine_prefix(pid), "") or restrictions.get(pid.lower(), "")
            items.append({
                "ready": True,
                "kind": "provider",
                "id": pid,
                "label": str(p.get("label") or pid),
                "provider_cfg": p,
                "restricted": bool(r_msg),
                "restrict_reason": r_msg,
                "cua_available": cua_avail,
            })

    return {
        "items": items,
        "bot_agent": bot_pref_agent,
        "default_agent": default_agent,
        "cua_available": cua_avail,
    }


def resolve_pilot_engine(
    data_root: Path | str | None,
    *,
    preferred_engine: str = "",
    line_id: str = "personal",
) -> dict[str, Any]:
    """Resolve the best authorized computer-use engine (pinned > Bot composer > healthy CLI > provider)."""
    listed = list_pilot_engines(data_root, line_id=line_id)
    candidates = list(listed.get("items") or [])
    if not candidates:
        return {
            "ready": False,
            "kind": "none",
            "id": "",
            "label": "",
            "reason": str(listed.get("reason") or "未检测到已授权的 CLI 引擎（Antigravity / Claude / Codex）或可用 API 模型"),
        }

    by_id = {_strip_engine_prefix(c["id"]): c for c in candidates}
    pref = _strip_engine_prefix(preferred_engine)
    if pref and pref != "auto" and pref in by_id:
        return {**by_id[pref], "pinned": True}

    priority_raw = [
        _strip_engine_prefix(listed.get("bot_agent") or ""),
        _strip_engine_prefix(listed.get("default_agent") or ""),
        "antigravity",
        "claude",
        "codex",
        *[_strip_engine_prefix(c["id"]) for c in candidates],
    ]
    ordered: list[dict[str, Any]] = []
    seen_p: set[str] = set()
    for pid in priority_raw:
        if pid and pid in by_id and pid not in seen_p:
            seen_p.add(pid)
            ordered.append(by_id[pid])

    for cand in ordered:
        if not cand.get("restricted"):
            return {**cand, "pinned": False}
    return {**ordered[0], "pinned": False}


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


def run_preflight(
    data_root: Path | None = None,
    *,
    relay_health: dict | None = None,
    compile_if_missing: bool = False,
    line_id: str = "personal",
) -> dict[str, Any]:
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
                    for k in ("screen_recording", "accessibility", "secure_input", "hid_idle_ms", "codec_caps", "frontmost_pid", "frontmost_owner", "displays", "windows"):
                        if k in parsed:
                            info[k] = _filter_capturable_windows(parsed[k]) if k == "windows" else parsed[k]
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
    listed_engs = list_pilot_engines(data_root, line_id=line_id)
    pilot_eng = resolve_pilot_engine(data_root, line_id=line_id)
    info["pilot_engine"] = {
        "ready": bool(pilot_eng.get("ready")),
        "kind": str(pilot_eng.get("kind") or "none"),
        "id": str(pilot_eng.get("id") or ""),
        "label": str(pilot_eng.get("label") or ""),
        "restricted": bool(pilot_eng.get("restricted")),
        "restrict_reason": str(pilot_eng.get("restrict_reason") or ""),
    }
    info["pilot_engines"] = [
        {
            "ready": True,
            "kind": str(c.get("kind") or "cli"),
            "id": str(c.get("id") or ""),
            "label": str(c.get("label") or c.get("id") or ""),
            "restricted": bool(c.get("restricted")),
            "restrict_reason": str(c.get("restrict_reason") or ""),
        }
        for c in (listed_engs.get("items") or [])
    ]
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


class ScreenRateController:
    """Closed-loop AIMD bitrate/fps controller driven by send latency, drops, and client RTT."""

    def __init__(
        self,
        target_bitrate_kbps: int,
        target_fps: int,
        *,
        min_bitrate_kbps: int = 280,
        min_fps: int = 4,
    ) -> None:
        self._lock = threading.Lock()
        self.min_bitrate_kbps = max(150, int(min_bitrate_kbps))
        self.min_fps = max(1, int(min_fps))
        self.target_bitrate_kbps = max(self.min_bitrate_kbps, int(target_bitrate_kbps))
        self.target_fps = max(self.min_fps, int(target_fps))
        self.current_bitrate_kbps = self.target_bitrate_kbps
        self.current_fps = self.target_fps
        self.smooth_streak = 0
        self.slow_streak = 0
        self.dropped_frames = 0
        self.last_rtt_ms: int | None = None
        self.last_lag_frames: int = 0
        self.last_adjust_ts = 0.0

    def update_target(self, bitrate_kbps: int, fps: int) -> None:
        with self._lock:
            self.target_bitrate_kbps = max(self.min_bitrate_kbps, int(bitrate_kbps))
            self.target_fps = max(self.min_fps, int(fps))
            self.current_bitrate_kbps = self.target_bitrate_kbps
            self.current_fps = self.target_fps
            self.smooth_streak = 0
            self.slow_streak = 0

    def _step_down_locked(
        self,
        *,
        br_factor: float,
        fps_factor: float,
        force_idr: bool,
        reason: str,
        now: float,
        cooldown: float,
    ) -> dict[str, Any] | None:
        if self.last_adjust_ts > 0 and (now - self.last_adjust_ts) < cooldown:
            return None
        next_br = max(self.min_bitrate_kbps, int(self.current_bitrate_kbps * br_factor))
        next_fps = max(self.min_fps, int(round(self.current_fps * fps_factor)))
        changed = (next_br != self.current_bitrate_kbps) or (next_fps != self.current_fps) or force_idr
        if not changed:
            return None
        self.current_bitrate_kbps = next_br
        self.current_fps = next_fps
        self.smooth_streak = 0
        self.slow_streak = 0
        self.last_adjust_ts = now
        return {
            "bitrate_kbps": next_br,
            "fps": next_fps,
            "force_idr": bool(force_idr),
            "reason": reason,
        }

    def _step_up_locked(self, *, now: float, cooldown: float = 2.0) -> dict[str, Any] | None:
        if self.current_bitrate_kbps >= self.target_bitrate_kbps and self.current_fps >= self.target_fps:
            self.smooth_streak = 0
            return None
        if self.last_adjust_ts > 0 and (now - self.last_adjust_ts) < cooldown:
            return None
        next_br = min(
            self.target_bitrate_kbps,
            self.current_bitrate_kbps + max(180, int(self.target_bitrate_kbps * 0.16)),
        )
        next_fps = min(self.target_fps, self.current_fps + 3)
        if next_br == self.current_bitrate_kbps and next_fps == self.current_fps:
            return None
        self.current_bitrate_kbps = next_br
        self.current_fps = next_fps
        self.smooth_streak = 0
        self.last_adjust_ts = now
        return {
            "bitrate_kbps": next_br,
            "fps": next_fps,
            "force_idr": False,
            "reason": "recovery",
        }

    def record_send(self, send_ms: float, *, overflow: bool = False, now: float | None = None) -> dict[str, Any] | None:
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            if overflow:
                self.dropped_frames += 1
                self.smooth_streak = 0
                return self._step_down_locked(
                    br_factor=0.65,
                    fps_factor=0.72,
                    force_idr=True,
                    reason="overflow",
                    now=ts,
                    cooldown=0.6,
                )
            if send_ms > 180.0:
                self.slow_streak += 1
                self.smooth_streak = 0
                if self.slow_streak >= 2:
                    return self._step_down_locked(
                        br_factor=0.70,
                        fps_factor=0.78,
                        force_idr=False,
                        reason="congestion",
                        now=ts,
                        cooldown=0.8,
                    )
                return None
            if send_ms <= 65.0 and (self.last_rtt_ms is None or self.last_rtt_ms < 150):
                self.slow_streak = 0
                self.smooth_streak += 1
                if self.smooth_streak >= 18:
                    return self._step_up_locked(now=ts, cooldown=2.0)
                return None
            self.slow_streak = 0
            return None

    def record_client_telemetry(
        self,
        rtt_ms: int | None = None,
        *,
        dropped: int = 0,
        lag_frames: int = 0,
        now: float | None = None,
    ) -> dict[str, Any] | None:
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            if rtt_ms is not None:
                self.last_rtt_ms = max(0, int(rtt_ms))
            self.last_lag_frames = max(0, int(lag_frames))
            if dropped > 0:
                self.dropped_frames += int(dropped)
            if self.last_lag_frames >= 10:
                return self._step_down_locked(
                    br_factor=0.68,
                    fps_factor=0.75,
                    force_idr=self.last_lag_frames >= 20,
                    reason="client_lag",
                    now=ts,
                    cooldown=1.0,
                )
            if (rtt_ms is not None and rtt_ms > 260) or dropped > 0:
                return self._step_down_locked(
                    br_factor=0.70,
                    fps_factor=0.78,
                    force_idr=dropped > 0,
                    reason="client_rtt" if dropped == 0 else "client_drop",
                    now=ts,
                    cooldown=1.2,
                )
            if rtt_ms is not None and rtt_ms < 110 and dropped == 0 and self.last_lag_frames <= 3:
                self.slow_streak = 0
                self.smooth_streak += 6
                if self.smooth_streak >= 18:
                    return self._step_up_locked(now=ts, cooldown=2.0)
            return None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            throttled = (
                self.current_bitrate_kbps < int(self.target_bitrate_kbps * 0.92)
                or self.current_fps < self.target_fps
            )
            return {
                "bitrate_kbps": self.current_bitrate_kbps,
                "fps": self.current_fps,
                "target_bitrate_kbps": self.target_bitrate_kbps,
                "target_fps": self.target_fps,
                "state": "throttled" if throttled else "steady",
                "dropped_frames": self.dropped_frames,
                "last_rtt_ms": self.last_rtt_ms,
                "last_lag_frames": self.last_lag_frames,
            }


class RemoteScreenManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._sessions: dict[str, dict[str, Any]] = {}
        self._pilots: dict[str, dict[str, Any]] = {}
        self._spatial_cache: dict[str, dict[str, Any]] = {}
        self._policy: dict[str, bool] = {"allow_view": True, "allow_control": True, "local_yield": False}
        self._cua_metrics: tuple[float, float, float, float] = (0.0, 1728.0, 1117.0, 2.0)  # (ts, w, h, scale)
        self._win_bounds_cache: dict[str, tuple[float, float, float, float, float, int]] = {}  # wid -> (ts, x, y, w, h, pid)

    def get_policy(self) -> dict[str, bool]:
        with self._lock:
            return dict(self._policy)

    def set_policy(
        self,
        *,
        allow_view: bool | None = None,
        allow_control: bool | None = None,
        local_yield: bool | None = None,
    ) -> dict[str, Any]:
        to_cleanup: list[dict[str, Any]] = []
        with self._cond:
            if allow_view is not None:
                self._policy["allow_view"] = bool(allow_view)
            if allow_control is not None:
                self._policy["allow_control"] = bool(allow_control)
            if local_yield is not None:
                self._policy["local_yield"] = bool(local_yield)
            if allow_view is False:
                for sid in list(self._sessions.keys()):
                    sess = self._sessions.pop(sid, None)
                    if sess is not None:
                        sess["active"] = False
                        to_cleanup.append(sess)
                    self._pilots.pop(sid, None)
                self._cond.notify_all()
            policy_copy = dict(self._policy)
        if to_cleanup:
            threading.Thread(target=self._cleanup_many, args=(to_cleanup,), daemon=True).start()
        return policy_copy

    def get_active_summary(self) -> dict[str, Any]:
        now_ts = time.time()
        with self._lock:
            expired = self._pop_expired_locked(now_ts)
            sessions = [self._public(s, now_ts) for s in self._sessions.values()]
            policy = dict(self._policy)
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        return {
            "active_count": len(sessions),
            "sessions": sessions,
            "policy": policy,
        }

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
        input_proc = sess.pop("_input_proc", None)
        had_input = bool(sess.get("_had_input"))
        released_via_loop = False
        if input_proc is not None and had_input and input_proc.poll() is None and input_proc.stdin is not None:
            try:
                input_proc.stdin.write(b'{"kind":"release_modifiers"}\n')
                input_proc.stdin.flush()
                if input_proc.stdout is not None:
                    ready, _, _ = select.select([input_proc.stdout], [], [], 0.35)
                    if ready:
                        input_proc.stdout.readline()
                released_via_loop = True
            except OSError:
                released_via_loop = False
        _terminate_proc(input_proc, timeout=0.6)
        _terminate_proc(sess.pop("_caffeinate_proc", None), timeout=1.0)
        helper = str(sess.get("_helper_bin") or "")
        if not released_via_loop and helper and had_input and Path(helper).is_file() and os.access(helper, os.X_OK):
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
        """Spawn persistent `veeco-screen-helper stream` outside lock (strictly 1 stream max)."""
        other_procs: list[subprocess.Popen] = []
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return
            old_proc = sess.pop("_stream_proc", None)
            # Single-stream replayd guard: macOS caps concurrent SCStreams per binary at 2 and hangs on 3+.
            for other_sid, other_s in self._sessions.items():
                if other_sid != sid and other_s.get("_stream_proc") is not None:
                    other_procs.append(other_s.pop("_stream_proc"))
                    other_s["_stream_gen"] = int(other_s.get("_stream_gen") or 0) + 1
            helper = str(sess.get("_helper_bin") or "")
            mode = str(sess.get("mode") or "desktop")
            display_id = str(sess.get("display_id") or "")
            window_id = str(sess.get("window_id") or "")
            quality = str(sess.get("quality") or "auto")
            codec = str(sess.get("codec") or "jpeg")
            fps = int(sess.get("fps") or DEFAULT_FPS)
            gen = int(sess.get("_stream_gen") or 0) + 1
            sess["_stream_gen"] = gen
            sess["_h264_ring"].clear()
            sess["last_keyframe_bytes"] = b""
            sess["last_keyframe_seq"] = 0
            sess["last_v264_seq"] = 0
            sess["_last_lag_frames"] = 0
            sess["_last_keyframe_req_ts"] = 0.0
        for op in other_procs:
            _terminate_proc(op, timeout=0.6)
        if old_proc is not None:
            _terminate_proc(old_proc, timeout=0.8)
        if not helper or not Path(helper).is_file() or mode not in ("desktop", "window"):
            return
        prof = _quality_profile(quality, fps=fps, codec=codec)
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
            "--codec",
            codec,
            "--bitrate",
            str(prof["bitrate_kbps"]),
        ]
        if display_id:
            cmd += ["--display", display_id]
        if mode == "window" and window_id:
            cmd += ["--window", window_id]
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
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
                    pkt = _read_exact(stdout, flen)
                    if len(pkt) < flen:
                        break
                    is_v264 = len(pkt) >= 8 and pkt[:4] == b"V264"
                    is_key = is_v264 and bool(pkt[4] & 0x01)
                    with self._cond:
                        cur = self._sessions.get(sid)
                        if not cur or not cur.get("active") or int(cur.get("_stream_gen") or 0) != gen:
                            break
                        next_seq = int(cur.get("frame_seq") or 0) + 1
                        cur["last_frame_bytes"] = pkt
                        cur["last_frame_mime"] = "video/h264" if is_v264 else "image/jpeg"
                        cur["last_frame_ts"] = time.time()
                        cur["frame_seq"] = next_seq
                        if is_v264:
                            v264_seq = (pkt[5] << 16) | (pkt[6] << 8) | pkt[7]
                            cur["last_v264_seq"] = v264_seq
                            ring: deque = cur["_h264_ring"]
                            if is_key:
                                ring.clear()
                                cur["last_keyframe_bytes"] = pkt
                                cur["last_keyframe_seq"] = next_seq
                            ring.append((next_seq, pkt, is_key))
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
            "fps": int(s.get("fps") or DEFAULT_FPS),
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
        fps: int | float | str | None = None,
        codec: str = "jpeg",
        keep_awake: bool = False,
        ttl_seconds: float = IDLE_TIMEOUT_SEC,
        data_root: Path | None = None,
        replace_session_id: str = "",
        auto_stream: bool = True,
    ) -> dict[str, Any]:
        raw_mode = str(mode or "desktop").strip().lower()
        clean_mode = raw_mode if raw_mode in VALID_MODES else "desktop"
        raw_q = str(quality or "auto").strip().lower()
        clean_q = raw_q if raw_q in VALID_QUALITIES else "auto"
        raw_codec = str(codec or "jpeg").strip().lower()
        clean_codec = raw_codec if raw_codec in VALID_CODECS else "jpeg"
        clean_fps = _clamp_fps(fps, fallback=DEFAULT_FPS)
        ttl = max(15.0, min(float(ttl_seconds or IDLE_TIMEOUT_SEC), 1800.0))
        now_ts = time.time()
        caff_proc = None
        if keep_awake and sys.platform == "darwin" and shutil.which("caffeinate"):
            try:
                caff_proc = subprocess.Popen(["caffeinate", "-di"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                caff_proc = None
        helper_bin = ensure_screen_helper(data_root, compile_if_missing=bool(data_root)) if data_root else ""
        replaced_sess: dict[str, Any] | None = None
        rep_sid = str(replace_session_id or "").strip()
        with self._cond:
            if not self._policy.get("allow_view", True):
                allow_view_denied = True
                expired = []
                too_many = False
                sid = ""
                pub = None
            else:
                allow_view_denied = False
                expired = self._pop_expired_locked(now_ts)
                if rep_sid and rep_sid in self._sessions:
                    replaced_sess = self._sessions.pop(rep_sid, None)
                    if replaced_sess is not None:
                        replaced_sess["active"] = False
                    self._pilots.pop(rep_sid, None)
                if len(self._sessions) >= MAX_ACTIVE_SESSIONS:
                    if caff_proc is not None:
                        expired.append({"_caffeinate_proc": caff_proc})
                    too_many = True
                    sid = ""
                    pub = None
                else:
                    too_many = False
                    sid = secrets.token_hex(8)
                    init_prof = _quality_profile(clean_q, fps=clean_fps, codec=clean_codec)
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
                        "fps": clean_fps,
                        "codec": clean_codec,
                        "keep_awake": bool(keep_awake and caff_proc is not None),
                        "created": int(now_ts),
                        "last_activity": now_ts,
                        "expires_at": now_ts + ttl,
                        "ttl": ttl,
                        "last_frame_ts": 0.0,
                        "last_frame_bytes": b"",
                        "last_frame_mime": "video/h264" if clean_codec == "h264" else "image/jpeg",
                        "last_keyframe_bytes": b"",
                        "last_keyframe_seq": 0,
                        "last_v264_seq": 0,
                        "_last_lag_frames": 0,
                        "_h264_ring": deque(maxlen=60),
                        "_stream_ctrl_lock": threading.Lock(),
                        "_last_keyframe_req_ts": 0.0,
                        "_stream_clients": 0,
                        "_idle_reap_gen": 0,
                        "frame_seq": 0,
                        "active": True,
                        "_helper_bin": helper_bin,
                        "_data_root": str(data_root) if data_root else "",
                        "_caffeinate_proc": caff_proc,
                        "_stream_proc": None,
                        "_input_proc": None,
                        "_input_lock": threading.Lock(),
                        "_stream_gen": 0,
                        "_had_input": False,
                        "_rate_ctrl": ScreenRateController(init_prof["bitrate_kbps"], init_prof["fps"]),
                    }
                    self._sessions[sid] = sess
                    pub = self._public(sess, now_ts)
        if allow_view_denied:
            if caff_proc is not None:
                _terminate_proc(caff_proc, timeout=0.6)
            raise Problem("电脑端已关闭远程观看", 403)
        if replaced_sess is not None:
            self._cleanup_session_resources(replaced_sess)
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if too_many:
            raise Problem(f"同时开启的实时界面会话已达上限（{MAX_ACTIVE_SESSIONS}）", 429)
        if auto_stream and clean_mode == "window" and str(window_id or "").strip():
            self._focus_session_window_sync(sid)
        if auto_stream and helper_bin and clean_mode in ("desktop", "window"):
            self._start_or_restart_helper_stream(sid)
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
        fps: int | float | str | None = None,
        codec: str | None = None,
        auto_stream: bool = True,
    ) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        now_ts = time.time()
        restart_stream = False
        prev_mode = ""
        prev_codec = ""
        with self._cond:
            if not self._policy.get("allow_view", True):
                raise Problem("电脑端已关闭远程观看", 403)
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            if not sess:
                pub = None
            else:
                prev_mode = str(sess.get("mode") or "desktop")
                prev_codec = str(sess.get("codec") or "jpeg")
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
                if fps is not None and str(fps).strip() != "":
                    next_fps = _clamp_fps(fps, fallback=int(sess.get("fps") or DEFAULT_FPS))
                    if next_fps != int(sess.get("fps") or DEFAULT_FPS):
                        sess["fps"] = next_fps
                        restart_stream = True
                if codec is not None and str(codec).strip().lower() in VALID_CODECS:
                    next_codec = str(codec).strip().lower()
                    if next_codec != str(sess.get("codec") or "jpeg"):
                        sess["codec"] = next_codec
                        restart_stream = True
                if restart_stream:
                    sess["_h264_ring"].clear()
                    sess["last_keyframe_bytes"] = b""
                    sess["last_keyframe_seq"] = 0
                    sess["last_v264_seq"] = 0
                    sess["_last_lag_frames"] = 0
                    rc = sess.get("_rate_ctrl")
                    if rc is not None:
                        np = _quality_profile(sess["quality"], fps=sess["fps"], codec=sess["codec"])
                        rc.update_target(np["bitrate_kbps"], np["fps"])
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
            if pub["mode"] == "window" and str(pub.get("window_id") or "").strip():
                self._focus_session_window_sync(sid)
            hot_ok = False
            if (
                prev_mode in ("desktop", "window")
                and pub["mode"] in ("desktop", "window")
                and pub["codec"] == prev_codec
            ):
                hot_ok = self._hot_switch_helper_stream(sid)
            if not hot_ok:
                self._start_or_restart_helper_stream(sid)
        elif auto_stream and pub["mode"] == "window" and str(pub.get("window_id") or "").strip():
            self._focus_session_window_async(sid)
        return pub

    def _hot_switch_helper_stream(self, sid: str) -> bool:
        """Hot-switch an active SCStream in place over stdin (~30ms vs ~1s process respawn)."""
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return False
            proc = sess.get("_stream_proc")
            ctrl_lock = sess.get("_stream_ctrl_lock")
            mode = str(sess.get("mode") or "desktop")
            display_id = str(sess.get("display_id") or "0") or "0"
            window_id = str(sess.get("window_id") or "0") or "0"
            quality = str(sess.get("quality") or "auto")
            fps = int(sess.get("fps") or DEFAULT_FPS)
            codec = str(sess.get("codec") or "jpeg")
        if proc is None or proc.stdin is None or proc.poll() is not None or mode not in ("desktop", "window"):
            return False
        if ctrl_lock is None:
            return False
        prof = _quality_profile(quality, fps=fps, codec=codec)
        cmd_line = f"S {mode} {display_id} {window_id} {prof['max_dim']} {prof['fps']} {prof['bitrate_kbps']} {prof['quality']}\n".encode("ascii")
        with ctrl_lock:
            try:
                proc.stdin.write(cmd_line)
                proc.stdin.flush()
                return True
            except OSError:
                return False

    def register_stream_client(self, session_id: str) -> None:
        sid = str(session_id or "").strip()
        need_wake = False
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return
            sess["_stream_clients"] = int(sess.get("_stream_clients") or 0) + 1
            sess["_idle_reap_gen"] = int(sess.get("_idle_reap_gen") or 0) + 1
            if (
                sess.get("_stream_proc") is None
                and str(sess.get("mode") or "desktop") in ("desktop", "window")
                and str(sess.get("_helper_bin") or "")
            ):
                need_wake = True
        if need_wake:
            self._start_or_restart_helper_stream(sid)

    def unregister_stream_client(self, session_id: str, *, idle_grace_sec: float = 6.0) -> None:
        sid = str(session_id or "").strip()
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return
            cur_clients = max(0, int(sess.get("_stream_clients") or 0) - 1)
            sess["_stream_clients"] = cur_clients
            if cur_clients > 0:
                return
            reap_gen = int(sess.get("_idle_reap_gen") or 0) + 1
            sess["_idle_reap_gen"] = reap_gen

        def _reap_if_idle() -> None:
            time.sleep(max(0.2, idle_grace_sec))
            proc_to_kill = None
            with self._lock:
                cur = self._sessions.get(sid)
                if (
                    cur
                    and cur.get("active")
                    and int(cur.get("_stream_clients") or 0) == 0
                    and int(cur.get("_idle_reap_gen") or 0) == reap_gen
                ):
                    proc_to_kill = cur.pop("_stream_proc", None)
            if proc_to_kill is not None:
                _terminate_proc(proc_to_kill, timeout=0.6)

        threading.Thread(target=_reap_if_idle, name=f"veeco-ls-reap-{sid[:6]}", daemon=True).start()

    def _focus_session_window_sync(self, sid: str) -> None:
        try:
            self.forward_input(sid, {"kind": "focus_window"})
        except Exception:
            pass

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

    def request_keyframe(self, session_id: str, *, min_interval: float = 0.25) -> bool:
        """Ask the live helper stream to emit a fresh H.264 IDR keyframe immediately."""
        sid = str(session_id or "").strip()
        now_m = time.monotonic()
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return False
            proc = sess.get("_stream_proc")
            ctrl_lock = sess.get("_stream_ctrl_lock")
            last_req = float(sess.get("_last_keyframe_req_ts") or 0.0)
            if proc is None or proc.stdin is None or proc.poll() is not None:
                return False
            if min_interval > 0 and (now_m - last_req) < min_interval:
                return False
            sess["_last_keyframe_req_ts"] = now_m
        if ctrl_lock is None:
            return False
        with ctrl_lock:
            try:
                proc.stdin.write(b"K\n")
                proc.stdin.flush()
                return True
            except OSError:
                return False

    def set_stream_bitrate(self, session_id: str, kbps: int) -> bool:
        """Dynamically tune live H.264 encoder bitrate without restarting the stream."""
        sid = str(session_id or "").strip()
        try:
            clamped = max(250, min(12000, int(round(float(kbps)))))
        except (TypeError, ValueError):
            return False
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return False
            proc = sess.get("_stream_proc")
            ctrl_lock = sess.get("_stream_ctrl_lock")
            if proc is None or proc.stdin is None or proc.poll() is not None:
                return False
        if ctrl_lock is None:
            return False
        with ctrl_lock:
            try:
                proc.stdin.write(f"B {clamped}\n".encode("ascii"))
                proc.stdin.flush()
                return True
            except OSError:
                return False

    def set_stream_fps(self, session_id: str, fps: int) -> bool:
        """Dynamically tune live SCStream/H.264 capture fps without restarting."""
        sid = str(session_id or "").strip()
        try:
            clamped = max(1, min(60, int(round(float(fps)))))
        except (TypeError, ValueError):
            return False
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return False
            proc = sess.get("_stream_proc")
            ctrl_lock = sess.get("_stream_ctrl_lock")
            if proc is None or proc.stdin is None or proc.poll() is not None:
                return False
        if ctrl_lock is None:
            return False
        with ctrl_lock:
            try:
                proc.stdin.write(f"F {clamped}\n".encode("ascii"))
                proc.stdin.flush()
                return True
            except OSError:
                return False

    def _apply_rate_adjustment(self, sid: str, adj: dict[str, Any] | None) -> None:
        if not adj:
            return
        if adj.get("bitrate_kbps") is not None:
            self.set_stream_bitrate(sid, int(adj["bitrate_kbps"]))
        if adj.get("fps") is not None:
            self.set_stream_fps(sid, int(adj["fps"]))
        if adj.get("force_idr"):
            self.request_keyframe(sid)

    def report_stream_delivery(self, session_id: str, send_ms: float, *, overflow: bool = False) -> dict[str, Any] | None:
        sid = str(session_id or "").strip()
        with self._lock:
            sess = self._sessions.get(sid)
            rc = sess.get("_rate_ctrl") if sess else None
        if rc is None:
            return None
        adj = rc.record_send(send_ms, overflow=overflow)
        if adj:
            self._apply_rate_adjustment(sid, adj)
        return adj

    def report_client_telemetry(
        self,
        session_id: str,
        *,
        rtt_ms: int | None = None,
        dropped: int = 0,
        client_v264_seq: int | None = None,
    ) -> dict[str, Any] | None:
        sid = str(session_id or "").strip()
        lag_frames = 0
        with self._lock:
            sess = self._sessions.get(sid)
            rc = sess.get("_rate_ctrl") if sess else None
            if sess is not None and client_v264_seq is not None and int(client_v264_seq) > 0:
                server_seq = int(sess.get("last_v264_seq") or 0)
                cseq = int(client_v264_seq)
                if server_seq > 0:
                    diff = (server_seq - cseq) & 0xFFFFFF
                    if diff < 0x800000:
                        lag_frames = diff
                sess["_last_lag_frames"] = lag_frames
        if rc is None:
            return None
        adj = rc.record_client_telemetry(rtt_ms=rtt_ms, dropped=dropped, lag_frames=lag_frames)
        if adj:
            self._apply_rate_adjustment(sid, adj)
        return adj

    def get_initial_stream_frame(self, session_id: str, *, wait_timeout: float = 1.5) -> tuple[int, bytes, str]:
        """Return initial stream packet; for H.264 always guarantees an IDR keyframe."""
        sid = str(session_id or "").strip()
        with self._cond:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                raise Problem("实时界面会话已结束", 410)
            codec = str(sess.get("codec") or "jpeg")
            mode = str(sess.get("mode") or "desktop")
            is_h264 = codec == "h264" and mode in ("desktop", "window")
            if is_h264:
                key_bytes = bytes(sess.get("last_keyframe_bytes") or b"")
                key_seq = int(sess.get("last_keyframe_seq") or 0)
                if key_bytes and key_seq > 0:
                    return key_seq, key_bytes, "video/h264"
        if is_h264:
            self.request_keyframe(sid, min_interval=0.0)
            deadline = time.monotonic() + max(0.1, min(wait_timeout, 5.0))
            with self._cond:
                while True:
                    sess = self._sessions.get(sid)
                    if not sess or not sess.get("active"):
                        raise Problem("实时界面会话已结束", 410)
                    key_bytes = bytes(sess.get("last_keyframe_bytes") or b"")
                    key_seq = int(sess.get("last_keyframe_seq") or 0)
                    if key_bytes and key_seq > 0:
                        return key_seq, key_bytes, "video/h264"
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        break
                    self._cond.wait(timeout=rem)
        raw = self.capture_frame(sid)
        mime = "video/h264" if raw[:4] == b"V264" else ("image/jpeg" if raw[:2] == b"\xff\xd8" else "image/png")
        return self.current_frame_seq(sid), raw, mime

    def wait_next_stream_frames(self, session_id: str, after_seq: int, timeout: float = 1.5) -> tuple[int, list[bytes], str]:
        """Wait for next ordered stream frames; H.264 resets cleanly to latest keyframe on gaps."""
        sid = str(session_id or "").strip()
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                raise Problem("实时界面会话已结束", 410)
            is_h264 = str(sess.get("codec") or "jpeg") == "h264" and str(sess.get("mode") or "desktop") in ("desktop", "window")
        if not is_h264:
            seq, frame, mime = self.wait_next_frame(sid, after_seq=after_seq, timeout=timeout)
            return seq, ([frame] if frame else []), mime

        deadline = time.monotonic() + max(0.05, min(float(timeout or 1.5), 10.0))
        with self._cond:
            while True:
                sess = self._sessions.get(sid)
                if not sess or not sess.get("active"):
                    raise Problem("实时界面会话已结束", 410)
                ring: deque = sess["_h264_ring"]
                cur_seq = int(sess.get("frame_seq") or 0)
                if ring and cur_seq > after_seq:
                    # If the consumer missed a keyframe reset or lagged behind ring head, start from the ring's keyframe.
                    items = list(ring)
                    if after_seq > 0 and items[0][0] > after_seq + 1:
                        selected = items
                    else:
                        selected = [it for it in items if it[0] > after_seq]
                    if selected:
                        now_ts = time.time()
                        sess["last_activity"] = now_ts
                        sess["expires_at"] = now_ts + sess["ttl"]
                        return selected[-1][0], [bytes(it[1]) for it in selected], "video/h264"
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return cur_seq, [], "video/h264"
                self._cond.wait(timeout=rem)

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
                raw_cached = bytes(sess["last_frame_bytes"]) if sess.get("last_frame_bytes") else b""
                is_cached_h264 = raw_cached[:4] == b"V264"
                cached_bytes = (
                    raw_cached
                    if (
                        raw_cached
                        and not is_cached_h264
                        and (stream_running or (now_ts - float(sess.get("last_frame_ts") or 0.0)) < fresh_window)
                    )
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
            px, py = _to_px(payload.get("x", 0.5), payload.get("y", 0.5))
            scroll_calls: list[dict[str, Any]] = []
            if abs(dy) >= abs(dx):
                if abs(dy) > 0.5:
                    scroll_calls.append({
                        "scope": "desktop", "x": px, "y": py,
                        "direction": "up" if dy > 0 else "down",
                        "amount": max(2, min(18, int(round(abs(dy) / 22.0)))),
                        "post_action_wait": "none",
                    })
                if abs(dx) >= 6.0:
                    scroll_calls.append({
                        "scope": "desktop", "x": px, "y": py,
                        "direction": "left" if dx > 0 else "right",
                        "amount": max(1, min(12, int(round(abs(dx) / 24.0)))),
                        "post_action_wait": "none",
                    })
            else:
                if abs(dx) > 0.5:
                    scroll_calls.append({
                        "scope": "desktop", "x": px, "y": py,
                        "direction": "left" if dx > 0 else "right",
                        "amount": max(2, min(18, int(round(abs(dx) / 22.0)))),
                        "post_action_wait": "none",
                    })
                if abs(dy) >= 6.0:
                    scroll_calls.append({
                        "scope": "desktop", "x": px, "y": py,
                        "direction": "up" if dy > 0 else "down",
                        "amount": max(1, min(12, int(round(abs(dy) / 24.0)))),
                        "post_action_wait": "none",
                    })
            if not scroll_calls:
                return {"ok": True, "kind": kind, "backend": "cua_driver_noop"}
            if len(scroll_calls) > 1:
                try:
                    last_rc = 0
                    for sc in scroll_calls:
                        r_sc = subprocess.run(
                            [cua_bin, "call", "scroll"],
                            input=json.dumps(sc, ensure_ascii=False),
                            capture_output=True, text=True, timeout=4, check=False,
                        )
                        last_rc = r_sc.returncode
                    return {"ok": last_rc == 0, "kind": kind, "backend": "cua_driver"}
                except (OSError, subprocess.TimeoutExpired) as exc:
                    return {"ok": False, "kind": kind, "backend": "cua_driver", "error": str(exc)[:120]}
            tool = "scroll"
            args = scroll_calls[0]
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

    def _send_via_input_loop(self, sid: str, helper: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        """Send one JSON command over a persistent `veeco-screen-helper input-loop` pipe."""
        with self._lock:
            sess = self._sessions.get(sid)
            if not sess or not sess.get("active"):
                return None
            inp_lock = sess.get("_input_lock")
            if inp_lock is None:
                inp_lock = threading.Lock()
                sess["_input_lock"] = inp_lock
        line_bytes = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with inp_lock:
            with self._lock:
                sess = self._sessions.get(sid)
                if not sess or not sess.get("active"):
                    return None
                proc = sess.get("_input_proc")
            if proc is None or proc.poll() is not None:
                if proc is not None:
                    _terminate_proc(proc, timeout=0.3)
                try:
                    proc = subprocess.Popen(
                        [helper, "input-loop"],
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        bufsize=0,
                    )
                except OSError:
                    return None
                with self._lock:
                    cur = self._sessions.get(sid)
                    if cur and cur.get("active"):
                        cur["_input_proc"] = proc
                    else:
                        _terminate_proc(proc, timeout=0.3)
                        return None
            try:
                assert proc.stdin is not None and proc.stdout is not None
                proc.stdin.write(line_bytes)
                proc.stdin.flush()
                ready, _, _ = select.select([proc.stdout], [], [], 3.0)
                if not ready:
                    raise TimeoutError("input-loop timeout")
                raw = proc.stdout.readline()
                if not raw:
                    raise BrokenPipeError("input-loop eof")
                parsed = json.loads(raw.decode("utf-8", "replace").strip())
                if isinstance(parsed, dict):
                    return parsed
            except (OSError, ValueError, TimeoutError):
                with self._lock:
                    cur = self._sessions.get(sid)
                    if cur and cur.get("_input_proc") is proc:
                        cur["_input_proc"] = None
                _terminate_proc(proc, timeout=0.3)
        return None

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
            allow_ctrl = bool(self._policy.get("allow_control", True))
            local_yield_enabled = bool(self._policy.get("local_yield", False))
            if sess:
                sess["last_activity"] = now_ts
                sess["expires_at"] = now_ts + sess["ttl"]
                if allow_ctrl:
                    sess["_had_input"] = True
                    sess["_last_synthetic_ts"] = now_ts
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if not sess:
            raise Problem("远程接管会话已超时断开", 410)
        if not allow_ctrl:
            return {"ok": False, "error": "remote_control_paused", "reason": "电脑端已暂停远程操控（仅观看模式）"}

        kind = str((action or {}).get("kind") or "").strip().lower()
        if kind not in VALID_INPUT_KINDS:
            raise Problem(f"不支持的输入动作：{kind}")
        if kind == "type":
            kind = "type_atomic"
        payload = {**dict(action or {}), "kind": kind, "local_yield_enabled": local_yield_enabled}
        if "mode" not in payload:
            payload["mode"] = mode
        if display_id and "display_id" not in payload:
            payload["display_id"] = display_id
        if window_id and "window_id" not in payload:
            payload["window_id"] = window_id
        if driver_fn is not None:
            return driver_fn(kind, payload)
        if not prefer_cua and helper and Path(helper).is_file():
            # Fast path: persistent `input-loop` pipe (avoids ~25 fork/exec spawns/sec on scroll/drag).
            loop_parsed = self._send_via_input_loop(sid, helper, payload)
            if isinstance(loop_parsed, dict):
                loop_parsed.pop("text", None)
                if loop_parsed.get("ok"):
                    return loop_parsed
                if loop_parsed.get("error") == "accessibility_permission_required":
                    with self._lock:
                        cur = self._sessions.get(sid)
                        if cur:
                            cur["_prefer_cua_input"] = True
                    cua_res = self._forward_via_cua_driver(sid, kind, payload, helper)
                    if cua_res is not None:
                        return cua_res
                return loop_parsed
            try:
                # Fallback: one-shot stdin (--stdin) so secret_type passwords/OTPs never appear in ps/argv!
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

    def _query_session_hid_state(self, sid: str, helper: str) -> dict[str, Any]:
        """Query passive physical HID tap status via persistent input-loop, falling back to legacy guard."""
        if sid and helper and Path(helper).is_file() and os.access(helper, os.X_OK):
            res = self._send_via_input_loop(sid, helper, {"kind": "hid_status"})
            if isinstance(res, dict) and res.get("ok"):
                return {
                    "hid_idle_ms": int(res.get("hid_idle_ms") if res.get("hid_idle_ms") is not None else 9999),
                    "physical_idle_ms": int(res.get("physical_idle_ms") if res.get("physical_idle_ms") is not None else 9999),
                    "tap_active": bool(res.get("tap_active")),
                    "physical_esc_ts": float(res.get("physical_esc_ts") or 0.0),
                    "physical_esc_count": int(res.get("physical_esc_count") or 0),
                    "secure_input": bool(res.get("secure_input")),
                }
        idle_ms, sec = self._query_helper_guard(helper)
        return {
            "hid_idle_ms": idle_ms,
            "physical_idle_ms": idle_ms,
            "tap_active": False,
            "physical_esc_ts": 0.0,
            "physical_esc_count": 0,
            "secure_input": sec,
        }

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
            rc = sess.get("_rate_ctrl") if sess else None
            policy = dict(self._policy)
        if not sess:
            raise Problem("实时界面会话已结束或不存在", 410)
        secure_input = False
        if helper and Path(helper).is_file():
            _, sec = self._query_helper_guard(helper)
            secure_input = bool(sec)
        summary = str(pilot.get("summary") or "")
        return {
            "ok": True,
            "session_id": sid,
            "ts": int(time.time() * 1000),
            "secure_input": secure_input,
            "mode": str(sess.get("mode") or "desktop"),
            "window_id": str(sess.get("window_id") or ""),
            "window_title": str(sess.get("window_title") or ""),
            "server_v264_seq": int(sess.get("last_v264_seq") or 0),
            "lag_frames": int(sess.get("_last_lag_frames") or 0),
            "rate": rc.snapshot() if rc is not None else {},
            "policy": policy,
            "pilot": {
                "active": bool(pilot.get("active")),
                "status": str(pilot.get("status") or "idle"),
                "summary": summary,
                "speak_text": summary[:60],
                "instruction": str(pilot.get("instruction") or ""),
                "confirm_id": str(pilot.get("confirm_id") or ""),
                "run_token": int(pilot.get("run_token") or 0),
                "engine_id": str(pilot.get("engine_id") or ""),
                "engine_label": str(pilot.get("engine_label") or ""),
                "updated": int(pilot.get("updated") or 0),
            },
        }

    def _query_helper_preflight(self, helper: str, timeout: float = 3.0) -> dict[str, Any]:
        if not helper or not Path(helper).is_file():
            return {}
        try:
            pf_res = subprocess.run([helper, "preflight"], capture_output=True, text=True, timeout=timeout, check=False)
            if pf_res.returncode == 0 and pf_res.stdout.strip():
                obj = json.loads(pf_res.stdout.strip().splitlines()[-1])
                if isinstance(obj, dict):
                    obj["windows"] = _filter_capturable_windows(obj.get("windows"))
                    return obj
        except Exception:
            pass
        return {}

    def _auto_follow_frontmost_window(
        self,
        sid: str,
        helper: str,
        *,
        prev_mode: str,
        prev_win_id: str,
        before_pf: dict[str, Any] | None = None,
    ) -> None:
        """Auto-follow newly opened/focused capturable window without locking onto overlay daemons."""
        if prev_mode not in ("window", "browser") or not helper or not Path(helper).is_file():
            return
        try:
            before_pid = int((before_pf or {}).get("frontmost_pid") or 0)
        except (TypeError, ValueError):
            before_pid = 0
        pf_after = self._query_helper_preflight(helper, timeout=3.0)
        try:
            after_pid = int(pf_after.get("frontmost_pid") or 0)
        except (TypeError, ValueError):
            after_pid = 0
        target = _pick_frontmost_window(pf_after)
        same_as_before = (
            (after_pid > 0 and after_pid == before_pid)
            or (prev_mode == "window" and target is not None and str(target.get("id") or "") == prev_win_id)
        )
        if same_as_before:
            time.sleep(0.35)
            pf_after = self._query_helper_preflight(helper, timeout=3.0)
            try:
                after_pid = int(pf_after.get("frontmost_pid") or 0)
            except (TypeError, ValueError):
                after_pid = 0
            target = _pick_frontmost_window(pf_after)
        if not target:
            return
        t_id = str(target.get("id") or "").strip()
        t_title = str(target.get("title") or "").strip()
        t_owner = str(target.get("owner") or "").strip()
        if not t_id:
            return
        if prev_mode == "window":
            if t_id != prev_win_id:
                self.switch_session(sid, mode="window", window_id=t_id, window_title=t_title)
        elif prev_mode == "browser":
            if after_pid > 0 and after_pid != before_pid and t_owner.lower() != "veeco":
                self.switch_session(sid, mode="window", window_id=t_id, window_title=t_title)

    def _execute_fast_actions(
        self,
        sid: str,
        actions: list[dict[str, Any]],
        *,
        windows: list[dict[str, Any]],
        confirmed: bool,
        still_owned=None,
    ) -> tuple[bool, str]:
        """Validate all Brain 1 actions strictly before executing at most 4 steps."""
        if not isinstance(actions, list) or not actions or len(actions) > 4:
            return False, ""
        win_by_id = {str(w.get("id") or ""): w for w in windows if isinstance(w, dict) and w.get("id")}
        validated: list[tuple[str, dict[str, Any]]] = []
        for raw in actions:
            if not isinstance(raw, dict):
                return False, ""
            op = str(raw.get("op") or "").strip().lower()
            if op == "open_app":
                app_name = str(raw.get("app") or "").strip()
                if not app_name or len(app_name) > 80 or any(c in app_name for c in ("\n", "\r", "\x00")):
                    return False, ""
                validated.append(("open_app", {"app": app_name}))
            elif op == "focus_window":
                wid = str(raw.get("window_id") or "").strip()
                if not wid or wid not in win_by_id:
                    return False, ""
                validated.append(("focus_window", {"window_id": wid, "window_title": str(win_by_id[wid].get("title") or "")}))
            elif op == "open_url":
                url = str(raw.get("url") or "").strip()
                if not url.startswith(("http://", "https://")) or len(url) > 512 or any(ch.isspace() or ord(ch) < 32 for ch in url):
                    return False, ""
                validated.append(("open_url", {"url": url}))
            elif op == "scroll":
                try:
                    dx = int(round(float(raw.get("dx") or 0)))
                    dy = int(round(float(raw.get("dy") or 0)))
                except (TypeError, ValueError):
                    return False, ""
                dx = max(-2400, min(2400, dx))
                dy = max(-2400, min(2400, dy))
                if dx == 0 and dy == 0:
                    return False, ""
                validated.append(("scroll", {"kind": "scroll", "dx": dx, "dy": dy}))
            elif op == "key":
                key = str(raw.get("key") or "").strip().lower()
                if key not in _SAFE_FAST_KEYS:
                    return False, ""
                validated.append(("input", {"kind": "key", "key": key}))
            elif op == "hotkey":
                mods_raw = raw.get("modifiers")
                kname = str(raw.get("key") or "").strip().lower()
                if not isinstance(mods_raw, list) or not mods_raw or not kname:
                    return False, ""
                mods = [str(m).strip().lower() for m in mods_raw if str(m).strip()]
                if not mods or any(m not in _SAFE_FAST_MODS for m in mods):
                    return False, ""
                if len(kname) != 1 and kname not in _SAFE_FAST_KEYS and kname not in ("backspace", "delete"):
                    return False, ""
                if not confirmed and _normalize_hotkey_tuple(mods, kname) in _BLOCKED_FAST_HOTKEYS:
                    return False, ""
                validated.append(("input", {"kind": "hotkey", "modifiers": mods, "key": kname}))
            elif op == "type_text":
                txt = str(raw.get("text") or "")
                if not txt or len(txt) > 200:
                    return False, ""
                validated.append(("input", {"kind": "type_atomic", "text": txt}))
            elif op == "switch_stage":
                m = str(raw.get("mode") or "").strip().lower()
                if m not in VALID_MODES:
                    return False, ""
                validated.append(("switch_stage", {"mode": m}))
            else:
                return False, ""

        descriptions: list[str] = []
        for op, payload in validated:
            if still_owned is not None and not still_owned():
                return False, ""
            if op == "open_app":
                res = subprocess.run(
                    ["open", "-a", payload["app"]],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if res.returncode != 0:
                    return False, ""
                descriptions.append(f"已打开 {payload['app']}")
            elif op == "open_url":
                res = subprocess.run(
                    ["open", payload["url"]],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if res.returncode != 0:
                    return False, ""
                descriptions.append("已打开网页")
            elif op == "focus_window":
                self.switch_session(sid, mode="window", window_id=payload["window_id"], window_title=payload["window_title"])
                descriptions.append(f"已切换至 {payload['window_title'] or payload['window_id']}")
            elif op == "switch_stage":
                self.switch_session(sid, mode=payload["mode"])
                descriptions.append(f"已切换画面至 {payload['mode']}")
            elif op in ("scroll", "input"):
                self.forward_input(sid, payload)
                descriptions.append("已完成操作")
        return True, descriptions[-1] if descriptions else "已完成操作"

    def _run_pilot_worker(
        self,
        sid: str,
        cmd: str,
        run_token: int,
        data_root: str,
        *,
        confirmed: bool = False,
        barge_in: bool = False,
        pending_confirm: str = "",
        preferred_engine: str = "",
        line_id: str = "personal",
    ) -> None:
        def _set_status(
            active: bool,
            status: str,
            summary: str,
            *,
            confirm_id: str = "",
            instruction: str | None = None,
            engine_id: str = "",
            engine_label: str = "",
        ) -> None:
            with self._lock:
                cur = self._pilots.get(sid)
                if not cur or int(cur.get("run_token") or 0) != run_token:
                    return
                if (
                    not cur.get("active")
                    and cur.get("status") in ("stopped_physical_esc", "paused_secure_input", "paused_user_active")
                    and status not in ("stopped_physical_esc", "paused_secure_input", "paused_user_active")
                ):
                    return
                cur.update(
                    active=active,
                    status=status,
                    summary=str(summary or "")[:160],
                    confirm_id=confirm_id if confirm_id or status in ("cancelled", "done", "error", "stopped") else cur.get("confirm_id") or "",
                    engine_id=engine_id or cur.get("engine_id") or "",
                    engine_label=engine_label or cur.get("engine_label") or "",
                    updated=int(time.time()),
                )
                if instruction is not None:
                    cur["instruction"] = str(instruction)[:500]

        def _touch_synthetic() -> None:
            with self._lock:
                sess = self._sessions.get(sid)
                if sess:
                    sess["_last_synthetic_ts"] = time.time()

        with self._lock:
            init_sess = self._sessions.get(sid)
            init_helper = str((init_sess or {}).get("_helper_bin") or "")
        start_esc_count = 0
        if init_helper and Path(init_helper).is_file():
            init_hid = self._query_session_hid_state(sid, init_helper)
            start_esc_count = int(init_hid.get("physical_esc_count") or 0)

        def _still_owned() -> bool:
            with self._lock:
                sess = self._sessions.get(sid)
                cur = self._pilots.get(sid)
                if not sess or not sess.get("active") or not cur:
                    return False
                if not cur.get("active") or int(cur.get("run_token") or 0) != run_token:
                    return False
                helper = str(sess.get("_helper_bin") or "")
                last_syn = float(sess.get("_last_synthetic_ts") or 0.0)
                local_yield_on = bool(self._policy.get("local_yield", False))
            if helper and Path(helper).is_file():
                hid_state = self._query_session_hid_state(sid, helper)
                if hid_state.get("secure_input"):
                    _set_status(False, "paused_secure_input", "检测到密码/安全输入框，Pilot 已自动避让")
                    return False
                # Physical Esc emergency stop is always active regardless of local_yield.
                if int(hid_state.get("physical_esc_count") or 0) > start_esc_count:
                    _set_status(False, "stopped_physical_esc", "检测到本机实体 Esc，已紧急停止 Pilot")
                    return False
                if local_yield_on:
                    if hid_state.get("tap_active"):
                        phys_idle = hid_state.get("physical_idle_ms")
                        if phys_idle is not None and int(phys_idle) < HID_IDLE_PAUSE_MS:
                            _set_status(False, "paused_user_active", f"本机实体键鼠刚有操作（{phys_idle}ms 前），Pilot 已礼让暂停")
                            return False
                    else:
                        idle_ms = hid_state.get("hid_idle_ms")
                        if idle_ms is not None and int(idle_ms) < HID_IDLE_PAUSE_MS and (time.time() - last_syn) > 4.0:
                            _set_status(False, "paused_user_active", f"本机键鼠刚有操作（{idle_ms}ms 前），Pilot 已礼让暂停")
                            return False
            return True

        def _record_cooldown(eng_id: str, err_msg: str, is_billing: bool) -> None:
            if not data_root or not eng_id:
                return
            try:
                from . import agent_quota
                from .store import Store
                st = Store.open_existing(Path(data_root)) if hasattr(Store, "open_existing") else Store(Path(data_root))
                with st.tx() as db:
                    agent_quota.record_engine_cooldown(
                        db,
                        eng_id,
                        seconds=1800 if is_billing else 180,
                        reason=err_msg[:140],
                    )
            except Exception:
                pass

        try:
            engine = resolve_pilot_engine(data_root, preferred_engine=preferred_engine, line_id=line_id)
            if not engine.get("ready"):
                _set_status(False, "queued_no_engine", str(engine.get("reason") or "未检测到可用引擎"))
                return

            with self._lock:
                sess = self._sessions.get(sid)
                mode = str((sess or {}).get("mode") or "desktop")
                win_title = str((sess or {}).get("window_title") or "")
                win_id = str((sess or {}).get("window_id") or "")
                helper = str((sess or {}).get("_helper_bin") or "")

            before_pf = self._query_helper_preflight(helper, timeout=3.0)
            capturable_windows = list(before_pf.get("windows") or [])
            top_windows: list[str] = [
                str(w["title"])[:48]
                for w in capturable_windows[:8]
                if isinstance(w, dict) and w.get("title")
            ]

            # Brain 1: ultra-fast cross-lingual semantic router (no tools) before waking full agent.
            fast_res = _run_pilot_fast_router(
                cmd,
                sid=sid,
                engine=engine,
                mode=mode,
                win_title=win_title,
                windows=capturable_windows,
                installed_apps=_list_installed_mac_apps(),
                confirmed=confirmed,
                barge_in=barge_in,
                pending_confirm=pending_confirm,
                data_root=data_root,
                still_owned=_still_owned,
            )
            resolved_pending = False
            if isinstance(fast_res, dict):
                f_route = fast_res.get("route")
                f_summary = str(fast_res.get("summary") or "").strip()
                if pending_confirm and f_route == "confirm_approve":
                    cmd = pending_confirm
                    confirmed = True
                    resolved_pending = True
                    _set_status(
                        True,
                        "running",
                        "已语音确认，开始执行…",
                        instruction=cmd,
                        engine_id=str(engine.get("id") or ""),
                        engine_label=str(engine.get("label") or ""),
                    )
                    # Re-route the approved command via Brain 1 for fast actions if applicable.
                    fast_res = _run_pilot_fast_router(
                        cmd,
                        sid=sid,
                        engine=engine,
                        mode=mode,
                        win_title=win_title,
                        windows=capturable_windows,
                        installed_apps=_list_installed_mac_apps(),
                        confirmed=True,
                        barge_in=False,
                        data_root=data_root,
                        still_owned=_still_owned,
                    )
                    if isinstance(fast_res, dict):
                        f_route = fast_res.get("route")
                        f_summary = str(fast_res.get("summary") or "").strip()
                    else:
                        f_route = None
                elif pending_confirm and f_route == "confirm_cancel":
                    _set_status(
                        False,
                        "cancelled",
                        "已取消高危操作",
                        confirm_id="",
                        instruction="",
                        engine_id=str(engine.get("id") or ""),
                        engine_label=str(engine.get("label") or ""),
                    )
                    return

                if f_route == "interrupt_stop":
                    _set_status(
                        False,
                        "stopped",
                        f_summary or "已停止当前操作",
                        engine_id=str(engine.get("id") or ""),
                        engine_label=str(engine.get("label") or ""),
                    )
                    return
                if f_route == "confirm_required" and not confirmed:
                    _set_status(
                        False,
                        "confirm_required",
                        str(fast_res.get("confirm_reason") or f_summary or "检测到高危/不可逆操作，请确认后再执行")[:140],
                        confirm_id=str(run_token),
                        instruction=cmd,
                    )
                    return
                if f_route == "fast_actions" and fast_res.get("actions"):
                    _touch_synthetic()
                    ok_fast, desc_fast = self._execute_fast_actions(
                        sid,
                        list(fast_res.get("actions") or []),
                        windows=capturable_windows,
                        confirmed=confirmed,
                        still_owned=_still_owned,
                    )
                    if ok_fast:
                        _set_status(
                            False,
                            "done",
                            (f_summary or desc_fast)[:140],
                            engine_id=str(engine.get("id") or ""),
                            engine_label=str(engine.get("label") or ""),
                        )
                        self._auto_follow_frontmost_window(
                            sid,
                            helper,
                            prev_mode=mode,
                            prev_win_id=win_id,
                            before_pf=before_pf,
                        )
                        return

            if pending_confirm and not resolved_pending and not confirmed:
                risk_recheck = _is_high_risk_instruction(cmd)
                if risk_recheck:
                    _set_status(
                        False,
                        "confirm_required",
                        risk_recheck[:140],
                        confirm_id=str(run_token),
                        instruction=cmd,
                    )
                    return

            ctx_lines = [f"当前画面模式: {mode}" + (f" ({win_title})" if win_title else "")]
            if top_windows:
                ctx_lines.append("当前打开窗口: " + " | ".join(top_windows))
            confirm_rule = (
                "用户已在手机端明确二次确认本次操作：仅执行指令要求的目标动作，勿扩大范围。"
                if confirmed
                else (
                    "安全分级规则（confirmed=false）：\n"
                    "- 正常、可逆的桌面操作（打开/切换/置顶应用如飞书 `open -a \"Feishu\"` 或 `open -a \"Lark\"` 或 cua-driver `launch_app`/`bring_to_front`、切换标签页、打开网页、滚动、查看状态、只读查询）：**直接执行完成**，优先用最快的 `open -a` / `osascript` / `cua-driver`。\n"
                    "- 任何重操作、破坏性或不可逆操作（删除/移除/清空项目、文件夹、文件、仓库或数据库；格式化；`git reset --hard` / `--force`；转账付款；对外发送消息/邮件；修改密码或系统安全设置；关机重启）：**严禁执行任何命令或工具**，立即停止并仅回复一行：\n"
                    "  CONFIRM_REQUIRED: <一句简短中文说明即将执行的高危动作与影响>"
                )
            )
            pilot_prompt = (
                "你是 Veeco Live Stage Pilot，用户正在 iPhone 上实时看着这台 macOS 电脑屏幕并对你发语音/文字指令。\n"
                + "\n".join(ctx_lines) + "\n\n"
                + confirm_rule + "\n"
                + "- 严禁绕过验证码、滑块校验、Keychain 或系统权限弹窗；遇到这些直接提示用户在手机画面上手动完成。\n"
                + "- 完成后只用 1 句简短中文（<=60字）汇报实际结果。\n\n"
                + f"用户指令：{cmd}"
            )

            from . import agents, codex_client, cua
            raw_output = ""
            failover_from = ""
            for attempt in range(2):
                eng_id = str(engine.get("id") or "")
                eng_label = str(engine.get("label") or eng_id)
                prefix_status = f"{failover_from} 额度受限，已自动切至 {eng_label}" if failover_from else f"{eng_label} 正在处理：{cmd[:36]}"
                _set_status(True, "running", prefix_status, engine_id=eng_id, engine_label=eng_label)
                _touch_synthetic()
                raw_output = ""
                try:
                    if engine["kind"] == "codex" or (engine["kind"] == "cli" and eng_id == "codex"):
                        codex_bin = shutil.which("codex") or str(Path.home() / ".local/bin/codex")
                        src_home = (os.getenv("CODEX_HOME") or "").strip() or str(Path.home() / ".codex")
                        pers_base = Path(data_root) if data_root else Path(tempfile.gettempdir()) / f"veeco-pilot-{os.getuid()}"
                        work_dir = str(Path(data_root) / "pilot_scratch") if data_root else tempfile.gettempdir()
                        Path(work_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
                        env = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
                        cua_bin = cua.driver_bin() or ""
                        if cua_bin:
                            cua_dir = str(Path(cua_bin).parent)
                            cur_path = env.get("PATH", "")
                            if cua_dir not in cur_path.split(os.pathsep):
                                env["PATH"] = f"{cua_dir}{os.pathsep}{cur_path}" if cur_path else cua_dir
                        pers_home = codex_client.prepare_persistent_codex_home(
                            pers_base,
                            src_codex_home=src_home,
                            store_root=data_root or "",
                            line=line_id or "personal",
                            exec_mode="computer_use",
                            explicit_model="",
                            full_local=True,
                            include_mcp=bool(cua_bin),
                            cua_bin=cua_bin,
                            work_dir=work_dir,
                        )

                        def _on_cdx_live(cur_line: str, _lines: list[str]) -> None:
                            _touch_synthetic()
                            if cur_line:
                                _set_status(True, "running", f"{eng_label}：{cur_line[:44]}", engine_id=eng_id, engine_label=eng_label)

                        used_app_server = False
                        if codex_client.is_enabled() and codex_client.supports_app_server(codex_bin):
                            try:
                                c_res = codex_client.run_codex_app_server_turn(
                                    codex_bin=codex_bin,
                                    tid=f"pilot-{sid[:6]}-{run_token}-{attempt}",
                                    prompt=pilot_prompt,
                                    work_dir=work_dir,
                                    full_local=True,
                                    env={**env, "CODEX_HOME": pers_home},
                                    codex_home=pers_home,
                                    effort="low",
                                    prefer_quick=True,
                                    persist_thread=False,
                                    still_owned=_still_owned,
                                    idle_timeout=45,
                                    max_wall=75,
                                    on_live_update=_on_cdx_live,
                                )
                                if isinstance(c_res, dict) and c_res.get("error"):
                                    raise RuntimeError(str(c_res.get("error"))[:260])
                                raw_output = str((c_res or {}).get("text") or "").strip()
                                used_app_server = True
                            except codex_client.CodexAppServerUnavailableError:
                                used_app_server = False

                        if not used_app_server:
                            with tempfile.TemporaryDirectory(prefix="veeco-pilot-cdx-") as td:
                                out_fp = Path(td) / "out.txt"
                                res = subprocess.run(
                                    [
                                        codex_bin, "exec", "--ephemeral", "--skip-git-repo-check",
                                        "--dangerously-bypass-approvals-and-sandbox", "-o", str(out_fp), "-",
                                    ],
                                    input=pilot_prompt,
                                    capture_output=True,
                                    text=True,
                                    cwd=work_dir,
                                    env={**env, "CODEX_HOME": pers_home},
                                    timeout=75,
                                    check=False,
                                )
                                raw_output = out_fp.read_text("utf-8", "replace").strip() if out_fp.is_file() else (res.stdout or "").strip()
                                stderr_txt = (res.stderr or "").strip()
                                if res.returncode != 0 or (not raw_output and stderr_txt):
                                    raise RuntimeError((stderr_txt or res.stdout or f"codex exited {res.returncode}").strip()[:260])
                    elif engine["kind"] == "cli":
                        ws_dir = str(Path(data_root) / "pilot_scratch") if data_root else tempfile.gettempdir()
                        Path(ws_dir).mkdir(mode=0o700, parents=True, exist_ok=True)
                        job = {
                            "id": f"pilot-{sid[:6]}-{run_token}-{attempt}",
                            "line": line_id or "personal",
                            "runner": eng_id,
                            "title": f"Pilot：{cmd[:40]}",
                            "body": pilot_prompt,
                            "criteria": "完成用户语音/文字指定的桌面操作并汇报 1 句简短中文结果；高危不可逆操作返回 CONFIRM_REQUIRED",
                            "phase": "桌面操控",
                            "stage": 0,
                            "revision": 1,
                            "goal": "",
                            "previous": [],
                            "materials": [],
                            "notes": [],
                            "shared": [],
                            "artifacts": [],
                            "attachments": [],
                            "exec_mode": "computer_use",
                            "flow": "quick",
                            "_store_root": data_root,
                            "workspace_dir": ws_dir,
                        }
                        res = agents.run_agent(
                            job,
                            _still_owned,
                            on_live_lines=lambda lines: (
                                _touch_synthetic(),
                                _set_status(True, "running", f"{eng_label}：{lines[-1][:44]}", engine_id=eng_id, engine_label=eng_label) if lines else None,
                            ),
                        )
                        if isinstance(res, dict) and (res.get("error") or res.get("ok") is False):
                            raise RuntimeError(str(res.get("error") or res.get("summary") or "agent failed")[:260])
                        raw_output = str((res or {}).get("output") or (res or {}).get("summary") or "").strip()
                    else:
                        active_provider = engine.get("provider_cfg") or {}
                        job = {"id": f"pilot-{sid[:6]}", "line": line_id or "personal", "runner": f"model:{eng_id}"}
                        res = cua.run_provider_computer_use(
                            job,
                            pilot_prompt,
                            True,
                            _still_owned,
                            provider_cfg=active_provider,
                            on_progress=lambda txt: (_touch_synthetic(), _set_status(True, "running", txt, engine_id=eng_id, engine_label=eng_label)),
                            max_steps=6,
                            use_cua=bool(cua.driver_bin()),
                            store_root=Path(data_root) if data_root else None,
                        )
                        if isinstance(res, dict) and res.get("error"):
                            raise RuntimeError(str(res.get("error"))[:260])
                        raw_output = str((res or {}).get("result") or (res or {}).get("output") or (res or {}).get("summary") or "").strip()

                    is_q_out, is_b_out = _classify_pilot_quota_error(raw_output) if len(raw_output) < 260 else (False, False)
                    if is_q_out:
                        raise RuntimeError(raw_output[:260])
                    break
                except Exception as exc:
                    err_msg = str(exc or "").strip()[:260]
                    is_q, is_b = _classify_pilot_quota_error(err_msg)
                    if is_q:
                        _record_cooldown(eng_id, err_msg, is_b)
                        if not engine.get("pinned") and attempt == 0:
                            next_eng = next(
                                (
                                    c for c in (list_pilot_engines(data_root, line_id=line_id).get("items") or [])
                                    if _strip_engine_prefix(c.get("id") or "") != _strip_engine_prefix(eng_id)
                                    and not c.get("restricted")
                                ),
                                None,
                            )
                            if next_eng is not None:
                                failover_from = eng_label
                                engine = {**next_eng, "pinned": False}
                                _set_status(
                                    True,
                                    "running",
                                    f"{failover_from} 额度受限，已自动切至 {engine['label']} 执行…",
                                    engine_id=str(engine["id"]),
                                    engine_label=str(engine["label"]),
                                )
                                continue
                        _set_status(
                            False,
                            "error",
                            f"{eng_label} 额度受限或欠费，请点左侧引擎按钮切换其他引擎",
                            engine_id=eng_id,
                            engine_label=eng_label,
                        )
                        return
                    raise

            cleaned = raw_output.strip()
            if cleaned.startswith("```"):
                parts = cleaned.split("\n", 1)
                if len(parts) == 2:
                    cleaned = parts[1].rsplit("```", 1)[0].strip()

            if not confirmed and "CONFIRM_REQUIRED:" in cleaned:
                reason = cleaned.split("CONFIRM_REQUIRED:", 1)[1].strip().splitlines()[0].strip()
                reason = reason[:140] or "检测到高危/不可逆操作，请确认后再执行"
                _set_status(False, "confirm_required", reason, confirm_id=str(run_token))
                return

            final_text = cleaned.splitlines()[-1].strip()[:140] if cleaned else "指令已执行完成"
            if failover_from:
                final_text = f"{failover_from} 额度受限，已切 {engine['label']}：{final_text}"[:158]
            _set_status(False, "done", final_text, engine_id=str(engine.get("id") or ""), engine_label=str(engine.get("label") or ""))

            # Auto-follow newly opened/focused capturable window (skips Cua Driver & overlay daemons).
            self._auto_follow_frontmost_window(
                sid,
                helper,
                prev_mode=mode,
                prev_win_id=win_id,
                before_pf=before_pf,
            )
        except Exception as exc:
            _set_status(False, "error", f"Pilot 执行中断：{str(exc)[:100]}")

    def _release_modifiers_async(self, helper: str) -> None:
        if not helper or not Path(helper).is_file():
            return

        def _rel() -> None:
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

        threading.Thread(target=_rel, daemon=True).start()

    def run_pilot_command(
        self,
        session_id: str,
        instruction: str,
        *,
        confirmed: bool = False,
        barge_in: bool = False,
        engine: str = "",
        hid_idle_ms: int | None = None,
        secure_input: bool | None = None,
        async_execute: bool = False,
    ) -> dict[str, Any]:
        """Freefall-inspired voice/text Pilot over Live Stage with safety & HID-idle guards."""
        sid = str(session_id or "").strip()
        cmd = str(instruction or "").strip()
        if not cmd:
            raise Problem("请输入语音或文字控制指令")
        raw_eng = str(engine or "").strip()
        clean_eng = "" if raw_eng.lower() == "auto" else raw_eng
        with self._lock:
            now_ts = time.time()
            expired = self._pop_expired_locked(now_ts)
            sess = self._sessions.get(sid)
            helper = str(sess.get("_helper_bin") or "") if sess else ""
            data_root = str(sess.get("_data_root") or "") if sess else ""
            sess_line = str(sess.get("line_id") or "personal") if sess else "personal"
            last_syn = float(sess.get("_last_synthetic_ts") or 0.0) if sess else 0.0
            allow_ctrl = bool(self._policy.get("allow_control", True))
            local_yield_on = bool(self._policy.get("local_yield", False))
            prev_pilot_snap = dict(self._pilots.get(sid) or {})
            if sess is not None and raw_eng:
                sess["_pilot_engine"] = clean_eng
            eff_pref = clean_eng or (str(sess.get("_pilot_engine") or "") if sess else "")
        if expired:
            threading.Thread(target=self._cleanup_many, args=(expired,), daemon=True).start()
        if not sess:
            raise Problem("实时界面会话已结束或不存在", 404)
        if not allow_ctrl:
            return {"ok": False, "status": "paused_policy", "reason": "电脑端已暂停远程操控（仅观看模式）"}

        eff_idle = hid_idle_ms
        eff_secure = secure_input
        tap_active = False
        if (eff_idle is None or eff_secure is None) and helper and Path(helper).is_file():
            hid_state = self._query_session_hid_state(sid, helper)
            tap_active = bool(hid_state.get("tap_active"))
            if eff_idle is None:
                eff_idle = hid_state.get("physical_idle_ms") if tap_active else hid_state.get("hid_idle_ms")
            if eff_secure is None:
                eff_secure = hid_state.get("secure_input")
        if eff_secure:
            return {"ok": False, "status": "paused_secure_input", "reason": "当前聚焦密码/安全输入框，Pilot 已自动避让；请使用键盘抽屉里的安全输入"}
        if eff_idle is not None and int(eff_idle) < HID_IDLE_PAUSE_MS and (
            hid_idle_ms is not None
            or (local_yield_on and (tap_active or (time.time() - last_syn) > 2.8))
        ):
            return {"ok": False, "status": "paused_user_active", "reason": f"检测到本机键鼠刚有操作（{eff_idle}ms 前），Pilot 已礼让暂停"}

        risk_reason = _is_high_risk_instruction(cmd)
        if not confirmed and risk_reason:
            now_c = time.time()
            cid = str(int(now_c * 1000))
            with self._lock:
                self._pilots[sid] = {
                    "active": False,
                    "status": "confirm_required",
                    "summary": risk_reason[:140],
                    "instruction": cmd[:500],
                    "confirm_id": cid,
                    "updated": int(now_c),
                    "run_token": int(now_c * 1000),
                }
            return {
                "ok": False,
                "status": "confirm_required",
                "reason": risk_reason,
                "confirm_id": cid,
                "instruction": cmd[:500],
            }

        pending_confirm_cmd = ""
        if not confirmed and str(prev_pilot_snap.get("status") or "") == "confirm_required":
            pending_confirm_cmd = str(prev_pilot_snap.get("instruction") or "").strip()

        cache_key = f"{sid}:{hashlib.sha256(cmd.lower().encode('utf-8')).hexdigest()[:10]}"
        now_cache = time.time()
        run_token = int(now_cache * 1000)
        with self._lock:
            prev_pilot = self._pilots.get(sid)
            was_active = bool(prev_pilot and prev_pilot.get("active"))
            cached = self._spatial_cache.get(cache_key)
            cache_hit = bool(cached and (now_cache - float(cached.get("ts") or 0)) < SPATIAL_CACHE_TTL_SEC)
            self._pilots[sid] = {
                "active": True,
                "status": "running" if async_execute else "ready",
                "summary": f"已接收：{cmd[:48]}",
                "instruction": cmd[:500],
                "confirm_id": "",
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

        eff_barge_in = bool(barge_in or was_active)
        if was_active and helper:
            self._release_modifiers_async(helper)

        if async_execute:
            threading.Thread(
                target=self._run_pilot_worker,
                args=(sid, cmd, run_token, data_root),
                kwargs={"confirmed": confirmed, "barge_in": eff_barge_in, "pending_confirm": pending_confirm_cmd, "preferred_engine": eff_pref, "line_id": sess_line},
                name=f"veeco-pilot-{sid[:6]}",
                daemon=True,
            ).start()
        return {
            "ok": True,
            "session_id": sid,
            "status": "running" if async_execute else "queued",
            "cache_hit": cache_hit,
            "instruction": cmd[:500],
        }

    def stop_pilot(self, session_id: str) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        with self._lock:
            self._pilots.pop(sid, None)
            sess = self._sessions.get(sid)
            helper = str((sess or {}).get("_helper_bin") or "")
        if helper and Path(helper).is_file() and os.access(helper, os.X_OK):
            res = self._send_via_input_loop(sid, helper, {"kind": "release_modifiers"})
            if not (isinstance(res, dict) and res.get("ok")):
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
