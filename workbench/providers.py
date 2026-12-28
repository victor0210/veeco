"""Pluggable AI provider hub (OpenAI / Anthropic / Gemini / DeepSeek / Custom + local CLIs) and first-run onboarding state."""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import ssl
import subprocess
import threading
import time
try:
    import tomllib
except ImportError:  # Python < 3.11 fallback
    tomllib = None
import urllib.error
import urllib.parse
import urllib.request

_ORIG_URLOPEN = urllib.request.urlopen
_HTTP_POOL_LOCK = threading.Lock()
_HTTP_POOL: dict[tuple[str, str, int], list[tuple[http.client.HTTPConnection, float]]] = {}
_HTTP_POOL_TTL = 45.0
_HTTP_POOL_MAX_PER_HOST = 4


def _keepalive_post(url: str, body: bytes, headers: dict[str, str], timeout: float) -> bytes:
    """Reuse persistent HTTP/HTTPS connections for provider API calls (saves 200-500ms TCP+TLS)."""
    parsed = urllib.parse.urlsplit(url)
    scheme = (parsed.scheme or "https").lower()
    host = parsed.hostname or ""
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    key = (scheme, host, port)
    req_hdrs = {**headers, "Connection": "keep-alive"}

    def _borrow() -> http.client.HTTPConnection | None:
        now_m = time.monotonic()
        with _HTTP_POOL_LOCK:
            bucket = _HTTP_POOL.get(key)
            while bucket:
                conn, ts = bucket.pop()
                if now_m - ts <= _HTTP_POOL_TTL and conn.sock is not None:
                    return conn
                try:
                    conn.close()
                except Exception:
                    pass
        return None

    def _release(conn: http.client.HTTPConnection) -> None:
        with _HTTP_POOL_LOCK:
            bucket = _HTTP_POOL.setdefault(key, [])
            if len(bucket) < _HTTP_POOL_MAX_PER_HOST and conn.sock is not None:
                bucket.append((conn, time.monotonic()))
                return
        try:
            conn.close()
        except Exception:
            pass

    def _new_conn(t: float) -> http.client.HTTPConnection:
        if scheme == "https":
            return http.client.HTTPSConnection(host, port, timeout=t, context=ssl.create_default_context())
        return http.client.HTTPConnection(host, port, timeout=t)

    for attempt in range(2):
        reused = _borrow() if attempt == 0 else None
        conn = reused or _new_conn(timeout)
        try:
            conn.timeout = timeout
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
            conn.request("POST", path, body=body, headers=req_hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            status = resp.status
            if status >= 400:
                if status in (408, 429) or status >= 500:
                    try:
                        conn.close()
                    except Exception:
                        pass
                else:
                    _release(conn)
                import io
                raise urllib.error.HTTPError(url, status, resp.reason, resp.headers, io.BytesIO(raw))
            _release(conn)
            return raw
        except urllib.error.HTTPError:
            raise
        except (http.client.RemoteDisconnected, http.client.BadStatusLine, BrokenPipeError, ConnectionResetError):
            try:
                conn.close()
            except Exception:
                pass
            if reused is not None and attempt == 0:
                continue
            raise
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            raise
    raise TimeoutError("HTTP Keep-Alive 重试失败")

from .store import Problem, create_candidate, now, rows

PROVIDER_CONFIG_KEY = "providers:config"
ONBOARDING_KEY = "onboarding:state"
SECRETS_FILENAME = "provider_secrets.json"

VALID_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
VALID_SPEEDS = ("standard", "fast")
VALID_PROTOCOLS = ("openai", "openai_responses", "anthropic", "gemini")
VALID_CONTEXT_WINDOWS = ("128k", "200k", "400k", "1m")
CONTEXT_WINDOW_TOKENS = {
    "32k": 32768,
    "64k": 65536,
    "128k": 128000,
    "200k": 200000,
    "256k": 262144,
    "400k": 400000,
    "512k": 524288,
    "1m": 1000000,
    "2m": 2000000,
}

CLI_CAPABILITIES: dict[str, dict] = {
    "codex": {
        "model": True,
        "efforts": ["low", "medium", "high", "xhigh"],
        "speeds": ["standard", "fast"],
        "context_windows": [],
    },
    "claude": {
        "model": True,
        "efforts": ["low", "medium", "high", "xhigh", "max"],
        "speeds": [],
        "context_windows": [],
    },
    "antigravity": {
        "model": True,
        "efforts": ["low", "medium", "high", "xhigh", "max"],
        "speeds": [],
        "context_windows": [],
    },
    "gemini": {
        "model": True,
        "efforts": ["low", "medium", "high"],
        "speeds": [],
        "context_windows": [],
    },
}

PROVIDER_PRESETS: dict[str, dict] = {
    "openai": {
        "id": "openai",
        "label": "OpenAI (GPT)",
        "protocol": "openai",
        "default_base": "https://api.openai.com/v1",
        "env_key": "OPENAI_API_KEY",
        "models": ["gpt-4.1", "gpt-4o", "o4-mini", "gpt-4.1-mini"],
        "default_model": "gpt-4.1",
        "key_optional": False,
        "capabilities": {"model": True, "efforts": ["low", "medium", "high"], "speeds": ["standard", "fast"], "context_windows": ["128k", "200k", "400k", "1m"]},
        "hint": "支持 GPT-4.1 / GPT-4o / o4-mini，或填写兼容网关地址。",
    },
    "anthropic": {
        "id": "anthropic",
        "label": "Anthropic (Claude)",
        "protocol": "anthropic",
        "default_base": "https://api.anthropic.com/v1",
        "env_key": "ANTHROPIC_API_KEY",
        "models": ["claude-sonnet-4-5", "claude-opus-4-1", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"],
        "default_model": "claude-sonnet-4-5",
        "key_optional": False,
        "capabilities": {"model": True, "efforts": ["low", "medium", "high", "max"], "speeds": [], "context_windows": ["200k", "400k", "1m"]},
        "hint": "原生调用 Claude Messages API，支持工具调用与长文分析。",
    },
    "gemini": {
        "id": "gemini",
        "label": "Google Gemini",
        "protocol": "openai",
        "default_base": "https://generativelanguage.googleapis.com/v1beta/openai",
        "env_key": "GEMINI_API_KEY",
        "models": ["gemini-2.5-pro", "gemini-2.5-flash"],
        "default_model": "gemini-2.5-flash",
        "key_optional": False,
        "capabilities": {"model": True, "efforts": ["low", "medium", "high"], "speeds": [], "context_windows": ["200k", "400k", "1m"]},
        "hint": "通过 Gemini OpenAI 兼容端点接入 Gemini 2.5 Pro / Flash。",
    },
    "grok": {
        "id": "grok",
        "label": "Grok (xAI)",
        "protocol": "openai",
        "default_base": "https://api.x.ai/v1",
        "env_key": "XAI_API_KEY",
        "models": ["grok-3", "grok-3-mini", "grok-2-latest"],
        "default_model": "grok-3",
        "key_optional": False,
        "capabilities": {"model": True, "efforts": ["low", "medium", "high"], "speeds": [], "context_windows": ["128k", "200k", "400k"]},
        "hint": "通过 xAI OpenAI 兼容接口接入 Grok 系列模型。",
    },
    "deepseek": {
        "id": "deepseek",
        "label": "DeepSeek",
        "protocol": "openai",
        "default_base": "https://api.deepseek.com",
        "env_key": "DEEPSEEK_API_KEY",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "default_model": "deepseek-chat",
        "key_optional": False,
        "capabilities": {"model": True, "efforts": ["low", "medium", "high"], "speeds": [], "context_windows": ["128k", "200k"]},
        "hint": "兼容工作台回环桥接（可配合 Codex CLI 或直连模式使用）。",
    },
    "qwen": {
        "id": "qwen",
        "label": "通义千问 (Qwen)",
        "protocol": "openai",
        "default_base": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "env_key": "DASHSCOPE_API_KEY",
        "models": ["qwen-max", "qwen-plus", "qwen-turbo", "qwen3-235b-a22b"],
        "default_model": "qwen-max",
        "key_optional": False,
        "capabilities": {"model": True, "efforts": ["low", "medium", "high"], "speeds": [], "context_windows": ["128k", "200k", "1m"]},
        "hint": "通过阿里云百炼 DashScope OpenAI 兼容接口接入 Qwen 系列。",
    },
    "custom": {
        "id": "custom",
        "label": "自定义 OpenAI 兼容",
        "protocol": "openai",
        "default_base": "http://127.0.0.1:11434/v1",
        "env_key": "APLIOT_CUSTOM_API_KEY",
        "models": ["qwen2.5:14b", "llama3.3", "gpt-4o-mini"],
        "default_model": "qwen2.5:14b",
        "key_optional": True,
        "capabilities": {"model": True, "efforts": ["low", "medium", "high", "xhigh", "max"], "speeds": ["standard", "fast"], "context_windows": ["128k", "200k", "400k", "1m"]},
        "hint": "可接 Ollama / LM Studio / vLLM / OneAPI 等任意 OpenAI 兼容端点，本机 Ollama 可免填 Key。",
    },
}

PROVIDER_ORDER = ("openai", "anthropic", "gemini", "grok", "deepseek", "qwen", "custom")

CUSTOM_CONN_PREFIX = "conn_"
CUSTOM_CONN_RE = re.compile(r"^conn_[a-z0-9][a-z0-9_-]{1,28}$")

GATEWAY_PRESETS: tuple[dict, ...] = (
    {
        "id": "openrouter",
        "slug": "openrouter",
        "label": "OpenRouter",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "anthropic/claude-sonnet-4",
        "key_optional": False,
        "hint": "聚合 Claude / GPT / Gemini / DeepSeek 等数百款模型",
    },
    {
        "id": "siliconflow",
        "slug": "siliconflow",
        "label": "硅基流动 SiliconFlow",
        "protocol": "openai",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_model": "deepseek-ai/DeepSeek-V3",
        "key_optional": False,
        "hint": "国内低延迟推理与开源模型网关",
    },
    {
        "id": "ark",
        "slug": "ark",
        "label": "火山方舟 Volcengine Ark",
        "protocol": "openai",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "default_model": "doubao-1-5-pro-32k-250115",
        "key_optional": False,
        "hint": "字节豆包 / DeepSeek 推理接入点",
    },
    {
        "id": "ollama",
        "slug": "ollama",
        "label": "本机 Ollama",
        "protocol": "openai",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:14b",
        "key_optional": True,
        "hint": "本机免费免 Key 运行开源模型（默认 11434 端口）",
    },
    {
        "id": "omlx",
        "slug": "omlx",
        "label": "本机 oMLX",
        "protocol": "openai",
        "base_url": "http://127.0.0.1:8000/v1",
        "default_model": "local-model",
        "key_optional": True,
        "hint": "Apple Silicon 本地 MLX 推理服务（默认读取 ~/.omlx/settings.json 端口）",
    },
    {
        "id": "lmstudio",
        "slug": "lmstudio",
        "label": "LM Studio",
        "protocol": "openai",
        "base_url": "http://127.0.0.1:1234/v1",
        "default_model": "local-model",
        "key_optional": True,
        "hint": "本机 LM Studio Local Server（默认 1234 端口）",
    },
    {
        "id": "custom_openai",
        "slug": "gateway",
        "label": "自定义 OpenAI 兼容",
        "protocol": "openai",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "key_optional": False,
        "hint": "OneAPI / NewAPI / vLLM / 企业私有网关",
    },
    {
        "id": "custom_anthropic",
        "slug": "claude_gw",
        "label": "自定义 Anthropic 兼容",
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-5",
        "key_optional": False,
        "hint": "Anthropic Messages 协议端点或代理",
    },
    {
        "id": "custom_gemini",
        "slug": "gemini_native",
        "label": "自定义 Gemini 原生",
        "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-pro",
        "key_optional": False,
        "hint": "Google Gemini 原生 generateContent 端点（支持 thinkingBudget 与自由模型）",
    },
)


def is_custom_connection_id(pid: str) -> bool:
    return bool(CUSTOM_CONN_RE.match(str(pid or "").strip().lower()))


def all_provider_ids(cfg: dict | None = None) -> list[str]:
    ids = list(PROVIDER_ORDER)
    raw_provs = (cfg or {}).get("providers") or {}
    if isinstance(raw_provs, dict):
        for k in sorted(raw_provs.keys()):
            lk = str(k or "").strip().lower()
            if is_custom_connection_id(lk) and lk not in ids:
                ids.append(lk)
    return ids


def parse_model_agent_id(aid: str) -> tuple[str, str]:
    raw = str(aid or "").strip()
    if not raw.lower().startswith("model:"):
        return "", ""
    rest = raw[6:]
    if ":" in rest:
        pid, mid = rest.split(":", 1)
        return pid.strip().lower(), mid.strip()
    return rest.strip().lower(), ""


def normalize_agent_spec(aid: str) -> str:
    raw = str(aid or "").strip()
    if not raw:
        return "auto"
    if raw.lower().startswith("route:"):
        rid = re.sub(r"[^a-z0-9_-]+", "", raw[6:].strip().lower())[:32]
        return f"route:{rid}" if rid else "auto"
    if raw.lower().startswith("model:"):
        pid, mid = parse_model_agent_id(raw)
        if not pid:
            return "auto"
        return f"model:{pid}:{mid}" if mid else f"model:{pid}"
    return raw.lower()


def is_valid_agent_spec(aid: str, *, allow_auto: bool = True, allow_none: bool = False) -> bool:
    norm = normalize_agent_spec(aid)
    if norm == "auto":
        return allow_auto
    if norm == "none":
        return allow_none
    if norm.startswith("route:"):
        return allow_auto and bool(re.match(r"^route:[a-z0-9][a-z0-9_-]{1,31}$", norm))
    if norm in ("antigravity", "codex", "claude", "gemini", "grokbot", "deepseek", "local"):
        return True
    if norm.startswith("cli:"):
        return bool(re.match(r"^cli:[a-z0-9][a-z0-9_-]{1,28}$", norm))
    if norm.startswith("model:"):
        pid, mid = parse_model_agent_id(norm)
        ok_pid = (pid in PROVIDER_PRESETS) or is_custom_connection_id(pid)
        return ok_pid and (len(mid) <= 120)
    return False


STANDALONE_MODEL_AGENTS = tuple(f"model:{pid}" for pid in PROVIDER_ORDER)
STANDALONE_MODEL_AGENT_SET = frozenset(STANDALONE_MODEL_AGENTS)

ROUTING_AGENT_IDS = ("auto", "antigravity", "codex", "claude", "grokbot", *STANDALONE_MODEL_AGENTS)
ROUTING_FALLBACK_IDS = ("auto", "none", "antigravity", "codex", "claude", "grokbot", *STANDALONE_MODEL_AGENTS)
ROUTING_STRATEGIES = ("quality", "balanced", "fast")
ROUTING_LANE_KEYS = ("computer_use", "code", "analysis", "quick")
_ROUTING_STRATEGY_LABELS = {
    "quality": "质量优先",
    "balanced": "均衡",
    "fast": "极速省钱",
}
ROUTING_STAGE_ROLES = ("plan", "execute", "review")
_DEFAULT_ROLE_LABELS = {"plan": "思考", "execute": "执行", "review": "验收"}
_DEFAULT_STAGE_TEMPLATES = (
    {
        "id": "planner",
        "name": "思考 / 规划",
        "role": "plan",
        "role_label": "思考",
        "duty": "调研上下文、拆解方案与前置风险点",
    },
    {
        "id": "executor",
        "name": "执行 / 交付",
        "role": "execute",
        "role_label": "执行",
        "duty": "写代码、跑命令、操作工具与生成交付物",
    },
    {
        "id": "reviewer",
        "name": "验收 / 复核",
        "role": "review",
        "role_label": "验收",
        "duty": "独立核验交付结果与验收标准是否达标",
    },
)


def _default_routing_stages(planner: str, executor: str, reviewer: str) -> list[dict]:
    agents = (planner or "auto", executor or "auto", reviewer or "auto")
    return [
        {
            **tmpl,
            "agent": normalize_agent_spec(ag) if is_valid_agent_spec(ag) else "auto",
            "skill_mode": "auto",
            "skills": [],
            "model_params": {},
        }
        for tmpl, ag in zip(_DEFAULT_STAGE_TEMPLATES, agents)
    ]


def _normalize_routing_stages(
    raw_stages,
    planner: str = "auto",
    executor: str = "auto",
    reviewer: str = "auto",
    *,
    strict: bool = False,
) -> tuple[list[dict], bool]:
    if raw_stages is None:
        return _default_routing_stages(planner, executor, reviewer), False
    if not isinstance(raw_stages, list) or not raw_stages:
        if strict:
            raise Problem("流水线至少需要保留 1 个环节", 400)
        return _default_routing_stages(planner, executor, reviewer), False
    if len(raw_stages) > 8:
        if strict:
            raise Problem("流水线最多支持 8 个环节", 400)
        raw_stages = raw_stages[:8]

    cleaned: list[dict] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_stages):
        if not isinstance(item, dict):
            if strict:
                raise Problem("环节配置格式无效", 400)
            continue
        name = re.sub(r"[\x00-\x1f\x7f]", "", str(item.get("name") or "")).strip()[:32]
        if not name:
            if strict:
                raise Problem("环节名称不能为空", 400)
            name = f"环节 {idx + 1}"
        role = str(item.get("role") or "execute").strip().lower()
        if role not in ROUTING_STAGE_ROLES:
            if strict:
                raise Problem("环节职能仅支持 plan / execute / review", 400)
            role = "execute"
        role_label = re.sub(r"[\x00-\x1f\x7f]", "", str(item.get("role_label") or "")).strip()[:16]
        if not role_label:
            role_label = _DEFAULT_ROLE_LABELS[role]
        duty = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(item.get("duty") or "")).strip()[:300]
        agent = normalize_agent_spec(str(item.get("agent") or "auto"))
        if not is_valid_agent_spec(agent) or agent == "local" or agent.startswith("route:"):
            if strict:
                raise Problem("无效的环节执行引擎", 400)
            agent = "auto"
        st_params = {} if agent == "auto" else compact_model_params(normalize_model_params(item.get("model_params"), strict=strict))
        raw_id = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or "").strip().lower())[:32]
        sid = raw_id or f"stage_{idx + 1}"
        while sid in seen_ids:
            sid = f"{raw_id or 'stage'}_{len(seen_ids) + 1}"[:32]
        seen_ids.add(sid)
        raw_skills = item.get("skills") if isinstance(item.get("skills"), list) else []
        skills_list: list[str] = []
        for sk in raw_skills:
            s_val = re.sub(r"[\x00-\x1f\x7f]", "", str(sk or "")).strip()[:64]
            if s_val and s_val not in skills_list:
                skills_list.append(s_val)
            if len(skills_list) >= 8:
                break
        raw_sm = str(item.get("skill_mode") or "").strip().lower()
        skill_mode = raw_sm if raw_sm in ("auto", "pin", "off") else ("pin" if skills_list else "auto")
        cleaned.append({
            "id": sid,
            "name": name,
            "role": role,
            "role_label": role_label,
            "duty": duty,
            "agent": agent,
            "skill_mode": skill_mode,
            "skills": skills_list,
            "model_params": st_params,
        })

    if not cleaned:
        if strict:
            raise Problem("流水线至少需要保留 1 个环节", 400)
        return _default_routing_stages(planner, executor, reviewer), False

    is_custom = len(cleaned) != len(_DEFAULT_STAGE_TEMPLATES) or any(
        st["id"] != tmpl["id"]
        or st["name"] != tmpl["name"]
        or st["role"] != tmpl["role"]
        or st["role_label"] != tmpl["role_label"]
        or st["duty"] != tmpl["duty"]
        for st, tmpl in zip(cleaned, _DEFAULT_STAGE_TEMPLATES)
    )
    return cleaned, is_custom


def _normalize_custom_roles(raw_roles) -> list[dict]:
    if not isinstance(raw_roles, list):
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for item in raw_roles[:24]:
        if not isinstance(item, dict):
            continue
        label = re.sub(r"[\x00-\x1f\x7f]", "", str(item.get("label") or item.get("name") or "")).strip()[:20]
        if not label:
            continue
        role = str(item.get("role") or "execute").strip().lower()
        if role not in ROUTING_STAGE_ROLES:
            role = "execute"
        duty = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(item.get("duty") or "")).strip()[:300]
        rid = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or "").strip().lower())[:28] or f"role_{len(out) + 1}"
        while rid in seen:
            rid = f"role_{len(out) + len(seen) + 1}"[:28]
        seen.add(rid)
        out.append({"id": rid, "label": label, "role": role, "duty": duty})
    return out


def _sync_slots_from_stages(stages: list[dict]) -> tuple[str, str, str]:
    planner = next((st["agent"] for st in stages if st.get("role") == "plan"), "auto")
    executor = next((st["agent"] for st in stages if st.get("role") == "execute"), "auto")
    reviewer = next((st["agent"] for st in reversed(stages) if st.get("role") == "review"), "auto")
    return planner, executor, reviewer
_ROUTING_LABELS = {
    "auto": "自动",
    "none": "无",
    "antigravity": "Antigravity",
    "codex": "Codex",
    "claude": "Claude Code",
    "gemini": "Gemini",
    "grokbot": "Grok Bot",
    "model:openai": "OpenAI 模型",
    "model:anthropic": "Anthropic 模型",
    "model:gemini": "Gemini 模型",
    "model:grok": "Grok 模型",
    "model:deepseek": "DeepSeek 模型",
    "model:qwen": "通义千问",
    "model:custom": "自定义模型",
}
_ROUTING_SHORT = {
    "auto": "自动",
    "antigravity": "Agy",
    "codex": "Codex",
    "claude": "Claude",
    "grokbot": "Grok",
    "model:openai": "OpenAI",
    "model:anthropic": "Claude API",
    "model:gemini": "Gemini",
    "model:grok": "Grok",
    "model:deepseek": "DeepSeek",
    "model:qwen": "Qwen",
    "model:custom": "自定义",
}

CLI_MODELS_CACHE_KEY = "cli_models_cache"
_CLI_MODEL_CACHE_TTL = 600.0
_CLI_MODEL_CACHE: dict[str, tuple[float, list[dict[str, str]]]] = {}
_FILE_MODEL_CACHE: dict[str, tuple[tuple[str, int, int], list[dict[str, str]]]] = {}
_WARMUP_LOCK = threading.Lock()
_WARMUP_RUNNING = False
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9._:/@-]{1,120}$")

_CLI_PROCESS_OVERRIDES: dict[str, object] = {}


def _secrets_path(store_root: Path | str | None) -> Path | None:
    if not store_root:
        return None
    return Path(store_root) / SECRETS_FILENAME


def _read_secrets(store_root: Path | str | None) -> dict[str, str]:
    p = _secrets_path(store_root)
    if not p or not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items() if isinstance(v, str) and v.strip()}
    except (OSError, ValueError):
        return {}


def _write_secrets(store_root: Path | str | None, data: dict[str, str]) -> None:
    p = _secrets_path(store_root)
    if not p:
        return
    p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    cleaned = {str(k): str(v).strip() for k, v in (data or {}).items() if str(v or "").strip()}
    payload = json.dumps(cleaned, ensure_ascii=False, sort_keys=True).encode("utf-8")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, payload)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def mask_secret(secret: str) -> str:
    raw = str(secret or "").strip()
    if not raw:
        return ""
    if len(raw) <= 8:
        return "***"
    return raw[:4] + "***" + raw[-4:]


def _load_config(db) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (PROVIDER_CONFIG_KEY,)).fetchone()
    base = {"active": "", "providers": {}, "cli_overrides": {}, "routing": {}, "custom_agents": {}, "cli_health": {}}
    if not row or not row["value"]:
        return base
    try:
        parsed = json.loads(row["value"])
    except (ValueError, TypeError):
        return base
    if not isinstance(parsed, dict):
        return base
    return {
        "active": str(parsed.get("active") or "").strip().lower(),
        "providers": parsed.get("providers") if isinstance(parsed.get("providers"), dict) else {},
        "cli_overrides": parsed.get("cli_overrides") if isinstance(parsed.get("cli_overrides"), dict) else {},
        "routing": parsed.get("routing") if isinstance(parsed.get("routing"), dict) else {},
        "custom_agents": parsed.get("custom_agents") if isinstance(parsed.get("custom_agents"), dict) else {},
        "cli_health": parsed.get("cli_health") if isinstance(parsed.get("cli_health"), dict) else {},
    }


def _save_config(db, cfg: dict) -> None:
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (PROVIDER_CONFIG_KEY, json.dumps(cfg, ensure_ascii=False)),
    )
    overrides = cfg.get("cli_overrides")
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            _CLI_PROCESS_OVERRIDES[str(k)] = v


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


_CLI_VERSION_CACHE: dict[tuple[str, int], tuple[int, int, int, int, tuple[int, ...]]] = {}
_CLI_SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?")
_CODEX_APP_BUNDLE_BINS: tuple[Path, ...] = (
    Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"),
    Path("/Applications/Codex.app/Contents/Resources/codex"),
)
_CLI_BIN_CACHE: dict[tuple[str, str, str, str], tuple[float, str | None]] = {}
_CLI_BIN_CACHE_TTL = 600.0
_CODEX_DEFAULTS_CACHE: dict[tuple[str, bool, bool], tuple[float, tuple[int, int] | None, dict[str, str]]] = {}
_ORIG_SHUTIL_WHICH = shutil.which
_ORIG_CLI_FALLBACK_DIRS = _cli_fallback_dirs
_ORIG_CODEX_APP_BUNDLE_BINS = _CODEX_APP_BUNDLE_BINS


def clear_runtime_caches() -> None:
    """Clear short-lived binary/config discovery caches (called on settings mutations or tests)."""
    _CLI_BIN_CACHE.clear()
    _CODEX_DEFAULTS_CACHE.clear()
    try:
        from . import custom_agents
        custom_agents.clear_runtime_caches()
    except Exception:
        pass


def _cli_semver_key(bin_path: str) -> tuple[int, int, int, int, tuple[int, ...]]:
    """Return a comparable semver key for a CLI binary, cached by (path, mtime_ns)."""
    try:
        st = os.stat(bin_path)
        cache_key = (bin_path, int(st.st_mtime_ns))
    except OSError:
        return (0, 0, 0, 0, ())
    cached = _CLI_VERSION_CACHE.get(cache_key)
    if cached is not None:
        return cached
    key: tuple[int, int, int, int, tuple[int, ...]] = (0, 0, 0, 0, ())
    try:
        res = subprocess.run(
            [bin_path, "--version"],
            capture_output=True,
            text=True,
            timeout=4.0,
            check=False,
            shell=False,
        )
        out = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
        m = _CLI_SEMVER_RE.search(out)
        if m:
            major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
            pre = m.group(4) or ""
            is_release = 0 if pre else 1
            pre_nums = tuple(int(tok) for tok in re.findall(r"\d+", pre)) if pre else ()
            key = (major, minor, patch, is_release, pre_nums)
    except Exception:
        key = (0, 0, 0, 0, ())
    _CLI_VERSION_CACHE[cache_key] = key
    return key


