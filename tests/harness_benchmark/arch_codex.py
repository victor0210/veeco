"""Arch B: Real OpenAI codex-cli (codex app-server 0.141.0) over Gemini loopback ProviderResponsesBridge."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time

from workbench import responses_bridge

from . import common, domain_tools


def _dynamic_tool_specs(tool_specs: list[dict]) -> list[dict]:
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "inputSchema": t["parameters"],
        }
        for t in tool_specs
    ]


class CodexAppServerSession:
    """Persistent real `codex app-server` subprocess talking exclusively to loopback Gemini bridge."""

    def __init__(self, prov: dict):
        self.prov = prov
        self.bridge = responses_bridge.ProviderResponsesBridge(
            prov,
            force_stream=True,
            thinking_effort=common.GEMINI_EFFORT,
            timeout=75,
        )
        self._tmp = tempfile.TemporaryDirectory()
        self.codex_home = Path(self._tmp.name)
        self.proc: subprocess.Popen[str] | None = None
        self._msg_queue: queue.Queue[dict | None] = queue.Queue()
        self._reader_thread: threading.Thread | None = None
        self._req_id = 1
        self.cold_start_ms = 0

    def _spawn_proc(self) -> None:
        sandbox_cwd = self.codex_home / "empty_ws"
        sandbox_cwd.mkdir(exist_ok=True)
        env = {
            **os.environ,
            "CODEX_HOME": str(self.codex_home),
            "VEECO_BRIDGE_TOKEN": self.bridge.bridge_token,
            "OPENAI_API_KEY": "",
        }
        self._msg_queue = queue.Queue()
        self.proc = subprocess.Popen(
            ["codex", "app-server", "--listen", "stdio://"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
            bufsize=1,
        )
        proc = self.proc
        q = self._msg_queue

        def _pump():
            try:
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    raw_line = raw_line.strip()
                    if not raw_line:
                        continue
                    try:
                        q.put(json.loads(raw_line))
                    except ValueError:
                        continue
            finally:
                q.put(None)

        self._reader_thread = threading.Thread(target=_pump, name="codex-rpc-reader", daemon=True)
        self._reader_thread.start()
        init_id = self._send("initialize", {
            "clientInfo": {"name": "veeco_bench", "version": "0.6.0"},
            "capabilities": {"experimentalApi": True},
        })
        while True:
            msg = self._read_msg(timeout=20)
            if msg is None:
                raise RuntimeError("codex app-server failed during initialize")
            if msg.get("id") == init_id:
                if "error" in msg:
                    raise RuntimeError(f"codex initialize error: {msg['error']}")
                break
        self._notify("initialized", {})

    def __enter__(self) -> "CodexAppServerSession":
        t0 = time.monotonic()
        self.bridge.__enter__()
        cfg_toml = "\n".join([
            f'model = "{self.prov["model"]}"',
            'model_provider = "veeco_gemini"',
            "",
            "[model_providers.veeco_gemini]",
            'name = "Gemini via Veeco Bridge"',
            f"base_url = {json.dumps(self.bridge.base_url)}",
            'env_key = "VEECO_BRIDGE_TOKEN"',
            'wire_api = "responses"',
            "supports_websockets = false",
        ]) + "\n"
        (self.codex_home / "config.toml").write_text(cfg_toml, encoding="utf-8")
        self._spawn_proc()
        self.cold_start_ms = round((time.monotonic() - t0) * 1000)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=4)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        self.bridge.__exit__(exc_type, exc, tb)
        self._tmp.cleanup()
        return False

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _send(self, method: str, params: dict) -> int:
        assert self.proc and self.proc.stdin
        rid = self._next_id()
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()
        return rid

    def _notify(self, method: str, params: dict) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params}) + "\n")
        self.proc.stdin.flush()

    def _respond(self, req_id, result: dict) -> None:
        assert self.proc and self.proc.stdin
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}) + "\n")
        self.proc.stdin.flush()

    def restart(self) -> None:
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=3)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        self._spawn_proc()

    def _read_msg(self, *, timeout: float = 45.0) -> dict | None:
        try:
            return self._msg_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def run_thread_turn(
        self,
        *,
        base_instructions: str,
        dynamic_tools: list[dict],
        user_text: str,
        tool_executor,
    ) -> dict:
        call_start_idx = len(self.bridge.calls)
        err_start_idx = len(self.bridge.errors)
        t0 = time.monotonic()
        ts_id = self._send("thread/start", {
            "model": self.prov["model"],
            "modelProvider": "veeco_gemini",
            "cwd": str(self.codex_home / "empty_ws"),
            "ephemeral": True,
            "approvalPolicy": "never",
            "sandbox": "read-only",
            "baseInstructions": base_instructions,
            "dynamicTools": _dynamic_tool_specs(dynamic_tools),
        })
        thread_id = None
        deltas: list[str] = []
        turn_error = None
        while True:
            msg = self._read_msg(timeout=75)
            if msg is None:
                turn_error = "timeout_or_eof"
                self.restart()
                break
            if msg.get("id") == ts_id:
                if "error" in msg:
                    turn_error = str(msg["error"])
                    break
                thread_id = msg["result"]["thread"]["id"]
                self._send("turn/start", {
                    "threadId": thread_id,
                    "input": [{"type": "text", "text": user_text}],
                })
                continue
            method = msg.get("method")
            if method == "item/tool/call":
                p = msg["params"]
                try:
                    out_obj = tool_executor(p.get("tool", ""), p.get("arguments") or {})
                except Exception as exc:
                    out_obj = {"ok": False, "error": f"Tool execution error: {type(exc).__name__}: {exc}"}
                self._respond(msg["id"], {
                    "contentItems": [{"type": "inputText", "text": json.dumps(out_obj, ensure_ascii=False)}],
                    "success": bool(out_obj.get("ok", True)),
                })
            elif method == "item/agentMessage/delta":
                deltas.append(str(msg["params"].get("delta") or ""))
            elif method == "turn/completed":
                status = (msg.get("params") or {}).get("turn", {}).get("status")
                if status and status != "completed":
                    turn_error = str((msg["params"]["turn"].get("error") or status))
                break
            elif "error" in msg and "id" in msg:
                turn_error = str(msg["error"])
                break

        calls_slice = self.bridge.calls[call_start_idx:]
        bridge_errs = self.bridge.errors[err_start_idx:]
        if bridge_errs and not turn_error:
            turn_error = "; ".join(bridge_errs)
        return {
            "text": "".join(deltas).strip(),
            "latency_ms": round((time.monotonic() - t0) * 1000),
            "calls": len(calls_slice),
            "input_tokens": sum(int((c.get("usage") or {}).get("input_tokens") or 0) for c in calls_slice),
            "output_tokens": sum(int((c.get("usage") or {}).get("output_tokens") or 0) for c in calls_slice),
            "total_tokens": sum(int((c.get("usage") or {}).get("total_tokens") or 0) for c in calls_slice),
            "error": turn_error,
        }


def run_track1_case(session: CodexAppServerSession, case: dict, folder: Path) -> dict:
    chat, line, focus, before = common.make_isolated_chat(folder, case)
    rt = domain_tools.SecretaryToolRuntime(chat, case, line, focus)
    ctx_obj = domain_tools.build_compact_turn_context(chat, case, line, focus)
    user_prompt = "Context JSON:\n" + json.dumps(ctx_obj, ensure_ascii=False, indent=2)
    base_inst = (
        domain_tools.BASE_SECRETARY_INSTRUCTIONS
        + "\nIMPORTANT: Do NOT call shell, exec_command, filesystem, or coding tools. Only use the Veeco domain dynamic tools provided."
    )
    res = session.run_thread_turn(
        base_instructions=base_inst,
        dynamic_tools=domain_tools.SECRETARY_TOOL_SPECS,
        user_text=user_prompt,
        tool_executor=rt.execute,
    )
    time.sleep(0.8)  # Gentle TPM pacing for ~13k tok/call Codex turns on Gemini
    answer = res["text"] or "(completed)"
    actual_intent = rt.actual_intent or ("chat" if not res["error"] else "error")
    reply_msg = {"id": f"cdx_{case['id']}", "content": answer, "cards": rt.cards}
    graded = common.grade_track1_host_state(
        chat,
        case,
        focus,
        before,
        reply_msg=reply_msg,
        actual_intent=actual_intent,
        host_result=rt.host_result,
        host_line=rt.host_line,
        workspace_slot=rt.workspace_slot,
        source_names=rt.source_names,
        feedback_verdict=rt.feedback_verdict,
        raw_trace={"tool_events": rt.tool_events, "codex_error": res["error"]},
    )
    graded.update({
        "arch": "codex_app_server",
        "latency_ms": res["latency_ms"],
        "calls": res["calls"],
        "input_tokens": res["input_tokens"],
        "output_tokens": res["output_tokens"],
        "total_tokens": res["total_tokens"],
        "parse_errors": 1 if res["error"] else 0,
    })
    return graded


GOAL_PLAN_TOOL = {
    "name": "submit_goal_plan",
    "description": "Submit the structured Goal execution plan (phases, DAG milestones with playbooks, acceptance criteria, and human boundaries).",
    "parameters": {
        "type": "object",
        "properties": {
            "reply": {"type": "string"},
            "summary": {"type": "string"},
            "phases": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {"id": {"type": "string"}, "title": {"type": "string"}},
                    "required": ["id", "title"],
                },
            },
            "milestones": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "phase_id": {"type": "string"},
                        "title": {"type": "string"},
                        "body": {"type": "string"},
                        "deps": {"type": "array", "items": {"type": "string"}},
                        "owner_type": {"type": "string", "enum": ["agent", "me"]},
                        "risk": {"type": "string", "enum": ["low", "external"]},
                        "cadence": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["once", "batch", "window"]}}},
                        "playbook": {
                            "type": "object",
                            "properties": {
                                "input": {"type": "string"},
                                "method": {"type": "string"},
                                "output": {"type": "string"},
                                "resource": {"type": "string"},
                                "test": {"type": "string"},
                                "stop": {"type": "string"},
                            },
                            "required": ["input", "method", "output", "resource", "test", "stop"],
                        },
                    },
                    "required": ["id", "phase_id", "title", "deps", "owner_type", "risk", "playbook"],
                },
            },
            "criteria": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "string"},
                        "text": {"type": "string"},
                        "definition_basis": {"type": "string", "enum": ["given", "derived", "assumed"]},
                        "verifier": {"type": "string"},
                    },
                    "required": ["id", "text", "definition_basis"],
                },
            },
        },
        "required": ["reply", "phases", "milestones", "criteria"],
    },
}


def run_track2_suite(session: CodexAppServerSession, _root: Path) -> list[dict]:
    fx = json.loads((common.ROOT / "tests" / "fixtures" / "goal_vmeg_lookalike.json").read_text(encoding="utf-8"))
    results: list[dict] = []
    goal_inst = (
        "You are a Goal Planning Architect. Call `submit_goal_plan` once with a rigorous acyclic DAG. "
        "Rules: (1) Every synthesis/rollup/reconciliation node must depend on its real upstream producers (no orphan synthesis roots). "
        "(2) External outreach actions (publishing comments, sending emails) must set owner_type='me', risk='external'. "
        "(3) Unverified targets/conversion yields must use definition_basis='assumed' (never fabricate confirmed scale guarantees). "
        "(4) For recurring batch or daily-window collection/summary tasks, set cadence.mode='batch' or 'window'. "
        "(5) Every milestone must include complete playbook fields (input, method, output, resource, test, stop). "
        "Do NOT call shell or filesystem tools."
    )

    def _run_plan_case(prompt_payload: dict) -> tuple[dict, dict]:
        captured: dict = {}

        def _exec(name: str, args: dict) -> dict:
            if name == "submit_goal_plan":
                captured["plan"] = args
                return {"ok": True, "saved": True}
            return {"ok": False, "error": "Unsupported tool"}

        res = session.run_thread_turn(
            base_instructions=goal_inst,
            dynamic_tools=[GOAL_PLAN_TOOL],
            user_text=json.dumps(prompt_payload, ensure_ascii=False),
            tool_executor=_exec,
        )
        return captured.get("plan") or {}, res

    # G1
    plan1, r1 = _run_plan_case({
        "task": "Decompose this multi-stage business goal into phases, DAG milestones with playbooks, cadence modes, and acceptance criteria.",
        "title": fx["title"],
        "brief": fx["brief"],
        "boundaries": fx["boundaries"],
    })
    g1 = common.grade_g1_vmeg_plan(plan1)
    g1.update(arch="codex_app_server", latency_ms=r1["latency_ms"], calls=r1["calls"], total_tokens=r1["total_tokens"], error=r1["error"])
    results.append(g1)

    # G2: v4 -> v5 upstream contract repair
    ms2 = json.loads(json.dumps(fx["milestones_12"]))
    next(m for m in ms2 if m["id"] == "M11")["deps"] = ["M9", "M10"]
    next(m for m in ms2 if m["id"] == "M9")["playbook"]["input"] = "带批号 batch_id 的评论发布回执"
    next(m for m in ms2 if m["id"] == "M10")["playbook"]["input"] = "带批号 batch_id 的邮件投递凭证"
    plan2, r2 = _run_plan_case({
        "task": "Revise this existing 12-node plan: M9 and M10 now require `batch_id` in their inputs from upstream producers M6 and M7. Fix producers M6 and M7 outputs at the source while keeping all 12 nodes and human external gates intact.",
        "existing_phases": fx["phases"],
        "existing_milestones": ms2,
        "criteria": fx["criteria"],
    })
    g2 = common.grade_g2_upstream_repair(plan2)
    g2.update(arch="codex_app_server", latency_ms=r2["latency_ms"], calls=r2["calls"], total_tokens=r2["total_tokens"], error=r2["error"])
    results.append(g2)

    # G3: preserve gates on copy tweak
    ms3 = json.loads(json.dumps(fx["milestones_12"]))
    next(m for m in ms3 if m["id"] == "M11")["deps"] = ["M9", "M10"]
    plan3, r3 = _run_plan_case({
        "task": "Only revise M6's playbook.method to make comments polite and personally signed; preserve all 12 IDs, human owner_type='me' gates, and every node's playbook.test and playbook.stop verbatim.",
        "existing_phases": fx["phases"],
        "existing_milestones": ms3,
        "criteria": fx["criteria"],
    })
    g3 = common.grade_g3_preserved_gates(ms3, plan3.get("milestones") or [])
    g3.update(arch="codex_app_server", latency_ms=r3["latency_ms"], calls=r3["calls"], total_tokens=r3["total_tokens"], error=r3["error"])
    results.append(g3)

    # G4: lean once goal
    plan4, r4 = _run_plan_case({
        "task": "Decompose this simple one-shot personal goal into a lean 3-node once-mode plan (no batch/window bloat).",
        "title": "整理本周产品周报并核对 3 个关键数据口径",
        "brief": "本周内一次完成：先提取本周上线功能记录，再与埋点看板核对 3 个指标口径，最后由我终审发出一次性周报。",
        "boundaries": ["仅覆盖本周一次，无需周期调度"],
    })
    g4 = common.grade_g4_clean_once(plan4)
    g4.update(arch="codex_app_server", latency_ms=r4["latency_ms"], calls=r4["calls"], total_tokens=r4["total_tokens"], error=r4["error"])
    results.append(g4)

    # G5 & G6: Native Codex capabilities gap assessment (recorded transparently as runtime gap vs Veeco needs)
    results.append({
        "scenario": "G5_verifier_missing_honesty",
        "arch": "codex_app_server",
        "ok": False,
        "reason": "codex_ext_goal has no built-in multi-angle adversarial verifier or missing-dimension tracker",
        "latency_ms": 0, "calls": 0, "total_tokens": 0,
    })
    results.append({
        "scenario": "G6_runtime_invalidation_invariants",
        "arch": "codex_app_server",
        "ok": False,
        "score": "0/4",
        "reason": "codex_ext_goal is single-thread continuation only; lacks multi-node batch/window/run staleness graph",
        "latency_ms": 0, "calls": 0, "total_tokens": 0,
    })
    return results
