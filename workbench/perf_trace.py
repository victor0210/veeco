"""Pipeline timing telemetry, historical waterfall reconstruction, and bottleneck diagnostics."""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from .store import now, one, rows, task_params_map, task_phases

TRACE_META_PREFIX = "task_trace:"
MAX_STAGE_RECORDS = 24


def _trace_key(tid: str) -> str:
    return f"{TRACE_META_PREFIX}{str(tid or '').strip()}"


def get_raw_trace(db, tid: str) -> dict:
    clean = str(tid or "").strip()
    if not clean:
        return {"stages": [], "routing": {}}
    row = db.execute("SELECT value FROM meta WHERE key=?", (_trace_key(clean),)).fetchone()
    if not row or not row["value"]:
        return {"stages": [], "routing": {}}
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, dict):
            parsed.setdefault("stages", [])
            parsed.setdefault("routing", {})
            return parsed
    except (ValueError, TypeError):
        pass
    return {"stages": [], "routing": {}}


def _save_raw_trace(db, tid: str, trace: dict) -> None:
    clean = str(tid or "").strip()
    if not clean:
        return
    stages = list(trace.get("stages") or [])[-MAX_STAGE_RECORDS:]
    payload = {
        "version": 1,
        "updated_ms": int(time.time() * 1000),
        "routing": trace.get("routing") or {},
        "stages": stages,
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_trace_key(clean), json.dumps(payload, ensure_ascii=False)),
    )


def record_stage_claim(
    db,
    tid: str,
    *,
    stage: int,
    phase: str,
    runner: str,
    flow: str,
    agent_spec: str,
    reviewer_spec: str,
    exec_mode: str,
    phases: list[str],
    round_no: int = 1,
    claim_prep_ms: int = 0,
    kb_trace: dict | None = None,
    memory_count: int = 0,
    peer_count: int = 0,
    route_reason: str = "",
    model_params: dict | None = None,
    queue_wait_ms: int = 0,
) -> None:
    trace = get_raw_trace(db, tid)
    trace["routing"] = {
        "flow": str(flow or "brief"),
        "agent_spec": str(agent_spec or "auto"),
        "reviewer_spec": str(reviewer_spec or ""),
        "exec_mode": str(exec_mode or "full"),
        "phases": list(phases or []),
        "route_reason": str(route_reason or ""),
        "model_params": dict(model_params or {}),
    }
    stages = list(trace.get("stages") or [])
    entry = {
        "round": max(1, int(round_no or 1)),
        "stage": int(stage or 0),
        "phase": str(phase or ""),
        "runner": str(runner or ""),
        "started_ms": int(time.time() * 1000),
        "finished_ms": 0,
        "queue_wait_ms": max(0, int(queue_wait_ms or 0)),
        "claim_prep_ms": max(0, int(claim_prep_ms or 0)),
        "ttfo_ms": 0,
        "runner_wall_ms": 0,
        "finish_ms": 0,
        "prompt_chars": 0,
        "output_chars": 0,
        "context_breakdown": {},
        "kb_matched": list((kb_trace or {}).get("matched") or []),
        "kb_skipped": list((kb_trace or {}).get("skipped") or []),
        "memory_count": int(memory_count or 0),
        "peer_count": int(peer_count or 0),
        "model": "",
        "effort": "",
        "mcp_isolated": None,
        "exit_code": None,
        "status": "running",
        "error": "",
        "usage": None,
    }
    stages.append(entry)
    trace["stages"] = stages
    _save_raw_trace(db, tid, trace)