def _find_cli_binary_uncached(executable: str, custom_override: str = "") -> str | None:
    cand = (custom_override or "").strip()
    if cand:
        if shutil.which(cand):
            return shutil.which(cand)
        p = Path(cand).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        return None
    exe = (executable or "").strip()
    if not exe:
        return None
    # Explicit path (e.g. /custom/bin/codex) always wins directly
    if os.sep in exe or (os.altsep and os.altsep in exe) or exe.startswith("~"):
        p = Path(exe).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        return shutil.which(exe)
    if exe == "codex":
        candidates: list[str] = []
        seen_real: set[str] = set()
        raw_paths: list[str] = []
        hit = shutil.which(exe)
        if hit:
            raw_paths.append(hit)
        for d in _cli_fallback_dirs():
            raw_paths.append(str(d / exe))
        for bp in _CODEX_APP_BUNDLE_BINS:
            raw_paths.append(str(bp))
        for rp in raw_paths:
            try:
                p = Path(rp)
                if not (p.is_file() and os.access(p, os.X_OK)):
                    continue
                real = str(p.resolve())
                if real in seen_real:
                    continue
                seen_real.add(real)
                candidates.append(str(p))
            except OSError:
                continue
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        # Prefer the newest installed codex CLI (e.g. ChatGPT.app bundled newer CLI over stale npm global)
        return max(candidates, key=_cli_semver_key)
    hit = shutil.which(exe)
    if hit:
        return hit
    for d in _cli_fallback_dirs():
        p = d / exe
        try:
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
        except OSError:
            continue
    return None


def _find_cli_binary(executable: str, custom_override: str = "") -> str | None:
    # Bypass cache automatically when unit tests patch binary lookup primitives
    if (
        shutil.which is not _ORIG_SHUTIL_WHICH
        or _cli_fallback_dirs is not _ORIG_CLI_FALLBACK_DIRS
        or _CODEX_APP_BUNDLE_BINS is not _ORIG_CODEX_APP_BUNDLE_BINS
    ):
        return _find_cli_binary_uncached(executable, custom_override)
    key = (str(executable or "").strip(), str(custom_override or "").strip(), os.getenv("PATH", ""), str(Path.home()))
    now_m = time.monotonic()
    hit = _CLI_BIN_CACHE.get(key)
    if hit is not None and (now_m - hit[0]) < _CLI_BIN_CACHE_TTL:
        res_path = hit[1]
        if res_path is None or Path(res_path).exists():
            return res_path
    res = _find_cli_binary_uncached(executable, custom_override)
    _CLI_BIN_CACHE[key] = (now_m, res)
    return res


def _validate_model_name(raw_val) -> str:
    val = str(raw_val or "").strip()
    if not val:
        return ""
    if not _MODEL_NAME_RE.fullmatch(val):
        raise Problem("模型名称格式无效（仅支持字母、数字及 . _ : / @ -，最长 120 字）", 400)
    return val


_CTX_SHORT_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*([km])$", re.I)
_HTTP_HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def context_window_to_tokens(raw: str | int | None) -> int:
    """Parse preset or arbitrary context window strings (e.g. 64k, 256k, 2m, 131072) into token count."""
    s = str(raw or "").strip().lower()
    if not s:
        return 0
    if s in CONTEXT_WINDOW_TOKENS:
        return int(CONTEXT_WINDOW_TOKENS[s])
    m = _CTX_SHORT_RE.fullmatch(s)
    if m:
        num = float(m.group(1))
        unit = m.group(2).lower()
        tokens = int(round(num * (1_000_000 if unit == "m" else 1_000)))
        return tokens if 1024 <= tokens <= 10_000_000 else 0
    if s.isdigit():
        tokens = int(s)
        return tokens if 1024 <= tokens <= 10_000_000 else 0
    return 0


def normalize_context_window(raw: str | int | None, *, strict: bool = False) -> str:
    """Normalize arbitrary valid context windows; reject malformed or out-of-range inputs when strict."""
    s = re.sub(r"\s+", "", str(raw or "")).lower()
    if not s:
        return ""
    if s in VALID_CONTEXT_WINDOWS or s in CONTEXT_WINDOW_TOKENS:
        return s
    m = _CTX_SHORT_RE.fullmatch(s)
    if m and context_window_to_tokens(s) > 0:
        num_str = m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else str(int(m.group(1)))
        return f"{num_str}{m.group(2).lower()}"
    if s.isdigit() and context_window_to_tokens(s) > 0:
        return str(int(s))
    if strict:
        raise Problem("上下文长度格式无效（支持如 32k / 256k / 2m 或 1024–10000000 整数）", 400)
    return ""


def _normalize_agent_core_flag(raw, *, strict: bool = False) -> str:
    if raw is None or raw == "":
        return ""
    if isinstance(raw, bool):
        return "on" if raw else "off"
    s = str(raw).strip().lower()
    if s in ("on", "1", "true", "yes", "core"):
        return "on"
    if s in ("off", "0", "false", "no", "direct"):
        return "off"
    if strict:
        raise Problem("无效的 Agent Core 选项", 400)
    return ""


def normalize_model_params(raw: dict | None = None, *, strict: bool = False) -> dict[str, str]:
    """Normalize model, effort, speed, context_window, and optional agent_core parameters."""
    if raw is None:
        return {"model": "", "effort": "", "speed": "", "context_window": ""}
    if not isinstance(raw, dict):
        if strict:
            raise Problem("模型参数格式无效", 400)
        return {"model": "", "effort": "", "speed": "", "context_window": ""}
    raw_model = str(raw.get("model") or "").strip()
    if strict:
        model = _validate_model_name(raw_model)
    else:
        model = raw_model if (raw_model and _MODEL_NAME_RE.fullmatch(raw_model)) else ""

    effort = str(raw.get("effort") or "").strip().lower()
    if effort and effort not in VALID_EFFORTS:
        if strict:
            raise Problem(f"不支持的思考深度：{effort}", 400)
        effort = ""

    speed = str(raw.get("speed") or "").strip().lower()
    if speed and speed not in VALID_SPEEDS:
        if strict:
            raise Problem(f"不支持的生成速度：{speed}", 400)
        speed = ""

    ctx = normalize_context_window(raw.get("context_window"), strict=strict)
    ac_flag = _normalize_agent_core_flag(raw.get("agent_core"), strict=strict)

    out = {"model": model, "effort": effort, "speed": speed, "context_window": ctx}
    if ac_flag:
        out["agent_core"] = ac_flag
    return out


def _normalize_http_header_name(raw) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if not _HTTP_HEADER_NAME_RE.fullmatch(s):
        raise Problem("自定义 Header 名仅支持字母、数字与短横线，最长 64 字", 400)
    return s


def _normalize_optional_int(raw, *, min_val: int, max_val: int, label: str, zero_clears: bool = True) -> int | None:
    if raw is None or raw == "":
        return None
    try:
        val = int(float(raw)) if isinstance(raw, str) else int(raw)
    except (ValueError, TypeError):
        raise Problem(f"{label}须为整数", 400) from None
    if zero_clears and val == 0:
        return None
    if not min_val <= val <= max_val:
        raise Problem(f"{label}须在 {min_val}–{max_val} 之间", 400)
    return val


def _normalize_optional_float(raw, *, min_val: float, max_val: float, label: str) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        val = float(raw)
    except (ValueError, TypeError):
        raise Problem(f"{label}须为数字", 400) from None
    if not min_val <= val <= max_val:
        raise Problem(f"{label}须在 {min_val}–{max_val} 之间", 400)
    return round(val, 4)


def _normalize_extra_headers(raw, *, strict: bool = True) -> dict[str, str]:
    if raw is None or raw == "":
        return {}
    obj = raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return {}
        try:
            obj = json.loads(s)
        except ValueError:
            if strict:
                raise Problem("Extra Headers 须为合法 JSON 对象", 400) from None
            return {}
    if not isinstance(obj, dict):
        if strict:
            raise Problem("Extra Headers 须为 JSON 键值对象", 400)
        return {}
    out: dict[str, str] = {}
    for k, v in list(obj.items())[:16]:
        hk = str(k or "").strip()
        if not hk:
            continue
        if not _HTTP_HEADER_NAME_RE.fullmatch(hk):
            if strict:
                raise Problem(f"Extra Header 名无效：{hk[:32]}", 400)
            continue
        sv = str(v or "")
        if "\r" in sv or "\n" in sv:
            if strict:
                raise Problem(f"Extra Header 值不能包含换行：{hk}", 400)
            continue
        out[hk] = sv[:512]
    return out


def _normalize_extra_body(raw, *, strict: bool = True) -> dict:
    if raw is None or raw == "":
        return {}
    obj = raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return {}
        try:
            obj = json.loads(s)
        except ValueError:
            if strict:
                raise Problem("Extra Body 须为合法 JSON 对象", 400) from None
            return {}
    if not isinstance(obj, dict):
        if strict:
            raise Problem("Extra Body 须为 JSON 对象", 400)
        return {}
    out: dict = {}
    for k, v in list(obj.items())[:24]:
        sk = str(k or "").strip()[:80]
        if not sk or sk in ("model", "messages"):
            continue
        out[sk] = v
    return out


def _normalize_pricing_spec(raw, *, strict: bool = True) -> dict[str, float]:
    if raw is None or raw == "":
        return {}
    if not isinstance(raw, dict):
        if strict:
            raise Problem("模型费率格式无效", 400)
        return {}
    out: dict[str, float] = {}
    for k in ("input", "output", "cache_read", "cache_write"):
        val = raw.get(k)
        if val is None or val == "":
            continue
        try:
            num = float(val)
        except (ValueError, TypeError):
            if strict:
                raise Problem(f"费率 {k} 须为非负数字", 400) from None
            continue
        if num < 0:
            if strict:
                raise Problem(f"费率 {k} 不能为负数", 400)
            continue
        out[k] = round(num, 6)
    return out


def compact_model_params(raw: dict | None = None) -> dict[str, str]:
    norm = normalize_model_params(raw, strict=False)
    return {k: v for k, v in norm.items() if v}


_OPENAI_O_SERIES_RE = re.compile(r"^o[134](?:$|[-._])", re.I)
_CODEX_DISALLOWED_MODEL_PREFIXES = (
    "gemini-", "gemini/", "google/",
    "claude-", "claude/", "anthropic/",
    "qwen-", "qwen/", "glm-", "kimi-", "minimax-",
)
_CLAUDE_DISALLOWED_MODEL_PREFIXES = (
    "gemini-", "gemini/", "google/",
    "gpt-", "openai/", "codex-",
    "deepseek-", "deepseek/",
    "qwen-", "qwen/", "glm-", "kimi-", "minimax-",
)
_GEMINI_DISALLOWED_MODEL_PREFIXES = (
    "gpt-", "openai/", "codex-",
    "claude-", "claude/", "anthropic/",
    "deepseek-", "deepseek/",
    "qwen-", "qwen/", "glm-", "kimi-", "minimax-",
)


def is_model_compatible_with_cli(
    executor: str,
    model: str,
    *,
    allow_deepseek: bool | None = None,
    allow_external: bool | None = None,
) -> bool:
    """Return False when *model* clearly belongs to another vendor for a single-vendor CLI."""
    aid = str(executor or "").strip().lower()
    m = str(model or "").strip().lower()
    if not m or aid not in ("codex", "claude", "gemini"):
        return True
    if allow_deepseek is None:
        allow_deepseek = (
            os.getenv("APLIOT_CODEX_PROVIDER", "openai").strip().lower() == "deepseek"
            and bool(os.getenv("DEEPSEEK_API_KEY", "").strip())
        )
    if allow_external is None:
        if aid == "claude":
            allow_external = bool(
                (os.getenv("APLIOT_CLAUDE_EXTERNAL_PROVIDER") or "").strip()
                or (os.getenv("ANTHROPIC_BASE_URL") or "").strip()
            )
        elif aid == "codex":
            codex_prov = os.getenv("APLIOT_CODEX_PROVIDER", "openai").strip().lower()
            allow_external = codex_prov not in ("", "openai", "deepseek")
        else:
            allow_external = False
    if aid == "codex":
        if allow_external:
            return True
        if m.startswith(_CODEX_DISALLOWED_MODEL_PREFIXES):
            return False
        if not allow_deepseek and m.startswith(("deepseek-", "deepseek/")):
            return False
        return True
    if aid == "claude":
        if allow_external:
            return True
        if _OPENAI_O_SERIES_RE.match(m) or m.startswith(_CLAUDE_DISALLOWED_MODEL_PREFIXES):
            return False
        return True
    if _OPENAI_O_SERIES_RE.match(m) or m.startswith(_GEMINI_DISALLOWED_MODEL_PREFIXES):
        return False
    return True


def sanitize_cli_model_params(
    executor: str,
    params: dict | None,
    *,
    allow_deepseek: bool | None = None,
    allow_external: bool | None = None,
) -> dict:
    """Return a shallow copy of *params* dropping an incompatible foreign CLI model name."""
    if not isinstance(params, dict):
        return {}
    out = dict(params)
    raw_model = str(out.get("model") or "").strip()
    if raw_model and not is_model_compatible_with_cli(
        executor,
        raw_model,
        allow_deepseek=allow_deepseek,
        allow_external=allow_external,
    ):
        out.pop("model", None)
    return out


def is_model_agent_core_enabled(prov_cfg: dict | None = None, model_params: dict | None = None) -> bool:
    """Return True only when Agent Core orchestration is explicitly enabled for a standalone model."""
    mp_val = _normalize_agent_core_flag((model_params or {}).get("agent_core") if isinstance(model_params, dict) else None, strict=False)
    if mp_val == "on":
        return True
    if mp_val == "off":
        return False
    return bool((prov_cfg or {}).get("agent_core", False))


def is_direct_model_agent(db, agent: str, model_params: dict | None = None) -> bool:
    """Return True when *agent* targets `model:*` and Agent Core is disabled (default direct I/O)."""
    pid, _ = parse_model_agent_id(agent)
    if not pid:
        return False
    mp_val = _normalize_agent_core_flag((model_params or {}).get("agent_core") if isinstance(model_params, dict) else None, strict=False)
    if mp_val == "on":
        return False
    if mp_val == "off":
        return True
    cfg = _load_config(db) if db is not None else {}
    stored = (cfg.get("providers") or {}).get(pid)
    return not bool(isinstance(stored, dict) and stored.get("agent_core", False))


def _normalize_model_efforts(raw) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if not isinstance(raw, list):
        return out
    for item in raw:
        eff = str(item.get("effort") if isinstance(item, dict) else item or "").strip().lower()
        if eff in VALID_EFFORTS and eff not in seen:
            seen.add(eff)
            out.append(eff)
    return out


def _sanitize_model_entries(raw) -> list[dict]:
    items: list[dict] = []
    seen: set[str] = set()
    if not isinstance(raw, list):
        return items
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        mid = str(entry.get("id") or "").strip()
        if not mid or not _MODEL_NAME_RE.fullmatch(mid) or mid in seen:
            continue
        lbl = str(entry.get("label") or mid).strip() or mid
        seen.add(mid)
        clean: dict = {"id": mid, "label": lbl}
        effs = _normalize_model_efforts(entry.get("efforts"))
        if effs:
            clean["efforts"] = effs
        def_eff = str(entry.get("default_effort") or "").strip().lower()
        if def_eff in VALID_EFFORTS:
            clean["default_effort"] = def_eff
        items.append(clean)
    return items


def _load_persisted_cli_models(db) -> dict[str, dict]:
    if db is None:
        return {}
    try:
        row = db.execute("SELECT value FROM meta WHERE key=?", (CLI_MODELS_CACHE_KEY,)).fetchone()
    except Exception:
        return {}
    if not row or not row["value"]:
        return {}
    try:
        parsed = json.loads(row["value"])
    except (ValueError, TypeError):
        return {}
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, dict] = {}
    for aid, val in parsed.items():
        if not isinstance(val, dict):
            continue
        models = _sanitize_model_entries(val.get("models"))
        if not models:
            continue
        try:
            updated = int(val.get("updated") or 0)
        except (TypeError, ValueError):
            updated = 0
        out[str(aid).strip().lower()] = {
            "models": models,
            "updated": updated,
            "exe": str(val.get("exe") or "").strip(),
        }
    return out


def _save_persisted_cli_models(db, agent_id: str, models: list[dict[str, str]], exe: str = "") -> None:
    if db is None:
        return
    clean = _sanitize_model_entries(models)
    if not clean:
        return
    aid = str(agent_id or "").strip().lower()
    if not aid:
        return
    cache_map = _load_persisted_cli_models(db)
    cache_map[aid] = {
        "models": clean,
        "updated": int(now()),
        "exe": str(exe or "").strip(),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (CLI_MODELS_CACHE_KEY, json.dumps(cache_map, ensure_ascii=False)),
    )


def _codex_home() -> Path:
    env_home = (os.getenv("CODEX_HOME") or "").strip()
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".codex"


def _host_codex_scan_disabled() -> bool:
    if (os.getenv("CODEX_HOME") or "").strip():
        return False
    return (os.getenv("APLIOT_DISABLE_HOST_AGENT_SCAN") or "").strip().lower() in ("1", "true", "yes", "on")


def _codex_local_defaults() -> dict[str, str]:
    out = {"model": "", "effort": "", "speed": ""}
    scan_disabled = _host_codex_scan_disabled()
    if scan_disabled:
        return out
    config = _codex_home() / "config.toml"
    allow_runtime_params = bool((os.getenv("CODEX_HOME") or "").strip()) or (
        (os.getenv("APLIOT_AGENT_MODE") or "").strip().lower() != "local"
    )
    cache_key = (str(config), allow_runtime_params, scan_disabled)
    now_m = time.monotonic()
    try:
        st = config.stat() if config.is_file() else None
    except OSError:
        st = None
    sig = (int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))), int(st.st_size)) if st is not None else None
    cached = _CODEX_DEFAULTS_CACHE.get(cache_key)
    if cached is not None:
        if sig is not None and cached[1] == sig:
            return dict(cached[2])
        if sig is None and cached[1] is None and (now_m - cached[0]) < 3.0:
            return dict(cached[2])
    if st is None:
        _CODEX_DEFAULTS_CACHE[cache_key] = (now_m, None, dict(out))
        return out
    try:
        if tomllib is not None:
            with config.open("rb") as fp:
                parsed = tomllib.load(fp)
            if isinstance(parsed, dict):
                val = str(parsed.get("model") or "").strip()
                if val and _MODEL_NAME_RE.fullmatch(val):
                    out["model"] = val
                if allow_runtime_params:
                    eff = str(parsed.get("model_reasoning_effort") or "").strip().lower()
                    if eff in VALID_EFFORTS:
                        out["effort"] = eff
                    tier = str(parsed.get("service_tier") or "").strip().lower()
                    feats = parsed.get("features") if isinstance(parsed.get("features"), dict) else {}
                    if tier in ("priority", "fast") or bool(feats.get("fast_mode")):
                        out["speed"] = "fast"
                    elif tier == "standard":
                        out["speed"] = "standard"
            _CODEX_DEFAULTS_CACHE[cache_key] = (now_m, sig, dict(out))
            return out
        raw_txt = config.read_text("utf-8", "replace")
        m_cfg = re.search(r'^model\s*=\s*["\']([^"\']+)["\']', raw_txt, re.M)
        val = m_cfg.group(1).strip() if m_cfg else ""
        if val and _MODEL_NAME_RE.fullmatch(val):
            out["model"] = val
        if allow_runtime_params:
            m_eff = re.search(r'^model_reasoning_effort\s*=\s*["\']([^"\']+)["\']', raw_txt, re.M)
            eff = m_eff.group(1).strip().lower() if m_eff else ""
            if eff in VALID_EFFORTS:
                out["effort"] = eff
            m_tier = re.search(r'^service_tier\s*=\s*["\']([^"\']+)["\']', raw_txt, re.M)
            tier = m_tier.group(1).strip().lower() if m_tier else ""
            if tier in ("priority", "fast"):
                out["speed"] = "fast"
            elif tier == "standard":
                out["speed"] = "standard"
        _CODEX_DEFAULTS_CACHE[cache_key] = (now_m, sig, dict(out))
        return out
    except (OSError, ValueError):
        return out


def _codex_local_model() -> str:
    return _codex_local_defaults()["model"]


def _parse_codex_models_file(path: Path, *, force_refresh: bool = False) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    try:
        st = path.stat()
    except OSError:
        return []
    cache_key = f"codex:{path}"
    sig = (str(path), int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9))), int(st.st_size))
    if not force_refresh:
        cached = _FILE_MODEL_CACHE.get(cache_key)
        if cached and cached[0] == sig:
            return [dict(x) for x in cached[1]]
    try:
        raw = json.loads(path.read_text("utf-8", "replace"))
    except (OSError, ValueError):
        return []
    raw_models = raw.get("models") if isinstance(raw, dict) else (raw if isinstance(raw, list) else None)
    if not isinstance(raw_models, list):
        return []
    sortable: list[tuple[float, int, str, str, list[str], str]] = []
    for idx, m in enumerate(raw_models):
        if not isinstance(m, dict):
            continue
        slug = str(m.get("slug") or m.get("id") or "").strip()
        if not slug or not _MODEL_NAME_RE.fullmatch(slug):
            continue
        vis = str(m.get("visibility") or "").strip().lower()
        if vis in ("hide", "hidden", "disabled"):
            continue
        prio = m.get("priority")
        prio_key = float(prio) if isinstance(prio, (int, float)) else 9999.0
        lbl = str(m.get("display_name") or m.get("label") or slug).strip() or slug
        effs = _normalize_model_efforts(m.get("supported_reasoning_levels") or m.get("efforts"))
        def_eff = str(m.get("default_reasoning_level") or m.get("default_effort") or "").strip().lower()
        if def_eff not in VALID_EFFORTS:
            def_eff = ""
        sortable.append((prio_key, idx, slug, lbl, effs, def_eff))
    sortable.sort(key=lambda item: (item[0], item[1]))
    items: list[dict] = []
    seen: set[str] = set()
    for _, _, slug, lbl, effs, def_eff in sortable:
        if slug in seen:
            continue
        seen.add(slug)
        entry: dict = {"id": slug, "label": lbl}
        if effs:
            entry["efforts"] = effs
        if def_eff:
            entry["default_effort"] = def_eff
        items.append(entry)
    _FILE_MODEL_CACHE[cache_key] = (sig, [dict(x) for x in items])
    return items


def _discover_codex_models(*, force_refresh: bool = False) -> list[dict[str, str]]:
    if _host_codex_scan_disabled():
        return []
    home = _codex_home()
    items = _parse_codex_models_file(home / "models_cache.json", force_refresh=force_refresh)
    if not items:
        items = _parse_codex_models_file(home / "models.json", force_refresh=force_refresh)
    local_m = _codex_local_model()
    if local_m and not any(m["id"] == local_m for m in items):
        return [{"id": local_m, "label": f"{local_m} (本地配置)"}, *items]
    return items


def _parse_agy_models_output(raw_text: str) -> list[dict[str, str]]:
    cleaned = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", raw_text or "")
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw_line in cleaned.splitlines():
        for seg in raw_line.split("\r"):
            s = seg.strip()
            if not s or s.lower().startswith("fetching "):
                continue
            if "\t" in s:
                mid, lbl = s.split("\t", 1)
            else:
                parts = re.split(r"\s{2,}", s, maxsplit=1)
                if len(parts) != 2:
                    continue
                mid, lbl = parts
            mid = mid.strip()
            lbl = lbl.strip() or mid
            if not mid or not _MODEL_NAME_RE.fullmatch(mid) or mid in seen:
                continue
            seen.add(mid)
            items.append({"id": mid, "label": lbl})
    return items


