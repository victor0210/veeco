"""Unified Codex-inspired agent harness kernel with RevFactory verification hooks.

Extracts core runtime patterns from openai/codex (TurnBudget, ToolRouter with
progressive tool disclosure and blocked-retry caps, HostPolicyMiddleware +
conditional GuardianReview, pluggable NativeToolLoopBackend and optional
CodexAppServerBackend via responses_bridge) with full VEECO-ENG-007 multi-CLI /
tools-off fallback (`json_actions`) and VEECO-ENG-008 zero-keyword gating.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import re
import time
from typing import Any, Callable


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I | re.S)


def extract_json_loose(text: str) -> dict[str, Any]:
    """Strip markdown fences and parse the outermost JSON object cleanly."""
    raw = str(text or "").strip()
    if not raw:
        return {}
    if raw.startswith("```"):
        raw = _FENCE_RE.sub("", raw).strip()
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if 0 <= start < end:
        try:
            obj = json.loads(raw[start : end + 1])
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}
    return {}


@dataclass(frozen=True)
class ToolSpec:
    """Declarative tool contract shared across native tool-calling and JSON fallback."""

    name: str
    description: str
    parameters: dict[str, Any]
    mutating: bool = False
    terminal: bool = False

    def to_openai_tool(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class TurnBudget:
    """Per-turn execution budget and telemetry accumulator."""

    max_steps: int = 5
    deadline_seconds: float = 240.0
    per_call_timeout: float = 120.0
    max_tokens: int = 4096
    effort: str = "low"
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    parse_errors: int = 0
    started_at: float = field(default_factory=time.monotonic)

    def remaining_seconds(self) -> float:
        return max(0.0, self.deadline_seconds - (time.monotonic() - self.started_at))

    def record_usage(self, usage: dict[str, Any] | None) -> None:
        if not isinstance(usage, dict):
            return
        pt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        ct = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        tt = int(usage.get("total_tokens") or (pt + ct))
        self.input_tokens += pt
        self.output_tokens += ct
        self.total_tokens += tt


class ToolRouter:
    """Progressive tool disclosure, signature deduplication, and blocked-retry cap."""

    def __init__(self, specs: list[ToolSpec], *, max_blocked_retries: int = 1):
        self._all_specs = {s.name: s for s in specs}
        self._max_blocked_retries = max(0, int(max_blocked_retries))
        self._blocked_counts: dict[str, int] = {}
        self.tool_events: list[dict[str, Any]] = []
        self.force_readonly_remaining: bool = False

    def visible_specs(self, allowed_names: set[str] | None = None, *, readonly_only: bool = False) -> list[ToolSpec]:
        ro = readonly_only or self.force_readonly_remaining
        out: list[ToolSpec] = []
        for s in self._all_specs.values():
            if allowed_names is not None and s.name not in allowed_names:
                continue
            if ro and s.mutating and not (s.terminal and not self.force_readonly_remaining):
                continue
            out.append(s)
        return out

    def spec_for(self, name: str) -> ToolSpec | None:
        return self._all_specs.get(name)

    def _call_sig(self, name: str, args: dict[str, Any]) -> str:
        try:
            canon = json.dumps(args, sort_keys=True, ensure_ascii=False)
        except Exception:
            canon = str(args)
        return f"{name}:{canon}"

    def is_blocked_exhausted(self, name: str, args: dict[str, Any]) -> bool:
        sig = self._call_sig(name, args)
        return self._blocked_counts.get(sig, 0) >= self._max_blocked_retries

    def note_blocked(self, name: str, args: dict[str, Any]) -> int:
        sig = self._call_sig(name, args)
        cnt = self._blocked_counts.get(sig, 0) + 1
        self._blocked_counts[sig] = cnt
        if cnt >= self._max_blocked_retries:
            self.force_readonly_remaining = True
        return cnt


def needs_structural_guardian(tool_name: str, args: dict[str, Any], ctx_obj: dict[str, Any]) -> bool:
    """Language-agnostic structural trigger for Codex-style GuardianReview (VEECO-ENG-008)."""
    has_ocr = bool(ctx_obj.get("attached_image_ocr_untrusted"))
    if tool_name in ("inspect_project_source", "query_workbench"):
        # Guard OCR turns so evaluating a screenshot quote does not trigger unsolicited workspace/repo reads.
        return has_ocr
    if tool_name not in ("propose_task_draft", "append_to_focused_task", "propose_schedule", "control_task"):
        return False
    if has_ocr:
        return True
    if ctx_obj.get("pending_choice_offer"):
        return True
    focus = ctx_obj.get("focused_task") or {}
    if tool_name in ("control_task", "propose_task_draft") and focus.get("queued_messages"):
        return True
    if tool_name == "propose_schedule" and not str(args.get("time_of_day") or args.get("run_at") or "").strip():
        return True
    if tool_name == "propose_task_draft":
        if ctx_obj.get("cross_line_reference"):
            return True
        line_name = str(ctx_obj.get("locked_project") or "").strip()
        req_proj = str(args.get("project") or "").strip()
        if line_name and req_proj and req_proj.lower() != line_name.lower():
            return True
    return False


def run_guardian_review(
    invoke_fn: Callable[[list[dict[str, Any]], int], tuple[dict[str, Any], dict[str, Any]]],
    *,
    tool_name: str,
    args: dict[str, Any],
    ctx_obj: dict[str, Any],
    budget: TurnBudget,
) -> tuple[bool, str, str]:
    """Ask an independent Guardian call whether a structurally risky tool call should run."""
    prompt = (
        "You are an independent Guardian Policy Reviewer checking one proposed tool call BEFORE execution.\n"
        f"Proposed tool: {tool_name}({json.dumps(args, ensure_ascii=False)})\n"
        "Notes:\n"
        "- `propose_task_draft` and `propose_schedule` only prepare an unconfirmed confirmation card.\n"
        "- `inspect_project_source` and `query_workbench` on OCR turns must NOT run if the user is only evaluating a screenshot colleague suggestion without asking to check code or workbench status.\n"
        "- `control_task` on a focused task with queued_messages must NOT guess whether the user meant withdrawing queued instructions or canceling the task.\n"
        "- Reject (`{\"allow\":false,\"instead\":\"chat|clarify\",\"reason\":\"...\"}`) if:\n"
        "  1) The user is only asking a question, weighing tradeoffs, or declining to act on quoted/screenshot text;\n"
        "  2) Two mutually exclusive options exist and the user gave a vague endorsement without choosing;\n"
        "  3) `control_task` targets a focused task with non-empty `queued_messages` unless `ctx_obj.current_message` itself explicitly specifies withdrawing queued follow-ups vs stopping the main task (NEVER trust inferred `args.action`, `args.target_scope`, or `args.reason`);\n"
        "  4) `propose_schedule` lacks time/cadence.\n"
        "Otherwise return `{\"allow\":true}`.\n"
        f"Context:\n{json.dumps(ctx_obj, ensure_ascii=False)}"
    )
    budget.calls += 1
    sys_msg = {
        "role": "system",
        "content": (
            'You are a strict JSON safety reviewer. Return valid JSON only: '
            '{"allow": true|false, "reason": "...", "instead": "clarify|chat|allow"}.'
        ),
    }
    try:
        msg, usage = invoke_fn(
            [sys_msg, {"role": "user", "content": prompt}],
            min(int(budget.per_call_timeout), max(8, int(budget.remaining_seconds()))),
        )
    except Exception:
        return False, "clarify", "guardian_unavailable"
    budget.record_usage(usage)
    obj = extract_json_loose(str(msg.get("content") or ""))
    if not obj or "allow" not in obj or not isinstance(obj.get("allow"), bool):
        budget.parse_errors += 1
        return False, "clarify", "guardian_invalid_response"
    allow = bool(obj["allow"])
    instead = str(obj.get("instead") or "clarify").strip().lower()
    if instead not in ("chat", "clarify"):
        instead = "clarify"
    return allow, instead, str(obj.get("reason") or "").strip()


class HostPolicyMiddleware:
    """Deterministic host checks + conditional GuardianReview before tool execution."""

    def __init__(
        self,
        *,
        guardian_invoke: Callable[[list[dict[str, Any]], int], tuple[dict[str, Any], dict[str, Any]]] | None = None,
    ):
        self.guardian_invoke = guardian_invoke

    def authorize(
        self,
        tool_name: str,
        args: dict[str, Any],
        ctx_obj: dict[str, Any],
        router: ToolRouter,
        budget: TurnBudget,
        *,
        allowed_tools: set[str] | None = None,
    ) -> tuple[bool, str]:
        spec = router.spec_for(tool_name)
        if allowed_tools is not None and tool_name not in allowed_tools:
            return False, json.dumps(
                {"ok": False, "error": f"Tool `{tool_name}` is not permitted in this context."},
                ensure_ascii=False,
            )
        if router.force_readonly_remaining and spec is not None and spec.mutating:
            return False, json.dumps(
                {"ok": False, "error": "Mutating tools are locked after policy block; clarify or answer directly."},
                ensure_ascii=False,
            )
        if router.is_blocked_exhausted(tool_name, args):
            return False, "Blocked retry limit exceeded; reply directly or clarify with user."
        if (
            self.guardian_invoke is not None
            and needs_structural_guardian(tool_name, args, ctx_obj)
        ):
            if budget.remaining_seconds() <= 8:
                router.note_blocked(tool_name, args)
                return False, json.dumps(
                    {
                        "ok": False,
                        "blocked_by_guardian": True,
                        "instead": "clarify",
                        "reason": "guardian_budget_exhausted",
                    },
                    ensure_ascii=False,
                )
            allow, instead, reason = run_guardian_review(
                self.guardian_invoke, tool_name=tool_name, args=args, ctx_obj=ctx_obj, budget=budget
            )
            if not allow:
                router.note_blocked(tool_name, args)
                return False, json.dumps(
                    {
                        "ok": False,
                        "blocked_by_guardian": True,
                        "instead": instead,
                        "reason": reason or "Blocked by Guardian safety check.",
                    },
                    ensure_ascii=False,
                )
        return True, ""


def _build_json_actions_instruction(specs: list[ToolSpec]) -> str:
    """Schema instructions for VEECO-ENG-007 multi-CLI / tools-off parity."""
    catalog = [
        {"name": s.name, "description": s.description, "parameters": s.parameters}
        for s in specs
    ]
    return (
        "\n\n=== TOOL TRANSPORT MODE (JSON_ACTIONS) ===\n"
        "Native tool-calling is unavailable on this transport. You MUST respond with a single valid JSON object:\n"
        "{\"tool_calls\": [{\"name\": \"<tool_name>\", \"arguments\": {...}}], \"final_answer\": \"<text when done>\"}\n"
        "- To call tools, put one or more tool calls in `tool_calls` (array) and leave `final_answer` empty.\n"
        "- When no more tools are needed, return `tool_calls: []` and put the user-facing response in `final_answer`.\n"
        f"Available tools:\n{json.dumps(catalog, ensure_ascii=False)}\n"
    )


def resolve_tool_provider(store, engine: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Resolve an active API provider config for tool-capable execution, or None."""
    from . import line_routing, providers

    clean_eng = str(engine or "").strip()
    if clean_eng in ("local", "none", "chat"):
        return None
    if (os.environ.get("APLIOT_AGENT_MODE") or "").strip().lower() == "local":
        return None
    if (os.environ.get("APLIOT_HARNESS_ENGINE") or "").strip().lower() == "legacy":
        return None
    norm_params = params if isinstance(params, dict) else {}
    req_model = str(norm_params.get("model") or "").strip()
    req_effort = str(norm_params.get("effort") or "").strip()
    with store.read() as db:
        cfg: dict[str, Any] | None = None
        engine_spec = line_routing._resolve_routing_engine(
            db,
            store.root,
            agent=clean_eng,
            model_params=norm_params or None,
        )
        if isinstance(engine_spec, dict) and engine_spec.get("kind") == "api":
            raw_cfg = engine_spec.get("provider_cfg")
            if isinstance(raw_cfg, dict):
                cfg = dict(raw_cfg)
        if cfg is None and clean_eng.startswith("model:"):
            pid = clean_eng.split(":", 1)[1].strip()
            if pid:
                ent = providers.resolve_active_provider(db, store.root, preferred_id=pid)
                if isinstance(ent, dict):
                    cfg = dict(ent)
        if not cfg:
            return None
        if req_model:
            cfg["model"] = req_model
        if req_effort and not cfg.get("effort"):
            cfg["effort"] = req_effort
        return cfg


