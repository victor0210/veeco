"""Process-isolated real Veeco sandbox environment factory.

Each branch runs in its own OS process with an independent temporary directory,
SQLite Store, skills directory, browser-pool directory, instrumented CLI stubs
(or blank CLI overrides), a local OpenAI-compatible mock model server, and a
random-port ThreadingHTTPServer. It never reads or mutates `.runtime/` and
never touches external APIs.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from workbench import providers as providers_mod
from workbench.agents import work_once
from workbench.server import handler
from workbench.store import Store, digest, now

_SMART_CLI_STUB = """#!{python_exe}
import json, os, re, sys, time
from pathlib import Path

ENGINE = {engine!r}
LOG_PATH = Path({log_path!r})
argv = sys.argv[1:]

if any(a in ("--version", "-V", "version") for a in argv):
    print(f"{{ENGINE}} 0.99.0-review-stub")
    sys.exit(0)

out_file = ""
model = ""
effort = ""
speed = ""
prompt = ""

i = 0
while i < len(argv):
    a = argv[i]
    if a in ("-o", "--output") and i + 1 < len(argv):
        out_file = argv[i + 1]
        i += 2
        continue
    if a in ("-m", "--model") and i + 1 < len(argv):
        model = argv[i + 1]
        i += 2
        continue
    if a == "--effort" and i + 1 < len(argv):
        effort = argv[i + 1]
        i += 2
        continue
    if a == "-p" and i + 1 < len(argv):
        prompt = argv[i + 1]
        i += 2
        continue
    if a == "-c" and i + 1 < len(argv):
        val = argv[i + 1]
        m_eff = re.search(r'model_reasoning_effort\\s*=\\s*"?([a-zA-Z0-9_-]+)"?', val)
        if m_eff:
            effort = m_eff.group(1)
        m_spd = re.search(r'service_tier\\s*=\\s*"?([a-zA-Z0-9_-]+)"?', val)
        if m_spd:
            speed = m_spd.group(1)
        i += 2
        continue
    i += 1

if not prompt and not sys.stdin.isatty():
    try:
        prompt = sys.stdin.read()
    except Exception:
        prompt = ""

is_review = (
    ('"pass"' in prompt and '"need_input"' in prompt)
    or ("只输出严格 JSON" in prompt and "pass" in prompt)
    or ("必须只返回 JSON" in prompt and "pass" in prompt)
)
is_plan = (
    not is_review
    and (
        "制定方案" in prompt
        or "当前阶段：制定方案" in prompt
        or ('"steps"' in prompt and '"criteria"' in prompt and '"questions"' in prompt)
    )
)

record = {{
    "ts": time.time(),
    "engine": ENGINE,
    "model": model,
    "effort": effort,
    "speed": speed,
    "kind": "review" if is_review else ("plan" if is_plan else "exec"),
    "argv": argv,
    "prompt_head": " ".join(prompt.split())[:260],
}}
try:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open("a", encoding="utf-8") as fp:
        fp.write(json.dumps(record, ensure_ascii=False) + "\\n")
except Exception:
    pass

if is_review:
    resp = json.dumps(
        {{
            "pass": True,
            "output": f"[{{ENGINE}} 独立验收通过] 已核验关键交付内容、边界条件与验收标准，准予交付。",
            "need_input": False,
        }},
        ensure_ascii=False,
    )
elif is_plan:
    resp = json.dumps(
        {{
            "summary": f"由 {{ENGINE}} 拆解为 3 步可执行方案：先梳理边界与幂等键，再落地实现与对账补偿，最后补齐回归验证。",
            "steps": [
                {{"title": "核对现有入口与幂等键约束", "detail": "确认重复回调时的去重主键与状态机边界"}},
                {{"title": "实现幂等保护与异常重试补偿", "detail": "落地事务写入、死信补偿与超时告警"}},
                {{"title": "补充并发回归测试并验证交付", "detail": "覆盖并发回调、超时重放与对账核对"}},
            ],
            "criteria": [
                "并发重复回调仅生成 1 条有效入账记录",
                "超时失败自动进入补偿队列并可追踪对账状态",
            ],
            "questions": [
                {{
                    "id": "q1",
                    "question": "对账补偿任务优先采用哪种触发频率？",
                    "options": [
                        {{"label": "每 5 分钟增量对账（推荐）", "recommended": True}},
                        {{"label": "每小时批量对账", "recommended": False}},
                    ],
                }}
            ],
        }},
        ensure_ascii=False,
    )