def _discover_agy_models(executable: str = "", *, force_refresh: bool = False, db=None) -> list[dict[str, str]]:
    now_ts = time.monotonic()
    cached = _CLI_MODEL_CACHE.get("antigravity")
    if not force_refresh:
        if cached and (now_ts - cached[0]) < _CLI_MODEL_CACHE_TTL:
            return [dict(x) for x in cached[1]]
        if db is not None:
            persisted = _load_persisted_cli_models(db).get("antigravity")
            if persisted and persisted.get("models"):
                _CLI_MODEL_CACHE["antigravity"] = (now_ts, [dict(x) for x in persisted["models"]])
                return [dict(x) for x in persisted["models"]]
        return [dict(x) for x in cached[1]] if cached else []

    resolved = _find_cli_binary(executable or "agy")
    if resolved:
        try:
            proc = subprocess.run(
                [resolved, "models"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            parsed = _parse_agy_models_output(proc.stdout)
            if parsed:
                _CLI_MODEL_CACHE["antigravity"] = (now_ts, parsed)
                if db is not None:
                    _save_persisted_cli_models(db, "antigravity", parsed, exe=resolved)
                return [dict(x) for x in parsed]
        except (OSError, subprocess.SubprocessError):
            pass
    if cached:
        return [dict(x) for x in cached[1]]
    if db is not None:
        persisted = _load_persisted_cli_models(db).get("antigravity")
        if persisted and persisted.get("models"):
            return [dict(x) for x in persisted["models"]]
    return []


def _claude_local_models_and_default() -> tuple[list[dict[str, str]], str, bool]:
    claude_dir = Path.home() / ".claude"
    cfg_files = [claude_dir / "settings.json", claude_dir / "settings.local.json"]
    default_model = ""
    strict_allowlist = False
    allowlist_models: list[str] = []
    env_models: list[str] = []

    for path in cfg_files:
        if not path.is_file():
            continue
        try:
            parsed = json.loads(path.read_text("utf-8", "replace"))
        except (OSError, ValueError):
            continue
        if not isinstance(parsed, dict):
            continue
        env_map = parsed.get("env") if isinstance(parsed.get("env"), dict) else {}
        cand_def = str(parsed.get("model") or env_map.get("ANTHROPIC_MODEL") or "").strip()
        if cand_def and _MODEL_NAME_RE.fullmatch(cand_def):
            default_model = cand_def
        avail = parsed.get("availableModels")
        if isinstance(avail, list):
            valid_avail = [str(x).strip() for x in avail if isinstance(x, str) and _MODEL_NAME_RE.fullmatch(str(x).strip())]
            if valid_avail:
                strict_allowlist = True
                allowlist_models.extend(valid_avail)
        for env_key in (
            "ANTHROPIC_MODEL",
            "ANTHROPIC_DEFAULT_OPUS_MODEL",
            "ANTHROPIC_DEFAULT_SONNET_MODEL",
            "ANTHROPIC_DEFAULT_HAIKU_MODEL",
        ):
            ev = str(env_map.get(env_key) or "").strip()
            if ev and _MODEL_NAME_RE.fullmatch(ev):
                env_models.append(ev)

    items: list[dict[str, str]] = []
    seen: set[str] = set()
    if strict_allowlist:
        raw_list = [*allowlist_models, *([default_model] if default_model else [])]
    else:
        raw_list = [*([default_model] if default_model else []), *env_models]
    for mid in raw_list:
        if not mid or mid in seen:
            continue
        seen.add(mid)
        items.append({"id": mid, "label": mid})
    return items, default_model, strict_allowlist


def _parse_claude_help_models(raw_text: str) -> list[dict[str, str]]:
    lines = (raw_text or "").splitlines()
    block_lines: list[str] = []
    in_model_opt = False
    for line in lines:
        if not in_model_opt:
            if re.search(r"(?:^|\s)--model\b", line):
                in_model_opt = True
                block_lines.append(line)
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("-"):
            break
        block_lines.append(line)
    if not block_lines:
        return []
    block = "\n".join(block_lines)
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for mid in re.findall(r"'([A-Za-z0-9._:/@-]{1,120})'", block):
        if mid in seen:
            continue
        seen.add(mid)
        items.append({"id": mid, "label": mid})
    return items


def _discover_claude_models(executable: str = "", *, force_refresh: bool = False, db=None) -> list[dict[str, str]]:
    local_models, _, strict_allowlist = _claude_local_models_and_default()
    if strict_allowlist:
        return local_models

    now_ts = time.monotonic()
    cached = _CLI_MODEL_CACHE.get("claude")
    help_models: list[dict[str, str]] = []
    if not force_refresh:
        if cached and (now_ts - cached[0]) < _CLI_MODEL_CACHE_TTL:
            help_models = [dict(x) for x in cached[1]]
        elif db is not None:
            persisted = _load_persisted_cli_models(db).get("claude")
            if persisted and persisted.get("models"):
                help_models = [dict(x) for x in persisted["models"]]
                _CLI_MODEL_CACHE["claude"] = (now_ts, [dict(x) for x in help_models])
        elif cached:
            help_models = [dict(x) for x in cached[1]]
    else:
        resolved = _find_cli_binary(executable or "claude")
        if resolved:
            try:
                proc = subprocess.run(
                    [resolved, "--help"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                parsed = _parse_claude_help_models(proc.stdout)
                if parsed:
                    help_models = parsed
                    _CLI_MODEL_CACHE["claude"] = (now_ts, parsed)
                    if db is not None:
                        _save_persisted_cli_models(db, "claude", parsed, exe=resolved)
            except (OSError, subprocess.SubprocessError):
                pass
        if not help_models:
            if cached:
                help_models = [dict(x) for x in cached[1]]
            elif db is not None:
                persisted = _load_persisted_cli_models(db).get("claude")
                if persisted and persisted.get("models"):
                    help_models = [dict(x) for x in persisted["models"]]

    merged: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in [*local_models, *help_models]:
        mid = m["id"]
        if mid in seen:
            continue
        seen.add(mid)
        merged.append(dict(m))
    return merged


def discover_cli_models(agent_id: str, executable: str = "", *, force_refresh: bool = False, db=None) -> list[dict[str, str]]:
    aid = str(agent_id or "").strip().lower()
    if aid == "codex":
        return _discover_codex_models(force_refresh=force_refresh)
    if aid == "antigravity":
        return _discover_agy_models(executable, force_refresh=force_refresh, db=db)
    if aid == "claude":
        return _discover_claude_models(executable, force_refresh=force_refresh, db=db)
    return []


def cli_agent_model(agent_id: str, db=None, cfg: dict | None = None) -> str:
    aid = str(agent_id or "").strip().lower()
    if cfg is not None:
        models_map = (cfg.get("cli_overrides") or {}).get("models") or {}
        return str(models_map.get(aid) or "").strip() if isinstance(models_map, dict) else ""
    if db is not None:
        loaded = _load_config(db)
        models_map = (loaded.get("cli_overrides") or {}).get("models") or {}
        return str(models_map.get(aid) or "").strip() if isinstance(models_map, dict) else ""
    mem_models = _CLI_PROCESS_OVERRIDES.get("models") or {}
    return str(mem_models.get(aid) or "").strip() if isinstance(mem_models, dict) else ""


def cli_agent_params(agent_id: str, db=None, cfg: dict | None = None) -> dict[str, str]:
    aid = str(agent_id or "").strip().lower()
    overrides = None
    if cfg is not None:
        overrides = cfg.get("cli_overrides") or {}
    elif db is not None:
        overrides = _load_config(db).get("cli_overrides") or {}
    else:
        overrides = _CLI_PROCESS_OVERRIDES
    params_map = overrides.get("params") if isinstance(overrides, dict) else {}
    raw = params_map.get(aid) if isinstance(params_map, dict) else {}
    out = normalize_model_params(raw if isinstance(raw, dict) else {}, strict=False)
    model_fallback = cli_agent_model(aid, db=db, cfg=cfg)
    if not out["model"] and model_fallback:
        out["model"] = model_fallback
    return out


def _compute_enabled_model_agents(cfg: dict, secrets_map: dict[str, str] | None = None) -> list[str]:
    s_map = secrets_map if secrets_map is not None else {}
    out: list[str] = []
    for pid in all_provider_ids(cfg):
        ent = _resolved_provider_entry(pid, cfg, s_map)
        if ent and ent["ready"] and ent["worker_enabled"]:
            out.append(f"model:{pid}")
            for pm in ent.get("pinned_models") or []:
                aid = f"model:{pid}:{pm}"
                if pm != ent["model"] and aid not in out:
                    out.append(aid)
    return out


def enabled_model_agents(db=None, store_root: Path | str | None = None) -> list[str]:
    if db is not None:
        cfg = _load_config(db)
        secrets_map = _read_secrets(store_root)
        return _compute_enabled_model_agents(cfg, secrets_map)
    cached = _CLI_PROCESS_OVERRIDES.get("enabled_model_agents")
    return list(cached) if isinstance(cached, list) else []


def _apply_process_overrides(
    cfg: dict,
    secrets_map: dict[str, str] | None = None,
    *,
    custom_agents_list: list[dict] | None = None,
) -> None:
    overrides = cfg.get("cli_overrides") or {}
    enabled_agents = overrides.get("enabled_agents")
    if isinstance(enabled_agents, dict):
        _CLI_PROCESS_OVERRIDES["enabled_agents"] = {str(k): bool(v) for k, v in enabled_agents.items()}
    else:
        _CLI_PROCESS_OVERRIDES["enabled_agents"] = {}
    models_map = overrides.get("models")
    if isinstance(models_map, dict):
        _CLI_PROCESS_OVERRIDES["models"] = {
            str(k).strip().lower(): str(v).strip()
            for k, v in models_map.items()
            if str(v or "").strip()
        }
    else:
        _CLI_PROCESS_OVERRIDES["models"] = {}
    params_map = overrides.get("params")
    if isinstance(params_map, dict):
        _CLI_PROCESS_OVERRIDES["params"] = {
            str(k).strip().lower(): compact_model_params(v)
            for k, v in params_map.items()
            if isinstance(v, dict)
        }
    else:
        _CLI_PROCESS_OVERRIDES["params"] = {}
    for k in ("codex", "claude", "antigravity", "gemini"):
        v = str(overrides.get(k) or "").strip()
        if v:
            _CLI_PROCESS_OVERRIDES[k] = v
        else:
            _CLI_PROCESS_OVERRIDES.pop(k, None)
    if isinstance(overrides.get("deepseek_worker"), bool):
        _CLI_PROCESS_OVERRIDES["deepseek_worker"] = overrides["deepseek_worker"]
    else:
        _CLI_PROCESS_OVERRIDES.pop("deepseek_worker", None)
    if secrets_map is not None:
        _CLI_PROCESS_OVERRIDES["enabled_model_agents"] = _compute_enabled_model_agents(cfg, secrets_map)
    model_cua_pids: set[str] = set()
    raw_provs = cfg.get("providers") or {}
    if isinstance(raw_provs, dict):
        for pid, pdata in raw_provs.items():
            if isinstance(pdata, dict) and bool(pdata.get("agent_core", False)) and bool(pdata.get("use_cua", True)):
                model_cua_pids.add(str(pid).strip().lower())
    _CLI_PROCESS_OVERRIDES["model_cua_pids"] = sorted(model_cua_pids)
    if custom_agents_list is None:
        from . import custom_agents
        custom_agents_list = custom_agents.list_custom_agents(cfg=cfg)
    _CLI_PROCESS_OVERRIDES["custom_agents"] = [
        c["id"] for c in custom_agents_list if c.get("healthy_for_auto")
    ]


def is_model_cua_ready(agent_id: str, db=None, store_root: Path | str | None = None) -> bool:
    pid, _ = parse_model_agent_id(agent_id)
    if not pid:
        return False
    if db is not None:
        prov = resolve_active_provider(db, store_root, pid)
        return bool(prov and bool(prov.get("agent_core", False)) and bool(prov.get("use_cua", True)))
    cached = _CLI_PROCESS_OVERRIDES.get("model_cua_pids")
    return pid in cached if isinstance(cached, list) else False


def cached_custom_agent_ids() -> list[str]:
    cached = _CLI_PROCESS_OVERRIDES.get("custom_agents")
    return list(cached) if isinstance(cached, list) else []


def sync_runtime_overrides(db, store_root: Path | str | None = None) -> None:
    cfg = _load_config(db)
    secrets_map = _read_secrets(store_root)
    _apply_process_overrides(cfg, secrets_map)


def is_cli_agent_enabled(agent_id: str, db=None, cfg: dict | None = None) -> bool:
    aid = str(agent_id or "").strip().lower()
    env_enabled = [x.strip().lower() for x in (os.getenv("APLIOT_ENABLED_AGENTS") or "").split(",") if x.strip()]
    if aid and aid in env_enabled:
        return True
    if cfg is not None:
        enabled_map = (cfg.get("cli_overrides") or {}).get("enabled_agents") or {}
        if isinstance(enabled_map, dict) and aid in enabled_map:
            return bool(enabled_map[aid])
        return False
    if db is not None:
        loaded = _load_config(db)
        enabled_map = (loaded.get("cli_overrides") or {}).get("enabled_agents") or {}
        if isinstance(enabled_map, dict) and aid in enabled_map:
            return bool(enabled_map[aid])
        return False
    mem_map = _CLI_PROCESS_OVERRIDES.get("enabled_agents") or {}
    return bool(mem_map.get(aid, False)) if isinstance(mem_map, dict) else False


def cli_override_bin(cli_name: str, db=None) -> str:
    if db is not None:
        cfg = _load_config(db)
        val = str((cfg.get("cli_overrides") or {}).get(cli_name) or "").strip()
        if val:
            return val
    return str(_CLI_PROCESS_OVERRIDES.get(cli_name) or "").strip()


def deepseek_worker_enabled(db=None) -> bool:
    env_flag = (os.getenv("APLIOT_ENABLE_DEEPSEEK_WORKER") or "").strip().lower()
    if env_flag in ("1", "true", "on"):
        return True
    if env_flag in ("0", "false", "off"):
        return False
    if db is not None:
        cfg = _load_config(db)
        ov = (cfg.get("cli_overrides") or {}).get("deepseek_worker")
        if isinstance(ov, bool):
            return ov
    ov_mem = _CLI_PROCESS_OVERRIDES.get("deepseek_worker")
    return bool(ov_mem) if isinstance(ov_mem, bool) else False


def _is_loopback_or_private_host(host: str) -> bool:
    clean = (host or "").strip().lower()
    if clean in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        ip = ipaddress.ip_address(clean)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def validate_provider_base_url(raw_url: str, default_url: str) -> str:
    val = str(raw_url or "").strip() or default_url
    parsed = urllib.parse.urlsplit(val)
    scheme = (parsed.scheme or "").lower()
    host = parsed.hostname or ""
    if not host:
        raise Problem("请填写有效的接口地址（如 https://api.openai.com/v1）")
    if scheme == "https":
        return val.rstrip("/")
    if scheme == "http" and _is_loopback_or_private_host(host):
        return val.rstrip("/")
    raise Problem("远程模型接口必须使用 HTTPS，仅本机或私网地址可使用 HTTP")


def list_cli_agents(db=None, cfg: dict | None = None) -> list[dict]:
    cfg = cfg if cfg is not None else (_load_config(db) if db is not None else {"cli_overrides": {}})
    overrides = cfg.get("cli_overrides") or {}
    codex_exe = (os.getenv("APLIOT_CODEX_BIN") or str(overrides.get("codex") or "") or "codex").strip()
    claude_exe = (os.getenv("APLIOT_CLAUDE_BIN") or str(overrides.get("claude") or "") or "claude").strip()
    agy_exe = (os.getenv("APLIOT_AGY_BIN") or str(overrides.get("antigravity") or "") or "agy").strip()
    gemini_exe = (os.getenv("APLIOT_GEMINI_BIN") or str(overrides.get("gemini") or "") or "gemini").strip()
    specs = [
        ("codex", "Codex", codex_exe, "支持后台工位研发/文稿与对话桥接", True),
        ("claude", "Claude Code", claude_exe, "使用本机已登录的 Anthropic Claude Code CLI 承接任务", True),
        ("antigravity", "Antigravity", agy_exe, "支持本机全能力、桌面 Cua 与专属 Chrome", True),
        ("gemini", "Gemini", gemini_exe, "使用本机安装的 Google Gemini CLI (@google/gemini-cli)", True),
    ]
    cli_health_map = cfg.get("cli_health") if isinstance(cfg.get("cli_health"), dict) else {}
    items = []
    for cid, label, exe, desc, worker_supported in specs:
        resolved = _find_cli_binary(exe)
        installed = bool(resolved)
        enabled = installed and is_cli_agent_enabled(cid, db=db, cfg=cfg)
        selected_model = cli_agent_model(cid, db=db, cfg=cfg)
        cli_params = cli_agent_params(cid, db=db, cfg=cfg)
        supports_model = cid in ("codex", "claude", "antigravity")
        model_choices = discover_cli_models(cid, exe, force_refresh=False, db=db) if supports_model else []
        local_default_effort = ""
        local_default_speed = ""
        if cid == "codex":
            cdx_local = _codex_local_defaults()
            local_default_model = cdx_local["model"]
            local_default_effort = cdx_local["effort"]
            local_default_speed = cdx_local["speed"]
        elif cid == "claude":
            local_default_model = _claude_local_models_and_default()[1]
        else:
            local_default_model = ""
        if selected_model and not any(m["id"] == selected_model for m in model_choices):
            model_choices.insert(0, {"id": selected_model, "label": f"{selected_model} (自定义)"})
        raw_h = cli_health_map.get(cid) if isinstance(cli_health_map.get(cid), dict) else {}
        h_verified = int(raw_h.get("verified_at") or 0)
        h_checked = int(raw_h.get("last_checked_at") or 0) or h_verified
        h_ms = max(0, int(raw_h.get("last_latency_ms") or 0))
        h_err = str(raw_h.get("last_error") or "")[:260]
        h_status = str(raw_h.get("health_status") or "").strip().lower()
        if not installed:
            h_status = "missing"
        elif h_status not in ("healthy", "untested", "auth_required", "config_error", "missing", "error"):
            h_status = "error" if h_err else ("healthy" if h_verified > 0 else "untested")
        items.append({
            "id": cid,
            "label": label,
            "executable": exe,
            "path": resolved or "",
            "installed": installed,
            "enabled": enabled,
            "status": "enabled" if enabled else ("candidate" if installed else "missing"),
            "worker_supported": worker_supported,
            "desc": desc,
            "model": selected_model,
            "local_default_model": local_default_model,
            "local_default_effort": local_default_effort,
            "local_default_speed": local_default_speed,
            "effort": cli_params["effort"],
            "speed": cli_params["speed"],
            "context_window": cli_params["context_window"],
            "capabilities": dict(CLI_CAPABILITIES.get(cid, {"model": supports_model, "efforts": [], "speeds": [], "context_windows": []})),
            "models": model_choices,
            "supports_model_select": supports_model,
            "supports_model_refresh": supports_model,
            "verified_at": h_verified,
            "last_checked_at": h_checked,
            "last_latency_ms": h_ms,
            "health_status": h_status,
            "health_summary": str(raw_h.get("health_summary") or "")[:120],
            "last_error": h_err,
            "fix_kind": str(raw_h.get("fix_kind") or ""),
            "fix_label": str(raw_h.get("fix_label") or "")[:24],
            "fix_command": str(raw_h.get("fix_command") or "")[:160],
            "env_key_hint": str(raw_h.get("env_key_hint") or "")[:48],
        })
    return items


def prepare_refresh_cli_models(db, agent_id: str = "antigravity") -> dict:
    aid = str(agent_id or "antigravity").strip().lower()
    if aid.startswith("cli:"):
        from . import custom_agents
        ca = next((c for c in custom_agents.list_custom_agents(db) if c["id"] == aid), None)
        if not ca:
            raise Problem("未找到该生态 Agent", 404)
        return {"agent": aid, "exe": ca.get("resolved_bin") or ca.get("command") or "", "custom_manifest": ca}
    if aid not in ("codex", "claude", "antigravity"):
        raise Problem("不支持刷新该 Agent 的模型列表", 400)
    cfg = _load_config(db)
    overrides = cfg.get("cli_overrides") or {}
    default_bins = {"codex": "codex", "claude": "claude", "antigravity": "agy"}
    exe = (os.getenv(f"APLIOT_{'AGY' if aid == 'antigravity' else aid.upper()}_BIN") or str(overrides.get(aid) or "") or default_bins[aid]).strip()
    return {"agent": aid, "exe": exe}


def run_refresh_cli_models_unlocked(plan: dict) -> list[dict[str, str]]:
    if plan.get("custom_manifest"):
        from . import custom_agents
        return custom_agents.discover_custom_cli_models(plan["custom_manifest"], force_refresh=True, db=None)
    return discover_cli_models(plan["agent"], plan["exe"], force_refresh=True, db=None)


def commit_refresh_cli_models(db, store_root: Path | str | None, plan: dict, models: list[dict[str, str]]) -> dict:
    aid = plan["agent"]
    exe = plan["exe"]
    if aid in ("antigravity", "claude") or aid.startswith("cli:"):
        if models:
            resolved = exe if aid.startswith("cli:") else (_find_cli_binary(exe or ("agy" if aid == "antigravity" else "claude")) or exe)
            _save_persisted_cli_models(db, aid, models, exe=resolved)
        else:
            persisted = _load_persisted_cli_models(db).get(aid)
            if persisted and persisted.get("models"):
                models = [dict(x) for x in persisted["models"]]
    return {"agent": aid, "models": models, "providers": list_providers(db, store_root)}


def refresh_cli_models(db, store_root: Path | str | None, agent_id: str = "antigravity") -> dict:
    plan = prepare_refresh_cli_models(db, agent_id)
    models = run_refresh_cli_models_unlocked(plan)
    return commit_refresh_cli_models(db, store_root, plan, models)


def _startup_chat_agent(db) -> str:
    """One startup hint. Never change the user's engine or read conversation content."""
    from . import composer_models
    selected = composer_models.bot_default(db, "master")
    if selected:
        return str(selected.get("agent") or "").strip().lower()
    latest = db.execute("""
        SELECT a.runtime FROM secretary_turn_traces t JOIN agent_messages a ON a.id=t.reply
        WHERE t.bot='master' AND t.outcome='ok'
        ORDER BY t.created DESC, t.rowid DESC LIMIT 1
    """).fetchone()
    runtime = str(latest[0] or "") if latest else ""
    return runtime.removeprefix("cli-light:") if runtime.startswith("cli-light:") else ""


def _warm_chat_router(store, agent: str, executable: str, cfg: dict) -> None:
    """Start at most one tool-free process. Execution lanes start with real work."""
    from . import acp_client, codex_client
    router = store.root / ".veeco_router_cwd"
    if agent == "antigravity" and acp_client.is_agy_acp_enabled():
        router.mkdir(mode=0o700, parents=True, exist_ok=True)
        acp_client.warmup_pool_async(executable, full_local=False, work_dir=str(router), lanes=("quick",))
    elif agent == "codex" and codex_client.is_enabled():
        model = cli_agent_model("codex", cfg=cfg) or _codex_local_defaults().get("model", "")
        codex_client.warmup_router_async(executable, base_dir=store.root, work_dir=str(router),
                                        explicit_model=model)


def warmup_cli_models(store, *, force: bool = False) -> None:
    """On startup prepare only the main chat CLI. Explicit refresh retains full discovery."""
    if store is None:
        return
    from . import custom_agents
    with store.read() as db:
        agent = "" if force else _startup_chat_agent(db)
        cfg = _load_config(db)
        if not force and (agent not in ("codex", "antigravity", "claude")
                          or not is_cli_agent_enabled(agent, cfg=cfg)):
            return
        persisted = _load_persisted_cli_models(db)
        custom_list = custom_agents.list_custom_agents(db, cfg) if force else []
    overrides = cfg.get("cli_overrides") or {}
    codex_exe = (os.getenv("APLIOT_CODEX_BIN") or str(overrides.get("codex") or "") or "codex").strip()
    if force or agent == "codex":
        resolved = _find_cli_binary(codex_exe)
        if resolved:
            _discover_codex_models(force_refresh=force)
            if not force:
                _warm_chat_router(store, agent, resolved, cfg)

    cur_unix = int(now())
    targets = (
        ("claude", (os.getenv("APLIOT_CLAUDE_BIN") or str(overrides.get("claude") or "") or "claude").strip()),
        ("antigravity", (os.getenv("APLIOT_AGY_BIN") or str(overrides.get("antigravity") or "") or "agy").strip()),
    )
    discovered: list[tuple[str, list[dict[str, str]], str]] = []
    for aid, exe in targets:
        if not force and agent != aid:
            continue
        resolved = _find_cli_binary(exe)
        if not resolved:
            continue
        if not force and agent == "antigravity":
            _warm_chat_router(store, agent, resolved, cfg)
        prev = persisted.get(aid)
        if not force and prev and prev.get("models") and (cur_unix - int(prev.get("updated") or 0)) < _CLI_MODEL_CACHE_TTL:
            _CLI_MODEL_CACHE[aid] = (time.monotonic(), [dict(x) for x in prev["models"]])
            continue
        models = discover_cli_models(aid, resolved, force_refresh=True, db=None)
        if models:
            discovered.append((aid, models, resolved))

    # A custom health probe can submit a real prompt. Keep it out of automatic startup.
    enabled_custom = [c for c in custom_list if c.get("enabled") and c.get("installed")]
    probe_results: dict[str, dict] = {}
    probe_plan = {"builtin_targets": [], "custom_targets": enabled_custom}
    if enabled_custom:
        try:
            probe_results = custom_agents.run_check_all_custom_agents_probes(probe_plan)
        except Exception:
            probe_results = {}

    for ca in enabled_custom:
        aid = ca["id"]
        if not ca.get("supports_model_refresh"):
            continue
        prev = persisted.get(aid)
        if not force and prev and prev.get("models") and (cur_unix - int(prev.get("updated") or 0)) < _CLI_MODEL_CACHE_TTL:
            custom_agents._CUSTOM_CLI_MODELS_CACHE[aid] = (time.monotonic(), [dict(x) for x in prev["models"]])
            continue
        models = custom_agents.discover_custom_cli_models(ca, force_refresh=True, db=None)
        if models:
            discovered.append((aid, models, str(ca.get("resolved_bin") or ca.get("command") or "")))

    if discovered or probe_results:
        with store.tx() as db:
            for aid, models, resolved in discovered:
                _save_persisted_cli_models(db, aid, models, exe=resolved)
            if probe_results:
                try:
                    custom_agents.commit_check_all_custom_agents_results(
                        db, probe_plan, probe_results
                    )
                except Exception:
                    pass


def warmup_cli_models_async(store) -> None:
    global _WARMUP_RUNNING
    if store is None:
        return
    with _WARMUP_LOCK:
        if _WARMUP_RUNNING:
            return
        _WARMUP_RUNNING = True

    def _run() -> None:
        global _WARMUP_RUNNING
        try:
            warmup_cli_models(store, force=False)
        except Exception:
            pass
        finally:
            with _WARMUP_LOCK:
                _WARMUP_RUNNING = False

    threading.Thread(target=_run, name="apliot-cli-model-warmup", daemon=True).start()


def _resolved_provider_entry(
    pid: str,
    cfg: dict,
    secrets_map: dict[str, str],
    *,
    allow_env_unconfigured: bool = False,
) -> dict | None:
    preset = PROVIDER_PRESETS.get(pid)
    stored = (cfg.get("providers") or {}).get(pid) or {}
    has_stored = bool(isinstance(stored, dict) and stored)
    if not preset:
        if not (is_custom_connection_id(pid) and has_stored):
            return None
        raw_proto = str(stored.get("protocol") or "openai").strip().lower()
        protocol = raw_proto if raw_proto in VALID_PROTOCOLS else "openai"
        default_base_by_proto = {
            "anthropic": "https://api.anthropic.com/v1",
            "gemini": "https://generativelanguage.googleapis.com/v1beta",
            "openai_responses": "https://api.openai.com/v1",
            "openai": "https://api.openai.com/v1",
        }
        preset = {
            "id": pid,
            "label": str(stored.get("label") or pid),
            "protocol": protocol,
            "default_base": default_base_by_proto.get(protocol, "https://api.openai.com/v1"),
            "env_key": "",
            "models": [],
            "default_model": str(stored.get("model") or "gpt-4o-mini"),
            "key_optional": bool(stored.get("key_optional", False)) or _is_loopback_base_str(str(stored.get("base_url") or "")),
            "capabilities": {"model": True, "efforts": ["none", "minimal", "low", "medium", "high", "xhigh", "max"], "speeds": ["standard", "fast"], "context_windows": ["128k", "200k", "400k", "1m"]},
            "hint": "自定义多模型连接 · 支持多协议、推理超参、请求头/体覆盖与自由模型挂载",
        }

    saved_secret = (secrets_map.get(pid) or "").strip() if has_stored else ""
    env_secret = ""
    if has_stored or allow_env_unconfigured:
        env_secret = (os.getenv(preset["env_key"]) or "").strip() if preset.get("env_key") else ""
        if pid == "deepseek" and not env_secret:
            env_secret = (os.getenv("DEEPSEEK_API_KEY") or "").strip()

    key_val = saved_secret or env_secret
    key_source = "saved" if saved_secret else ("env" if env_secret else "none")
    base_url = str(stored.get("base_url") or preset["default_base"]).strip().rstrip("/")
    if pid == "deepseek" and not stored.get("base_url") and os.getenv("DEEPSEEK_BASE_URL"):
        base_url = os.getenv("DEEPSEEK_BASE_URL", preset["default_base"]).strip().rstrip("/")
    model = str(stored.get("model") or preset["default_model"]).strip() or preset["default_model"]
    if pid == "deepseek" and not stored.get("model") and os.getenv("APLIOT_DEEPSEEK_MODEL"):
        model = os.getenv("APLIOT_DEEPSEEK_MODEL", preset["default_model"]).strip()

    fetched = [str(m).strip() for m in (stored.get("fetched_models") or []) if isinstance(m, str) and str(m).strip()][:120]
    models: list[str] = []
    for m in [model, *(preset.get("models") or []), *fetched]:
        if m and m not in models:
            models.append(m)

    pinned_raw = [str(m).strip() for m in (stored.get("pinned_models") or []) if isinstance(m, str) and str(m).strip()][:24]
    pinned_models = list(dict.fromkeys(pinned_raw))

    enabled = bool(stored.get("enabled", True))
    key_optional = bool(stored.get("key_optional")) if "key_optional" in stored else (bool(preset.get("key_optional")) or _is_loopback_base_str(base_url))
    has_custom_endpoint = (pid == "custom" or is_custom_connection_id(pid) or key_optional) and bool(
        has_stored and (key_val or (key_optional and (stored.get("base_url") or stored.get("model"))))
    )
    custom_configured = bool(enabled and has_custom_endpoint)
    ready = bool(enabled and (key_val or custom_configured))
    manually_configured = bool(has_stored and (key_val or has_custom_endpoint))
    worker_enabled = bool(stored.get("worker_enabled", False)) and ready
    agent_core = bool(stored.get("agent_core", False))
    use_cua = bool(stored.get("use_cua", True))
    stored_params = normalize_model_params(stored, strict=False)
    resolved_proto = str(stored.get("protocol") or preset["protocol"] or "openai").strip().lower()
    if resolved_proto not in VALID_PROTOCOLS:
        resolved_proto = "openai"
    return {
        "id": pid,
        "agent_id": f"model:{pid}",
        "label": str(stored.get("label") or preset["label"]),
        "protocol": resolved_proto,
        "custom_connection": is_custom_connection_id(pid),
        "base_url": base_url,
        "model": model,
        "models": models,
        "fetched_models": fetched,
        "pinned_models": pinned_models,
        "effort": stored_params["effort"],
        "speed": stored_params["speed"],
        "context_window": stored_params["context_window"],
        "api_key_header": str(stored.get("api_key_header") or ""),
        "max_tokens": stored.get("max_tokens") if isinstance(stored.get("max_tokens"), int) else None,
        "temperature": stored.get("temperature") if isinstance(stored.get("temperature"), (int, float)) else None,
        "top_p": stored.get("top_p") if isinstance(stored.get("top_p"), (int, float)) else None,
        "thinking_budget": stored.get("thinking_budget") if isinstance(stored.get("thinking_budget"), int) else None,
        "timeout_sec": stored.get("timeout_sec") if isinstance(stored.get("timeout_sec"), int) else None,
        "extra_headers": _normalize_extra_headers(stored.get("extra_headers"), strict=False),
        "extra_body": _normalize_extra_body(stored.get("extra_body"), strict=False),
        "pricing": _normalize_pricing_spec(stored.get("pricing"), strict=False),
        "capabilities": dict(preset.get("capabilities") or {"model": True, "efforts": [], "speeds": [], "context_windows": []}),
        "env_key": preset.get("env_key") or "",
        "key_configured": bool(key_val) or custom_configured,
        "key_source": key_source,
        "key_masked": mask_secret(key_val),
        "key_optional": key_optional,
        "enabled": enabled,
        "manually_configured": manually_configured,
        "worker_enabled": worker_enabled,
        "agent_core": agent_core,
        "use_cua": use_cua,
        "ready": ready,
        "verified_at": int(stored.get("verified_at") or 0),
        "last_error": str(stored.get("last_error") or ""),
        "hint": preset["hint"],
        "_secret": key_val,
    }


def _is_loopback_base_str(url: str) -> bool:
    try:
        host = urllib.parse.urlsplit(str(url or "")).hostname or ""
        return _is_loopback_or_private_host(host)
    except Exception:
        return False


LOCAL_PROVIDER_TOKENS = ("ollama", "omlx", "lmstudio", "vllm", "local")


def is_local_provider(entry_or_pid) -> bool:
    """Return True when a provider entry or id represents a local loopback/offline model server."""
    if isinstance(entry_or_pid, dict):
        pid = str(entry_or_pid.get("id") or "").strip().lower()
        base = str(entry_or_pid.get("base_url") or "").strip()
        label = str(entry_or_pid.get("label") or "").strip().lower()
        if base and _is_loopback_base_str(base):
            return True
        if pid in ("ollama", "omlx", "lmstudio"):
            return True
        if pid.startswith(CUSTOM_CONN_PREFIX) and any(tok in pid for tok in ("ollama", "omlx", "lmstudio")):
            return True
        if any(tok in label for tok in ("ollama", "omlx", "lm studio", "本机")):
            return True
        return False
    pid = str(entry_or_pid or "").strip().lower()
    if pid.startswith("model:"):
        pid = pid.split(":", 2)[1]
    return pid in ("ollama", "omlx", "lmstudio") or (
        pid.startswith(CUSTOM_CONN_PREFIX) and any(tok in pid for tok in ("ollama", "omlx", "lmstudio"))
    )


def agent_priority_order(cfg: dict | None = None) -> list[str]:
    """Return user-ordered priority list of built-in/custom agents (default: list order)."""
    default_order = ["codex", "claude", "antigravity", "deepseek", "grokbot"]
    routing = (cfg or {}).get("routing") if isinstance((cfg or {}).get("routing"), dict) else {}
    raw_order = routing.get("agent_order") if isinstance(routing.get("agent_order"), list) else []
    cleaned: list[str] = []
    for item in raw_order:
        aid = normalize_agent_spec(str(item or ""))
        if aid and aid != "auto" and aid != "local" and aid not in cleaned:
            cleaned.append(aid)
    for aid in default_order:
        if aid not in cleaned:
            cleaned.append(aid)
    return cleaned


def resolve_default_engine(
    db=None,
    store_root: Path | str | None = None,
    *,
    cfg: dict | None = None,
    items: list[dict] | None = None,
    cli_agents: list[dict] | None = None,
    custom_agents_list: list[dict] | None = None,
) -> dict:
    """Deterministic zero-preference default engine:
    1. First enabled & non-broken Agent in priority list order.
    2. Otherwise first ready cloud Model provider.
    3. Otherwise first ready local Model provider.
    """
    from . import custom_agents as ca_mod

    loaded = cfg if cfg is not None else (_load_config(db) if db is not None else {})
    cli_list = cli_agents if cli_agents is not None else list_cli_agents(db, loaded)
    c_list = custom_agents_list if custom_agents_list is not None else ca_mod.list_custom_agents(db, loaded)
    if items is None:
        secrets_map = _read_secrets(store_root)
        items = [
            ent
            for pid in all_provider_ids(loaded)
            if (ent := _resolved_provider_entry(pid, loaded, secrets_map)) is not None
        ]

    order = agent_priority_order(loaded)
    bad_states = {"auth_required", "config_error", "missing", "error"}
    cli_by_id = {c["id"]: c for c in cli_list if isinstance(c, dict) and c.get("id")}
    custom_by_id = {c["id"]: c for c in c_list if isinstance(c, dict) and c.get("id")}

    agent_candidates: list[tuple[str, str, bool]] = []
    seen_agents: set[str] = set()
    for aid in order:
        if aid in cli_by_id:
            c = cli_by_id[aid]
            if c.get("enabled"):
                seen_agents.add(aid)
                agent_candidates.append((aid, str(c.get("label") or aid), str(c.get("health_status") or "") not in bad_states))
        elif aid in custom_by_id:
            ca = custom_by_id[aid]
            if ca.get("enabled"):
                seen_agents.add(aid)
                agent_candidates.append((aid, str(ca.get("name") or aid), str(ca.get("health_status") or "") not in bad_states))
    for c in cli_list:
        aid = c.get("id")
        if aid and aid not in seen_agents and c.get("enabled"):
            seen_agents.add(aid)
            agent_candidates.append((aid, str(c.get("label") or aid), str(c.get("health_status") or "") not in bad_states))
    for ca in c_list:
        aid = ca.get("id")
        if aid and aid not in seen_agents and ca.get("enabled"):
            seen_agents.add(aid)
            agent_candidates.append((aid, str(ca.get("name") or aid), str(ca.get("health_status") or "") not in bad_states))

    # Prefer healthy enabled agent first, then any enabled agent
    for aid, lbl, healthy in agent_candidates:
        if healthy:
            return {"agent": aid, "label": lbl, "kind": "agent", "is_local": False, "reason": "默认使用列表首个已启用 Agent"}
    if agent_candidates:
        aid, lbl, _ = agent_candidates[0]
        return {"agent": aid, "label": lbl, "kind": "agent", "is_local": False, "reason": "默认使用列表首个已启用 Agent"}

    ready_models = [p for p in items if isinstance(p, dict) and p.get("ready") and p.get("worker_enabled")]
    cloud_models = [p for p in ready_models if not is_local_provider(p)]
    local_models = [p for p in ready_models if is_local_provider(p)]

    for bucket, kind, reason in (
        (cloud_models, "cloud_model", "无可用 Agent，默认使用首个云端模型"),
        (local_models, "local_model", "无可用 Agent 与云端模型，使用首个本机模型"),
    ):
        if not bucket:
            continue
        preferred = next((p for p in bucket if p.get("worker_enabled")), bucket[0])
        return {
            "agent": f"model:{preferred['id']}",
            "label": f"{preferred.get('label') or preferred['id']} ({preferred.get('model') or ''})".strip(),
            "kind": kind,
            "is_local": kind == "local_model",
            "reason": reason,
        }
    return {"agent": "", "label": "未配置", "kind": "none", "is_local": False, "reason": "尚未启用任何 Agent 或模型"}


def list_model_agents(items: list[dict]) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    # Keep cloud models ahead of local models in picker/default order
    ordered_items = [p for p in items if p and not is_local_provider(p)] + [p for p in items if p and is_local_provider(p)]
    for p in ordered_items:
        if not p or not p.get("ready"):
            continue
        pid = p["id"]
        local_flag = is_local_provider(p)
        primary_aid = f"model:{pid}"
        if primary_aid not in seen:
            seen.add(primary_aid)
            out.append({
                "agent_id": primary_aid,
                "provider_id": pid,
                "label": p["label"],
                "model": p["model"],
                "protocol": p.get("protocol") or "openai",
                "is_pinned": False,
                "is_local": local_flag,
                "worker_enabled": bool(p.get("worker_enabled")),
                "agent_core": bool(p.get("agent_core", False)),
            })
        for pm in p.get("pinned_models") or []:
            if not pm or pm == p["model"]:
                continue
            aid = f"model:{pid}:{pm}"
            if aid not in seen:
                seen.add(aid)
                out.append({
                    "agent_id": aid,
                    "provider_id": pid,
                    "label": f"{p['label']} · {pm}",
                    "model": pm,
                    "protocol": p.get("protocol") or "openai",
                    "is_pinned": True,
                    "is_local": local_flag,
                    "worker_enabled": bool(p.get("worker_enabled")),
                    "agent_core": bool(p.get("agent_core", False)),
                })
    return out


def _determine_active_id(cfg: dict, entries: list[dict]) -> str:
    by_id = {e["id"]: e for e in entries}
    explicit = cfg.get("active") or ""
    if explicit in by_id and by_id[explicit]["ready"] and by_id[explicit].get("worker_enabled"):
        return explicit
    # Prefer cloud enabled providers before local loopback providers (Ollama/oMLX/LM Studio)
    for pid in all_provider_ids(cfg):
        if pid in by_id and by_id[pid]["ready"] and by_id[pid].get("worker_enabled") and not is_local_provider(by_id[pid]):
            return pid
    for pid in all_provider_ids(cfg):
        if pid in by_id and by_id[pid]["ready"] and by_id[pid].get("worker_enabled"):
            return pid
    return explicit if explicit in by_id else "openai"


def list_providers(db, store_root: Path | str | None = None) -> dict:
    from . import agy_core, custom_agents

    cfg = _load_config(db)
    secrets_map = _read_secrets(store_root)
    c_agents = custom_agents.list_custom_agents(db, cfg)
    _apply_process_overrides(cfg, secrets_map, custom_agents_list=c_agents)
    raw_entries = [ent for pid in all_provider_ids(cfg) if (ent := _resolved_provider_entry(pid, cfg, secrets_map)) is not None]
    active_id = _determine_active_id(cfg, raw_entries)
    items = []
    for ent in raw_entries:
        clean = {k: v for k, v in ent.items() if not k.startswith("_")}
        clean["is_active"] = ent["id"] == active_id and ent["ready"] and bool(ent.get("worker_enabled"))
        clean["is_local"] = is_local_provider(ent)
        items.append(clean)
    cli_agents = list_cli_agents(db, cfg)
    order = agent_priority_order(cfg)
    order_idx = {aid: i for i, aid in enumerate(order)}
    cli_agents = sorted(cli_agents, key=lambda c: (order_idx.get(c["id"], 999), c["id"]))
    enabled_cli = [c["id"] for c in cli_agents if c.get("enabled")]
    enabled_custom = [c["id"] for c in c_agents if c.get("enabled")]
    detected_cli = [c["id"] for c in cli_agents if c.get("installed")]
    enabled_models = _compute_enabled_model_agents(cfg, secrets_map)
    model_agents = list_model_agents(items)
    default_engine = resolve_default_engine(
        db,
        store_root,
        cfg=cfg,
        items=items,
        cli_agents=cli_agents,
        custom_agents_list=c_agents,
    )
    return {
        "active": active_id if any(it["ready"] and it.get("worker_enabled") for it in items) else "",
        "selected": active_id,
        "items": items,
        "model_agents": model_agents,
        "gateway_presets": list(GATEWAY_PRESETS),
        "cli_agents": cli_agents,
        "custom_agents": c_agents,
        "enabled_cli_agents": enabled_cli,
        "enabled_custom_agents": enabled_custom,
        "detected_cli_agents": detected_cli,
        "enabled_model_agents": enabled_models,
        "agent_order": order,
        "default_engine": default_engine,
        "deepseek_worker_enabled": deepseek_worker_enabled(db),
        "routing": get_routing_policy(
            db,
            cfg,
            enabled_cli=enabled_cli,
            secrets_map=secrets_map,
            custom_agents_list=c_agents,
        ),
        "any_ai_ready": bool(enabled_cli or enabled_custom or enabled_models),
        "agent_core": agy_core.core_status(),
    }


def resolve_active_provider(db, store_root: Path | str | None = None, preferred_id: str | None = None) -> dict | None:
    cfg = _load_config(db)
    secrets_map = _read_secrets(store_root)
    entries = {
        pid: ent
        for pid in all_provider_ids(cfg)
        if (ent := _resolved_provider_entry(pid, cfg, secrets_map, allow_env_unconfigured=False)) is not None
    }
    if preferred_id:
        raw_pref = str(preferred_id).strip()
        if ":" in raw_pref:
            pid, model_override = raw_pref.split(":", 1)
            pid = pid.strip().lower()
            model_override = model_override.strip()
        else:
            pid = raw_pref.lower()
            model_override = ""
        ent = entries.get(pid)
        if not ent and pid == "deepseek":
            ent = _resolved_provider_entry("deepseek", cfg, secrets_map, allow_env_unconfigured=True)
        if ent and ent["ready"]:
            if model_override:
                ent = {**ent, "model": model_override}
            return ent
        return None
    active_id = _determine_active_id(cfg, list(entries.values()))
    ent = entries.get(active_id)
    if ent and ent["ready"] and ent.get("worker_enabled"):
        return ent
    ds_env = _resolved_provider_entry("deepseek", cfg, secrets_map, allow_env_unconfigured=True)
    return ds_env if ds_env and ds_env["ready"] and ds_env.get("worker_enabled") else None


def _has_enabled_cli_or_custom_agents(db, cfg: dict | None = None) -> bool:
    from . import custom_agents as ca_mod

    loaded = cfg if isinstance(cfg, dict) else _load_config(db)
    if any(c.get("enabled") for c in list_cli_agents(db, loaded)):
        return True
    return any(c.get("enabled") for c in ca_mod.list_custom_agents(db, loaded))


def resolve_background_provider(
    db,
    store_root: Path | str | None = None,
    preferred_id: str | None = None,
    *,
    allow_local_with_agents: bool = False,
) -> dict | None:
    """Resolve an enabled, manually configured provider for background helpers
    (Todolist brain, follow-up hints, Feishu distillation, CEO/goal refine).

    Delegates to `resolve_active_provider` so monkeypatches remain compatible,
    rejects disabled/switch-off entries, and avoids silently using a local loopback
    server (oMLX/Ollama/LM Studio) when CLI/custom agents are enabled unless
    explicitly targeted via `preferred_id`.
    """
    if preferred_id:
        ent = resolve_active_provider(db, store_root, preferred_id)
        if not ent:
            return None
        if ent.get("ready") is False or ent.get("worker_enabled") is False:
            return None
        if not ent.get("manually_configured", True):
            return None
        return ent
    ent = resolve_active_provider(db, store_root)
    if not ent:
        return None
    if ent.get("ready") is False or ent.get("worker_enabled") is False:
        return None
    if not ent.get("manually_configured", True):
        return None
    if is_local_provider(ent) and not allow_local_with_agents:
        cfg = _load_config(db)
        if _has_enabled_cli_or_custom_agents(db, cfg):
            return None
    return ent


def save_provider(db, store_root: Path | str | None, data: dict) -> dict:
    if not isinstance(data, dict):
        raise Problem("参数格式无效")
    cfg = _load_config(db)
    pid = str(data.get("id") or "").strip().lower()
    if data.get("create_custom") or (pid and is_custom_connection_id(pid) and pid not in cfg["providers"]):
        slug_base = re.sub(r"[^a-z0-9_-]+", "_", str(data.get("slug") or data.get("label") or pid or "gateway").strip().lower()).strip("_-")
        if slug_base.startswith(CUSTOM_CONN_PREFIX):
            slug_base = slug_base[len(CUSTOM_CONN_PREFIX):]
        slug_base = slug_base[:22] or "gateway"
        if not pid or not is_custom_connection_id(pid):
            pid = f"{CUSTOM_CONN_PREFIX}{slug_base}"
            n = 2
            while pid in cfg["providers"]:
                pid = f"{CUSTOM_CONN_PREFIX}{slug_base[:18]}_{n}"
                n += 1
    if pid not in PROVIDER_PRESETS and not is_custom_connection_id(pid):
        raise Problem("不支持的 AI 提供方")

    preset = PROVIDER_PRESETS.get(pid) or {
        "default_base": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "protocol": "openai",
    }
    cur = dict(cfg["providers"].get(pid) or {})

    base_url = validate_provider_base_url(
        data.get("base_url") if "base_url" in data else cur.get("base_url", preset["default_base"]),
        preset["default_base"],
    )
    model = str(data.get("model") if "model" in data else cur.get("model", preset["default_model"])).strip()
    if not 1 <= len(model) <= 120:
        raise Problem("模型名称须为 1–120 字")

    enabled = bool(data.get("enabled", cur.get("enabled", True)))
    worker_enabled = bool(data.get("worker_enabled", cur.get("worker_enabled", True))) if enabled else False
    agent_core = bool(data.get("agent_core", cur.get("agent_core", False)))
    use_cua = bool(data.get("use_cua", cur.get("use_cua", True)))
    api_key = str(data.get("api_key") or "").strip()
    clear_key = bool(data.get("clear_key"))

    secrets_map = _read_secrets(store_root)
    if clear_key:
        secrets_map.pop(pid, None)
        _write_secrets(store_root, secrets_map)
    elif api_key:
        secrets_map[pid] = api_key
        _write_secrets(store_root, secrets_map)

    cur.update({
        "base_url": base_url,
        "model": model,
        "enabled": enabled,
        "worker_enabled": worker_enabled,
        "agent_core": agent_core,
        "use_cua": use_cua,
        "last_error": "",
    })
    if "protocol" in data:
        proto = str(data.get("protocol") or "openai").strip().lower()
        if proto not in VALID_PROTOCOLS:
            raise Problem(f"不支持的接口协议：{proto}", 400)
        cur["protocol"] = proto
    if "key_optional" in data:
        cur["key_optional"] = bool(data["key_optional"])
    if "api_key_header" in data:
        hdr = _normalize_http_header_name(data.get("api_key_header"))
        if hdr:
            cur["api_key_header"] = hdr
        else:
            cur.pop("api_key_header", None)
    if "max_tokens" in data:
        mt = _normalize_optional_int(data.get("max_tokens"), min_val=1, max_val=200000, label="最大输出 Token", zero_clears=True)
        if mt is not None:
            cur["max_tokens"] = mt
        else:
            cur.pop("max_tokens", None)
    if "temperature" in data:
        temp = _normalize_optional_float(data.get("temperature"), min_val=0.0, max_val=2.0, label="Temperature")
        if temp is not None:
            cur["temperature"] = temp
        else:
            cur.pop("temperature", None)
    if "top_p" in data:
        tp = _normalize_optional_float(data.get("top_p"), min_val=0.0, max_val=1.0, label="Top P")
        if tp is not None:
            cur["top_p"] = tp
        else:
            cur.pop("top_p", None)
    if "thinking_budget" in data:
        tb = _normalize_optional_int(data.get("thinking_budget"), min_val=256, max_val=128000, label="思考预算 Tokens", zero_clears=True)
        if tb is not None:
            cur["thinking_budget"] = tb
        else:
            cur.pop("thinking_budget", None)
    if "timeout_sec" in data:
        ts = _normalize_optional_int(data.get("timeout_sec"), min_val=10, max_val=900, label="请求超时 (秒)", zero_clears=True)
        if ts is not None:
            cur["timeout_sec"] = ts
        else:
            cur.pop("timeout_sec", None)
    if "extra_headers" in data:
        eh = _normalize_extra_headers(data.get("extra_headers"), strict=True)
        if eh:
            cur["extra_headers"] = eh
        else:
            cur.pop("extra_headers", None)
    if "extra_body" in data:
        eb = _normalize_extra_body(data.get("extra_body"), strict=True)
        if eb:
            cur["extra_body"] = eb
        else:
            cur.pop("extra_body", None)
    if "pricing" in data:
        pr = _normalize_pricing_spec(data.get("pricing"), strict=True)
        if pr:
            cur["pricing"] = pr
            try:
                from . import usage as usage_mod
                usage_mod.save_pricing(db, {model.lower(): pr})
            except Exception:
                pass
        else:
            cur.pop("pricing", None)
    if "pinned_models" in data and isinstance(data.get("pinned_models"), list):
        cur["pinned_models"] = list(dict.fromkeys(
            str(x).strip() for x in data["pinned_models"][:24] if isinstance(x, str) and str(x).strip() and len(str(x).strip()) <= 120
        ))
    if "fetched_models" in data and isinstance(data.get("fetched_models"), list):
        cur["fetched_models"] = list(dict.fromkeys(
            str(x).strip() for x in data["fetched_models"][:120] if isinstance(x, str) and str(x).strip()
        ))
    for pkey in ("effort", "speed", "context_window"):
        if pkey in data:
            norm_p = normalize_model_params({pkey: data.get(pkey)}, strict=True)[pkey]
            if norm_p:
                cur[pkey] = norm_p
            else:
                cur.pop(pkey, None)
    if isinstance(data.get("label"), str) and data["label"].strip():
        cur["label"] = data["label"].strip()[:40]
    elif is_custom_connection_id(pid) and not cur.get("label"):
        cur["label"] = pid
    cfg["providers"][pid] = cur
    is_local_cur = is_local_provider({"id": pid, **cur})
    if not enabled or not worker_enabled:
        if cfg.get("active") == pid:
            cfg["active"] = ""
    elif data.get("set_active", not is_local_cur):
        cfg["active"] = pid
    _save_config(db, cfg)
    _apply_process_overrides(cfg, secrets_map)
    res = list_providers(db, store_root)
    res["saved_id"] = pid
    return res


def prepare_fetch_provider_models(db, store_root: Path | str | None, data: dict) -> dict:
    if not isinstance(data, dict):
        raise Problem("参数格式无效", 400)
    cfg = _load_config(db)
    secrets_map = _read_secrets(store_root)
    pid = str(data.get("id") or "").strip().lower()
    ent = _resolved_provider_entry(pid, cfg, secrets_map) if pid else None

    raw_base = str(data.get("base_url") or (ent or {}).get("base_url") or "").strip()
    if not raw_base:
        raise Problem("请先填写接口地址 (Base URL)", 400)
    base_url = validate_provider_base_url(raw_base, raw_base)
    api_key = str(data.get("api_key") or "").strip() or (ent or {}).get("_secret") or ""
    protocol = str(data.get("protocol") or (ent or {}).get("protocol") or "openai").strip().lower()
    custom_key_hdr = _normalize_http_header_name(
        data.get("api_key_header") if "api_key_header" in data else (ent or {}).get("api_key_header")
    )
    extra_hdrs = _normalize_extra_headers(
        data.get("extra_headers") if "extra_headers" in data else (ent or {}).get("extra_headers"),
        strict=True,
    )

    parsed = urllib.parse.urlsplit(base_url)
    is_ollama = (parsed.port == 11434) or ("ollama" in base_url.lower() and base_url.endswith("/v1"))
    if is_ollama:
        root_url = f"{parsed.scheme}://{parsed.netloc}"
        target_url = f"{root_url}/api/tags"
    elif protocol == "gemini":
        clean_base = re.sub(r"/models(?:/[^/]+:(?:generateContent|streamGenerateContent))?$", "", base_url.rstrip("/"))
        target_url = f"{clean_base}/models"
    else:
        target_url = f"{base_url.rstrip('/')}/models"

    req_headers = {"Accept": "application/json", "User-Agent": "Veeco/1.0"}
    if api_key:
        if custom_key_hdr:
            req_headers[custom_key_hdr] = f"Bearer {api_key}" if custom_key_hdr.lower() == "authorization" else api_key
        elif protocol == "anthropic":
            req_headers["x-api-key"] = api_key
            req_headers["anthropic-version"] = "2023-06-01"
        elif protocol == "gemini":
            req_headers["x-goog-api-key"] = api_key
        else:
            req_headers["Authorization"] = f"Bearer {api_key}"
    elif protocol == "anthropic":
        req_headers["anthropic-version"] = "2023-06-01"
    for hk, hv in extra_hdrs.items():
        req_headers[hk] = hv
    return {
        "pid": pid,
        "protocol": protocol,
        "is_ollama": is_ollama,
        "target_url": target_url,
        "req_headers": req_headers,
    }


def execute_fetch_provider_models(plan: dict) -> list[str]:
    try:
        req = urllib.request.Request(plan["target_url"], headers=plan["req_headers"], method="GET")
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:180]
        except Exception:
            pass
        raise Problem(f"拉取模型列表失败 (HTTP {exc.code}): {body or exc.reason}", 502) from exc
    except Exception as exc:
        raise Problem(f"拉取模型列表失败：{str(exc)[:180]}", 502) from exc

    models: list[str] = []
    if plan["is_ollama"] and isinstance(payload, dict) and isinstance(payload.get("models"), list):
        for m in payload["models"]:
            name = str((m or {}).get("name") or "").strip()
            if name and name not in models:
                models.append(name)
    elif plan["protocol"] == "gemini" and isinstance(payload, dict) and isinstance(payload.get("models"), list):
        for m in payload["models"]:
            raw_name = str((m or {}).get("name") or "").strip()
            mid = raw_name[7:] if raw_name.startswith("models/") else raw_name
            if mid and mid not in models:
                models.append(mid)
    elif isinstance(payload, dict) and isinstance(payload.get("data"), list):
        for m in payload["data"]:
            mid = str((m or {}).get("id") or "").strip()
            if mid and mid not in models:
                models.append(mid)
    elif isinstance(payload, list):
        for m in payload:
            mid = str((m.get("id") if isinstance(m, dict) else m) or "").strip()
            if mid and mid not in models:
                models.append(mid)
    return models[:120]


def commit_fetch_provider_models(db, store_root: Path | str | None, pid: str, models: list[str]) -> dict:
    cfg = _load_config(db)
    if pid and (pid in PROVIDER_PRESETS or is_custom_connection_id(pid)) and pid in cfg.get("providers", {}):
        cur = dict(cfg["providers"][pid] or {})
        cur["fetched_models"] = models
        cfg["providers"][pid] = cur
        _save_config(db, cfg)
    return {"ok": True, "provider_id": pid, "models": models, "providers": list_providers(db, store_root)}


def fetch_provider_models(db, store_root: Path | str | None, data: dict) -> dict:
    plan = prepare_fetch_provider_models(db, store_root, data)
    models = execute_fetch_provider_models(plan)
    return commit_fetch_provider_models(db, store_root, plan["pid"], models)


def delete_provider_secret(db, store_root: Path | str | None, provider_id: str) -> dict:
    pid = str(provider_id or "").strip().lower()
    is_conn = is_custom_connection_id(pid)
    if pid not in PROVIDER_PRESETS and not is_conn:
        raise Problem("不支持的 AI 提供方")
    secrets_map = _read_secrets(store_root)
    secrets_map.pop(pid, None)
    _write_secrets(store_root, secrets_map)
    cfg = _load_config(db)
    if is_conn:
        cfg["providers"].pop(pid, None)
    else:
        cur = dict(cfg["providers"].get(pid) or {})
        cur["enabled"] = False
        cur["worker_enabled"] = False
        cur["verified_at"] = 0
        cur["last_error"] = ""
        cfg["providers"][pid] = cur
    if cfg.get("active") == pid:
        cfg["active"] = ""
    _save_config(db, cfg)
    _apply_process_overrides(cfg, secrets_map)
    return list_providers(db, store_root)


def _is_configurable_cli_agent(aid: str) -> bool:
    clean = str(aid or "").strip().lower()
    return clean in ("codex", "claude", "antigravity", "gemini") or (clean.startswith("cli:") and len(clean) > 4)


def save_cli_settings(db, store_root: Path | str | None, data: dict, *, discovered_presets: list[dict] | None = None) -> dict:
    if not isinstance(data, dict):
        raise Problem("参数格式无效")
    cfg = _load_config(db)
    if "detected_presets" in data:
        from . import custom_agents

        slugs = data["detected_presets"]
        if not isinstance(slugs, list) or not all(isinstance(slug, str) for slug in slugs):
            raise Problem("CLI 列表格式无效")
        if discovered_presets is None:
            discovered_presets = custom_agents.discover_cli_presets()
        presets = {p["slug"]: p for p in discovered_presets if p["installed"]}
        configured = dict(cfg.get("custom_agents") or {})
        pending = {p["id"] for p in custom_agents._read_dropin_manifests() if p["id"] not in configured}
        for slug in slugs:
            preset = presets.get(slug)
            if not preset:
                raise Problem(f"未检测到 CLI：{slug}，请重新检测")
            aid = preset["id"]
            existing = configured.get(aid)
            if aid in pending or (existing and existing.get("status") == "pending"):
                raise Problem("请先在本机 Agent 设置中确认注册请求")
            if existing:
                if not custom_agents._resolve_command(existing["command"]):
                    raise Problem(f"已配置的命令不可用：{existing['command']}")
                configured[aid] = {**existing, "enabled": True}
            else:
                configured[aid] = custom_agents.normalize_custom_agent(
                    {**preset, "enabled": True, "status": "active", "source": "agent_scan"}, strict=True
                )
        cfg["custom_agents"] = configured
    overrides = dict(cfg.get("cli_overrides") or {})
    enabled_map = dict(overrides.get("enabled_agents") or {}) if isinstance(overrides.get("enabled_agents"), dict) else {}
    models_map = dict(overrides.get("models") or {}) if isinstance(overrides.get("models"), dict) else {}
    params_map = dict(overrides.get("params") or {}) if isinstance(overrides.get("params"), dict) else {}
    aid = str(data.get("agent") or "").strip().lower()
    if "agent" in data and "enabled" in data:
        if aid.startswith("cli:") and isinstance(cfg.get("custom_agents"), dict) and aid in cfg["custom_agents"]:
            ca_map = dict(cfg.get("custom_agents") or {})
            ca_ent = dict(ca_map.get(aid) or {})
            ca_ent["enabled"] = bool(data.get("enabled"))
            ca_map[aid] = ca_ent
            cfg["custom_agents"] = ca_map
        elif aid in ("codex", "claude", "antigravity", "gemini", "grokbot"):
            enabled_map[aid] = bool(data.get("enabled"))
        else:
            raise Problem("不支持的 Agent 类型")
    if "agent" in data and "model" in data:
        if not _is_configurable_cli_agent(aid):
            raise Problem("不支持为该 Agent 配置模型")
        clean_model = _validate_model_name(data.get("model"))
        if clean_model:
            models_map[aid] = clean_model
        else:
            models_map.pop(aid, None)
    if "agent" in data and any(k in data for k in ("effort", "speed", "context_window")):
        if not _is_configurable_cli_agent(aid):
            raise Problem("不支持为该 Agent 配置模型参数")
        cur_p = dict(params_map.get(aid) or {}) if isinstance(params_map.get(aid), dict) else {}
        for pkey in ("effort", "speed", "context_window"):
            if pkey in data:
                norm_val = normalize_model_params({pkey: data.get(pkey)}, strict=True)[pkey]
                if norm_val:
                    cur_p[pkey] = norm_val
                else:
                    cur_p.pop(pkey, None)
        cleaned_p = compact_model_params(cur_p)
        if cleaned_p:
            params_map[aid] = cleaned_p
        else:
            params_map.pop(aid, None)
    if isinstance(data.get("enabled_agents"), dict):
        for k, v in data["enabled_agents"].items():
            enabled_map[str(k).strip().lower()] = bool(v)
    if isinstance(data.get("models"), dict):
        for k, v in data["models"].items():
            mk = str(k).strip().lower()
            if not _is_configurable_cli_agent(mk):
                raise Problem("不支持为该 Agent 配置模型")
            clean_m = _validate_model_name(v)
            if clean_m:
                models_map[mk] = clean_m
            else:
                models_map.pop(mk, None)
    if isinstance(data.get("params"), dict):
        for k, v in data["params"].items():
            pk = str(k).strip().lower()
            if not _is_configurable_cli_agent(pk):
                raise Problem("不支持为该 Agent 配置模型参数")
            cleaned_p = compact_model_params(normalize_model_params(v, strict=True))
            if cleaned_p:
                params_map[pk] = cleaned_p
            else:
                params_map.pop(pk, None)
    overrides["enabled_agents"] = enabled_map
    overrides["models"] = models_map
    overrides["params"] = params_map
    if "deepseek_worker" in data:
        overrides["deepseek_worker"] = bool(data["deepseek_worker"])
    for cli_id in ("codex", "claude", "antigravity", "gemini"):
        if cli_id in data:
            val = str(data.get(cli_id) or "").strip()[:240]
            if val:
                overrides[cli_id] = val
            else:
                overrides.pop(cli_id, None)
    cfg["cli_overrides"] = overrides
    _save_config(db, cfg)
    clear_runtime_caches()
    secrets_map = _read_secrets(store_root)
    _apply_process_overrides(cfg, secrets_map)
    return list_providers(db, store_root)


def _build_routing_summary(
    mode: str,
    strategy: str,
    nl_preference: str,
    lane_overrides: dict,
    planner: str,
    executor: str,
    executor_fallback: str,
    reviewer: str,
    stages: list[dict],
    custom_stages: bool,
    disp_full: dict[str, str],
    disp_short: dict[str, str],
) -> tuple[bool, str, str]:
    has_lane_override = any(v != "auto" for v in (lane_overrides or {}).values())
    effective = (mode == "role") and (custom_stages or any(st["agent"] != "auto" for st in stages))
    if not effective:
        if mode == "auto" and (strategy != "balanced" or nl_preference or has_lane_override):
            summary = f"智能调度 · {_ROUTING_STRATEGY_LABELS.get(strategy, '均衡')}"
            short_badge = _ROUTING_STRATEGY_LABELS.get(strategy, "") if strategy != "balanced" else "智能"
        else:
            summary = "自动均衡调度"
            short_badge = ""
        return effective, summary, short_badge
    if custom_stages:
        chain = [
            f"{st['name']}({disp_short.get(st['agent'], st['agent']) if st['agent'] != 'auto' else '自动'})"
            for st in stages[:4]
        ]
        summary = " → ".join(chain) + (" → …" if len(stages) > 4 else "")
        short_badge = f"{len(stages)}环节"
        return effective, summary, short_badge
    plan_lbl = disp_full.get(planner, planner) if planner != "auto" else "自动思考"
    exec_lbl = disp_full.get(executor, executor) if executor != "auto" else "自动执行"
    fb_note = (
        f"（备选 {disp_full.get(executor_fallback, executor_fallback)}）"
        if executor_fallback not in ("auto", "none") and executor_fallback != executor
        else ""
    )
    if planner != "auto" and executor != "auto":
        summary = f"{plan_lbl} 思考 → {exec_lbl} 执行{fb_note}"
    elif planner != "auto":
        rev_note = f" → {disp_full.get(reviewer, reviewer)} 验收" if reviewer != "auto" else ""
        summary = f"{plan_lbl} 思考 → 自动执行{fb_note}{rev_note}"
    elif executor != "auto":
        rev_note = f" → {disp_full.get(reviewer, reviewer)} 验收" if reviewer != "auto" else ""
        summary = f"{exec_lbl} 执行{fb_note}{rev_note}"
    else:
        summary = f"{disp_full.get(reviewer, reviewer)} 验收"
    if planner != "auto" and executor != "auto":
        short_badge = f"{disp_short.get(planner, planner)}→{disp_short.get(executor, executor)}"
    else:
        lead = planner if planner != "auto" else (executor if executor != "auto" else reviewer)
        short_badge = f"{disp_short.get(lead, lead)} 分工"
    return effective, summary, short_badge


_PROFILE_DOMAINS = ("any", "browser", "vision", "code", "analysis", "quick")
_PROFILE_DOMAIN_LABELS = {
    "any": "通用兜底",
    "browser": "桌面与浏览器",
    "vision": "多模态读图",
    "code": "代码与研发",
    "analysis": "方案与长文",
    "quick": "短问直出",
}

DEFAULT_DISPATCH_SKILL_TEMPLATE = """# 自定义调度 Skill

## 调度目标
- 先由默认 Thinking 模型理解任务目标、上下文与约束，再在已配置的「模型集合」内完成最优调度。
- 严格只在当前模型集合内选型，不虚构未接入的模型或能力。

## 模型分工偏好（可完全自定义修改）
- 复杂架构、方案规划、深度推理与终审复核：优先使用默认 Thinking 模型。
- 代码实现、脚本调试与单元测试：优先选择集合内擅长编码的 Agent / 模型。
- 网页、桌面操控与读图附件：优先选择具备多模态或浏览器能力的引擎。
- 简单问答、概念解释与快速整理：优先选择响应最快的轻量模型一步直出。

## 多阶段调度指令（可选）
在 Thinking 规划阶段末尾，若需明确指定后续执行与复核模型，可附加一行结构化指令：
<!-- VEECO_DISPATCH: {"executor":"<模型集合中的agent_id>","reviewer":"<可选复核agent_id>","reason":"一句选型理由"} -->
"""


def _format_pool_entry_labels(
    agent: str,
    model_params: dict,
    disp_full: dict[str, str],
    disp_short: dict[str, str],
) -> tuple[str, str]:
    base_full = disp_full.get(agent, agent)
    base_short = disp_short.get(agent, agent)
    sub_m = str((model_params or {}).get("model") or "").strip()
    eff = str((model_params or {}).get("effort") or "").strip()
    if sub_m and sub_m.lower() not in base_full.lower():
        full_lbl = f"{base_full} · {sub_m}"
        short_lbl = sub_m[:18]
    else:
        full_lbl = base_full
        short_lbl = base_short
    if eff:
        full_lbl = f"{full_lbl} ({eff})"
    return full_lbl, short_lbl


def _pool_entry_key(agent: str, model_params: dict | None) -> tuple[str, str, str]:
    mp = model_params if isinstance(model_params, dict) else {}
    return (
        str(agent or "").strip().lower(),
        str(mp.get("model") or "").strip().lower(),
        str(mp.get("effort") or "").strip().lower(),
    )


def _normalize_model_pool(
    raw_pool,
    thinking_model: str,
    thinking_params: dict,
    disp_full: dict[str, str],
    disp_short: dict[str, str],
    *,
    strict: bool = False,
) -> tuple[list[dict], str, dict]:
    """Normalize a skill_dispatch model pool and ensure thinking_model is valid & present."""
    entries: list[dict] = []
    seen_keys: set[tuple[str, str, str]] = set()
    raw_list = raw_pool if isinstance(raw_pool, list) else []
    for idx, item in enumerate(raw_list[:16]):
        if isinstance(item, str):
            item = {"agent": item}
        if not isinstance(item, dict):
            continue
        aid = normalize_agent_spec(str(item.get("agent") or "").strip())
        if not aid or aid in ("auto", "local", "none") or aid.startswith("route:") or not is_valid_agent_spec(aid):
            if strict and item.get("agent"):
                raise Problem(f"模型集合包含无效引擎：{item.get('agent')}", 400)
            continue
        mp = compact_model_params(normalize_model_params(item.get("model_params"), strict=strict))
        note = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(item.get("note") or "")).strip()[:120]
        k = _pool_entry_key(aid, mp)
        if k in seen_keys:
            continue
        seen_keys.add(k)
        raw_eid = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or "").strip().lower())[:24]
        eid = raw_eid or f"mp_{len(entries) + 1}"
        full_lbl, short_lbl = _format_pool_entry_labels(aid, mp, disp_full, disp_short)
        entries.append({
            "id": eid,
            "agent": aid,
            "model_params": mp,
            "note": note,
            "label": full_lbl,
            "short_label": short_lbl,
            "is_thinking": False,
        })

    think_agent = normalize_agent_spec(str(thinking_model or "").strip())
    if not think_agent or think_agent in ("auto", "local", "none") or think_agent.startswith("route:") or not is_valid_agent_spec(think_agent):
        think_agent = ""
    think_mp = {} if not think_agent else compact_model_params(normalize_model_params(thinking_params, strict=strict))

    if not think_agent and entries:
        think_agent = entries[0]["agent"]
        think_mp = dict(entries[0]["model_params"])
    elif think_agent:
        tk = _pool_entry_key(think_agent, think_mp)
        matched = False
        for ent in entries:
            if _pool_entry_key(ent["agent"], ent["model_params"]) == tk:
                ent["is_thinking"] = True
                matched = True
                break
        if not matched:
            # If thinking_model has no params and same agent exists in pool, promote that entry
            if not think_mp:
                for ent in entries:
                    if ent["agent"] == think_agent:
                        ent["is_thinking"] = True
                        think_mp = dict(ent["model_params"])
                        matched = True
                        break
        if not matched:
            full_lbl, short_lbl = _format_pool_entry_labels(think_agent, think_mp, disp_full, disp_short)
            entries.insert(0, {
                "id": "mp_think",
                "agent": think_agent,
                "model_params": think_mp,
                "note": "",
                "label": full_lbl,
                "short_label": short_lbl,
                "is_thinking": True,
            })

    if think_agent and not any(e["is_thinking"] for e in entries) and entries:
        entries[0]["is_thinking"] = True
    return entries[:16], think_agent, think_mp


