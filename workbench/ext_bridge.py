"""Local Chrome Extension WebSocket Hub (BaoCode-style managed Tab Group engine)."""
from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import secrets
import threading
import time
import uuid

_LOCK = threading.RLock()
_PAIR_TOKENS: dict[str, dict] = {}
_TOKENS_FILE: Path | None = None
_TOKENS_LOADED = False
_CLIENTS: dict[str, dict] = {}
_PENDING: dict[str, dict] = {}
_RECENT_ACTIONS: deque[dict] = deque(maxlen=40)

ALLOWED_ACTIONS = {
    "list_state",
    "open_tab",
    "focus_tab",
    "navigate",
    "reload",
    "close_tab",
    "ungroup_tab",
    "read_dom",
    "click_selector",
    "fill_selector",
    "wait_for_selector",
    "scroll_page",
    "press_key",
    "capture_tab",
}


def configure_store_root(store_root: Path | str | None) -> None:
    """Bind persistent `0o600` extension pair-token store so restarts keep WS auth alive."""
    global _TOKENS_FILE, _TOKENS_LOADED
    if not store_root:
        return
    target = Path(store_root) / "ext_pair_tokens.json"
    with _LOCK:
        if _TOKENS_FILE == target and _TOKENS_LOADED and _PAIR_TOKENS:
            return
        _TOKENS_FILE = target
        _TOKENS_LOADED = True
        if target.is_file():
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(k, str) and isinstance(v, dict):
                            _PAIR_TOKENS[k] = v
            except (OSError, ValueError, TypeError):
                pass


def _persist_tokens_locked() -> None:
    if _TOKENS_FILE is None:
        return
    try:
        _TOKENS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _TOKENS_FILE.parent / f".ext_pair_tokens.{os.getpid()}.tmp"
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(_PAIR_TOKENS, fp, ensure_ascii=False)
        os.replace(str(tmp), str(_TOKENS_FILE))
    except OSError:
        pass


def extension_dir() -> str:
    return str((Path(__file__).resolve().parent.parent / "extensions" / "veeco-tab-bridge").resolve())


def issue_pair_token(client_id: str = "", browser: str = "Chrome") -> dict:
    tok = secrets.token_urlsafe(24)
    cid = str(client_id or "").strip()[:64] or f"ext_{secrets.token_hex(4)}"
    rec = {
        "token": tok,
        "client_id": cid,
        "browser": str(browser or "Chrome")[:32],
        "issued_at": int(time.time()),
    }
    with _LOCK:
        # Keep token map bounded
        if len(_PAIR_TOKENS) > 32:
            oldest = sorted(_PAIR_TOKENS.items(), key=lambda kv: kv[1].get("issued_at", 0))[:16]
            for k, _ in oldest:
                _PAIR_TOKENS.pop(k, None)
        _PAIR_TOKENS[tok] = rec
        _persist_tokens_locked()
    return rec


def verify_pair_token(token: str) -> dict | None:
    tok = str(token or "").strip()
    if not tok:
        return None
    with _LOCK:
        rec = _PAIR_TOKENS.get(tok)
        return dict(rec) if rec else None


def register_client(client_id: str, ws, *, browser: str = "Chrome") -> str:
    cid = str(client_id or "").strip()[:64] or f"ext_{secrets.token_hex(4)}"
    now_i = int(time.time())
    with _LOCK:
        old = _CLIENTS.get(cid)
        if old and old.get("ws") is not None and old.get("ws") is not ws:
            try:
                old["ws"].send_close()
            except Exception:
                pass
        _CLIENTS[cid] = {
            "client_id": cid,
            "browser": str(browser or "Chrome")[:32],
            "ws": ws,
            "connected_at": now_i,
            "last_seen": now_i,
            "groups": [],
            "tabs": [],
        }
    return cid


def unregister_client(client_id: str, ws=None) -> None:
    cid = str(client_id or "").strip()
    with _LOCK:
        cur = _CLIENTS.get(cid)
        if not cur:
            return
        if ws is not None and cur.get("ws") is not ws:
            return
        _CLIENTS.pop(cid, None)
        for req_id, pend in list(_PENDING.items()):
            if pend.get("client_id") == cid:
                pend["error"] = "本机 Chrome 扩展已断开连接"
                pend["event"].set()


def update_client_state(client_id: str, state: dict) -> None:
    cid = str(client_id or "").strip()
    if not isinstance(state, dict):
        return
    with _LOCK:
        cur = _CLIENTS.get(cid)
        if not cur:
            return
        cur["last_seen"] = int(time.time())
        if state.get("browser"):
            cur["browser"] = str(state["browser"])[:32]
        if isinstance(state.get("groups"), list):
            cur["groups"] = [g for g in state["groups"] if isinstance(g, dict)]
        if isinstance(state.get("tabs"), list):
            cur["tabs"] = [t for t in state["tabs"] if isinstance(t, dict)]


