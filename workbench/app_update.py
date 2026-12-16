"""Built-in release update notifier, mirror latency probe, and SHA-256 verified downloader."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from . import platform_os, relay_push
from .store import Problem, now

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "victor0210/veeco"
CACHE_META_KEY = "app_update:cache_v1"
PREFS_META_KEY = "app_update:prefs_v1"

_SEMVER_RE = re.compile(r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
_SHA256_LINE_RE = re.compile(r"^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")
_CHECK_INTERVAL_SEC = 6 * 3600
_MIN_AUTO_COOLDOWN_SEC = 900

BUILTIN_MIRRORS = (
    {
        "id": "direct",
        "label": "GitHub 官方直连",
        "label_en": "GitHub Direct",
        "region": "global",
        "prefix": "",
    },
    {
        "id": "gh-proxy",
        "label": "国内高速镜像 1 (gh-proxy)",
        "label_en": "China Mirror 1 (gh-proxy)",
        "region": "cn",
        "prefix": "https://gh-proxy.com/",
    },
    {
        "id": "ghproxy-net",
        "label": "国内高速镜像 2 (ghproxy.net)",
        "label_en": "China Mirror 2 (ghproxy.net)",
        "region": "cn",
        "prefix": "https://ghproxy.net/",
    },
    {
        "id": "ghfast",
        "label": "国内高速镜像 3 (ghfast)",
        "label_en": "China Mirror 3 (ghfast)",
        "region": "cn",
        "prefix": "https://ghfast.top/",
    },
)

DEFAULT_PREFS = {
    "auto_check": True,
    "channel": "stable",
    "preferred_mirror": "auto",
    "custom_mirror": "",
    "dismissed_version": "",
    "notified_version": "",
    "push_notify": True,
    "updated": 0,
}

DEFAULT_CACHE = {
    "latest_version": "",
    "latest_tag": "",
    "name": "",
    "body": "",
    "published_at": "",
    "release_url": "",
    "assets": [],
    "etag": "",
    "checked_at": 0,
    "check_source": "",
    "last_error": "",
}


def update_repo() -> str:
    raw = str(os.getenv("VEECO_UPDATE_REPO") or DEFAULT_REPO).strip()
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", raw):
        return raw
    return DEFAULT_REPO


def _read_version() -> str:
    ver_file = ROOT / "VERSION"
    if ver_file.is_file():
        try:
            txt = ver_file.read_text(encoding="utf-8").strip().lstrip("v")
            if _SEMVER_RE.match(txt):
                return txt
        except OSError:
            pass
    pkg_file = ROOT / "desktop" / "electron" / "package.json"
    if pkg_file.is_file():
        try:
            pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
            txt = str(pkg.get("version") or "").strip().lstrip("v")
            if _SEMVER_RE.match(txt):
                return txt
        except (OSError, ValueError, TypeError):
            pass
    return "0.1.0"


# A replaced bundle can change on disk while this detached process is still alive.
PACKAGED_VERSION = _read_version() if os.getenv("VEECO_DESKTOP_PACKAGED") == "1" else None


def current_version() -> str:
    return PACKAGED_VERSION or _read_version()


def parse_semver(raw: str) -> tuple[int, int, int, tuple]:
    clean = str(raw or "").strip()
    m = _SEMVER_RE.match(clean)
    if not m:
        return (0, 0, 0, ())
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    pre_raw = m.group(4) or ""
    if not pre_raw:
        return (major, minor, patch, ())
    parts = []
    for tok in pre_raw.split("."):
        if tok.isdigit():
            parts.append((0, int(tok)))
        else:
            parts.append((1, tok))
    return (major, minor, patch, tuple(parts))


def is_newer(latest: str, current: str) -> bool:
    l_parsed = parse_semver(latest)
    c_parsed = parse_semver(current)
    if l_parsed[:3] != c_parsed[:3]:
        return l_parsed[:3] > c_parsed[:3]
    l_pre, c_pre = l_parsed[3], c_parsed[3]
    if not l_pre and c_pre:
        return True
    if l_pre and not c_pre:
        return False
    return l_pre > c_pre


def detect_platform_target() -> dict:
    kind = platform_os.os_kind()
    raw_arch = str(platform.machine() or "").strip().lower()
    if raw_arch in ("arm64", "aarch64"):
        arch = "arm64"
    elif raw_arch in ("x86_64", "amd64", "x64"):
        arch = "x64"
    else:
        arch = raw_arch or "x64"
    is_git = (ROOT / ".git").exists()
    packaged = os.getenv("VEECO_DESKTOP_PACKAGED") == "1" or "Veeco.app" in str(ROOT)
    install_mode = "desktop_bundle" if packaged else ("git_checkout" if is_git else "source")
    return {
        "os": kind,
        "arch": arch,
        "is_git_checkout": is_git,
        "install_mode": install_mode,
    }


def _validate_mirror_prefix(raw_url: str) -> str:
    s = str(raw_url or "").strip()
    if not s:
        return ""
    check_url = s.replace("{url}", "https://github.com/test")
    u = urlsplit(check_url)
    host = (u.hostname or "").strip().lower()
    if u.scheme != "https":
        raise Problem("自定义加速镜像必须使用 https:// 协议")
    if not host:
        raise Problem("自定义加速镜像域名无效")
    if host in ("127.0.0.1", "localhost", "::1") or host.endswith((".internal", ".local")) or host == "metadata.google.internal":
        raise Problem("禁止使用内网或保留域名作为加速镜像（SSRF 防护）")
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_multicast or ip_obj.is_reserved:
            raise Problem("禁止使用内网或保留 IP 作为加速镜像（SSRF 防护）")
    except ValueError:
        pass
    return s[:300]


def validate_download_url(raw_url: str, *, repo: str | None = None) -> str:
    s = str(raw_url or "").strip()
    if not s:
        raise Problem("下载地址不能为空")
    u = urlsplit(s)
    host = (u.hostname or "").strip().lower()
    if u.scheme != "https":
        raise Problem("安装包地址必须为 https://")
    target_repo = repo or update_repo()
    if host == "github.com":
        if not u.path.startswith(f"/{target_repo}/releases/download/"):
            raise Problem("仅允许下载官方 GitHub Releases 资产")
    elif host in ("objects.githubusercontent.com", "release-assets.githubusercontent.com", "github-releases.githubusercontent.com"):
        pass
    else:
        raise Problem("不允许的下载域名来源")
    return s


def apply_mirror_prefix(target_url: str, prefix: str) -> str:
    clean_target = str(target_url or "").strip()
    clean_prefix = str(prefix or "").strip()
    if not clean_prefix or not clean_target:
        return clean_target
    if "{url}" in clean_prefix:
        return clean_prefix.replace("{url}", clean_target)
    return clean_prefix.rstrip("/") + "/" + clean_target.lstrip("/")


def build_download_channels(asset_url: str, custom_mirror: str = "") -> list[dict]:
    clean_url = str(asset_url or "").strip()
    channels = []
    for item in BUILTIN_MIRRORS:
        channels.append({
            "id": item["id"],
            "label": item["label"],
            "label_en": item["label_en"],
            "region": item["region"],
            "url": apply_mirror_prefix(clean_url, item["prefix"]) if clean_url else "",
        })
    clean_custom = str(custom_mirror or "").strip()
    if clean_custom:
        channels.append({
            "id": "custom",
            "label": "自定义加速镜像",
            "label_en": "Custom Mirror",
            "region": "custom",
            "url": apply_mirror_prefix(clean_url, clean_custom) if clean_url else "",
        })
    return channels


def parse_sha256_sums(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in str(text or "").splitlines():
        m = _SHA256_LINE_RE.match(line.strip())
        if m:
            digest_hex = m.group(1).lower()
            fname = Path(m.group(2)).name
            if fname:
                out[fname] = digest_hex
    return out


def _infer_asset_target(name: str) -> tuple[str, str]:
    low = str(name or "").lower()
    if low.endswith(".dmg") or "mac" in low or "darwin" in low:
        os_name = "macos"
    elif low.endswith((".appimage", ".deb", ".tar.gz")) or "linux" in low:
        os_name = "linux"
    elif low.endswith((".exe", ".msi")):
        os_name = "windows"
    else:
        os_name = "other"

    if any(tok in low for tok in ("arm64", "aarch64")):
        arch_name = "arm64"
    elif any(tok in low for tok in ("x64", "x86_64", "amd64", "intel")):
        arch_name = "x64"
    elif low.endswith(".dmg"):
        arch_name = "universal"
    else:
        arch_name = ""
    return os_name, arch_name


def normalize_assets(raw_assets: list[dict], checksums: dict[str, str] | None = None) -> list[dict]:
    sums = checksums or {}
    out: list[dict] = []
    for item in raw_assets or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        url = str(item.get("browser_download_url") or item.get("url") or "").strip()
        if not name or not url:
            continue
        if name in ("SHA256SUMS.txt", "latest.json") or name.endswith((".blockmap", ".yml", ".yaml", ".sig")):
            continue
        inferred_os, inferred_arch = _infer_asset_target(name)
        os_val = str(item.get("platform") or item.get("os") or inferred_os)
        arch_val = str(item.get("arch") or inferred_arch)
        sha_val = str(item.get("sha256") or sums.get(name) or "").strip().lower()
        out.append({
            "name": name,
            "url": url,
            "size": int(item.get("size") or 0),
            "sha256": sha_val,
            "platform": os_val,
            "arch": arch_val,
        })
    return out


def match_best_asset(assets: list[dict], plat: dict | None = None) -> dict | None:
    if not assets:
        return None
    target = plat or detect_platform_target()
    os_want = target.get("os") or "macos"
    arch_want = target.get("arch") or "arm64"

    def _score(a: dict) -> tuple[int, int, int]:
        name_low = str(a.get("name") or "").lower()
        aos = str(a.get("platform") or "")
        aarch = str(a.get("arch") or "")
        os_match = 1 if aos == os_want else 0
        arch_match = 2 if aarch == arch_want else (1 if aarch in ("", "universal") else 0)
        ext_rank = 0
        if os_want == "macos":
            ext_rank = 3 if name_low.endswith(".dmg") else (2 if name_low.endswith(".zip") else 0)
        elif os_want == "linux":
            ext_rank = 3 if name_low.endswith(".appimage") else (2 if name_low.endswith(".deb") else 1)
        elif os_want == "windows":
            ext_rank = 3 if name_low.endswith(".exe") else (2 if name_low.endswith(".msi") else 0)
        return (os_match, arch_match, ext_rank)

    ranked = sorted(assets, key=_score, reverse=True)
    best = ranked[0]
    if _score(best)[0] == 0:
        return None
    return best


def get_update_prefs(db) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (PREFS_META_KEY,)).fetchone()
    cfg = dict(DEFAULT_PREFS)
    if row and row["value"]:
        try:
            loaded = json.loads(row["value"])
            if isinstance(loaded, dict):
                cfg.update({k: loaded[k] for k in DEFAULT_PREFS if k in loaded})
        except (ValueError, TypeError):
            pass
    return cfg


def save_update_prefs(db, payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise Problem("更新配置格式无效")
    cur = get_update_prefs(db)
    allowed_mirrors = {m["id"] for m in BUILTIN_MIRRORS} | {"auto", "custom"}
    pref_mirror = str(payload.get("preferred_mirror", cur["preferred_mirror"]) or "auto").strip()
    if pref_mirror not in allowed_mirrors:
        pref_mirror = "auto"
    custom_mirror = _validate_mirror_prefix(payload.get("custom_mirror", cur["custom_mirror"]))
    channel = str(payload.get("channel", cur["channel"]) or "stable").strip().lower()
    if channel not in ("stable", "prerelease"):
        channel = "stable"
    next_cfg = {
        "auto_check": bool(payload.get("auto_check", cur["auto_check"])),
        "channel": channel,
        "preferred_mirror": pref_mirror,
        "custom_mirror": custom_mirror,
        "dismissed_version": str(payload.get("dismissed_version", cur["dismissed_version"]) or "").strip()[:40],
        "notified_version": str(payload.get("notified_version", cur["notified_version"]) or "").strip()[:40],
        "push_notify": bool(payload.get("push_notify", cur["push_notify"])),
        "updated": now(),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (PREFS_META_KEY, json.dumps(next_cfg, ensure_ascii=False)),
    )
    return next_cfg


def dismiss_update(db, version: str = "") -> dict:
    cur = get_update_prefs(db)
    cache = _get_cached_release(db)
    target_ver = str(version or cache.get("latest_version") or "").strip().lstrip("v")
    return save_update_prefs(db, {**cur, "dismissed_version": target_ver})


def _get_cached_release(db) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (CACHE_META_KEY,)).fetchone()
    out = dict(DEFAULT_CACHE)
    if row and row["value"]:
        try:
            loaded = json.loads(row["value"])
            if isinstance(loaded, dict):
                out.update({k: loaded[k] for k in DEFAULT_CACHE if k in loaded})
        except (ValueError, TypeError):
            pass
    return out


def _save_cached_release(db, cache_obj: dict) -> dict:
    clean = dict(DEFAULT_CACHE)
    clean.update({k: cache_obj[k] for k in DEFAULT_CACHE if k in cache_obj})
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (CACHE_META_KEY, json.dumps(clean, ensure_ascii=False)),
    )
    return clean


def _default_http_fetch(url: str, *, headers: dict[str, str] | None = None, timeout: float = 6.0) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, method="GET", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), hdrs, resp.read(512 * 1024)
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return int(exc.code), hdrs, b""


def _parse_github_release(payload: dict, *, fetch_fn, repo: str) -> dict:
    tag = str(payload.get("tag_name") or "").strip()
    ver = tag.lstrip("v")
    raw_assets = payload.get("assets") if isinstance(payload.get("assets"), list) else []
    checksums: dict[str, str] = {}
    sums_asset = next((a for a in raw_assets if isinstance(a, dict) and a.get("name") == "SHA256SUMS.txt"), None)
    if sums_asset and sums_asset.get("browser_download_url"):
        try:
            st, _, raw_sum = fetch_fn(str(sums_asset["browser_download_url"]), headers={"User-Agent": f"Veeco/{current_version()}"}, timeout=4.0)
            if st == 200 and raw_sum:
                checksums = parse_sha256_sums(raw_sum.decode("utf-8", "replace"))
        except Exception:
            pass
    assets = normalize_assets(raw_assets, checksums)
    return {
        "latest_version": ver,
        "latest_tag": tag or (f"v{ver}" if ver else ""),
        "name": str(payload.get("name") or tag or ver)[:160],
        "body": str(payload.get("body") or "")[:6000],
        "published_at": str(payload.get("published_at") or "")[:40],
        "release_url": str(payload.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}"),
        "assets": assets,
    }


def _parse_latest_json_manifest(payload: dict, *, repo: str) -> dict:
    tag = str(payload.get("tag") or payload.get("tag_name") or payload.get("version") or "").strip()
    ver = str(payload.get("version") or tag).strip().lstrip("v")
    if tag and not tag.startswith("v"):
        tag = f"v{tag}"
    assets = normalize_assets(payload.get("assets") if isinstance(payload.get("assets"), list) else [])
    return {
        "latest_version": ver,
        "latest_tag": tag or (f"v{ver}" if ver else ""),
        "name": str(payload.get("name") or tag or f"Veeco v{ver}")[:160],
        "body": str(payload.get("notes") or payload.get("body") or "")[:6000],
        "published_at": str(payload.get("published_at") or "")[:40],
        "release_url": str(payload.get("release_url") or f"https://github.com/{repo}/releases/tag/{tag}"),
        "assets": assets,
    }


def download_status(db, latest=None) -> dict:
    state = DOWNLOAD_MANAGER.status()
    if state["status"] == "ready":
        target = state.get("target_version")
        if latest is None:
            latest = _get_cached_release(db).get("latest_version")
        if not latest or not is_newer(latest, current_version()) or (target and target != latest):
            return {**state, "status": "idle", "file_path": "", "filename": "", "percent": 0}
    return state


def get_update_status(db) -> dict:
    cur_ver = current_version()
    plat = detect_platform_target()
    prefs = get_update_prefs(db)
    cache = _get_cached_release(db)
    latest_ver = str(cache.get("latest_version") or "").strip().lstrip("v")
    has_update = bool(latest_ver and is_newer(latest_ver, cur_ver))
    assets = cache.get("assets") if isinstance(cache.get("assets"), list) else []
    recommended_asset = match_best_asset(assets, plat)
    asset_url = str((recommended_asset or {}).get("url") or "")
    channels = build_download_channels(asset_url, prefs.get("custom_mirror") or "") if asset_url else build_download_channels("", prefs.get("custom_mirror") or "")
    dismissed = bool(has_update and prefs.get("dismissed_version") == latest_ver)
    repo = update_repo()
    return {
        "repo": repo,
        "current_version": cur_ver,
        "latest_version": latest_ver or cur_ver,
        "latest_tag": cache.get("latest_tag") or (f"v{latest_ver}" if latest_ver else f"v{cur_ver}"),
        "has_update": has_update,
        "dismissed": dismissed,
        "should_notify": bool(has_update and not dismissed),
        "release_name": cache.get("name") or "",
        "release_notes": cache.get("body") or "",
        "published_at": cache.get("published_at") or "",
        "release_url": cache.get("release_url") or f"https://github.com/{repo}/releases",
        "checked_at": int(cache.get("checked_at") or 0),
        "check_source": cache.get("check_source") or "",
        "last_error": cache.get("last_error") or "",
        "platform": plat,
        "recommended_asset": recommended_asset,
        "assets": assets,
        "channels": channels,
        "prefs": prefs,
        "download": download_status(db, latest_ver),
    }


def check_for_update(store, *, force: bool = False, fetch_fn=None, push_fn=None) -> dict:
    """Fetch latest release metadata outside SQLite tx, then persist & optionally notify."""
    with store.read() as db:
        prefs = get_update_prefs(db)
        cache = _get_cached_release(db)

    now_ts = now()
    if not force and cache.get("checked_at") and (now_ts - int(cache["checked_at"])) < _MIN_AUTO_COOLDOWN_SEC and cache.get("latest_version"):
        with store.read() as db:
            return get_update_status(db)

    do_fetch = fetch_fn or _default_http_fetch
    repo = update_repo()
    cur_ver = current_version()
    api_url = f"https://api.github.com/repos/{repo}/releases/latest"
    req_hdrs = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"Veeco/{cur_ver}",
    }
    if cache.get("etag"):
        req_hdrs["If-None-Match"] = str(cache["etag"])

    next_cache = dict(cache)
    fetched_ok = False
    last_error = ""

    try:
        status, resp_hdrs, raw = do_fetch(api_url, headers=req_hdrs, timeout=6.0)
        if status == 304 and cache.get("latest_version"):
            next_cache["checked_at"] = now_ts
            next_cache["check_source"] = "github_api_304"
            next_cache["last_error"] = ""
            fetched_ok = True
        elif status == 200 and raw:
            parsed_api = json.loads(raw.decode("utf-8"))
            rel_data = _parse_github_release(parsed_api, fetch_fn=do_fetch, repo=repo)
            if rel_data.get("latest_version"):
                next_cache.update(rel_data)
                next_cache["etag"] = str(resp_hdrs.get("etag") or "")
                next_cache["checked_at"] = now_ts
                next_cache["check_source"] = "github_api"
                next_cache["last_error"] = ""
                fetched_ok = True
        else:
            last_error = f"GitHub API HTTP {status}"
    except Exception as exc:
        last_error = f"GitHub API {type(exc).__name__}"

    if not fetched_ok:
        manifest_url = f"https://github.com/{repo}/releases/latest/download/latest.json"
        for ch in build_download_channels(manifest_url, prefs.get("custom_mirror") or ""):
            try:
                st, _, raw = do_fetch(ch["url"], headers={"User-Agent": f"Veeco/{cur_ver}"}, timeout=5.0)
                if st == 200 and raw:
                    parsed_manifest = json.loads(raw.decode("utf-8"))
                    rel_data = _parse_latest_json_manifest(parsed_manifest, repo=repo)
                    if rel_data.get("latest_version"):
                        next_cache.update(rel_data)
                        next_cache["etag"] = ""
                        next_cache["checked_at"] = now_ts
                        next_cache["check_source"] = f"manifest:{ch['id']}"
                        next_cache["last_error"] = ""
                        fetched_ok = True
                        break
            except Exception as exc:
                last_error = f"{ch['id']}:{type(exc).__name__}"
                continue

    if not fetched_ok:
        next_cache["checked_at"] = now_ts
        next_cache["last_error"] = last_error or "更新检测暂时不可达"

    relay_cfg = None
    notify_tag = ""
    with store.tx() as db:
        _save_cached_release(db, next_cache)
        latest_ver = str(next_cache.get("latest_version") or "").strip().lstrip("v")
        if latest_ver and is_newer(latest_ver, cur_ver) and prefs.get("push_notify", True) and prefs.get("notified_version") != latest_ver:
            save_update_prefs(db, {**prefs, "notified_version": latest_ver})
            relay_cfg = relay_push.get_relay_config(db)
            notify_tag = str(next_cache.get("latest_tag") or f"v{latest_ver}")

    if relay_cfg and notify_tag and relay_cfg.get("enabled") and "app_update" in (relay_cfg.get("push_events") or []):
        try:
            relay_push.dispatch_push_with_config(
                relay_cfg,
                event_kind="app_update",
                title=f"Veeco {notify_tag} 已发布，点击查看更新",
                post_fn=push_fn,
            )
        except Exception:
            pass

    with store.read() as db:
        return get_update_status(db)


def _default_probe_url(url: str, timeout: float = 3.5) -> tuple[bool, int, int]:
    t0 = time.monotonic()
    headers = {"User-Agent": f"Veeco/{current_version()}"}
    for method, extra in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        req = urllib.request.Request(url, method=method, headers={**headers, **extra})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
                code = int(resp.status)
                if 200 <= code < 400:
                    return True, elapsed_ms, code
                if method == "HEAD" and code == 405:
                    continue
                return False, elapsed_ms, code
        except urllib.error.HTTPError as exc:
            elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
            if method == "HEAD" and exc.code == 405:
                continue
            return False, elapsed_ms, int(exc.code)
        except Exception:
            elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
            return False, elapsed_ms, 0
    return False, max(1, int((time.monotonic() - t0) * 1000)), 0


def probe_mirrors(asset_url: str, custom_mirror: str = "", *, probe_fn=None) -> list[dict]:
    clean_url = validate_download_url(asset_url)
    channels = build_download_channels(clean_url, custom_mirror)
    do_probe = probe_fn or _default_probe_url

    def _run_one(ch: dict) -> dict:
        ok, latency_ms, status_code = do_probe(ch["url"])
        return {
            **ch,
            "ok": bool(ok),
            "latency_ms": int(latency_ms),
            "status": int(status_code),
            "recommended": False,
        }

    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, len(channels))) as pool:
        futs = [pool.submit(_run_one, ch) for ch in channels]
        for fut in as_completed(futs):
            results.append(fut.result())

    results.sort(key=lambda r: (0 if r["ok"] else 1, r["latency_ms"]))
    for item in results:
        if item["ok"]:
            item["recommended"] = True
            break
    return results


def _default_downloads_dir() -> Path:
    override = str(os.getenv("VEECO_DOWNLOADS_DIR") or "").strip()
    if override:
        p = Path(override).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p
    d = Path.home() / "Downloads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_filename(raw_name: str) -> str:
    base = Path(str(raw_name or "").strip()).name
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    if not clean:
        raise Problem("安装包文件名无效")
    return clean[:160]


class DownloadManager:
    """Single-slot background installer downloader with mirror failover & SHA-256 verification."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cancel_ev = threading.Event()
        self._thread: threading.Thread | None = None
        self._state: dict = {
            "status": "idle",
            "filename": "",
            "file_path": "",
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "percent": 0,
            "speed_bps": 0,
            "active_mirror": "",
            "sha256_expected": "",
            "sha256_actual": "",
            "sha256_verified": None,
            "error": "",
            "updated_at": 0,
        }

    def status(self) -> dict:
        with self._lock:
            return dict(self._state)

    def cancel(self) -> dict:
        with self._lock:
            if self._state["status"] in ("probing", "downloading", "verifying"):
                self._cancel_ev.set()
                self._state["status"] = "cancelled"
                self._state["updated_at"] = now()
            return dict(self._state)

    def start_download(
        self,
        asset_url: str,
        filename: str,
        *,
        expected_sha256: str = "",
        target_version: str = "",
        mirror_id: str = "auto",
        custom_mirror: str = "",
        downloads_dir: Path | None = None,
        urlopen_fn=None,
        probe_fn=None,
        wait: bool = False,
    ) -> dict:
        clean_url = validate_download_url(asset_url)
        clean_name = _safe_filename(filename or Path(urlsplit(clean_url).path).name)
        clean_sha = str(expected_sha256 or "").strip().lower()
        if clean_sha and not re.fullmatch(r"[0-9a-f]{64}", clean_sha):
            clean_sha = ""
        target_dir = Path(downloads_dir) if downloads_dir is not None else _default_downloads_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        dest_path = target_dir / clean_name
        part_path = target_dir / (clean_name + ".part")

        with self._lock:
            if self._state["status"] in ("probing", "downloading", "verifying") and self._thread and self._thread.is_alive():
                raise Problem("当前已有更新包正在下载中", 409)
            self._cancel_ev.clear()
            self._state = {
                "status": "probing" if mirror_id == "auto" else "downloading",
                "filename": clean_name,
                "target_version": target_version,
                "file_path": "",
                "downloaded_bytes": 0,
                "total_bytes": 0,
                "percent": 0,
                "speed_bps": 0,
                "active_mirror": "" if mirror_id == "auto" else mirror_id,
                "sha256_expected": clean_sha,
                "sha256_actual": "",
                "sha256_verified": None,
                "error": "",
                "updated_at": now(),
            }

        def _worker():
            open_url = urlopen_fn or (lambda req, timeout=20: urllib.request.urlopen(req, timeout=timeout))
            channels = build_download_channels(clean_url, custom_mirror)
            ordered: list[dict]
            if mirror_id == "auto":
                try:
                    probed = probe_mirrors(clean_url, custom_mirror, probe_fn=probe_fn)
                    ordered = [c for c in probed if c.get("ok")] or probed
                except Exception:
                    ordered = channels
            else:
                picked = [c for c in channels if c["id"] == mirror_id]
                rest = [c for c in channels if c["id"] != mirror_id]
                ordered = picked + rest

            if self._cancel_ev.is_set():
                part_path.unlink(missing_ok=True)
                return

            last_err = "所有下载通道不可达"
            downloaded_ok = False
            actual_sha = ""

            for ch in ordered:
                if self._cancel_ev.is_set():
                    break
                with self._lock:
                    self._state["status"] = "downloading"
                    self._state["active_mirror"] = ch["id"]
                    self._state["downloaded_bytes"] = 0
                    self._state["percent"] = 0
                    self._state["speed_bps"] = 0
                    self._state["updated_at"] = now()
                req = urllib.request.Request(ch["url"], method="GET", headers={"User-Agent": f"Veeco/{current_version()}"})
                hasher = hashlib.sha256()
                try:
                    part_path.unlink(missing_ok=True)
                    with open_url(req, timeout=20) as resp, open(part_path, "wb") as fp:
                        hdr_len = resp.headers.get("Content-Length") if hasattr(resp, "headers") and resp.headers else None
                        total = int(hdr_len) if hdr_len and str(hdr_len).isdigit() else 0
                        with self._lock:
                            self._state["total_bytes"] = total
                        done_bytes = 0
                        t_start = time.monotonic()
                        while True:
                            if self._cancel_ev.is_set():
                                raise InterruptedError("cancelled")
                            chunk = resp.read(64 * 1024)
                            if not chunk:
                                break
                            fp.write(chunk)
                            hasher.update(chunk)
                            done_bytes += len(chunk)
                            dt = max(0.05, time.monotonic() - t_start)
                            pct = int(min(99, round(done_bytes * 100 / total))) if total > 0 else 0
                            with self._lock:
                                self._state["downloaded_bytes"] = done_bytes
                                self._state["percent"] = pct
                                self._state["speed_bps"] = int(done_bytes / dt)
                                self._state["updated_at"] = now()
                        fp.flush()
                        os.fsync(fp.fileno())
                    actual_sha = hasher.hexdigest().lower()
                    downloaded_ok = True
                    break
                except InterruptedError:
                    part_path.unlink(missing_ok=True)
                    return
                except Exception as exc:
                    last_err = f"{ch['id']}: {type(exc).__name__}"
                    part_path.unlink(missing_ok=True)
                    continue

            if self._cancel_ev.is_set():
                part_path.unlink(missing_ok=True)
                with self._lock:
                    self._state["status"] = "cancelled"
                    self._state["updated_at"] = now()
                return

            if not downloaded_ok:
                with self._lock:
                    self._state["status"] = "error"
                    self._state["error"] = last_err
                    self._state["updated_at"] = now()
                return

            with self._lock:
                self._state["status"] = "verifying"
                self._state["sha256_actual"] = actual_sha
                self._state["updated_at"] = now()

            if clean_sha and actual_sha != clean_sha:
                part_path.unlink(missing_ok=True)
                with self._lock:
                    self._state["status"] = "error"
                    self._state["sha256_verified"] = False
                    self._state["error"] = f"SHA-256 校验失败（期望 {clean_sha[:12]}…，实际 {actual_sha[:12]}…）"
                    self._state["updated_at"] = now()
                return

            os.replace(part_path, dest_path)
            with self._lock:
                self._state["status"] = "ready"
                self._state["file_path"] = str(dest_path)
                self._state["percent"] = 100
                self._state["sha256_verified"] = bool(clean_sha) if clean_sha else None
                self._state["error"] = ""
                self._state["updated_at"] = now()

        th = threading.Thread(target=_worker, daemon=True)
        with self._lock:
            self._thread = th
        th.start()
        if wait:
            th.join(timeout=30)
        return self.status()