def default_thinking_model_and_pool(
    db=None,
    cfg: dict | None = None,
    secrets_map: dict[str, str] | None = None,
    *,
    enabled_cli: list[str] | None = None,
    custom_agents_list: list[dict] | None = None,
    display_map: tuple[dict[str, str], dict[str, str]] | None = None,
) -> tuple[str, list[dict]]:
    """Return a sensible default Thinking model and starter model pool from available engines."""
    loaded = cfg if cfg is not None else (_load_config(db) if db is not None else {})
    smap = secrets_map if secrets_map is not None else {}
    disp_full, disp_short = display_map if display_map is not None else _routing_agent_display_map(loaded, smap, custom_agents_list=custom_agents_list)

    if enabled_cli is None:
        cli_list = [c["id"] for c in list_cli_agents(db, loaded) if c.get("enabled")] if db is not None else []
    else:
        cli_list = list(enabled_cli)
    order = agent_priority_order(loaded)
    ordered_cli = [a for a in order if a in cli_list] + [a for a in cli_list if a not in order]

    if custom_agents_list is None:
        from . import custom_agents
        custom_agents_list = custom_agents.list_custom_agents(db=db, cfg=loaded)
    c_agents = [
        ca["id"]
        for ca in custom_agents_list
        if ca.get("enabled") and ca.get("installed") and ca.get("health_status") not in ("auth_required", "config_error", "missing", "error")
    ]

    cloud_models: list[str] = []
    local_models: list[str] = []
    for pid in all_provider_ids(loaded):
        ent = _resolved_provider_entry(pid, loaded, smap, allow_env_unconfigured=False)
        if not ent or not ent.get("ready"):
            continue
        aid = f"model:{pid}"
        if ent.get("is_local"):
            local_models.append(aid)
        else:
            cloud_models.append(aid)

    # Prefer strong reasoning/thinking CLI agent first, then user's first enabled agent, then cloud model, then local model
    thinking_pref = ("claude", "antigravity", "codex", "deepseek", "grokbot")
    think = next((a for a in thinking_pref if a in ordered_cli), "")
    if not think:
        think = ordered_cli[0] if ordered_cli else (c_agents[0] if c_agents else (cloud_models[0] if cloud_models else (local_models[0] if local_models else "claude")))

    pool_ids: list[str] = []
    for aid in [think, *ordered_cli, *c_agents[:2], *cloud_models[:3]]:
        if aid and aid not in pool_ids:
            pool_ids.append(aid)
        if len(pool_ids) >= 6:
            break
    if not pool_ids and local_models:
        pool_ids.append(local_models[0])
    if not pool_ids:
        pool_ids.append(think)

    pool_entries, resolved_think, _ = _normalize_model_pool(
        [{"agent": aid, "model_params": {}, "note": ""} for aid in pool_ids],
        think,
        {},
        disp_full,
        disp_short,
        strict=False,
    )
    return resolved_think or think, pool_entries


