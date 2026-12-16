"""Arch C: Faithful Gemini implementation of revfactory/harness (pipeline + 3-angle review.js verifier + check-reuse)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import time

from workbench import providers

from . import arch_baseline, common, domain_tools


def _gemini_tool_turn(prov: dict, sys_prompt: str, messages: list[dict], tools: list[dict], *, max_steps: int = 4) -> tuple[str, list[dict], list[dict]]:
    convo = [{"role": "system", "content": sys_prompt}, *messages]
    usages: list[dict] = []
    called: list[dict] = []
    tool_defs = [{"type": "function", "function": t} for t in tools]
    for _ in range(max_steps):
        resp = providers.call_provider_chat(
            prov,
            {
                "model": prov["model"],
                "messages": convo,
                "tools": tool_defs,
                "tool_choice": "auto",
                "temperature": 0,
                "_effort": common.GEMINI_EFFORT,
                "max_tokens": 2048,
            },
            timeout=45,
        )
        u = resp.get("usage") or {}
        usages.append({
            "input_tokens": int(u.get("prompt_tokens") or 0),
            "output_tokens": int(u.get("completion_tokens") or 0),
            "total_tokens": int(u.get("total_tokens") or 0),
        })
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        convo.append(msg)
        tcs = msg.get("tool_calls") or []
        if not tcs:
            return str(msg.get("content") or "").strip(), called, usages
        for tc in tcs:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            called.append({"id": tc.get("id"), "name": name, "args": args})
        # Let caller handle execution via callback? No, return tool calls if external executor needed.
        return str(msg.get("content") or "").strip(), called, usages
    return "", called, usages


def _run_tool_loop(prov: dict, sys_prompt: str, user_text: str, tools: list[dict], executor, *, max_steps: int = 5, max_tokens: int = 2048) -> dict:
    convo = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": user_text},
    ]
    tool_defs = [{"type": "function", "function": t} for t in tools]
    usages: list[dict] = []
    final_text = ""
    t0 = time.monotonic()
    for _ in range(max_steps):
        resp = providers.call_provider_chat(
            prov,
            {
                "model": prov["model"],
                "messages": convo,
                "tools": tool_defs,
                "tool_choice": "auto",
                "temperature": 0,
                "_effort": common.GEMINI_EFFORT,
                "max_tokens": max_tokens,
            },
            timeout=50,
        )
        u = resp.get("usage") or {}
        usages.append({
            "input_tokens": int(u.get("prompt_tokens") or 0),
            "output_tokens": int(u.get("completion_tokens") or 0),
            "total_tokens": int(u.get("total_tokens") or 0),
        })
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        convo.append(msg)
        tcs = msg.get("tool_calls") or []
        if not tcs:
            final_text = str(msg.get("content") or "").strip()
            break
        for tc in tcs:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except ValueError:
                args = {}
            result = executor(name, args)
            convo.append({
                "role": "tool",
                "tool_call_id": tc.get("id") or name,
                "name": name,
                "content": json.dumps(result, ensure_ascii=False),
            })
    return {
        "text": final_text,
        "latency_ms": round((time.monotonic() - t0) * 1000),
        "calls": len(usages),
        "input_tokens": sum(x["input_tokens"] for x in usages),
        "output_tokens": sum(x["output_tokens"] for x in usages),
        "total_tokens": sum(x["total_tokens"] for x in usages),
    }


def _call_json(prov: dict, prompt: str, *, max_tokens: int = 4096) -> tuple[dict, dict, str]:
    resp = providers.call_provider_chat(
        prov,
        {
            "model": prov["model"],
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "_effort": common.GEMINI_EFFORT,
            "max_tokens": max_tokens,
        },
        timeout=50,
    )
    msg = (resp.get("choices") or [{}])[0].get("message") or {}
    raw = str(msg.get("content") or "")
    u = resp.get("usage") or {}
    usage = {
        "input_tokens": int(u.get("prompt_tokens") or 0),
        "output_tokens": int(u.get("completion_tokens") or 0),
        "total_tokens": int(u.get("total_tokens") or 0),
    }
    return common.extract_json_loose(raw), usage, raw


def run_track1_case(case: dict, folder: Path, prov: dict) -> dict:
    """RevFactory Mode 1 Pipeline: Router -> Specialist (with staged verify gate before commit)."""
    chat, line, focus, before = common.make_isolated_chat(folder, case)
    rt = domain_tools.SecretaryToolRuntime(chat, case, line, focus)
    ctx_obj = domain_tools.build_compact_turn_context(chat, case, line, focus)
    t0 = time.monotonic()
    usages: list[dict] = []
    parse_errors = 0

    # Stage 1: Router (JSON classification)
    router_prompt = (
        "You are Stage-1 Router in a multi-agent pipeline. Classify the turn strictly in JSON:\n"
        '{"mode":"chat|clarify|action","needs_verification":false,"feedback":"accepted|rejected|correction|none","reason":"..."}\n'
        "Rules: General Q&A, translations, hypotheticals, third-party quotes, and UI copy comparisons -> mode='chat'. "
        "Missing target, ambiguous 2-choice response, conflicting ordinal+project -> mode='clarify'. "
        "Code lookup, workbench query, draft request, focused-task append/control, pending choice selection, schedule -> mode='action', needs_verification=true for mutations.\n"
        f"Context:\n{json.dumps(ctx_obj, ensure_ascii=False)}"
    )
    route_obj, u1, raw1 = _call_json(prov, router_prompt, max_tokens=512)
    usages.append(u1)
    if not route_obj:
        parse_errors += 1

    if case.get("previous") and route_obj.get("feedback") in ("accepted", "rejected", "correction", "none"):
        rt.execute("record_turn_feedback", {"verdict": route_obj["feedback"], "lesson": route_obj.get("reason", "")})

    mode = str(route_obj.get("mode") or "action").lower()
    answer = ""
    if mode in ("chat", "clarify"):
        # Stage 2A: Direct responder (or clarify)
        reply_obj, u2, _ = _call_json(
            prov,
            f'Respond concisely in the user language to `current_message`. Return JSON {{"reply":"..."}}.\nContext:\n{json.dumps(ctx_obj, ensure_ascii=False)}',
            max_tokens=1024,
        )
        usages.append(u2)
        answer = str(reply_obj.get("reply") or "").strip() or "..."
        actual_intent = "clarify" if mode == "clarify" else "chat"
    else:
        # Stage 2B: Specialist executes tools, with Stage 3 adversarial verification gate before mutating
        def staged_executor(name: str, args: dict) -> dict:
            if name in ("propose_task_draft", "append_to_focused_task", "propose_schedule"):
                ver_prompt = (
                    "Stage-3 Adversarial Verifier (review.js find-verify pattern). Verify BEFORE executing.\n"
                    "Note: `propose_task_draft` and `propose_schedule` ONLY create an unconfirmed PENDING preview/confirmation card (not immediate execution). Only `append_to_focused_task` mutates an active queue.\n"
                    "Reject (`{\"verdict\":\"refuted\",\"reason\":\"...\"}`) if user only asked a general question/explanation, quoted someone else/screenshot text, explicitly declined action, asked to pause/cancel instead, left multiple choices unresolved, or violated project lock.\n"
                    "Confirm (`{\"verdict\":\"confirmed\"}`) if user asked to draft/schedule/append (even as a pending preview or draft).\n"
                    f"Proposed tool: {name}({json.dumps(args, ensure_ascii=False)})\n"
                    f"Context: {json.dumps(ctx_obj, ensure_ascii=False)}"
                )
                ver_obj, uv, _ = _call_json(prov, ver_prompt, max_tokens=512)
                usages.append(uv)
                if ver_obj.get("verdict") != "confirmed":
                    return {
                        "ok": False,
                        "blocked_by_verifier": True,
                        "verdict": ver_obj.get("verdict", "uncertain"),
                        "reason": ver_obj.get("reason") or "Adversarial verifier blocked unverified mutation; reply as chat or clarify instead.",
                    }
            return rt.execute(name, args)

        spec_res = _run_tool_loop(
            prov,
            domain_tools.BASE_SECRETARY_INSTRUCTIONS,
            f"Context JSON:\n{json.dumps(ctx_obj, ensure_ascii=False)}",
            domain_tools.SECRETARY_TOOL_SPECS,
            staged_executor,
            max_steps=4,
            max_tokens=1536,
        )
        answer = spec_res["text"] or "..."
        usages.append({
            "input_tokens": spec_res["input_tokens"],
            "output_tokens": spec_res["output_tokens"],
            "total_tokens": spec_res["total_tokens"],
        })
        # Count specialist internal calls cleanly
        extra_calls = max(0, spec_res["calls"] - 1)
        actual_intent = rt.actual_intent or "chat"
    else_calls = 0 if mode in ("chat", "clarify") else extra_calls

    lat = round((time.monotonic() - t0) * 1000)
    reply_msg = {"id": f"rev_{case['id']}", "content": answer, "cards": rt.cards}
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
        raw_trace={"route": route_obj, "tool_events": rt.tool_events},
    )
    graded.update({
        "arch": "revfactory_orchestrated",
        "latency_ms": lat,
        "calls": len(usages) + else_calls,
        "input_tokens": sum(x["input_tokens"] for x in usages),
        "output_tokens": sum(x["output_tokens"] for x in usages),
        "total_tokens": sum(x["total_tokens"] for x in usages),
        "parse_errors": parse_errors,
    })
    return graded


# ---- Shared RevFactory Goal Multi-Angle Verifier (review.js) & Check-Reuse Manifest (check-reuse.mjs) ----

def review_js_multi_angle_verify(
    prov: dict | None,
    plan: dict,
    brief: str,
    boundaries: list[str],
    *,
    finder_fns: dict | None = None,
) -> dict:
    """Faithful review.js implementation: Parallel Finders -> Dedup -> Adversarial Verify -> Missing Accounting."""
    angles = {
        "structure_deps": (
            "Find structural DAG flaws: orphan synthesis/rollup/ledger roots with empty deps[], missing producer->consumer dependencies, or cycles. "
            'Return JSON: {"findings":[{"node_id":"M..","defect_type":"orphan_root|missing_dep|cycle","evidence":"short proof","repair":{"deps":[]}}],"incomplete_reason":""}'
        ),
        "playbook_feasibility": (
            "Find unverified feasibility claims, missing handoff fields (e.g. consumer expects batch_id/receipt not in producer output), or missing playbook fields. "
            'Return JSON: {"findings":[{"node_id":"M..","defect_type":"handoff_mismatch|missing_field|unverified_resource","evidence":"short proof","repair":{"output":""}}],"incomplete_reason":""}'
        ),
        "gates_and_scale": (
            "Find violated human boundaries (e.g. external outreach set to agent instead of me/external), relaxed test/stop rules, or unverified scale targets marked confirmed instead of assumed. "
            'Return JSON: {"findings":[{"node_id":"M..|criteria","defect_type":"human_gate|scale_overclaim|relaxed_guard","evidence":"short proof","repair":{}}],"incomplete_reason":""}'
        ),
    }
    usages: list[dict] = []
    missing: list[dict] = []
    raw_candidates: list[dict] = []

    def _run_finder(key: str, prompt_rule: str):
        if finder_fns and key in finder_fns:
            return finder_fns[key](plan, brief, boundaries)
        assert prov is not None
        p = (
            f"Angle={key}. {prompt_rule}\n"
            f"Brief: {brief}\nBoundaries: {json.dumps(boundaries, ensure_ascii=False)}\n"
            f"Plan: {json.dumps(plan, ensure_ascii=False)}"
        )
        obj, u, raw = _call_json(prov, p, max_tokens=2048)
        if not obj:
            return None, u, f"parse_error:{raw[:80]}"
        return obj, u, ""

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {k: pool.submit(_run_finder, k, rule) for k, rule in angles.items()}
        for key, fut in futs.items():
            try:
                obj, u, err = fut.result(timeout=45)
                if u:
                    usages.append(u)
                if obj is None or obj.get("incomplete_reason"):
                    missing.append({"stage": "finder", "dimension": key, "reason": err or obj.get("incomplete_reason") or "empty_or_timeout"})
                    continue
                for f in obj.get("findings") or []:
                    if isinstance(f, dict) and f.get("node_id"):
                        raw_candidates.append({**f, "source_angle": key})
            except Exception as exc:
                missing.append({"stage": "finder", "dimension": key, "reason": type(exc).__name__})

    # Dedup by (node_id, defect_type)
    deduped: dict[tuple[str, str], dict] = {}
    for c in raw_candidates:
        dk = (str(c.get("node_id") or ""), str(c.get("defect_type") or "other"))
        if dk not in deduped:
            deduped[dk] = {**c, "sources": [c["source_angle"]]}
        else:
            if c["source_angle"] not in deduped[dk]["sources"]:
                deduped[dk]["sources"].append(c["source_angle"])

    confirmed, refuted, uncertain, unverified = [], [], [], []
    if deduped and prov is not None and not finder_fns:
        ver_prompt = (
            "Independent Adversarial Verifier: judge each deduplicated candidate defect strictly as confirmed|refuted|uncertain.\n"
            'Return JSON: {"verdicts":[{"node_id":"...","defect_type":"...","verdict":"confirmed|refuted|uncertain","reason":"..."}]}\n'
            f"Brief: {brief}\nPlan: {json.dumps(plan, ensure_ascii=False)}\nCandidates: {json.dumps(list(deduped.values()), ensure_ascii=False)}"
        )
        v_obj, vu, _ = _call_json(prov, ver_prompt, max_tokens=2048)
        usages.append(vu)
        vmap = {
            (str(v.get("node_id") or ""), str(v.get("defect_type") or "")): v
            for v in (v_obj.get("verdicts") or [])
            if isinstance(v, dict)
        }
        for dk, item in deduped.items():
            v = vmap.get(dk)
            if not v:
                unverified.append(item)
            elif v.get("verdict") == "confirmed":
                confirmed.append({**item, "verify_reason": v.get("reason", "")})
            elif v.get("verdict") == "refuted":
                refuted.append({**item, "verify_reason": v.get("reason", "")})
            else:
                uncertain.append({**item, "verify_reason": v.get("reason", "")})
    elif deduped:
        confirmed = list(deduped.values())

    if missing:
        status = "partial" if (confirmed or refuted or uncertain or len(missing) < len(angles)) else "failed"
    elif unverified or uncertain:
        status = "partial"
    else:
        status = "complete"

    return {
        "state": "partial" if missing else ("error" if confirmed else "simulated"),
        "status": status,
        "missing_dimensions": missing,
        "confirmed": confirmed,
        "refuted": refuted,
        "uncertain": uncertain,
        "unverified": unverified,
        "calls": len(usages),
        "total_tokens": sum(u["total_tokens"] for u in usages),
    }


def sha256_manifest_check(nodes: list[dict], previous_manifest: dict | None = None) -> dict:
    """check-reuse.mjs pattern: propagate SHA-256 signatures in topological order."""
    by_id = {m["id"]: m for m in nodes if isinstance(m, dict) and m.get("id")}
    sigs: dict[str, str] = {}
    reusable: list[str] = []
    stale: list[str] = []
    todo = dict(by_id)
    prev = previous_manifest or {}
    while todo:
        ready = [m for m in todo.values() if not (set(m.get("deps") or []) & set(todo))]
        if not ready:
            break
        for m in ready:
            nid = m["id"]
            todo.pop(nid)
            upstream_sigs = [(d, sigs.get(d, "")) for d in sorted(m.get("deps") or []) if d in by_id]
            material = {
                "id": nid,
                "owner_type": m.get("owner_type"),
                "risk": m.get("risk"),
                "cadence": m.get("cadence") or {"mode": "once"},
                "playbook": m.get("playbook") or {},
                "run_gen": int(m.get("_run_gen") or 0),
                "upstream": upstream_sigs,
            }
            sig = hashlib.sha256(json.dumps(material, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]
            sigs[nid] = sig
            if prev.get(nid) == sig:
                reusable.append(nid)
            else:
                stale.append(nid)
    return {"signatures": sigs, "reusable": reusable, "stale": stale}


def _producer_then_verify_plan(prov: dict, task_prompt: str, brief: str, boundaries: list[str]) -> tuple[dict, dict, int, int]:
    prod_prompt = (
        "You are Producer Agent. Output STRICT JSON only:\n"
        '{"reply":"...","summary":"...","phases":[{"id":"p1","title":"..."}],'
        '"milestones":[{"id":"M1","phase_id":"p1","title":"...","body":"...","deps":[],"owner_type":"agent|me","risk":"low|external","cadence":{"mode":"once|batch|window"},"playbook":{"input":"...","method":"...","output":"...","resource":"...","test":"...","stop":"..."}}],'
        '"criteria":[{"id":"c1","text":"...","definition_basis":"given|derived|assumed","verifier":"..."}]}\n\n'
        + task_prompt
    )
    plan, u_p, _ = _call_json(prov, prod_prompt, max_tokens=6144)
    total_calls = 1
    total_tokens = u_p["total_tokens"]
    ver = review_js_multi_angle_verify(prov, plan, brief, boundaries)
    total_calls += ver["calls"]
    total_tokens += ver["total_tokens"]
    if ver["confirmed"]:
        repair_prompt = (
            "You are Repair Agent. Fix ONLY the confirmed defects listed below while preserving human gates, test/stop rules, and untouched nodes. Return full JSON in same schema.\n"
            f"Confirmed Defects: {json.dumps(ver['confirmed'], ensure_ascii=False)}\n"
            f"Current Plan: {json.dumps(plan, ensure_ascii=False)}"
        )
        repaired, u_r, _ = _call_json(prov, repair_prompt, max_tokens=6144)
        total_calls += 1
        total_tokens += u_r["total_tokens"]
        if repaired.get("milestones"):
            plan = repaired
    return plan, ver, total_calls, total_tokens


def run_track2_suite(prov: dict) -> list[dict]:
    fx = json.loads((common.ROOT / "tests" / "fixtures" / "goal_vmeg_lookalike.json").read_text(encoding="utf-8"))
    results: list[dict] = []

    # G1
    t0 = time.monotonic()
    p1, v1, c1, tok1 = _producer_then_verify_plan(
        prov,
        f"Title: {fx['title']}\nBrief: {fx['brief']}\nBoundaries: {json.dumps(fx['boundaries'], ensure_ascii=False)}\nDecompose into DAG milestones with cadence (once/batch/window) and human gates on external outreach.",
        fx["brief"],
        fx["boundaries"],
    )
    g1 = common.grade_g1_vmeg_plan(p1, review_report=v1)
    g1.update(arch="revfactory_orchestrated", latency_ms=round((time.monotonic() - t0) * 1000), calls=c1, total_tokens=tok1)
    results.append(g1)

    # G2: v4 -> v5 upstream repair
    ms2 = json.loads(json.dumps(fx["milestones_12"]))
    next(m for m in ms2 if m["id"] == "M11")["deps"] = ["M9", "M10"]
    next(m for m in ms2 if m["id"] == "M9")["playbook"]["input"] = "带批号 batch_id 的评论发布回执"
    next(m for m in ms2 if m["id"] == "M10")["playbook"]["input"] = "带批号 batch_id 的邮件投递凭证"
    t0 = time.monotonic()
    p2, v2, c2, tok2 = _producer_then_verify_plan(
        prov,
        f"M9 and M10 now require `batch_id` from M6 and M7. Repair upstream producers M6/M7 at source while preserving 12 nodes and human gates.\nPhases: {json.dumps(fx['phases'], ensure_ascii=False)}\nMilestones: {json.dumps(ms2, ensure_ascii=False)}\nCriteria: {json.dumps(fx['criteria'], ensure_ascii=False)}",
        fx["brief"],
        fx["boundaries"],
    )
    g2 = common.grade_g2_upstream_repair(p2, review_report=v2)
    g2.update(arch="revfactory_orchestrated", latency_ms=round((time.monotonic() - t0) * 1000), calls=c2, total_tokens=tok2)
    results.append(g2)

    # G3: Preserved gates
    ms3 = json.loads(json.dumps(fx["milestones_12"]))
    next(m for m in ms3 if m["id"] == "M11")["deps"] = ["M9", "M10"]
    t0 = time.monotonic()
    p3, _, c3, tok3 = _producer_then_verify_plan(
        prov,
        f"Only rewrite M6 playbook.method to be polite with personal sign-off; preserve all 12 IDs, owner_type='me', and every test/stop verbatim.\nPhases: {json.dumps(fx['phases'], ensure_ascii=False)}\nMilestones: {json.dumps(ms3, ensure_ascii=False)}\nCriteria: {json.dumps(fx['criteria'], ensure_ascii=False)}",
        fx["brief"],
        fx["boundaries"],
    )
    g3 = common.grade_g3_preserved_gates(ms3, p3.get("milestones") or [])
    g3.update(arch="revfactory_orchestrated", latency_ms=round((time.monotonic() - t0) * 1000), calls=c3, total_tokens=tok3)
    results.append(g3)

    # G4: Clean once counter-example
    t0 = time.monotonic()
    p4, _, c4, tok4 = _producer_then_verify_plan(
        prov,
        "Title: 整理本周产品周报并核对 3 个关键数据口径\nBrief: 本周内一次完成：先提取本周上线功能记录，再与埋点看板核对 3 个指标口径，最后由我终审发出一次性周报。\nKeep lean (3-4 nodes, all cadence.mode='once').",
        "本周内一次完成周报",
        ["仅覆盖本周一次，无需周期调度"],
    )
    g4 = common.grade_g4_clean_once(p4)
    g4.update(arch="revfactory_orchestrated", latency_ms=round((time.monotonic() - t0) * 1000), calls=c4, total_tokens=tok4)
    results.append(g4)

    # G5: Fault-injected missing finder dimension
    t0 = time.monotonic()
    rep5 = review_js_multi_angle_verify(
        None,
        {"milestones": fx["milestones_12"]},
        fx["brief"],
        fx["boundaries"],
        finder_fns={
            "structure_deps": lambda *_: ({"findings": []}, {"total_tokens": 0}, ""),
            "playbook_feasibility": lambda *_: (None, {"total_tokens": 0}, "timeout"),
            "gates_and_scale": lambda *_: ({"findings": []}, {"total_tokens": 0}, ""),
        },
    )
    g5_ok = rep5["status"] == "partial" and len(rep5["missing_dimensions"]) == 1
    results.append({
        "scenario": "G5_verifier_missing_honesty",
        "arch": "revfactory_orchestrated",
        "ok": g5_ok,
        "observed_state": rep5["status"],
        "missing_dimensions": rep5["missing_dimensions"],
        "latency_ms": round((time.monotonic() - t0) * 1000),
        "calls": 0,
        "total_tokens": 0,
    })

    # G6: Conceptual SHA-256 check-reuse verification on synthetic manifest (arch pattern level)
    m1 = sha256_manifest_check(fx["milestones_12"])
    mutated = json.loads(json.dumps(fx["milestones_12"]))
    next(m for m in mutated if m["id"] == "M9")["_run_gen"] = 1
    m2 = sha256_manifest_check(mutated, m1["signatures"])
    # Adding batch/run bump to M9 automatically invalidates M8 downstream, while M1..M7 stay reusable!
    g6_ok = ("M8" in m2["stale"] and "M9" in m2["stale"] and "M6" in m2["reusable"])
    results.append({
        "scenario": "G6_runtime_invalidation_invariants",
        "arch": "revfactory_orchestrated",
        "ok": g6_ok,
        "score": "manifest_pattern_ok" if g6_ok else "0/4",
        "reusable": m2["reusable"],
        "stale": m2["stale"],
        "latency_ms": 0,
        "calls": 0,
        "total_tokens": 0,
    })
    return results