def record_stage_exec(
    db,
    tid: str,
    *,
    stage: int,
    round_no: int = 1,
    phase: str = "",
    runner: str = "",
    prompt_chars: int = 0,
    context_breakdown: dict | None = None,
    ttfo_ms: int = 0,
    runner_wall_ms: int = 0,
    finish_ms: int = 0,
    model: str = "",
    effort: str = "",
    transport: str = "",
    session_new_ms: int = 0,
    mcp_isolated: bool | None = None,
    output_chars: int = 0,
    usage: dict | None = None,
    exit_code: int | None = None,
    status: str = "done",
    error: str = "",
) -> None:
    trace = get_raw_trace(db, tid)
    stages = list(trace.get("stages") or [])
    target = None
    for s in reversed(stages):
        if int(s.get("stage", -1)) == int(stage or 0) and int(s.get("round", 1)) == max(1, int(round_no or 1)):
            target = s
            break
    if target is None:
        target = {
            "round": max(1, int(round_no or 1)),
            "stage": int(stage or 0),
            "phase": str(phase or ""),
            "runner": str(runner or ""),
            "started_ms": max(0, int(time.time() * 1000) - max(0, int(runner_wall_ms or 0))),
            "queue_wait_ms": 0,
            "claim_prep_ms": 0,
            "kb_matched": [],
            "kb_skipped": [],
            "memory_count": 0,
            "peer_count": 0,
        }
        stages.append(target)
    target["finished_ms"] = int(time.time() * 1000)
    if phase:
        target["phase"] = str(phase)
    if runner:
        target["runner"] = str(runner)
    target["prompt_chars"] = max(0, int(prompt_chars or target.get("prompt_chars") or 0))
    if context_breakdown:
        target["context_breakdown"] = dict(context_breakdown)
    target["ttfo_ms"] = max(0, int(ttfo_ms or target.get("ttfo_ms") or 0))
    target["runner_wall_ms"] = max(0, int(runner_wall_ms or target.get("runner_wall_ms") or 0))
    target["finish_ms"] = max(0, int(finish_ms or target.get("finish_ms") or 0))
    if model:
        target["model"] = str(model)
    if effort:
        target["effort"] = str(effort)
    if transport:
        target["transport"] = str(transport)
    if session_new_ms:
        target["session_new_ms"] = max(0, int(session_new_ms))
    if mcp_isolated is not None:
        target["mcp_isolated"] = bool(mcp_isolated)
    target["output_chars"] = max(0, int(output_chars or 0))
    if usage:
        target["usage"] = usage
    if exit_code is not None:
        target["exit_code"] = int(exit_code)
    target["status"] = str(status or "done")
    target["error"] = str(error or "")[:240]
    trace["stages"] = stages
    _save_raw_trace(db, tid, trace)


def mark_running_interrupted(db, tid: str, *, status: str = "interrupted", reason: str = "") -> None:
    """Close any open `running` stage traces when a task is interrupted, paused, or stopped."""
    trace = get_raw_trace(db, tid)
    stages = list(trace.get("stages") or [])
    if not stages:
        return
    changed = False
    now_ms = int(time.time() * 1000)
    for st in stages:
        if isinstance(st, dict) and st.get("status") == "running":
            st["status"] = str(status or "interrupted")
            st["finished_ms"] = now_ms
            if st.get("started_ms") and not st.get("runner_wall_ms"):
                st["runner_wall_ms"] = max(0, now_ms - int(st["started_ms"]))
            if reason:
                st["error"] = str(reason)[:240]
            changed = True
    if changed:
        trace["stages"] = stages
        _save_raw_trace(db, tid, trace)


