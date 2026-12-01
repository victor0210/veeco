"""Data-driven custom CLI agent registry, local self-scan, onboarding kit, and safe runner."""
from __future__ import annotations

import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from .store import Problem, now

CUSTOM_AGENT_PREFIX = "cli:"
CUSTOM_AGENT_RE = re.compile(r"^cli:[a-z0-9][a-z0-9_-]{1,28}$")
SLUG_CLEAN_RE = re.compile(r"[^a-z0-9_-]+")
SHELL_META_RE = re.compile(r"[;&|`$<>()\r\n]")
REG_TOKEN_META_KEY = "custom_agent_reg_token"

VALID_PROMPT_MODES = ("stdin", "file", "arg")
VALID_CAPABILITIES = ("code", "analysis", "quick", "browser", "vision")
VALID_SOURCES = ("manual", "agent_scan", "external_register", "dropin")

DEFAULT_DROPIN_DIR = Path.home() / ".veeco" / "agents"

KNOWN_CLI_PROBES: tuple[dict, ...] = (
    {
        "slug": "hermes",
        "name": "Hermes Agent",
        "command": "hermes",
        "args": ["-z", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "browser"],
        "description": "Nous Hermes 多工具命令行 Agent（支持长程推理、浏览器与技能生态）",
    },
    {
        "slug": "pi",
        "name": "Pi Coding Agent",
        "command": "pi",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "quick"],
        "description": "轻量高响应 Pi 编程与文件工具 Agent",
    },
    {
        "slug": "openclaw",
        "name": "OpenClaw CLI",
        "command": "openclaw",
        "args": ["agent", "--message", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "browser"],
        "description": "OpenClaw 本地自动化网关与多技能 Agent",
    },
    {
        "slug": "aider",
        "name": "Aider CLI",
        "command": "aider",
        "args": ["--yes-always", "--no-auto-commits", "--message-file", "{prompt_file}"],
        "prompt_mode": "file",
        "capabilities": ["code", "analysis"],
        "description": "AI 结对编程命令行（适合仓库级代码修改与单测修复）",
    },
    {
        "slug": "opencode",
        "name": "OpenCode CLI",
        "command": "opencode",
        "args": ["run", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "quick"],
        "description": "开源终端 AI 编程助手",
    },
    {
        "slug": "goose",
        "name": "Goose CLI",
        "command": "goose",
        "args": ["run", "--instructions", "{prompt_file}"],
        "prompt_mode": "file",
        "capabilities": ["code", "analysis"],
        "description": "本地命令行自动化与开发助手",
    },
    {
        "slug": "amp",
        "name": "Amp CLI",
        "command": "amp",
        "args": ["-x", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Sourcegraph Amp 非交互终端研发 Agent",
    },
    {
        "slug": "cline",
        "name": "Cline CLI",
        "command": "cline",
        "args": ["task", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Cline 命令行自主编码任务执行器",
    },
    {
        "slug": "kiro",
        "name": "Kiro CLI",
        "command": "kiro",
        "args": ["chat", "--no-interactive", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Kiro 命令行规范驱动开发 Agent",
    },
    {
        "slug": "qwen",
        "name": "Qwen Code CLI",
        "command": "qwen",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "quick"],
        "description": "通义千问 Qwen Code 本地终端编程助手",
    },
    {
        "slug": "crush",
        "name": "Crush CLI",
        "command": "crush",
        "args": ["run", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Charm Crush 终端智能体命令行",
    },
    {
        "slug": "droid",
        "name": "Factory Droid CLI",
        "command": "droid",
        "args": ["exec", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Factory Droid 非交互工程 Agent CLI",
    },
    {
        "slug": "copilot",
        "name": "GitHub Copilot CLI",
        "command": "copilot",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "quick"],
        "description": "GitHub Copilot 命令行编程助手",
    },
    {
        "slug": "kimi",
        "name": "Kimi CLI",
        "command": "kimi",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["analysis", "code", "quick"],
        "description": "Moonshot Kimi 命令行 Agent",
    },
    {
        "slug": "cursor_agent",
        "name": "Cursor Agent CLI",
        "command": "cursor-agent",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Cursor 命令行非交互执行入口",
    },
    {
        "slug": "qoder",
        "name": "Qoder CLI",
        "command": "qoder",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Qoder 终端编程 Agent",
    },
)


def is_custom_agent_id(aid: str) -> bool:
    return bool(CUSTOM_AGENT_RE.match(str(aid or "").strip().lower()))


def _clean_slug(raw: str) -> str:
    clean = SLUG_CLEAN_RE.sub("_", str(raw or "").strip().lower()).strip("_-")
    if clean.startswith("cli:"):
        clean = clean[4:]
    clean = SLUG_CLEAN_RE.sub("_", clean).strip("_-")[:28]
    if not clean or not clean[0].isalnum():
        clean = ("a_" + clean).strip("_")[:28] if clean else ""
    return clean


def _cli_fallback_dirs() -> list[Path]:
    home = Path.home()
    dirs: list[Path] = [
        home / ".local" / "bin",
        home / ".npm-global" / "bin",
        home / ".opencode" / "bin",
        home / ".bun" / "bin",
        home / ".cargo" / "bin",
        home / "go" / "bin",
        home / ".volta" / "bin",
        home / ".fnm" / "current" / "bin",
        home / ".lmstudio" / "bin",
        home / ".pyenv" / "shims",
        home / ".asdf" / "shims",
        home / ".mise" / "shims",
        home / "Library" / "pnpm",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ]
    for pattern_root in (
        Path("/Library/Frameworks/Python.framework/Versions"),
        home / ".nvm" / "versions" / "node",
    ):
        try:
            if pattern_root.is_dir():
                for child in sorted(pattern_root.iterdir(), reverse=True):
                    bin_dir = child / "bin"
                    if bin_dir.is_dir():
                        dirs.append(bin_dir)
        except OSError:
            continue
    return dirs


def _resolve_command(cmd: str) -> str:
    raw = str(cmd or "").strip()
    if not raw or SHELL_META_RE.search(raw):
        return ""
    if os.path.isabs(raw):
        return raw if (os.path.isfile(raw) and os.access(raw, os.X_OK)) else ""
    found = shutil.which(raw)
    if found:
        return found
    for d in _cli_fallback_dirs():
        cand = d / raw
        try:
            if cand.is_file() and os.access(cand, os.X_OK):
                return str(cand)
        except OSError:
            continue
    return ""


def normalize_custom_agent(raw: dict, *, strict: bool = False) -> dict:
    if not isinstance(raw, dict):
        raise Problem("自定义 Agent 参数格式无效", 400)
    raw_id = str(raw.get("id") or "").strip().lower()
    raw_slug = raw_id[4:] if raw_id.startswith(CUSTOM_AGENT_PREFIX) else str(raw.get("slug") or raw.get("name") or "")
    slug = _clean_slug(raw_slug)
    if not slug:
        if strict:
            raise Problem("Agent 标识（slug）无效", 400)
        slug = "custom_agent"
    aid = f"{CUSTOM_AGENT_PREFIX}{slug}"
    if not is_custom_agent_id(aid):
        if strict:
            raise Problem("Agent 标识需为 2–28 位小写字母、数字或连字符", 400)
        aid = f"{CUSTOM_AGENT_PREFIX}custom"

    name = re.sub(r"[\x00-\x1f\x7f]", "", str(raw.get("name") or slug)).strip()[:40]
    if not name:
        if strict:
            raise Problem("Agent 显示名称不能为空", 400)
        name = slug

    command = str(raw.get("command") or "").strip()
    if not command or len(command) > 200 or SHELL_META_RE.search(command):
        if strict:
            raise Problem("可执行命令无效（禁止包含 shell 控制符号）", 400)
        command = command.split()[0][:120] if command else ""

    raw_args = raw.get("args")
    if isinstance(raw_args, str):
        raw_args = [tok for tok in raw_args.strip().split() if tok]
    elif not isinstance(raw_args, list):
        raw_args = []
    args: list[str] = []
    for arg in raw_args[:24]:
        s = str(arg or "").strip()
        if not s:
            continue
        if len(s) > 120 or SHELL_META_RE.search(s):
            if strict:
                raise Problem("命令行参数包含不安全字符", 400)
            continue
        args.append(s)

    prompt_mode = str(raw.get("prompt_mode") or "stdin").strip().lower()
    if prompt_mode not in VALID_PROMPT_MODES:
        if strict:
            raise Problem("Prompt 传递方式仅支持 stdin / file / arg", 400)
        prompt_mode = "stdin"

    raw_caps = raw.get("capabilities")
    if isinstance(raw_caps, str):
        raw_caps = [x.strip().lower() for x in raw_caps.split(",") if x.strip()]
    elif not isinstance(raw_caps, list):
        raw_caps = ["code", "analysis"]
    caps = [c for c in dict.fromkeys(str(x).strip().lower() for x in raw_caps) if c in VALID_CAPABILITIES]
    if not caps:
        caps = ["analysis"]

    desc = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(raw.get("description") or raw.get("desc") or "")).strip()[:160]
    source = str(raw.get("source") or "manual").strip().lower()
    if source not in VALID_SOURCES:
        source = "manual"
    status = "pending" if str(raw.get("status") or "active").strip().lower() == "pending" else "active"
    enabled = bool(raw.get("enabled", status == "active")) and (status == "active")

    return {
        "id": aid,
        "slug": slug,
        "name": name,
        "command": command,
        "args": args,
        "prompt_mode": prompt_mode,
        "capabilities": caps,
        "description": desc,
        "source": source,
        "status": status,
        "enabled": enabled,
        "created_at": int(raw.get("created_at") or 0) or now(),
        "verified_at": int(raw.get("verified_at") or 0),
        "last_error": re.sub(r"[\x00-\x1f\x7f]", "", str(raw.get("last_error") or ""))[:200],
    }


def _dropin_dir(override: Path | str | None = None) -> Path:
    if override:
        return Path(override)
    env_dir = (os.getenv("APLIOT_AGENT_DROPIN_DIR") or "").strip()
    return Path(env_dir) if env_dir else DEFAULT_DROPIN_DIR


def _read_dropin_manifests(dropin_dir: Path | str | None = None) -> list[dict]:
    d = _dropin_dir(dropin_dir)
    if not d.is_dir():
        return []
    out: list[dict] = []
    try:
        files = sorted(d.glob("*.json"))[:32]
    except OSError:
        return []
    for fp in files:
        try:
            parsed = json.loads(fp.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if not isinstance(parsed, dict):
            continue
        parsed.setdefault("slug", fp.stem)
        parsed["source"] = "dropin"
        parsed["status"] = "pending"
        parsed["enabled"] = False
        try:
            norm = normalize_custom_agent(parsed, strict=True)
            norm["dropin_file"] = str(fp)
            out.append(norm)
        except Problem:
            continue
    return out


def list_custom_agents(db=None, cfg: dict | None = None, *, dropin_dir: Path | str | None = None) -> list[dict]:
    from . import providers

    loaded = cfg if cfg is not None else (providers._load_config(db) if db is not None else {})
    raw_map = loaded.get("custom_agents") if isinstance(loaded.get("custom_agents"), dict) else {}
    entries: dict[str, dict] = {}
    for aid, raw in raw_map.items():
        if not isinstance(raw, dict):
            continue
        norm = normalize_custom_agent({**raw, "id": raw.get("id") or aid}, strict=False)
        entries[norm["id"]] = norm

    for dm in _read_dropin_manifests(dropin_dir):
        if dm["id"] not in entries:
            entries[dm["id"]] = dm

    out: list[dict] = []
    for aid in sorted(entries.keys()):
        item = dict(entries[aid])
        resolved = _resolve_command(item["command"])
        item["resolved_bin"] = resolved
        item["installed"] = bool(resolved)
        item["enabled"] = bool(item.get("enabled") and item.get("status") == "active" and resolved)
        out.append(item)
    return out


def save_custom_agent(db, data: dict, *, force_pending: bool = False) -> dict:
    from . import providers

    cfg = providers._load_config(db)
    raw_map = dict(cfg.get("custom_agents") or {})
    payload = dict(data or {})
    if force_pending:
        payload["status"] = "pending"
        payload["enabled"] = False
    else:
        payload.setdefault("status", "active")
    norm = normalize_custom_agent(payload, strict=True)
    existing = raw_map.get(norm["id"])
    if isinstance(existing, dict) and existing.get("created_at"):
        norm["created_at"] = int(existing["created_at"])
    raw_map[norm["id"]] = norm
    cfg["custom_agents"] = raw_map
    providers._save_config(db, cfg)
    return norm


def approve_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> dict:
    from . import providers

    aid = str(agent_id or "").strip().lower()
    cfg = providers._load_config(db)
    raw_map = dict(cfg.get("custom_agents") or {})
    target = raw_map.get(aid)
    if not isinstance(target, dict):
        dropins = {d["id"]: d for d in _read_dropin_manifests(dropin_dir)}
        target = dropins.get(aid)
    if not isinstance(target, dict):
        raise Problem("未找到该自定义 Agent", 404)
    norm = normalize_custom_agent({**target, "status": "active", "enabled": True}, strict=True)
    resolved = _resolve_command(norm["command"])
    if not resolved:
        raise Problem(f"未在本机找到可执行命令：{norm['command']}", 400)
    raw_map[aid] = norm
    cfg["custom_agents"] = raw_map
    providers._save_config(db, cfg)
    return {**norm, "resolved_bin": resolved, "installed": True}


def toggle_custom_agent(db, agent_id: str, enabled: bool) -> dict:
    from . import providers

    aid = str(agent_id or "").strip().lower()
    cfg = providers._load_config(db)
    raw_map = dict(cfg.get("custom_agents") or {})
    target = raw_map.get(aid)
    if not isinstance(target, dict):
        raise Problem("未找到该自定义 Agent", 404)
    norm = normalize_custom_agent(target, strict=False)
    if norm["status"] == "pending" and enabled:
        return approve_custom_agent(db, aid)
    norm["enabled"] = bool(enabled) and norm["status"] == "active"
    raw_map[aid] = norm
    cfg["custom_agents"] = raw_map
    providers._save_config(db, cfg)
    return norm


def delete_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> None:
    from . import providers

    aid = str(agent_id or "").strip().lower()
    cfg = providers._load_config(db)
    raw_map = dict(cfg.get("custom_agents") or {})
    raw_map.pop(aid, None)
    cfg["custom_agents"] = raw_map
    providers._save_config(db, cfg)
    for dm in _read_dropin_manifests(dropin_dir):
        if dm["id"] == aid and dm.get("dropin_file"):
            try:
                Path(dm["dropin_file"]).unlink(missing_ok=True)
            except OSError:
                pass


def _probe_http_json(url: str, timeout: float = 1.2) -> dict | None:
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


def _probe_http_endpoint(url: str, timeout: float = 1.0) -> tuple[str, dict | None]:
    """Probe local inference HTTP endpoint: returns ('ok'|'auth'|'down', json_or_none)."""
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
            return ("ok", payload if isinstance(payload, dict) else None)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return ("auth", None)
        return ("down", None)
    except Exception:
        return ("down", None)


def _scan_local_mlx_model_dirs(model_dirs: list[Path]) -> list[str]:
    names: list[str] = []
    for root in model_dirs:
        try:
            if not root.is_dir():
                continue
            for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if entry.name.startswith(".") or not entry.is_dir():
                    continue
                if (entry / "config.json").is_file() and entry.name not in names:
                    names.append(entry.name)
                    if len(names) >= 20:
                        return names
        except OSError:
            continue
    return names


def _probe_omlx_runtime() -> dict | None:
    """Safely detect local oMLX install/service without exposing any API or secret keys."""
    home = Path.home()
    omlx_dir = home / ".omlx"
    settings_path = omlx_dir / "settings.json"
    host = "127.0.0.1"
    port = 8000
    auth_required = False
    model_dirs: list[Path] = []
    settings_exists = False

    if settings_path.is_file():
        settings_exists = True
        try:
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            srv = raw.get("server") if isinstance(raw.get("server"), dict) else {}
            raw_host = str(srv.get("host") or "").strip()
            if raw_host and raw_host not in ("0.0.0.0", "::"):
                host = raw_host
            try:
                cand_port = int(srv.get("port") or 8000)
                if 1 <= cand_port <= 65535:
                    port = cand_port
            except (TypeError, ValueError):
                port = 8000
            auth = raw.get("auth") if isinstance(raw.get("auth"), dict) else {}
            # Check boolean flag only; NEVER copy or return auth.api_key / auth.secret_key.
            auth_required = bool(auth.get("api_key")) and not bool(auth.get("skip_api_key_verification", False))
            mod = raw.get("model") if isinstance(raw.get("model"), dict) else {}
            raw_dirs: list[str] = []
            if isinstance(mod.get("model_dirs"), list):
                raw_dirs.extend(str(x).strip() for x in mod["model_dirs"] if str(x or "").strip())
            if str(mod.get("model_dir") or "").strip():
                raw_dirs.append(str(mod["model_dir"]).strip())
            for rd in raw_dirs:
                p = Path(rd).expanduser()
                if p not in model_dirs:
                    model_dirs.append(p)

    local_omlx_models_dir = omlx_dir / "models"
    if local_omlx_models_dir not in model_dirs:
        model_dirs.append(local_omlx_models_dir)

    installed = bool(
        _resolve_command("omlx")
        or Path("/Applications/oMLX.app").exists()
        or settings_exists
        or omlx_dir.is_dir()
    )
    base_url = f"http://{host}:{port}/v1"
    status, data = _probe_http_endpoint(f"{base_url}/models", timeout=0.9)
    running = status in ("ok", "auth")
    if status == "auth":
        auth_required = True
    names: list[str] = []
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        names = [str(m.get("id") or "").strip() for m in data["data"] if isinstance(m, dict) and m.get("id")]
    if not names:
        names = _scan_local_mlx_model_dirs(model_dirs)

    if not installed and not running:
        return None
    return {
        "preset": "omlx",
        "label": "本机 oMLX",
        "base_url": base_url,
        "protocol": "openai",
        "models": names[:40],
        "installed": True,
        "running": bool(running),
        "auth_required": bool(auth_required),
        "key_optional": not bool(auth_required),
    }


def scan_local_agent_candidates(db) -> dict:
    """Safe read-only discovery of installed external CLI agents and local model services."""
    existing = {a["id"]: a for a in list_custom_agents(db)}
    found_agents: list[dict] = []
    for spec in KNOWN_CLI_PROBES:
        aid = f"{CUSTOM_AGENT_PREFIX}{spec['slug']}"
        resolved = _resolve_command(spec["command"])
        version = ""
        if resolved:
            try:
                res = subprocess.run(
                    [resolved, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                    check=False,
                    shell=False,
                )
                line = ((res.stdout or "") or (res.stderr or "")).strip().splitlines()
                if line:
                    version = line[0][:80]
            except Exception:
                version = ""
        found_agents.append({
            **spec,
            "id": aid,
            "installed": bool(resolved),
            "resolved_bin": resolved,
            "version": version,
            "already_added": aid in existing,
            "enabled": bool(existing.get(aid, {}).get("enabled")),
            "status": existing.get(aid, {}).get("status", "discovered"),
        })

    local_models: list[dict] = []
    ollama_status, ollama_data = _probe_http_endpoint("http://127.0.0.1:11434/api/tags", timeout=0.9)
    ollama_names: list[str] = []
    if isinstance(ollama_data, dict) and isinstance(ollama_data.get("models"), list):
        ollama_names = [str(m.get("name") or "").strip() for m in ollama_data["models"] if isinstance(m, dict) and m.get("name")]
    ollama_installed = bool(_resolve_command("ollama") or Path("/Applications/Ollama.app").exists())
    ollama_running = ollama_status == "ok"
    if ollama_running or ollama_installed:
        local_models.append({
            "preset": "ollama",
            "label": "本机 Ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "protocol": "openai",
            "models": ollama_names[:40],
            "installed": True,
            "running": ollama_running,
            "auth_required": False,
            "key_optional": True,
        })

    omlx_info = _probe_omlx_runtime()
    if omlx_info:
        local_models.append(omlx_info)

    lms_status, lms_data = _probe_http_endpoint("http://127.0.0.1:1234/v1/models", timeout=0.9)
    lms_names: list[str] = []
    if isinstance(lms_data, dict) and isinstance(lms_data.get("data"), list):
        lms_names = [str(m.get("id") or "").strip() for m in lms_data["data"] if isinstance(m, dict) and m.get("id")]
    lms_installed = bool(_resolve_command("lms") or Path("/Applications/LM Studio.app").exists())
    lms_running = lms_status in ("ok", "auth")
    if lms_running or lms_installed:
        local_models.append({
            "preset": "lmstudio",
            "label": "LM Studio",
            "base_url": "http://127.0.0.1:1234/v1",
            "protocol": "openai",
            "models": lms_names[:40],
            "installed": True,
            "running": lms_running,
            "auth_required": lms_status == "auth",
            "key_optional": lms_status != "auth",
        })

    return {"agents": found_agents, "local_models": local_models, "env_hints": []}


def run_custom_cli_agent(manifest: dict, prompt: str, cwd: str | Path, timeout: int = 300) -> str:
    cmd = _resolve_command(str(manifest.get("command") or ""))
    if not cmd:
        raise Problem(f"自定义 Agent「{manifest.get('name') or manifest.get('id')}」命令未就绪：{manifest.get('command')}", 409)
    mode = str(manifest.get("prompt_mode") or "stdin").strip().lower()
    raw_args = list(manifest.get("args") or [])
    cwd_str = str(cwd or os.getcwd())

    tmp_path = ""
    try:
        if mode == "file":
            fd, tmp_path = tempfile.mkstemp(prefix="veeco-prompt-", suffix=".txt")
            os.close(fd)
            Path(tmp_path).write_text(prompt, encoding="utf-8")

        final_args: list[str] = []
        used_prompt = False
        for tok in raw_args:
            s = str(tok)
            if "{prompt}" in s:
                final_args.append(s.replace("{prompt}", prompt))
                used_prompt = True
            elif "{prompt_file}" in s:
                if not tmp_path:
                    fd, tmp_path = tempfile.mkstemp(prefix="veeco-prompt-", suffix=".txt")
                    os.close(fd)
                    Path(tmp_path).write_text(prompt, encoding="utf-8")
                final_args.append(s.replace("{prompt_file}", tmp_path))
                used_prompt = True
            elif "{workspace}" in s:
                final_args.append(s.replace("{workspace}", cwd_str))
            else:
                final_args.append(s)

        if mode == "arg" and not used_prompt:
            final_args.append(prompt)

        res = subprocess.run(
            [cmd, *final_args],
            cwd=cwd_str if os.path.isdir(cwd_str) else None,
            input=prompt if mode == "stdin" else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            shell=False,
        )
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        if res.returncode != 0 and not out:
            raise Problem(f"{manifest.get('name') or manifest.get('id')} 执行失败 ({res.returncode}): {(err or '无输出')[:300]}", 500)
        return out or err
    except subprocess.TimeoutExpired as exc:
        raise Problem(f"{manifest.get('name') or manifest.get('id')} 执行超时", 504) from exc
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass


def test_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> dict:
    aid = str(agent_id or "").strip().lower()
    entries = {a["id"]: a for a in list_custom_agents(db, dropin_dir=dropin_dir)}
    manifest = entries.get(aid)
    if not manifest:
        raise Problem("未找到该自定义 Agent", 404)
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="veeco-cli-test-") as td:
        try:
            out = run_custom_cli_agent(manifest, "Reply with OK in one line.", td, timeout=15)
            ms = int((time.monotonic() - t0) * 1000)
            from . import providers
            cfg = providers._load_config(db)
            raw_map = dict(cfg.get("custom_agents") or {})
            if aid in raw_map:
                raw_map[aid]["verified_at"] = now()
                raw_map[aid]["last_error"] = ""
                cfg["custom_agents"] = raw_map
                providers._save_config(db, cfg)
            return {"ok": True, "ms": ms, "preview": out[:200], "error": ""}
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            return {"ok": False, "ms": ms, "preview": "", "error": str(exc)[:300]}


def issue_onboarding_kit(db, *, base_url: str = "http://127.0.0.1:8765", rotate: bool = False) -> dict:
    from . import store

    row = db.execute("SELECT value FROM meta WHERE key=?", (REG_TOKEN_META_KEY,)).fetchone()
    cur = now()
    token = ""
    expires_at = 0
    if not rotate and row and row["value"]:
        try:
            parsed = json.loads(row["value"])
            if int(parsed.get("expires") or 0) > cur + 60 and parsed.get("token"):
                token = str(parsed["token"])
                expires_at = int(parsed["expires"])
        except (ValueError, TypeError):
            token = ""
    if not token:
        token = secrets.token_urlsafe(24)
        expires_at = cur + 900
        db.execute(
            "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
            (REG_TOKEN_META_KEY, json.dumps({"token": token, "expires": expires_at})),
        )

    register_url = f"{base_url.rstrip('/')}/api/providers/agents/register"
    dropin = str(_dropin_dir())
    prompt_text = (
        f"请把我或指定的本机 CLI Agent 接入到当前 Veeco 工作台（只提交注册草稿，不会自动绕过用户审批）：\n"
        f"1. 检查目标 CLI 命令是否存在、测试 `--help` 确认非交互执行参数、运行 1 次最小验证（如 `Reply OK`）。\n"
        f"2. 用下面一次性注册接口提交 manifest JSON（15 分钟内有效）：\n"
        f"   POST {register_url}\n"
        f"   Header: Authorization: Bearer {token}\n"
        f'   Body: {{"slug":"<id>","name":"<显示名>","command":"<可执行命令或绝对路径>","args":["--help替换参数","{{prompt}}"],"prompt_mode":"arg|stdin|file","capabilities":["code","analysis"],"description":"一句能力说明"}}\n'
        f"3. 如无法发 HTTP，也可将同一 JSON 写入 `{dropin}/<slug>.json`，随后提示用户在 Veeco「接入与设置 → 确认启用」。"
    )
    skill_markdown = f"""---
name: veeco-connect
description: Connect a local CLI Agent into Veeco Workbench via local registration API or ~/.veeco/agents manifest (requires user approval in UI).
---

# Veeco Agent Onboarding (`veeco-connect`)

Use this skill when integrating a new CLI coding or research agent into the user's local Veeco Workbench.

## Steps
1. Verify the target binary exists on `PATH` (or at an explicit path) and inspect its `--help` output to confirm non-interactive prompt invocation flags.
2. Never embed shell operators (`;`, `&&`, `|`, `` ` ``, `$()`) in `command` or `args`. Choose `prompt_mode`:
   - `arg`: replace `{{prompt}}` inside `args`
   - `file`: replace `{{prompt_file}}` inside `args`
   - `stdin`: pipe prompt via standard input
3. Run one dry-run check with `"Reply OK"` in a temporary folder before registering.
4. Register as a **pending** draft (the user confirms in Veeco UI before activation):
   - HTTP (loopback only, requires user's 15m token):
     `POST {register_url}` with `Authorization: Bearer <TOKEN>`
   - Drop-in JSON fallback:
     Write `{dropin}/<slug>.json`.

## Manifest Schema
```json
{{
  "slug": "aider",
  "name": "Aider CLI",
  "command": "aider",
  "args": ["--yes-always", "--message-file", "{{prompt_file}}"],
  "prompt_mode": "file",
  "capabilities": ["code", "analysis"],
  "description": "Pair programming CLI agent"
}}
```
"""
    return {
        "token": token,
        "expires_at": expires_at,
        "register_url": register_url,
        "dropin_dir": dropin,
        "prompt_text": prompt_text,
        "skill_markdown": skill_markdown,
        "schema_example": {
            "slug": "my_agent",
            "name": "My CLI Agent",
            "command": "my-agent",
            "args": ["-p", "{prompt}"],
            "prompt_mode": "arg",
            "capabilities": ["code", "analysis"],
            "description": "Custom local CLI agent",
        },
    }


def verify_register_token(db, presented: str) -> bool:
    clean = str(presented or "").strip()
    if not clean:
        return False
    row = db.execute("SELECT value FROM meta WHERE key=?", (REG_TOKEN_META_KEY,)).fetchone()
    if not row or not row["value"]:
        return False
    try:
        parsed = json.loads(row["value"])
        tok = str(parsed.get("token") or "")
        exp = int(parsed.get("expires") or 0)
    except (ValueError, TypeError):
        return False
    if not tok or exp <= now():
        return False
    return hmac.compare_digest(tok, clean)
