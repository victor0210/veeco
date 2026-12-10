"""Stdlib HTTP client & background sync daemon for Veeco Federated Org Hub.

Design invariants:
- Zero third-party Python dependencies (uses stdlib `urllib.request`, `hmac`, `hashlib`).
- Completely idle (zero sockets, zero HTTP traffic) when `team_orgs` has no active orgs.
- All network calls run strictly OUTSIDE SQLite `BEGIN IMMEDIATE` transactions.
- Uses Transactional Outbox (`team_outbox`) + Store-and-Forward cursor (`last_mailbox_cursor`).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import threading
import time
from typing import Any
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from . import ceo_channels, relay_push, team
from .store import Problem, now, rows

_WAKE_EVENT = threading.Event()
_SYNC_STATUS_LOCK = threading.Lock()
_ORG_CONN_STATUS: dict[str, dict[str, Any]] = {}
_MANAGED_HUB_LOCK = threading.Lock()
_MANAGED_HUB_PROCS: dict[int, subprocess.Popen] = {}
_LAST_AUTO_ENSURE_AT = 0.0
_REPO_ROOT = Path(__file__).resolve().parent.parent


def _local_hub_port() -> int:
    raw = str(os.getenv("VEECO_ORG_HUB_PORT") or "8790").strip()
    try:
        p = int(raw)
        return p if 1024 <= p <= 65535 else 8790
    except ValueError:
        return 8790


def local_hub_default_url(port: int | None = None) -> str:
    env_url = str(os.getenv("VEECO_ORG_HUB_URL") or "").strip().rstrip("/")
    if env_url and port is None:
        return env_url
    return f"http://127.0.0.1:{int(port or _local_hub_port())}"


def _is_local_managed_url(hub_url: str, port: int | None = None) -> bool:
    clean = str(hub_url or "").strip().rstrip("/")
    if not clean or clean.lower() == "auto":
        return True
    p = int(port or _local_hub_port())
    return clean in (f"http://127.0.0.1:{p}", f"http://localhost:{p}")


def _find_node_bin() -> str:
    found = shutil.which("node")
    if found:
        return found
    for cand in ("/usr/local/bin/node", "/opt/homebrew/bin/node", str(Path.home() / ".volta" / "bin" / "node")):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


def _quick_hub_healthy(hub_url: str, timeout: float = 0.8) -> dict[str, Any] | None:
    try:
        status, data = hub_request(hub_url, "GET", "/health", timeout=timeout)
        if status == 200 and data.get("ok"):
            return data
    except Exception:
        return None
    return None


def stop_managed_org_hub(port: int | None = None) -> None:
    """Terminate managed local Org Hub child process(es) spawned by this Python process."""
    with _MANAGED_HUB_LOCK:
        targets = [port] if port is not None else list(_MANAGED_HUB_PROCS.keys())
        for p in targets:
            proc = _MANAGED_HUB_PROCS.pop(p, None)
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass


def _stop_lockfile_hub(data_dir: Path) -> None:
    lock_path = data_dir / ".org-hub.lock"
    if not lock_path.is_file():
        return
    try:
        info = json.loads(lock_path.read_text("utf-8"))
        pid = int(info.get("pid") or 0)
    except Exception:
        return
    if pid <= 1 or pid == os.getpid():
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def ensure_local_org_hub(
    store_root: Path | str,
    *,
    port: int | None = None,
    restart_if_managed: bool = False,
) -> str:
    """Ensure local built-in Org Hub is running and healthy without requiring manual CLI setup."""
    target_port = int(port or _local_hub_port())
    hub_url = f"http://127.0.0.1:{target_port}"
    data_dir = Path(store_root) / "org-hub"

    with _MANAGED_HUB_LOCK:
        if restart_if_managed:
            proc = _MANAGED_HUB_PROCS.pop(target_port, None)
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            else:
                _stop_lockfile_hub(data_dir)

        if _quick_hub_healthy(hub_url):
            return hub_url

        node_bin = _find_node_bin()
        if not node_bin:
            raise Problem("本机未检测到 Node.js 24+ 运行环境，无法自动启动团队协作服务", 503)
        script = _REPO_ROOT / "org-hub" / "server.mjs"
        if not script.is_file():
            raise Problem("未找到内置团队协作服务脚本，请确认 Veeco 安装完整", 503)

        data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        log_path = data_dir / "hub.log"

        env = dict(os.environ)
        creds = ceo_channels._read_app_creds(store_root)
        if creds:
            app_id_val = str(creds.get("app_id") or "").strip()
            app_secret_val = str(creds.get("app_secret") or "").strip()
            if app_id_val:
                env["VEECO_HUB_FEISHU_APP_ID"] = app_id_val
            if app_secret_val:
                env["VEECO_HUB_FEISHU_APP_SECRET"] = app_secret_val

        log_fh = open(log_path, "ab")
        try:
            proc = subprocess.Popen(
                [node_bin, str(script), "--host", "127.0.0.1", "--port", str(target_port), "--data", str(data_dir)],
                cwd=str(_REPO_ROOT),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=log_fh,
                start_new_session=True,
            )
        finally:
            log_fh.close()
        _MANAGED_HUB_PROCS[target_port] = proc

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if _quick_hub_healthy(hub_url, timeout=0.6):
                return hub_url
            if proc.poll() is not None:
                break
            time.sleep(0.15)

        detail = ""
        try:
            tail = log_path.read_text("utf-8", errors="replace").strip().splitlines()
            if tail:
                detail = tail[-1][:140]
        except OSError:
            pass
        raise Problem("团队协作服务启动未就绪" + (f"（{detail}）" if detail else "，请稍后重试"), 502)


def wake_team_sync() -> None:
    _WAKE_EVENT.set()


def get_connection_status() -> dict[str, dict[str, Any]]:
    with _SYNC_STATUS_LOCK:
        return {k: dict(v) for k, v in _ORG_CONN_STATUS.items()}


def _set_org_conn(org_id: str, connected: bool, detail: str = "") -> None:
    with _SYNC_STATUS_LOCK:
        _ORG_CONN_STATUS[str(org_id)] = {
            "connected": bool(connected),
            "detail": str(detail or "")[:200],
            "updated_at": now(),
        }


def normalize_hub_url(raw: str) -> str:
    val = str(raw or "").strip().rstrip("/")
    if not val:
        raise Problem("请填写 Org Hub 服务地址（如 http://127.0.0.1:8790）", 400)
    parsed = urlsplit(val)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise Problem("Org Hub 地址格式不正确，仅支持 http:// 或 https://", 400)
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")


def _sign_request(node_secret: str, method: str, pathname: str, ts: str, body_raw: str) -> str:
    body_hash = hashlib.sha256(body_raw.encode("utf-8")).hexdigest()
    canonical = f"{method.upper()}\n{pathname}\n{ts}\n{body_hash}"
    return hmac.new(node_secret.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256).hexdigest()


def hub_request(
    hub_url: str,
    method: str,
    path_with_query: str,
    *,
    body: dict[str, Any] | None = None,
    node_id: str = "",
    node_secret: str = "",
    timeout: float = 8.0,
) -> tuple[int, dict[str, Any]]:
    base = normalize_hub_url(hub_url)
    url = f"{base}{path_with_query}"
    body_raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")) if body is not None else ""
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if node_id and node_secret:
        ts = str(now())
        pathname = urlsplit(path_with_query).path
        headers["X-Veeco-Node-Id"] = node_id
        headers["X-Veeco-Ts"] = ts
        headers["X-Veeco-Sig"] = _sign_request(node_secret, method, pathname, ts, body_raw)
    req = urllib.request.Request(
        url,
        data=body_raw.encode("utf-8") if body is not None else None,
        headers=headers,
        method=method.upper(),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw) if raw.strip() else {}
            return int(resp.status), parsed if isinstance(parsed, dict) else {"data": parsed}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"error": raw[:240] or f"HTTP {exc.code}"}
        return int(exc.code), parsed if isinstance(parsed, dict) else {"error": str(parsed)}
    except Exception as exc:
        raise Problem("暂时无法连接到团队协作服务，请稍后重试", 502) from exc


def hub_health_check(hub_url: str) -> dict[str, Any]:
    status, data = hub_request(hub_url, "GET", "/health", timeout=4.0)
    if status != 200 or not data.get("ok"):
        raise Problem(str(data.get("error") or f"团队协作服务健康检查失败（HTTP {status}）"), 502)
    return data


def hub_create_org(
    store,
    *,
    hub_url: str = "",
    name: str,
    owner_handle: str = "",
    owner_display_name: str = "",
    owner_feishu_open_id: str = "",
    default_shared_line_name: str = "团队协作线",
) -> dict[str, Any]:
    raw_hub = str(hub_url or "").strip()
    if _is_local_managed_url(raw_hub):
        clean_hub = ensure_local_org_hub(store.root)
    else:
        clean_hub = normalize_hub_url(raw_hub)
    ident = team.ensure_team_node_identity(store.root)
    status, res = hub_request(
        clean_hub,
        "POST",
        "/_org/api/v1/orgs",
        body={
            "name": str(name or "").strip(),
            "owner_handle": str(owner_handle or "").strip(),
            "owner_display_name": str(owner_display_name or owner_handle or "").strip(),
            "owner_feishu_open_id": str(owner_feishu_open_id or "").strip(),
            "node_id": ident["node_id"],
            "hostname": socket.gethostname().removesuffix(".local"),
            "default_shared_line_name": str(default_shared_line_name or "团队协作线").strip(),
        },
    )
    if status not in (200, 201):
        raise Problem(str(res.get("error") or "创建团队失败"), status if 400 <= status < 500 else 502)

    org_obj = res["org"]
    team.save_org_node_secret(store.root, org_obj["id"], res["node"]["node_secret"])
    with store.tx() as db:
        saved = team.save_org_membership(
            db,
            hub_url=clean_hub,
            org=org_obj,
            member=res["member"],
            default_shared_line=res.get("default_shared_line"),
        )
    # Sync initial directory outside tx
    try:
        sync_org_once(store, org_obj["id"], force_directory=True)
    except Exception:
        pass
    wake_team_sync()
    return {"org": saved, "default_shared_line": res.get("default_shared_line")}


def hub_join_org(
    store,
    *,
    hub_url: str = "",
    invite_code: str,
    user_handle: str = "",
    display_name: str = "",
    feishu_open_id: str = "",
) -> dict[str, Any]:
    raw_hub = str(hub_url or "").strip()
    if _is_local_managed_url(raw_hub):
        clean_hub = ensure_local_org_hub(store.root)
    else:
        clean_hub = normalize_hub_url(raw_hub)
    ident = team.ensure_team_node_identity(store.root)
    status, res = hub_request(
        clean_hub,
        "POST",
        "/_org/api/v1/invites/accept",
        body={
            "invite_code": str(invite_code or "").strip(),
            "user_handle": str(user_handle or "").strip(),
            "display_name": str(display_name or user_handle or "").strip(),
            "node_id": ident["node_id"],
            "hostname": socket.gethostname().removesuffix(".local"),
            "feishu_open_id": str(feishu_open_id or "").strip(),
        },
    )
    if status not in (200, 201):
        raise Problem(str(res.get("error") or "加入团队失败"), status if 400 <= status < 500 else 502)

    org_obj = res["org"]
    team.save_org_node_secret(store.root, org_obj["id"], res["node"]["node_secret"])
    with store.tx() as db:
        saved = team.save_org_membership(db, hub_url=clean_hub, org=org_obj, member=res["member"])
    try:
        sync_org_once(store, org_obj["id"], force_directory=True)
    except Exception:
        pass
    wake_team_sync()
    return {"org": saved, "member": res.get("member")}


def connect_feishu_team(store, data: dict[str, Any] | None = None) -> dict[str, Any]:
    """One-click Feishu-first team connection & auto-managed local hub bootstrap."""
    payload = data if isinstance(data, dict) else {}
    device_code = str(payload.get("device_code") or "").strip()
    app_id = str(payload.get("app_id") or "").strip()
    app_secret = str(payload.get("app_secret") or "").strip()
    prefer_app = bool(payload.get("prefer_app"))
    restart_hub = False

    if device_code:
        ceo_channels.configure_feishu_auth(store.root, {"mode": "user_oauth_complete", "device_code": device_code})
    elif app_id and app_secret:
        ceo_channels.configure_feishu_auth(
            store.root,
            {"mode": "app_credentials", "app_id": app_id, "app_secret": app_secret, "verify": True},
        )
        restart_hub = True

    feishu_st = ceo_channels.feishu_auth_status(store.root)
    if not feishu_st.get("ready"):
        if feishu_st.get("cli_installed") and not prefer_app:
            oauth = ceo_channels.configure_feishu_auth(store.root, {"mode": "user_oauth_start"})
            return {
                "ok": True,
                "connected": False,
                "mode": "oauth_pending",
                "verification_url": oauth.get("verification_url", ""),
                "user_code": oauth.get("user_code", ""),
                "device_code": oauth.get("device_code", ""),
                "expires_in": int(oauth.get("expires_in") or 300),
                "feishu": oauth.get("status") or feishu_st,
            }
        return {
            "ok": True,
            "connected": False,
            "mode": "need_app_creds",
            "feishu": feishu_st,
        }

    # Feishu is authenticated — ensure managed local hub and auto-create/link team workspace
    custom_hub = str(payload.get("hub_url") or "").strip()
    if _is_local_managed_url(custom_hub):
        hub_url = ensure_local_org_hub(store.root, restart_if_managed=restart_hub)
    else:
        hub_url = normalize_hub_url(custom_hub)

    with store.read() as db:
        existing_orgs = rows(db, "SELECT * FROM team_orgs WHERE status='active' ORDER BY joined_at ASC")

    if existing_orgs:
        org_rec = existing_orgs[0]
        try:
            sync_org_once(store, org_rec["org_id"], force_directory=True)
        except Exception:
            pass
        return {
            "ok": True,
            "connected": True,
            "mode": "linked",
            "org": org_rec,
            "feishu": feishu_st,
        }

    user_label = str(feishu_st.get("user_label") or "").strip()
    host_label = socket.gethostname().removesuffix(".local").strip() or "我"
    display_name = str(payload.get("display_name") or "").strip() or user_label or host_label
    org_name = str(payload.get("org_name") or "").strip() or (f"{user_label}的飞书团队" if user_label else "我的飞书团队")
    shared_line_name = str(payload.get("default_shared_line_name") or "").strip() or "飞书协作线"

    created = hub_create_org(
        store,
        hub_url=hub_url,
        name=org_name,
        owner_display_name=display_name,
        owner_handle="",
        owner_feishu_open_id=str(feishu_st.get("user_open_id") or ""),
        default_shared_line_name=shared_line_name,
    )
    return {
        "ok": True,
        "connected": True,
        "mode": "created",
        "org": created.get("org"),
        "default_shared_line": created.get("default_shared_line"),
        "feishu": feishu_st,
    }


def _org_auth(store, org_id: str) -> tuple[dict[str, Any], str, str]:
    with store.read() as db:
        row = db.execute("SELECT * FROM team_orgs WHERE org_id=?", (org_id,)).fetchone()
    if not row:
        raise Problem("未找到对应组织配置", 404)
    node_id, node_secret = team.get_org_node_secret(store.root, org_id)
    if not node_id or not node_secret:
        raise Problem("本机缺少该组织的节点密钥，请重新加入组织", 403)
    return dict(row), node_id, node_secret


def hub_create_invite(store, org_id: str, body: dict[str, Any]) -> dict[str, Any]:
    org, node_id, node_secret = _org_auth(store, org_id)
    status, res = hub_request(
        org["hub_url"],
        "POST",
        f"/_org/api/v1/orgs/{org_id}/invites",
        body=body,
        node_id=node_id,
        node_secret=node_secret,
    )
    if status not in (200, 201):
        raise Problem(str(res.get("error") or "生成邀请码失败"), status if 400 <= status < 500 else 502)
    return res


def hub_upsert_capabilities(store, org_id: str, body: dict[str, Any]) -> dict[str, Any]:
    org, node_id, node_secret = _org_auth(store, org_id)
    status, res = hub_request(
        org["hub_url"],
        "PUT",
        f"/_org/api/v1/orgs/{org_id}/capabilities",
        body=body,
        node_id=node_id,
        node_secret=node_secret,
    )
    if status not in (200, 201):
        raise Problem(str(res.get("error") or "更新职能目录失败"), status if 400 <= status < 500 else 502)
    with store.tx() as db:
        team.sync_directory_cache(db, org_id, res)
    return res


def hub_create_shared_line(store, org_id: str, body: dict[str, Any]) -> dict[str, Any]:
    org, node_id, node_secret = _org_auth(store, org_id)
    status, res = hub_request(
        org["hub_url"],
        "POST",
        f"/_org/api/v1/orgs/{org_id}/shared-lines",
        body=body,
        node_id=node_id,
        node_secret=node_secret,
    )
    if status not in (200, 201):
        raise Problem(str(res.get("error") or "创建共享线失败"), status if 400 <= status < 500 else 502)
    sync_org_once(store, org_id, force_directory=True)
    return res


def hub_add_virtual_member(store, org_id: str, body: dict[str, Any]) -> dict[str, Any]:
    org, node_id, node_secret = _org_auth(store, org_id)
    status, res = hub_request(
        org["hub_url"],
        "POST",
        f"/_org/api/v1/orgs/{org_id}/members/virtual",
        body=body,
        node_id=node_id,
        node_secret=node_secret,
    )
    if status not in (200, 201):
        raise Problem(str(res.get("error") or "添加飞书轻节点成员失败"), status if 400 <= status < 500 else 502)
    sync_org_once(store, org_id, force_directory=True)
    return res


def _flush_outbox_for_org(store, org: dict[str, Any], node_id: str, node_secret: str) -> int:
    org_id = org["org_id"]
    stamp = now()
    with store.read() as db:
        pending = rows(
            db,
            """SELECT * FROM team_outbox
               WHERE org_id=? AND state IN ('pending', 'failed') AND next_retry_at<=?
               ORDER BY created_at ASC LIMIT 20""",
            (org_id, stamp),
        )
    flushed = 0
    for item in pending:
        payload = json.loads(item["payload_json"] or "{}")
        msg_type = item["msg_type"]
        inq_id = item["inquiry_id"]
        try:
            if msg_type == "a2a.inquiry.create":
                status, res = hub_request(
                    org["hub_url"],
                    "POST",
                    f"/_org/api/v1/orgs/{org_id}/inquiries",
                    body=payload,
                    node_id=node_id,
                    node_secret=node_secret,
                )
            elif msg_type in ("a2a.inquiry.answer", "a2a.inquiry.reject"):
                status, res = hub_request(
                    org["hub_url"],
                    "POST",
                    f"/_org/api/v1/orgs/{org_id}/inquiries/{inq_id}/respond",
                    body=payload,
                    node_id=node_id,
                    node_secret=node_secret,
                )
            elif msg_type == "a2a.inquiry.cancel":
                status, res = hub_request(
                    org["hub_url"],
                    "POST",
                    f"/_org/api/v1/orgs/{org_id}/inquiries/{inq_id}/cancel",
                    body=payload,
                    node_id=node_id,
                    node_secret=node_secret,
                )
            else:
                status, res = 200, {}
        except Problem as exc:
            # Transient network failure — schedule backoff retry
            tries = int(item["tries"] or 0) + 1
            delay = min(120, 2 ** min(tries, 6))
            with store.tx() as db:
                db.execute(
                    "UPDATE team_outbox SET state='failed', tries=?, next_retry_at=?, last_error=?, updated_at=? WHERE id=?",
                    (tries, now() + delay, str(exc)[:240], now(), item["id"]),
                )
            _set_org_conn(org_id, False, str(exc))
            break

        if status in (200, 201):
            flushed += 1
            with store.tx() as db:
                db.execute(
                    "UPDATE team_outbox SET state='sent', last_error='', updated_at=? WHERE id=?",
                    (now(), item["id"]),
                )
                if msg_type == "a2a.inquiry.create" and inq_id:
                    db.execute(
                        """UPDATE team_inquiries
                           SET status=CASE WHEN status='queued_outbox' THEN 'routed' ELSE status END,
                               peer_member_id=COALESCE(NULLIF(?,''), peer_member_id),
                               peer_display_name=COALESCE(NULLIF(?,''), peer_display_name),
                               updated_at=?
                           WHERE id=?""",
                        (
                            str(res.get("resolved_member_id") or ""),
                            str(res.get("resolved_member_name") or ""),
                            now(),
                            inq_id,
                        ),
                    )
        else:
            code = str(res.get("code") or "")
            err_msg = str(res.get("error") or f"HTTP {status}")
            permanent = status in (400, 403, 404, 409)
            with store.tx() as db:
                if permanent:
                    db.execute(
                        "UPDATE team_outbox SET state='dead', last_error=?, updated_at=? WHERE id=?",
                        (err_msg[:240], now(), item["id"]),
                    )
                    if msg_type == "a2a.inquiry.create" and inq_id:
                        team.apply_remote_reject(
                            db,
                            org_id,
                            {
                                "inquiry_id": inq_id,
                                "reject_code": code or "NO_ELIGIBLE_PEER",
                                "reason_text": err_msg,
                            },
                        )
                else:
                    tries = int(item["tries"] or 0) + 1
                    delay = min(120, 2 ** min(tries, 6))
                    db.execute(
                        "UPDATE team_outbox SET state='failed', tries=?, next_retry_at=?, last_error=?, updated_at=? WHERE id=?",
                        (tries, now() + delay, err_msg[:240], now(), item["id"]),
                    )
    return flushed


def sync_org_once(store, org_id: str, *, force_directory: bool = False) -> dict[str, Any]:
    """Perform one complete outbox-flush + mailbox-pull + directory-refresh cycle outside SQLite tx."""
    org, node_id, node_secret = _org_auth(store, org_id)
    if org.get("status") != "active":
        return {"skipped": True}

    flushed = _flush_outbox_for_org(store, org, node_id, node_secret)

    # Refresh directory
    since_ver = 0 if force_directory else int(org.get("directory_version") or 0)
    d_status, d_res = hub_request(
        org["hub_url"],
        "GET",
        f"/_org/api/v1/orgs/{org_id}/directory?since_version={since_ver}",
        node_id=node_id,
        node_secret=node_secret,
    )
    if d_status == 403 and d_res.get("code") in ("NODE_FORBIDDEN", "MEMBER_REVOKED"):
        with store.tx() as db:
            team.update_org_prefs(db, org_id, status="revoked")
        _set_org_conn(org_id, False, "成员权限已被回收")
        return {"revoked": True}
    if d_status == 200 and not d_res.get("unchanged"):
        with store.tx() as db:
            team.sync_directory_cache(db, org_id, d_res)

    # Pull Store-and-Forward mailbox events
    after_seq = int(org.get("last_mailbox_cursor") or 0)
    m_status, m_res = hub_request(
        org["hub_url"],
        "GET",
        f"/_org/api/v1/orgs/{org_id}/mailbox?after_seq={after_seq}&limit=50",
        node_id=node_id,
        node_secret=node_secret,
    )
    applied_count = 0
    woke_any = False
    new_blocking_inbound: list[dict[str, Any]] = []
    max_seq = after_seq
    if m_status == 200:
        events = m_res.get("events") or []
        if events:
            with store.tx() as db:
                for ev in events:
                    seq = int(ev.get("seq") or 0)
                    if seq > max_seq:
                        max_seq = seq
                    env = ev.get("envelope") or {}
                    etype = str(ev.get("event_type") or env.get("type") or "")
                    payload = env.get("payload") if isinstance(env.get("payload"), dict) else {}
                    if etype == "a2a.inquiry.deliver":
                        before = db.execute("SELECT 1 FROM team_inquiries WHERE id=?", (str(payload.get("inquiry_id") or ""),)).fetchone()
                        rec = team.receive_inbound_inquiry(db, org_id, env)
                        if rec:
                            applied_count += 1
                            if not before and rec.get("urgency") == "blocking":
                                new_blocking_inbound.append(rec)
                    elif etype == "a2a.inquiry.answer":
                        r = team.apply_remote_answer(db, org_id, payload)
                        if r.get("applied"):
                            applied_count += 1
                        if r.get("woke_task"):
                            woke_any = True
                    elif etype == "a2a.inquiry.reject":
                        r = team.apply_remote_reject(db, org_id, payload)
                        if r.get("applied"):
                            applied_count += 1
                    elif etype == "a2a.inquiry.cancel":
                        r = team.apply_remote_cancel(db, org_id, payload)
                        if r.get("applied"):
                            applied_count += 1
                if max_seq > after_seq:
                    db.execute(
                        "UPDATE team_orgs SET last_mailbox_cursor=?, updated_at=? WHERE org_id=?",
                        (max_seq, now(), org_id),
                    )
            if max_seq > after_seq:
                try:
                    hub_request(
                        org["hub_url"],
                        "POST",
                        f"/_org/api/v1/orgs/{org_id}/mailbox/ack",
                        body={"seq": max_seq},
                        node_id=node_id,
                        node_secret=node_secret,
                    )
                except Exception:
                    pass

    _set_org_conn(org_id, True, "已连接")

    # Compact desensitized mobile push for blocking inbound inquiries (outside SQLite tx)
    if new_blocking_inbound:
        try:
            with store.read() as db:
                push_cfg = relay_push.get_relay_config(db)
        except Exception:
            push_cfg = {}
        for rec in new_blocking_inbound:
            try:
                relay_push.dispatch_push_with_config(
                    push_cfg,
                    event_kind="peer_inquiry",
                    title=f"[{org.get('name') or '团队'}] {rec.get('peer_display_name') or '同事'}请求拍板",
                    task_id=str(rec.get("id") or ""),
                    line_id=str(rec.get("local_line_id") or ""),
                )
            except Exception:
                pass

    if woke_any:
        try:
            from .agents import wake_workers
            wake_workers()
        except Exception:
            pass

    return {"flushed": flushed, "applied": applied_count, "woke_any": woke_any, "last_seq": max_seq}


def team_sync_loop(store, stop: threading.Event) -> None:
    """Background sync daemon. Completely zero-overhead when no orgs are joined."""
    global _LAST_AUTO_ENSURE_AT
    poll_sec = max(1.0, min(30.0, float(os.getenv("VEECO_TEAM_POLL_SEC", "2.5") or 2.5)))
    while not stop.is_set():
        _WAKE_EVENT.clear()
        try:
            with store.read() as db:
                orgs = rows(db, "SELECT org_id, hub_url FROM team_orgs WHERE status='active'")
        except Exception:
            orgs = []
        if not orgs:
            _WAKE_EVENT.wait(timeout=15.0)
            continue
        for org in orgs:
            if stop.is_set():
                break
            try:
                sync_org_once(store, org["org_id"])
            except Exception as exc:
                if _is_local_managed_url(str(org.get("hub_url") or "")) and time.monotonic() - _LAST_AUTO_ENSURE_AT > 30.0:
                    _LAST_AUTO_ENSURE_AT = time.monotonic()
                    try:
                        ensure_local_org_hub(store.root)
                        sync_org_once(store, org["org_id"])
                        continue
                    except Exception:
                        pass
                _set_org_conn(org["org_id"], False, str(exc))
        _WAKE_EVENT.wait(timeout=poll_sec)