def _normalize_routing_profiles(
    raw_profiles,
    cfg: dict,
    secrets_map: dict[str, str],
    *,
    strict: bool = False,
    custom_agents_list: list[dict] | None = None,
    display_map: tuple[dict[str, str], dict[str, str]] | None = None,
) -> list[dict]:
    if not isinstance(raw_profiles, list) or not raw_profiles:
        return []
    disp_full, disp_short = display_map if display_map is not None else _routing_agent_display_map(cfg, secrets_map, custom_agents_list=custom_agents_list)
    profiles: list[dict] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(raw_profiles[:24]):
        if not isinstance(item, dict):
            continue
        raw_id = re.sub(r"[^a-z0-9_-]", "", str(item.get("id") or "").strip().lower())[:32]
        pid = raw_id if (raw_id and re.match(r"^[a-z0-9][a-z0-9_-]{1,31}$", raw_id)) else f"rp_{idx + 1}"
        while pid in seen_ids:
            pid = f"{(raw_id or 'rp')[:24]}_{len(seen_ids) + 1}"[:32]
        seen_ids.add(pid)
        name = re.sub(r"[\x00-\x1f\x7f]", "", str(item.get("name") or "")).strip()[:36]
        if not name:
            if strict:
                raise Problem("调度策略名称不能为空", 400)
            name = f"策略 {idx + 1}"
        kind = str(item.get("kind") or "").strip().lower()
        if kind not in ("skill_dispatch", "orchestrator", "pipeline", "auto", "composite"):
            kind = "auto" if str(item.get("mode") or "").strip().lower() == "auto" else "pipeline"
        mode = "auto" if kind == "auto" else "role"
        strategy = str(item.get("strategy") or "balanced").strip().lower()
        if strategy not in ROUTING_STRATEGIES:
            strategy = "balanced"
        nl_pref = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(item.get("nl_preference") or "")).strip()[:400]
        raw_lanes = item.get("lane_overrides") if isinstance(item.get("lane_overrides"), dict) else {}
        raw_lane_params = item.get("lane_override_params") if isinstance(item.get("lane_override_params"), dict) else {}
        lane_ov = {}
        lane_ov_params = {}
        for lk in ROUTING_LANE_KEYS:
            lv = normalize_agent_spec(str(raw_lanes.get(lk) or "auto"))
            valid_lv = lv if (is_valid_agent_spec(lv) and lv != "local" and not lv.startswith("route:")) else "auto"
            lane_ov[lk] = valid_lv
            lp = {} if valid_lv == "auto" else compact_model_params(normalize_model_params(raw_lane_params.get(lk), strict=strict))
            if lp:
                lane_ov_params[lk] = lp
        orch_raw = item.get("orchestrator")
        orch = normalize_agent_spec(str(orch_raw or item.get("planner") or "auto"))
        if not is_valid_agent_spec(orch) or orch == "local" or orch.startswith("route:"):
            orch = "auto"
        planner = orch if (kind == "orchestrator" or orch_raw is not None) else normalize_agent_spec(str(item.get("planner") or "auto"))
        if not is_valid_agent_spec(planner) or planner == "local" or planner.startswith("route:"):
            planner = "auto"
        executor = normalize_agent_spec(str(item.get("executor") or "auto"))
        if not is_valid_agent_spec(executor) or executor == "local" or executor.startswith("route:"):
            executor = "auto"
        executor_fallback = normalize_agent_spec(str(item.get("executor_fallback") or "auto"))
        if not is_valid_agent_spec(executor_fallback, allow_none=True) or executor_fallback == "local" or executor_fallback.startswith("route:"):
            executor_fallback = "auto"
        fb_params = {} if executor_fallback in ("auto", "none") else compact_model_params(normalize_model_params(item.get("executor_fallback_params"), strict=strict))
        reviewer = orch if (kind == "orchestrator" and not item.get("reviewer")) else normalize_agent_spec(str(item.get("reviewer") or "auto"))
        if not is_valid_agent_spec(reviewer) or reviewer == "local" or reviewer.startswith("route:"):
            reviewer = "auto"
        orch_params = {} if planner == "auto" else compact_model_params(normalize_model_params(item.get("orchestrator_params"), strict=strict))
        exec_params = {} if executor == "auto" else compact_model_params(normalize_model_params(item.get("executor_params"), strict=strict))
        brief_plan = bool(item.get("brief_plan", True))
        raw_stages_in = item.get("stages")
        if kind == "orchestrator" and not raw_stages_in:
            raw_stages_in = [
                {"id": "planner", "name": "统筹规划", "role": "plan", "role_label": "统筹", "duty": "拆解方案与关键决策", "agent": planner, "model_params": orch_params},
                {"id": "executor", "name": "执行落地", "role": "execute", "role_label": "执行", "duty": "检索、修改、执行与验证", "agent": executor, "model_params": exec_params},
                {"id": "reviewer", "name": "统筹复核", "role": "review", "role_label": "复核", "duty": "对照目标验收结果", "agent": reviewer, "model_params": orch_params},
            ]
        stages, custom_stages = _normalize_routing_stages(
            raw_stages_in, planner, executor, reviewer, strict=False
        )
        if raw_stages_in:
            planner, executor, reviewer = _sync_slots_from_stages(stages)
        compose_mode = "chain" if str(item.get("compose_mode") or "").strip().lower() == "chain" else "route"
        raw_comp = item.get("compose_items") if isinstance(item.get("compose_items"), list) else []
        comp_items: list[dict] = []
        for ci in raw_comp[:8]:
            if not isinstance(ci, dict):
                continue
            ref_id = re.sub(r"[^a-z0-9_-]", "", str(ci.get("profile_id") or "").strip().lower())[:32]
            if ref_id == pid:
                if strict:
                    raise Problem("组合调度策略不能循环引用自身或形成环路", 400)
                continue
            if not ref_id:
                continue
            dom = str(ci.get("domain") or "any").strip().lower()
            if dom not in _PROFILE_DOMAINS:
                dom = "any"
            cond = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(ci.get("condition") or "")).strip()[:80]
            lbl = re.sub(r"[\x00-\x1f\x7f]", "", str(ci.get("label") or "")).strip()[:24]
            comp_items.append({
                "profile_id": ref_id,
                "domain": dom,
                "condition": cond,
                "label": lbl,
            })

        thinking_model = ""
        thinking_model_params: dict = {}
        model_pool: list[dict] = []
        dispatch_skill = ""
        dispatch_skill_slug = ""
        if kind == "skill_dispatch":
            raw_think = str(item.get("thinking_model") or item.get("orchestrator") or item.get("planner") or "").strip()
            raw_think_params = item.get("thinking_model_params") if isinstance(item.get("thinking_model_params"), dict) else {}
            model_pool, thinking_model, thinking_model_params = _normalize_model_pool(
                item.get("model_pool"),
                raw_think,
                raw_think_params,
                disp_full,
                disp_short,
                strict=strict,
            )
            if strict and not model_pool:
                raise Problem("自定义调度模式至少需要配置 1 个模型集合成员（并指定默认 Thinking 模型）", 400)
            raw_skill = str(item.get("dispatch_skill") or "")
            dispatch_skill = re.sub(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]", "", raw_skill).strip()[:12000]
            dispatch_skill_slug = re.sub(r"[^a-zA-Z0-9_-]", "", str(item.get("dispatch_skill_slug") or "").strip())[:64]
            planner = thinking_model or "auto"
            orch_params = dict(thinking_model_params)
            reviewer = thinking_model or "auto"
            non_think = [e for e in model_pool if not e.get("is_thinking")]
            executor = "auto" if len(model_pool) >= 2 else (model_pool[0]["agent"] if model_pool else "auto")
            exec_params = {} if len(model_pool) >= 2 else (dict(model_pool[0]["model_params"]) if model_pool else {})
            mode = "role" if (brief_plan and len(model_pool) >= 2) else "auto"
            if brief_plan and len(model_pool) >= 2:
                stages = [
                    {
                        "id": "skill_think",
                        "name": "Thinking 调度",
                        "role": "plan",
                        "role_label": "Thinking",
                        "duty": "依据自定义调度 Skill 分析需求，规划执行步骤并从模型集合中指派最佳执行模型",
                        "agent": planner,
                        "model_params": dict(thinking_model_params),
                        "skill_mode": "auto",
                        "skills": [],
                    },
                    {
                        "id": "skill_exec",
                        "name": "模型执行",
                        "role": "execute",
                        "role_label": "执行",
                        "duty": "按 Thinking 调度方案与调度 Skill 约束完成核心交付",
                        "agent": "auto",
                        "model_params": {},
                        "skill_mode": "auto",
                        "skills": [],
                    },
                    {
                        "id": "skill_review",
                        "name": "Thinking 复核",
                        "role": "review",
                        "role_label": "复核",
                        "duty": "由默认 Thinking 模型按任务目标与调度 Skill 验收核对结果",
                        "agent": reviewer,
                        "model_params": dict(thinking_model_params),
                        "skill_mode": "auto",
                        "skills": [],
                    },
                ]
                custom_stages = True
            else:
                stages = []
                custom_stages = False
            effective = bool(model_pool)
            brief_plan_eff = bool(brief_plan and len(model_pool) >= 2)
            think_lbl, think_short = _format_pool_entry_labels(thinking_model, thinking_model_params, disp_full, disp_short) if thinking_model else ("未指定", "未指定")
            skill_tag = "已配置 Skill" if dispatch_skill else "默认调度"
            summary = f"Thinking: {think_lbl} · {len(model_pool)} 个模型 · {skill_tag}"
            short_badge = f"{think_short}·{len(model_pool)}模型" if thinking_model else f"{len(model_pool)}模型"
            stage_nodes = [
                {
                    "id": st["id"],
                    "name": st["name"],
                    "role": st["role"],
                    "role_label": st.get("role_label") or _DEFAULT_ROLE_LABELS.get(st["role"], "执行"),
                    "agent": st["agent"],
                    "agent_label": disp_full.get(st["agent"], st["agent"]) if st["agent"] != "auto" else f"模型池({len(model_pool)})",
                    "short_label": disp_short.get(st["agent"], st["agent"]) if st["agent"] != "auto" else f"模型池",
                    "model_params": dict(st.get("model_params") or {}),
                    "duty": st.get("duty") or "",
                }
                for st in stages
            ] if stages else []
        elif kind == "composite":
            effective = bool(comp_items)
            brief_plan_eff = effective
            summary = f"{'顺序串联' if compose_mode == 'chain' else '组合路由'} · {len(comp_items)} 套策略"
            short_badge = f"{len(comp_items)}合1"
            stage_nodes = []
        else:
            effective, summary, short_badge = _build_routing_summary(
                mode, strategy, nl_pref, lane_ov, planner, executor, executor_fallback, reviewer,
                stages, custom_stages, disp_full, disp_short,
            )
            brief_plan_eff = (mode == "role") and brief_plan and (
                (custom_stages and len(stages) > 1) or (planner != "auto" and planner != executor)
            )
            stage_nodes = [
                {
                    "id": st["id"],
                    "name": st["name"],
                    "role": st["role"],
                    "role_label": st.get("role_label") or _DEFAULT_ROLE_LABELS.get(st["role"], "执行"),
                    "agent": st["agent"],
                    "agent_label": disp_full.get(st["agent"], st["agent"]) if st["agent"] != "auto" else "自动选路",
                    "short_label": disp_short.get(st["agent"], st["agent"]) if st["agent"] != "auto" else "自动",
                    "model_params": dict(st.get("model_params") or {}),
                    "duty": st.get("duty") or "",
                }
                for st in stages
            ] if mode == "role" else []

        profiles.append({
            "id": pid,
            "name": name,
            "kind": kind,
            "mode": mode,
            "strategy": strategy,
            "nl_preference": nl_pref,
            "lane_overrides": lane_ov,
            "lane_override_params": lane_ov_params,
            "planner": planner,
            "orchestrator": planner,
            "orchestrator_params": orch_params,
            "executor": executor,
            "executor_params": exec_params,
            "executor_fallback": executor_fallback,
            "executor_fallback_params": fb_params,
            "reviewer": reviewer,
            "stages": stages if kind in ("pipeline", "orchestrator", "skill_dispatch") else [],
            "custom_stages": custom_stages if kind in ("pipeline", "orchestrator", "skill_dispatch") else False,
            "brief_plan": brief_plan,
            "brief_plan_effective": brief_plan_eff,
            "effective": effective,
            "summary": summary,
            "short_badge": short_badge,
            "stage_nodes": stage_nodes,
            "compose_mode": compose_mode,
            "compose_items": comp_items if kind == "composite" else [],
            "compose_nodes": [],
            "thinking_model": thinking_model,
            "thinking_model_params": thinking_model_params,
            "model_pool": model_pool,
            "dispatch_skill": dispatch_skill,
            "dispatch_skill_slug": dispatch_skill_slug,
        })

    by_id = {p["id"]: p for p in profiles}
    for p in profiles:
        if p["kind"] != "composite":
            continue
        nodes = []
        for ci in p["compose_items"]:
            sub = by_id.get(ci["profile_id"])
            if not sub:
                continue
            nodes.append({
                "profile_id": sub["id"],
                "profile_name": sub["name"],
                "kind": sub["kind"],
                "domain": ci["domain"],
                "domain_label": _PROFILE_DOMAIN_LABELS.get(ci["domain"], ci["domain"]),
                "condition": ci["condition"],
                "label": ci["label"],
                "summary": sub["summary"],
                "stage_nodes": sub["stage_nodes"],
            })
        p["compose_nodes"] = nodes
        if nodes:
            names_chain = " + ".join(n["profile_name"] for n in nodes[:3]) + ("…" if len(nodes) > 3 else "")
            p["summary"] = f"{'串联' if p['compose_mode'] == 'chain' else '引导'}：{names_chain}"
    return profiles


