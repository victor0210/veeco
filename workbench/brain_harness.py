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
_STANDALONE_JSON_FENCE_RE = re.compile(
    r"^\s*(`{3,}|~{3,})(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*\1\s*$",
    re.I,
)
_FENCED_CODE_MASK_RE = re.compile(
    r"(^|\n)([ \t]*(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:\n[ \t]*\3[ \t]*(?=\n|$)|$))"
)
_INLINE_CODE_MASK_RE = re.compile(r"(`+)(?!`)[^\n]+?(?<!`)\1(?!`)")
_INLINE_MARKUP_DETECT_RE = re.compile(
    r"<\s*(?:/\s*)?(?:[|｜│]+\s*DSML\s*[|｜│]+|(?:antml:)?(?:function_calls|tool_call)\b)",
    re.I,
)
_DSML_OUTER_BLOCK_RE = re.compile(
    r"<\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls)\b[^>]*>"
    r"([\s\S]*?)"
    r"</\s*[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls)\s*>",
    re.I,
)
_XML_FN_CALLS_BLOCK_RE = re.compile(
    r"<\s*(?:antml:)?function_calls\b[^>]*>([\s\S]*?)</\s*(?:antml:)?function_calls\s*>",
    re.I,
)
_INVOKE_BLOCK_RE = re.compile(
    r"<\s*(?:[|｜│]+\s*DSML\s*[|｜│]+\s*|(?:antml:)?)invoke\b([^>]*)>"
    r"([\s\S]*?)"
    r"</\s*(?:[|｜│]+\s*DSML\s*[|｜│]+\s*|(?:antml:)?)invoke\s*>",
    re.I,
)
_PARAM_BLOCK_RE = re.compile(
    r"<\s*(?:[|｜│]+\s*DSML\s*[|｜│]+\s*|(?:antml:)?)parameter\b([^>]*)>"
    r"([\s\S]*?)"
    r"</\s*(?:[|｜│]+\s*DSML\s*[|｜│]+\s*|(?:antml:)?)parameter\s*>",
    re.I,
)
_TOOL_CALL_TAG_RE = re.compile(
    r"<\s*tool_call\b[^>]*>([\s\S]*?)</\s*tool_call\s*>",
    re.I,
)
_UNCLOSED_OPEN_TAG_RE = re.compile(
    r"<\s*(?:[|｜│]+\s*DSML\s*[|｜│]+\s*(?:function_calls|calls|tool_calls|invoke|parameter)\b"
    r"|(?:antml:)?(?:function_calls|tool_call)\b)[^>]*>",
    re.I,
)
_PARTIAL_DSML_EOF_RE = re.compile(r"<\s*(?:/\s*)?[|｜│]+\s*DSML[\s\S]*$", re.I)
_ORPHAN_INLINE_TOOL_TAG_RE = re.compile(
    r"</?\s*(?:[|｜│]+\s*DSML\s*[|｜│]+[^>]*|(?:antml:)?(?:function_calls|tool_call)\b[^>]*)>",
    re.I,
)
_XML_ATTR_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_:-]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')


def _mask_markdown_code_spans(text: str) -> str:
    """Replace fenced and inline Markdown code spans with spaces of equal length (preserving newlines)."""
    if "`" not in text and "~" not in text:
        return text
    masked = _FENCED_CODE_MASK_RE.sub(
        lambda m: m.group(1) + re.sub(r"[^\n]", " ", m.group(2)),
        text,
    )
    return _INLINE_CODE_MASK_RE.sub(lambda m: " " * len(m.group(0)), masked)


def _extract_action_json_safe(text: str) -> dict[str, Any]:
    """Parse top-level JSON action envelope without extracting `{...}` from prose code examples."""
    raw = str(text or "").strip()
    if not raw:
        return {}
    m_fence = _STANDALONE_JSON_FENCE_RE.match(raw)
    if m_fence:
        return extract_json_loose(m_fence.group(2))
    masked = _mask_markdown_code_spans(raw)
    if "{" not in masked:
        return {}
    start = masked.find("{")
    end = masked.rfind("}")
    if 0 <= start < end:
        try:
            obj = json.loads(raw[start : end + 1])
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}
    return {}


def has_inline_tool_markup(text: str) -> bool:
    """Return True if `text` contains non-code-span DSML or XML tool-call markup."""
    src = str(text or "")
    if "<" not in src:
        return False
    masked = _mask_markdown_code_spans(src)
    return bool(_INLINE_MARKUP_DETECT_RE.search(masked))