DOWNLOAD_MANAGER = DownloadManager()


def open_downloaded_installer(raw_path: str, *, reveal: bool = False, downloads_dir: Path | None = None) -> dict:
    base_dir = (Path(downloads_dir) if downloads_dir is not None else _default_downloads_dir()).resolve()
    target = Path(str(raw_path or "").strip()).expanduser().resolve()
    if not target.is_file() or not target.is_relative_to(base_dir):
        raise Problem("未找到已下载的安装包文件", 404)
    kind = platform_os.os_kind()
    if reveal:
        ok = platform_os.reveal_in_file_manager(target)
        return {"ok": ok, "path": str(target)}
    try:
        if kind == "macos":
            subprocess.Popen(["open", str(target)])
            return {"ok": True, "path": str(target)}
        if kind == "linux":
            subprocess.Popen(["xdg-open", str(target)])
            return {"ok": True, "path": str(target)}
    except OSError as exc:
        raise Problem(f"无法打开安装包：{type(exc).__name__}")
    return {"ok": False, "path": str(target)}


def update_loop(store, stop: threading.Event):
    if os.getenv("APLIOT_DISABLE_UPDATE_CHECK", "").strip() == "1":
        return
    if stop.wait(15.0):
        return
    while not stop.is_set():
        try:
            with store.read() as db:
                prefs = get_update_prefs(db)
            if prefs.get("auto_check", True):
                check_for_update(store, force=False)
        except Exception:
            pass
        if stop.wait(_CHECK_INTERVAL_SEC):
            break