def _reconstruct_stages_from_events(
    task: dict,
    cand: dict,
    events: list[dict],
    steps: list[dict],
    delivery: dict | None,
    phases: list[str],
) -> list[dict]:
    """Build accurate stage timing waterfall from historical events & steps when ms trace is absent."""
    reconstructed: list[dict] = []
    cur_round = 1
    seen_followup = 0
    step_by_stage = {int(s.get("stage") or 0): s for s in (steps or [])}
    phase_idx_map = {str(p): i for i, p in enumerate(phases)}

    # Gather start events with their round and ending timestamp
    start_evs: list[dict] = []
    kb_by_idx: dict[int, list[dict]] = {}
    mem_by_idx: dict[int, int] = {}
    pending_kb: list[dict] = []
    pending_mem = 0

    for ev in events:
        kind = str(ev.get("kind") or "")
        body = str(ev.get("body") or "")
        ts = int(ev.get("created") or 0)
        if kind == "followup":
            seen_followup += 1
            cur_round = seen_followup + 1
            pending_kb = []
            pending_mem = 0
        elif kind == "knowledge":
            try:
                raw_json = body.split("：", 1)[1] if "：" in body else body
                parsed = json.loads(raw_json)
                if isinstance(parsed, list):
                    pending_kb = [
                        {"id": str(x.get("source") or ""), "name": str(x.get("name") or ""), "reason": "injected"}
                        for x in parsed if isinstance(x, dict)
                    ]
            except Exception:
                pass
        elif kind == "memory":
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                    pending_mem = len(parsed["items"])
            except Exception:
                pass
        elif kind == "start":
            parts = [p.strip() for p in body.split("·", 1)]
            ph_name = parts[0] if parts else ""
            runner = parts[1] if len(parts) > 1 else str(cand.get("agent") or "")
            idx = len(start_evs)
            start_evs.append({
                "idx": idx,
                "round": cur_round,
                "phase": ph_name,
                "runner": runner,
                "started_sec": ts,
                "ended_sec": 0,
                "status": "done",
                "error": "",
            })
            if pending_kb:
                kb_by_idx[idx] = list(pending_kb)
                pending_kb = []
            if pending_mem:
                mem_by_idx[idx] = pending_mem
                pending_mem = 0
        elif kind in ("delivered", "error", "stop", "blocked", "turn_assistant"):
            if start_evs and not start_evs[-1]["ended_sec"]:
                start_evs[-1]["ended_sec"] = ts
                if kind == "error":
                    start_evs[-1]["status"] = "error"
                    start_evs[-1]["error"] = body[:180]
                elif kind == "stop":
                    start_evs[-1]["status"] = "stopped"
                elif kind == "blocked":
                    start_evs[-1]["status"] = "blocked"
                    start_evs[-1]["error"] = body[:180]

    now_sec = now()
    for i, st in enumerate(start_evs):
        if not st["ended_sec"]:
            if i + 1 < len(start_evs):
                st["ended_sec"] = start_evs[i + 1]["started_sec"]
            elif task.get("status") == "running":
                st["ended_sec"] = now_sec
                st["status"] = "running"
            elif delivery and int(delivery.get("created") or 0) >= st["started_sec"]:
                st["ended_sec"] = int(delivery["created"])
            else:
                st["ended_sec"] = max(st["started_sec"], int(task.get("updated") or st["started_sec"]))
        wall_ms = max(0, (int(st["ended_sec"]) - int(st["started_sec"])) * 1000)
        st_idx = phase_idx_map.get(st["phase"], 0 if st["phase"] == "直接回复" else i % max(1, len(phases)))
        step_row = step_by_stage.get(st_idx)
        out_len = len(str(step_row.get("output") or "")) if (step_row and st["round"] == cur_round) else 0
        reconstructed.append({
            "round": st["round"],
            "stage": st_idx,
            "phase": st["phase"],
            "runner": st["runner"],
            "started_ms": int(st["started_sec"]) * 1000,
            "finished_ms": int(st["ended_sec"]) * 1000 if st["status"] != "running" else 0,
            "queue_wait_ms": 0,
            "claim_prep_ms": 0,
            "ttfo_ms": 0,
            "runner_wall_ms": wall_ms,
            "finish_ms": 0,
            "prompt_chars": 0,
            "output_chars": out_len,
            "context_breakdown": {},
            "kb_matched": kb_by_idx.get(i, []),
            "kb_skipped": [],
            "memory_count": mem_by_idx.get(i, 0),
            "peer_count": 0,
            "model": "",
            "effort": "",
            "mcp_isolated": None,
            "exit_code": None,
            "status": st["status"],
            "error": st["error"],
            "usage": None,
            "reconstructed": True,
        })
    return reconstructed