def _detect_profile_cycle(profiles_by_id: dict[str, dict], start_id: str, compose_items: list[dict]) -> None:
    def dfs(pid: str, trail: set[str]) -> bool:
        if pid in trail:
            return True
        prof = profiles_by_id.get(pid)
        if not prof or prof.get("kind") != "composite":
            return False
        next_trail = trail | {pid}
        for ci in prof.get("compose_items") or []:
            if dfs(str(ci.get("profile_id") or ""), next_trail):
                return True
        return False

    for ci in compose_items or []:
        sub_id = str(ci.get("profile_id") or "")
        if sub_id == start_id or dfs(sub_id, {start_id}):
            raise Problem("组合调度策略不能循环引用自身或形成环路", 400)


def resolve_effective_routing_policy(
    db=None,
    *,
    agent_spec: str = "auto",
    text: str = "",
    flow: str = "brief",
    has_attachments: bool = False,
    task_mode: str = "full",
    cfg: dict | None = None,
) -> dict:
    from . import smart_routing

    base_policy = get_routing_policy(db, cfg)
    norm = normalize_agent_spec(agent_spec)
    if not norm.startswith("route:"):
        return base_policy
    target_id = norm.split(":", 1)[1]
    profiles = base_policy.get("profiles") or []
    by_id = {p["id"]: p for p in profiles if isinstance(p, dict) and p.get("id")}
    if target_id not in by_id:
        return base_policy

    def _from_single(p: dict, matched_name: str = "") -> dict:
        nl_src = p.get("dispatch_skill") if p.get("kind") == "skill_dispatch" else (p.get("nl_preference") or "")
        parsed_rules = smart_routing.parse_nl_preference(nl_src or "").get("matched_rules", [])
        return {
            **base_policy,
            "kind": p.get("kind") or ("auto" if p.get("mode") == "auto" else "pipeline"),
            "mode": p["mode"],
            "strategy": p["strategy"],
            "nl_preference": p["nl_preference"],
            "parsed_rules": parsed_rules,
            "lane_overrides": dict(p.get("lane_overrides") or {}),
            "lane_override_params": dict(p.get("lane_override_params") or {}),
            "planner": p["planner"],
            "executor": p["executor"],
            "executor_fallback": p["executor_fallback"],
            "executor_fallback_params": dict(p.get("executor_fallback_params") or {}),
            "reviewer": p["reviewer"],
            "stages": list(p.get("stages") or []),
            "custom_stages": bool(p.get("custom_stages")),
            "brief_plan": bool(p.get("brief_plan", True)),
            "effective": bool(p.get("effective")),
            "brief_plan_effective": bool(p.get("brief_plan_effective")),
            "summary": p["summary"],
            "short_badge": p["short_badge"],
            "profile_id": p["id"],
            "profile_name": p["name"],
            "matched_profile_name": matched_name or p["name"],
            "thinking_model": p.get("thinking_model") or "",
            "thinking_model_params": dict(p.get("thinking_model_params") or {}),
            "model_pool": [dict(m) for m in (p.get("model_pool") or [])],
            "dispatch_skill": p.get("dispatch_skill") or "",
            "dispatch_skill_slug": p.get("dispatch_skill_slug") or "",
        }

    def _resolve(pid: str, visited: set[str]) -> dict:
        if pid in visited or len(visited) >= 4:
            return base_policy
        prof = by_id.get(pid)
        if not prof:
            return base_policy
        next_vis = visited | {pid}
        if prof.get("kind") != "composite":
            return _from_single(prof)

        comp_items = [ci for ci in (prof.get("compose_items") or []) if ci.get("profile_id") in by_id]
        if not comp_items:
            return base_policy

        if prof.get("compose_mode") == "chain":
            chained_stages: list[dict] = []
            for sub_idx, ci in enumerate(comp_items):
                sub_pol = _resolve(ci["profile_id"], next_vis)
                sub_stages = list(sub_pol.get("stages") or [])
                if not sub_stages:
                    sub_stages = _default_routing_stages(
                        sub_pol.get("planner", "auto"),
                        sub_pol.get("executor", "auto"),
                        sub_pol.get("reviewer", "auto"),
                    )
                sub_name = sub_pol.get("profile_name") or by_id[ci["profile_id"]]["name"]
                for st in sub_stages:
                    if len(chained_stages) >= 12:
                        break
                    chained_stages.append({
                        **st,
                        "id": f"c{sub_idx + 1}_{st.get('id', 'st')}"[:32],
                        "source_profile_id": ci["profile_id"],
                        "source_profile_name": sub_name,
                    })
            pl, ex, rv = _sync_slots_from_stages(chained_stages)
            return {
                **base_policy,
                "mode": "role",
                "planner": pl,
                "executor": ex,
                "reviewer": rv,
                "executor_fallback_params": {},
                "lane_override_params": {},
                "stages": chained_stages,
                "custom_stages": True,
                "brief_plan": True,
                "effective": bool(chained_stages),
                "brief_plan_effective": len(chained_stages) > 1,
                "summary": prof["summary"],
                "short_badge": prof["short_badge"],
                "profile_id": prof["id"],
                "profile_name": prof["name"],
                "matched_profile_name": prof["name"],
            }

        # compose_mode == "route": match keywords first, then domain, then fallback ("any" or first)
        clean_low = str(text or "").lower()
        feat = smart_routing.classify_task_features(text, flow=flow, has_attachments=has_attachments, task_mode=task_mode)
        feat_domain = feat.get("domain", "analysis")
        picked = None
        for ci in comp_items:
            cond = str(ci.get("condition") or "").strip()
            if cond:
                kws = [k.strip().lower() for k in re.split(r"[,，;；|/、\s]+", cond) if k.strip()]
                if any(kw in clean_low for kw in kws):
                    picked = ci
                    break
        if picked is None:
            for ci in comp_items:
                if ci.get("domain") == feat_domain:
                    picked = ci
                    break
        if picked is None:
            for ci in comp_items:
                if ci.get("domain") == "any":
                    picked = ci
                    break
        if picked is None:
            picked = comp_items[0]
        resolved = _resolve(picked["profile_id"], next_vis)
        resolved["composite_id"] = prof["id"]
        resolved["composite_name"] = prof["name"]
        resolved["matched_profile_id"] = picked["profile_id"]
        resolved["matched_profile_name"] = by_id[picked["profile_id"]]["name"]
        return resolved

    return _resolve(target_id, set())


def get_routing_policy(
    db=None,
    cfg: dict | None = None,
    enabled_cli: list[str] | None = None,
    secrets_map: dict[str, str] | None = None,
    *,
    custom_agents_list: list[dict] | None = None,
) -> dict:
    from . import smart_routing

    loaded = cfg if cfg is not None else (_load_config(db) if db is not None else {})
    raw = loaded.get("routing") if isinstance(loaded.get("routing"), dict) else {}
    mode = "role" if str(raw.get("mode") or "").strip().lower() == "role" else "auto"
    strategy = str(raw.get("strategy") or "balanced").strip().lower()
    if strategy not in ROUTING_STRATEGIES:
        strategy = "balanced"
    nl_preference = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(raw.get("nl_preference") or "")).strip()[:400]
    raw_lanes = raw.get("lane_overrides") if isinstance(raw.get("lane_overrides"), dict) else {}
    raw_lane_params = raw.get("lane_override_params") if isinstance(raw.get("lane_override_params"), dict) else {}
    lane_overrides = {}
    lane_override_params = {}
    for lk in ROUTING_LANE_KEYS:
        lv = normalize_agent_spec(str(raw_lanes.get(lk) or "auto"))
        valid_lv = lv if (is_valid_agent_spec(lv) and lv != "local") else "auto"
        lane_overrides[lk] = valid_lv
        lp = {} if valid_lv == "auto" else compact_model_params(normalize_model_params(raw_lane_params.get(lk), strict=False))
        if lp:
            lane_override_params[lk] = lp

    planner = normalize_agent_spec(str(raw.get("planner") or "auto"))
    if not is_valid_agent_spec(planner) or planner == "local":
        planner = "auto"
    executor = normalize_agent_spec(str(raw.get("executor") or "auto"))
    if not is_valid_agent_spec(executor) or executor == "local":
        executor = "auto"
    executor_fallback = normalize_agent_spec(str(raw.get("executor_fallback") or "auto"))
    if not is_valid_agent_spec(executor_fallback, allow_none=True) or executor_fallback == "local":
        executor_fallback = "auto"
    executor_fallback_params = {} if executor_fallback in ("auto", "none") else compact_model_params(normalize_model_params(raw.get("executor_fallback_params"), strict=False))
    reviewer = normalize_agent_spec(str(raw.get("reviewer") or "auto"))
    if not is_valid_agent_spec(reviewer) or reviewer == "local":
        reviewer = "auto"
    brief_plan = bool(raw.get("brief_plan", True))
    stages, custom_stages = _normalize_routing_stages(
        raw.get("stages"), planner, executor, reviewer, strict=False
    )
    if raw.get("stages"):
        planner, executor, reviewer = _sync_slots_from_stages(stages)
    custom_roles = _normalize_custom_roles(raw.get("custom_roles"))
    smap = secrets_map if isinstance(secrets_map, dict) else {}
    disp_map = _routing_agent_display_map(loaded, smap, custom_agents_list=custom_agents_list)
    profiles = _normalize_routing_profiles(
        raw.get("profiles"), loaded, smap, strict=False,
        custom_agents_list=custom_agents_list, display_map=disp_map,
    )

    parsed_rules = smart_routing.parse_nl_preference(nl_preference).get("matched_rules", [])
    effective, summary, short_badge = _build_routing_summary(
        mode, strategy, nl_preference, lane_overrides, planner, executor, executor_fallback, reviewer,
        stages, custom_stages, *disp_map,
    )
    brief_plan_effective = (mode == "role") and brief_plan and (
        (custom_stages and len(stages) > 1) or (planner != "auto" and planner != executor)
    )
    def_think, def_pool = default_thinking_model_and_pool(
        db, loaded, smap, enabled_cli=enabled_cli,
        custom_agents_list=custom_agents_list, display_map=disp_map,
    )

    return {
        "mode": mode,
        "strategy": strategy,
        "nl_preference": nl_preference,
        "parsed_rules": parsed_rules,
        "lane_overrides": lane_overrides,
        "lane_override_params": lane_override_params,
        "planner": planner,
        "orchestrator": planner,
        "executor": executor,
        "executor_fallback": executor_fallback,
        "executor_fallback_params": executor_fallback_params,
        "reviewer": reviewer,
        "agent_order": agent_priority_order(loaded),
        "stages": stages,
        "custom_stages": custom_stages,
        "custom_roles": custom_roles,
        "profiles": profiles,
        "brief_plan": brief_plan,
        "effective": effective,
        "brief_plan_effective": brief_plan_effective,
        "summary": summary,
        "short_badge": short_badge,
        "default_thinking_model": def_think,
        "default_model_pool": def_pool,
        "default_dispatch_skill_template": DEFAULT_DISPATCH_SKILL_TEMPLATE,
    }