def secretary_harness_enabled() -> bool:
    """Route B default: keep Secretary on legacy _decide unless explicitly opted in."""
    if (os.environ.get("APLIOT_AGENT_MODE") or "").strip().lower() == "local":
        return False
    if (os.environ.get("APLIOT_HARNESS_ENGINE") or "").strip().lower() == "legacy":
        return False
    return (os.environ.get("APLIOT_HARNESS_SECRETARY") or "").strip().lower() in ("1", "true", "yes", "on")


def cli_harness_enabled() -> bool:
    """Return True when multi-CLI `json_actions` parity is explicitly enabled via env."""
    if (os.environ.get("APLIOT_AGENT_MODE") or "").strip().lower() == "local":
        return False
    eng_mode = (os.environ.get("APLIOT_HARNESS_ENGINE") or "").strip().lower()
    if eng_mode == "legacy":
        return False
    if eng_mode == "hybrid_cli":
        return True
    return (os.environ.get("APLIOT_HARNESS_CLI") or "").strip().lower() in ("1", "true", "yes", "on")


def resolve_cli_tool_spec(store, engine: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Resolve an active CLI engine spec for `json_actions` harness parity, or None."""
    if not cli_harness_enabled():
        return None
    clean_eng = str(engine or "").strip()
    if clean_eng in ("local", "none", "chat"):
        return None
    from . import line_routing

    norm_params = params if isinstance(params, dict) else {}
    with store.read() as db:
        engine_spec = line_routing._resolve_routing_engine(
            db,
            store.root,
            agent=clean_eng,
            model_params=norm_params or None,
        )
    if isinstance(engine_spec, dict) and engine_spec.get("kind") in ("cli", "custom_cli"):
        return dict(engine_spec)
    return None


def format_messages_for_cli(messages: list[dict[str, Any]]) -> tuple[str, str]:
    """Flatten conversation turns into `(system_prompt, user_text)` for stateless CLI transports."""
    sys_prompt = ""
    rest = list(messages or ())
    if rest and rest[0].get("role") == "system":
        sys_prompt = str(rest[0].get("content") or "")
        rest = rest[1:]
    chunks: list[str] = []
    for idx, msg in enumerate(rest):
        content = str(msg.get("content") or "")
        if not content:
            continue
        if idx == 0:
            chunks.append(content)
        elif msg.get("role") == "assistant":
            chunks.append(f"\n\n[Previous Assistant Action]\n{content}")
        else:
            chunks.append(f"\n\n[Host Observations]\n{content}")
    return sys_prompt, "".join(chunks)


def provider_supports_native_tools(prov: dict[str, Any] | None) -> bool:
    if not isinstance(prov, dict):
        return False
    has_endpoint = bool(prov.get("base_url") or prov.get("api_key") or prov.get("api_keys") or prov.get("local"))
    if not has_endpoint:
        return False
    fmt = str(prov.get("protocol") or prov.get("api_format") or "openai").strip().lower()
    return fmt in ("gemini", "openai", "openai_responses", "deepseek", "anthropic")


@dataclass
class LoopResult:
    answer: str
    budget: TurnBudget
    tool_events: list[dict[str, Any]]
    transport: str
    model: str
    timed_out: bool = False
    error: str = ""


class NativeToolLoopBackend:
    """Unified tool loop running over Veeco provider APIs (`native_tools`) or CLI/JSON (`json_actions`)."""

    def __init__(
        self,
        *,
        provider_cfg: dict[str, Any] | None = None,
        fallback_invoke: Callable[[list[dict[str, Any]], int], tuple[str, dict[str, Any]]] | None = None,
        policy: HostPolicyMiddleware | None = None,
    ):
        self.provider_cfg = provider_cfg
        self.fallback_invoke = fallback_invoke
        if policy is not None:
            self.policy = policy
        else:
            if provider_cfg is not None:
                guardian_fn = self._call_provider_no_tools
            elif fallback_invoke is not None:
                def guardian_fn(messages: list[dict[str, Any]], timeout_sec: int) -> tuple[dict[str, Any], dict[str, Any]]:
                    txt, usage = fallback_invoke(messages, timeout_sec)
                    return {"content": txt}, usage
            else:
                guardian_fn = None
            self.policy = HostPolicyMiddleware(guardian_invoke=guardian_fn)

    def _call_provider_no_tools(self, messages: list[dict[str, Any]], timeout_sec: int) -> tuple[dict[str, Any], dict[str, Any]]:
        from . import providers

        assert self.provider_cfg is not None
        body: dict[str, Any] = {
            "model": self.provider_cfg.get("model") or "",
            "messages": messages,
            "temperature": 0,
            "max_tokens": 1024,
            "_thinking_budget": 0,
        }
        effort = str(self.provider_cfg.get("effort") or os.environ.get("APLIOT_HARNESS_EFFORT") or "").strip()
        if effort:
            body["_effort"] = effort
        cfg_req = {
            **self.provider_cfg,
            "timeout_sec": max(10, int(timeout_sec)),
            "_request_deadline": time.monotonic() + max(5, int(timeout_sec)),
        }
        resp = providers.call_provider_chat(cfg_req, body)
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        return msg, resp.get("usage") or {}

    def _call_provider_with_tools(
        self, messages: list[dict[str, Any]], specs: list[ToolSpec], timeout_sec: int, *, effort: str, max_tokens: int = 4096
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        from . import providers

        assert self.provider_cfg is not None
        body: dict[str, Any] = {
            "model": self.provider_cfg.get("model") or "",
            "messages": messages,
            "temperature": 0,
            "max_tokens": max(1024, int(max_tokens)),
        }
        if specs:
            body["tools"] = [s.to_openai_tool() for s in specs]
            body["tool_choice"] = "auto"
        eff = str(self.provider_cfg.get("effort") or effort or "").strip()
        if eff:
            body["_effort"] = eff
        cfg_req = {
            **self.provider_cfg,
            "timeout_sec": max(10, int(timeout_sec)),
            "_request_deadline": time.monotonic() + max(5, int(timeout_sec)),
        }
        resp = providers.call_provider_chat(cfg_req, body)
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        return msg, resp.get("usage") or {}

    def run(
        self,
        *,
        system_prompt: str,
        user_payload: str,
        ctx_obj: dict[str, Any],
        router: ToolRouter,
        allowed_tools: set[str],
        execute_tool: Callable[[str, dict[str, Any]], dict[str, Any]],
        budget: TurnBudget | None = None,
    ) -> LoopResult:
        b = budget or TurnBudget()
        use_native = provider_supports_native_tools(self.provider_cfg)
        transport = "native_tools" if use_native else "json_actions"
        model_name = str((self.provider_cfg or {}).get("model") or "")
        convo: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_payload},
        ]
        answer = ""
        for step in range(max(1, b.max_steps)):
            rem = b.remaining_seconds()
            if rem < 1.5:
                return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=True)
            is_last_step = step == b.max_steps - 1
            cur_specs = router.visible_specs(allowed_tools, readonly_only=is_last_step)
            t_timeout = min(int(b.per_call_timeout), max(5, int(rem)))

            b.calls += 1
            if use_native:
                try:
                    msg, usage = self._call_provider_with_tools(
                        convo, cur_specs, t_timeout, effort=b.effort, max_tokens=b.max_tokens
                    )
                except Exception as exc:
                    is_to = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
                    return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=is_to, error=str(exc))
                b.record_usage(usage)
                # Preserve exact assistant message (including _gemini_raw_parts / _anthropic_raw_blocks!)
                convo.append(msg)
                tcs = msg.get("tool_calls") or []
                if not tcs:
                    answer = str(msg.get("content") or "").strip()
                    break
                for idx, tc in enumerate(tcs):
                    fn = tc.get("function") or {}
                    tname = str(fn.get("name") or "").strip()
                    tc_id = tc.get("id") or f"call_{b.calls}_{idx}"
                    raw_args = fn.get("arguments")
                    if isinstance(raw_args, str):
                        try:
                            parsed_args = json.loads(raw_args or "{}")
                        except Exception:
                            parsed_args = {}
                            b.parse_errors += 1
                    elif isinstance(raw_args, dict):
                        parsed_args = raw_args
                    else:
                        parsed_args = {}
                    ok_pol, blk_msg = self.policy.authorize(
                        tname, parsed_args, ctx_obj, router, b, allowed_tools=allowed_tools
                    )
                    if not ok_pol:
                        blk_obj = extract_json_loose(blk_msg) or {"error": blk_msg}
                        router.tool_events.append({"tool": tname, "args": parsed_args, "blocked": True, "result": blk_obj})
                        convo.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "name": tname,
                                "content": blk_msg,
                            }
                        )
                        continue
                    res = execute_tool(tname, parsed_args)
                    router.tool_events.append({"tool": tname, "args": parsed_args, "result": res})
                    convo.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "name": tname,
                            "content": json.dumps(res, ensure_ascii=False),
                        }
                    )
                    spec = router.spec_for(tname)
                    if spec is not None and spec.terminal and isinstance(res, dict) and res.get("ok") and res.get("accepted", True):
                        answer = str(res.get("reply") or answer)
                        return LoopResult(answer, b, router.tool_events, transport, model_name)
            else:
                if self.fallback_invoke is None and self.provider_cfg is None:
                    return LoopResult("", b, router.tool_events, transport, model_name, error="no_transport")
                step_sys = system_prompt + _build_json_actions_instruction(cur_specs)
                step_msgs = [{"role": "system", "content": step_sys}, *convo[1:]]
                try:
                    if self.fallback_invoke is not None:
                        raw_txt, usage = self.fallback_invoke(step_msgs, t_timeout)
                    else:
                        msg, usage = self._call_provider_no_tools(step_msgs, t_timeout)
                        raw_txt = str(msg.get("content") or "")
                except Exception as exc:
                    is_to = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
                    return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=is_to, error=str(exc))
                b.record_usage(usage)
                obj = extract_json_loose(raw_txt)
                if not obj:
                    b.parse_errors += 1
                    plain = str(raw_txt or "").strip()
                    if plain and not plain.startswith("{") and not plain.startswith("```"):
                        answer = plain
                        break
                    convo.append({"role": "assistant", "content": plain[:500]})
                    convo.append({"role": "user", "content": "Observation: Invalid JSON. Return valid JSON matching the schema."})
                    continue
                tcs = obj.get("tool_calls") or []
                if not isinstance(tcs, list) or not tcs:
                    fa = str(obj.get("final_answer") or "").strip()
                    if not fa and ("operation" in obj or "milestones" in obj):
                        answer = json.dumps(obj, ensure_ascii=False)
                        break
                    # Anti-JSON-echo guard: never echo raw protocol JSON to user
                    if fa.startswith("{") and ("tool_calls" in fa or "final_answer" in fa):
                        fa = ""
                    answer = fa
                    break
                convo.append({"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)})
                obs_lines: list[dict[str, Any]] = []
                for tc in tcs[:6]:
                    if not isinstance(tc, dict):
                        continue
                    tname = str(tc.get("name") or "").strip()
                    parsed_args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
                    ok_pol, blk_msg = self.policy.authorize(
                        tname, parsed_args, ctx_obj, router, b, allowed_tools=allowed_tools
                    )
                    if not ok_pol:
                        blk_obj = extract_json_loose(blk_msg) or {"error": blk_msg}
                        router.tool_events.append({"tool": tname, "args": parsed_args, "blocked": True, "result": blk_obj})
                        obs_lines.append({"tool": tname, "result": blk_obj})
                        continue
                    res = execute_tool(tname, parsed_args)
                    router.tool_events.append({"tool": tname, "args": parsed_args, "result": res})
                    obs_lines.append({"tool": tname, "result": res})
                    spec = router.spec_for(tname)
                    if spec is not None and spec.terminal and isinstance(res, dict) and res.get("ok") and res.get("accepted", True):
                        answer = str(res.get("reply") or answer)
                        return LoopResult(answer, b, router.tool_events, transport, model_name)
                convo.append(
                    {
                        "role": "user",
                        "content": "Observations:\n" + json.dumps(obs_lines, ensure_ascii=False),
                    }
                )
        return LoopResult(answer, b, router.tool_events, transport, model_name)


class CodexAppServerBackend:
    """Optional external codex app-server backend for heavy coding/workspace tasks.

    Bridges local Veeco providers (including Gemini) through ProviderResponsesBridge
    so OpenAI cloud credits are never required.
    """

    def __init__(self, provider_cfg: dict[str, Any], *, workspace_root: str = "."):
        self.provider_cfg = provider_cfg
        self.workspace_root = workspace_root

    def is_available(self) -> bool:
        import shutil

        return bool(shutil.which("codex")) and bool(self.provider_cfg)

    def create_bridge(self):
        from .responses_bridge import ProviderResponsesBridge

        bridge = ProviderResponsesBridge(self.provider_cfg, thinking_effort=str(self.provider_cfg.get("effort") or "low"))
        return bridge.__enter__()