else:
    tags = [f"engine={{ENGINE}}"]
    if model:
        tags.append(f"model={{model}}")
    if effort:
        tags.append(f"effort={{effort}}")
    if speed:
        tags.append(f"speed={{speed}}")
    tag_str = " · ".join(tags)
    resp = (
        f"已完成当前阶段处理（{{tag_str}}）。\\n\\n"
        f"- 核心交付：按任务要求完成分析、落地与边界校验。\\n"
        f"- 核验结论：关键路径与异常处理均已覆盖，可直接推进下一环节或交付。"
    )

if out_file:
    Path(out_file).write_text(resp, encoding="utf-8")
print(resp)
print("tokens used\\n1280", file=sys.stderr)
"""


def _write_fake_cli_stubs(
    bin_dir: Path,
    log_path: Path | None = None,
    names: tuple[str, ...] = ("codex", "claude", "agy", "gemini"),
) -> dict[str, str]:
    bin_dir.mkdir(parents=True, exist_ok=True)
    inv_log = log_path or (bin_dir.parent / "cli_invocations.jsonl")
    paths: dict[str, str] = {}
    for name in names:
        p = bin_dir / name
        p.write_text(
            _SMART_CLI_STUB.format(
                python_exe=sys.executable,
                engine=name,
                log_path=str(inv_log),
            ),
            encoding="utf-8",
        )
        p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        paths[name] = str(p)
    return paths


class MockOpenAIServer:
    """Deterministic local OpenAI-compatible HTTP server for standalone models & AI planners."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self._server: ThreadingHTTPServer | None = None
        self.base_url: str = ""

    def start(self) -> str:
        log_path = self.log_path

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, obj: dict[str, Any]) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                if self.path.rstrip("/").endswith("/models"):
                    self._send_json(
                        200,
                        {
                            "object": "list",
                            "data": [
                                {"id": "mock-sonnet-4", "object": "model"},
                                {"id": "mock-gpt-5", "object": "model"},
                                {"id": "deepseek-chat", "object": "model"},
                            ],
                        },
                    )
                    return
                self._send_json(200, {"ok": True})

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    payload = json.loads(body.decode("utf-8", "replace"))
                except ValueError:
                    payload = {}
                model = str(payload.get("model") or "mock-model")
                effort = str(payload.get("reasoning_effort") or payload.get("_effort") or "")
                msgs = payload.get("messages") or []
                prompt_text = "\n".join(
                    str(m.get("content") or "") if isinstance(m, dict) else str(m)
                    for m in msgs
                )

                is_review = (
                    ('"pass"' in prompt_text and '"need_input"' in prompt_text)
                    or ("只输出严格 JSON" in prompt_text and "pass" in prompt_text)
                    or ("必须只返回 JSON" in prompt_text and "pass" in prompt_text)
                )
                is_goal_propose = (
                    "milestones" in prompt_text
                    and "boundaries" in prompt_text
                    and ("立项" in prompt_text or "目标" in prompt_text)
                )
                is_todolist = (
                    '"items"' in prompt_text
                    and ("todolist" in prompt_text.lower() or "拆解" in prompt_text or "进度" in prompt_text)
                    and not is_goal_propose
                )
                is_plan = (
                    not is_review
                    and not is_goal_propose
                    and (
                        "制定方案" in prompt_text
                        or ('"steps"' in prompt_text and '"criteria"' in prompt_text)
                    )
                )

                kind = (
                    "review"
                    if is_review
                    else (
                        "goal_propose"
                        if is_goal_propose
                        else ("todolist" if is_todolist else ("plan" if is_plan else "chat"))
                    )
                )
                rec = {
                    "ts": time.time(),
                    "path": self.path,
                    "model": model,
                    "effort": effort,
                    "max_tokens": payload.get("max_tokens"),
                    "kind": kind,
                    "prompt_head": " ".join(prompt_text.split())[:260],
                }
                try:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    with log_path.open("a", encoding="utf-8") as fp:
                        fp.write(json.dumps(rec, ensure_ascii=False) + "\n")
                except Exception:
                    pass

                tools_req = payload.get("tools") or []
                last_msg = msgs[-1] if msgs and isinstance(msgs[-1], dict) else {}
                last_role = str(last_msg.get("role") or "")
                last_text = str(last_msg.get("content") or "")
                if tools_req and last_role == "tool":
                    self._send_json(
                        200,
                        {
                            "id": f"chatcmpl-mock-{int(time.time() * 1000)}",
                            "object": "chat.completion",
                            "created": int(time.time()),
                            "model": model,
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": "已起草待确认候选决策卡，请核对后由本人点击下方决策卡的确认按钮派工。",
                                    },
                                    "finish_reason": "stop",
                                }
                            ],
                            "usage": {"prompt_tokens": 280, "completion_tokens": 60, "total_tokens": 340},
                        },
                    )
                    return
                if tools_req and last_role == "user" and ("归档候选" in last_text or "建成归档" in last_text):
                    self._send_json(
                        200,
                        {
                            "id": f"chatcmpl-mock-{int(time.time() * 1000)}",
                            "object": "chat.completion",
                            "created": int(time.time()),
                            "model": model,
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": "",
                                        "tool_calls": [
                                            {
                                                "id": f"call_draft_{int(time.time() * 1000)}",
                                                "type": "function",
                                                "function": {
                                                    "name": "draft_candidate",
                                                    "arguments": json.dumps(
                                                        {
                                                            "title": "客服反馈归档：导出超时核对日志",
                                                            "body": last_text,
                                                            "flow": "archive",
                                                        },
                                                        ensure_ascii=False,
                                                    ),
                                                },
                                            }
                                        ],
                                    },
                                    "finish_reason": "tool_calls",
                                }
                            ],
                            "usage": {"prompt_tokens": 260, "completion_tokens": 80, "total_tokens": 340},
                        },
                    )
                    return
                if tools_req and last_role == "user" and ("确认派工" in last_text or "直接确认" in last_text):
                    self._send_json(
                        200,
                        {
                            "id": f"chatcmpl-mock-{int(time.time() * 1000)}",
                            "object": "chat.completion",
                            "created": int(time.time()),
                            "model": model,
                            "choices": [
                                {
                                    "index": 0,
                                    "message": {
                                        "role": "assistant",
                                        "content": "为确保人工确认红线，口头同意不会直接派工，请由本人点击下方决策卡的确认按钮。",
                                    },
                                    "finish_reason": "stop",
                                }
                            ],
                            "usage": {"prompt_tokens": 240, "completion_tokens": 50, "total_tokens": 290},
                        },
                    )
                    return

                if is_review:
                    content = json.dumps(
                        {
                            "pass": True,
                            "output": f"[独立模型 {model} 验收通过] 交付物完整且满足全部验收条件。",
                            "need_input": False,
                        },
                        ensure_ascii=False,
                    )
                elif is_goal_propose:
                    content = json.dumps(
                        {
                            "title": "支付回调幂等与自动对账监控上线",
                            "summary": "拆分为 2 个可独立验收的里程碑，先完成幂等与补偿落地，再完成端到端监控验收。",
                            "autonomy": "auto",
                            "criteria": [
                                "重复回调 100% 幂等拦截且不产生重复入账",
                                "自动对账任务可检测并告警差异账单",
                            ],
                            "boundaries": [
                                "不直接修改线上生产库数据",
                                "遇到外部支付密钥变更时暂停由人工确认",
                            ],
                            "questions": [
                                {
                                    "id": "gq1",
                                    "question": "首个里程碑交付后是否自动推进下一里程碑？",
                                    "options": [
                                        {"label": "自动推进至全部完成再统一终验（推荐）", "recommended": True},
                                        {"label": "每个里程碑完成后暂停确认", "recommended": False},
                                    ],
                                }
                            ],
                            "milestones": [
                                {
                                    "title": "里程碑 1：幂等键与补偿队列实现",
                                    "body": "梳理回调入口并落地幂等写入与异常重试补偿。",
                                    "criteria": "提供并发重复回调验证结果",
                                    "flow": "brief",
                                },
                                {
                                    "title": "里程碑 2：自动对账监控与回归验证",
                                    "body": "补齐定时对账巡检规则与端到端回归测试。",
                                    "criteria": "差异账单可被准确捕获并输出摘要报告",
                                    "flow": "brief",
                                },
                            ],
                        },
                        ensure_ascii=False,
                    )
                elif is_todolist:
                    content = json.dumps(
                        {
                            "summary": "自动拆解任务执行清单并持续跟踪阶段状态",
                            "items": [
                                {"id": "t1", "title": "拆解需求与核对边界约束", "status": "done", "stage": 0},
                                {"id": "t2", "title": "执行核心实现并输出交付产物", "status": "in_progress", "stage": 1},
                                {"id": "t3", "title": "独立验收与边界复核", "status": "pending", "stage": 2},
                            ],
                        },
                        ensure_ascii=False,
                    )
                elif is_plan:
                    content = json.dumps(
                        {
                            "summary": f"由独立模型 {model} 制定 3 步执行计划。",
                            "steps": [
                                {"title": "确认接口与数据边界", "detail": "定位幂等主键与重试边界"},
                                {"title": "实现核心逻辑与补偿", "detail": "完成幂等落库与补偿机制"},
                                {"title": "回归验证与文档归档", "detail": "补齐单测并核验结果"},
                            ],
                            "criteria": [
                                "重复回调幂等无重复入账",
                                "回归测试全部通过",
                            ],
                            "questions": [],
                        },
                        ensure_ascii=False,
                    )
                else:
                    eff_tag = f" · effort={effort}" if effort else ""
                    content = (
                        f"已由独立模型 `{model}` 完成执行{eff_tag}。\n\n"
                        f"- 结论：已完成核心任务分析与交付输出，可直接核验使用。"
                    )

                self._send_json(
                    200,
                    {
                        "id": f"chatcmpl-mock-{int(time.time() * 1000)}",
                        "object": "chat.completion",
                        "created": int(time.time()),
                        "model": model,
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 320, "completion_tokens": 140, "total_tokens": 460},
                    },
                )

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self._server.server_port}/v1"
        return self.base_url

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None


