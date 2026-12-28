"""Data-driven custom CLI agent registry, local self-scan, onboarding kit, and safe runner."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hmac
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
try:
    import tomllib
except ImportError:
    tomllib = None
import urllib.error
import urllib.request

from .store import Problem, now

CUSTOM_AGENT_PREFIX = "cli:"
CUSTOM_AGENT_RE = re.compile(r"^cli:[a-z0-9][a-z0-9_-]{1,28}$")
SLUG_CLEAN_RE = re.compile(r"[^a-z0-9_-]+")
SHELL_META_RE = re.compile(r"[;&|`$<>()\r\n]")
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\[[0-9]{1,3}m")
REG_TOKEN_META_KEY = "custom_agent_reg_token"

VALID_PROMPT_MODES = ("stdin", "file", "arg")
VALID_CAPABILITIES = ("code", "analysis", "quick", "browser", "vision")
VALID_SOURCES = ("manual", "agent_scan", "external_register", "dropin")
VALID_HEALTH_STATUSES = ("healthy", "untested", "auth_required", "config_error", "missing", "error")
UNHEALTHY_STATUSES = frozenset({"auth_required", "config_error", "missing", "error"})

KNOWN_CLI_REMEDIATION: dict[str, dict[str, str]] = {
    "codex": {"login_command": "codex login", "env_key": "OPENAI_API_KEY"},
    "claude": {"login_command": "claude login", "env_key": "ANTHROPIC_API_KEY"},
    "antigravity": {"login_command": "agy login"},
    "gemini": {"login_command": "gemini", "env_key": "GEMINI_API_KEY"},
    "cursor_agent": {"login_command": "cursor-agent login", "env_key": "CURSOR_API_KEY"},
    "opencode": {"login_command": "opencode auth login"},
    "openclaw": {"login_command": "openclaw auth", "doctor_command": "openclaw doctor --fix"},
    "pi": {"login_command": "pi"},
    "hermes": {"login_command": "hermes login", "doctor_command": "hermes doctor"},
    "copilot": {"login_command": "copilot login"},
    "qwen": {"login_command": "qwen auth"},
    "kimi": {"login_command": "kimi login"},
    "kiro": {"login_command": "kiro login"},
    "amp": {"login_command": "amp login"},
    "cline": {"login_command": "cline auth"},
    "goose": {"login_command": "goose configure"},
}

SAFE_AUTOFIX_SUBCOMMANDS: tuple[tuple[str, ...], ...] = (
    ("doctor", "--fix"),
    ("config", "fix"),
)

DEFAULT_DROPIN_DIR = Path.home() / ".veeco" / "agents"

KNOWN_CLI_PROBES: tuple[dict, ...] = (
    {
        "slug": "hermes",
        "name": "Hermes",
        "command": "hermes",
        "args": ["-z", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "browser"],
        "description": "Nous Hermes 多工具命令行 Agent（支持长程推理、浏览器与技能生态）",
    },
    {
        "slug": "pi",
        "name": "Pi Coding",
        "command": "pi",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "quick"],
        "description": "轻量高响应 Pi 编程与文件工具 Agent",
    },
    {
        "slug": "openclaw",
        "name": "OpenClaw",
        "command": "openclaw",
        "args": ["agent", "--message", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "browser"],
        "description": "OpenClaw 本地自动化网关与多技能 Agent",
    },
    {
        "slug": "aider",
        "name": "Aider",
        "command": "aider",
        "args": ["--yes-always", "--no-auto-commits", "--message-file", "{prompt_file}"],
        "prompt_mode": "file",
        "capabilities": ["code", "analysis"],
        "description": "AI 结对编程命令行（适合仓库级代码修改与单测修复）",
    },
    {
        "slug": "opencode",
        "name": "OpenCode",
        "command": "opencode",
        "args": ["run", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "quick"],
        "description": "开源终端 AI 编程助手",
    },
    {
        "slug": "goose",
        "name": "Goose",
        "command": "goose",
        "args": ["run", "--instructions", "{prompt_file}"],
        "prompt_mode": "file",
        "capabilities": ["code", "analysis"],
        "description": "本地命令行自动化与开发助手",
    },
    {
        "slug": "amp",
        "name": "Amp",
        "command": "amp",
        "args": ["-x", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Sourcegraph Amp 非交互终端研发 Agent",
    },
    {
        "slug": "cline",
        "name": "Cline",
        "command": "cline",
        "args": ["task", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Cline 命令行自主编码任务执行器",
    },
    {
        "slug": "kiro",
        "name": "Kiro",
        "command": "kiro-cli",
        "args": ["chat", "--no-interactive", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Kiro 命令行规范驱动开发 Agent",
    },
    {
        "slug": "qwen",
        "name": "Qwen Code",
        "command": "qwen",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis", "quick"],
        "description": "通义千问 Qwen Code 本地终端编程助手",
    },
    {
        "slug": "crush",
        "name": "Crush",
        "command": "crush",
        "args": ["run", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Charm Crush 终端智能体命令行",
    },
    {
        "slug": "droid",
        "name": "Factory Droid",
        "command": "droid",
        "args": ["exec", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Factory Droid 非交互工程 Agent CLI",
    },
    {
        "slug": "copilot",
        "name": "GitHub Copilot",
        "command": "copilot",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "quick"],
        "description": "GitHub Copilot 命令行编程助手",
    },
    {
        "slug": "kimi",
        "name": "Kimi",
        "command": "kimi",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["analysis", "code", "quick"],
        "description": "Moonshot Kimi 命令行 Agent",
    },
    {
        "slug": "cursor_agent",
        "name": "Cursor",
        "command": "cursor-agent",
        "args": ["-p", "--trust", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Cursor 命令行非交互执行入口",
    },
    {
        "slug": "qoder",
        "name": "Qoder",
        "command": "qoder",
        "args": ["-p", "{prompt}"],
        "prompt_mode": "arg",
        "capabilities": ["code", "analysis"],
        "description": "Qoder 终端编程 Agent",
    },
)

_PRESET_NAME_BY_SLUG: dict[str, str] = {spec["slug"]: spec["name"] for spec in KNOWN_CLI_PROBES}
_LEGACY_PRESET_NAMES: dict[str, frozenset[str]] = {
    "hermes": frozenset({"hermes agent", "hermes cli"}),
    "pi": frozenset({"pi coding agent", "pi cli", "pi agent"}),
    "openclaw": frozenset({"openclaw cli", "openclaw agent"}),
    "aider": frozenset({"aider cli", "aider agent"}),
    "opencode": frozenset({"opencode cli", "opencode agent"}),
    "goose": frozenset({"goose cli", "goose agent"}),
    "amp": frozenset({"amp cli", "amp agent"}),
    "cline": frozenset({"cline cli", "cline agent"}),
    "kiro": frozenset({"kiro cli", "kiro agent"}),
    "qwen": frozenset({"qwen code cli", "qwen cli", "qwen agent"}),
    "crush": frozenset({"crush cli", "crush agent"}),
    "droid": frozenset({"factory droid cli", "factory droid agent", "droid cli"}),
    "copilot": frozenset({"github copilot cli", "copilot cli"}),
    "kimi": frozenset({"kimi cli", "kimi agent"}),
    "cursor_agent": frozenset({"cursor agent cli", "cursor cli", "cursor agent"}),
    "qoder": frozenset({"qoder cli", "qoder agent"}),
}

CUSTOM_CLI_MODEL_CAPABILITIES: dict[str, dict] = {
    "cursor_agent": {
        "model": True,
        "efforts": ["low", "medium", "high"],
        "speeds": ["standard", "fast"],
        "context_windows": ["200k", "1m"],
        "supports_refresh": True,
    },
    "pi": {
        "model": True,
        "efforts": ["minimal", "low", "medium", "high", "xhigh", "max"],
        "speeds": [],
        "context_windows": [],
        "supports_refresh": True,
    },
    "opencode": {
        "model": True,
        "efforts": ["low", "medium", "high", "max"],
        "speeds": [],
        "context_windows": [],
        "supports_refresh": True,
    },
    "hermes": {
        "model": True,
        "efforts": ["low", "medium", "high"],
        "speeds": [],
        "context_windows": [],
        "supports_refresh": True,
    },
    "openclaw": {
        "model": False,
        "efforts": ["minimal", "low", "medium", "high", "xhigh"],
        "speeds": [],
        "context_windows": [],
        "supports_refresh": True,
    },
    "aider": {"model": True, "efforts": [], "speeds": [], "context_windows": [], "supports_refresh": False},
    "qwen": {"model": True, "efforts": [], "speeds": [], "context_windows": [], "supports_refresh": False},
    "kimi": {"model": True, "efforts": [], "speeds": [], "context_windows": [], "supports_refresh": False},
    "copilot": {"model": True, "efforts": [], "speeds": [], "context_windows": [], "supports_refresh": False},
    "goose": {"model": True, "efforts": [], "speeds": [], "context_windows": [], "supports_refresh": False},
}

_CUSTOM_HELP_CAP_CACHE: dict[str, dict] = {}
_OPENCODE_RUN_FLAGS_CACHE: dict[tuple[str, int], dict[str, bool]] = {}
_CUSTOM_CLI_MODELS_CACHE: dict[str, tuple[float, list[dict]]] = {}
_CUSTOM_CLI_MODELS_TTL = 1800.0
_CUSTOM_CMD_CACHE: dict[tuple[str, str, str], tuple[float, str]] = {}
_CUSTOM_CMD_CACHE_TTL = 15.0
_LOCAL_CLI_CFG_CACHE: dict[tuple[str, str], tuple[float, tuple[int, int] | None, Any]] = {}
_ORIG_SHUTIL_WHICH = shutil.which


def clear_runtime_caches() -> None:
    """Clear short-lived custom CLI binary & config scan caches."""
    _CUSTOM_CMD_CACHE.clear()
    _LOCAL_CLI_CFG_CACHE.clear()
    _OPENCODE_RUN_FLAGS_CACHE.clear()


def _infer_help_model_capabilities(exe: str) -> dict:
    """Inspect `<exe> --help` once per resolved binary to auto-detect model/effort/speed flags."""
    if not exe:
        return {"model": False, "efforts": [], "speeds": [], "context_windows": [], "supports_refresh": False}
    cached = _CUSTOM_HELP_CAP_CACHE.get(exe)
    if cached is not None:
        return dict(cached)
    caps = {"model": False, "efforts": [], "speeds": [], "context_windows": [], "supports_refresh": False}
    try:
        r = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=2.5, check=False)
        txt = strip_ansi_text((r.stdout or "") + "\n" + (r.stderr or "")).lower()
        if "--model" in txt or " -m " in txt or "-m," in txt:
            caps["model"] = True
        if any(k in txt for k in ("--thinking", "--reasoning-effort", "--effort")):
            effs: list[str] = []
            for lv in ("minimal", "low", "medium", "high", "xhigh", "max"):
                if re.search(rf"\b{lv}\b", txt):
                    effs.append(lv)
            caps["efforts"] = effs or ["low", "medium", "high"]
        if "--fast" in txt or "fast=true" in txt:
            caps["speeds"] = ["standard", "fast"]
        if "--list-models" in txt or " models " in txt:
            caps["supports_refresh"] = True
    except Exception:
        pass
    _CUSTOM_HELP_CAP_CACHE[exe] = dict(caps)
    return caps


def detect_custom_cli_model_capabilities(manifest: dict, *, resolved_bin: str = "") -> dict:
    slug = str(manifest.get("slug") or "").strip().lower()
    if not slug and str(manifest.get("id") or "").startswith(CUSTOM_AGENT_PREFIX):
        slug = str(manifest["id"])[len(CUSTOM_AGENT_PREFIX):].strip().lower()
    known = CUSTOM_CLI_MODEL_CAPABILITIES.get(slug)
    if known:
        return {
            "model": bool(known.get("model")),
            "efforts": list(known.get("efforts") or []),
            "speeds": list(known.get("speeds") or []),
            "context_windows": list(known.get("context_windows") or []),
            "supports_refresh": bool(known.get("supports_refresh")),
        }
    exe = resolved_bin or _resolve_command(str(manifest.get("command") or ""))
    return _infer_help_model_capabilities(exe)


def _hermes_local_models_and_default() -> tuple[list[dict], str]:
    cfg_path = Path.home() / ".hermes" / "config.yaml"
    cache_key = ("hermes", str(cfg_path))
    now_m = time.monotonic()
    try:
        st = cfg_path.stat() if cfg_path.is_file() else None
    except OSError:
        st = None
    sig = (int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))), int(st.st_size)) if st is not None else None
    cached = _LOCAL_CLI_CFG_CACHE.get(cache_key)
    if cached is not None:
        if sig is not None and cached[1] == sig:
            return ([dict(x) for x in cached[2][0]], cached[2][1])
        if sig is None and cached[1] is None and (now_m - cached[0]) < 3.0:
            return ([], "")
    if st is None:
        _LOCAL_CLI_CFG_CACHE[cache_key] = (now_m, None, ([], ""))
        return ([], "")
    try:
        txt = cfg_path.read_text("utf-8", errors="ignore")
    except OSError:
        return ([], "")
    models: list[dict] = []
    seen: set[str] = set()
    default_model = ""

    def add_m(raw_id: str, label: str = "") -> None:
        mid = str(raw_id or "").strip().strip("'\"")
        if not mid or mid in ("auto", "none", "null", "''", '""') or len(mid) > 100:
            return
        if " " in mid or mid.startswith("http"):
            return
        if mid in seen:
            return
        seen.add(mid)
        models.append({"id": mid, "label": label or mid})

    # Extract top-level `model:` block's `model:` / `default:` value
    m_top = re.search(r"(?m)^model:\s*\n(?:[ \t]+[^\n]+\n){0,8}?[ \t]+(?:model|default):\s*([^\n#]+)", txt)
    if m_top:
        default_model = m_top.group(1).strip().strip("'\"")
        add_m(default_model)

    # Extract JSON-encoded models arrays (e.g. `models: '["a", "b"]'`)
    for m_arr in re.finditer(r"models:\s*['\"]?(\[[^\]\n]{2,1500}\])['\"]?", txt):
        try:
            arr = json.loads(m_arr.group(1))
            if isinstance(arr, list):
                for item in arr[:30]:
                    if isinstance(item, str):
                        add_m(item)
        except Exception:
            pass

    # Extract `default_model:` and custom_providers `model:` lines (skip whisper/tts audio models)
    for m_line in re.finditer(r"(?m)^[ \t]+(?:-\s*)?(?:default_model|model):\s*([^\n#]+)", txt):
        cand = m_line.group(1).strip().strip("'\"")
        low = cand.lower()
        if low in ("base", "tiny", "small", "medium", "large", "large-v2", "large-v3", "turbo"):
            continue
        if any(skip in low for skip in ("whisper", "tts", "scribe", "neutts", "voxtral", "eleven_")):
            continue
        add_m(cand)
        if len(models) >= 32:
            break

    _LOCAL_CLI_CFG_CACHE[cache_key] = (now_m, sig, ([dict(x) for x in models], default_model))
    return (models, default_model)


def _opencode_local_default_model() -> str:
    now_m = time.monotonic()
    for p in (Path.home() / ".config" / "opencode" / "opencode.json", Path.home() / ".opencode" / "config.json"):
        cache_key = ("opencode", str(p))
        try:
            st = p.stat() if p.is_file() else None
        except OSError:
            st = None
        sig = (int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))), int(st.st_size)) if st is not None else None
        cached = _LOCAL_CLI_CFG_CACHE.get(cache_key)
        if cached is not None:
            if sig is not None and cached[1] == sig:
                if cached[2]:
                    return str(cached[2])
                continue
            if sig is None and cached[1] is None and (now_m - cached[0]) < 3.0:
                continue
        if st is None:
            _LOCAL_CLI_CFG_CACHE[cache_key] = (now_m, None, "")
            continue
        try:
            obj = json.loads(p.read_text("utf-8", errors="ignore"))
            m = str(obj.get("model") or "").strip() if isinstance(obj, dict) else ""
            _LOCAL_CLI_CFG_CACHE[cache_key] = (now_m, sig, m)
            if m:
                return m
        except Exception:
            continue
    return ""


def _pi_local_default_model() -> str:
    now_m = time.monotonic()
    for p in (Path.home() / ".pi" / "agent" / "settings.json", Path.home() / ".pi" / "settings.json"):
        cache_key = ("pi", str(p))
        try:
            st = p.stat() if p.is_file() else None
        except OSError:
            st = None
        sig = (int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))), int(st.st_size)) if st is not None else None
        cached = _LOCAL_CLI_CFG_CACHE.get(cache_key)
        if cached is not None:
            if sig is not None and cached[1] == sig:
                if cached[2]:
                    return str(cached[2])
                continue
            if sig is None and cached[1] is None and (now_m - cached[0]) < 3.0:
                continue
        if st is None:
            _LOCAL_CLI_CFG_CACHE[cache_key] = (now_m, None, "")
            continue
        try:
            obj = json.loads(p.read_text("utf-8", errors="ignore"))
            m = ""
            if isinstance(obj, dict):
                prov = str(obj.get("defaultProvider") or "").strip()
                mod = str(obj.get("defaultModel") or "").strip()
                m = f"{prov}/{mod}" if (prov and mod) else mod
            _LOCAL_CLI_CFG_CACHE[cache_key] = (now_m, sig, m)
            if m:
                return m
        except Exception:
            continue
    return ""


def local_default_model_for_custom_cli(manifest: dict) -> str:
    slug = str(manifest.get("slug") or "").strip().lower()
    if slug == "hermes":
        return _hermes_local_models_and_default()[1]
    if slug == "opencode":
        return _opencode_local_default_model()
    if slug == "pi":
        return _pi_local_default_model()
    return ""


def parse_pi_models_output(raw_text: str) -> list[dict]:
    """Parse `pi --list-models` tabular output (`provider model context max-out thinking images`)."""
    txt = strip_ansi_text(raw_text)
    out: list[dict] = []
    seen: set[str] = set()
    priority_provs = ("anthropic", "openai", "google", "deepseek", "amazon-bedrock", "github-copilot", "openrouter")
    rows_parsed: list[tuple[int, dict]] = []
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s.lower().startswith("provider ") or s.startswith("-"):
            continue
        parts = re.split(r"\s{2,}", s)
        if len(parts) < 2:
            parts = s.split()
        if len(parts) < 2:
            continue
        prov = parts[0].strip()
        mod = parts[1].strip()
        if not prov or not mod or "/" in prov:
            continue
        mid = f"{prov}/{mod}"
        if mid in seen:
            continue
        seen.add(mid)
        thinking_yes = len(parts) >= 5 and parts[4].strip().lower() == "yes"
        entry: dict = {"id": mid, "label": f"{mod} ({prov})"}
        if thinking_yes:
            entry["efforts"] = ["minimal", "low", "medium", "high", "xhigh", "max"]
        rank = priority_provs.index(prov.lower()) if prov.lower() in priority_provs else len(priority_provs)
        rows_parsed.append((rank, entry))
    rows_parsed.sort(key=lambda x: (x[0], x[1]["id"]))
    for _, entry in rows_parsed[:60]:
        out.append(entry)
    return out


def parse_opencode_models_output(raw_text: str) -> list[dict]:
    """Parse `opencode models` line-per-model output (`provider/model`)."""
    txt = strip_ansi_text(raw_text)
    all_entries: list[dict] = []
    seen: set[str] = set()
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or " " in s or "/" not in s:
            continue
        if s.startswith("http") or s.lower().startswith("error"):
            continue
        if s in seen:
            continue
        seen.add(s)
        prov, mod = s.split("/", 1)
        all_entries.append({"id": s, "label": f"{mod} ({prov})"})
    if len(all_entries) <= 80:
        return all_entries

    by_prov: dict[str, list[dict]] = {}
    first_order: list[str] = []
    for entry in all_entries:
        prov = entry["id"].split("/", 1)[0].lower()
        if prov not in by_prov:
            by_prov[prov] = []
            first_order.append(prov)
        by_prov[prov].append(entry)

    priority_provs = ("anthropic", "openai", "google", "deepseek", "xai", "openrouter", "github-copilot", "opencode")
    bulk_provs = ("amazon-bedrock", "huggingface")
    ordered_provs: list[str] = [p for p in priority_provs if p in by_prov]
    ordered_provs.extend(p for p in first_order if p not in priority_provs and p not in bulk_provs)
    ordered_provs.extend(p for p in bulk_provs if p in by_prov)

    if "amazon-bedrock" in by_prov:
        regional_prefixes = ("apac.", "au.", "ca.", "eu.", "in.", "jp.", "us.")

        def _bedrock_rank(item: dict) -> tuple[int, str]:
            mod_name = item["id"].split("/", 1)[1].lower()
            is_regional = 1 if mod_name.startswith(regional_prefixes) else 0
            return (is_regional, item["id"])

        by_prov["amazon-bedrock"].sort(key=_bedrock_rank)

    out: list[dict] = []
    consumed: dict[str, int] = {}
    for prov in ordered_provs:
        if len(out) >= 80:
            break
        cap = 15 if prov in bulk_provs else 25
        take = min(cap, 80 - len(out), len(by_prov[prov]))
        out.extend(by_prov[prov][:take])
        consumed[prov] = take

    if len(out) < 80:
        for prov in ordered_provs:
            if len(out) >= 80:
                break
            start = consumed.get(prov, 0)
            rem = by_prov[prov][start:]
            if rem:
                take = min(80 - len(out), len(rem))
                out.extend(rem[:take])
    return out


def parse_cursor_models_output(raw_text: str) -> list[dict]:
    """Parse `cursor-agent --list-models` output."""
    txt = strip_ansi_text(raw_text)
    out: list[dict] = []
    seen: set[str] = set()
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s.lower().startswith(("available", "error:", "please ", "usage:")):
            continue
        # Format like `sonnet-4-thinking - Claude 4 Sonnet Thinking` or `gpt-5 (default)`
        m = re.match(r"^([a-zA-Z0-9][a-zA-Z0-9._:/-]{1,80})(?:\s+[-–—]\s+(.+?))?(?:\s+\((?:current|default)\))?$", s)
        if not m:
            continue
        mid = m.group(1).strip()
        lbl = (m.group(2) or mid).strip()
        if mid in seen:
            continue
        seen.add(mid)
        out.append({"id": mid, "label": lbl})
        if len(out) >= 40:
            break
    return out


def parse_openclaw_models_output(raw_text: str) -> list[dict]:
    """Parse `openclaw models list` output when healthy."""
    txt = strip_ansi_text(raw_text)
    out: list[dict] = []
    seen: set[str] = set()
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s.lower().startswith(("config ", "problem", "run:", "file:", "model", "---")):
            continue
        tok = s.split()[0].strip()
        if "/" in tok and len(tok) <= 90 and tok not in seen:
            seen.add(tok)
            out.append({"id": tok, "label": tok})
            if len(out) >= 40:
                break
    return out


_SYS_PROXY_CACHE: tuple[float, dict[str, str]] = (0.0, {})


def _detect_macos_system_proxy() -> dict[str, str]:
    """Read macOS system HTTP/HTTPS proxy via `scutil --proxy` when shell proxy vars are absent."""
    global _SYS_PROXY_CACHE
    if sys.platform != "darwin":
        return {}
    if any(os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")):
        return {}
    now_mono = time.monotonic()
    ts_c, cached = _SYS_PROXY_CACHE
    if ts_c and (now_mono - ts_c) < 15.0:
        return dict(cached)
    out: dict[str, str] = {}
    try:
        r = subprocess.run(["/usr/sbin/scutil", "--proxy"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1.5, check=False)
        if r.returncode == 0 and r.stdout:
            kv: dict[str, str] = {}
            for ln in r.stdout.splitlines():
                if " : " in ln:
                    k, v = ln.split(" : ", 1)
                    kv[k.strip()] = v.strip()
            if kv.get("HTTPEnable") == "1" and kv.get("HTTPProxy") and kv.get("HTTPPort"):
                hp = f"http://{kv['HTTPProxy']}:{kv['HTTPPort']}"
                out["HTTP_PROXY"] = hp
                out["http_proxy"] = hp
            if kv.get("HTTPSEnable") == "1" and kv.get("HTTPSProxy") and kv.get("HTTPSPort"):
                sp = f"http://{kv['HTTPSProxy']}:{kv['HTTPSPort']}"
                out["HTTPS_PROXY"] = sp
                out["https_proxy"] = sp
            if out:
                out["NO_PROXY"] = "127.0.0.1,localhost,::1"
                out["no_proxy"] = "127.0.0.1,localhost,::1"
    except Exception:
        out = {}
    _SYS_PROXY_CACHE = (now_mono, dict(out))
    return out


def _cli_subprocess_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(base_env if base_env is not None else os.environ)
    for k, v in _detect_macos_system_proxy().items():
        if not env.get(k):
            env[k] = v
    return env


def discover_custom_cli_models(manifest: dict, *, force_refresh: bool = False, db=None) -> list[dict]:
    """Auto-discover available models for a custom CLI agent (fast local config or CLI list command)."""
    aid = str(manifest.get("id") or "").strip().lower()
    slug = str(manifest.get("slug") or "").strip().lower()
    if not slug and aid.startswith(CUSTOM_AGENT_PREFIX):
        slug = aid[len(CUSTOM_AGENT_PREFIX):]
    if not aid and slug:
        aid = f"{CUSTOM_AGENT_PREFIX}{slug}"

    now_mono = time.monotonic()
    if not force_refresh and aid in _CUSTOM_CLI_MODELS_CACHE:
        ts_c, cached = _CUSTOM_CLI_MODELS_CACHE[aid]
        if (now_mono - ts_c) < _CUSTOM_CLI_MODELS_TTL:
            return [dict(x) for x in cached]

    if slug == "hermes":
        models, _ = _hermes_local_models_and_default()
        _CUSTOM_CLI_MODELS_CACHE[aid] = (now_mono, [dict(x) for x in models])
        return models

    exe = str(manifest.get("resolved_bin") or "") or _resolve_command(str(manifest.get("command") or ""))

    if not force_refresh and db is not None:
        from . import providers
        persisted = providers._load_persisted_cli_models(db).get(aid)
        if persisted and persisted.get("models"):
            persisted_exe = str(persisted.get("exe") or "").strip()
            if not persisted_exe or not exe or persisted_exe == exe:
                models_p = [dict(x) for x in persisted["models"]]
                _CUSTOM_CLI_MODELS_CACHE[aid] = (now_mono, models_p)
                return [dict(x) for x in models_p]

    if not exe:
        return []

    cmd_map = {
        "pi": ([exe, "--list-models"], parse_pi_models_output),
        "opencode": ([exe, "models"], parse_opencode_models_output),
        "cursor_agent": ([exe, "--list-models"], parse_cursor_models_output),
        "openclaw": ([exe, "models", "list"], parse_openclaw_models_output),
    }
    spec = cmd_map.get(slug)
    if not spec:
        return []

    argv, parser = spec
    models: list[dict] = []
    try:
        r = subprocess.run(argv, env=_cli_subprocess_env(), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8, check=False)
        if r.returncode == 0 and (r.stdout or "").strip():
            models = parser(r.stdout)
    except Exception:
        models = []
    if models:
        _CUSTOM_CLI_MODELS_CACHE[aid] = (now_mono, [dict(x) for x in models])
    return models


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


def _find_opencode_desktop_cli() -> tuple[str, tuple[int, int, int]]:
    """Find the newest OpenCode Desktop bundled CLI binary without invoking subprocesses."""
    home = Path.home()
    roots = (
        home / "Library" / "Application Support" / "ai.opencode.desktop" / "cli",
        home / ".local" / "share" / "ai.opencode.desktop" / "cli",
        home / ".config" / "ai.opencode.desktop" / "cli",
    )
    machine = platform.machine().lower()
    arm_tokens = ("arm64", "aarch64")
    x64_tokens = ("x64", "x86_64", "amd64")
    best_path = ""
    best_score: tuple[tuple[int, int, int], int] = ((-1, -1, -1), -1)
    best_ver: tuple[int, int, int] = (0, 0, 0)
    for root in roots:
        try:
            if not root.is_dir():
                continue
            for child in root.iterdir():
                if not child.is_dir():
                    continue
                m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", child.name)
                ver = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)
                low_name = child.name.lower()
                if machine in arm_tokens:
                    arch_match = 1 if any(t in low_name for t in arm_tokens) else 0
                elif machine in x64_tokens:
                    arch_match = 1 if any(t in low_name for t in x64_tokens) else 0
                else:
                    arch_match = 0
                for exe_name in ("opencode-cli", "opencode"):
                    cand = child / exe_name
                    try:
                        if cand.is_file() and os.access(cand, os.X_OK):
                            score = (ver, arch_match)
                            if score > best_score:
                                best_score = score
                                best_path = str(cand)
                                best_ver = ver
                            break
                    except OSError:
                        continue
        except OSError:
            continue
    return (best_path, best_ver)


def _resolve_command_uncached(cmd: str) -> str:
    raw = str(cmd or "").strip()
    if not raw or SHELL_META_RE.search(raw):
        return ""
    if os.path.isabs(raw):
        return raw if (os.path.isfile(raw) and os.access(raw, os.X_OK)) else ""
    found = shutil.which(raw)
    if raw == "opencode":
        desktop_cli, desktop_ver = _find_opencode_desktop_cli()
        if desktop_cli:
            if not found:
                return desktop_cli
            if desktop_ver >= (2, 0, 0):
                try:
                    if Path(found).resolve().parent == (Path.home() / ".opencode" / "bin").resolve():
                        return desktop_cli
                except OSError:
                    pass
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


def _resolve_command(cmd: str) -> str:
    if shutil.which is not _ORIG_SHUTIL_WHICH:
        return _resolve_command_uncached(cmd)
    raw = str(cmd or "").strip()
    if not raw or SHELL_META_RE.search(raw):
        return ""
    key = (raw, os.getenv("PATH", ""), str(Path.home()))
    now_m = time.monotonic()
    hit = _CUSTOM_CMD_CACHE.get(key)
    if hit is not None and (now_m - hit[0]) < _CUSTOM_CMD_CACHE_TTL:
        if not hit[1] or os.path.isfile(hit[1]):
            return hit[1]
    res = _resolve_command_uncached(raw)
    _CUSTOM_CMD_CACHE[key] = (now_m, res)
    return res


def strip_ansi_text(raw: str) -> str:
    txt = ANSI_ESCAPE_RE.sub("", str(raw or ""))
    txt = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", txt)
    return txt.strip()


def _extract_meaningful_error(raw: str) -> str:
    cleaned = strip_ansi_text(raw)
    if not cleaned:
        return ""
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    filtered: list[str] = []
    for ln in lines:
        low = ln.lower()
        if "cpu lacks avx support" in low or "bun-darwin-" in low or low.startswith("https://github.com/oven-sh/bun/"):
            continue
        filtered.append(ln)
    chosen = filtered or lines
    # Prefer lines that contain actual error signals
    err_lines = [
        ln for ln in chosen
        if any(tok in ln.lower() for tok in ("error", "unauthorized", "expired", "invalid", "failed", "authentication", "accessdenied", "problem:", "run:"))
    ]
    merged = " ".join((err_lines or chosen)[:3])
    merged = re.sub(r"\s+", " ", merged).strip()
    return merged[:260]


def diagnose_custom_agent_error(raw_error: str, manifest: dict | None = None) -> dict:
    """Classify a failed CLI health check into a structured health status + remediation hint."""
    m = manifest or {}
    slug = str(m.get("slug") or "").strip().lower()
    cmd_name = str(m.get("command") or "").strip()
    rem_meta = KNOWN_CLI_REMEDIATION.get(slug, {})
    cleaned_full = strip_ansi_text(raw_error)
    clean_err = _extract_meaningful_error(cleaned_full)
    low = cleaned_full.lower()

    env_match = re.search(r"\b([A-Z][A-Z0-9_]{2,32}_(?:API_KEY|TOKEN))\b", cleaned_full)
    env_key_hint = env_match.group(1) if env_match else rem_meta.get("env_key", "")

    # 1. Config error / auto-fixable doctor command
    run_match = re.search(r"Run:\s*([a-zA-Z0-9._/-]+(?:\s+[a-zA-Z0-9._:/-]+){1,4})", cleaned_full)
    if any(k in low for k in ("config invalid", "unrecognized key", "doctor --fix", "invalid config", "malformed config")):
        key_match = re.search(r'Unrecognized key:\s*"([^"]+)"', cleaned_full)
        summary = f"配置文件含失效字段「{key_match.group(1)}」，可一键修复" if key_match else "配置文件格式异常，需先修复配置"
        suggested_cmd = run_match.group(1).strip() if run_match else rem_meta.get("doctor_command", "")
        is_safe_autofix = False
        if suggested_cmd and not SHELL_META_RE.search(suggested_cmd):
            try:
                toks = shlex.split(suggested_cmd)
                if len(toks) >= 2 and tuple(toks[1:]) in SAFE_AUTOFIX_SUBCOMMANDS:
                    is_safe_autofix = True
            except ValueError:
                is_safe_autofix = False
        return {
            "health_status": "config_error",
            "health_summary": summary,
            "last_error": clean_err or cleaned_full[:240],
            "fix_kind": "auto_fix" if is_safe_autofix else ("copy_cmd" if suggested_cmd else ""),
            "fix_label": "一键修复" if is_safe_autofix else ("复制修复命令" if suggested_cmd else ""),
            "fix_command": suggested_cmd,
            "env_key_hint": env_key_hint,
        }

    # 1b. Workspace directory trust prompt
    if "workspace trust required" in low or "do you trust the contents" in low:
        trust_cmd = f"{cmd_name or 'cursor-agent'} --trust -p OK" if not SHELL_META_RE.search(cmd_name or "") else ""
        return {
            "health_status": "config_error",
            "health_summary": "当前工作目录尚未获得 CLI 信任授权",
            "last_error": clean_err or cleaned_full[:240],
            "fix_kind": "copy_cmd" if trust_cmd else "",
            "fix_label": "复制授权命令" if trust_cmd else "",
            "fix_command": trust_cmd,
            "env_key_hint": env_key_hint,
        }

    # 2. Authentication / expired token / missing API key
    auth_signals = (
        "authentication required",
        "unauthorized",
        "credential exp",
        "token has expired",
        "bearer token",
        "accessdeniedexception",
        "not logged in",
        "please run '",
        "invalid_api_key",
        "missing api key",
        "api key is missing",
        "api key required",
        "no api key found",
        "api key not found",
        "missing_api_key",
        "login required",
        "401",
    )
    if any(sig in low for sig in auth_signals):
        is_expired = any(k in low for k in ("expired", "credential exp"))
        summary = "登录凭证已过期，请重新登录" if is_expired else "尚未登录或缺少 API 密钥"
        login_cmd = rem_meta.get("login_command", "")
        if not login_cmd:
            m_login = re.search(r"Please run ['\"]([^'\"]+)['\"]", cleaned_full, re.IGNORECASE)
            if m_login:
                cand = m_login.group(1).strip()
                if cand.startswith("agent ") and cmd_name:
                    cand = f"{cmd_name} {cand[6:].strip()}"
                if not SHELL_META_RE.search(cand):
                    login_cmd = cand
        if not login_cmd and cmd_name and not SHELL_META_RE.search(cmd_name):
            login_cmd = f"{cmd_name} login"
        return {
            "health_status": "auth_required",
            "health_summary": summary,
            "last_error": clean_err or cleaned_full[:240],
            "fix_kind": "terminal_login" if login_cmd else "",
            "fix_label": "终端登录" if login_cmd else "",
            "fix_command": login_cmd,
            "env_key_hint": env_key_hint,
        }

    # 3. Model catalog / unsupported model / stale CLI client version
    if any(k in low for k in ("model_not_in_accessible_catalog", "model_not_found", "model is not supported", "not supported when using codex", "model unavailable", "provider.no-route")):
        upgrade_cmd = "npm i -g @openai/codex@latest" if slug == "codex" else ""
        return {
            "health_status": "config_error",
            "health_summary": "所选模型不受当前账号支持或 CLI 版本过旧，请切换模型或升级 CLI",
            "last_error": clean_err or cleaned_full[:240],
            "fix_kind": "copy_cmd" if upgrade_cmd else "",
            "fix_label": "复制升级命令" if upgrade_cmd else "",
            "fix_command": upgrade_cmd,
            "env_key_hint": env_key_hint,
        }

    # 3b. Free usage limit reached
    if "freeusagelimiterror" in low or "free usage limit reached" in low:
        return {
            "health_status": "config_error",
            "health_summary": "免费模型额度已用尽，请切换模型或登录账号",
            "last_error": clean_err or cleaned_full[:240],
            "fix_kind": "terminal_login" if rem_meta.get("login_command") else "",
            "fix_label": "终端登录" if rem_meta.get("login_command") else "",
            "fix_command": rem_meta.get("login_command", ""),
            "env_key_hint": env_key_hint,
        }

    # 4. Missing binary
    if "命令未就绪" in cleaned_full or "not found" in low or "no such file" in low:
        return {
            "health_status": "missing",
            "health_summary": f"未找到本机命令：{cmd_name or slug}",
            "last_error": clean_err or cleaned_full[:240],
            "fix_kind": "",
            "fix_label": "",
            "fix_command": "",
            "env_key_hint": "",
        }

    # 5. Timeout
    if "超时" in cleaned_full or "timed out" in low or "timeout" in low:
        return {
            "health_status": "error",
            "health_summary": "健康检查超时，可能需交互登录或网络受限",
            "last_error": clean_err or cleaned_full[:240],
            "fix_kind": "terminal_login" if rem_meta.get("login_command") else "",
            "fix_label": "终端检查" if rem_meta.get("login_command") else "",
            "fix_command": rem_meta.get("login_command", ""),
            "env_key_hint": env_key_hint,
        }

    # 5. Generic error
    short_summary = (clean_err or "健康检查未通过")[:88]
    return {
        "health_status": "error",
        "health_summary": short_summary,
        "last_error": clean_err or cleaned_full[:240],
        "fix_kind": "copy_cmd" if rem_meta.get("doctor_command") else "",
        "fix_label": "复制诊断命令" if rem_meta.get("doctor_command") else "",
        "fix_command": rem_meta.get("doctor_command", ""),
        "env_key_hint": env_key_hint,
    }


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
        name = _PRESET_NAME_BY_SLUG.get(slug, slug)
    elif slug in _PRESET_NAME_BY_SLUG and name.lower() in (_LEGACY_PRESET_NAMES.get(slug, frozenset()) | {slug}):
        name = _PRESET_NAME_BY_SLUG[slug]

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

    raw_last_err = strip_ansi_text(str(raw.get("last_error") or ""))[:260]
    verified_at = int(raw.get("verified_at") or 0)
    last_checked_at = int(raw.get("last_checked_at") or 0) or verified_at
    last_latency_ms = max(0, int(raw.get("last_latency_ms") or 0))
    raw_health = str(raw.get("health_status") or "").strip().lower()
    if raw_health not in VALID_HEALTH_STATUSES:
        if raw_last_err:
            raw_health = "error"
        elif verified_at > 0:
            raw_health = "healthy"
        else:
            raw_health = "untested"

    health_summary = re.sub(r"[\x00-\x1f\x7f]", "", str(raw.get("health_summary") or "")).strip()[:120]
    fix_kind = str(raw.get("fix_kind") or "").strip().lower()
    if fix_kind not in ("auto_fix", "terminal_login", "copy_cmd", ""):
        fix_kind = ""
    fix_label = re.sub(r"[\x00-\x1f\x7f]", "", str(raw.get("fix_label") or "")).strip()[:24]
    fix_command = re.sub(r"[\x00-\x1f\x7f]", "", str(raw.get("fix_command") or "")).strip()[:160]
    env_key_hint = re.sub(r"[^A-Z0-9_]", "", str(raw.get("env_key_hint") or "").strip().upper())[:48]
    if raw_last_err and not health_summary:
        diag = diagnose_custom_agent_error(raw_last_err, {"slug": slug, "command": command})
        raw_health = diag["health_status"]
        health_summary = diag["health_summary"]
        fix_kind = fix_kind or diag["fix_kind"]
        fix_label = fix_label or diag["fix_label"]
        fix_command = fix_command or diag["fix_command"]
        env_key_hint = env_key_hint or diag["env_key_hint"]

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
        "verified_at": verified_at,
        "last_checked_at": last_checked_at,
        "last_latency_ms": last_latency_ms,
        "health_status": raw_health,
        "health_summary": health_summary,
        "last_error": raw_last_err,
        "fix_kind": fix_kind,
        "fix_label": fix_label,
        "fix_command": fix_command,
        "env_key_hint": env_key_hint,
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

    persisted_models = providers._load_persisted_cli_models(db) if db is not None else {}
    out: list[dict] = []
    for aid in sorted(entries.keys()):
        item = dict(entries[aid])
        resolved = _resolve_command(item["command"])
        item["resolved_bin"] = resolved
        item["installed"] = bool(resolved)
        item["enabled"] = bool(item.get("enabled") and item.get("status") == "active" and resolved)
        if not resolved:
            item["health_status"] = "missing"
            item["health_summary"] = item.get("health_summary") or f"未找到本机命令：{item['command']}"
        item["healthy_for_auto"] = bool(item["enabled"] and item.get("health_status") not in UNHEALTHY_STATUSES)
        m_caps = detect_custom_cli_model_capabilities(item, resolved_bin=resolved)
        item["model_capabilities"] = {
            "model": bool(m_caps.get("model")),
            "efforts": list(m_caps.get("efforts") or []),
            "speeds": list(m_caps.get("speeds") or []),
            "context_windows": list(m_caps.get("context_windows") or []),
        }
        item["capabilities"] = dict(item["model_capabilities"])
        item["supports_model_select"] = bool(m_caps.get("model"))
        item["supports_model_refresh"] = bool(m_caps.get("supports_refresh") and resolved)
        cur_params = providers.cli_agent_params(aid, db=db, cfg=loaded)
        cur_model = str(cur_params.get("model") or "").strip()
        item["model"] = cur_model
        item["effort"] = str(cur_params.get("effort") or "").strip()
        item["speed"] = str(cur_params.get("speed") or "").strip()
        item["context_window"] = str(cur_params.get("context_window") or "").strip()
        local_def = local_default_model_for_custom_cli(item) if resolved else ""
        item["local_default_model"] = local_def
        cached_entry = _CUSTOM_CLI_MODELS_CACHE.get(aid)
        if cached_entry and cached_entry[1]:
            item_models = [dict(x) for x in cached_entry[1]]
        elif aid in persisted_models and persisted_models[aid].get("models") and (
            not str(persisted_models[aid].get("exe") or "").strip()
            or not resolved
            or str(persisted_models[aid].get("exe") or "").strip() == resolved
        ):
            item_models = [dict(x) for x in persisted_models[aid]["models"]]
        elif item.get("slug") == "hermes" and resolved:
            item_models = _hermes_local_models_and_default()[0]
        else:
            item_models = []
        if local_def and not any(m.get("id") == local_def for m in item_models):
            item_models.insert(0, {"id": local_def, "label": local_def})
        if cur_model and not any(m.get("id") == cur_model for m in item_models):
            item_models.insert(0, {"id": cur_model, "label": cur_model})
        item["models"] = item_models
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
    clear_runtime_caches()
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
    clear_runtime_caches()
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
    clear_runtime_caches()
    return norm


def delete_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> None:
    from . import providers

    aid = str(agent_id or "").strip().lower()
    cfg = providers._load_config(db)
    raw_map = dict(cfg.get("custom_agents") or {})
    raw_map.pop(aid, None)
    cfg["custom_agents"] = raw_map
    providers._save_config(db, cfg)
    clear_runtime_caches()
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


def _probe_chat_auth_required(base_url: str, timeout: float = 0.7) -> bool | None:
    """Zero-inference auth probe on /chat/completions: True=requires key, False=open, None=inconclusive."""
    try:
        req = urllib.request.Request(
            f"{base_url.rstrip('/')}/chat/completions",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout):
            return False
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return True
        if exc.code in (400, 404, 422):
            return False
        return None
    except Exception:
        return None


def _find_listening_ports_for_process(patterns: tuple[str, ...]) -> list[tuple[str, int]]:
    """Safely find local TCP LISTEN (host, port) pairs owned by processes matching patterns."""
    if not patterns:
        return []
    compiled = [re.compile(p, re.I) for p in patterns]
    my_pid = os.getpid()
    pids: list[str] = []
    try:
        ps_out = subprocess.run(
            ["ps", "-ax", "-o", "pid=,args="],
            capture_output=True,
            text=True,
            timeout=0.8,
            check=False,
            shell=False,
        ).stdout or ""
    except Exception:
        return []
    for line in ps_out.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) < 2 or not parts[0].isdigit():
            continue
        pid_int = int(parts[0])
        if pid_int == my_pid:
            continue
        cmdline = parts[1]
        if any(rx.search(cmdline) for rx in compiled):
            pids.append(str(pid_int))
    if not pids:
        return []
    try:
        lsof_out = subprocess.run(
            ["lsof", "-nP", "-a", "-iTCP", "-sTCP:LISTEN", "-p", ",".join(pids[:12])],
            capture_output=True,
            text=True,
            timeout=0.8,
            check=False,
            shell=False,
        ).stdout or ""
    except Exception:
        return []
    found: list[tuple[str, int]] = []
    seen: set[tuple[str, int]] = set()
    for line in lsof_out.splitlines():
        m = re.search(r"\bTCP\s+(\[[^\]]+\]|[^:\s]+):(\d+)\s+\(LISTEN\)", line)
        if not m:
            continue
        raw_h = m.group(1).strip()
        try:
            pnum = int(m.group(2))
        except ValueError:
            continue
        if pnum <= 0 or pnum > 65535 or pnum == 8765:
            continue
        norm_h = "127.0.0.1" if raw_h in ("*", "0.0.0.0", "[::]", "::", "localhost", "[::1]", "::1") else raw_h.strip("[]")
        pair = (norm_h, pnum)
        if pair not in seen:
            seen.add(pair)
            found.append(pair)
    return found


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
    candidates: list[tuple[str, int]] = [(host, port)]
    for live_pair in _find_listening_ports_for_process((r"(?:^|/|\s)omlx(?:-server|\s+serve)(?:\s|$)",)):
        if live_pair not in candidates:
            candidates.append(live_pair)

    base_url = f"http://{host}:{port}/v1"
    status = "down"
    data = None
    active_port = port
    for cand_host, cand_port in candidates:
        cand_url = f"http://{cand_host}:{cand_port}/v1"
        c_status, c_data = _probe_http_endpoint(f"{cand_url}/models", timeout=0.9)
        if c_status in ("ok", "auth"):
            base_url = cand_url
            status = c_status
            data = c_data
            active_port = cand_port
            break

    running = status in ("ok", "auth")
    if status == "auth":
        auth_required = True
    elif status == "ok" and auth_required:
        live_auth = _probe_chat_auth_required(base_url, timeout=0.7)
        if live_auth is False:
            auth_required = False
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
        "detected_port": active_port,
        "configured_port": port,
    }


def scan_local_model_runtimes_unlocked() -> list[dict]:
    """Fast read-only discovery of local model inference servers (oMLX, Ollama, LM Studio)."""
    if (os.getenv("APLIOT_DISABLE_HOST_AGENT_SCAN") or "").strip().lower() in ("1", "true", "yes", "on"):
        return []
    local_models: list[dict] = []

    omlx_info = _probe_omlx_runtime()
    if omlx_info:
        local_models.append(omlx_info)

    ollama_cands: list[tuple[str, int]] = [("127.0.0.1", 11434)]
    ollama_base = "http://127.0.0.1:11434/v1"
    ollama_status = "down"
    ollama_data = None
    for oh, op in ollama_cands:
        st, dt = _probe_http_endpoint(f"http://{oh}:{op}/api/tags", timeout=0.9)
        if st == "ok":
            ollama_status, ollama_data, ollama_base = st, dt, f"http://{oh}:{op}/v1"
            break
    if ollama_status != "ok":
        for oh, op in _find_listening_ports_for_process((r"(?:^|/|\s)ollama(?:\s+serve)?(?:\s|$)",)):
            if (oh, op) in ollama_cands:
                continue
            st, dt = _probe_http_endpoint(f"http://{oh}:{op}/api/tags", timeout=0.9)
            if st == "ok":
                ollama_status, ollama_data, ollama_base = st, dt, f"http://{oh}:{op}/v1"
                break
    ollama_names: list[str] = []
    if isinstance(ollama_data, dict) and isinstance(ollama_data.get("models"), list):
        ollama_names = [str(m.get("name") or "").strip() for m in ollama_data["models"] if isinstance(m, dict) and m.get("name")]
    ollama_installed = bool(_resolve_command("ollama") or Path("/Applications/Ollama.app").exists())
    ollama_running = ollama_status == "ok"
    if ollama_running or ollama_installed:
        local_models.append({
            "preset": "ollama",
            "label": "本机 Ollama",
            "base_url": ollama_base,
            "protocol": "openai",
            "models": ollama_names[:40],
            "installed": True,
            "running": ollama_running,
            "auth_required": False,
            "key_optional": True,
        })

    lms_base = "http://127.0.0.1:1234/v1"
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
            "base_url": lms_base,
            "protocol": "openai",
            "models": lms_names[:40],
            "installed": True,
            "running": lms_running,
            "auth_required": lms_status == "auth",
            "key_optional": lms_status != "auth",
        })

    # Sort running runtimes (with discovered models first) ahead of stopped ones
    local_models.sort(key=lambda m: (0 if m.get("running") else 1, 0 if m.get("models") else 1))
    return local_models


def resolve_preset_command(spec: dict) -> tuple[str, str]:
    command = spec["command"]
    if spec["slug"] == "cursor_agent":
        # Several tools install a generic "agent"; only attribute branded targets to Cursor.
        agent = _resolve_command("agent")
        if agent and "cursor-agent" in Path(os.path.realpath(agent)).parts:
            return "agent", agent
    return command, _resolve_command(command)


def discover_cli_presets(existing: dict[str, dict] | None = None) -> list[dict]:
    """Look up supported executables without invoking them."""
    if (os.getenv("APLIOT_DISABLE_HOST_AGENT_SCAN") or "").strip().lower() in ("1", "true", "yes", "on"):
        return []
    existing_map = existing if isinstance(existing, dict) else {}
    found_agents: list[dict] = []
    for spec in KNOWN_CLI_PROBES:
        aid = f"{CUSTOM_AGENT_PREFIX}{spec['slug']}"
        command, resolved = resolve_preset_command(spec)
        found_agents.append({
            **spec,
            "command": command,
            "id": aid,
            "installed": bool(resolved),
            "resolved_bin": resolved,
            "version": "",
            "already_added": aid in existing_map,
            "enabled": bool(existing_map.get(aid, {}).get("enabled")),
            "status": existing_map.get(aid, {}).get("status", "discovered"),
        })

    return found_agents


def scan_local_agent_candidates_unlocked(existing: dict[str, dict] | None = None) -> dict:
    if (os.getenv("APLIOT_DISABLE_HOST_AGENT_SCAN") or "").strip().lower() in ("1", "true", "yes", "on"):
        return {"agents": [], "local_models": [], "env_hints": []}
    found_agents = discover_cli_presets(existing)
    local_models = scan_local_model_runtimes_unlocked()
    return {"agents": found_agents, "local_models": local_models, "env_hints": []}


def scan_local_agent_candidates(db) -> dict:
    """Safe read-only discovery of installed external CLI agents and local model services."""
    existing = {a["id"]: a for a in list_custom_agents(db)}
    return scan_local_agent_candidates_unlocked(existing)


def _find_host_cli_candidates(keyword: str, *, limit: int = 6) -> list[dict]:
    """Search PATH + fallback bin dirs for executable filenames matching a short keyword."""
    needle = re.sub(r"[^a-z0-9._-]+", "", str(keyword or "").strip().lower())
    if len(needle) < 2:
        return []
    search_dirs: list[Path] = []
    seen_dirs: set[str] = set()
    for p_entry in (os.getenv("PATH") or "").split(os.pathsep):
        if not p_entry:
            continue
        p = Path(p_entry)
        key = str(p)
        if key not in seen_dirs:
            seen_dirs.add(key)
            search_dirs.append(p)
    for p in _cli_fallback_dirs():
        key = str(p)
        if key not in seen_dirs:
            seen_dirs.add(key)
            search_dirs.append(p)

    exact: list[dict] = []
    prefix: list[dict] = []
    contains: list[dict] = []
    seen_names: set[str] = set()
    for d in search_dirs:
        try:
            if not d.is_dir():
                continue
            for child in d.iterdir():
                nm = child.name
                low = nm.lower()
                if nm in seen_names or nm.startswith("."):
                    continue
                if needle not in low:
                    continue
                try:
                    if not (child.is_file() and os.access(child, os.X_OK)):
                        continue
                except OSError:
                    continue
                seen_names.add(nm)
                rec = {"command": nm, "resolved_bin": str(child)}
                if low == needle:
                    exact.append(rec)
                elif low.startswith(needle):
                    prefix.append(rec)
                else:
                    contains.append(rec)
        except OSError:
            continue
    ordered = exact + sorted(prefix, key=lambda x: (len(x["command"]), x["command"])) + sorted(contains, key=lambda x: (len(x["command"]), x["command"]))
    return ordered[:limit]


def _human_cli_name(raw_cmd: str) -> str:
    stem = Path(str(raw_cmd or "")).name
    stem = re.sub(r"\.(?:sh|py|js|mjs|cjs|ts|exe|bin)$", "", stem, flags=re.I)
    parts = [p for p in re.split(r"[-_.\s]+", stem) if p]
    while len(parts) > 1 and parts[-1].lower() in ("cli", "agent"):
        parts.pop()
    if not parts:
        return "Custom"
    titled = " ".join(p.upper() if p.lower() in ("ai", "cli", "llm", "mcp", "pi") else p.capitalize() for p in parts)
    return titled[:40]


def _parse_cli_help_invocation(help_text: str) -> tuple[str, list[str], list[str], str, bool]:
    """Infer (prompt_mode, args, capabilities, description, parsed_confident) from `--help` text."""
    cleaned = strip_ansi_text(help_text)
    low = cleaned.lower()

    prompt_mode = "arg"
    args = ["-p", "{prompt}"]
    confident = False

    if re.search(r"--message-file\b", low):
        prompt_mode = "file"
        args = ["--message-file", "{prompt_file}"]
        confident = True
    elif re.search(r"--instructions\b", low):
        prompt_mode = "file"
        args = ["--instructions", "{prompt_file}"]
        confident = True
    elif re.search(r"--prompt-file\b", low):
        prompt_mode = "file"
        args = ["--prompt-file", "{prompt_file}"]
        confident = True
    elif re.search(r"(?:^|[\s,|])-p\b|--print\b", low):
        prompt_mode = "arg"
        args = ["--print", "{prompt}"] if ("--print" in low and not re.search(r"(?:^|[\s,|])-p\b", low)) else ["-p", "{prompt}"]
        confident = True
    elif re.search(r"--prompt\b", low):
        prompt_mode = "arg"
        args = ["--prompt", "{prompt}"]
        confident = True
    elif re.search(r"--message\b", low):
        prompt_mode = "arg"
        args = ["--message", "{prompt}"]
        confident = True
    elif re.search(r"(?:^|\n)\s{1,8}(exec|run|ask|chat)\s{2,}", low):
        m_sub = re.search(r"(?:^|\n)\s{1,8}(exec|run|ask|chat)\s{2,}", low)
        sub = m_sub.group(1) if m_sub else "run"
        prompt_mode = "arg"
        args = [sub, "{prompt}"]
        confident = True
    elif re.search(r"--stdin\b|\bstdin\b", low):
        prompt_mode = "stdin"
        args = []
        confident = True

    caps: list[str] = []
    if any(k in low for k in ("code", "coding", "repo", "git", "diff", "edit", "refactor", "file", "shell", "command", "tool")):
        caps.append("code")
    if any(k in low for k in ("browser", "web", "playwright", "chrome", "url", "scrape")):
        caps.append("browser")
    if any(k in low for k in ("image", "vision", "screenshot", "photo", "multimodal")):
        caps.append("vision")
    if any(k in low for k in ("quick", "fast", "ask", "chat", "summar")):
        caps.append("quick")
    if "analysis" not in caps:
        caps.append("analysis")
    if "code" not in caps:
        caps.insert(0, "code")

    desc = ""
    for raw_ln in cleaned.splitlines()[:14]:
        ln = raw_ln.strip()
        if not ln or len(ln) < 6:
            continue
        l_low = ln.lower()
        if l_low.startswith(("usage:", "options:", "commands:", "arguments:", "flags:", "-", "http://", "https://")):
            continue
        if re.fullmatch(r"[\w./-]+\s+v?\d+\.\d+[\w.-]*", ln):
            continue
        desc = ln[:90]
        break
    if not desc:
        desc = "本机自定义命令行 Agent"
    return prompt_mode, args, caps[:4], desc, confident


def infer_custom_cli_unlocked(keyword: str, existing: dict[str, dict] | None = None) -> dict:
    """Infer a complete custom CLI agent manifest from a single keyword without holding DB locks."""
    raw = str(keyword or "").strip()
    if not raw:
        raise Problem("请输入 CLI 关键字或命令名（如 aider / kimi / goose）", 400)
    if SHELL_META_RE.search(raw):
        raise Problem("关键字不能包含特殊 Shell 元字符（;|&`$<>）", 400)

    try:
        tokens = shlex.split(raw)
    except ValueError:
        tokens = raw.split()
    cmd_token = (tokens[0] if tokens else raw).strip()
    low_raw = raw.lower()
    low_tok = cmd_token.lower()
    existing_map = existing if isinstance(existing, dict) else {}

    # 0. Recognize Veeco's first-class built-in CLIs first so users never wrap Codex/Claude/AGY/Gemini in a generic `-p` stub
    stripped_raw = re.sub(r"\s+(?:agent\s+cli|cli\s+agent|agent|cli|code)$", "", low_raw).strip()
    builtin_specs = (
        ("codex", "Codex", "codex", ("codex", "openai codex"), "Veeco 原生一级支持引擎（内置流式对话、模型/思考深度切换与工作区联动），直接开启即可。"),
        ("claude", "Claude Code", "claude", ("claude", "claude-code", "claudecode"), "Veeco 原生一级支持引擎（复用本机 Claude Code 登录态与流式输出），直接开启即可。"),
        ("antigravity", "Antigravity", "agy", ("agy", "antigravity", "google antigravity"), "Veeco 原生一级支持引擎（支持桌面操控与专属浏览器任务），直接开启即可。"),
        ("gemini", "Gemini", "gemini", ("gemini", "gemini-cli", "@google/gemini-cli"), "Veeco 原生一级支持引擎（复用本机 Gemini CLI），直接开启即可。"),
    )
    base_tok = os.path.basename(low_tok)
    for bid, bname, bexe, aliases, bdesc in builtin_specs:
        if low_tok in aliases or base_tok in aliases or low_raw in aliases or stripped_raw in aliases:
            from . import providers

            resolved_bin = providers._find_cli_binary(bexe) or ""
            version = ""
            if resolved_bin:
                try:
                    vres = subprocess.run([resolved_bin, "--version"], capture_output=True, text=True, timeout=2, check=False, shell=False)
                    vlines = strip_ansi_text((vres.stdout or "") or (vres.stderr or "")).splitlines()
                    if vlines:
                        version = vlines[0][:80]
                except Exception:
                    version = ""
            return {
                "ok": True,
                "keyword": raw,
                "matched_source": "builtin_native",
                "is_builtin": True,
                "builtin_id": bid,
                "installed": bool(resolved_bin),
                "resolved_bin": resolved_bin,
                "version": version,
                "already_added": True,
                "candidates": [],
                "draft": {
                    "id": bid,
                    "slug": bid,
                    "name": bname,
                    "command": bexe,
                    "args": [],
                    "prompt_mode": "native",
                    "capabilities": ["code", "analysis"],
                    "description": bdesc,
                    "source": "builtin",
                },
                "hint": bdesc if resolved_bin else f"「{bname}」是 Veeco 原生支持引擎，但本机 PATH 暂未检测到 `{bexe}`，安装后即可一键开启。",
            }

    # 1. Check built-in ecosystem presets (exact match first, then fuzzy name/slug/command match)
    preset = None
    for spec in KNOWN_CLI_PROBES:
        cursor_alias = low_tok == "agent" and spec["slug"] == "cursor_agent" and resolve_preset_command(spec)[0] == "agent"
        if cursor_alias or low_tok in (spec["slug"], spec["command"]) or spec["name"].lower() in (low_raw, stripped_raw):
            preset = spec
            break
    if preset is None and len(low_raw) >= 2 and os.sep not in raw:
        for spec in KNOWN_CLI_PROBES:
            if (
                low_raw in spec["slug"].lower()
                or low_raw in spec["command"].lower()
                or low_raw in spec["name"].lower()
                or (len(stripped_raw) >= 2 and stripped_raw in spec["name"].lower())
            ):
                preset = spec
                break

    if preset is not None:
        command, resolved = resolve_preset_command(preset)
        version = ""
        if resolved:
            try:
                vres = subprocess.run([resolved, "--version"], capture_output=True, text=True, timeout=2, check=False, shell=False)
                vlines = strip_ansi_text((vres.stdout or "") or (vres.stderr or "")).splitlines()
                if vlines:
                    version = vlines[0][:80]
            except Exception:
                version = ""
        aid = f"{CUSTOM_AGENT_PREFIX}{preset['slug']}"
        return {
            "ok": True,
            "keyword": raw,
            "matched_source": "preset",
            "installed": bool(resolved),
            "resolved_bin": resolved,
            "version": version,
            "already_added": aid in existing_map,
            "candidates": [],
            "draft": {
                "id": aid,
                "slug": preset["slug"],
                "name": preset["name"],
                "command": command,
                "args": list(preset["args"]),
                "prompt_mode": preset["prompt_mode"],
                "capabilities": list(preset["capabilities"]),
                "description": preset["description"],
                "source": "manual",
            },
            "hint": "已匹配 Veeco 内置适配模板，可直接保存并启用。" if resolved else f"已匹配内置模板「{preset['name']}」，但本机 PATH 暂未找到 `{preset['command']}`。",
        }

    # 2. Resolve directly or fuzzy-search host PATH / fallback bin dirs
    resolved = _resolve_command(cmd_token)
    chosen_cmd = cmd_token
    candidates: list[dict] = []
    if not resolved and os.sep not in cmd_token:
        candidates = _find_host_cli_candidates(cmd_token, limit=6)
        if candidates:
            chosen_cmd = candidates[0]["command"]
            resolved = candidates[0]["resolved_bin"]

    slug = _clean_slug(Path(chosen_cmd).stem) or "custom_cli"
    aid = f"{CUSTOM_AGENT_PREFIX}{slug}"
    name = _human_cli_name(chosen_cmd)
    version = ""
    help_text = ""

    if resolved:
        try:
            vres = subprocess.run([resolved, "--version"], capture_output=True, text=True, timeout=2, check=False, shell=False)
            vlines = strip_ansi_text((vres.stdout or "") or (vres.stderr or "")).splitlines()
            if vlines:
                version = vlines[0][:80]
        except Exception:
            version = ""
        try:
            hres = subprocess.run([resolved, "--help"], capture_output=True, text=True, timeout=3, check=False, shell=False)
            help_text = ((hres.stdout or "") + "\n" + (hres.stderr or "")).strip()[:6000]
        except Exception:
            help_text = ""

        prompt_mode, args, caps, desc, confident = _parse_cli_help_invocation(help_text)
        return {
            "ok": True,
            "keyword": raw,
            "matched_source": "help_parsed" if confident else "fallback",
            "installed": True,
            "resolved_bin": resolved,
            "version": version,
            "already_added": aid in existing_map,
            "candidates": candidates if len(candidates) > 1 else [],
            "draft": {
                "id": aid,
                "slug": slug,
                "name": name,
                "command": chosen_cmd,
                "args": args,
                "prompt_mode": prompt_mode,
                "capabilities": caps,
                "description": desc,
                "source": "manual",
            },
            "hint": (
                "已自动探测可执行文件并解析 --help 生成调用参数，可直接保存并启用。"
                if confident
                else "已在本机找到该命令，但未从 --help 识别出固定参数；已填通用模板 -p {prompt}，必要时可展开下方高级参数微调。"
            ),
        }

    return {
        "ok": True,
        "keyword": raw,
        "matched_source": "not_found",
        "installed": False,
        "resolved_bin": "",
        "version": "",
        "already_added": aid in existing_map,
        "candidates": [],
        "draft": {
            "id": aid,
            "slug": slug,
            "name": name,
            "command": chosen_cmd,
            "args": ["-p", "{prompt}"],
            "prompt_mode": "arg",
            "capabilities": ["code", "analysis"],
            "description": "本机自定义命令行 Agent",
            "source": "manual",
        },
        "hint": f"本机暂未找到命令「{chosen_cmd}」；可输入绝对路径、确认已安装，或点下方「派内置 Agent 帮我找」。",
    }


def infer_custom_cli(db, keyword: str) -> dict:
    existing = {a["id"]: a for a in list_custom_agents(db)}
    return infer_custom_cli_unlocked(keyword, existing)


def _is_cursor_agent_manifest(manifest: dict) -> bool:
    slug = str(manifest.get("slug") or "").strip().lower()
    cmd_base = Path(str(manifest.get("command") or "")).name.lower()
    return slug == "cursor_agent" or cmd_base in ("cursor-agent", "cursor_agent")


def _normalize_headless_cli_args(manifest: dict, args: list[str]) -> list[str]:
    out = [str(x) for x in (args or [])]
    if _is_cursor_agent_manifest(manifest):
        has_print = any(tok in ("-p", "--print") for tok in out)
        has_trust = "--trust" in out
        if has_print and not has_trust:
            idx = next((i for i, tok in enumerate(out) if tok in ("-p", "--print")), 0)
            out.insert(idx + 1, "--trust")
    return out


def _opencode_run_flags(exe: str) -> dict[str, bool]:
    """Detect supported `opencode run` flags across v1 and v2 CLI binaries."""
    empty = {
        "auto": False,
        "archived": False,
        "agent": False,
        "format_json": False,
        "hash_variant": False,
        "variant_flag": False,
    }
    if not exe:
        return empty
    try:
        st = Path(exe).stat()
        mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)))
    except OSError:
        mtime_ns = 0
    cache_key = (exe, mtime_ns)
    cached = _OPENCODE_RUN_FLAGS_CACHE.get(cache_key)
    if cached is not None:
        return dict(cached)
    flags = dict(empty)
    ok = False
    try:
        r = subprocess.run(
            [exe, "run", "--help"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=6.0,
            check=False,
            shell=False,
        )
        low = strip_ansi_text((r.stdout or "") + "\n" + (r.stderr or "")).lower()
        flags["auto"] = "--auto" in low
        flags["archived"] = "--archived" in low
        flags["agent"] = "--agent" in low
        flags["format_json"] = "--format" in low and "json" in low
        flags["hash_variant"] = "#variant" in low
        flags["variant_flag"] = "--variant" in low
        ok = r.returncode == 0 and bool(low)
    except Exception:
        ok = False
    if ok:
        _OPENCODE_RUN_FLAGS_CACHE[cache_key] = dict(flags)
    return flags


def _parse_opencode_json_events(raw_stdout: str) -> tuple[str, str, bool]:
    """Parse OpenCode `--format json` JSONL output into `(text, error_msg, saw_json)`."""
    text_parts: list[str] = []
    error_msg = ""
    saw_json = False
    for ln in str(raw_stdout or "").splitlines():
        s = ln.strip()
        if not s or not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
        except ValueError:
            continue
        if not isinstance(obj, dict) or "type" not in obj:
            continue
        saw_json = True
        ev_type = obj.get("type")
        if ev_type == "text":
            part = obj.get("part")
            txt = part.get("text") if isinstance(part, dict) else obj.get("text")
            if isinstance(txt, str) and txt:
                text_parts.append(txt)
        elif ev_type == "error":
            err_obj = obj.get("error")
            if isinstance(err_obj, dict):
                data_obj = err_obj.get("data")
                msg = (
                    (data_obj.get("message") if isinstance(data_obj, dict) else "")
                    or err_obj.get("message")
                    or err_obj.get("name")
                    or ""
                )
            else:
                msg = str(err_obj or "")
            if str(msg).strip():
                error_msg = str(msg).strip()
    return ("\n".join(text_parts).strip(), error_msg.strip(), saw_json)


def _inject_custom_cli_model_args(manifest: dict, args: list[str], model_params: dict | None) -> list[str]:
    base_args = _normalize_headless_cli_args(manifest, args)
    if not isinstance(model_params, dict):
        return base_args
    model = str(model_params.get("model") or "").strip()
    effort = str(model_params.get("effort") or "").strip().lower()
    speed = str(model_params.get("speed") or "").strip().lower()
    ctx_win = str(model_params.get("context_window") or "").strip().lower()
    if not (model or effort or speed or ctx_win):
        return base_args
    if any(SHELL_META_RE.search(v) for v in (model, effort, speed, ctx_win) if v):
        return base_args

    slug = str(manifest.get("slug") or "").strip().lower()
    out = list(base_args)
    has_model_flag = any(tok in ("-m", "--model") or tok.startswith("--model=") for tok in out)
    has_think_flag = any(tok in ("--thinking", "--effort", "--reasoning-effort") for tok in out)

    if slug == "cursor_agent":
        if model and not has_model_flag:
            opts: list[str] = []
            if ctx_win:
                opts.append(f"context={ctx_win}")
            if effort:
                opts.append(f"effort={effort}")
            if speed == "fast":
                opts.append("fast=true")
            m_val = f"{model}[{','.join(opts)}]" if opts else model
            out = ["--model", m_val, *out]
        return out
    if slug == "pi":
        prefix: list[str] = []
        if model and not has_model_flag:
            prefix.extend(["--model", model])
        if effort and not has_think_flag:
            prefix.extend(["--thinking", effort])
        return [*prefix, *out]
    if slug == "opencode":
        if not effort:
            if model and not has_model_flag:
                if out and out[0] == "run":
                    return [out[0], "-m", model, *out[1:]]
                return ["-m", model, *out]
            return out
        exe = str(manifest.get("resolved_bin") or "") or _resolve_command(str(manifest.get("command") or ""))
        oc_flags = _opencode_run_flags(exe) if exe else {}
        inject: list[str] = []
        if model and not has_model_flag:
            if oc_flags.get("variant_flag") and not oc_flags.get("hash_variant"):
                inject.extend(["-m", model, "--variant", effort])
            else:
                m_val = model if "#" in model else f"{model}#{effort}"
                inject.extend(["-m", m_val])
        elif not model and not has_think_flag and "--variant" not in out and oc_flags.get("variant_flag"):
            inject.extend(["--variant", effort])
        if not inject:
            return out
        if out and out[0] == "run":
            return [out[0], *inject, *out[1:]]
        return [*inject, *out]
    if slug == "hermes":
        if model and not has_model_flag:
            return ["-m", model, *out]
        return out
    if slug == "openclaw":
        if effort and not has_think_flag:
            if out and out[0] == "agent":
                return [out[0], "--thinking", effort, *out[1:]]
            return ["--thinking", effort, *out]
        return out

    m_caps = detect_custom_cli_model_capabilities(manifest)
    if model and m_caps.get("model") and not has_model_flag:
        return ["--model", model, *out]
    return out


def run_custom_cli_agent(
    manifest: dict,
    prompt: str,
    cwd: str | Path,
    timeout: int = 300,
    *,
    model_params: dict | None = None,
    trust_workspace: bool = False,
    readonly: bool = False,
    ephemeral: bool = False,
) -> str:
    cmd = _resolve_command(str(manifest.get("command") or ""))
    if not cmd:
        raise Problem(f"自定义 Agent「{manifest.get('name') or manifest.get('id')}」命令未就绪：{manifest.get('command')}", 409)
    mode = str(manifest.get("prompt_mode") or "stdin").strip().lower()
    raw_args = _inject_custom_cli_model_args(manifest, list(manifest.get("args") or []), model_params)
    slug = str(manifest.get("slug") or "").strip().lower()
    if not slug and str(manifest.get("id") or "").startswith(CUSTOM_AGENT_PREFIX):
        slug = str(manifest["id"])[len(CUSTOM_AGENT_PREFIX):].strip().lower()
    if slug == "cursor_agent":
        if readonly and "--mode" not in raw_args and "--plan" not in raw_args and not any(t.startswith("--mode=") for t in raw_args):
            raw_args = ["--mode", "ask", *raw_args]
        if trust_workspace and not any(t in ("--trust", "--yolo", "-f", "--force") for t in raw_args):
            raw_args = ["--trust", *raw_args]
    use_opencode_json = False
    if slug == "opencode":
        oc_flags = _opencode_run_flags(cmd)
        oc_extra: list[str] = []
        if ephemeral and oc_flags.get("archived") and "--archived" not in raw_args:
            oc_extra.append("--archived")
        if readonly and oc_flags.get("agent") and "--agent" not in raw_args and not any(t.startswith("--agent=") for t in raw_args):
            oc_extra.extend(["--agent", "plan"])
        if trust_workspace and not readonly and oc_flags.get("auto") and "--auto" not in raw_args:
            oc_extra.append("--auto")
        if oc_flags.get("format_json") and "--format" not in raw_args and not any(t.startswith("--format=") for t in raw_args):
            oc_extra.extend(["--format", "json"])
            use_opencode_json = True
        if oc_extra:
            if raw_args and raw_args[0] == "run":
                raw_args = [raw_args[0], *oc_extra, *raw_args[1:]]
            else:
                raw_args = [*oc_extra, *raw_args]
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
            env=_cli_subprocess_env(),
            input=prompt if mode == "stdin" else None,
            stdin=None if mode == "stdin" else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            shell=False,
        )
        out = (res.stdout or "").strip()
        err = (res.stderr or "").strip()
        label = str(manifest.get("name") or manifest.get("id") or "Agent")
        if slug == "opencode":
            if use_opencode_json and out:
                parsed_text, parsed_err, saw_json = _parse_opencode_json_events(out)
                if parsed_err and (res.returncode != 0 or not parsed_text):
                    raise Problem(f"{label} 执行失败 ({res.returncode}): {strip_ansi_text(parsed_err)[:360]}", 500)
                if saw_json:
                    if res.returncode != 0 and not parsed_text:
                        raise Problem(f"{label} 执行失败 ({res.returncode}): {strip_ansi_text(err or out or '无输出')[:360]}", 500)
                    return parsed_text
            if res.returncode != 0:
                clean_err = strip_ansi_text(err or out or "无输出")
                raise Problem(f"{label} 执行失败 ({res.returncode}): {clean_err[:360]}", 500)
            return out or strip_ansi_text(err)
        if res.returncode != 0 and not out:
            clean_err = strip_ansi_text(err or "无输出")
            raise Problem(f"{label} 执行失败 ({res.returncode}): {clean_err[:360]}", 500)
        return out or strip_ansi_text(err)
    except subprocess.TimeoutExpired as exc:
        raise Problem(f"{manifest.get('name') or manifest.get('id')} 执行超时", 504) from exc
    finally:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass


def _probe_single_manifest(manifest: dict, timeout: int = 15) -> dict:
    t0 = time.monotonic()
    if _is_cursor_agent_manifest(manifest):
        cmd = _resolve_command(str(manifest.get("command") or ""))
        label = str(manifest.get("name") or manifest.get("id") or "Cursor")
        if not cmd:
            diag = diagnose_custom_agent_error(f"未找到本机命令：{manifest.get('command')}", manifest)
            return {"ok": False, "ms": 0, "preview": "", "error": diag["last_error"], **diag}
        try:
            st = subprocess.run(
                [cmd, "status"],
                env=_cli_subprocess_env(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=min(timeout, 10),
                check=False,
                shell=False,
            )
            st_out = strip_ansi_text((st.stdout or "").strip())
            st_err = strip_ansi_text((st.stderr or "").strip())
            combined = f"{st_out}\n{st_err}".strip()
            low = combined.lower()
            if st.returncode != 0 or any(k in low for k in ("not logged in", "authentication required", "please run", "unauthorized")):
                ms = int((time.monotonic() - t0) * 1000)
                diag = diagnose_custom_agent_error(combined or f"{label} 尚未登录", manifest)
                return {"ok": False, "ms": ms, "preview": "", "error": diag["last_error"], **diag}
            models = discover_custom_cli_models(manifest, force_refresh=True)
            ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": True,
                "ms": ms,
                "preview": (st_out or "Logged in")[:200],
                "error": "",
                "health_status": "healthy",
                "health_summary": "",
                "fix_kind": "",
                "fix_label": "",
                "fix_command": "",
                "env_key_hint": "",
                "discovered_models": models,
            }
        except subprocess.TimeoutExpired:
            ms = int((time.monotonic() - t0) * 1000)
            diag = diagnose_custom_agent_error(f"{label} 状态检查超时", manifest)
            return {"ok": False, "ms": ms, "preview": "", "error": diag["last_error"], **diag}
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            diag = diagnose_custom_agent_error(str(exc), manifest)
            return {"ok": False, "ms": ms, "preview": "", "error": diag["last_error"], **diag}
    with tempfile.TemporaryDirectory(prefix="veeco-cli-test-") as td:
        try:
            probe_model_params = {
                k: str(manifest.get(k) or "").strip()
                for k in ("model", "effort", "speed", "context_window")
                if str(manifest.get(k) or "").strip()
            } or None
            out = run_custom_cli_agent(
                manifest, "Reply with OK in one line.", td,
                timeout=timeout, model_params=probe_model_params, trust_workspace=True, readonly=True, ephemeral=True,
            )
            ms = int((time.monotonic() - t0) * 1000)
            clean_out = strip_ansi_text(out)
            res_payload: dict = {
                "ok": True,
                "ms": ms,
                "preview": clean_out[:200],
                "error": "",
                "health_status": "healthy",
                "health_summary": "",
                "fix_kind": "",
                "fix_label": "",
                "fix_command": "",
                "env_key_hint": "",
            }
            slug = str(manifest.get("slug") or "").strip().lower()
            if not slug and str(manifest.get("id") or "").startswith(CUSTOM_AGENT_PREFIX):
                slug = str(manifest["id"])[len(CUSTOM_AGENT_PREFIX):].strip().lower()
            if CUSTOM_CLI_MODEL_CAPABILITIES.get(slug, {}).get("supports_refresh"):
                resolved_bin = str(manifest.get("resolved_bin") or "") or _resolve_command(str(manifest.get("command") or ""))
                if resolved_bin:
                    disc_models = discover_custom_cli_models({**manifest, "resolved_bin": resolved_bin}, force_refresh=True)
                    res_payload["discovered_models"] = disc_models
                    res_payload["resolved_bin"] = resolved_bin
            return res_payload
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            diag = diagnose_custom_agent_error(str(exc), manifest)
            return {
                "ok": False,
                "ms": ms,
                "preview": "",
                "error": diag["last_error"],
                **diag,
            }


def _apply_probe_result_to_raw(entry: dict, res: dict, ts: int) -> None:
    entry["last_checked_at"] = ts
    entry["last_latency_ms"] = int(res.get("ms") or 0)
    if res.get("ok"):
        entry["verified_at"] = ts
        entry["health_status"] = "healthy"
        entry["health_summary"] = ""
        entry["last_error"] = ""
        entry["fix_kind"] = ""
        entry["fix_label"] = ""
        entry["fix_command"] = ""
        entry["env_key_hint"] = ""
    else:
        entry["verified_at"] = 0
        entry["health_status"] = str(res.get("health_status") or "error")
        entry["health_summary"] = str(res.get("health_summary") or "")[:120]
        entry["last_error"] = str(res.get("last_error") or res.get("error") or "")[:260]
        entry["fix_kind"] = str(res.get("fix_kind") or "")
        entry["fix_label"] = str(res.get("fix_label") or "")[:24]
        entry["fix_command"] = str(res.get("fix_command") or "")[:160]
        entry["env_key_hint"] = str(res.get("env_key_hint") or "")[:48]


BUILTIN_CLI_IDS = ("codex", "claude", "antigravity", "gemini")


def _prepare_codex_probe_home(base_dir: str, explicit_model: str = "") -> str:
    """Create a minimal isolated CODEX_HOME for fast health checks without booting user MCP servers or hooks."""
    probe_home = Path(base_dir) / ".codex_probe_home"
    probe_home.mkdir(parents=True, exist_ok=True)
    raw_home = (os.getenv("CODEX_HOME") or "").strip()
    src_home = Path(raw_home).expanduser() if raw_home else (Path.home() / ".codex")
    for fname in ("auth.json", "models_cache.json"):
        src_file = src_home / fname
        if src_file.is_file():
            try:
                os.symlink(src_file, probe_home / fname)
            except OSError:
                try:
                    shutil.copy2(src_file, probe_home / fname)
                except OSError:
                    pass
    toml_lines: list[str] = ['model_reasoning_effort = "low"']
    src_cfg = src_home / "config.toml"
    if src_cfg.is_file() and tomllib is not None:
        try:
            parsed = tomllib.loads(src_cfg.read_text(encoding="utf-8"))
        except Exception:
            parsed = {}
        if isinstance(parsed, dict):
            cfg_model = str(parsed.get("model") or "").strip()
            if not explicit_model and cfg_model:
                toml_lines.append(f"model = {json.dumps(cfg_model, ensure_ascii=False)}")
            cfg_provider = str(parsed.get("model_provider") or "").strip()
            if cfg_provider:
                toml_lines.append(f"model_provider = {json.dumps(cfg_provider, ensure_ascii=False)}")
                mps = parsed.get("model_providers")
                if isinstance(mps, dict) and isinstance(mps.get(cfg_provider), dict):
                    mp_obj = mps[cfg_provider]
                    safe_sec = re.sub(r"[^A-Za-z0-9_-]", "", cfg_provider)
                    if safe_sec == cfg_provider:
                        toml_lines.append(f"\n[model_providers.{safe_sec}]")
                        for k, v in mp_obj.items():
                            if not re.fullmatch(r"[A-Za-z0-9_-]+", str(k)):
                                continue
                            if isinstance(v, bool):
                                toml_lines.append(f"{k} = {'true' if v else 'false'}")
                            elif isinstance(v, (int, float)):
                                toml_lines.append(f"{k} = {v}")
                            elif isinstance(v, str):
                                toml_lines.append(f"{k} = {json.dumps(v, ensure_ascii=False)}")
    (probe_home / "config.toml").write_text("\n".join(toml_lines) + "\n", encoding="utf-8")
    return str(probe_home)


def _probe_builtin_cli(cli_item: dict, timeout: int = 30) -> dict:
    cid = str(cli_item.get("id") or "").strip().lower()
    bin_path = str(cli_item.get("path") or "").strip() or _resolve_command(str(cli_item.get("executable") or cid))
    label = str(cli_item.get("label") or cid)
    model = str(cli_item.get("model") or "").strip()
    manifest = {"id": cid, "slug": cid, "name": label, "command": str(cli_item.get("executable") or cid)}
    if not bin_path:
        diag = diagnose_custom_agent_error(f"未找到本机命令：{manifest['command']}", manifest)
        return {"ok": False, "ms": 0, "preview": "", "error": diag["last_error"], **diag}

    prompt = "Reply with OK in one line."
    stdin_text: str | None = None
    if cid == "codex":
        cmd_args = [bin_path, "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--disable", "shell_tool"]
        if model:
            cmd_args.extend(["-m", model])
        cmd_args.append("-")
        stdin_text = prompt
    elif cid == "claude":
        cmd_args = [bin_path, "-p", prompt, "--output-format", "text", "--tools", ""]
        if model:
            cmd_args.extend(["--model", model])
    elif cid == "antigravity":
        cmd_args = [bin_path, "--sandbox", "--disable-slash-commands", "--print-timeout", f"{timeout}s"]
        if model:
            cmd_args.extend(["--model", model])
        cmd_args.extend(["-p", prompt])
    elif cid == "gemini":
        cmd_args = [bin_path, "-p", prompt]
        if model:
            cmd_args.extend(["-m", model])
    else:
        raise Problem("不支持检查该内置 Agent", 400)

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"veeco-cli-check-{cid}-") as td:
        probe_env: dict[str, str] = _cli_subprocess_env()
        if cid == "codex":
            probe_env["CODEX_HOME"] = _prepare_codex_probe_home(td, explicit_model=model)
        try:
            res = subprocess.run(
                cmd_args,
                cwd=td,
                env=probe_env,
                input=stdin_text,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
                shell=False,
            )
            ms = int((time.monotonic() - t0) * 1000)
            out = strip_ansi_text(res.stdout or "")
            err = strip_ansi_text(res.stderr or "")
            if res.returncode != 0:
                diag = diagnose_custom_agent_error(err or out or f"{label} 执行失败 ({res.returncode})", manifest)
                return {"ok": False, "ms": ms, "preview": "", "error": diag["last_error"], **diag}
            if not out and err:
                # Some CLIs print warnings/errors to stderr with 0 exit code; only fail if it looks like auth/config error
                low_err = err.lower()
                if any(k in low_err for k in ("authentication required", "unauthorized", "not logged in", "expired", "invalid_api_key")):
                    diag = diagnose_custom_agent_error(err, manifest)
                    return {"ok": False, "ms": ms, "preview": "", "error": diag["last_error"], **diag}
            return {
                "ok": True,
                "ms": ms,
                "preview": (out or "OK")[:200],
                "error": "",
                "health_status": "healthy",
                "health_summary": "",
                "fix_kind": "",
                "fix_label": "",
                "fix_command": "",
                "env_key_hint": "",
            }
        except subprocess.TimeoutExpired:
            ms = int((time.monotonic() - t0) * 1000)
            diag = diagnose_custom_agent_error(f"{label} 执行超时", manifest)
            return {"ok": False, "ms": ms, "preview": "", "error": diag["last_error"], **diag}
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            diag = diagnose_custom_agent_error(str(exc), manifest)
            return {"ok": False, "ms": ms, "preview": "", "error": diag["last_error"], **diag}


def prepare_test_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> dict:
    aid = str(agent_id or "").strip().lower()
    from . import providers
    if aid in BUILTIN_CLI_IDS:
        clis = {c["id"]: c for c in providers.list_cli_agents(db)}
        cli_item = clis.get(aid)
        if not cli_item:
            raise Problem("未找到该 Agent", 404)
        return {"kind": "builtin", "id": aid, "name": cli_item.get("label") or aid, "target": cli_item}

    entries = {a["id"]: a for a in list_custom_agents(db, dropin_dir=dropin_dir)}
    manifest = entries.get(aid)
    if not manifest:
        raise Problem("未找到该 Agent", 404)
    return {"kind": "custom", "id": aid, "name": manifest.get("name") or aid, "target": manifest}


def run_test_custom_agent_probe(plan: dict) -> dict:
    if plan["kind"] == "builtin":
        return _probe_builtin_cli(plan["target"], timeout=30)
    return _probe_single_manifest(plan["target"], timeout=15)


def commit_test_custom_agent_result(db, plan: dict, res: dict) -> dict:
    from . import providers
    aid = plan["id"]
    cfg = providers._load_config(db)
    if plan["kind"] == "builtin":
        h_map = dict(cfg.get("cli_health") or {})
        entry = dict(h_map.get(aid) or {})
        _apply_probe_result_to_raw(entry, res, now())
        h_map[aid] = entry
        if res.get("ok"):
            from . import agent_quota
            agent_quota.clear_engine_cooldown(db,aid)
        cfg["cli_health"] = h_map
        providers._save_config(db, cfg)
    else:
        raw_map = dict(cfg.get("custom_agents") or {})
        if aid in raw_map and isinstance(raw_map[aid], dict):
            _apply_probe_result_to_raw(raw_map[aid], res, now())
            cfg["custom_agents"] = raw_map
            providers._save_config(db, cfg)
        if res.get("ok"):
            disc_models = res.get("discovered_models")
            if isinstance(disc_models, list) and disc_models:
                providers._save_persisted_cli_models(db, aid, disc_models, exe=str(res.get("resolved_bin") or ""))
            else:
                _CUSTOM_CLI_MODELS_CACHE.pop(aid, None)
    return {"id": aid, "name": plan["name"], **{k: v for k, v in res.items() if k not in ("discovered_models", "resolved_bin")}}


def test_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> dict:
    plan = prepare_test_custom_agent(db, agent_id, dropin_dir=dropin_dir)
    res = run_test_custom_agent_probe(plan)
    return commit_test_custom_agent_result(db, plan, res)


def prepare_check_all_custom_agents(db, *, include_builtin: bool = False, dropin_dir: Path | str | None = None) -> dict:
    from . import providers
    builtin_targets = [c for c in providers.list_cli_agents(db) if c.get("installed")] if include_builtin else []
    custom_targets = [a for a in list_custom_agents(db, dropin_dir=dropin_dir) if a.get("status") == "active"]
    return {"builtin_targets": builtin_targets, "custom_targets": custom_targets}


def run_check_all_custom_agents_probes(plan: dict) -> dict[str, dict]:
    builtin_targets = plan["builtin_targets"]
    custom_targets = plan["custom_targets"]
    if not builtin_targets and not custom_targets:
        return {}
    results_by_id: dict[str, dict] = {}
    total_jobs = len(builtin_targets) + len(custom_targets)
    with ThreadPoolExecutor(max_workers=min(4, max(1, total_jobs))) as pool:
        fut_map = {}
        for c in builtin_targets:
            fut_map[pool.submit(_probe_builtin_cli, c, 30)] = ("builtin", c["id"], c.get("label") or c["id"], {"slug": c["id"], "command": c.get("executable") or c["id"]})
        for m in custom_targets:
            fut_map[pool.submit(_probe_single_manifest, m, 15)] = ("custom", m["id"], m.get("name") or m["id"], m)
        for fut, (kind, aid, nm, m_ref) in fut_map.items():
            try:
                results_by_id[aid] = fut.result()
            except Exception as exc:
                diag = diagnose_custom_agent_error(str(exc), m_ref)
                results_by_id[aid] = {"ok": False, "ms": 0, "preview": "", "error": diag["last_error"], **diag}
    return results_by_id


def commit_check_all_custom_agents_results(db, plan: dict, results_by_id: dict[str, dict]) -> dict:
    from . import providers
    builtin_targets = plan["builtin_targets"]
    custom_targets = plan["custom_targets"]
    if not builtin_targets and not custom_targets:
        return {"ok": True, "total": 0, "healthy": 0, "unhealthy": 0, "results": []}
    cfg = providers._load_config(db)
    raw_map = dict(cfg.get("custom_agents") or {})
    h_map = dict(cfg.get("cli_health") or {})
    ts = now()
    changed = False
    for c in builtin_targets:
        aid = c["id"]
        if aid in results_by_id:
            ent = dict(h_map.get(aid) or {})
            _apply_probe_result_to_raw(ent, results_by_id[aid], ts)
            h_map[aid] = ent
            if results_by_id[aid].get("ok"):
                from . import agent_quota
                agent_quota.clear_engine_cooldown(db,aid)
            changed = True
    for m in custom_targets:
        aid = m["id"]
        if aid in raw_map and isinstance(raw_map[aid], dict) and aid in results_by_id:
            r_item = results_by_id[aid]
            _apply_probe_result_to_raw(raw_map[aid], r_item, ts)
            if r_item.get("ok") and isinstance(r_item.get("discovered_models"), list) and r_item["discovered_models"]:
                providers._save_persisted_cli_models(db, aid, r_item["discovered_models"], exe=str(r_item.get("resolved_bin") or ""))
            changed = True
    if changed:
        cfg["cli_health"] = h_map
        cfg["custom_agents"] = raw_map
        providers._save_config(db, cfg)

    ordered_ids = [(c["id"], c.get("label") or c["id"]) for c in builtin_targets] + [(m["id"], m.get("name") or m["id"]) for m in custom_targets]
    out_list = [{"id": aid, "name": nm, **results_by_id[aid]} for aid, nm in ordered_ids if aid in results_by_id]
    healthy_cnt = sum(1 for r in out_list if r.get("ok"))
    return {
        "ok": True,
        "total": len(out_list),
        "healthy": healthy_cnt,
        "unhealthy": len(out_list) - healthy_cnt,
        "results": out_list,
    }


def check_all_custom_agents(db, *, include_builtin: bool = False, dropin_dir: Path | str | None = None) -> dict:
    plan = prepare_check_all_custom_agents(db, include_builtin=include_builtin, dropin_dir=dropin_dir)
    results_by_id = run_check_all_custom_agents_probes(plan)
    return commit_check_all_custom_agents_results(db, plan, results_by_id)


def prepare_repair_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> dict:
    aid = str(agent_id or "").strip().lower()
    entries = {a["id"]: a for a in list_custom_agents(db, dropin_dir=dropin_dir)}
    manifest = entries.get(aid)
    if not manifest:
        raise Problem("未找到该 Agent", 404)
    fix_cmd = str(manifest.get("fix_command") or "").strip()
    if manifest.get("fix_kind") != "auto_fix" or not fix_cmd or SHELL_META_RE.search(fix_cmd):
        raise Problem("该 Agent 当前不支持一键自动修复，请按提示在终端处理", 400)
    try:
        toks = shlex.split(fix_cmd)
    except ValueError as exc:
        raise Problem("修复命令格式无效", 400) from exc
    if len(toks) < 2 or tuple(toks[1:]) not in SAFE_AUTOFIX_SUBCOMMANDS:
        raise Problem("为保障安全，仅允许执行白名单配置修复命令（如 doctor --fix）", 400)
    resolved_bin = _resolve_command(manifest["command"])
    if not resolved_bin:
        raise Problem(f"未找到本机命令：{manifest['command']}", 409)
    return {
        "id": aid,
        "name": manifest.get("name") or aid,
        "manifest": manifest,
        "resolved_bin": resolved_bin,
        "subargs": toks[1:],
    }


def run_repair_custom_agent_command(plan: dict) -> dict:
    try:
        fix_res = subprocess.run(
            [plan["resolved_bin"], *plan["subargs"]],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
            shell=False,
        )
        fix_out = strip_ansi_text((fix_res.stdout or "") + "\n" + (fix_res.stderr or ""))[:300]
    except subprocess.TimeoutExpired as exc:
        raise Problem("自动修复命令执行超时", 504) from exc
    recheck_raw = _probe_single_manifest(plan["manifest"], timeout=15)
    return {
        "fix_returncode": fix_res.returncode,
        "fix_output": fix_out,
        "recheck_raw": recheck_raw,
    }


def commit_repair_custom_agent_result(db, plan: dict, run_out: dict) -> dict:
    recheck = commit_test_custom_agent_result(
        db,
        {"kind": "custom", "id": plan["id"], "name": plan["name"], "target": plan["manifest"]},
        run_out["recheck_raw"],
    )
    return {
        "ok": bool(recheck.get("ok")),
        "fix_returncode": run_out["fix_returncode"],
        "fix_output": run_out["fix_output"],
        "test_result": recheck,
    }


def repair_custom_agent(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> dict:
    plan = prepare_repair_custom_agent(db, agent_id, dropin_dir=dropin_dir)
    run_out = run_repair_custom_agent_command(plan)
    return commit_repair_custom_agent_result(db, plan, run_out)


def prepare_terminal_login(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> str:
    aid = str(agent_id or "").strip().lower()
    if aid in BUILTIN_CLI_IDS:
        from . import providers
        cfg = providers._load_config(db)
        h_ent = (cfg.get("cli_health") or {}).get(aid) or {}
        rem_meta = KNOWN_CLI_REMEDIATION.get(aid, {})
        cmd_str = str(h_ent.get("fix_command") or rem_meta.get("login_command") or "").strip()
    else:
        entries = {a["id"]: a for a in list_custom_agents(db, dropin_dir=dropin_dir)}
        manifest = entries.get(aid)
        if not manifest:
            raise Problem("未找到该 Agent", 404)
        rem_meta = KNOWN_CLI_REMEDIATION.get(str(manifest.get("slug") or ""), {})
        cmd_str = str(manifest.get("fix_command") or rem_meta.get("login_command") or "").strip()
    if not cmd_str or SHELL_META_RE.search(cmd_str):
        raise Problem("暂无可用的终端登录命令", 400)
    return cmd_str


def launch_terminal_login(cmd_str: str) -> dict:
    opened = False
    if sys.platform == "darwin":
        escaped = cmd_str.replace("\\", "\\\\").replace('"', '\\"')
        script = f'tell application "Terminal"\nactivate\ndo script "{escaped}"\nend tell'
        try:
            res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=6, check=False, shell=False)
            opened = res.returncode == 0
        except Exception:
            opened = False
    return {"ok": True, "opened": opened, "command": cmd_str}


def open_terminal_login(db, agent_id: str, *, dropin_dir: Path | str | None = None) -> dict:
    cmd_str = prepare_terminal_login(db, agent_id, dropin_dir=dropin_dir)
    return launch_terminal_login(cmd_str)


def disable_unhealthy_custom_agents(db, *, dropin_dir: Path | str | None = None) -> dict:
    from . import providers
    items = list_custom_agents(db, dropin_dir=dropin_dir)
    bad_custom_ids = [a["id"] for a in items if a.get("enabled") and a.get("health_status") in UNHEALTHY_STATUSES]
    clis = providers.list_cli_agents(db)
    bad_builtin_ids = [c["id"] for c in clis if c.get("enabled") and c.get("health_status") in UNHEALTHY_STATUSES]
    if not bad_custom_ids and not bad_builtin_ids:
        return {"ok": True, "disabled_count": 0, "disabled_ids": []}
    cfg = providers._load_config(db)
    if bad_custom_ids:
        raw_map = dict(cfg.get("custom_agents") or {})
        for aid in bad_custom_ids:
            if aid in raw_map and isinstance(raw_map[aid], dict):
                raw_map[aid]["enabled"] = False
        cfg["custom_agents"] = raw_map
    if bad_builtin_ids:
        ov = dict(cfg.get("cli_overrides") or {})
        en_map = dict(ov.get("enabled_agents") or {})
        for cid in bad_builtin_ids:
            en_map[cid] = False
        ov["enabled_agents"] = en_map
        cfg["cli_overrides"] = ov
    providers._save_config(db, cfg)
    all_bad = [*bad_builtin_ids, *bad_custom_ids]
    return {"ok": True, "disabled_count": len(all_bad), "disabled_ids": all_bad}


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
  "name": "Aider",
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
            "name": "My Tool",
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