def _is_review_phase_name(phase: str) -> bool:
    p = str(phase or "").strip()
    return bool(re.search(r"验收|复核|核对|审阅|review|verify", p, re.I))


def diagnose_task(report: dict) -> list[dict]:
    """Analyze a task debug report and produce concrete, quantified bottleneck findings."""
    findings: list[dict] = []
    stages = list(report.get("stages") or [])
    if not stages:
        return findings
    latest_round = max(int(s.get("round") or 1) for s in stages)
    cur_stages = [s for s in stages if int(s.get("round") or 1) == latest_round]
    total_ms = sum(max(0, int(s.get("runner_wall_ms") or 0) + int(s.get("claim_prep_ms") or 0) + int(s.get("finish_ms") or 0)) for s in cur_stages)
    if total_ms <= 0:
        total_ms = max(1, int(report.get("round_total_ms") or 1))

    # 1. Same-engine redundant self-review check
    if len(cur_stages) >= 2:
        draft_s = cur_stages[0]
        rev_s = next((s for s in cur_stages[1:] if _is_review_phase_name(s.get("phase") or "")), None)
        if rev_s and draft_s.get("runner") and rev_s.get("runner") == draft_s.get("runner"):
            rev_ms = int(rev_s.get("runner_wall_ms") or 0)
            pct = round((rev_ms / max(1, total_ms)) * 100)
            deliv_len = int(report.get("delivery_chars") or 0)
            step0_len = int(draft_s.get("output_chars") or 0)
            unchanged = deliv_len > 0 and step0_len > 0 and deliv_len == step0_len
            unchanged_txt = "且最终交付正文与初稿字节完全一致（零改动）" if unchanged else ""
            findings.append({
                "severity": "high",
                "code": "same_engine_self_review",
                "title": f"同引擎自审消耗 {rev_ms / 1000:.1f}s（占本轮 {pct}%）",
                "detail": (
                    f"「{draft_s.get('phase') or '初稿'}」与「{rev_s.get('phase') or '验收'}」均由同一引擎 {rev_s.get('runner')} 冷启动执行"
                    f"{unchanged_txt}。对只读问答或轻量任务建议跳过同引擎复核，或改由轻量 API / 分类器校验。"
                ),
                "saving_ms": rev_ms,
            })

    # 2. Short read-only prompt escalated into multi-stage brief flow
    prompt_text = str(report.get("current_prompt") or "").strip()
    flow = str(report.get("flow") or "")
    if flow == "brief" and len(cur_stages) >= 2 and 0 < len(prompt_text) <= 45 and not report.get("has_attachments"):
        findings.append({
            "severity": "warn",
            "code": "short_query_multi_stage",
            "title": f"短提问（{len(prompt_text)} 字）走了 {len(cur_stages)} 阶段 {flow} 流程",
            "detail": (
                "当前规则分类器（regex）未将该短问题归入 quick 单阶段直出，导致触发完整多阶段流水线（含启发式 Todolist 与二次冷启动验收）。"
                "接入轻量 System-1 分类器（如 Gemini gemini-decision-1 或 TypeSafe jev-latest）可在 300ms 内识别只读速查并直出。"
            ),
            "saving_ms": sum(int(s.get("runner_wall_ms") or 0) for s in cur_stages[1:]),
        })

    # 3. Slow CLI cold-start / TTFO or slow quick reply
    for s in cur_stages:
        ttfo = int(s.get("ttfo_ms") or 0)
        wall = int(s.get("runner_wall_ms") or 0)
        runner = str(s.get("runner") or "")
        if ttfo >= 8000:
            findings.append({
                "severity": "warn",
                "code": "slow_cli_ttfo",
                "title": f"「{s.get('phase')}」首字/启动等待 {ttfo / 1000:.1f}s（{runner}）",
                "detail": (
                    f"子进程启动至产生首行输出耗时 {ttfo / 1000:.1f}s（总耗时 {wall / 1000:.1f}s）。"
                    "主要来自 CLI 冷启动、宿主 MCP 探测加载与首轮上下文推理。"
                ),
                "saving_ms": max(0, ttfo - 2000),
            })
        elif (
            flow == "quick"
            and wall >= 15000
            and runner in ("antigravity", "codex", "claude")
            and str(s.get("transport") or "") not in (
                "acp_warm", "acp_resumed",
                "codex_app_warm", "codex_app_resumed",
                "claude_stream_warm", "claude_stream_resumed",
            )
        ):
            findings.append({
                "severity": "warn",
                "code": "slow_quick_cli",
                "title": f"简单直出仍耗时 {wall / 1000:.1f}s（CLI 冷启动：{runner}）",
                "detail": (
                    f"单轮 `quick` 问答通过本地 CLI `{runner}` 冷启动执行（{wall / 1000:.1f}s）；"
                    "若路由至直连轻量模型 API（无子进程冷启动），通常可压缩至 1–3s。"
                ),
                "saving_ms": max(0, wall - 3000),
            })
            break

    # 4. Antigravity MCP isolation gap (only for cold CLI path, not warm ACP)
    agy_stages = [s for s in cur_stages if str(s.get("runner") or "") == "antigravity" and str(s.get("transport") or "") not in ("acp_warm", "acp_resumed", "acp_cold")]
    if agy_stages and any(s.get("mcp_isolated") is False for s in agy_stages):
        findings.append({
            "severity": "info",
            "code": "agy_mcp_not_isolated",
            "title": "Antigravity CLI 每次冷启动加载宿主默认 MCP",
            "detail": "Codex 与 Claude CLI 已支持临时隔离配置，Antigravity CLI 当前未隔离宿主 MCP 启动探测，会增加冷启动耗时。",
            "saving_ms": 0,
        })

    # 5. KB matched vs smart-skipped feedback
    all_kb_matched = [k for s in cur_stages for k in (s.get("kb_matched") or [])]
    all_kb_skipped = [k for s in cur_stages for k in (s.get("kb_skipped") or [])]
    if all_kb_matched and len(prompt_text) <= 45:
        names = "、".join(dict.fromkeys(str(k.get("name") or "") for k in all_kb_matched if k.get("name")))
        if names:
            findings.append({
                "severity": "info",
                "code": "kb_injected_short_query",
                "title": f"本轮短问题注入了知识库：{names}",
                "detail": "已注入知识库片段会进入上下文并延长推理。若与业务知识无关，建议取消项目共享或改用按需/显式 @ 引用。",
                "saving_ms": 0,
            })
    elif all_kb_skipped:
        names = "、".join(dict.fromkeys(str(k.get("name") or "") for k in all_kb_skipped if k.get("name")))
        if names:
            findings.append({
                "severity": "info",
                "code": "kb_smart_skipped",
                "title": f"智能跳过无关知识库：{names}",
                "detail": "本轮问题与已挂载知识库相关性低于阈值，已自动跳过注入，节省上下文与推理时间。",
                "saving_ms": 0,
            })

    # 6. Errors / retries
    err_stages = [s for s in stages if s.get("status") in ("error", "blocked")]
    if err_stages:
        lost_ms = sum(int(s.get("runner_wall_ms") or 0) for s in err_stages)
        findings.append({
            "severity": "high",
            "code": "stage_errors",
            "title": f"出现 {len(err_stages)} 次阶段异常/重试，额外损失 {lost_ms / 1000:.1f}s",
            "detail": str(err_stages[-1].get("error") or "请检查对应执行节点日志与额度/网络状态。"),
            "saving_ms": lost_ms,
        })

    # 7. Heuristic todolist notice
    todo = report.get("todolist")
    if isinstance(todo, dict) and todo.get("source") == "heuristic" and len(cur_stages) >= 2:
        findings.append({
            "severity": "info",
            "code": "heuristic_todolist",
            "title": "调度清单使用启发式模板（未启用大脑 API）",
            "detail": "当前未配置独立大模型 API 作为调度大脑，Todolist 退回固定阶段模板（如「梳理需求与背景资料」）；配置快速模型 API 后可动态拆解真实步骤。",
            "saving_ms": 0,
        })

    return findings