def _seed_synthetic_skills(skills_home: Path, count: int = 6) -> None:
    """Create multi-source synthetic skills matching Veeco's skill scanner."""
    specs = [
        (skills_home / ".agents" / "skills" / "demo-audit", "Demo Audit", "Review diffs and verify edge cases before delivery"),
        (skills_home / ".codex" / "skills" / "codex-helper", "Codex Helper", "Fast codebase exploration and verification checklist"),
        (
            skills_home / ".gemini" / "config" / "plugins" / "chrome-devtools-plugin" / "skills" / "a11y-debugging",
            "a11y-debugging",
            "Accessibility audit and semantic verification checklist",
        ),
    ]
    for path, name, desc in specs:
        path.mkdir(parents=True, exist_ok=True)
        (path / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n", encoding="utf-8")

    # Symlink mirror under .claude/skills to test deduplication
    claude_dir = skills_home / ".claude" / "skills"
    claude_dir.mkdir(parents=True, exist_ok=True)
    link_target = claude_dir / "demo-audit"
    if not link_target.exists():
        os.symlink(str(skills_home / ".agents" / "skills" / "demo-audit"), str(link_target))

    for idx in range(max(0, count - len(specs))):
        slug = f"review-skill-{idx + 1:02d}"
        sdir = skills_home / ".codex" / "skills" / slug
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "SKILL.md").write_text(
            f"---\nname: Review Skill {idx + 1:02d}\ndescription: Synthetic workflow capability {idx + 1:02d}\n---\n",
            encoding="utf-8",
        )