def handle_client_message(client_id: str, raw_text: str) -> dict | None:
    """Process one incoming JSON message from an extension WebSocket client."""
    try:
        msg = json.loads(raw_text)
    except (ValueError, TypeError):
        return None
    if not isinstance(msg, dict):
        return None
    mtype = str(msg.get("type") or "").strip().lower()
    with _LOCK:
        cur = _CLIENTS.get(client_id)
        if cur:
            cur["last_seen"] = int(time.time())
    if mtype in ("hello", "state"):
        st = msg.get("state")
        if isinstance(st, dict):
            update_client_state(client_id, st)
        return {"type": "ack"}
    if mtype == "ping":
        return {"type": "pong", "t": msg.get("t")}
    if mtype == "rpc_result":
        req_id = str(msg.get("req_id") or "")
        res = msg.get("result")
        if isinstance(res, dict) and isinstance(res.get("state"), dict):
            update_client_state(client_id, res["state"])
        with _LOCK:
            pend = _PENDING.get(req_id)
            if pend is not None:
                pend["ok"] = bool(msg.get("ok"))
                pend["result"] = res if isinstance(res, dict) else {}
                pend["error"] = str(msg.get("error") or "")
                pend["event"].set()
        return None
    return None


def _pick_client_locked(client_id: str = "") -> dict | None:
    if client_id and client_id in _CLIENTS:
        return _CLIENTS[client_id]
    if not _CLIENTS:
        return None
    # Prefer most recently active client with tabs, or most recently connected
    ordered = sorted(
        _CLIENTS.values(),
        key=lambda c: (len(c.get("tabs") or []) > 0, c.get("last_seen", 0)),
        reverse=True,
    )
    return ordered[0] if ordered else None


def call_rpc(
    action: str,
    params: dict | None = None,
    *,
    client_id: str = "",
    timeout: float = 8.0,
) -> dict:
    act = str(action or "").strip().lower()
    if act not in ALLOWED_ACTIONS:
        raise ValueError(f"不支持的扩展操作: {act}")
    req_id = uuid.uuid4().hex[:12]
    ev = threading.Event()
    with _LOCK:
        client = _pick_client_locked(client_id)
        if client is None or client.get("ws") is None:
            raise RuntimeError("本机 Chrome 扩展未连接（请先在 chrome://extensions 加载 extensions/veeco-tab-bridge）")
        cid = client["client_id"]
        ws = client["ws"]
        pend = {"event": ev, "client_id": cid, "ok": False, "result": {}, "error": ""}
        _PENDING[req_id] = pend

    payload = json.dumps({"type": "rpc", "req_id": req_id, "action": act, "params": params or {}}, ensure_ascii=False)
    try:
        ws.send_text(payload)
    except Exception as exc:
        with _LOCK:
            _PENDING.pop(req_id, None)
        unregister_client(cid, ws)
        raise RuntimeError(f"向 Chrome 扩展发送指令失败: {exc}") from exc

    done = ev.wait(max(1.0, float(timeout or 8.0)))
    with _LOCK:
        pend_done = _PENDING.pop(req_id, pend)
    if not done:
        raise TimeoutError(f"Chrome 扩展执行 {act} 超时")
    if not pend_done.get("ok"):
        raise RuntimeError(pend_done.get("error") or f"Chrome 扩展执行 {act} 失败")

    result = pend_done.get("result") or {}
    with _LOCK:
        _RECENT_ACTIONS.appendleft({
            "at": int(time.time()),
            "action": act,
            "client_id": cid,
            "summary": str((params or {}).get("url") or (params or {}).get("group_name") or (params or {}).get("tab_id") or act)[:120],
        })
    return result


def status_snapshot() -> dict:
    """Fast thread-safe summary of connected local Chrome extensions and managed Tab Groups."""
    with _LOCK:
        clients_out = []
        groups_all = []
        tabs_all = []
        for cid, c in _CLIENTS.items():
            clients_out.append({
                "client_id": cid,
                "browser": c.get("browser") or "Chrome",
                "connected_at": int(c.get("connected_at") or 0),
                "last_seen": int(c.get("last_seen") or 0),
                "group_count": len(c.get("groups") or []),
                "tab_count": len(c.get("tabs") or []),
            })
            for g in (c.get("groups") or []):
                groups_all.append({**g, "client_id": cid})
            for tb in (c.get("tabs") or []):
                tabs_all.append({**tb, "client_id": cid})
        return {
            "connected": bool(clients_out),
            "client_count": len(clients_out),
            "clients": clients_out,
            "groups": groups_all,
            "tabs": tabs_all,
            "recent_actions": list(_RECENT_ACTIONS)[:15],
            "extension_dir": extension_dir(),
        }


def reset_for_tests() -> None:
    global _TOKENS_FILE, _TOKENS_LOADED
    with _LOCK:
        _PAIR_TOKENS.clear()
        _TOKENS_FILE = None
        _TOKENS_LOADED = False
        _CLIENTS.clear()
        _PENDING.clear()
        _RECENT_ACTIONS.clear()