def _classifier_readiness() -> dict:
    has_gemini_key = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    has_jev_key = bool(os.getenv("TYPESAFE_API_KEY"))
    return {
        "active": "regex_heuristic",
        "active_label": "本地正则 + 词法规则（< 1ms，零外部调用）",
        "candidates": [
            {
                "id": "gemini-decision-1",
                "name": "Gemini Decisions API (gemini-decision-1)",
                "type": "noul / choice / score（0 output tokens）",
                "configured": has_gemini_key,
                "use_cases": ["消息意图与流程分类 (quick/brief/build/research)", "是否需要独立验收判定", "业务知识库相关性门控"],
            },
            {
                "id": "jev-latest",
                "name": "TypeSafe Jev (jev-latest)",
                "type": "System-1 校准概率原语（noul / choice / score）",
                "configured": has_jev_key,
                "use_cases": ["短消息速查 vs 复杂任务分流", "知识库挂载按需触发打分", "低置信度自动回退升级"],
            },
        ],
    }


def get_task_debug_report(db, tid: str) -> dict:
    clean = str(tid or "").strip()
    t = one(db, "SELECT * FROM tasks WHERE id=?", (clean,))
    c = one(db, "SELECT * FROM candidates WHERE id=?", (clean,))
    steps = rows(db, "SELECT stage, agent, created, length(output) as out_len, output FROM steps WHERE task=? ORDER BY stage, created", (clean,))
    events = rows(db, "SELECT id, kind, body, created FROM events WHERE task=? ORDER BY created, id", (clean,))
    deliv = db.execute("SELECT created, length(body) as dlen, hash FROM deliveries WHERE task=? ORDER BY created DESC LIMIT 1", (clean,)).fetchone()
    phases = task_phases(db, clean, c["flow"])
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + clean,)).fetchone()
    exec_mode = mode_row["value"] if mode_row else "full"
    params = task_params_map(db).get(clean, {})
    from . import task_todolist, knowledge
    todo = task_todolist.get_todolist(db, clean)
    raw_trace = get_raw_trace(db, clean)
    stored_stages = list(raw_trace.get("stages") or [])
    reconstructed = _reconstruct_stages_from_events(
        t, c, events, steps, dict(deliv) if deliv else None, phases
    )
    # Prefer ms-precision stored_stages when present; merge with reconstructed earlier rounds if needed
    if stored_stages:
        stored_keys = {(int(s.get("round") or 1), int(s.get("stage") or 0)) for s in stored_stages}
        stages = [r for r in reconstructed if (int(r.get("round") or 1), int(r.get("stage") or 0)) not in stored_keys] + stored_stages
        stages.sort(key=lambda s: (int(s.get("round") or 1), int(s.get("started_ms") or 0), int(s.get("stage") or 0)))
        has_ms_trace = True
    else:
        stages = reconstructed
        has_ms_trace = False

    # If a stage is still running live, enrich elapsed wall time
    now_ms = int(time.time() * 1000)
    from .agents import get_live_activity
    live_act = get_live_activity(clean) if t["status"] == "running" else None
    for s in stages:
        if s.get("status") == "running" and int(s.get("started_ms") or 0) > 0:
            s["runner_wall_ms"] = max(int(s.get("runner_wall_ms") or 0), now_ms - int(s["started_ms"]))

    latest_round = max((int(s.get("round") or 1) for s in stages), default=1)
    cur_round_stages = [s for s in stages if int(s.get("round") or 1) == latest_round]
    round_total_ms = sum(
        max(0, int(s.get("claim_prep_ms") or 0) + int(s.get("runner_wall_ms") or 0) + int(s.get("finish_ms") or 0))
        for s in cur_round_stages
    )
    all_total_ms = sum(
        max(0, int(s.get("claim_prep_ms") or 0) + int(s.get("runner_wall_ms") or 0) + int(s.get("finish_ms") or 0))
        for s in stages
    )
    for s in stages:
        s_tot = max(0, int(s.get("claim_prep_ms") or 0) + int(s.get("runner_wall_ms") or 0) + int(s.get("finish_ms") or 0))
        s["total_ms"] = s_tot
        denom = round_total_ms if int(s.get("round") or 1) == latest_round else max(1, all_total_ms)
        s["pct_of_round"] = round((s_tot / max(1, denom)) * 100, 1)

    att_cnt = db.execute("SELECT count(*) FROM meta WHERE key=?", (f"cand_atts:{clean}",)).fetchone()[0]
    line_row = db.execute("SELECT name FROM lines WHERE id=?", (t["line"],)).fetchone()
    bound_task_kb = knowledge.get_bound_ids(db, "task", clean)
    bound_line_kb = knowledge.get_bound_ids(db, "line", t["line"])

    # Clean event summaries for raw timeline (avoid giant prompt dumps)
    ev_timeline = []
    t0 = int(t["created"] or 0)
    prev_ts = t0
    for ev in events[-60:]:
        ev_ts = int(ev.get("created") or 0)
        body = str(ev.get("body") or "")
        if ev["kind"] in ("turn_user", "turn_assistant"):
            try:
                p = json.loads(body)
                summary = f"第 {p.get('round', 1)} 轮 · {len(str(p.get('prompt') or p.get('text') or ''))} 字"
            except Exception:
                summary = body[:120]
        else:
            summary = body[:180]
        ev_timeline.append({
            "id": ev["id"],
            "kind": ev["kind"],
            "created": ev_ts,
            "rel_sec": max(0, ev_ts - t0),
            "delta_sec": max(0, ev_ts - prev_ts),
            "summary": summary,
        })
        prev_ts = ev_ts

    report = {
        "id": clean,
        "title": str(c.get("title") or ""),
        "current_prompt": str(c.get("body") or "")[:300],
        "line": t["line"],
        "line_name": line_row["name"] if line_row else t["line"],
        "flow": c["flow"],
        "status": t["status"],
        "stage": int(t["stage"] or 0),
        "agent_spec": c["agent"],
        "reviewer_spec": c["reviewer"],
        "exec_mode": exec_mode,
        "model_params": params,
        "phases": phases,
        "created": int(t["created"] or 0),
        "updated": int(t["updated"] or 0),
        "has_attachments": bool(att_cnt),
        "has_ms_trace": has_ms_trace,
        "latest_round": latest_round,
        "round_total_ms": round_total_ms,
        "all_total_ms": all_total_ms,
        "delivery_chars": int(deliv["dlen"]) if deliv else 0,
        "routing": raw_trace.get("routing") or {
            "flow": c["flow"],
            "agent_spec": c["agent"],
            "reviewer_spec": c["reviewer"],
            "exec_mode": exec_mode,
            "phases": phases,
        },
        "kb_bindings": {
            "task_ids": bound_task_kb,
            "line_ids": bound_line_kb,
        },
        "todolist": todo,
        "live_activity": live_act,
        "stages": stages,
        "events": ev_timeline,
        "classifier": _classifier_readiness(),
    }
    report["diagnostics"] = diagnose_task(report)
    return report