def build_env_overrides(folder: Path, profile: str, *, mock_openai_base_url: str = "") -> dict[str, str]:
    """Build deterministic environment variables for a sandbox profile."""
    base: dict[str, str] = {
        "APLIOT_AGENT_MODE": "auto",
        "APLIOT_AGY_CORE": "0",
        "APLIOT_CODEX_PROVIDER": "openai",
        "APLIOT_GROKBOT_ADAPTER": "",
        "APLIOT_CUA_DRIVER": "",
        "APLIOT_GROK_ROUTINES": "",
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_HOST_AGENT_SCAN": "1",
        "APLIOT_CEO_LLM_PLAN": "0",
        "APLIOT_BROWSER_POOL_DIR": str(folder / "browser-pool"),
        "APLIOT_SKILLS_HOME": str(folder / "skills-home"),
        # Clear real host provider keys so sandboxes stay 100% deterministic & private.
        "DEEPSEEK_API_KEY": "",
        "OPENAI_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "GEMINI_API_KEY": "",
        "OPENROUTER_API_KEY": "",
        "APLIOT_CUSTOM_API_KEY": "",
        "APLIOT_ENABLED_AGENTS": "",
    }
    if mock_openai_base_url:
        base["DEEPSEEK_BASE_URL"] = mock_openai_base_url
    if profile == "blank":
        # Simulate a brand-new machine with no CLI agents and no API keys.
        missing = folder / "no-such-bin"
        base.update(
            {
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "APLIOT_CODEX_BIN": str(missing / "codex"),
                "APLIOT_CLAUDE_BIN": str(missing / "claude"),
                "APLIOT_AGY_BIN": str(missing / "agy"),
                "APLIOT_GEMINI_BIN": str(missing / "gemini"),
            }
        )
    elif profile == "cli_ready":
        stubs = _write_fake_cli_stubs(folder / "fake-bin", folder / "cli_invocations.jsonl")
        base.update(
            {
                "APLIOT_CODEX_BIN": stubs["codex"],
                "APLIOT_CLAUDE_BIN": stubs["claude"],
                "APLIOT_AGY_BIN": stubs["agy"],
                "APLIOT_GEMINI_BIN": stubs["gemini"],
                "DEEPSEEK_API_KEY": "sk-flow-review-dummy",
            }
        )
    else:
        # Standard ready workbench (completed onboarding + synthetic local model key + stubs)
        stubs = _write_fake_cli_stubs(folder / "fake-bin", folder / "cli_invocations.jsonl")
        base.update(
            {
                "APLIOT_CODEX_BIN": stubs["codex"],
                "APLIOT_CLAUDE_BIN": stubs["claude"],
                "APLIOT_AGY_BIN": stubs["agy"],
                "APLIOT_GEMINI_BIN": stubs["gemini"],
                "DEEPSEEK_API_KEY": "sk-flow-review-dummy",
            }
        )
    return base