def _routing_agent_display_map(
    cfg: dict,
    secrets_map: dict[str, str],
    *,
    custom_agents_list: list[dict] | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Return full and short display names for routing summary (custom roles / models / cli:)."""
    full = dict(_ROUTING_LABELS)
    short = dict(_ROUTING_SHORT)
    for cid in all_provider_ids(cfg):
        ent = _resolved_provider_entry(cid, cfg, secrets_map)
        if not ent:
            continue
        full[f"model:{cid}"] = ent["label"]
        short[f"model:{cid}"] = ent["label"]
        for pm in ent.get("pinned_models") or []:
            full[f"model:{cid}:{pm}"] = f"{ent['label']}·{pm}"
            short[f"model:{cid}:{pm}"] = pm[:16]
    if custom_agents_list is None:
        from . import custom_agents
        custom_agents_list = custom_agents.list_custom_agents(cfg=cfg)
    for ca in custom_agents_list:
        full[ca["id"]] = ca["name"]
        short[ca["id"]] = ca["name"][:14]
    raw_profiles = (cfg.get("routing") or {}).get("profiles") or []
    for rp in raw_profiles:
        if isinstance(rp, dict) and rp.get("id") and rp.get("name"):
            full[f"route:{rp['id']}"] = str(rp["name"])
            short[f"route:{rp['id']}"] = str(rp["name"])[:14]
    return full, short


def save_routing_policy(db, store_root: Path | str | None, data: dict) -> dict:
    if not isinstance(data, dict):
        raise Problem("参数格式无效")
    cfg = _load_config(db)
    secrets_map = _read_secrets(store_root)
    routing = dict(cfg.get("routing") or {})
    prev_mode = "role" if str(routing.get("mode") or "").strip().lower() == "role" else "auto"

    if "mode" in data:
        mode = str(data.get("mode") or "").strip().lower()
        if mode not in ("auto", "role"):
            raise Problem("无效的调度策略参数", 400)
        routing["mode"] = mode
    else:
        routing["mode"] = prev_mode

    if "strategy" in data:
        strat = str(data.get("strategy") or "").strip().lower()
        if strat not in ROUTING_STRATEGIES:
            raise Problem("无效的调度档位参数", 400)
        routing["strategy"] = strat
    elif "strategy" not in routing:
        routing["strategy"] = "balanced"

    if "nl_preference" in data:
        nl = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(data.get("nl_preference") or "")).strip()[:400]
        routing["nl_preference"] = nl

    if "save_role" in data and isinstance(data.get("save_role"), dict):
        sr = data["save_role"]
        label = re.sub(r"[\x00-\x1f\x7f]", "", str(sr.get("label") or sr.get("name") or "")).strip()[:20]
        if not label:
            raise Problem("自定义职能名称不能为空", 400)
        role_val = str(sr.get("role") or "execute").strip().lower()
        if role_val not in ROUTING_STAGE_ROLES:
            raise Problem("底层执行模式仅支持 plan / execute / review", 400)
        duty_val = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", "", str(sr.get("duty") or "")).strip()[:300]
        cur_roles = _normalize_custom_roles(routing.get("custom_roles"))
        rid = re.sub(r"[^a-z0-9_-]", "", str(sr.get("id") or "").strip().lower())[:28]
        updated = False
        if rid:
            for it in cur_roles:
                if it["id"] == rid:
                    it.update({"label": label, "role": role_val, "duty": duty_val})
                    updated = True
                    break
        if not updated:
            for it in cur_roles:
                if it["label"] == label:
                    it.update({"role": role_val, "duty": duty_val})
                    updated = True
                    break
        if not updated:
            new_rid = rid or f"role_{len(cur_roles) + 1}_{secrets.token_hex(2)}"
            cur_roles.append({"id": new_rid[:28], "label": label, "role": role_val, "duty": duty_val})
        routing["custom_roles"] = cur_roles[:24]

    if "delete_role" in data and str(data.get("delete_role") or "").strip():
        del_id = str(data.get("delete_role") or "").strip().lower()
        cur_roles = _normalize_custom_roles(routing.get("custom_roles"))
        routing["custom_roles"] = [it for it in cur_roles if it["id"] != del_id]

    if "lane_overrides" in data:
        raw_lanes = data.get("lane_overrides")
        if raw_lanes is not None and not isinstance(raw_lanes, dict):
            raise Problem("无效的通道特派参数", 400)
        cur_lanes = dict(routing.get("lane_overrides") or {})
        cur_lane_params = dict(routing.get("lane_override_params") or {}) if isinstance(routing.get("lane_override_params"), dict) else {}
        explicit_lane_params = data.get("lane_override_params") if isinstance(data.get("lane_override_params"), dict) else {}
        for lk, lv_raw in (raw_lanes or {}).items():
            if lk not in ROUTING_LANE_KEYS:
                raise Problem("无效的通道名称", 400)
            lv = normalize_agent_spec(str(lv_raw or "auto"))
            if not is_valid_agent_spec(lv) or lv == "local":
                raise Problem("无效的通道执行引擎", 400)
            if lk not in explicit_lane_params and cur_lanes.get(lk) != lv:
                cur_lane_params.pop(lk, None)
            if lv == "auto":
                cur_lane_params.pop(lk, None)
            cur_lanes[lk] = lv
        routing["lane_overrides"] = cur_lanes
        routing["lane_override_params"] = cur_lane_params

    if "lane_override_params" in data:
        raw_lp = data.get("lane_override_params")
        if raw_lp is not None and not isinstance(raw_lp, dict):
            raise Problem("无效的通道模型参数", 400)
        cur_lanes = dict(routing.get("lane_overrides") or {})
        cur_lane_params = dict(routing.get("lane_override_params") or {}) if isinstance(routing.get("lane_override_params"), dict) else {}
        for lk, pv in (raw_lp or {}).items():
            if lk not in ROUTING_LANE_KEYS:
                raise Problem("无效的通道名称", 400)
            lv = normalize_agent_spec(str(cur_lanes.get(lk) or "auto"))
            if lv == "auto":
                cur_lane_params.pop(lk, None)
                continue
            cleaned_lp = compact_model_params(normalize_model_params(pv, strict=True))
            if cleaned_lp:
                cur_lane_params[lk] = cleaned_lp
            else:
                cur_lane_params.pop(lk, None)
        routing["lane_override_params"] = cur_lane_params

    if "agent_order" in data and isinstance(data.get("agent_order"), list):
        cleaned_order: list[str] = []
        for item in data["agent_order"][:32]:
            aid = normalize_agent_spec(str(item or ""))
            if aid and aid not in ("auto", "local") and not aid.startswith("route:") and aid not in cleaned_order:
                cleaned_order.append(aid)
        routing["agent_order"] = cleaned_order

    if "orchestrator" in data:
        orch_val = normalize_agent_spec(str(data.get("orchestrator") or "auto"))
        if not is_valid_agent_spec(orch_val) or orch_val == "local":
            raise Problem("无效的调度策略参数", 400)
        routing["planner"] = orch_val
        routing["reviewer"] = orch_val
        if "mode" not in data:
            routing["mode"] = "role" if (orch_val != "auto" or str(data.get("executor") or routing.get("executor") or "auto") != "auto") else "auto"

    prev_slots = {k: str(routing.get(k) or "auto") for k in ("planner", "executor", "reviewer")}
    for slot_key in ("planner", "executor", "reviewer"):
        if slot_key in data:
            val = normalize_agent_spec(str(data.get(slot_key) or "auto"))
            if not is_valid_agent_spec(val) or val == "local":
                raise Problem("无效的调度策略参数", 400)
            routing[slot_key] = val

    if data.get("reset_stages"):
        routing.pop("stages", None)
    elif "stages" in data:
        norm_stages, custom_flag = _normalize_routing_stages(data.get("stages"), strict=True)
        pl, ex, rv = _sync_slots_from_stages(norm_stages)
        routing["planner"] = pl
        routing["executor"] = ex
        routing["reviewer"] = rv
        if custom_flag or any(st.get("model_params") for st in norm_stages):
            routing["stages"] = norm_stages
        else:
            routing.pop("stages", None)
    elif routing.get("stages") and any(k in data for k in ("planner", "executor", "reviewer")):
        cur_stages, _ = _normalize_routing_stages(routing.get("stages"), strict=False)
        for role_name, slot_key in (("plan", "planner"), ("execute", "executor")):
            if slot_key in data:
                for st in cur_stages:
                    if st.get("role") == role_name:
                        st["agent"] = routing[slot_key]
                        if prev_slots[slot_key] != routing[slot_key] or routing[slot_key] == "auto":
                            st["model_params"] = {}
                        break
        if "reviewer" in data:
            for st in reversed(cur_stages):
                if st.get("role") == "review":
                    st["agent"] = routing["reviewer"]
                    if prev_slots["reviewer"] != routing["reviewer"] or routing["reviewer"] == "auto":
                        st["model_params"] = {}
                    break
        routing["stages"] = cur_stages

    if "executor_fallback" in data:
        prev_fb = str(routing.get("executor_fallback") or "auto")
        fb = normalize_agent_spec(str(data.get("executor_fallback") or "auto"))
        if not is_valid_agent_spec(fb, allow_none=True) or fb == "local":
            raise Problem("无效的调度策略参数", 400)
        routing["executor_fallback"] = fb
        if ("executor_fallback_params" not in data and prev_fb != fb) or fb in ("auto", "none"):
            routing["executor_fallback_params"] = {}

    if "executor_fallback_params" in data:
        fb = normalize_agent_spec(str(routing.get("executor_fallback") or "auto"))
        if fb in ("auto", "none"):
            routing["executor_fallback_params"] = {}
        else:
            routing["executor_fallback_params"] = compact_model_params(normalize_model_params(data.get("executor_fallback_params"), strict=True))

    if "brief_plan" in data:
        if not isinstance(data.get("brief_plan"), bool):
            raise Problem("无效的调度策略参数", 400)
        routing["brief_plan"] = data["brief_plan"]
    elif "brief_plan" not in routing:
        routing["brief_plan"] = True

    no_role_specified = (
        all(k not in data for k in ("planner", "executor", "reviewer", "stages"))
        and not routing.get("stages")
        and all(str(routing.get(k) or "auto").strip().lower() == "auto" for k in ("planner", "executor", "reviewer"))
    )
    if routing["mode"] == "role" and no_role_specified:
        enabled_cli = [c["id"] for c in list_cli_agents(db, cfg) if c.get("enabled")]
        if enabled_cli:
            planner = "antigravity" if "antigravity" in enabled_cli else enabled_cli[0]
            exec_prio = ("codex", "claude", "antigravity", "grokbot")
            executor = next((a for a in exec_prio if a in enabled_cli and a != planner), planner)
            fallback = next((a for a in ("claude", "codex", "antigravity", "grokbot") if a in enabled_cli and a not in (planner, executor)), "auto")
            reviewer = planner if planner != executor else "auto"
            routing["planner"] = planner
            routing["executor"] = executor
            routing["executor_fallback"] = fallback
            routing["reviewer"] = reviewer
        if "brief_plan" not in data:
            routing["brief_plan"] = True

    if "save_profile" in data and isinstance(data.get("save_profile"), dict):
        sp = dict(data["save_profile"])
        raw_id = re.sub(r"[^a-z0-9_-]", "", str(sp.get("id") or "").strip().lower())[:32]
        if not raw_id or not re.match(r"^[a-z0-9][a-z0-9_-]{1,31}$", raw_id):
            raw_id = f"rp_{secrets.token_hex(3)}"
        sp["id"] = raw_id
        cur_profiles = _normalize_routing_profiles(routing.get("profiles"), cfg, secrets_map, strict=False)
        norm_new = _normalize_routing_profiles([sp], cfg, secrets_map, strict=True)[0]
        by_id = {p["id"]: p for p in cur_profiles}
        if norm_new["kind"] == "composite":
            _detect_profile_cycle(by_id, norm_new["id"], norm_new.get("compose_items") or [])
        by_id[norm_new["id"]] = norm_new
        updated_list = [by_id[p["id"]] for p in cur_profiles if p["id"] in by_id]
        if not any(p["id"] == norm_new["id"] for p in cur_profiles):
            updated_list.append(norm_new)
        routing["profiles"] = [
            {
                "id": p["id"],
                "name": p["name"],
                "kind": p["kind"],
                "mode": p["mode"],
                "strategy": p["strategy"],
                "nl_preference": p["nl_preference"],
                "lane_overrides": p["lane_overrides"],
                "lane_override_params": p["lane_override_params"],
                "planner": p["planner"],
                "orchestrator": p.get("orchestrator", p["planner"]),
                "orchestrator_params": p.get("orchestrator_params", {}),
                "executor": p["executor"],
                "executor_params": p.get("executor_params", {}),
                "executor_fallback": p["executor_fallback"],
                "executor_fallback_params": p["executor_fallback_params"],
                "reviewer": p["reviewer"],
                "stages": p["stages"],
                "brief_plan": p["brief_plan"],
                "compose_mode": p["compose_mode"],
                "compose_items": p["compose_items"],
                "thinking_model": p.get("thinking_model", ""),
                "thinking_model_params": p.get("thinking_model_params", {}),
                "model_pool": [
                    {
                        "id": m.get("id", ""),
                        "agent": m.get("agent", ""),
                        "model_params": m.get("model_params", {}),
                        "note": m.get("note", ""),
                    }
                    for m in (p.get("model_pool") or [])
                    if isinstance(m, dict) and m.get("agent")
                ],
                "dispatch_skill": p.get("dispatch_skill", ""),
                "dispatch_skill_slug": p.get("dispatch_skill_slug", ""),
            }
            for p in updated_list[:24]
        ]

    if "delete_profile" in data and str(data.get("delete_profile") or "").strip():
        del_pid = re.sub(r"[^a-z0-9_-]", "", str(data.get("delete_profile") or "").strip().lower())
        cur_profiles = routing.get("profiles") if isinstance(routing.get("profiles"), list) else []
        kept = []
        for p in cur_profiles:
            if not isinstance(p, dict) or str(p.get("id") or "") == del_pid:
                continue
            if p.get("kind") == "composite" and isinstance(p.get("compose_items"), list):
                p = {**p, "compose_items": [ci for ci in p["compose_items"] if isinstance(ci, dict) and ci.get("profile_id") != del_pid]}
            kept.append(p)
        routing["profiles"] = kept

    # Auto-enable worker_enabled (and auto-pin submodel) for any ready standalone model assigned into slots, custom stages, lanes, or profiles
    profile_agents = []
    for prof in (routing.get("profiles") or []):
        if isinstance(prof, dict):
            profile_agents.extend([
                prof.get("planner"),
                prof.get("executor"),
                prof.get("executor_fallback"),
                prof.get("reviewer"),
                prof.get("thinking_model"),
                *[m.get("agent") for m in (prof.get("model_pool") or []) if isinstance(m, dict)],
                *[st.get("agent") for st in (prof.get("stages") or []) if isinstance(st, dict)],
                *(prof.get("lane_overrides") or {}).values(),
            ])
    assigned_agents = [
        routing.get("planner"),
        routing.get("executor"),
        routing.get("executor_fallback"),
        routing.get("reviewer"),
        *[st.get("agent") for st in (routing.get("stages") or []) if isinstance(st, dict)],
        *(routing.get("lane_overrides") or {}).values(),
        *profile_agents,
    ]
    prov_map = dict(cfg.get("providers") or {})
    prov_changed = False
    valid_pids = set(all_provider_ids(cfg))
    for aid in assigned_agents:
        if isinstance(aid, str) and aid.lower().startswith("model:"):
            pid, sub_model = parse_model_agent_id(aid)
            if pid in valid_pids:
                ent = _resolved_provider_entry(pid, cfg, secrets_map)
                if ent and ent["ready"]:
                    p_entry = dict(prov_map.get(pid) or {})
                    if not ent["worker_enabled"]:
                        p_entry["worker_enabled"] = True
                        prov_changed = True
                    if sub_model and sub_model != ent["model"]:
                        pinned = list(ent.get("pinned_models") or [])
                        if sub_model not in pinned:
                            pinned.append(sub_model)
                            p_entry["pinned_models"] = pinned[:12]
                            prov_changed = True
                    if prov_changed:
                        prov_map[pid] = p_entry
    if prov_changed:
        cfg["providers"] = prov_map

    cfg["routing"] = routing
    _save_config(db, cfg)
    if prov_changed:
        _apply_process_overrides(cfg, secrets_map)
    return list_providers(db, store_root)


_NON_VISION_MODEL_RE = re.compile(
    r"(?:deepseek-(?:chat|reasoner|r1|v2|v3|coder)|gpt-3\.5|o1-mini|text-embedding|bge-|whisper|tts-|dall-e|"
    r"qwen-(?:turbo|plus|max|long|coder)|qwen2\.5-coder|yi-lightning|doubao-pro-\d+k)",
    re.I,
)
_VISION_MODEL_RE = re.compile(
    r"(?:gemini-(?:1\.5|2|3)|claude-(?:3|4|sonnet|opus|haiku)|"
    r"gpt-4(?:o|\.1|\.5|-vision|-turbo)|gpt-5|\bo[134](?:[-_]|$)|"
    r"grok-(?:2-vision|3|4)|qwen[0-9.]*[-_]?vl|\bqvq\b|glm-4(?:\.\d+)?v|"
    r"llava|pixtral|minicpm-v|internvl|gemma-3|llama-4|step-1v|doubao-vision|vision|\bvl\b)",
    re.I,
)
_DATA_IMAGE_URL_RE = re.compile(r"^data:(image/[a-z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$", re.I)


def provider_supports_vision(provider_cfg: dict | None, model_override: str = "") -> bool:
    """Return True when the configured model/provider supports multimodal image inputs."""
    if not isinstance(provider_cfg, dict):
        return False
    explicit = provider_cfg.get("supports_vision")
    if isinstance(explicit, bool):
        return explicit
    model = str(model_override or provider_cfg.get("model") or "").strip()
    protocol = str(provider_cfg.get("protocol") or "openai").strip().lower()
    pid = str(provider_cfg.get("id") or "").strip().lower()
    if model and _NON_VISION_MODEL_RE.search(model):
        if not re.search(r"(?:vision|[-_]vl\b)", model, re.I):
            return False
    if model and _VISION_MODEL_RE.search(model):
        return True
    if protocol in ("gemini", "anthropic") or pid in ("gemini", "anthropic"):
        return True
    return False


def _parse_data_image_url(url: str) -> tuple[str, str] | None:
    m = _DATA_IMAGE_URL_RE.match(str(url or "").strip())
    if not m:
        return None
    mime = m.group(1).lower()
    b64 = re.sub(r"\s+", "", m.group(2))
    return (mime, b64) if b64 else None


def apply_anthropic_cache_control(req_obj: dict, *, cache_messages: bool = True) -> dict:
    """Idempotently attach up to 4 Anthropic ephemeral cache breakpoints without breaking tests."""
    if not isinstance(req_obj, dict):
        return req_obj
    breakpoints = 0
    # 1) System prompt (handles str or list; skips empty text blocks to avoid 400).
    sys_val = req_obj.get("system")
    if isinstance(sys_val, str) and sys_val.strip():
        req_obj["system"] = [{"type": "text", "text": sys_val, "cache_control": {"type": "ephemeral"}}]
        breakpoints += 1
    elif isinstance(sys_val, list) and sys_val:
        already = any(isinstance(b, dict) and b.get("cache_control") for b in sys_val)
        if already:
            breakpoints += sum(1 for b in sys_val if isinstance(b, dict) and b.get("cache_control"))
        else:
            for b in reversed(sys_val):
                if isinstance(b, dict) and (b.get("type") != "text" or str(b.get("text") or "").strip()):
                    b["cache_control"] = {"type": "ephemeral"}
                    breakpoints += 1
                    break
    # 2) Last tool schema definition (count all pre-existing tool breakpoints).
    tools = req_obj.get("tools")
    if isinstance(tools, list) and tools:
        existing_tool_bp = sum(1 for t in tools if isinstance(t, dict) and t.get("cache_control"))
        breakpoints += existing_tool_bp
        if existing_tool_bp == 0 and breakpoints < 4 and isinstance(tools[-1], dict):
            tools[-1]["cache_control"] = {"type": "ephemeral"}
            breakpoints += 1
    # 3) Rolling breakpoint on the latest non-empty user message in multi-step loops.
    # Strip older message cache_control markers first so 24-step loops never exceed Anthropic's 4-breakpoint cap.
    msgs = req_obj.get("messages")
    if cache_messages and isinstance(msgs, list) and msgs:
        for msg in msgs:
            if not isinstance(msg, dict):
                continue
            content = msg.get("content")
            if isinstance(content, list):
                for blk in content:
                    if isinstance(blk, dict) and "cache_control" in blk:
                        blk.pop("cache_control", None)
        if breakpoints < 4 and len(msgs) >= 3:
            for msg in reversed(msgs):
                if not isinstance(msg, dict) or msg.get("role") != "user":
                    continue
                content = msg.get("content")
                if isinstance(content, list) and content:
                    target = None
                    for blk in reversed(content):
                        if not isinstance(blk, dict):
                            continue
                        if blk.get("type") == "text" and not str(blk.get("text") or "").strip():
                            continue
                        target = blk
                        break
                    if target is not None:
                        target["cache_control"] = {"type": "ephemeral"}
                        breakpoints += 1
                        break
                elif isinstance(content, str) and content.strip():
                    msg["content"] = [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]
                    breakpoints += 1
                    break
    return req_obj


def _anthropic_request_from_openai(payload: dict) -> dict:
    raw_msgs = payload.get("messages") or []
    system_parts = []
    out_msgs = []
    for msg in raw_msgs:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user")
        content = msg.get("content")
        if role == "system":
            if isinstance(content, str) and content.strip():
                system_parts.append(content.strip())
            continue
        if role == "assistant" and (msg.get("tool_calls") or msg.get("_anthropic_raw_blocks")):
            raw_blocks = msg.get("_anthropic_raw_blocks")
            if isinstance(raw_blocks, list) and raw_blocks:
                out_msgs.append({"role": "assistant", "content": [dict(b) for b in raw_blocks if isinstance(b, dict)]})
                continue
            blocks = []
            if isinstance(content, str) and content.strip():
                blocks.append({"type": "text", "text": content})
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except ValueError:
                    parsed_args = {}
                blocks.append({
                    "type": "tool_use",
                    "id": str(tc.get("id") or f"toolu_{secrets.token_hex(6)}"),
                    "name": str(fn.get("name") or ""),
                    "input": parsed_args,
                })
            out_msgs.append({"role": "assistant", "content": blocks})
            continue
        if role == "tool":
            block = {
                "type": "tool_result",
                "tool_use_id": str(msg.get("tool_call_id") or ""),
                "content": str(content or ""),
            }
            if out_msgs and out_msgs[-1]["role"] == "user" and isinstance(out_msgs[-1]["content"], list):
                out_msgs[-1]["content"].append(block)
            else:
                out_msgs.append({"role": "user", "content": [block]})
            continue
        if isinstance(content, list):
            blocks = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = str(part.get("type") or "").lower()
                if ptype == "text" and isinstance(part.get("text"), str):
                    blocks.append({"type": "text", "text": part["text"]})
                elif ptype == "image_url":
                    img_obj = part.get("image_url")
                    raw_url = img_obj.get("url") if isinstance(img_obj, dict) else (img_obj if isinstance(img_obj, str) else "")
                    parsed_img = _parse_data_image_url(raw_url)
                    if parsed_img:
                        mime, b64 = parsed_img
                        blocks.append({
                            "type": "image",
                            "source": {"type": "base64", "media_type": mime, "data": b64},
                        })
            out_msgs.append({"role": "assistant" if role == "assistant" else "user", "content": blocks or ""})
            continue
        text = content if isinstance(content, str) else json.dumps(content or "", ensure_ascii=False)
        out_msgs.append({"role": "assistant" if role == "assistant" else "user", "content": text or ""})

    if not out_msgs:
        out_msgs.append({"role": "user", "content": "ping"})

    req_obj: dict = {
        "model": str(payload.get("model") or "claude-sonnet-4-5"),
        "max_tokens": int(payload.get("max_tokens") or 2048),
        "messages": out_msgs,
    }
    effort = str(payload.get("effort") or payload.get("_effort") or "").strip().lower()
    raw_tb = payload.get("_thinking_budget")
    budget = 0
    if isinstance(raw_tb, (int, float)) and int(raw_tb) >= 256:
        budget = int(raw_tb)
    elif effort in ("minimal", "low", "medium", "high", "xhigh", "max"):
        budget_map = {"minimal": 1024, "low": 2048, "medium": 4096, "high": 8192, "xhigh": 12288, "max": 16384}
        budget = budget_map[effort]
    if budget > 0 and effort != "none":
        req_obj["thinking"] = {"type": "enabled", "budget_tokens": budget}
        req_obj["max_tokens"] = max(req_obj["max_tokens"], budget + 2048)
    elif payload.get("temperature") is not None:
        req_obj["temperature"] = float(payload["temperature"])
    if payload.get("top_p") is not None:
        req_obj["top_p"] = float(payload["top_p"])
    if system_parts:
        req_obj["system"] = "\n\n".join(system_parts)
    tools = []
    for t in payload.get("tools") or []:
        if not isinstance(t, dict):
            continue
        fn = t.get("function") if isinstance(t.get("function"), dict) else t
        if fn.get("name"):
            tools.append({
                "name": str(fn["name"]),
                "description": str(fn.get("description") or ""),
                "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
            })
    if tools:
        req_obj["tools"] = tools
        raw_tc = payload.get("tool_choice")
        if raw_tc == "auto":
            req_obj["tool_choice"] = {"type": "auto"}
        elif raw_tc in ("required", "any"):
            req_obj["tool_choice"] = {"type": "any"}
        elif isinstance(raw_tc, dict):
            fn_name = str(((raw_tc.get("function") or {}).get("name") if isinstance(raw_tc.get("function"), dict) else raw_tc.get("name")) or "").strip()
            if fn_name:
                req_obj["tool_choice"] = {"type": "tool", "name": fn_name}
    return req_obj


def _anthropic_response_to_openai(resp: dict) -> dict:
    blocks = resp.get("content") or []
    texts = []
    tool_calls = []
    raw_blocks = [dict(blk) for blk in blocks if isinstance(blk, dict)]
    for blk in raw_blocks:
        btype = blk.get("type")
        if btype == "text" and isinstance(blk.get("text"), str):
            texts.append(blk["text"])
        elif btype == "tool_use":
            tool_calls.append({
                "id": str(blk.get("id") or f"call_{secrets.token_hex(6)}"),
                "type": "function",
                "function": {
                    "name": str(blk.get("name") or ""),
                    "arguments": json.dumps(blk.get("input") or {}, ensure_ascii=False),
                },
            })
    message: dict = {"role": "assistant", "content": "\n".join(texts).strip()}
    if tool_calls:
        message["tool_calls"] = tool_calls
    if any(isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking", "tool_use") for b in raw_blocks):
        message["_anthropic_raw_blocks"] = raw_blocks
    out_obj: dict = {"choices": [{"message": message}]}
    if isinstance(resp.get("usage"), dict):
        out_obj["usage"] = resp["usage"]
    return out_obj


def _openai_responses_request_from_openai(payload: dict) -> dict:
    system_parts: list[str] = []
    input_msgs: list[dict] = []
    for msg in payload.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").lower()
        content = msg.get("content")
        if role in ("system", "developer"):
            text = content if isinstance(content, str) else json.dumps(content or "", ensure_ascii=False)
            if text.strip():
                system_parts.append(text.strip())
            continue
        if role == "tool":
            call_id = str(msg.get("tool_call_id") or "").strip()
            out_txt = content if isinstance(content, str) else json.dumps(content or "", ensure_ascii=False)
            input_msgs.append({"type": "function_call_output", "call_id": call_id, "output": out_txt})
            continue
        if role == "assistant" and isinstance(msg.get("tool_calls"), list) and msg.get("tool_calls"):
            text = content if isinstance(content, str) else ""
            if text.strip():
                input_msgs.append({"role": "assistant", "content": text})
            for tc in msg["tool_calls"]:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                input_msgs.append({
                    "type": "function_call",
                    "call_id": str(tc.get("id") or ""),
                    "name": str(fn.get("name") or ""),
                    "arguments": fn.get("arguments") if isinstance(fn.get("arguments"), str) else json.dumps(fn.get("arguments") or {}, ensure_ascii=False),
                })
            continue
        if isinstance(content, list):
            parts_out = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = str(part.get("type") or "").lower()
                if ptype == "text" and isinstance(part.get("text"), str):
                    parts_out.append({"type": "input_text", "text": part["text"]})
                elif ptype == "image_url":
                    img_obj = part.get("image_url")
                    raw_url = img_obj.get("url") if isinstance(img_obj, dict) else (img_obj if isinstance(img_obj, str) else "")
                    if raw_url:
                        parts_out.append({"type": "input_image", "image_url": raw_url})
            input_msgs.append({
                "role": "assistant" if role == "assistant" else "user",
                "content": parts_out or "",
            })
            continue
        text = content if isinstance(content, str) else json.dumps(content or "", ensure_ascii=False)
        input_msgs.append({
            "role": "assistant" if role == "assistant" else "user",
            "content": text or "",
        })
    if not input_msgs:
        input_msgs.append({"role": "user", "content": "ping"})
    req_obj: dict = {
        "model": str(payload.get("model") or "gpt-4.1"),
        "input": input_msgs,
        "stream": False,
    }
    if payload.get("max_tokens"):
        req_obj["max_output_tokens"] = int(payload["max_tokens"])
    if system_parts:
        req_obj["instructions"] = "\n\n".join(system_parts)
    if payload.get("temperature") is not None:
        req_obj["temperature"] = float(payload["temperature"])
    if payload.get("top_p") is not None:
        req_obj["top_p"] = float(payload["top_p"])
    if payload.get("tools"):
        resp_tools: list[dict] = []
        for t in payload["tools"]:
            if isinstance(t, dict) and isinstance(t.get("function"), dict):
                fn = t["function"]
                resp_tools.append({
                    "type": "function",
                    "name": str(fn.get("name") or ""),
                    "description": str(fn.get("description") or ""),
                    "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                })
        if resp_tools:
            req_obj["tools"] = resp_tools
            if payload.get("tool_choice") is not None:
                req_obj["tool_choice"] = payload["tool_choice"]
    effort = str(payload.get("effort") or payload.get("_effort") or "").strip().lower()
    if effort and effort != "none":
        req_obj["reasoning"] = {"effort": "high" if effort in ("xhigh", "max") else effort}
    return req_obj


def _openai_responses_to_openai(resp: dict) -> dict:
    texts: list[str] = []
    tool_calls: list[dict] = []
    for item in resp.get("output") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "function_call":
            raw_args = item.get("arguments")
            if not isinstance(raw_args, str):
                raw_args = json.dumps(raw_args or {}, ensure_ascii=False)
            tool_calls.append({
                "id": str(item.get("call_id") or item.get("id") or f"call_{len(tool_calls) + 1}"),
                "type": "function",
                "function": {"name": str(item.get("name") or ""), "arguments": raw_args},
            })
            continue
        for part in item.get("content") or []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                texts.append(part["text"])
    if not texts and not tool_calls and isinstance(resp.get("output_text"), str) and resp["output_text"].strip():
        texts.append(resp["output_text"])
    msg_out: dict = {"role": "assistant", "content": "\n".join(texts).strip()}
    if tool_calls:
        msg_out["tool_calls"] = tool_calls
    out_obj: dict = {"choices": [{"message": msg_out}]}
    if isinstance(resp.get("usage"), dict):
        u = resp["usage"]
        norm_u: dict = {
            "prompt_tokens": int(u.get("input_tokens") or u.get("prompt_tokens") or 0),
            "completion_tokens": int(u.get("output_tokens") or u.get("completion_tokens") or 0),
        }
        if isinstance(u.get("input_tokens_details"), dict):
            norm_u["prompt_tokens_details"] = u["input_tokens_details"]
        elif isinstance(u.get("prompt_tokens_details"), dict):
            norm_u["prompt_tokens_details"] = u["prompt_tokens_details"]
        out_obj["usage"] = norm_u
    return out_obj


def _sanitize_gemini_schema(schema) -> dict:
    """Recursively strip OpenAI JSON Schema keywords rejected by Gemini functionDeclarations."""
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    out: dict = {}
    raw_type = schema.get("type")
    if isinstance(raw_type, list):
        non_null = [str(t).lower() for t in raw_type if str(t).lower() != "null"]
        out["type"] = non_null[0] if non_null else "string"
        if "null" in [str(t).lower() for t in raw_type]:
            out["nullable"] = True
    elif isinstance(raw_type, str) and raw_type.strip():
        out["type"] = raw_type.strip().lower()
    if isinstance(schema.get("nullable"), bool):
        out["nullable"] = schema["nullable"]
    if isinstance(schema.get("description"), str) and schema["description"]:
        out["description"] = schema["description"]
    if isinstance(schema.get("enum"), list) and schema["enum"]:
        out["enum"] = list(schema["enum"])
    if isinstance(schema.get("properties"), dict):
        out["properties"] = {
            str(k): _sanitize_gemini_schema(v)
            for k, v in schema["properties"].items()
            if isinstance(k, str)
        }
        if "type" not in out:
            out["type"] = "object"
    if isinstance(schema.get("required"), list):
        out["required"] = [str(x) for x in schema["required"] if isinstance(x, str)]
    if "items" in schema and isinstance(schema["items"], dict):
        out["items"] = _sanitize_gemini_schema(schema["items"])
        if "type" not in out:
            out["type"] = "array"
    for num_key in ("minimum", "maximum", "minItems", "maxItems", "minLength", "maxLength"):
        if isinstance(schema.get(num_key), (int, float)):
            out[num_key] = schema[num_key]
    if "type" not in out and "properties" not in out and "items" not in out and "enum" not in out:
        out["type"] = "string"
    return out


def _gemini_tool_declarations(raw_tools) -> list[dict]:
    decls: list[dict] = []
    for tool in raw_tools or []:
        if not isinstance(tool, dict):
            continue
        if tool.get("type") == "function" and isinstance(tool.get("function"), dict):
            fn = tool["function"]
        elif tool.get("type") == "function" and tool.get("name"):
            fn = tool
        elif tool.get("name") and ("parameters" in tool or "description" in tool):
            fn = tool
        else:
            continue
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        decl: dict = {"name": name}
        desc = str(fn.get("description") or "").strip()
        if desc:
            decl["description"] = desc
        params = fn.get("parameters")
        if isinstance(params, dict) and (params.get("properties") or params.get("type") == "object"):
            sanitized = _sanitize_gemini_schema(params)
            if sanitized.get("properties") or sanitized.get("required"):
                decl["parameters"] = sanitized
        decls.append(decl)
    return decls


def _gemini_request_from_openai(payload: dict) -> dict:
    system_parts: list[dict] = []
    contents: list[dict] = []
    call_id_to_name: dict[str, str] = {}
    for msg in payload.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").lower()
        content = msg.get("content")
        if role in ("system", "developer"):
            text = content if isinstance(content, str) else json.dumps(content or "", ensure_ascii=False)
            if text.strip():
                system_parts.append({"text": text.strip()})
            continue
        if role == "tool":
            call_id = str(msg.get("tool_call_id") or msg.get("call_id") or "").strip()
            fn_name = str(msg.get("name") or call_id_to_name.get(call_id) or "tool").strip() or "tool"
            if isinstance(content, str):
                raw_txt = content
            else:
                raw_txt = json.dumps(content if content is not None else {}, ensure_ascii=False)
            resp_obj: dict
            try:
                parsed_val = json.loads(raw_txt) if raw_txt.strip() else {}
                resp_obj = parsed_val if isinstance(parsed_val, dict) else {"result": parsed_val}
            except (ValueError, TypeError):
                resp_obj = {"result": raw_txt}
            fr_inner: dict = {"name": fn_name, "response": resp_obj}
            if call_id:
                fr_inner["id"] = call_id
            fr_part = {"functionResponse": fr_inner}
            # Gemini requires consecutive tool responses in a single user turn.
            if contents and contents[-1].get("role") == "user" and any(
                "functionResponse" in p for p in (contents[-1].get("parts") or [])
            ):
                contents[-1]["parts"].append(fr_part)
            else:
                contents.append({"role": "user", "parts": [fr_part]})
            continue
        if role == "assistant":
            raw_parts = msg.get("_gemini_raw_parts")
            tool_calls = msg.get("tool_calls") or []
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    continue
                tc_id = str(tc.get("id") or "").strip()
                fn_obj = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                tc_name = str(fn_obj.get("name") or tc.get("name") or "").strip()
                if tc_id and tc_name:
                    call_id_to_name[tc_id] = tc_name
            if isinstance(raw_parts, list) and raw_parts:
                contents.append({"role": "model", "parts": list(raw_parts)})
                continue
            model_parts: list[dict] = []
            if isinstance(content, str) and content:
                model_parts.append({"text": content})
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and isinstance(part.get("text"), str) and part["text"]:
                        model_parts.append({"text": part["text"]})
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    continue
                tc_id = str(tc.get("id") or "").strip()
                fn_obj = tc.get("function") if isinstance(tc.get("function"), dict) else {}
                tc_name = str(fn_obj.get("name") or tc.get("name") or "").strip()
                raw_args = fn_obj.get("arguments")
                if isinstance(raw_args, dict):
                    args_obj = raw_args
                elif isinstance(raw_args, str) and raw_args.strip():
                    try:
                        parsed_args = json.loads(raw_args)
                        args_obj = parsed_args if isinstance(parsed_args, dict) else {"value": parsed_args}
                    except ValueError:
                        args_obj = {}
                else:
                    args_obj = {}
                fc_inner: dict = {"name": tc_name, "args": args_obj}
                if tc_id:
                    fc_inner["id"] = tc_id
                model_parts.append({"functionCall": fc_inner})
            contents.append({"role": "model", "parts": model_parts or [{"text": ""}]})
            continue
        if isinstance(content, list):
            gem_parts: list[dict] = []
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = str(part.get("type") or "").lower()
                if ptype in ("text", "input_text") and isinstance(part.get("text"), str):
                    gem_parts.append({"text": part["text"]})
                elif ptype == "image_url":
                    img_obj = part.get("image_url")
                    raw_url = img_obj.get("url") if isinstance(img_obj, dict) else (img_obj if isinstance(img_obj, str) else "")
                    parsed_img = _parse_data_image_url(raw_url)
                    if parsed_img:
                        mime, b64 = parsed_img
                        gem_parts.append({"inlineData": {"mimeType": mime, "data": b64}})
            contents.append({
                "role": "user",
                "parts": gem_parts or [{"text": ""}],
            })
            continue
        text = content if isinstance(content, str) else json.dumps(content or "", ensure_ascii=False)
        contents.append({
            "role": "user",
            "parts": [{"text": text or ""}],
        })
    if not contents:
        contents.append({"role": "user", "parts": [{"text": "ping"}]})
    gen_cfg: dict = {}
    if payload.get("max_tokens"):
        gen_cfg["maxOutputTokens"] = int(payload["max_tokens"])
    if payload.get("temperature") is not None:
        gen_cfg["temperature"] = float(payload["temperature"])
    if payload.get("top_p") is not None:
        gen_cfg["topP"] = float(payload["top_p"])
    raw_tb = payload.get("_thinking_budget")
    effort = str(payload.get("effort") or payload.get("_effort") or "").strip().lower()
    if isinstance(raw_tb, (int, float)) and int(raw_tb) >= 256 and effort != "none":
        gen_cfg["thinkingConfig"] = {"thinkingBudget": int(raw_tb)}
    elif isinstance(raw_tb, int) and raw_tb == 0:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
    elif effort == "none":
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
    elif effort in ("minimal", "low", "medium", "high", "xhigh", "max"):
        tb_map = {"minimal": 512, "low": 1024, "medium": 4096, "high": 8192, "xhigh": 16384, "max": 24576}
        gen_cfg["thinkingConfig"] = {"thinkingBudget": tb_map[effort]}
    tb_val = int((gen_cfg.get("thinkingConfig") or {}).get("thinkingBudget") or 0)
    if "maxOutputTokens" in gen_cfg and tb_val > 0:
        desired_out = int(payload.get("max_tokens") or 2048)
        gen_cfg["maxOutputTokens"] = min(65536, max(int(gen_cfg["maxOutputTokens"]), tb_val + desired_out))
    req_obj: dict = {"contents": contents}
    if system_parts:
        req_obj["systemInstruction"] = {"parts": system_parts}
    decls = _gemini_tool_declarations(payload.get("tools"))
    if decls:
        req_obj["tools"] = [{"functionDeclarations": decls}]
        raw_tc = payload.get("tool_choice")
        if raw_tc == "none":
            req_obj["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
        elif raw_tc in ("required", "any"):
            req_obj["toolConfig"] = {"functionCallingConfig": {"mode": "ANY"}}
        elif raw_tc == "auto":
            req_obj["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
        elif isinstance(raw_tc, dict):
            fn_name = str(((raw_tc.get("function") or {}).get("name") if isinstance(raw_tc.get("function"), dict) else raw_tc.get("name")) or "").strip()
            if fn_name:
                req_obj["toolConfig"] = {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": [fn_name]}}
    if gen_cfg:
        req_obj["generationConfig"] = gen_cfg
    return req_obj


def _gemini_response_to_openai(resp: dict) -> dict:
    texts: list[str] = []
    tool_calls: list[dict] = []
    raw_parts: list[dict] = []
    cands = resp.get("candidates") or []
    if cands and isinstance(cands[0], dict):
        parts = ((cands[0].get("content") or {}).get("parts") or []) if isinstance(cands[0].get("content"), dict) else []
        raw_parts = [dict(p) for p in parts if isinstance(p, dict)]
        for p in raw_parts:
            if isinstance(p.get("text"), str) and not p.get("thought"):
                texts.append(p["text"])
            fc = p.get("functionCall")
            if isinstance(fc, dict) and fc.get("name"):
                fc_name = str(fc["name"]).strip()
                fc_id = str(fc.get("id") or f"call_gem_{len(tool_calls)}_{secrets.token_hex(4)}")
                fc_args = fc.get("args")
                args_str = fc_args if isinstance(fc_args, str) else json.dumps(fc_args or {}, ensure_ascii=False)
                tool_calls.append({
                    "id": fc_id,
                    "type": "function",
                    "function": {"name": fc_name, "arguments": args_str},
                })
    msg_obj: dict = {"role": "assistant", "content": "\n".join(texts).strip()}
    if tool_calls:
        msg_obj["tool_calls"] = tool_calls
    if raw_parts:
        msg_obj["_gemini_raw_parts"] = raw_parts
    out_obj: dict = {
        "choices": [{
            "message": msg_obj,
            "finish_reason": "tool_calls" if tool_calls else "stop",
        }],
    }
    um = resp.get("usageMetadata")
    if isinstance(um, dict):
        pt = int(um.get("promptTokenCount") or 0)
        ct = int(um.get("candidatesTokenCount") or 0)
        tt = int(um.get("totalTokenCount") or (pt + ct))
        u_norm: dict = {
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "total_tokens": tt,
        }
        cached = int(um.get("cachedContentTokenCount") or 0)
        if cached > 0 or "cachedContentTokenCount" in um:
            u_norm["prompt_tokens_details"] = {"cached_tokens": max(0, cached)}
        out_obj["usage"] = u_norm
    return out_obj


def call_provider_chat(
    provider_cfg: dict,
    payload: dict,
    *,
    timeout: int = 90,
    hard_timeout: bool = False,
) -> dict:
    """Call OpenAI (Chat/Responses), Anthropic Messages, or Gemini native API cleanly with full secret redaction."""
    if not isinstance(provider_cfg, dict):
        raise Problem("未选择有效的 AI 提供方", 400)
    protocol = str(provider_cfg.get("protocol") or "openai").lower()
    if protocol not in VALID_PROTOCOLS:
        protocol = "openai"
    secret = str(provider_cfg.get("_secret") or provider_cfg.get("api_key") or "").strip()
    if not secret and not provider_cfg.get("key_optional"):
        raise Problem(f"请先配置 {provider_cfg.get('label') or provider_cfg.get('id')} API Key", 400)

    root = str(provider_cfg.get("base_url") or "").strip().rstrip("/")
    label = str(provider_cfg.get('label') or provider_cfg.get('id') or "AI 提供方")
    eff = str(payload.get("_effort") or provider_cfg.get("effort") or "").strip().lower()
    spd = str(payload.get("_speed") or provider_cfg.get("speed") or "").strip().lower()
    eff_timeout = provider_cfg.get("timeout_sec")
    if hard_timeout:
        req_timeout = max(3, min(900, int(timeout)))
    else:
        req_timeout = max(10, min(900, int(eff_timeout))) if isinstance(eff_timeout, (int, float)) and int(eff_timeout) >= 10 else timeout
    custom_key_hdr = str(provider_cfg.get("api_key_header") or "").strip()
    extra_hdrs = _normalize_extra_headers(provider_cfg.get("extra_headers"), strict=False)
    extra_body = _normalize_extra_body(provider_cfg.get("extra_body"), strict=False)

    enriched_payload = dict(payload)
    if enriched_payload.get("_thinking_budget") is None and isinstance(provider_cfg.get("thinking_budget"), int):
        enriched_payload["_thinking_budget"] = int(provider_cfg["thinking_budget"])
    if enriched_payload.get("temperature") is None and provider_cfg.get("temperature") is not None:
        enriched_payload["temperature"] = float(provider_cfg["temperature"])
    if enriched_payload.get("top_p") is None and provider_cfg.get("top_p") is not None:
        enriched_payload["top_p"] = float(provider_cfg["top_p"])
    if not enriched_payload.get("max_tokens") and isinstance(provider_cfg.get("max_tokens"), int):
        enriched_payload["max_tokens"] = int(provider_cfg["max_tokens"])
    _mdl_low = str(enriched_payload.get("model") or provider_cfg.get("model") or "").strip().lower()
    if isinstance(enriched_payload.get("max_tokens"), int) and (
        "deepseek" in root.lower() or "deepseek" in _mdl_low
    ) and "reasoner" not in _mdl_low:
        enriched_payload["max_tokens"] = min(int(enriched_payload["max_tokens"]), 8192)

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if protocol == "anthropic":
        endpoint = root if root.endswith("/messages") else f"{root}/messages"
        ant_input = {**enriched_payload, **({"_effort": eff} if eff and not enriched_payload.get("_effort") else {})}
        req_payload = _anthropic_request_from_openai(ant_input)
        headers["anthropic-version"] = "2023-06-01"
        if secret:
            hdr_name = custom_key_hdr or "x-api-key"
            headers[hdr_name] = f"Bearer {secret}" if hdr_name.lower() == "authorization" else secret
    elif protocol == "openai_responses":
        endpoint = root if root.endswith("/responses") else f"{root}/responses"
        resp_input = {**enriched_payload, **({"_effort": eff} if eff and not enriched_payload.get("_effort") else {})}
        req_payload = _openai_responses_request_from_openai(resp_input)
        if secret:
            hdr_name = custom_key_hdr or "Authorization"
            headers[hdr_name] = f"Bearer {secret}" if hdr_name.lower() == "authorization" else secret
    elif protocol == "gemini":
        model_id = str(enriched_payload.get("model") or provider_cfg.get("model") or "gemini-2.5-flash").strip()
        if ":generateContent" in root:
            endpoint = root
        else:
            endpoint = f"{root}/models/{urllib.parse.quote(model_id, safe='._-:@')}:generateContent"
        gem_input = {**enriched_payload, **({"_effort": eff} if eff and not enriched_payload.get("_effort") else {})}
        req_payload = _gemini_request_from_openai(gem_input)
        if secret:
            hdr_name = custom_key_hdr or "x-goog-api-key"
            headers[hdr_name] = f"Bearer {secret}" if hdr_name.lower() == "authorization" else secret
    else:
        endpoint = root if root.endswith("/chat/completions") else f"{root}/chat/completions"
        req_payload = {k: v for k, v in enriched_payload.items() if k not in ("_effort", "_speed", "_context_window", "_thinking_budget")}
        if eff and eff != "none":
            if eff == "minimal":
                req_payload["reasoning_effort"] = "low"
            elif eff in ("xhigh", "max"):
                req_payload["reasoning_effort"] = "high"
            else:
                req_payload["reasoning_effort"] = eff
        if spd == "fast" and str(provider_cfg.get("id") or "") in ("openai", "custom"):
            req_payload["service_tier"] = "priority"
        req_payload.setdefault("stream", False)
        if secret:
            hdr_name = custom_key_hdr or "Authorization"
            headers[hdr_name] = f"Bearer {secret}" if hdr_name.lower() == "authorization" else secret

    for hk, hv in extra_hdrs.items():
        headers[hk] = hv
    for bk, bv in extra_body.items():
        if bk not in ("model", "messages", "input", "contents"):
            req_payload[bk] = bv

    def _post_once(body_obj: dict) -> bytes:
        body_bytes = json.dumps(body_obj, ensure_ascii=False).encode("utf-8")
        # Optional per-call host deadline is never forwarded in the wire body.
        # In particular, an HTTP 400 parameter fallback cannot reset this budget.
        deadline = provider_cfg.get("_request_deadline")
        remaining = req_timeout if deadline is None else min(req_timeout, deadline - time.monotonic())
        if remaining <= 0:
            raise TimeoutError("模型请求已超时")
        if urllib.request.urlopen is _ORIG_URLOPEN:
            return _keepalive_post(endpoint, body_bytes, headers, remaining)
        req = urllib.request.Request(
            endpoint,
            data=body_bytes,
            method="POST",
            headers=headers,
        )
        with urllib.request.urlopen(req, timeout=remaining) as resp:
            return resp.read()

    try:
        raw = _post_once(req_payload)
    except urllib.error.HTTPError as exc:
        if protocol == "anthropic":
            optional_keys = ("thinking", "temperature", "top_p")
        elif protocol == "openai_responses":
            optional_keys = ("reasoning", "temperature", "top_p")
        elif protocol == "gemini":
            optional_keys = ()
        else:
            optional_keys = ("reasoning_effort", "service_tier", "response_format", "temperature", "top_p")
        if protocol == "gemini" and exc.code == 400 and isinstance(req_payload.get("generationConfig"), dict) and "thinkingConfig" in req_payload["generationConfig"]:
            tc_cur = req_payload["generationConfig"].get("thinkingConfig")
            # Models like gemini-2.5-pro reject thinkingBudget=0 (min 128); try 128 before dropping thinkingConfig
            if isinstance(tc_cur, dict) and tc_cur.get("thinkingBudget") == 0:
                min_tb_payload = {
                    **req_payload,
                    "generationConfig": {**req_payload["generationConfig"], "thinkingConfig": {"thinkingBudget": 128}},
                }
                try:
                    raw = _post_once(min_tb_payload)
                    exc = None
                except urllib.error.HTTPError as exc_min:
                    exc = exc_min
                except (urllib.error.URLError, TimeoutError, OSError) as exc_min:
                    raise Problem(f"{label} 网络请求失败：{type(exc_min).__name__}", 502) from None
            if exc is not None and exc.code == 400:
                gen_fb = {k: v for k, v in req_payload["generationConfig"].items() if k != "thinkingConfig"}
                fallback_payload = {**req_payload}
                if gen_fb:
                    fallback_payload["generationConfig"] = gen_fb
                else:
                    fallback_payload.pop("generationConfig", None)
                try:
                    raw = _post_once(fallback_payload)
                except urllib.error.HTTPError as exc2:
                    exc = exc2
                except (urllib.error.URLError, TimeoutError, OSError) as exc2:
                    raise Problem(f"{label} 网络请求失败：{type(exc2).__name__}", 502) from None
                else:
                    exc = None
        elif protocol == "openai" and exc.code == 400 and req_payload.get("reasoning_effort") == "minimal":
            low_chat_payload = {**req_payload, "reasoning_effort": "low"}
            try:
                raw = _post_once(low_chat_payload)
                exc = None
            except urllib.error.HTTPError as exc_low:
                exc = exc_low
            except (urllib.error.URLError, TimeoutError, OSError) as exc_low:
                raise Problem(f"{label} 网络请求失败：{type(exc_low).__name__}", 502) from None
            if exc is not None and exc.code == 400:
                fallback_payload = {k: v for k, v in req_payload.items() if k not in optional_keys}
                try:
                    raw = _post_once(fallback_payload)
                    exc = None
                except urllib.error.HTTPError as exc2:
                    exc = exc2
                except (urllib.error.URLError, TimeoutError, OSError) as exc2:
                    raise Problem(f"{label} 网络请求失败：{type(exc2).__name__}", 502) from None
        elif protocol == "openai_responses" and exc.code == 400 and isinstance(req_payload.get("reasoning"), dict) and req_payload["reasoning"].get("effort") == "minimal":
            # Models like o3/o4-mini reject reasoning.effort="minimal"; step up to "low" before stripping reasoning
            low_resp_payload = {**req_payload, "reasoning": {"effort": "low"}}
            try:
                raw = _post_once(low_resp_payload)
                exc = None
            except urllib.error.HTTPError as exc_low:
                exc = exc_low
            except (urllib.error.URLError, TimeoutError, OSError) as exc_low:
                raise Problem(f"{label} 网络请求失败：{type(exc_low).__name__}", 502) from None
            if exc is not None and exc.code == 400:
                fallback_payload = {k: v for k, v in req_payload.items() if k not in optional_keys}
                try:
                    raw = _post_once(fallback_payload)
                except urllib.error.HTTPError as exc2:
                    exc = exc2
                except (urllib.error.URLError, TimeoutError, OSError) as exc2:
                    raise Problem(f"{label} 网络请求失败：{type(exc2).__name__}", 502) from None
                else:
                    exc = None
        elif exc.code == 400 and any(k in req_payload for k in optional_keys):
            fallback_payload = {k: v for k, v in req_payload.items() if k not in optional_keys}
            try:
                raw = _post_once(fallback_payload)
            except urllib.error.HTTPError as exc2:
                exc = exc2
            except (urllib.error.URLError, TimeoutError, OSError) as exc2:
                raise Problem(f"{label} 网络请求失败：{type(exc2).__name__}", 502) from None
            else:
                exc = None
        if exc is not None:
            detail = ""
            try:
                err_body = exc.read(1024).decode("utf-8", "replace")
                parsed_err = json.loads(err_body)
                detail = str((parsed_err.get("error") or {}).get("message") or err_body[:160])
            except Exception:
                detail = f"HTTP {exc.code}"
            if secret:
                detail = detail.replace(secret, "[REDACTED]")
            raise Problem(f"{label} 接口返回错误 ({exc.code})：{detail[:180]}", 502) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise Problem(f"{label} 网络请求失败：{type(exc).__name__}", 502) from None

    try:
        parsed = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise Problem(f"{label} 返回了无法解析的 JSON", 502) from None

    if protocol == "anthropic":
        if not isinstance(parsed, dict) or not parsed.get("content"):
            raise Problem(f"{label} 返回缺少有效内容", 502)
        out_resp = _anthropic_response_to_openai(parsed)
    elif protocol == "openai_responses":
        if not isinstance(parsed, dict) or (not parsed.get("output_text") and not parsed.get("output")):
            raise Problem(f"{label} 返回缺少有效内容", 502)
        out_resp = _openai_responses_to_openai(parsed)
    elif protocol == "gemini":
        if not isinstance(parsed, dict) or not parsed.get("candidates"):
            raise Problem(f"{label} 返回缺少有效内容", 502)
        out_resp = _gemini_response_to_openai(parsed)
    else:
        if not isinstance(parsed, dict) or not parsed.get("choices"):
            raise Problem(f"{label} 返回缺少有效回复内容", 502)
        out_resp = parsed
    return _normalize_chat_completion_inline_tools(out_resp, enriched_payload.get("tools"))


def _normalize_chat_completion_inline_tools(resp_obj: dict, req_tools: Any) -> dict:
    """Promote inline DSML / XML tool-call markup into OpenAI `tool_calls` across all protocols."""
    if not isinstance(resp_obj, dict):
        return resp_obj
    choices = resp_obj.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return resp_obj
    msg = choices[0].get("message")
    if not isinstance(msg, dict) or not isinstance(msg.get("content"), str) or "<" not in msg["content"]:
        return resp_obj

    from . import brain_harness

    if msg.get("tool_calls"):
        if brain_harness.has_inline_tool_markup(msg["content"]):
            msg["content"] = brain_harness.strip_inline_tool_markup(msg["content"])
        return resp_obj
    if not brain_harness.has_inline_tool_markup(msg["content"]):
        return resp_obj

    allowed_names: set[str] = set()
    param_schemas: dict[str, dict] = {}
    for t in (req_tools or ()):
        if not isinstance(t, dict):
            continue
        fn = t.get("function") if isinstance(t.get("function"), dict) else t
        tname = str(fn.get("name") or "").strip()
        if tname:
            allowed_names.add(tname)
            if isinstance(fn.get("parameters"), dict):
                param_schemas[tname] = fn["parameters"]

    if allowed_names:
        calls, cleaned, saw = brain_harness.parse_inline_tool_calls(
            msg["content"], allowed_names=allowed_names, param_schemas=param_schemas
        )
        if calls:
            msg["tool_calls"] = [
                {
                    "id": f"call_dsml_{i}_{secrets.token_hex(4)}",
                    "type": "function",
                    "function": {
                        "name": c["name"],
                        "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                    },
                }
                for i, c in enumerate(calls)
            ]
            msg["content"] = cleaned
            msg.pop("_anthropic_raw_blocks", None)
            msg.pop("_gemini_raw_parts", None)
            choices[0]["finish_reason"] = "tool_calls"
        elif saw:
            msg["content"] = cleaned
            msg["_saw_inline_tool_markup"] = True
            msg.pop("_anthropic_raw_blocks", None)
            msg.pop("_gemini_raw_parts", None)
    else:
        msg["content"] = brain_harness.strip_inline_tool_markup(msg["content"])
        msg.pop("_anthropic_raw_blocks", None)
        msg.pop("_gemini_raw_parts", None)
    return resp_obj


def test_provider(store, provider_id: str = "", *, chat_fn=None) -> dict:
    with store.tx() as db:
        cfg_all = list_providers(db, store.root)
        target_id = (provider_id or cfg_all.get("active") or cfg_all.get("selected") or "").strip().lower()
        ent = resolve_active_provider(db, store.root, target_id)
    if not ent:
        raise Problem("请先填写有效的 API Key 或本地接口地址并保存", 400)

    caller = chat_fn or call_provider_chat
    t0 = time.monotonic()
    try:
        caller(ent, {"model": ent["model"], "messages": [{"role": "user", "content": "ping"}], "max_tokens": 8, "stream": False})
    except Problem as exc:
        with store.tx() as db:
            cfg = _load_config(db)
            cur = dict(cfg["providers"].get(ent["id"]) or {})
            cur["last_error"] = str(exc)[:180]
            cfg["providers"][ent["id"]] = cur
            _save_config(db, cfg)
        raise

    ms = int((time.monotonic() - t0) * 1000)
    stamp = now()
    with store.tx() as db:
        cfg = _load_config(db)
        cur = dict(cfg["providers"].get(ent["id"]) or {})
        cur["verified_at"] = stamp
        cur["last_error"] = ""
        cfg["providers"][ent["id"]] = cur
        if not is_local_provider(ent) and ent.get("worker_enabled"):
            cfg["active"] = ent["id"]
        _save_config(db, cfg)
        if ent["id"] == "deepseek":
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("agent_verified:deepseek-api", str(stamp)))
        else:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"agent_verified:provider:{ent['id']}", str(stamp)))
        prov_state = list_providers(db, store.root)
    return {"ok": True, "provider": ent["id"], "model": ent["model"], "ms": ms, "providers": prov_state}


def get_onboarding_state(
    db,
    store_root: Path | str | None = None,
    *,
    local_desktop: bool = False,
    prov_state: dict | None = None,
) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (ONBOARDING_KEY,)).fetchone()
    stored = {}
    if row and row["value"]:
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict):
                stored = parsed
        except (ValueError, TypeError):
            stored = {}

    completed = bool(stored.get("completed"))
    dismissed = bool(stored.get("dismissed"))
    step = int(stored.get("step") or 1)
    step = max(1, min(2, step))

    cand_n = db.execute("SELECT count(*) FROM candidates").fetchone()[0]
    task_n = db.execute("SELECT count(*) FROM tasks").fetchone()[0]
    src_n = db.execute("SELECT count(*) FROM sources").fetchone()[0]
    kb_n = db.execute("SELECT count(*) FROM knowledge_sources").fetchone()[0]
    custom_lines_n = db.execute("SELECT count(*) FROM lines WHERE id != 'personal'").fetchone()[0]

    prov = prov_state if isinstance(prov_state, dict) else list_providers(db, store_root)
    enabled_cli = prov.get("enabled_cli_agents") or []
    enabled_models = prov.get("enabled_model_agents") or []
    any_ai = bool(enabled_cli or enabled_models or prov.get("enabled_custom_agents"))
    requires_agent_setup = not any_ai
    is_fresh = (cand_n == 0 and task_n == 0 and src_n == 0 and custom_lines_n == 0)
    auto_open = bool(
        local_desktop
        and not dismissed
        and (is_fresh or requires_agent_setup)
        and not (completed and not requires_agent_setup)
    )

    checklist = [
        {"id": "ai", "label": "启用至少 1 个本机 Agent 或独立模型", "done": any_ai, "optional": False},
        {"id": "channels", "label": "按需连接消息渠道与手机", "done": bool(src_n > 0 or kb_n > 0), "optional": True},
    ]
    raw_auto_clis = stored.get("auto_enabled_clis")
    auto_enabled_clis = [str(x).strip().lower() for x in raw_auto_clis if str(x).strip()] if isinstance(raw_auto_clis, list) else []
    return {
        "completed": completed,
        "dismissed": dismissed,
        "step": step,
        "completed_at": int(stored.get("completed_at") or 0),
        "is_fresh": is_fresh,
        "requires_agent_setup": requires_agent_setup,
        "auto_open": auto_open,
        "cli_bootstrapped": bool(stored.get("cli_bootstrapped")),
        "auto_enabled_clis": auto_enabled_clis,
        "inline_ready_dismissed": bool(stored.get("inline_ready_dismissed")),
        "checklist": checklist,
    }


def update_onboarding_state(db, store_root: Path | str | None, data: dict, *, local_desktop: bool = False) -> dict:
    if not isinstance(data, dict):
        raise Problem("参数格式无效")
    row = db.execute("SELECT value FROM meta WHERE key=?", (ONBOARDING_KEY,)).fetchone()
    cur = {}
    if row and row["value"]:
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict):
                cur = parsed
        except (ValueError, TypeError):
            cur = {}

    if "step" in data:
        try:
            cur["step"] = max(1, min(2, int(data["step"])))
        except (TypeError, ValueError):
            pass
    if "dismissed" in data:
        cur["dismissed"] = bool(data["dismissed"])
    if "inline_ready_dismissed" in data:
        cur["inline_ready_dismissed"] = bool(data["inline_ready_dismissed"])
    if "completed" in data:
        cur["completed"] = bool(data["completed"])
        if cur["completed"]:
            cur["completed_at"] = now()
            cur["dismissed"] = False

    if data.get("auto_bootstrap") and not cur.get("cli_bootstrapped") and not cur.get("completed"):
        cur["cli_bootstrapped"] = True
        cfg_before = _load_config(db)
        explicit_map = (cfg_before.get("cli_overrides") or {}).get("enabled_agents")
        explicit_disabled = {
            str(k).strip().lower()
            for k, v in (explicit_map.items() if isinstance(explicit_map, dict) else ())
            if v is False
        }
        prov_now = list_providers(db, store_root)
        auto_enabled: list[str] = []
        if not prov_now.get("any_ai_ready"):
            from . import custom_agents

            builtin_ids = [c["id"] for c in prov_now["cli_agents"] if c["installed"] and c["id"] not in explicit_disabled]
            existing_ids = {c["id"] for c in prov_now["custom_agents"]}
            discovered = [p for p in custom_agents.discover_cli_presets() if p["installed"] and p["id"] not in existing_ids]
            if builtin_ids or discovered:
                batch = {"enabled_agents": dict.fromkeys(builtin_ids, True)}
                if discovered:
                    batch["detected_presets"] = [p["slug"] for p in discovered]
                save_cli_settings(db, store_root, batch, discovered_presets=discovered)
                auto_enabled.extend(builtin_ids)
                auto_enabled.extend(p["id"] for p in discovered)
            if not auto_enabled and (data.get("probe_local_models") or isinstance(data.get("probed_local_models"), list)):
                if isinstance(data.get("probed_local_models"), list):
                    runtimes = data["probed_local_models"]
                else:
                    from . import custom_agents

                    runtimes = custom_agents.scan_local_model_runtimes_unlocked()
                for lm in runtimes:
                    if not isinstance(lm, dict) or not lm.get("running") or lm.get("auth_required"):
                        continue
                    models_list = [str(m).strip() for m in (lm.get("models") or []) if str(m).strip()]
                    base_url = str(lm.get("base_url") or "").strip().rstrip("/")
                    if not models_list or not base_url:
                        continue
                    preset = str(lm.get("preset") or "local").strip().lower()
                    label = str(lm.get("label") or preset).strip()
                    try:
                        saved_prov = save_provider(
                            db,
                            store_root,
                            {
                                "create_custom": True,
                                "slug": preset,
                                "label": label,
                                "protocol": "openai",
                                "base_url": base_url,
                                "model": models_list[0],
                                "pinned_models": models_list[1:8],
                                "key_optional": True,
                                "enabled": True,
                                "worker_enabled": True,
                                "set_active": True,
                            },
                        )
                        created_id = str(saved_prov.get("active") or f"conn_{preset}").strip()
                        auto_enabled.append(f"model:{created_id}")
                        break
                    except Problem:
                        continue
        if auto_enabled:
            cur["auto_enabled_clis"] = auto_enabled

    sample_id = ""
    if data.get("create_sample_candidate"):
        target_line = str(data.get("line") or "personal").strip() or "personal"
        hit = db.execute("SELECT id FROM lines WHERE id=?", (target_line,)).fetchone()
        if not hit:
            target_line = "personal"
        ext_key = f"onboarding-sample-{now()}-{secrets.token_hex(4)}"
        sample_id = create_candidate(
            db,
            {
                "line": target_line,
                "title": "体验工作台：整理我的今日 3 项工作重点",
                "body": "这是一个新用户引导生成的待确认示例事项。\n你可以点击下方「确认并派工 →」让像素办公室员工接手，或直接忽略/修改。",
                "criteria": "输出结构化今日工作重点清单与优先级建议，简明直观。",
                "flow": "brief",
                "agent": "auto",
                "reviewer": "auto",
            },
            source="引导体验",
            external=ext_key,
        )

    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (ONBOARDING_KEY, json.dumps(cur, ensure_ascii=False)),
    )
    state = get_onboarding_state(db, store_root, local_desktop=local_desktop)
    if sample_id:
        state["sample_candidate_id"] = sample_id
    return state