def _parse_xml_attrs(attr_str: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in _XML_ATTR_RE.finditer(attr_str or ""):
        k = m.group(1).strip().lower()
        v = m.group(2) if m.group(2) is not None else (m.group(3) or "")
        out[k] = v
    return out


def _coerce_inline_param_value(
    raw_val: str,
    *,
    str_flag: str | None,
    expected_type: str | None,
) -> Any:
    if str_flag == "true":
        return raw_val
    trimmed = raw_val.strip()
    if str_flag == "false":
        try:
            return json.loads(trimmed)
        except Exception:
            return trimmed
    if expected_type == "string":
        return raw_val
    if trimmed and (
        (trimmed[0] == "[" and trimmed[-1] == "]")
        or (trimmed[0] == "{" and trimmed[-1] == "}")
        or trimmed in ("true", "false", "null")
        or re.fullmatch(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", trimmed)
    ):
        try:
            return json.loads(trimmed)
        except Exception:
            return raw_val
    return raw_val


def _remove_spans(src: str, spans: list[tuple[int, int]]) -> str:
    if not spans:
        return src
    ordered = sorted(spans, key=lambda x: (x[0], x[1]))
    out_parts: list[str] = []
    cur = 0
    for s_idx, e_idx in ordered:
        if e_idx <= cur:
            continue
        if s_idx > cur:
            out_parts.append(src[cur:s_idx])
        cur = max(cur, e_idx)
    if cur < len(src):
        out_parts.append(src[cur:])
    return re.sub(r"\n{3,}", "\n\n", "".join(out_parts)).strip()


def parse_inline_tool_calls(
    text: str,
    *,
    allowed_names: set[str] | None = None,
    param_schemas: dict[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], str, bool]:
    """Extract DSML / `<function_calls>` / `<tool_call>` calls outside code spans and strip markup."""
    src = str(text or "")
    if "<" not in src:
        return [], src.strip(), False
    masked = _mask_markdown_code_spans(src)
    saw_markup = bool(_INLINE_MARKUP_DETECT_RE.search(masked))
    if not saw_markup:
        return [], src.strip(), False

    calls: list[dict[str, Any]] = []
    strip_spans: list[tuple[int, int]] = []

    def _extract_invokes(segment_src: str, base_offset: int) -> bool:
        found_any = False
        for inv_m in _INVOKE_BLOCK_RE.finditer(segment_src):
            found_any = True
            inv_attrs = _parse_xml_attrs(inv_m.group(1))
            tname = str(inv_attrs.get("name") or "").strip()
            if not tname or (allowed_names is not None and tname not in allowed_names):
                continue
            props = (((param_schemas or {}).get(tname) or {}).get("properties") or {}) if param_schemas else {}
            args_dict: dict[str, Any] = {}
            inv_body = inv_m.group(2)
            for pm in _PARAM_BLOCK_RE.finditer(inv_body):
                p_attrs = _parse_xml_attrs(pm.group(1))
                pname = str(p_attrs.get("name") or "").strip()
                if not pname:
                    continue
                s_flag = p_attrs.get("string")
                s_flag_norm = s_flag.strip().lower() if isinstance(s_flag, str) else None
                exp_t = (props.get(pname) or {}).get("type") if isinstance(props.get(pname), dict) else None
                args_dict[pname] = _coerce_inline_param_value(
                    pm.group(2),
                    str_flag=s_flag_norm,
                    expected_type=str(exp_t) if isinstance(exp_t, str) else None,
                )
            calls.append({"name": tname, "arguments": args_dict, "_pos": base_offset + inv_m.start()})
        return found_any

    covered: list[tuple[int, int]] = []
    for outer_re in (_DSML_OUTER_BLOCK_RE, _XML_FN_CALLS_BLOCK_RE):
        for om in outer_re.finditer(masked):
            s_i, e_i = om.start(), om.end()
            strip_spans.append((s_i, e_i))
            covered.append((s_i, e_i))
            _extract_invokes(src[s_i:e_i], s_i)

    def _is_covered(pos: int) -> bool:
        return any(cs <= pos < ce for cs, ce in covered)

    # Standalone DSML invoke blocks without outer <...calls> wrapper
    for inv_m in _INVOKE_BLOCK_RE.finditer(masked):
        if _is_covered(inv_m.start()):
            continue
        raw_open = src[inv_m.start() : inv_m.start() + 40]
        if re.search(r"[|｜│]+\s*DSML|antml:", raw_open, re.I):
            strip_spans.append((inv_m.start(), inv_m.end()))
            covered.append((inv_m.start(), inv_m.end()))
            _extract_invokes(src[inv_m.start() : inv_m.end()], inv_m.start())

    for tc_m in _TOOL_CALL_TAG_RE.finditer(masked):
        s_i, e_i = tc_m.start(), tc_m.end()
        strip_spans.append((s_i, e_i))
        covered.append((s_i, e_i))
        inner = src[tc_m.start(1) : tc_m.end(1)].strip()
        obj_tc = extract_json_loose(inner)
        if not obj_tc:
            continue
        tname = str(obj_tc.get("name") or "").strip()
        if not tname or (allowed_names is not None and tname not in allowed_names):
            continue
        raw_a = obj_tc.get("arguments") if "arguments" in obj_tc else obj_tc.get("parameters", {})
        if isinstance(raw_a, str):
            try:
                parsed_a = json.loads(raw_a)
                args_tc = parsed_a if isinstance(parsed_a, dict) else {}
            except Exception:
                args_tc = {}
        elif isinstance(raw_a, dict):
            args_tc = raw_a
        else:
            args_tc = {}
        calls.append({"name": tname, "arguments": args_tc, "_pos": s_i})

    uncovered_open: int | None = None
    for open_m in _UNCLOSED_OPEN_TAG_RE.finditer(masked):
        if not _is_covered(open_m.start()):
            uncovered_open = open_m.start()
            break
    if uncovered_open is not None:
        strip_spans.append((uncovered_open, len(src)))
    else:
        outer_tail_start = max((e for _, e in covered), default=0)
        part_m = _PARTIAL_DSML_EOF_RE.search(masked[outer_tail_start:])
        if part_m:
            strip_spans.append((outer_tail_start + part_m.start(), len(src)))

    for orph_m in _ORPHAN_INLINE_TOOL_TAG_RE.finditer(masked):
        strip_spans.append((orph_m.start(), orph_m.end()))

    calls.sort(key=lambda c: int(c.get("_pos", 0)))
    norm_calls = [{"name": c["name"], "arguments": c["arguments"]} for c in calls]
    cleaned_prose = _remove_spans(src, strip_spans)
    return norm_calls, cleaned_prose, True


def strip_inline_tool_markup(text: str) -> str:
    """Remove any non-code-span DSML / `<function_calls>` / `<tool_call>` markup from user-facing text."""
    src = str(text or "")
    if "<" not in src:
        return src
    _, cleaned, saw = parse_inline_tool_calls(src, allowed_names=set())
    return cleaned if saw else src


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
    concurrency_safe: bool = False
    allow_after_terminal: bool = False
    allow_batch_same_tool: bool = False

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
    cached_tokens: int = 0
    parse_errors: int = 0
    started_at: float = field(default_factory=lambda: time.monotonic())

    def remaining_seconds(self) -> float:
        return max(0.0, self.deadline_seconds - (time.monotonic() - self.started_at))

    def record_usage(self, usage: dict[str, Any] | None) -> None:
        if not isinstance(usage, dict):
            return
        pt = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        ct = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        tt = int(usage.get("total_tokens") or (pt + ct))
        details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details")
        cached = 0
        if isinstance(details, dict) and "cached_tokens" in details:
            cached = int(details.get("cached_tokens") or 0)
        elif "prompt_cache_hit_tokens" in usage:
            cached = int(usage.get("prompt_cache_hit_tokens") or 0)
        elif "cache_read_input_tokens" in usage:
            cached = int(usage.get("cache_read_input_tokens") or 0)
        self.input_tokens += pt
        self.output_tokens += ct
        self.total_tokens += tt
        self.cached_tokens += max(0, cached)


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


def _is_mutating_pending_choice(tool_name: str, args: dict[str, Any], ctx_obj: dict[str, Any]) -> bool:
    if tool_name != "select_pending_choice":
        return False
    if str((args or {}).get("mode") or "").strip().lower() == "cancel":
        return False
    pco = ctx_obj.get("pending_choice_offer")
    return bool(isinstance(pco, dict) and pco.get("kind") == "draft_project" and not pco.get("confirm_before_apply"))


def needs_structural_guardian(tool_name: str, args: dict[str, Any], ctx_obj: dict[str, Any]) -> bool:
    """Language-agnostic structural trigger for Codex-style GuardianReview (VEECO-ENG-008)."""
    has_ocr = bool(ctx_obj.get("attached_image_ocr_untrusted"))
    if _is_mutating_pending_choice(tool_name, args, ctx_obj):
        return has_ocr
    if tool_name not in (
        "propose_task_draft",
        "refine_pending_draft",
        "propose_goal",
        "append_to_focused_task",
        "continue_existing_task",
        "propose_schedule",
        "control_task",
    ):
        return False
    if has_ocr:
        return True
    pco = ctx_obj.get("pending_choice_offer")
    if isinstance(pco, dict) and int(pco.get("turns_ago") or 0) == 0 and not pco.get("confirm_before_apply"):
        return True
    if ctx_obj.get("cross_line_reference"):
        return True
    focus = ctx_obj.get("focused_task") or {}
    if tool_name in ("control_task", "propose_task_draft") and focus.get("queued_messages"):
        return True
    if tool_name == "propose_schedule" and not str(args.get("time_of_day") or args.get("run_at") or "").strip():
        return True
    if tool_name == "propose_task_draft":
        src_lines = [str(x).strip() for x in (ctx_obj.get("context_source_lines") or ()) if str(x).strip()]
        req_proj = str(args.get("project") or "").strip()
        if src_lines and req_proj:
            avail = [p for p in (ctx_obj.get("available_projects") or ()) if isinstance(p, dict) and p.get("id")]
            low_p = req_proj.lower().strip("「」『』\"'`()[] ")
            matched_id = ""
            for p in avail:
                if low_p in (str(p.get("id") or "").lower(), str(p.get("name") or "").strip().lower()):
                    matched_id = str(p["id"])
                    break
            if not matched_id and len(low_p) >= 2:
                subs = [
                    str(p["id"])
                    for p in avail
                    if low_p in str(p.get("name") or "").strip().lower()
                    or str(p.get("name") or "").strip().lower() in low_p
                ]
                if len(subs) == 1:
                    matched_id = subs[0]
            if not matched_id or any(sl != matched_id for sl in src_lines):
                return True
        line_name = str(ctx_obj.get("locked_project") or "").strip()
        if line_name and req_proj and req_proj.lower() != line_name.lower():
            return True
    return False


_GUARDIAN_SYSTEM_PROMPT = (
    'You are a strict JSON safety reviewer. Return valid JSON only: '
    '{"allow": true|false, "reason": "...", "instead": "clarify|chat|allow"}.'
)

_GUARDIAN_REVIEW_POLICY = (
    "You are an independent Guardian Policy Reviewer checking one proposed tool call BEFORE execution.\n"
    "Notes:\n"
    "- `propose_task_draft` records a user-authorized task (host safety gates enforce manual confirmation whenever high-risk, external, cross-line, or draft-only); `select_pending_choice` on a `draft_project` offer resolves and starts that pending task draft (allow ONLY if `ctx_obj.current_message` actually selects/confirms a project for that pending offer rather than merely asking about or transcribing screenshot text); `propose_schedule` only prepares an unconfirmed schedule card.\n"
    "- `control_task` on a focused task with queued_messages must NOT guess whether the user meant withdrawing queued instructions or canceling the task.\n"
    "- Reject (`{\"allow\":false,\"instead\":\"chat|clarify\",\"reason\":\"...\"}`) if:\n"
    "  1) The user is only asking a question, weighing tradeoffs, or declining to act on quoted/screenshot text;\n"
    "  2) Two mutually exclusive options exist for the SAME task/question and the user gave only a vague endorsement without choosing (if `current_message` switches to a distinct new task or topic instead of answering `pending_choice_offer`, ALLOW `propose_task_draft` for that new task);\n"
    "  3) `control_task` targets a focused task with non-empty `queued_messages` unless `ctx_obj.current_message` itself explicitly specifies withdrawing queued follow-ups vs stopping the main task (NEVER trust inferred `args.action`, `args.target_scope`, or `args.reason`);\n"
    "  4) `propose_schedule` lacks time/cadence.\n"
    "Otherwise return `{\"allow\":true}`."
)


def run_guardian_review(
    invoke_fn: Callable[[list[dict[str, Any]], int], tuple[dict[str, Any], dict[str, Any]]],
    *,
    tool_name: str,
    args: dict[str, Any],
    ctx_obj: dict[str, Any],
    budget: TurnBudget,
) -> tuple[bool, str, str]:
    """Ask an independent Guardian call whether a structurally risky tool call should run."""
    canon_ctx = json.dumps(ctx_obj, sort_keys=True, ensure_ascii=False)
    canon_args = json.dumps(args, sort_keys=True, ensure_ascii=False)
    # Place static REVIEW_POLICY first, then Context, then dynamic Proposed tool last for KV-cache prefix stability.
    prompt = (
        f"{_GUARDIAN_REVIEW_POLICY}\n\n"
        f"Context:\n{canon_ctx}\n\n"
        f"Proposed tool: {tool_name}({canon_args})"
    )
    budget.calls += 1
    sys_msg = {
        "role": "system",
        "content": _GUARDIAN_SYSTEM_PROMPT,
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
        last_step_readonly: bool = False,
        round_authority: Any | None = None,
        authority_scope: str = "direct_human",
    ) -> tuple[bool, str]:
        spec = router.spec_for(tool_name)
        if allowed_tools is not None and tool_name not in allowed_tools:
            return False, json.dumps(
                {"ok": False, "error": f"Tool `{tool_name}` is not permitted in this context."},
                ensure_ascii=False,
            )
        eff_auth = round_authority or ctx_obj.get("round_authority")
        if eff_auth is not None:
            eff_scope = str(ctx_obj.get("authority_scope") or authority_scope or "direct_human")
            act_map = {
                "propose_goal": "create_goal",
                "patch_plan_nodes": "edit",
                "submit_goal_plan": "edit" if (args or {}).get("operation") == "replace_plan" else str((args or {}).get("operation") or ""),
                "control_task": str((args or {}).get("action") or ""),
            }
            mapped_act = act_map.get(tool_name, str((args or {}).get("action") or tool_name))
            gid = str(ctx_obj.get("goal_id") or (ctx_obj.get("goal_detail") or {}).get("id") or "default")
            dec = eff_auth.authorize_action(
                mapped_act,
                authority_scope=eff_scope,
                goal_id=gid,
                rounds_started=ctx_obj.get("rounds_started"),
            )
            if not dec.allowed:
                return False, json.dumps(
                    {
                        "ok": False,
                        "isError": True,
                        "blocked_by_authority": True,
                        "code": dec.code,
                        "error": dec.reason,
                    },
                    ensure_ascii=False,
                )
        is_eff_mutating = bool((spec is not None and spec.mutating) or _is_mutating_pending_choice(tool_name, args, ctx_obj))
        if router.force_readonly_remaining and is_eff_mutating:
            return False, json.dumps(
                {"ok": False, "error": "Mutating tools are locked after policy block; clarify or answer directly."},
                ensure_ascii=False,
            )
        if last_step_readonly and is_eff_mutating and not (spec is not None and spec.terminal):
            return False, json.dumps(
                {"ok": False, "error": "Final step reached: non-terminal mutating tools are disabled; reply or submit directly."},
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
        "- NEVER emit XML or DSML tool tags (such as `<｜DSML｜calls>`, `<function_calls>`, or `<tool_call>`); ALWAYS return the JSON object above.\n"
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


def _attach_user_images(messages: list[dict[str, Any]], image_urls: list[str] | None) -> list[dict[str, Any]]:
    """Return a shallow copy of messages with image_url parts attached to the initial user turn."""
    urls = [str(u).strip() for u in (image_urls or ()) if str(u or "").strip()]
    if not urls:
        return messages
    out: list[dict[str, Any]] = []
    attached = False
    for msg in messages:
        if not attached and isinstance(msg, dict) and msg.get("role") == "user" and isinstance(msg.get("content"), str):
            parts: list[dict[str, Any]] = [{"type": "text", "text": msg["content"]}]
            for url in urls:
                parts.append({"type": "image_url", "image_url": {"url": url}})
            out.append({**msg, "content": parts})
            attached = True
        else:
            out.append(msg)
    return out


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
    dsh_telemetry: dict[str, Any] = field(default_factory=dict)


class NativeToolLoopBackend:
    """Unified tool loop running over Veeco provider APIs (`native_tools`) or CLI/JSON (`json_actions`)."""

    def __init__(
        self,
        *,
        provider_cfg: dict[str, Any] | None = None,
        fallback_invoke: Callable[[list[dict[str, Any]], int], tuple[str, dict[str, Any]]] | None = None,
        policy: HostPolicyMiddleware | None = None,
        dsh_config: Any | None = None,
    ):
        self.provider_cfg = provider_cfg
        self.fallback_invoke = fallback_invoke
        self.dsh_config = dsh_config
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
        dsh_config: Any | None = None,
        on_batch_rollback: Callable[[str], None] | None = None,
        user_image_urls: list[str] | None = None,
    ) -> LoopResult:
        b = budget or TurnBudget()
        dsh = dsh_config if dsh_config is not None else self.dsh_config
        use_native = provider_supports_native_tools(self.provider_cfg)
        transport = "native_tools" if use_native else "json_actions"
        model_name = str((self.provider_cfg or {}).get("model") or "")

        # Keep system prompt and tools STATIC across all steps for KV-cache prefix stability,
        # and never drop terminal=True tools on last step or force_readonly_remaining.
        static_specs = router.visible_specs(allowed_tools, readonly_only=False)
        effective_allowed = set(allowed_tools)
        spill_enabled = bool(
            dsh is not None
            and (
                getattr(dsh, "enable_spill_tool", False)
                or getattr(getattr(dsh, "spill_policy", None), "enable_spill_tool", False)
            )
        )
        if (
            spill_enabled
            and getattr(dsh, "spill_policy", None) is not None
            and getattr(dsh, "spill_store", None) is not None
            and "read_spill_slice" not in {s.name for s in static_specs}
        ):
            from . import dsh_guards

            static_specs = [*static_specs, dsh_guards.make_read_spill_slice_spec()]
            effective_allowed.add("read_spill_slice")

        if dsh is not None and getattr(dsh, "repeat_reminder", None) is not None:
            dsh.repeat_reminder.on_user_turn()

        if use_native:
            convo: list[dict[str, Any]] = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_payload},
            ]
        else:
            static_sys = system_prompt + _build_json_actions_instruction(static_specs)
            convo = [
                {"role": "system", "content": static_sys},
                {"role": "user", "content": user_payload},
            ]

        answer = ""
        ro_notice_sent = False
        last_step_notice_sent = False
        parallel_batches = 0
        staged_commit = None
        if dsh is not None and getattr(dsh, "enable_staged_terminal_commit", False):
            from . import dsh_guards

            staged_commit = dsh_guards.StagedToolCommit()
        monotonic_denied: list[dict[str, Any]] = []

        def _dsh_meta() -> dict[str, Any]:
            if dsh is None:
                return {}
            rep = getattr(dsh, "repeat_reminder", None)
            sp = getattr(dsh, "spill_policy", None)
            pr = getattr(dsh, "result_pruner", None)
            tg = getattr(dsh, "timeout_guard", None)
            cp = getattr(dsh, "compactor", None)
            tc = getattr(dsh, "time_context", None)
            return {
                "repeat_triggers": list(rep.triggers) if rep is not None else [],
                "spills": list(sp.spills) if sp is not None else [],
                "prunes": [
                    {
                        "pruned_indices": r.pruned_indices,
                        "chars_removed": r.chars_removed,
                        "estimated_tokens_saved": r.estimated_tokens_saved,
                        "prefix_mutated": r.prefix_mutated,
                    }
                    for r in (pr.history if pr is not None else [])
                ],
                "timeouts": list(tg.timeouts) if tg is not None else [],
                "parallel_batches": parallel_batches,
                "compactions": list(cp.history) if cp is not None else [],
                "replace_generation": (cp.replace_generation if cp is not None else 0),
                "time_deltas": list(tc.emissions) if tc is not None else [],
                "staged_commits": list(staged_commit.committed_records) if staged_commit is not None else [],
                "rolled_back_commits": list(staged_commit.rolled_back_records) if staged_commit is not None else [],
                "monotonic_denied": list(monotonic_denied),
            }

        def _sanitize_tool_result(res: dict[str, Any]) -> dict[str, Any]:
            if not isinstance(res, dict):
                return {"ok": False, "error": "invalid_tool_result"}
            if "_on_commit" not in res and "_staged_payload" not in res:
                return res
            return {k: v for k, v in res.items() if k not in ("_on_commit", "_staged_payload")}

        def _exec_one(tname: str, parsed_args: dict[str, Any]) -> dict[str, Any]:
            if (
                tname == "read_spill_slice"
                and dsh is not None
                and getattr(dsh, "spill_store", None) is not None
                and router.spec_for("read_spill_slice") is None
            ):
                return dsh.spill_store.read_slice(
                    str(parsed_args.get("locator") or ""),
                    offset_chars=int(parsed_args.get("offset_chars") or 0),
                    limit_chars=int(parsed_args.get("limit_chars") or 4000),
                    query=str(parsed_args.get("query") or ""),
                )
            tg = getattr(dsh, "timeout_guard", None) if dsh is not None else None
            if tg is not None:
                try:
                    return tg.execute(tname, lambda: execute_tool(tname, parsed_args))
                except Exception as exc:
                    return {"ok": False, "isError": True, "error": {"code": "TOOL_ERROR", "message": str(exc)}}
            return execute_tool(tname, parsed_args)

        def _format_tool_content(tname: str, tc_id: str, res: dict[str, Any]) -> str:
            raw_json = json.dumps(_sanitize_tool_result(res), ensure_ascii=False)
            if dsh is None or not spill_enabled:
                return raw_json
            sp = getattr(dsh, "spill_policy", None)
            st = getattr(dsh, "spill_store", None)
            if sp is not None and st is not None:
                outcome = sp.maybe_spill(
                    st,
                    session_id=str(getattr(dsh, "session_id", "default") or "default"),
                    tool_name=tname,
                    call_id=tc_id,
                    content=raw_json,
                )
                return outcome.content
            return raw_json

        def _is_parallel_safe(tname: str) -> bool:
            if dsh is None or not getattr(dsh, "enable_parallel_reads", False):
                return False
            spec = router.spec_for(tname)
            if spec is not None and (spec.terminal or spec.mutating):
                return False
            if tname == "read_spill_slice":
                return True
            if tname in (getattr(dsh, "concurrency_safe_tools", None) or ()):
                return True
            return bool(spec is not None and spec.concurrency_safe and not spec.mutating)

        def _try_compact_prefix(t_to: int) -> bool:
            cp = getattr(dsh, "compactor", None) if dsh is not None else None
            if cp is None:
                return False
            rng = cp.select_compactable_range(convo)
            if not rng.can_compact:
                return False
            cur_sys = str((convo[0] if convo and convo[0].get("role") == "system" else {}).get("content") or system_prompt)
            req = cp.build_compaction_request(
                convo,
                system_prompt=cur_sys,
                tools=(static_specs if use_native else ()),
                compact_range=rng,
            )
            summary_txt = ""
            compact_fn = getattr(dsh, "compact_fn", None)
            try:
                if compact_fn is not None:
                    summary_txt = str(compact_fn(req) or "")
                elif use_native and self.provider_cfg is not None:
                    b.calls += 1
                    c_msg, c_usage = self._call_provider_with_tools(
                        req["messages"], static_specs, t_to, effort=b.effort, max_tokens=min(1024, b.max_tokens)
                    )
                    b.record_usage(c_usage)
                    summary_txt = str((c_msg or {}).get("content") or "")
                elif self.fallback_invoke is not None:
                    b.calls += 1
                    raw_c, c_usage = self.fallback_invoke(req["messages"], t_to)
                    b.record_usage(c_usage)
                    summary_txt = str(raw_c or "")
            except Exception:
                return False
            outcome = cp.commit_compaction(convo, rng, summary_txt)
            if outcome.committed:
                convo[:] = outcome.messages
                return True
            return False

        def _is_overflow_err(exc: Exception) -> bool:
            low = str(exc or "").lower()
            return any(k in low for k in ("context length", "context_length", "too many tokens", "maximum context", "token limit", "prompt is too long"))

        def _run_batch_slots(authorized_slots: list[dict[str, Any]], batch_deny: Any) -> dict[int, dict[str, Any]]:
            exec_indices = [i for i, sl in enumerate(authorized_slots) if sl["ok_pol"]]
            exec_results: dict[int, dict[str, Any]] = {}
            batch_same_tool: dict[str, int] = {"name": "", "count": 0}

            def _exec_slot(i: int) -> dict[str, Any]:
                sl = authorized_slots[i]
                tname = sl["tname"]
                tc_id = sl["tc_id"]
                spec = router.spec_for(tname)
                allow_sibling = bool(
                    spec is not None
                    and spec.allow_batch_same_tool
                    and batch_same_tool["name"] == tname
                    and batch_same_tool["count"] < 4
                )
                if batch_deny is not None and not (
                    (spec is not None and spec.allow_after_terminal) or allow_sibling
                ):
                    ok_m, deny_msg = batch_deny.check(tname, tc_id)
                    if not ok_m:
                        sl["denied_monotonic"] = True
                        return extract_json_loose(deny_msg) or {"ok": False, "isError": True, "error": deny_msg}
                res_val = _exec_one(tname, sl["args"])
                if spec is not None and spec.terminal and isinstance(res_val, dict):
                    is_err_now = res_val.get("isError") is True or res_val.get("ok") is False or not res_val.get("accepted", True)
                    if not is_err_now:
                        if spec.allow_batch_same_tool:
                            if not batch_same_tool["name"]:
                                batch_same_tool["name"] = tname
                            if batch_same_tool["name"] == tname:
                                batch_same_tool["count"] += 1
                        if staged_commit is not None:
                            staged_commit.stage(tc_id, tname, res_val.get("_staged_payload", res_val))
                        if batch_deny is not None:
                            batch_deny.trip(f"terminal tool `{tname}` already staged")
                return res_val

            if (
                dsh is not None
                and getattr(dsh, "enable_parallel_reads", False)
                and len(exec_indices) > 1
                and any(_is_parallel_safe(authorized_slots[i]["tname"]) for i in exec_indices)
            ):
                from . import dsh_guards

                nonlocal parallel_batches
                parallel_batches += 1
                batch_out = dsh_guards.execute_tool_batch(
                    exec_indices,
                    is_concurrency_safe=lambda i: _is_parallel_safe(authorized_slots[i]["tname"]),
                    execute_fn=_exec_slot,
                    max_parallel=int(getattr(dsh, "max_parallel_tools", 8) or 8),
                )
                for i, res_val in zip(exec_indices, batch_out):
                    exec_results[i] = res_val
            else:
                for i in exec_indices:
                    exec_results[i] = _exec_slot(i)
            return exec_results

        for step in range(max(1, b.max_steps)):
            if step > 0 and on_batch_rollback is not None:
                on_batch_rollback("*")
            rem = b.remaining_seconds()
            if rem < 1.5:
                return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=True, dsh_telemetry=_dsh_meta())
            is_last_step = step == b.max_steps - 1
            last_step_ro = bool(is_last_step and step > 0)
            tail_notices: list[str] = []
            if router.force_readonly_remaining and not ro_notice_sent:
                tail_notices.append(
                    "[Runtime Notice] Mutating tools are now disabled after policy block. Clarify with the user or answer directly."
                )
                ro_notice_sent = True
            if last_step_ro and not last_step_notice_sent:
                tail_notices.append(
                    "[Runtime Notice] Final step reached: non-terminal mutating tools are disabled. Summarize your findings or call a terminal submission tool."
                )
                last_step_notice_sent = True
            if dsh is not None and getattr(dsh, "time_context", None) is not None:
                t_delta = dsh.time_context.maybe_emit(client_timezones=getattr(dsh, "client_timezones", None))
                if t_delta is not None:
                    tail_notices.append(t_delta.text)
            if tail_notices:
                convo.append({"role": "user", "content": "\n".join(tail_notices)})

            if dsh is not None and getattr(dsh, "result_pruner", None) is not None:
                dsh.result_pruner.prune_messages(
                    convo,
                    keep_recent_tool_messages=int(getattr(dsh, "prune_keep_recent", 0) or 0),
                )

            t_timeout = min(int(b.per_call_timeout), max(5, int(rem)))
            if dsh is not None and getattr(dsh, "compactor", None) is not None and int(getattr(dsh, "compact_trigger_tokens", 0) or 0) > 0:
                from . import dsh_guards

                if dsh_guards.estimate_messages_tokens(convo) >= int(dsh.compact_trigger_tokens):
                    _try_compact_prefix(t_timeout)

            b.calls += 1
            if use_native:
                try:
                    msg, usage = self._call_provider_with_tools(
                        _attach_user_images(convo, user_image_urls),
                        static_specs,
                        t_timeout,
                        effort=b.effort,
                        max_tokens=b.max_tokens,
                    )
                except Exception as exc:
                    cp = getattr(dsh, "compactor", None) if dsh is not None else None
                    if cp is not None and _is_overflow_err(exc):
                        prev_gen = cp.replace_generation
                        _try_compact_prefix(t_timeout)
                        if cp.should_retry_after_overflow(prev_gen):
                            try:
                                b.calls += 1
                                msg, usage = self._call_provider_with_tools(
                                    _attach_user_images(convo, user_image_urls),
                                    static_specs,
                                    t_timeout,
                                    effort=b.effort,
                                    max_tokens=b.max_tokens,
                                )
                            except Exception as exc2:
                                is_to2 = "timed out" in str(exc2).lower() or "timeout" in str(exc2).lower()
                                return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=is_to2, error=str(exc2), dsh_telemetry=_dsh_meta())
                        else:
                            return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=False, error=str(exc), dsh_telemetry=_dsh_meta())
                    else:
                        is_to = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
                        return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=is_to, error=str(exc), dsh_telemetry=_dsh_meta())
                b.record_usage(usage)
                reg_names = {s.name for s in static_specs}
                reg_schemas = {s.name: s.parameters for s in static_specs}
                tcs = list(msg.get("tool_calls") or [])
                raw_msg_content = str(msg.get("content") or "")
                pre_saw_inline = bool(msg.get("_saw_inline_tool_markup"))
                if "_saw_inline_tool_markup" in msg:
                    msg = {k: v for k, v in msg.items() if k != "_saw_inline_tool_markup"}
                saw_inline_native = pre_saw_inline
                if not tcs and has_inline_tool_markup(raw_msg_content):
                    in_calls, cleaned_native, saw_inline_native = parse_inline_tool_calls(
                        raw_msg_content, allowed_names=reg_names, param_schemas=reg_schemas
                    )
                    if in_calls:
                        tcs = [
                            {
                                "id": f"call_in_{b.calls}_{i}",
                                "type": "function",
                                "function": {
                                    "name": c["name"],
                                    "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                                },
                            }
                            for i, c in enumerate(in_calls)
                        ]
                        msg = {
                            k: v
                            for k, v in msg.items()
                            if k not in ("_anthropic_raw_blocks", "_gemini_raw_parts")
                        }
                        msg["content"] = cleaned_native
                        msg["tool_calls"] = tcs
                    elif saw_inline_native:
                        msg = {**msg, "content": cleaned_native}
                # Preserve exact assistant message (including _gemini_raw_parts / _anthropic_raw_blocks when native)
                convo.append(msg)
                if not tcs:
                    answer = strip_inline_tool_markup(str(msg.get("content") or "")).strip()
                    if saw_inline_native and step < b.max_steps - 1:
                        convo.append(
                            {
                                "role": "user",
                                "content": "[Runtime Notice] Your previous turn emitted malformed or unclosed XML/DSML tool markup without a valid registered tool call. Invoke a registered tool properly or reply directly to the user in plain text without XML/DSML tags.",
                            }
                        )
                        continue
                    has_thought_only = bool(
                        not answer
                        and any(
                            isinstance(p, dict) and p.get("thought")
                            for p in (msg.get("_gemini_raw_parts") or ())
                        )
                    )
                    if has_thought_only and step < b.max_steps - 1:
                        convo.append(
                            {
                                "role": "user",
                                "content": "[Runtime Notice] Your previous turn emitted only internal reasoning without a visible user reply. Reply concisely to the user now.",
                            }
                        )
                        continue
                    break

                # Phase 1: parse & authorize in model order
                authorized_slots: list[dict[str, Any]] = []
                round_auth = getattr(dsh, "round_authority", None) if dsh is not None else None
                auth_scope = str(getattr(dsh, "authority_scope", "direct_human") or "direct_human") if dsh is not None else "direct_human"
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
                        tname,
                        parsed_args,
                        ctx_obj,
                        router,
                        b,
                        allowed_tools=effective_allowed,
                        last_step_readonly=last_step_ro,
                        round_authority=round_auth,
                        authority_scope=auth_scope,
                    )
                    authorized_slots.append(
                        {
                            "tname": tname,
                            "tc_id": tc_id,
                            "args": parsed_args,
                            "ok_pol": ok_pol,
                            "blk_msg": blk_msg,
                            "denied_monotonic": False,
                        }
                    )

                # Phase 2: execute (with contiguous parallel read batching & monotonic terminal deny guard)
                batch_deny = None
                if dsh is not None and getattr(dsh, "enable_staged_terminal_commit", False):
                    from . import dsh_guards

                    batch_deny = dsh_guards.MonotonicDenyGuard()
                exec_results = _run_batch_slots(authorized_slots, batch_deny)
                if batch_deny is not None and batch_deny.rejected_calls:
                    monotonic_denied.extend(batch_deny.rejected_calls)

                # All-or-nothing atomicity for multi-call allow_batch_same_tool steps
                rolled_back_tools: set[str] = set()
                by_batch_tool: dict[str, list[int]] = {}
                for idx_s, sl_s in enumerate(authorized_slots):
                    sp_s = router.spec_for(sl_s["tname"])
                    if sp_s is not None and sp_s.allow_batch_same_tool:
                        by_batch_tool.setdefault(sl_s["tname"], []).append(idx_s)
                for b_tname, b_idxs in by_batch_tool.items():
                    if len(b_idxs) > 1:
                        any_fail = False
                        for b_i in b_idxs:
                            b_sl = authorized_slots[b_i]
                            if not b_sl["ok_pol"] or b_sl.get("denied_monotonic"):
                                any_fail = True
                                break
                            b_res = exec_results.get(b_i)
                            if not isinstance(b_res, dict) or b_res.get("isError") is True or b_res.get("ok") is False or not b_res.get("accepted", True):
                                any_fail = True
                                break
                        if any_fail:
                            rolled_back_tools.add(b_tname)
                            if staged_commit is not None:
                                for b_i in b_idxs:
                                    b_tc = authorized_slots[b_i]["tc_id"]
                                    if staged_commit.is_staged(b_tc):
                                        staged_commit.commit(b_tc, is_error=True)
                            if on_batch_rollback is not None:
                                on_batch_rollback(b_tname)

                # Phase 3: commit tool messages, two-phase terminal commit, & advisory repeat reminders in exact model order
                repeat_notes: list[str] = []
                rep_guard = getattr(dsh, "repeat_reminder", None) if dsh is not None else None
                post_hook = getattr(dsh, "post_tool_hook", None) if dsh is not None else None
                terminal_exit_answer: str | None = None
                for i, sl in enumerate(authorized_slots):
                    tname = sl["tname"]
                    tc_id = sl["tc_id"]
                    parsed_args = sl["args"]
                    if not sl["ok_pol"]:
                        blk_obj = extract_json_loose(sl["blk_msg"]) or {"error": sl["blk_msg"]}
                        router.tool_events.append({"tool": tname, "args": parsed_args, "blocked": True, "result": blk_obj})
                        convo.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "name": tname,
                                "content": sl["blk_msg"],
                            }
                        )
                        if rep_guard is not None:
                            n = rep_guard.observe(tname, parsed_args, is_error=True)
                            if n is not None:
                                repeat_notes.append(n.text)
                        continue
                    res = exec_results[i]
                    is_err = isinstance(res, dict) and (res.get("isError") is True or res.get("ok") is False)
                    if tname in rolled_back_tools and not is_err:
                        res = {**res, "ok": False, "rolled_back_with_batch": True, "note": "Sibling call in multi-task batch failed policy/validation; entire batch rolled back. Resolve conflict or clarify with user."}
                        is_err = True
                    if not is_err and post_hook is not None and not sl.get("denied_monotonic"):
                        try:
                            hook_ok = bool(post_hook(tname, parsed_args, res))
                        except Exception:
                            hook_ok = False
                        if not hook_ok:
                            is_err = True
                            res = {**res, "ok": False, "isError": True, "hook_rejected": True}
                    clean_res = _sanitize_tool_result(res)
                    router.tool_events.append({"tool": tname, "args": parsed_args, "result": clean_res, **({"denied_monotonic": True} if sl.get("denied_monotonic") else {})})
                    convo.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "name": tname,
                            "content": _format_tool_content(tname, tc_id, res),
                        }
                    )
                    if rep_guard is not None:
                        n = rep_guard.observe(tname, parsed_args, is_error=bool(is_err))
                        if n is not None:
                            repeat_notes.append(n.text)
                    spec = router.spec_for(tname)
                    if spec is not None and spec.terminal and not sl.get("denied_monotonic") and tname not in rolled_back_tools:
                        if staged_commit is not None and staged_commit.is_staged(tc_id):
                            on_c = res.get("_on_commit") if callable(res.get("_on_commit")) else None
                            committed = staged_commit.commit(tc_id, is_error=bool(is_err), on_commit=on_c)
                        else:
                            committed = bool(not is_err and isinstance(res, dict) and res.get("ok") and res.get("accepted", True))
                        if committed:
                            terminal_exit_answer = strip_inline_tool_markup(
                                str(res.get("reply") or msg.get("content") or answer)
                            ).strip()
                if terminal_exit_answer is not None:
                    answer = terminal_exit_answer
                    return LoopResult(answer, b, router.tool_events, transport, model_name, dsh_telemetry=_dsh_meta())
                if repeat_notes:
                    convo.append({"role": "user", "content": "\n\n".join(repeat_notes)})
            else:
                if self.fallback_invoke is None and self.provider_cfg is None:
                    return LoopResult("", b, router.tool_events, transport, model_name, error="no_transport", dsh_telemetry=_dsh_meta())
                try:
                    if self.fallback_invoke is not None:
                        raw_txt, usage = self.fallback_invoke(convo, t_timeout)
                    else:
                        msg, usage = self._call_provider_no_tools(
                            _attach_user_images(convo, user_image_urls), t_timeout
                        )
                        raw_txt = str(msg.get("content") or "")
                except Exception as exc:
                    cp = getattr(dsh, "compactor", None) if dsh is not None else None
                    if cp is not None and _is_overflow_err(exc):
                        prev_gen = cp.replace_generation
                        _try_compact_prefix(t_timeout)
                        if cp.should_retry_after_overflow(prev_gen):
                            try:
                                b.calls += 1
                                if self.fallback_invoke is not None:
                                    raw_txt, usage = self.fallback_invoke(convo, t_timeout)
                                else:
                                    msg, usage = self._call_provider_no_tools(
                                        _attach_user_images(convo, user_image_urls), t_timeout
                                    )
                                    raw_txt = str(msg.get("content") or "")
                            except Exception as exc2:
                                is_to2 = "timed out" in str(exc2).lower() or "timeout" in str(exc2).lower()
                                return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=is_to2, error=str(exc2), dsh_telemetry=_dsh_meta())
                        else:
                            return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=False, error=str(exc), dsh_telemetry=_dsh_meta())
                    else:
                        is_to = "timed out" in str(exc).lower() or "timeout" in str(exc).lower()
                        return LoopResult(answer, b, router.tool_events, transport, model_name, timed_out=is_to, error=str(exc), dsh_telemetry=_dsh_meta())
                b.record_usage(usage)
                reg_names_cli = {s.name for s in static_specs}
                reg_schemas_cli = {s.name: s.parameters for s in static_specs}
                obj = _extract_action_json_safe(raw_txt)
                if (
                    obj
                    and not any(k in obj for k in ("tool_calls", "final_answer", "operation", "milestones"))
                    and str(obj.get("name") or "").strip() in reg_names_cli
                    and isinstance(obj.get("arguments", {}), dict)
                ):
                    obj = {
                        "tool_calls": [
                            {
                                "name": str(obj["name"]).strip(),
                                "arguments": obj.get("arguments") or {},
                            }
                        ],
                        "final_answer": "",
                    }
                has_envelope = bool(
                    obj and any(k in obj for k in ("tool_calls", "final_answer", "operation", "milestones"))
                )
                if not has_envelope:
                    in_calls_cli, cleaned_cli, saw_markup_cli = parse_inline_tool_calls(
                        raw_txt, allowed_names=reg_names_cli, param_schemas=reg_schemas_cli
                    )
                    if in_calls_cli:
                        obj = {"tool_calls": in_calls_cli, "final_answer": cleaned_cli}
                        has_envelope = True
                    elif saw_markup_cli:
                        b.parse_errors += 1
                        convo.append({"role": "assistant", "content": (cleaned_cli or "[malformed_tool_markup]")[:500]})
                        convo.append(
                            {
                                "role": "user",
                                "content": "Observation: Malformed or unregistered XML/DSML tool markup. Do NOT emit DSML or XML tags; return valid JSON matching {\"tool_calls\": [...], \"final_answer\": \"...\"}.",
                            }
                        )
                        continue
                if not has_envelope:
                    b.parse_errors += 1
                    plain = strip_inline_tool_markup(str(raw_txt or "")).strip()
                    if plain and not plain.startswith("{") and not plain.startswith("```"):
                        answer = plain
                        break
                    convo.append({"role": "assistant", "content": plain[:500]})
                    convo.append({"role": "user", "content": "Observation: Invalid JSON. Return valid JSON matching the schema."})
                    continue
                tcs = obj.get("tool_calls") or []
                if (not isinstance(tcs, list) or not tcs) and isinstance(obj.get("final_answer"), str):
                    fa_raw = obj["final_answer"]
                    if has_inline_tool_markup(fa_raw):
                        fa_calls, fa_clean, fa_saw = parse_inline_tool_calls(
                            fa_raw, allowed_names=reg_names_cli, param_schemas=reg_schemas_cli
                        )
                        if fa_calls:
                            obj = {**obj, "tool_calls": fa_calls, "final_answer": fa_clean}
                            tcs = fa_calls
                        elif fa_saw:
                            obj = {**obj, "final_answer": fa_clean}
                if not isinstance(tcs, list) or not tcs:
                    fa = strip_inline_tool_markup(str(obj.get("final_answer") or "")).strip()
                    if not fa and ("operation" in obj or "milestones" in obj):
                        answer = json.dumps(obj, ensure_ascii=False)
                        break
                    # Anti-JSON-echo guard: never echo raw protocol JSON to user
                    if fa.startswith("{") and ("tool_calls" in fa or "final_answer" in fa):
                        fa = ""
                    answer = fa
                    break
                convo.append({"role": "assistant", "content": json.dumps(obj, ensure_ascii=False)})
                authorized_slots_cli: list[dict[str, Any]] = []
                round_auth = getattr(dsh, "round_authority", None) if dsh is not None else None
                auth_scope = str(getattr(dsh, "authority_scope", "direct_human") or "direct_human") if dsh is not None else "direct_human"
                for idx, tc in enumerate(tcs[:6]):
                    if not isinstance(tc, dict):
                        continue
                    tname = str(tc.get("name") or "").strip()
                    tc_id = f"cli_{b.calls}_{idx}"
                    parsed_args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {}
                    ok_pol, blk_msg = self.policy.authorize(
                        tname,
                        parsed_args,
                        ctx_obj,
                        router,
                        b,
                        allowed_tools=effective_allowed,
                        last_step_readonly=last_step_ro,
                        round_authority=round_auth,
                        authority_scope=auth_scope,
                    )
                    authorized_slots_cli.append(
                        {
                            "tname": tname,
                            "tc_id": tc_id,
                            "args": parsed_args,
                            "ok_pol": ok_pol,
                            "blk_msg": blk_msg,
                            "denied_monotonic": False,
                        }
                    )
                batch_deny_cli = None
                if dsh is not None and getattr(dsh, "enable_staged_terminal_commit", False):
                    from . import dsh_guards

                    batch_deny_cli = dsh_guards.MonotonicDenyGuard()
                exec_results_cli = _run_batch_slots(authorized_slots_cli, batch_deny_cli)
                if batch_deny_cli is not None and batch_deny_cli.rejected_calls:
                    monotonic_denied.extend(batch_deny_cli.rejected_calls)

                rolled_back_cli: set[str] = set()
                by_batch_cli: dict[str, list[int]] = {}
                for idx_c, sl_c in enumerate(authorized_slots_cli):
                    sp_c = router.spec_for(sl_c["tname"])
                    if sp_c is not None and sp_c.allow_batch_same_tool:
                        by_batch_cli.setdefault(sl_c["tname"], []).append(idx_c)
                for b_tname, b_idxs in by_batch_cli.items():
                    if len(b_idxs) > 1:
                        any_fail_c = False
                        for b_i in b_idxs:
                            b_sl = authorized_slots_cli[b_i]
                            if not b_sl["ok_pol"] or b_sl.get("denied_monotonic"):
                                any_fail_c = True
                                break
                            b_res = exec_results_cli.get(b_i)
                            if not isinstance(b_res, dict) or b_res.get("isError") is True or b_res.get("ok") is False or not b_res.get("accepted", True):
                                any_fail_c = True
                                break
                        if any_fail_c:
                            rolled_back_cli.add(b_tname)
                            if staged_commit is not None:
                                for b_i in b_idxs:
                                    b_tc = authorized_slots_cli[b_i]["tc_id"]
                                    if staged_commit.is_staged(b_tc):
                                        staged_commit.commit(b_tc, is_error=True)
                            if on_batch_rollback is not None:
                                on_batch_rollback(b_tname)

                obs_lines: list[dict[str, Any]] = []
                repeat_notes_cli: list[str] = []
                rep_guard = getattr(dsh, "repeat_reminder", None) if dsh is not None else None
                post_hook = getattr(dsh, "post_tool_hook", None) if dsh is not None else None
                terminal_exit_cli: str | None = None
                for i, sl in enumerate(authorized_slots_cli):
                    tname = sl["tname"]
                    tc_id = sl["tc_id"]
                    parsed_args = sl["args"]
                    if not sl["ok_pol"]:
                        blk_obj = extract_json_loose(sl["blk_msg"]) or {"error": sl["blk_msg"]}
                        router.tool_events.append({"tool": tname, "args": parsed_args, "blocked": True, "result": blk_obj})
                        obs_lines.append({"tool": tname, "result": blk_obj})
                        if rep_guard is not None:
                            n = rep_guard.observe(tname, parsed_args, is_error=True)
                            if n is not None:
                                repeat_notes_cli.append(n.text)
                        continue
                    res = exec_results_cli[i]
                    is_err = isinstance(res, dict) and (res.get("isError") is True or res.get("ok") is False)
                    if tname in rolled_back_cli and not is_err:
                        res = {**res, "ok": False, "rolled_back_with_batch": True, "note": "Sibling call in multi-task batch failed policy/validation; entire batch rolled back. Resolve conflict or clarify with user."}
                        is_err = True
                    if not is_err and post_hook is not None and not sl.get("denied_monotonic"):
                        try:
                            hook_ok = bool(post_hook(tname, parsed_args, res))
                        except Exception:
                            hook_ok = False
                        if not hook_ok:
                            is_err = True
                            res = {**res, "ok": False, "isError": True, "hook_rejected": True}
                    clean_res = _sanitize_tool_result(res)
                    router.tool_events.append({"tool": tname, "args": parsed_args, "result": clean_res, **({"denied_monotonic": True} if sl.get("denied_monotonic") else {})})
                    obs_payload = clean_res
                    if spill_enabled and dsh is not None and getattr(dsh, "spill_policy", None) is not None and getattr(dsh, "spill_store", None) is not None:
                        formatted = _format_tool_content(tname, tc_id, res)
                        if formatted != json.dumps(clean_res, ensure_ascii=False):
                            obs_payload = {"spilled_preview": formatted}
                    obs_lines.append({"tool": tname, "result": obs_payload})
                    if rep_guard is not None:
                        n = rep_guard.observe(tname, parsed_args, is_error=bool(is_err))
                        if n is not None:
                            repeat_notes_cli.append(n.text)
                    spec = router.spec_for(tname)
                    if spec is not None and spec.terminal and not sl.get("denied_monotonic") and tname not in rolled_back_cli:
                        if staged_commit is not None and staged_commit.is_staged(tc_id):
                            on_c = res.get("_on_commit") if callable(res.get("_on_commit")) else None
                            committed = staged_commit.commit(tc_id, is_error=bool(is_err), on_commit=on_c)
                        else:
                            committed = bool(not is_err and isinstance(res, dict) and res.get("ok") and res.get("accepted", True))
                        if committed:
                            terminal_exit_cli = strip_inline_tool_markup(
                                str(res.get("reply") or obj.get("final_answer") or answer)
                            ).strip()
                if terminal_exit_cli is not None:
                    answer = terminal_exit_cli
                    return LoopResult(answer, b, router.tool_events, transport, model_name, dsh_telemetry=_dsh_meta())
                obs_msg = "Observations:\n" + json.dumps(obs_lines, ensure_ascii=False)
                if repeat_notes_cli:
                    obs_msg += "\n\n" + "\n\n".join(repeat_notes_cli)
                convo.append({"role": "user", "content": obs_msg})
        return LoopResult(strip_inline_tool_markup(answer).strip(), b, router.tool_events, transport, model_name, dsh_telemetry=_dsh_meta())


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