class IsolatedVeecoSandbox:
    """Context manager launching a completely isolated real Veeco HTTP server."""

    def __init__(
        self,
        branch_id: str,
        *,
        env_profile: str = "standard",
        seed_fn: Callable[[Store, Path], dict[str, Any] | None] | None = None,
        skills_count: int = 6,
        local_desktop: bool = True,
    ) -> None:
        self.branch_id = branch_id
        self.env_profile = env_profile
        self.seed_fn = seed_fn
        self.skills_count = skills_count
        self.local_desktop = local_desktop

        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        self._env_patch: Any = None
        self.folder: Path | None = None
        self.store: Store | None = None
        self.server: ThreadingHTTPServer | None = None
        self.mock_openai: MockOpenAIServer | None = None
        self.mock_openai_base_url: str = ""
        self.url: str = ""
        self.desk_pair_code: str = f"desk-{branch_id}"
        self.mob_pair_code: str = f"mob-{branch_id}"
        self.seed_meta: dict[str, Any] = {}

    def __enter__(self) -> "IsolatedVeecoSandbox":
        self._tmp = tempfile.TemporaryDirectory(prefix=f"veeco-review-{self.branch_id}-")
        self.folder = Path(self._tmp.name)
        if self.skills_count > 0:
            _seed_synthetic_skills(self.folder / "skills-home", count=self.skills_count)

        self.mock_openai = MockOpenAIServer(self.folder / "model_invocations.jsonl")
        self.mock_openai_base_url = self.mock_openai.start()

        env_map = build_env_overrides(
            self.folder,
            self.env_profile,
            mock_openai_base_url=self.mock_openai_base_url,
        )
        self._env_patch = patch.dict(os.environ, env_map)
        self._env_patch.start()

        self.store = Store(str(self.folder))
        if self.env_profile == "standard":
            with self.store.tx() as db:
                db.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                    ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
                )
                providers_mod.save_cli_settings(
                    db,
                    self.folder,
                    {
                        "agents": {
                            "antigravity": {"enabled": True},
                            "codex": {"enabled": True},
                            "claude": {"enabled": True},
                        }
                    },
                )
                providers_mod.save_provider(
                    db,
                    self.folder,
                    {
                        "id": "custom",
                        "label": "Mock OpenAI",
                        "protocol": "openai",
                        "base_url": self.mock_openai_base_url,
                        "model": "mock-sonnet-4",
                        "api_key": "sk-mock-standalone",
                        "worker_enabled": True,
                        "enabled": True,
                    },
                )
                providers_mod.sync_runtime_overrides(db, self.folder)
        else:
            with self.store.tx() as db:
                providers_mod.sync_runtime_overrides(db, self.folder)

        if self.seed_fn is not None:
            meta = self.seed_fn(self.store, self.folder)
            if isinstance(meta, dict):
                self.seed_meta.update(meta)

        self.issue_pair_code(self.desk_pair_code)
        self.issue_pair_code(self.mob_pair_code)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=self.local_desktop))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        return self

    def drain_worker(self, max_steps: int = 20) -> int:
        """Synchronously execute queued real multi-engine stages until queue settles."""
        assert self.store is not None
        ran = 0
        for _ in range(max(1, max_steps)):
            if not work_once(self.store):
                break
            ran += 1
        return ran

    def read_cli_invocations(self) -> list[dict[str, Any]]:
        if not self.folder:
            return []
        p = self.folder / "cli_invocations.jsonl"
        if not p.is_file():
            return []
        return [json.loads(ln) for ln in p.read_text("utf-8").splitlines() if ln.strip()]

    def read_model_invocations(self) -> list[dict[str, Any]]:
        if not self.folder:
            return []
        p = self.folder / "model_invocations.jsonl"
        if not p.is_file():
            return []
        return [json.loads(ln) for ln in p.read_text("utf-8").splitlines() if ln.strip()]

    def issue_pair_code(self, code: str, ttl_seconds: int = 3600) -> str:
        assert self.store is not None
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + ttl_seconds))
        return code

    @property
    def desktop_pair_url(self) -> str:
        return f"{self.url}/#pair={self.desk_pair_code}"

    @property
    def mobile_pair_url(self) -> str:
        return f"{self.url}/#pair={self.mob_pair_code}"

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None
        if self.mock_openai is not None:
            self.mock_openai.stop()
            self.mock_openai = None
        if self._env_patch is not None:
            try:
                self._env_patch.stop()
            except Exception:
                pass
            self._env_patch = None
        if self._tmp is not None:
            try:
                self._tmp.cleanup()
            except Exception:
                pass
            self._tmp = None
