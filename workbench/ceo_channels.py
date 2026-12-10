"""Per-user isolated Feishu auth and Agentic CEO channel / goal / task planning."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

from . import knowledge, providers
from .store import Problem, create_candidate, digest, field, now, one, rows, uid

ALLOWED_SOURCE_KINDS = ("webhook", "wechat", "email", "feishu", "dingtalk", "okr", "lark-poll", "imap")
_FEISHU_CHAT_RE = re.compile(r"\b(oc_[A-Za-z0-9_-]{4,80})\b")
_HTTPS_URL_RE = re.compile(r"https://[^\s<>'\"`，。；！？）】]+", re.I)
_LOCAL_DOC_RE = re.compile(r"\b([A-Za-z0-9_\u4e00-\u9fff.-]+\.(?:md|txt))\b", re.I)
_DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
_APP_ID_RE = re.compile(r"^cli_[A-Za-z0-9_-]{6,60}$")


def _creds_path(store_root: Path | str) -> Path:
    return Path(store_root) / "feishu_credentials.json"


def _find_lark_cli() -> str:
    found = shutil.which("lark-cli")
    if found:
        return found
    for candidate in (
        Path.home() / ".npm-global" / "bin" / "lark-cli",
        Path("/opt/homebrew/bin/lark-cli"),
        Path("/usr/local/bin/lark-cli"),
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return ""


def _mask_id(val: str) -> str:
    raw = str(val or "").strip()
    if len(raw) <= 8:
        return "***" if raw else ""
    return raw[:6] + "***" + raw[-3:]


def _read_app_creds(store_root: Path | str) -> dict | None:
    p = _creds_path(store_root)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text("utf-8"))
        if isinstance(data, dict) and data.get("app_id") and data.get("app_secret"):
            return data
    except (OSError, ValueError):
        pass
    return None


def _write_app_creds(store_root: Path | str, app_id: str, app_secret: str, verified: bool) -> None:
    p = _creds_path(store_root)
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    payload = json.dumps(
        {"app_id": app_id, "app_secret": app_secret, "verified": bool(verified), "updated_at": now()},
        ensure_ascii=False,
    ).encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def _verify_feishu_app_credentials(app_id: str, app_secret: str) -> tuple[bool, str]:
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": app_id, "app_secret": app_secret}).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return False, "连接飞书开放平台失败：" + str(exc)
    if body.get("code") == 0 and body.get("tenant_access_token"):
        return True, "飞书自建应用凭证校验通过"
    return False, str(body.get("msg") or "飞书应用凭证校验失败")


_SCOPE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{3,90}$")
_PROXY_CAPABILITY_SPECS = (
    (
        "read_chats",
        ("im:chat:read",),
        "im:chat:read",
        "读取会话列表",
        "自动发现你的私聊与群聊范围",
    ),
    (
        "read_messages",
        ("im:message.p2p_msg:get_as_user", "im:message.group_msg:get_as_user", "im:message:readonly"),
        "im:message.p2p_msg:get_as_user im:message.group_msg:get_as_user",
        "读取消息内容",
        "拉取增量消息并提炼重点事项",
    ),
    (
        "send_reply",
        ("im:message.send_as_user",),
        "im:message.send_as_user",
        "以本人身份发送回复",
        "授权后可在 Veeco 中 1 键回复飞书消息",
    ),
    (
        "contacts",
        ("contact:user:search", "contact:user.basic_profile:readonly"),
        "contact:user:search",
        "检索通讯录",
        "从飞书通讯录一键拉入协作同事",
    ),
    (
        "docs_write",
        ("docx:document:create", "wiki:node:create", "space:folder:create"),
        "docx:document:create wiki:node:create space:folder:create",
        "读写专属知识库",
        "在专属目录内写入或追加飞书云文档",
    ),
)


def _lark_cli_env() -> dict[str, str]:
    env = dict(os.environ)
    env["LARKSUITE_CLI_NO_UPDATE_NOTIFIER"] = "1"
    env["LARKSUITE_CLI_NO_SKILLS_NOTIFIER"] = "1"
    return env


def _parse_lark_cli_json(raw: str) -> dict:
    txt = str(raw or "").strip()
    if not txt:
        return {}
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else {}
    except ValueError:
        idx = txt.find("{")
        if idx >= 0:
            try:
                obj = json.loads(txt[idx:])
                return obj if isinstance(obj, dict) else {}
            except ValueError:
                pass
    return {}


def _format_lark_auth_error_info(stdout: str, stderr: str, fallback: str) -> tuple[str, dict]:
    parsed = _parse_lark_cli_json(stderr) or _parse_lark_cli_json(stdout)
    err = parsed.get("error")
    extra: dict = {}
    if isinstance(err, dict):
        msg = str(err.get("message") or err.get("msg") or "").strip()
        subtype = str(err.get("subtype") or "").strip().lower()
        console_url = str(err.get("console_url") or err.get("consoleUrl") or "").strip()
        if console_url:
            extra["console_url"] = console_url
        ms = err.get("missing_scopes") or err.get("missingScopes")
        if isinstance(ms, list):
            extra["missing_scopes"] = [str(x).strip() for x in ms if str(x).strip()]
        if subtype == "authorization_pending" or "pending" in msg.lower():
            extra["error_code"] = "authorization_pending"
            return "尚未检测到飞书页面的确认授权，请先在打开的飞书页面点击「同意授权」后再试", extra
        if subtype == "expired_token" or "expired" in msg.lower():
            extra["error_code"] = "expired_token"
            return "本次授权码已过期，请重新点击发起授权", extra
        if console_url or "not enabled" in msg.lower() or "未开通" in msg or "app scope" in msg.lower():
            extra["error_code"] = "app_scope_unenabled"
            return "该飞书应用尚未在开放平台开通发送权限，请先在飞书开发者后台开通后再授权", extra
        if msg:
            extra["error_code"] = subtype or "auth_error"
            return msg[:180], extra
    elif isinstance(err, str) and err.strip():
        return err.strip()[:180], {"error_code": "auth_error"}
    raw = (stderr or stdout or "").strip()
    if raw and not raw.startswith("{"):
        return raw[:160], {"error_code": "auth_error"}
    return fallback, {"error_code": "auth_error"}


def _format_lark_auth_error(stdout: str, stderr: str, fallback: str) -> str:
    msg, _ = _format_lark_auth_error_info(stdout, stderr, fallback)
    return msg


def _compute_feishu_capabilities(scopes: list[str], *, user_logged_in: bool, bot_ready: bool) -> dict:
    scope_set = set(scopes)
    caps: dict[str, bool] = {"bot_ready": bool(bot_ready)}
    missing_scopes: list[str] = []
    missing_hints: list[dict[str, str]] = []
    for key, any_of, grant_spec, label, desc in _PROXY_CAPABILITY_SPECS:
        ok = bool(user_logged_in and any(s in scope_set for s in any_of))
        caps[key] = ok
        if user_logged_in and not ok:
            for s in grant_spec.split():
                if s not in missing_scopes:
                    missing_scopes.append(s)
            missing_hints.append({"key": key, "scope": grant_spec, "label": label, "desc": desc})
    return {
        "capabilities": caps,
        "missing_scopes": missing_scopes,
        "missing_capability_hints": missing_hints,
        "granted_scope_count": len(scope_set) if user_logged_in else 0,
    }


def _probe_lark_cli(cli_path: str, verify_network: bool = False) -> dict:
    empty_caps = _compute_feishu_capabilities([], user_logged_in=False, bot_ready=False)
    if not cli_path or os.getenv("APLIOT_DISABLE_LARK_PROBE") == "1":
        return {"user_logged_in": False, "user_label": "", "user_open_id": "", "detail": "", **empty_caps}
    args = [cli_path, "auth", "status", "--json"]
    if verify_network:
        args.append("--verify")
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=8 if verify_network else 4, env=_lark_cli_env())
    except (OSError, subprocess.TimeoutExpired):
        return {"user_logged_in": False, "user_label": "", "user_open_id": "", "detail": "lark-cli 状态检测超时", **empty_caps}
    raw = (proc.stdout or "").strip()
    if proc.returncode != 0 or not raw:
        return {"user_logged_in": False, "user_label": "", "user_open_id": "", "detail": "", **empty_caps}
    data = _parse_lark_cli_json(raw)
    if not data:
        return {"user_logged_in": False, "user_label": "", "user_open_id": "", "detail": "", **empty_caps}
    root = data.get("data", data) if isinstance(data, dict) else {}
    if not isinstance(root, dict):
        return {"user_logged_in": False, "user_label": "", "user_open_id": "", "detail": "", **empty_caps}

    identities = root.get("identities")
    if isinstance(identities, dict) and isinstance(identities.get("user"), dict):
        u = identities["user"]
        bot = identities.get("bot") if isinstance(identities.get("bot"), dict) else {}
        bot_ready = bool(bot.get("available") is True or str(bot.get("status") or "").lower() == "ready")
        u_status = str(u.get("status") or "").strip().lower()
        u_tok = str(u.get("tokenStatus") or u.get("token_status") or "").strip().lower()
        u_avail = u.get("available")
        u_verified = u.get("verified")
        logged = bool(u_status in ("ready", "authenticated", "authorized", "valid", "active") or u_avail is True)
        if u_status in ("logged_out", "unauthenticated", "none", "expired", "missing", "not_logged_in", "unavailable", "invalid", "error") or u_avail is False:
            logged = False
        if u_tok in ("expired", "invalid", "missing", "none", "revoked", "logged_out"):
            logged = False
        if verify_network and (u_verified is False or root.get("verified") is False):
            logged = False
        open_id = str(u.get("openId") or u.get("open_id") or "").strip()
        label = str(
            u.get("userName")
            or u.get("user_name")
            or u.get("name")
            or _mask_id(open_id)
        )
        raw_scope = u.get("scope") or u.get("scopes") or ""
        if isinstance(raw_scope, list):
            scopes = [str(s).strip() for s in raw_scope if str(s).strip()]
        else:
            scopes = [s.strip() for s in re.split(r"[\s,]+", str(raw_scope)) if s.strip()]
        cap_info = _compute_feishu_capabilities(scopes, user_logged_in=logged, bot_ready=bot_ready)
        return {
            "user_logged_in": logged,
            "user_label": label[:40],
            "user_open_id": open_id[:100] if logged else "",
            "detail": "",
            **cap_info,
        }

    logged = bool(
        root.get("logged_in")
        or root.get("authenticated")
        or root.get("authorized")
        or root.get("has_user_token")
        or root.get("user")
        or root.get("open_id")
        or root.get("openId")
    )
    if str(root.get("status") or "").lower() in ("logged_out", "unauthenticated", "none", "expired"):
        logged = False
    label = ""
    open_id = ""
    if isinstance(root.get("user"), dict):
        open_id = str(root["user"].get("openId") or root["user"].get("open_id") or "").strip()
        label = str(
            root["user"].get("userName")
            or root["user"].get("name")
            or _mask_id(open_id)
        )
    elif root.get("userName") or root.get("name"):
        open_id = str(root.get("openId") or root.get("open_id") or "").strip()
        label = str(root.get("userName") or root.get("name"))
    elif root.get("openId") or root.get("open_id"):
        open_id = str(root.get("openId") or root.get("open_id") or "").strip()
        label = _mask_id(open_id)
    raw_scope = root.get("scope") or root.get("scopes") or ""
    scopes = [s.strip() for s in re.split(r"[\s,]+", str(raw_scope)) if s.strip()] if isinstance(raw_scope, str) else []
    cap_info = _compute_feishu_capabilities(scopes, user_logged_in=logged, bot_ready=False)
    return {
        "user_logged_in": logged,
        "user_label": label[:40],
        "user_open_id": open_id[:100] if logged else "",
        "detail": "",
        **cap_info,
    }


def feishu_auth_status(store_root: Path | str, *, verify_network: bool = False) -> dict:
    cli_path = _find_lark_cli()
    cli_info = _probe_lark_cli(cli_path, verify_network=verify_network)
    creds = _read_app_creds(store_root)
    app_ok = bool(creds)
    user_ok = bool(cli_info["user_logged_in"])
    active = "user_oauth" if user_ok else ("app_credentials" if app_ok else "none")
    return {
        "cli_installed": bool(cli_path),
        "user_logged_in": user_ok,
        "user_label": cli_info["user_label"],
        "user_open_id": cli_info.get("user_open_id", ""),
        "app_configured": app_ok,
        "app_id_masked": _mask_id(creds["app_id"]) if creds else "",
        "app_verified": bool(creds and creds.get("verified")),
        "updated_at": int(creds.get("updated_at") or 0) if creds else 0,
        "ready": bool(user_ok or app_ok),
        "active_mode": active,
        "detail": cli_info["detail"],
        "capabilities": cli_info.get("capabilities") or {},
        "missing_scopes": cli_info.get("missing_scopes") or [],
        "missing_capability_hints": cli_info.get("missing_capability_hints") or [],
        "granted_scope_count": int(cli_info.get("granted_scope_count") or 0),
    }


def _start_lark_device_login(cli_path: str, args: list[str]) -> dict:
    try:
        proc = subprocess.run([cli_path, "auth", "login", *args, "--no-wait", "--json"], capture_output=True, text=True, timeout=15, env=_lark_cli_env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Problem("发起飞书个人授权失败：" + str(exc))
    if proc.returncode != 0:
        err, extra = _format_lark_auth_error_info(proc.stdout, proc.stderr, "飞书个人授权初始化失败")
        raise Problem(err, extra=extra)
    res = _parse_lark_cli_json(proc.stdout)
    if not res:
        raise Problem("未能解析 lark-cli 授权返回结果")
    body = res.get("data", res) if isinstance(res, dict) else {}
    url = str(
        body.get("verification_uri_complete")
        or body.get("verificationUriComplete")
        or body.get("verification_url")
        or body.get("verificationUrl")
        or body.get("url")
        or ""
    ).strip()
    dev_code = str(body.get("device_code") or body.get("deviceCode") or "").strip()
    user_code = str(body.get("user_code") or body.get("userCode") or "").strip()
    if not url or not dev_code:
        raise Problem("飞书未返回授权链接或 device_code")
    return {
        "verification_url": url,
        "user_code": user_code,
        "device_code": dev_code,
        "expires_in": int(body.get("expires_in") or body.get("expiresIn") or 300),
    }


def configure_feishu_auth(store_root: Path | str, data: dict) -> dict:
    mode = str((data or {}).get("mode") or "").strip().lower()
    cli_path = _find_lark_cli()
    if mode == "user_oauth_start":
        if not cli_path:
            raise Problem("本机未检测到 lark-cli，请先安装或改用「自建应用凭证」")
        try:
            flow = _start_lark_device_login(
                cli_path,
                ["--recommend", "--domain", "im,docs,wiki", "--scope", "im:message.send_as_user"],
            )
        except Problem:
            flow = _start_lark_device_login(cli_path, ["--recommend", "--domain", "im,docs,wiki"])
        return {
            "ok": True,
            "mode": "user_oauth_start",
            **flow,
            "status": feishu_auth_status(store_root),
        }

    if mode == "grant_scopes":
        if not cli_path:
            raise Problem("本机未检测到 lark-cli，请先安装 lark-cli 后再授权")
        raw_scopes = (data or {}).get("scopes")
        scopes: list[str] = []
        if isinstance(raw_scopes, list):
            for s in raw_scopes:
                for tok in re.split(r"[\s,]+", str(s or "").strip()):
                    if tok and tok not in scopes:
                        scopes.append(tok)
        elif isinstance(raw_scopes, str) and raw_scopes.strip():
            for tok in re.split(r"[\s,]+", raw_scopes.strip()):
                if tok and tok not in scopes:
                    scopes.append(tok)
        if not scopes:
            cur = feishu_auth_status(store_root)
            scopes = list(cur.get("missing_scopes") or []) or ["im:message.send_as_user"]
        scopes = [s for s in scopes if _SCOPE_TOKEN_RE.fullmatch(s)][:20]
        if not scopes:
            raise Problem("未提供有效的飞书权限范围（scope）")
        flow = _start_lark_device_login(cli_path, ["--scope", " ".join(scopes)])
        return {
            "ok": True,
            "mode": "grant_scopes",
            "scopes": scopes,
            **flow,
            "status": feishu_auth_status(store_root),
        }

    if mode == "user_oauth_complete":
        if not cli_path:
            raise Problem("本机未检测到 lark-cli")
        dev_code = field(data, "device_code", 256)
        quick = bool((data or {}).get("quick"))
        try:
            proc = subprocess.run(
                [cli_path, "auth", "login", "--device-code", dev_code, "--json"],
                capture_output=True,
                text=True,
                timeout=6 if quick else 25,
                env=_lark_cli_env(),
            )
        except subprocess.TimeoutExpired:
            if quick:
                return {"ok": False, "pending": True, "mode": "user_oauth_complete"}
            raise Problem("尚未检测到飞书页面的确认授权，请先在飞书页面点击「同意授权」后再试")
        except OSError as exc:
            raise Problem("确认飞书授权失败：" + str(exc))
        if proc.returncode != 0:
            err, extra = _format_lark_auth_error_info(proc.stdout, proc.stderr, "尚未完成扫码确认或授权已过期")
            if quick and extra.get("error_code") == "authorization_pending":
                return {"ok": False, "pending": True, "mode": "user_oauth_complete"}
            raise Problem(err, extra=extra)
        return {
            "ok": True,
            "mode": "user_oauth_complete",
            "message": "飞书权限授权已完成并立即生效",
            "status": feishu_auth_status(store_root, verify_network=False),
        }

    if mode == "app_credentials":
        app_id = field(data, "app_id", 80)
        app_secret = field(data, "app_secret", 160)
        if not _APP_ID_RE.fullmatch(app_id):
            raise Problem("App ID 格式无效（应以 cli_ 开头）")
        if len(app_secret) < 8:
            raise Problem("App Secret 长度无效")
        verified = False
        msg = "已在本机加密保存独立飞书应用凭证"
        if bool(data.get("verify")):
            verified, msg = _verify_feishu_app_credentials(app_id, app_secret)
            if not verified:
                raise Problem(msg)
        _write_app_creds(store_root, app_id, app_secret, verified=verified)
        return {"ok": True, "mode": "app_credentials", "verified": verified, "message": msg, "status": feishu_auth_status(store_root)}

    if mode == "clear_app":
        p = _creds_path(store_root)
        if p.exists():
            p.unlink()
        return {"ok": True, "mode": "clear_app", "message": "已清除本机保存的飞书应用凭证", "status": feishu_auth_status(store_root)}

    if mode == "test":
        st = feishu_auth_status(store_root, verify_network=True)
        if st["user_logged_in"]:
            return {"ok": True, "message": f"飞书个人账号已连通（{st['user_label'] or '当前账号'}）", "status": st}
        creds = _read_app_creds(store_root)
        if creds:
            ok, msg = _verify_feishu_app_credentials(creds["app_id"], creds["app_secret"])
            if ok:
                _write_app_creds(store_root, creds["app_id"], creds["app_secret"], verified=True)
            return {"ok": ok, "message": msg, "status": feishu_auth_status(store_root)}
        return {"ok": False, "message": "尚未配置本人飞书授权或应用凭证", "status": st}

    raise Problem("未知飞书认证模式")


def search_feishu_contacts(
    store_root: Path | str,
    *,
    query: str = "",
    limit: int = 20,
    exclude_open_id: str = "",
) -> dict:
    """Discover real Feishu colleagues via local `lark-cli` (user identity, read-only)."""
    cli_path = _find_lark_cli()
    if not cli_path or os.getenv("APLIOT_DISABLE_LARK_PROBE") == "1":
        return {
            "ok": True,
            "available": False,
            "reason": "cli_missing",
            "message": "当前设备未启用飞书客户端授权，可先通过邀请码邀请同事，或手动填写飞书 open_id。",
            "contacts": [],
        }

    st = feishu_auth_status(store_root, verify_network=False)
    if not st.get("user_logged_in"):
        return {
            "ok": True,
            "available": False,
            "reason": "user_not_logged_in",
            "message": "需完成飞书个人账号登录后才可搜索通讯录，也可先使用邀请码邀请同事。",
            "contacts": [],
        }

    q = str(query or "").strip()[:64]
    max_items = max(1, min(50, int(limit or 20)))
    args = [cli_path, "contact", "+search-user", "--as", "user", "--exclude-external-users", "--json"]
    if q:
        args.extend(["--query", q])
    else:
        args.append("--has-chatted")

    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        return {
            "ok": False,
            "available": True,
            "reason": "timeout",
            "message": "查询飞书通讯录超时，请稍后重试。",
            "contacts": [],
        }

    raw = (proc.stdout or "").strip()
    if proc.returncode != 0 or not raw:
        err = (proc.stderr or proc.stdout or "").strip()[:160]
        return {
            "ok": False,
            "available": True,
            "reason": "cli_error",
            "message": "读取飞书通讯录失败" + (f"：{err}" if err else ""),
            "contacts": [],
        }

    try:
        parsed = json.loads(raw)
    except ValueError:
        return {
            "ok": False,
            "available": True,
            "reason": "parse_error",
            "message": "未能解析飞书通讯录返回结果",
            "contacts": [],
        }

    root = parsed.get("data", parsed) if isinstance(parsed, dict) else {}
    raw_users = (root.get("users") or root.get("items") or []) if isinstance(root, dict) else []
    self_oid = str(exclude_open_id or st.get("user_open_id") or "").strip()

    seen: set[str] = set()
    contacts: list[dict] = []
    for u in raw_users:
        if not isinstance(u, dict):
            continue
        oid = str(u.get("open_id") or u.get("openId") or "").strip()
        if not oid or oid == self_oid or oid in seen:
            continue
        if u.get("is_activated") is False:
            continue
        name = str(
            u.get("localized_name")
            or u.get("name")
            or u.get("en_name")
            or _mask_id(oid)
        ).strip()[:64]
        if not name:
            continue
        seen.add(oid)
        dept = str(u.get("department") or "").strip()[:80]
        email = str(u.get("enterprise_email") or u.get("email") or "").strip()[:100]
        contacts.append(
            {
                "open_id": oid,
                "display_name": name,
                "department": dept,
                "email": email,
                "has_chatted": bool(u.get("has_chatted")),
                "chat_recency_hint": str(u.get("chat_recency_hint") or "").strip()[:32],
            }
        )
        if len(contacts) >= max_items:
            break

    return {
        "ok": True,
        "available": True,
        "query": q,
        "has_more": bool(root.get("has_more")) if isinstance(root, dict) else False,
        "contacts": contacts,
    }


def _classify_doc_provider(url: str) -> str:
    low = (url or "").lower()
    if "feishu.cn" in low or "larksuite.com" in low:
        return "feishu"
    if "alidocs.dingtalk.com" in low:
        return "dingtalk"
    return "web"


def _doc_label(provider: str, locator: str, clause: str) -> str:
    low = (locator or "").lower()
    if "docs.qq.com" in low:
        return "腾讯文档参考"
    if provider == "feishu":
        return "飞书共享文档" if re.search(r"汇报|共享|上下文", clause) else "飞书云文档"
    if provider == "dingtalk":
        return "钉钉文档"
    if provider == "local":
        return Path(locator).stem[:24] or "本地共享文档"
    return "外部网页文档"


def _split_clauses(message: str) -> list[str]:
    text = str(message or "").strip()
    raw_parts = re.split(r"[\n；;。，]+|,\s+", text)
    clauses = []
    for part in raw_parts:
        s = re.sub(r"^(?:顺便|同时|另外|并且|还有|以及)[，,\s]*", "", part.strip(" ，。、"))
        if not s:
            continue
        clauses.append(s)
    return clauses or [text]


def _parse_deterministic(message: str, target_line: str) -> list[dict]:
    actions = []
    for clause in _split_clauses(message):
        urls = _HTTPS_URL_RE.findall(clause)
        chat_m = _FEISHU_CHAT_RE.search(clause)
        loc_m = _LOCAL_DOC_RE.search(clause)
        date_m = _DATE_RE.search(clause)

        is_report = bool(re.search(r"汇报通道|共享通道|团队共享|上下文更新|写回|追加写入|共享汇报|本地存储|本地汇报", clause))
        is_goal = bool(re.search(r"长期目标|新建目标|设定目标|目标[:：]|OKR|KPI|里程碑", clause, re.I))
        is_im = bool(chat_m or re.search(r"IM|飞书群|飞书消息|接入飞书|钉钉群|钉钉消息|微信|邮箱|IMAP|Webhook", clause, re.I))
        has_url = bool(urls)
        is_local_doc = bool(loc_m)

        matched_any = False

        if is_goal:
            matched_any = True
            clean_g = re.sub(r"^(?:新建|创建|设定|新增)?(?:长期)?目标[:：\s]*", "", clause, flags=re.I).strip()
            clean_g = re.sub(r"(?:20\d{2}-\d{2}-\d{2})", "", clean_g).strip(" ，。")
            actions.append({
                "kind": "goal",
                "line": target_line,
                "title": (clean_g or clause)[:60],
                "metric": clean_g[:180] or "按约定周期达成预期结果",
                "due": date_m.group(1) if date_m else "",
                "summary": f"新建目标「{(clean_g or clause)[:36]}」",
            })

        if is_im and (chat_m or not has_url or re.search(r"群|IM|消息|飞书.*接进来", clause, re.I)):
            matched_any = True
            if chat_m:
                cid = chat_m.group(1)
                skind = "lark-poll"
                scope = cid
                sname = f"飞书群 {cid[:10]}"
                if re.search(r"研发", clause):
                    sname = "飞书研发群"
                elif re.search(r"周报", clause):
                    sname = "飞书周报群"
                elif re.search(r"客服|客户", clause):
                    sname = "飞书客服群"
            elif re.search(r"钉钉", clause):
                skind, scope, sname = "dingtalk", "dingtalk-inbox", "钉钉工作群"
            elif re.search(r"微信", clause):
                skind, scope, sname = "wechat", "wechat-bridge", "微信桥接输入"
            elif re.search(r"邮箱|IMAP", clause, re.I):
                skind, scope, sname = "imap", "INBOX", "工作邮箱 INBOX"
            elif re.search(r"Webhook", clause, re.I):
                skind, scope, sname = "webhook", "ceo-webhook", "Webhook 接入"
            else:
                skind, scope, sname = "feishu", "feishu-inbox", "飞书信息通道"
            actions.append({
                "kind": "im_source",
                "line": target_line,
                "name": sname,
                "source_kind": skind,
                "scope": scope,
                "summary": f"接入 {sname} ({scope})",
            })

        if is_report and not is_goal:
            matched_any = True
            feishu_urls = [u for u in urls if _classify_doc_provider(u) == "feishu"]
            if feishu_urls:
                locator = feishu_urls[0]
                provider = "feishu"
            elif loc_m:
                locator = loc_m.group(1)
                provider = "local"
            else:
                locator = "team-sync.md"
                provider = "local"
            actions.append({
                "kind": "report_share",
                "line": target_line,
                "name": _doc_label(provider, locator, clause),
                "provider": provider,
                "locator": locator,
                "writable": True,
                "summary": f"团队共享汇报出口：{locator}（允许追加写入）",
                "risk_note": "开启后，该组织线交付产生的新经验将追加写入此共享通道",
            })

        if has_url or (is_local_doc and not is_report):
            matched_any = True
            if urls:
                for u in urls:
                    prov = _classify_doc_provider(u)
                    if is_report and prov == "feishu":
                        continue
                    actions.append({
                        "kind": "doc_source",
                        "line": target_line,
                        "name": _doc_label(prov, u, clause),
                        "provider": prov,
                        "locator": u,
                        "writable": False,
                        "summary": f"只读文档通道：{_doc_label(prov, u, clause)}",
                    })
            elif loc_m:
                fname = loc_m.group(1)
                actions.append({
                    "kind": "doc_source",
                    "line": target_line,
                    "name": Path(fname).stem[:24] or "本地参考文档",
                    "provider": "local",
                    "locator": fname,
                    "writable": False,
                    "summary": f"只读本地文档：{fname}",
                })

        if not matched_any:
            actions.append({
                "kind": "task_draft",
                "line": target_line,
                "title": clause[:60],
                "body": clause,
                "flow": "brief",
                "summary": f"生成待确认任务候选「{clause[:36]}」",
            })
    return actions


def _maybe_llm_refine(db, store_root: Path | str, message: str, target_line: str, fallback_actions: list[dict]) -> tuple[list[dict] | None, str]:
    if os.getenv("APLIOT_CEO_LLM_PLAN") == "0":
        return None, "deterministic"
    prov = providers.resolve_background_provider(db, store_root)
    if not prov:
        return None, "deterministic"
    if str(prov.get("_secret") or "").startswith("sk-smoke"):
        return None, "deterministic"
    sys_prompt = (
        "你是 Veeco CEO 通道规划器。把用户的中文自然语言拆成结构化动作 JSON：\n"
        '{"reply":"1句中文说明","actions":[...]}\n'
        "action.kind 仅限 im_source / doc_source / report_share / goal / task_draft。\n"
        "- im_source: {kind, line, name, source_kind(lark-poll/feishu/dingtalk/wechat/imap/webhook), scope, summary}\n"
        "- doc_source: {kind, line, name, provider(feishu/dingtalk/web/local), locator, writable:false, summary}\n"
        "- report_share: {kind, line, name, provider(feishu/local), locator, writable:true, summary}\n"
        "- goal: {kind, line, title, metric, due, summary}\n"
        "- task_draft: {kind, line, title, body, flow:'brief', summary}\n"
        "严禁编造 URL 或 oc_ ID。若无法确定保留原字符串。"
    )
    payload = {
        "model": prov["model"],
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": f"默认组织线: {target_line}\n指令: {message}\n初步识别: {json.dumps(fallback_actions, ensure_ascii=False)}"},
        ],
    }
    try:
        body = providers.call_provider_chat(prov, payload, timeout=8)
        content = str((body.get("choices") or [{}])[0].get("message", {}).get("content") or "").strip()
        if content.startswith("```") and content.endswith("```"):
            content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        parsed = json.loads(content)
        acts = parsed.get("actions")
        if isinstance(acts, list) and 1 <= len(acts) <= 10:
            return acts, prov["id"]
    except Exception:
        pass
    return None, "deterministic"


def plan_ceo_channels(db, store_root: Path | str, message: str, *, default_line: str = "personal") -> dict:
    msg = field({"message": message}, "message", 4000)
    target_line = str(default_line or "").strip()
    if target_line:
        row = db.execute("SELECT id FROM lines WHERE id=?", (target_line,)).fetchone()
        if not row:
            target_line = ""
    if not target_line:
        first_row = db.execute("SELECT id FROM lines ORDER BY rowid LIMIT 1").fetchone()
        if not first_row:
            raise Problem("请先创建至少一条组织线")
        target_line = first_row[0]

    actions = _parse_deterministic(msg, target_line)
    refined, parser_mode = _maybe_llm_refine(db, store_root, msg, target_line, actions)
    if refined:
        valid_refined = []
        for item in refined:
            if not isinstance(item, dict):
                continue
            k = str(item.get("kind") or "")
            if k not in ("im_source", "doc_source", "report_share", "goal", "task_draft"):
                continue
            item.setdefault("line", target_line)
            if k in ("doc_source", "report_share"):
                try:
                    knowledge.validate_locator(str(item.get("provider") or ""), str(item.get("locator") or ""))
                except Problem:
                    continue
            valid_refined.append(item)
        if valid_refined:
            actions = valid_refined
        else:
            parser_mode = "deterministic"

    feishu_auth = feishu_auth_status(store_root)
    uses_feishu = any(
        (a.get("kind") == "im_source" and a.get("source_kind") in ("feishu", "lark-poll"))
        or (a.get("kind") in ("doc_source", "report_share") and a.get("provider") == "feishu")
        for a in actions
    )
    auth_notices = []
    if uses_feishu and not feishu_auth["ready"]:
        auth_notices.append("涉及飞书通道：建议先点击上方「个人飞书扫码授权」或填写「自建应用凭证」完成本人隔离鉴权，确保正式读取不报权限错。")

    reply = f"已解析 {len(actions)} 项配置建议，请勾选核对并在确认后点击「确认并生效」："
    return {
        "reply": reply,
        "actions": actions[:12],
        "feishu_auth": feishu_auth,
        "auth_notices": auth_notices,
        "parser_mode": parser_mode,
    }


def apply_ceo_channels(db, actions: list, *, default_line: str = "personal") -> dict:
    if not isinstance(actions, list) or not 1 <= len(actions) <= 12:
        raise Problem("请选择 1–12 项待生效配置")
    line_ids = {r["id"] for r in rows(db, "SELECT id FROM lines")}
    fallback_line = default_line if default_line in line_ids else (next(iter(line_ids), ""))
    if not fallback_line:
        raise Problem("请先创建组织线")

    applied = []
    skipped = []
    for raw in actions:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "").strip()
        target_line = str(raw.get("line") or fallback_line).strip()
        one(db, "SELECT id FROM lines WHERE id=?", (target_line,))

        if kind == "im_source":
            skind = str(raw.get("source_kind") or "feishu").strip()
            if skind not in ALLOWED_SOURCE_KINDS:
                raise Problem("未知来源类型：" + skind)
            sname = field(raw, "name", 80)
            scope = field(raw, "scope", 300)
            if skind == "lark-poll" and not scope.startswith("oc_"):
                raise Problem("飞书轮询需要 oc_ 开头的会话 ID")
            dup = db.execute("SELECT id FROM sources WHERE line=? AND name=?", (target_line, sname)).fetchone()
            if dup:
                skipped.append(f"{sname}（已存在）")
                continue
            sid = uid()
            db.execute(
                "INSERT INTO sources(id,line,name,kind,scope,token) VALUES(?,?,?,?,?,?)",
                (sid, target_line, sname, skind, scope, digest(uid() + uid())),
            )
            applied.append({"kind": kind, "id": sid, "label": sname})

        elif kind in ("doc_source", "report_share"):
            prov = field(raw, "provider", 16)
            loc = field(raw, "locator", 1000)
            name = field(raw, "name", 80)
            writable = kind == "report_share"
            if prov == "web" and writable:
                raise Problem("外部网页链接仅支持只读上下文，不能作为共享回写通道")
            knowledge.validate_locator(prov, loc)
            try:
                res = knowledge.configure(
                    db,
                    "add",
                    {"line": target_line, "name": name, "provider": prov, "locator": loc, "writable": writable},
                )
                applied.append({"kind": kind, "id": res["id"], "label": name})
            except sqlite3.IntegrityError:
                skipped.append(f"{name}（已绑定）")

        elif kind == "goal":
            title = field(raw, "title", 180)
            metric = str(raw.get("metric") or title).strip()[:1000]
            due = str(raw.get("due") or "").strip()[:20]
            gid = uid()
            db.execute("INSERT INTO goals VALUES(?,?,?,?,?)", (gid, target_line, title, metric, due))
            from . import goals_plans
            goals_plans.ensure_default_goal_spec(db, gid, title, metric)
            applied.append({"kind": kind, "id": gid, "label": title})

        elif kind == "task_draft":
            title = field(raw, "title", 180)
            body = str(raw.get("body") or title).strip()[:40000]
            flow = str(raw.get("flow") or "brief").strip()
            cid = create_candidate(
                db,
                {"line": target_line, "title": title, "body": body, "flow": flow, "agent": "auto", "reviewer": "auto"},
                source="CEO通道规划",
                external=uid(),
            )
            applied.append({"kind": kind, "id": cid, "label": title})
        else:
            raise Problem("未知配置动作：" + kind)

    return {"applied": applied, "skipped": skipped, "count": len(applied)}