def get_pipeline_overview(
    db,
    *,
    limit: int = 30,
    line: str | None = None,
    flow: str | None = None,
    status: str | None = None,
) -> dict:
    lim = max(1, min(100, int(limit or 30)))
    conds = ["1=1"]
    args: list[Any] = []
    if line:
        conds.append("t.line=?")
        args.append(str(line).strip())
    if flow:
        conds.append("c.flow=?")
        args.append(str(flow).strip())
    if status:
        conds.append("t.status=?")
        args.append(str(status).strip())
    sql = (
        "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id "
        f"WHERE {' AND '.join(conds)} ORDER BY t.updated DESC LIMIT ?"
    )
    args.append(lim)
    tids = [r["id"] for r in rows(db, sql, tuple(args))]
    items: list[dict] = []
    totals: list[int] = []
    stage0_times: list[int] = []
    review_times: list[int] = []
    same_eng_count = 0
    same_eng_wasted_ms = 0
    running_count = 0

    for tid in tids:
        try:
            rep = get_task_debug_report(db, tid)
        except Exception:
            continue
        if rep["status"] == "running":
            running_count += 1
        cur_stages = [s for s in rep["stages"] if int(s.get("round") or 1) == rep["latest_round"]]
        if rep["round_total_ms"] > 0:
            totals.append(rep["round_total_ms"])
        if cur_stages:
            s0_ms = int(cur_stages[0].get("runner_wall_ms") or 0)
            if s0_ms > 0:
                stage0_times.append(s0_ms)
        rev_s = next((s for s in cur_stages[1:] if _is_review_phase_name(s.get("phase") or "")), None)
        rev_ms = int(rev_s.get("runner_wall_ms") or 0) if rev_s else 0
        if rev_ms > 0:
            review_times.append(rev_ms)
        same_eng = any(d["code"] == "same_engine_self_review" for d in rep["diagnostics"])
        if same_eng:
            same_eng_count += 1
            same_eng_wasted_ms += rev_ms
        top_diag = next((d for d in rep["diagnostics"] if d["severity"] == "high"), None) or (
            rep["diagnostics"][0] if rep["diagnostics"] else None
        )
        ttfo_max = max((int(s.get("ttfo_ms") or 0) for s in cur_stages), default=0)
        runners = list(dict.fromkeys(str(s.get("runner") or "") for s in cur_stages if s.get("runner")))
        items.append({
            "id": rep["id"],
            "title": rep["title"],
            "current_prompt": rep["current_prompt"][:90],
            "line": rep["line"],
            "line_name": rep["line_name"],
            "flow": rep["flow"],
            "status": rep["status"],
            "phases": rep["phases"],
            "runners": runners,
            "latest_round": rep["latest_round"],
            "stage_count": len(cur_stages),
            "round_total_ms": rep["round_total_ms"],
            "review_ms": rev_ms,
            "ttfo_max_ms": ttfo_max,
            "same_engine_review": same_eng,
            "has_ms_trace": rep["has_ms_trace"],
            "bottleneck_count": sum(1 for d in rep["diagnostics"] if d["severity"] in ("high", "warn")),
            "top_issue": top_diag["title"] if top_diag else "",
            "top_severity": top_diag["severity"] if top_diag else "",
            "created": rep["created"],
            "updated": rep["updated"],
        })

    totals_sorted = sorted(totals)
    p50 = totals_sorted[len(totals_sorted) // 2] if totals_sorted else 0
    p90 = totals_sorted[min(len(totals_sorted) - 1, int(len(totals_sorted) * 0.9))] if totals_sorted else 0
    avg_total = int(sum(totals) / len(totals)) if totals else 0
    avg_s0 = int(sum(stage0_times) / len(stage0_times)) if stage0_times else 0
    avg_rev = int(sum(review_times) / len(review_times)) if review_times else 0

    return {
        "summary": {
            "total_tasks": len(items),
            "running_count": running_count,
            "avg_total_ms": avg_total,
            "p50_total_ms": p50,
            "p90_total_ms": p90,
            "avg_stage0_ms": avg_s0,
            "avg_review_ms": avg_rev,
            "same_engine_review_count": same_eng_count,
            "same_engine_review_wasted_ms": same_eng_wasted_ms,
        },
        "classifier": _classifier_readiness(),
        "tasks": items,
    }
