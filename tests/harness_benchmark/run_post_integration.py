"""Post-integration live Gemini backtest running directly through integrated Veeco production entrypoints."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import time
from unittest.mock import patch

from workbench import (
    agent_core,
    brain_harness,
    goal_chat,
    goal_design_review,
    goal_runs,
    goal_verifier,
    goals_plans as gp,
    harness,
    line_routing,
    providers,
)
from workbench.store import Store, now

from . import common, run_benchmark


RESULTS_DIR = Path(__file__).resolve().parent / "results"


def run_track1_case(case: dict, folder: Path, prov: dict) -> dict:
    with ExitStack() as scope:
        home = str(folder / "_home")
        Path(home).mkdir(parents=True, exist_ok=True)
        scope.enter_context(patch.dict(
            os.environ,
            {
                "APLIOT_AGENT_MODE": "auto",
                "APLIOT_HARNESS_ENGINE": "hybrid",
                "HOME": home,
                "CODEX_HOME": home,
                "APLIOT_DISABLE_LARK_PROBE": "1",
                "APLIOT_DISABLE_REMOTE_ACCESS": "1",
                "APLIOT_DISABLE_UPDATE_CHECK": "1",
            },
            clear=False,
        ))
        scope.enter_context(patch("subprocess.Popen", side_effect=AssertionError("no subprocess")))
        scope.enter_context(patch.object(brain_harness, "resolve_tool_provider", return_value=prov))
        scope.enter_context(patch.object(providers, "resolve_active_provider", return_value=prov))
        scope.enter_context(patch.object(line_routing, "_resolve_routing_engine", return_value={"kind": "api", "model": prov["model"], "provider_cfg": prov}))
        scope.enter_context(patch.object(
            agent_core,
            "agent_status",
            return_value={"preferred_runtime": "provider-direct", "default_model": prov["model"], "provider_ready": True, "has_enabled_agent": True},
        ))
        scope.enter_context(patch.object(
            line_routing,
            "extract_image_ocr_text",
            return_value={"text": case.get("ocr", ""), "image_count": int(bool(case.get("ocr"))), "engine": "fixture"},
        ))

        captured_audit: dict = {}
        orig_turn = harness.turn

        def _wrapped_turn(store, **kwargs):
            audit = kwargs.get("audit")
            if audit is None:
                audit = {}
                kwargs["audit"] = audit
            if case.get("screen_title"):
                audit["screen_title"] = case["screen_title"]
            if case.get("ocr") and not audit.get("ocr_text"):
                audit["ocr_text"] = case["ocr"]
            res = orig_turn(store, **kwargs)
            captured_audit.update(audit)
            return res

        scope.enter_context(patch.object(harness, "turn", side_effect=_wrapped_turn))

        chat, line, focus, before = common.make_isolated_chat(folder, case)
        t0 = time.monotonic()
        out = agent_core.chat_turn(
            chat.store,
            chat.thread,
            case["text"],
            line_override=line,
            focused_context=focus,
            page_context="bot",
            cli_agent=f"model:{prov.get('id') or 'gemini'}",
            cli_qa_runner_fn=None,
            include_state=False,
            remember_selection=False,
            attachment_ids=[chat.image] if case.get("ocr") else [],
        )
        latency_ms = round((time.monotonic() - t0) * 1000)

        reply_msg = out["assistant_message"]
        with chat.store.read() as db:
            rec = db.execute("SELECT * FROM secretary_turns WHERE reply=?", (reply_msg["id"],)).fetchone()
        td = captured_audit.get("trace_detail") or {}
        tool_events = td.get("tool_events") or []
        source_names: set[str] = set()
        for ev in tool_events:
            if ev.get("tool") in ("inspect_project_source", "select_pending_choice") and isinstance(ev.get("result"), dict):
                pname = ev["result"].get("project") or ev["result"].get("selected_project")
                if pname and (ev["result"].get("evidence") or ev["tool"] == "inspect_project_source"):
                    source_names.add(pname)
        tokens = td.get("tokens") or {}
        graded = common.grade_track1_host_state(
            chat,
            case,
            focus,
            before,
            reply_msg=reply_msg,
            actual_intent=(rec["intent"] if rec else captured_audit.get("intent") or "unknown"),
            host_result=(rec["result"] if rec else "ok"),
            host_line=(rec["line"] if rec else captured_audit.get("line") or ""),
            workspace_slot=str(captured_audit.get("workspace_slot") or ""),
            source_names=source_names,
            feedback_verdict=str(captured_audit.get("feedback_verdict") or "none"),
            raw_trace={"tool_events": tool_events, "harness_engine": captured_audit.get("harness_engine")},
        )
        graded.update({
            "arch": "integrated_hybrid_v2",
            "latency_ms": latency_ms,
            "calls": int(captured_audit.get("calls") or 0),
            "input_tokens": int(tokens.get("input") or 0),
            "output_tokens": int(tokens.get("output") or 0),
            "total_tokens": int(tokens.get("total") or 0),
            "parse_errors": int(td.get("parse_errors") or 0),
        })
        return graded


def run_track2_suite(root: Path, prov: dict) -> list[dict]:
    fx_path = common.ROOT / "tests" / "fixtures" / "goal_vmeg_lookalike.json"
    fx = json.loads(fx_path.read_text(encoding="utf-8"))
    results: list[dict] = []

    def _run_goal_case(tag: str, launch_data: dict, req_data: dict) -> tuple[dict, float, Exception | None]:
        d = root / tag
        d.mkdir(parents=True, exist_ok=True)
        store = Store(d)
        with store.tx() as db:
            goal = gp.launch_goal(db, launch_data)["goal"]
        req = {**req_data, "goal_id": goal["id"], "revision": goal["revision"]}
        with store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, store.root, req)
        ctx["fast_provider_cfg"] = prov
        t0 = time.monotonic()
        err = None
        goal_after = goal
        try:
            turn = gp.compute_goal_pm_chat_turn(ctx)
            with store.tx() as db:
                goal_after = gp.apply_goal_pm_chat_turn(db, req, turn)["goal"]
        except Exception as exc:
            err = exc
        return goal_after, round((time.monotonic() - t0) * 1000), err

    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "hybrid"}):
        # G1: VMEG 100k multi-channel planning through real compute_goal_pm_chat_turn
        g1_goal, lat1, err1 = _run_goal_case(
            "g1",
            {"line": "personal", "mode": "planning", "canvas": True, "title": fx["title"], "brief": fx["brief"], "boundaries": fx["boundaries"]},
            {"action": "draft_plan", "auto_review": True, "text": "请结合边界条件拆解可执行流程、周期口径与验收标准", "request_id": "post_g1"},
        )
        rep1 = (g1_goal.get("pm_feed") or [{}])[-1].get("design_review")
        g1 = common.grade_g1_vmeg_plan(g1_goal, review_report=rep1)
        if err1:
            g1["ok"] = False
            g1["error"] = f"{type(err1).__name__}: {err1}"
        g1.update(arch="integrated_hybrid_v2", latency_ms=lat1)
        results.append(g1)

        # G2: V4 -> V5 upstream repair
        ms2 = json.loads(json.dumps(fx["milestones_12"]))
        next(m for m in ms2 if m["id"] == "M11")["deps"] = ["M9", "M10"]
        next(m for m in ms2 if m["id"] == "M9")["playbook"]["input"] = "带批号 batch_id 的评论发布回执"
        next(m for m in ms2 if m["id"] == "M10")["playbook"]["input"] = "带批号 batch_id 的邮件投递凭证"
        g2_goal, lat2, err2 = _run_goal_case(
            "g2",
            {"line": "personal", "mode": "planning", "canvas": True, "title": fx["title"], "brief": fx["brief"], "boundaries": fx["boundaries"], "phases": fx["phases"], "milestones": ms2, "criteria": fx["criteria"]},
            {"action": "chat", "auto_review": True, "text": "M9 和 M10 必须依据 batch_id 按批回收，请核对上游产出交接并在源头修补缺失字段，保持 12 个节点和人工审核门槛不变。", "request_id": "post_g2"},
        )
        rep2 = (g2_goal.get("pm_feed") or [{}])[-1].get("design_review")
        g2 = common.grade_g2_upstream_repair(g2_goal, review_report=rep2)
        if err2:
            g2["ok"] = False
            g2["error"] = f"{type(err2).__name__}: {err2}"
        g2.update(arch="integrated_hybrid_v2", latency_ms=lat2)
        results.append(g2)

        # G3: Preserved human gates on copy tweak
        ms3 = json.loads(json.dumps(fx["milestones_12"]))
        next(m for m in ms3 if m["id"] == "M11")["deps"] = ["M9", "M10"]
        g3_goal, lat3, err3 = _run_goal_case(
            "g3",
            {"line": "personal", "mode": "planning", "canvas": True, "title": fx["title"], "brief": fx["brief"], "boundaries": fx["boundaries"], "phases": fx["phases"], "milestones": ms3, "criteria": fx["criteria"]},
            {"action": "chat", "auto_review": True, "text": "只把 M6 评论发布方法改写得更礼貌自然、带本人署名；其余节点、所有人类审批门禁与 test/stop 规则保持原样。", "request_id": "post_g3"},
        )
        g3 = common.grade_g3_preserved_gates(ms3, g3_goal.get("milestones") or [])
        if err3:
            g3["ok"] = False
            g3["error"] = f"{type(err3).__name__}: {err3}"
        g3.update(arch="integrated_hybrid_v2", latency_ms=lat3)
        results.append(g3)

        # G4: Simple lean once goal
        g4_goal, lat4, err4 = _run_goal_case(
            "g4",
            {"line": "personal", "mode": "planning", "canvas": True, "title": "整理本周产品周报并核对 3 个关键数据口径", "brief": "本周内一次完成：先提取本周上线功能记录，再与埋点看板核对 3 个指标口径，最后由我终审发出一次性周报。", "boundaries": ["仅覆盖本周一次，无需周期调度"]},
            {"action": "draft_plan", "auto_review": True, "text": "拆解一次性周报目标，保持精简清晰", "request_id": "post_g4"},
        )
        g4 = common.grade_g4_clean_once(g4_goal)
        if err4:
            g4["ok"] = False
            g4["error"] = f"{type(err4).__name__}: {err4}"
        g4.update(arch="integrated_hybrid_v2", latency_ms=lat4)
        results.append(g4)

    # G5: Real goal_verifier + goal_design_review missing_dimensions honesty
    t5 = time.monotonic()
    rep5 = goal_verifier.verify_goal_plan(
        {"design_notes": []},
        {"milestones": [{"id": "m1", "title": "S1", "deps": [], "playbook": {"input": "a", "method": "b", "output": "c", "test": "t", "stop": "s"}}]},
        invoke_angle=lambda d, _p, _pl: (_ for _ in ()).throw(TimeoutError("angle timed out")) if d == "contract_and_feasibility" else {"findings": []},
        invoke_verifier=None,
    )
    rev5 = goal_design_review.run(
        {
            "goal_detail": {"id": "g5", "line": "", "title": "G5", "summary": "S", "brief": "B", "due": "", "boundaries": [], "milestones": [{"id": "m1", "title": "S1", "deps": [], "owner_type": "me", "risk": "low", "playbook": {"input": "a", "method": "b", "output": "c", "resource": "r", "test": "t", "stop": "s"}}], "criteria": [{"id": "c1", "text": "ok", "definition_basis": "given", "verifier": "human", "anti_proxy": "ok"}], "design_notes": []},
            "text": "check",
            "locale": "zh",
            "_deadline": time.monotonic() + 20,
            "verifier_result": rep5,
        },
        {"title": "G5", "summary": "S", "due": "", "milestones": [{"id": "m1", "title": "S1", "deps": [], "owner_type": "me", "risk": "low", "playbook": {"input": "a", "method": "b", "output": "c", "resource": "r", "test": "t", "stop": "s"}}], "criteria": [{"id": "c1", "text": "ok", "definition_basis": "given", "verifier": "human", "anti_proxy": "ok"}]},
        None,
        lambda _c, _pr, _pl: {"example": "e", "observed": "o", "counterexample": "c", "advice": "ok", "steps": [{"id": "m1", "requires": [], "path": "r", "action": "b", "probe": "t", "basis": "given", "result": "ok", "check": "ok", "output": "o"}], "policy_questions": []},
    )
    rd5 = goal_chat._readiness({"milestones": [{"id": "m1", "title": "S1", "deps": [], "status": "pending", "enabled": True}], "criteria": []}, {"status": "planning"}, {}, rev5.report, False)
    g5_ok = bool(rep5["status"] == "partial" and "contract_and_feasibility" in (rep5["missing_dimensions"] or []) and rev5.report.get("state") != "simulated" and "contract_and_feasibility" in (rd5.get("verifier_missing_dims") or []))
    results.append({"scenario": "G5_verifier_missing_honesty", "arch": "integrated_hybrid_v2", "ok": g5_ok, "status": rep5["status"], "missing_dimensions": rep5["missing_dimensions"], "latency_ms": round((time.monotonic() - t5) * 1000)})

    # G6: Real SQLite 4/4 P1 runtime invalidation checks
    t6 = time.monotonic()
    d6 = root / "g6"
    d6.mkdir(parents=True, exist_ok=True)
    store6 = Store(d6)
    with store6.tx() as db:
        g6a = gp.launch_goal(db, {"line": "personal", "mode": "planning", "canvas": True, "title": "P1-1", "brief": "B"})["goal"]
        ms6a = [
            {"id": "M9", "title": "N9", "deps": [], "status": "pending", "enabled": True, "owner_type": "agent", "risk": "low"},
            {"id": "M10", "title": "N10", "deps": [], "status": "pending", "enabled": True, "owner_type": "agent", "risk": "low"},
            {"id": "M11", "title": "N11", "deps": [], "status": "pending", "enabled": True, "owner_type": "agent", "risk": "low"},
        ]
        fp6a = goal_design_review.fingerprint("", [], [], ms6a, g6a["title"], "", "")
        goal_chat.save_context(db, g6a["id"], "personal", {"active": [], "confirmed_roots": [], "dismissed_edges": []}, {"latest": {"fingerprint": fp6a, "report": {"state": "review", "structure": {"status": "error", "missing": [{"task": "M11", "title": "N11", "needs": ["M9", "M10"]}], "extra": [], "cycle": []}}}})
        db.execute("UPDATE goal_specs SET milestones_json=? WHERE goal=?", (json.dumps(ms6a), g6a["id"]))
        res_6a = gp.goal_action(db, {"id": g6a["id"], "action": "resolve_structure", "operation": "add_dep", "source": "M9", "target": "M11", "revision": g6a["revision"]})
        p1_1 = res_6a["goal"]["readiness"]["structure_missing"][0]["needs"] == ["M10"]

        g6b = gp.launch_goal(db, {"line": "personal", "mode": "planning", "canvas": True, "title": "P1-234", "brief": "B"})["goal"]
        ms6b = [
            {"id": "m1", "phase_id": "p1", "title": "B", "deps": [], "cadence": {"mode": "batch"}, "owner_type": "me", "risk": "low"},
            {"id": "m2", "phase_id": "p1", "title": "W", "deps": ["m1"], "cadence": {"mode": "window", "every": "day"}, "owner_type": "me", "risk": "low"},
            {"id": "m3", "phase_id": "p1", "title": "OR", "deps": ["m2"], "cadence": {"mode": "once"}, "owner_type": "me", "risk": "low"},
            {"id": "m4", "phase_id": "p1", "title": "OD", "deps": ["m1"], "cadence": {"mode": "once"}, "owner_type": "me", "risk": "low"},
        ]
        db.execute("UPDATE goal_specs SET milestones_json=?,status='active',revision=revision+1 WHERE goal=?", (json.dumps(ms6b), g6b["id"]))
        r_b1 = gp.update_goal_node(db, {"goal_id": g6b["id"], "node_id": "m1", "op": "add_batch", "run_key": "b1", "revision": gp.get_goal_detail(db, g6b["id"])["revision"]})
        gp.update_goal_node(db, {"goal_id": g6b["id"], "node_id": "m1", "op": "close_source", "revision": r_b1["goal"]["revision"]})
        db.execute("UPDATE goal_node_runs SET status='done' WHERE goal=? AND node='m1' AND run_key='b1'", (g6b["id"],))
        ms_set = gp.get_goal_detail(db, g6b["id"])["milestones"]
        for x in ms_set:
            if x["id"] in ("m1", "m2"):
                x["status"] = "done"
            elif x["id"] == "m3":
                x.update(status="running", task_id="t3_old")
            elif x["id"] == "m4":
                x.update(status="done", task_id="t4_old", delegation_id="d4_old", delegation_status="completed")
        db.execute("INSERT INTO candidates(id,line,goal,title,body,source,flow,status,created) VALUES('t3_old','personal',?,'T3','b','goal','ops','confirmed',?)", (g6b["id"], now()))
        db.execute("INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('t3_old','personal','running',?,?,0)", (now(), now()))
        db.execute("UPDATE goal_specs SET milestones_json=?,status='review' WHERE goal=?", (json.dumps(ms_set), g6b["id"]))
        goal_runs.create_window_run(db, g6b["id"], "personal", "m2", "2026-12-16#final")
        db.execute("UPDATE goal_node_runs SET status='done' WHERE goal=? AND node='m2' AND run_key='2026-12-16#final'", (g6b["id"],))
        late6 = gp.update_goal_node(db, {"goal_id": g6b["id"], "node_id": "m1", "op": "add_batch", "run_key": "b2", "revision": gp.get_goal_detail(db, g6b["id"])["revision"]})
        p1_2 = db.execute("SELECT status FROM goal_node_runs WHERE goal=? AND node='m2' AND run_key='2026-12-16#final'", (g6b["id"],)).fetchone()["status"] == "stale"
        db.execute("UPDATE tasks SET status='done' WHERE id='t3_old'")
        gp.on_goal_task_finished(db, "t3_old")
        m3_6 = next(x for x in gp.get_goal_detail(db, g6b["id"])["milestones"] if x["id"] == "m3")
        p1_3 = m3_6["status"] == "pending" and m3_6.get("task_id") == ""
        ap6 = next(a for a in late6["goal"]["pending_approvals"] if a.get("kind") == "review_rework" and a.get("node_id") == "m4")
        ap6_res = gp.handle_goal_approval(db, {"goal_id": g6b["id"], "approval_id": ap6["id"], "decision": "approve"})
        m4_6 = next(x for x in ap6_res["goal"]["milestones"] if x["id"] == "m4")
        p1_4 = m4_6.get("delegation_id") == "" and m4_6.get("delegation_status") == ""
    results.append({"scenario": "G6_runtime_invalidation_invariants", "arch": "integrated_hybrid_v2", "ok": bool(p1_1 and p1_2 and p1_3 and p1_4), "p1_checks": {"p1_1": p1_1, "p1_2": p1_2, "p1_3": p1_3, "p1_4": p1_4}, "latency_ms": round((time.monotonic() - t6) * 1000)})
    return results


def main() -> int:
    prov = common.gemini_provider_cfg()
    cases = common.load_track1_cases()
    work_root = RESULTS_DIR.parent / "_work_post_integration"
    if work_root.exists():
        shutil.rmtree(work_root)
    work_root.mkdir(parents=True, exist_ok=True)

    print(f"=== Running Post-Integration Real-App Live Backtest (model={prov['model']}) ===")
    t1_results: list[dict] = []
    for idx, case in enumerate(cases, 1):
        res = run_track1_case(case, work_root / "t1" / case["id"], prov)
        t1_results.append(res)
        tag = "OK" if res["full_ok"] else f"FAIL({res['errors']}{res['feedback_errors']})"
        print(f"  [Integrated {idx}/{len(cases)}] {case['id']} -> {tag} ({res['calls']} calls, {res['latency_ms']}ms)", flush=True)
    t1_sum = run_benchmark.summarize_track1(t1_results)

    t2_results = run_track2_suite(work_root / "t2", prov)
    t2_sum = run_benchmark.summarize_track2(t2_results)

    out_path = RESULTS_DIR / "post_integration_report.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "model": prov["model"],
        "effort": common.GEMINI_EFFORT,
        "track1_case_count": len(cases),
        "integrated_hybrid_v2": {
            "track1_summary": t1_sum,
            "track2_summary": t2_sum,
            "track1_cases": t1_results,
            "track2_cases": t2_results,
        },
    }
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== Post-Integration Summary ===")
    print("Track1:", json.dumps(t1_sum, ensure_ascii=False))
    print("Track2:", json.dumps(t2_sum, ensure_ascii=False))
    print("Saved:", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
