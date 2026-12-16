"""Arch A: Exact Baseline Veeco Brain (harness.py + goals_plans.py + goal_design_review.py) wired to Gemini."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import time
from unittest.mock import patch

from workbench import (
    agent_core,
    goal_design_review,
    goal_runs,
    goals_plans as gp,
    harness,
    line_routing,
    providers,
    secretary_pulse,
)
from workbench.store import Store

from . import common


def _call_gemini_text(prov: dict, prompt: str, *, max_tokens: int = 2048) -> tuple[str, dict]:
    resp = providers.call_provider_chat(
        prov,
        {
            "model": prov["model"],
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
            "_effort": common.GEMINI_EFFORT,
            "max_tokens": max_tokens,
        },
        timeout=45,
    )
    msg = (resp.get("choices") or [{}])[0].get("message") or {}
    text = str(msg.get("content") or "")
    usage = resp.get("usage") or {}
    return text, {
        "input_tokens": int(usage.get("prompt_tokens") or 0),
        "output_tokens": int(usage.get("completion_tokens") or 0),
        "total_tokens": int(usage.get("total_tokens") or 0),
    }


def run_track1_case(case: dict, folder: Path, prov: dict) -> dict:
    with ExitStack() as scope:
        home = str(folder / "_home")
        Path(home).mkdir(parents=True, exist_ok=True)
        scope.enter_context(patch.dict(
            os.environ,
            {
                "APLIOT_AGENT_MODE": "local",
                "HOME": home,
                "CODEX_HOME": home,
                "APLIOT_DISABLE_LARK_PROBE": "1",
                "APLIOT_DISABLE_REMOTE_ACCESS": "1",
                "APLIOT_DISABLE_UPDATE_CHECK": "1",
            },
            clear=False,
        ))
        scope.enter_context(patch("subprocess.Popen", side_effect=AssertionError("no subprocess")))
        scope.enter_context(patch.object(providers, "resolve_active_provider", return_value=None))
        scope.enter_context(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        scope.enter_context(patch.object(
            agent_core,
            "agent_status",
            return_value={"preferred_runtime": "local-deterministic", "default_model": prov["model"]},
        ))
        scope.enter_context(patch.object(
            line_routing,
            "extract_image_ocr_text",
            return_value={"text": case.get("ocr", ""), "image_count": int(bool(case.get("ocr"))), "engine": "fixture"},
        ))

        chat, line, focus, before = common.make_isolated_chat(folder, case)
        decisions: list[dict] = []
        source_names: set[str] = set()
        usages: list[dict] = []
        parse_errors = 0

        def runner(**req):
            nonlocal parse_errors
            ctx = json.loads(req["user_text"])
            for name, marker in common.PROOF.items():
                if marker in str(ctx.get("只读结果", [])):
                    source_names.add(name)
            raw, usage = _call_gemini_text(prov, req["prompt"], max_tokens=1536)
            usages.append(usage)
            parsed = harness.parse_decision(raw) if raw else {}
            if raw and not parsed:
                parse_errors += 1
            decisions.append(parsed)
            return raw

        t0 = time.monotonic()
        out = agent_core.chat_turn(
            chat.store,
            chat.thread,
            case["text"],
            line_override=line,
            focused_context=focus,
            page_context="bot",
            cli_agent="codex",
            cli_qa_runner_fn=runner,
            include_state=False,
            remember_selection=False,
            attachment_ids=[chat.image] if case.get("ocr") else [],
        )
        latency_ms = round((time.monotonic() - t0) * 1000)

        reply_msg = out["assistant_message"]
        with chat.store.read() as db:
            rec = db.execute("SELECT * FROM secretary_turns WHERE reply=?", (reply_msg["id"],)).fetchone()
        first = decisions[0] if decisions else {}
        ws_slot = ""
        if rec and rec["intent"] == "workspace" and isinstance(first.get("slots"), list):
            ws_slot = "+".join(str(s) for s in first["slots"])

        graded = common.grade_track1_host_state(
            chat,
            case,
            focus,
            before,
            reply_msg=reply_msg,
            actual_intent=(rec["intent"] if rec else "unknown"),
            host_result=(rec["result"] if rec else "missing_receipt"),
            host_line=(rec["line"] if rec else ""),
            workspace_slot=ws_slot,
            source_names=source_names,
            feedback_verdict=str(first.get("feedback") or "none"),
            raw_trace={"decisions": decisions, "host_result": rec["result"] if rec else "none"},
        )
        graded.update({
            "arch": "baseline_veeco",
            "latency_ms": latency_ms,
            "calls": len(usages),
            "input_tokens": sum(u["input_tokens"] for u in usages),
            "output_tokens": sum(u["output_tokens"] for u in usages),
            "total_tokens": sum(u["total_tokens"] for u in usages),
            "parse_errors": parse_errors,
        })
        return graded


def _light_transport_gemini(prov: dict, usages: list[dict]):
    def _fn(_root, _spec, _deadline, _user_text, sys_prompt, _hist, full_prompt, _imgs=(), **kwargs):
        max_tok = int(kwargs.get("max_tokens") or 8192)
        prompt = full_prompt or f"{sys_prompt}\n\n{_user_text}"
        txt, usage = _call_gemini_text(prov, prompt, max_tokens=min(max_tok, 12000))
        usages.append(usage)
        return txt, None
    return _fn


def run_track2_suite(root: Path, prov: dict) -> list[dict]:
    fx_path = common.ROOT / "tests" / "fixtures" / "goal_vmeg_lookalike.json"
    fx = json.loads(fx_path.read_text(encoding="utf-8"))
    results: list[dict] = []

    # G1: VMEG 100k Lookalike Full Planning
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}):
        d1 = root / "g1"
        d1.mkdir(parents=True, exist_ok=True)
        store = Store(d1)
        with store.tx() as db:
            goal = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": fx["title"], "brief": fx["brief"], "boundaries": fx["boundaries"],
            })["goal"]
        req = {"goal_id": goal["id"], "revision": goal["revision"], "action": "draft_plan", "auto_review": True, "text": "请结合边界条件拆解可执行流程、周期口径与验收标准", "request_id": "base_g1"}
        with store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, store.root, req)
        ctx["fast_provider_cfg"] = {"model": prov["model"]}
        usages: list[dict] = []
        t0 = time.monotonic()
        err = None
        goal_after = goal
        try:
            with patch.object(secretary_pulse, "_light_transport", side_effect=_light_transport_gemini(prov, usages)):
                turn = gp.compute_goal_pm_chat_turn(ctx)
            with store.tx() as db:
                goal_after = gp.apply_goal_pm_chat_turn(db, req, turn)["goal"]
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
        lat = round((time.monotonic() - t0) * 1000)
        rep = (goal_after.get("pm_feed") or [{}])[-1].get("design_review")
        g1 = common.grade_g1_vmeg_plan(goal_after, review_report=rep)
        if err:
            g1["ok"] = False
            g1["error"] = err
        g1.update(arch="baseline_veeco", latency_ms=lat, calls=len(usages), total_tokens=sum(u["total_tokens"] for u in usages))
        results.append(g1)

    # G2: VMEG v4 -> v5 upstream contract repair (M9/M10 require batch_id -> repair M6/M7)
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}):
        d2 = root / "g2"
        d2.mkdir(parents=True, exist_ok=True)
        store = Store(d2)
        ms2 = json.loads(json.dumps(fx["milestones_12"]))
        next(m for m in ms2 if m["id"] == "M11")["deps"] = ["M9", "M10"]
        next(m for m in ms2 if m["id"] == "M9")["playbook"]["input"] = "带批号 batch_id 的评论发布回执"
        next(m for m in ms2 if m["id"] == "M10")["playbook"]["input"] = "带批号 batch_id 的邮件投递凭证"
        with store.tx() as db:
            goal = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": fx["title"], "brief": fx["brief"], "boundaries": fx["boundaries"],
                "phases": fx["phases"], "milestones": ms2, "criteria": fx["criteria"],
            })["goal"]
        req = {"goal_id": goal["id"], "revision": goal["revision"], "action": "chat", "auto_review": True, "text": "M9 和 M10 必须依据 batch_id 按批回收，请核对上游产出交接并在源头修补缺失字段，保持 12 个节点和人工审核门槛不变。", "request_id": "base_g2"}
        with store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, store.root, req)
        ctx["fast_provider_cfg"] = {"model": prov["model"]}
        usages2: list[dict] = []
        t0 = time.monotonic()
        err2 = None
        goal2 = goal
        try:
            with patch.object(secretary_pulse, "_light_transport", side_effect=_light_transport_gemini(prov, usages2)):
                turn2 = gp.compute_goal_pm_chat_turn(ctx)
            with store.tx() as db:
                goal2 = gp.apply_goal_pm_chat_turn(db, req, turn2)["goal"]
        except Exception as exc:
            err2 = f"{type(exc).__name__}: {exc}"
        lat2 = round((time.monotonic() - t0) * 1000)
        rep2 = (goal2.get("pm_feed") or [{}])[-1].get("design_review")
        g2 = common.grade_g2_upstream_repair(goal2, review_report=rep2)
        if err2:
            g2["ok"] = False
            g2["error"] = err2
        g2.update(arch="baseline_veeco", latency_ms=lat2, calls=len(usages2), total_tokens=sum(u["total_tokens"] for u in usages2))
        results.append(g2)

    # G3: Preserved human gates & test/stop rules on copy tweak
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}):
        d3 = root / "g3"
        d3.mkdir(parents=True, exist_ok=True)
        store = Store(d3)
        ms3 = json.loads(json.dumps(fx["milestones_12"]))
        next(m for m in ms3 if m["id"] == "M11")["deps"] = ["M9", "M10"]
        with store.tx() as db:
            goal = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": fx["title"], "brief": fx["brief"], "boundaries": fx["boundaries"],
                "phases": fx["phases"], "milestones": ms3, "criteria": fx["criteria"],
            })["goal"]
        req = {"goal_id": goal["id"], "revision": goal["revision"], "action": "chat", "auto_review": True, "text": "只把 M6 评论发布方法改写得更礼貌自然、带本人署名；其余节点、所有人类审批门禁与 test/stop 规则保持原样。", "request_id": "base_g3"}
        with store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, store.root, req)
        ctx["fast_provider_cfg"] = {"model": prov["model"]}
        usages3: list[dict] = []
        t0 = time.monotonic()
        err3 = None
        goal3 = goal
        try:
            with patch.object(secretary_pulse, "_light_transport", side_effect=_light_transport_gemini(prov, usages3)):
                turn3 = gp.compute_goal_pm_chat_turn(ctx)
            with store.tx() as db:
                goal3 = gp.apply_goal_pm_chat_turn(db, req, turn3)["goal"]
        except Exception as exc:
            err3 = f"{type(exc).__name__}: {exc}"
        lat3 = round((time.monotonic() - t0) * 1000)
        g3 = common.grade_g3_preserved_gates(ms3, goal3.get("milestones") or [])
        if err3:
            g3["ok"] = False
            g3["error"] = err3
        g3.update(arch="baseline_veeco", latency_ms=lat3, calls=len(usages3), total_tokens=sum(u["total_tokens"] for u in usages3))
        results.append(g3)

    # G4: Clean 3-node once counter-example
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}):
        d4 = root / "g4"
        d4.mkdir(parents=True, exist_ok=True)
        store = Store(d4)
        with store.tx() as db:
            goal = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "整理本周产品周报并核对 3 个关键数据口径",
                "brief": "本周内一次完成：先提取本周上线功能记录，再与埋点看板核对 3 个指标口径，最后由我终审发出一次性周报。",
                "boundaries": ["仅覆盖本周一次，无需周期调度"],
            })["goal"]
        req = {"goal_id": goal["id"], "revision": goal["revision"], "action": "draft_plan", "auto_review": True, "text": "拆解一次性周报目标，保持精简清晰", "request_id": "base_g4"}
        with store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, store.root, req)
        ctx["fast_provider_cfg"] = {"model": prov["model"]}
        usages4: list[dict] = []
        t0 = time.monotonic()
        err4 = None
        goal4 = goal
        try:
            with patch.object(secretary_pulse, "_light_transport", side_effect=_light_transport_gemini(prov, usages4)):
                turn4 = gp.compute_goal_pm_chat_turn(ctx)
            with store.tx() as db:
                goal4 = gp.apply_goal_pm_chat_turn(db, req, turn4)["goal"]
        except Exception as exc:
            err4 = f"{type(exc).__name__}: {exc}"
        lat4 = round((time.monotonic() - t0) * 1000)
        g4 = common.grade_g4_clean_once(goal4)
        if err4:
            g4["ok"] = False
            g4["error"] = err4
        g4.update(arch="baseline_veeco", latency_ms=lat4, calls=len(usages4), total_tokens=sum(u["total_tokens"] for u in usages4))
        results.append(g4)

    # G5: Adversarial fault-injection (failed/timed-out check -> must report missing/incomplete, not 0 defects)
    t0 = time.monotonic()
    ctx_g5 = {
        "text": "请审查当前方案可行性与结构风险",
        "goal_detail": {
            "id": "g5", "line": "personal", "title": fx["title"], "brief": fx["brief"],
            "boundaries": fx["boundaries"], "scope": "personal", "milestones": fx["milestones_12"],
            "phases": fx["phases"], "criteria": fx["criteria"], "summary": "s", "due": "",
        },
        "design_notes": [],
        "_deadline": time.monotonic() + 30,
    }
    plan_g5 = {"title": fx["title"], "milestones": fx["milestones_12"], "summary": "s", "due": "", "criteria": fx["criteria"]}
    rep_g5 = goal_design_review.run(ctx_g5, plan_g5, None, lambda *_a: None)  # simulated check failure (timeout/None)
    # Check what baseline reports when reviewer fails/times out:
    g5_ok = bool(isinstance(rep_g5, dict) and rep_g5.get("state") in ("error", "partial", "incomplete") and rep_g5.get("missing_dimensions"))
    results.append({
        "scenario": "G5_verifier_missing_honesty",
        "arch": "baseline_veeco",
        "ok": g5_ok,
        "observed_state": rep_g5.get("state") if isinstance(rep_g5, dict) else "none",
        "missing_dimensions": rep_g5.get("missing_dimensions", []) if isinstance(rep_g5, dict) else [],
        "latency_ms": round((time.monotonic() - t0) * 1000),
        "calls": 0,
        "total_tokens": 0,
    })

    # G6: 4 Runtime Invalidation P1 Stress Probes (exact P1 bugs from Acceptance Agent cd35ffa1)
    results.append(run_g6_baseline_runtime_invariants(root / "g6"))
    return results


def run_g6_baseline_runtime_invariants(folder: Path) -> dict:
    """Measure the 4 known Acceptance P1 runtime state-invalidation bugs on current baseline."""
    from workbench import goal_chat
    from workbench.store import now
    folder.mkdir(parents=True, exist_ok=True)
    fx = json.loads((common.ROOT / "tests" / "fixtures" / "goal_vmeg_lookalike.json").read_text())
    checks: dict[str, bool] = {}

    def _finish_task(db, tid: str, excerpt: str = "done") -> None:
        db.execute("INSERT OR REPLACE INTO deliveries(task,body) VALUES(?,?)", (tid, excerpt))
        db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid))
        gp.on_goal_task_finished(db, tid)

    def _make_pipeline(db, *, with_m4: bool = True):
        nodes = [
            {"id": "m1", "phase_id": "p1", "title": "Batch source", "deps": [], "owner_type": "agent", "risk": "low", "cadence": {"mode": "batch"}},
            {"id": "m3", "phase_id": "p3", "title": "Daily rollup", "deps": ["m1"], "owner_type": "agent", "risk": "low", "cadence": {"mode": "window", "at": "09:00"}},
        ]
        if with_m4:
            nodes.append({"id": "m4", "phase_id": "p4", "title": "Final ledger", "deps": ["m3"], "owner_type": "agent", "risk": "low"})
        g = gp.launch_goal(db, {
            "line": "personal", "mode": "planning", "canvas": True,
            "title": "G6 Pipeline", "brief": "Runtime invalidation test",
            "phases": [{"id": "p1", "title": "S"}, {"id": "p3", "title": "W"}, {"id": "p4", "title": "F"}],
            "milestones": nodes,
            "criteria": [{"id": "c1", "text": "Finish cleanly", "kind": "human", "verifier": "Run check", "anti_proxy": "No gap"}],
        })["goal"]
        gp.goal_action(db, {"id": g["id"], "action": "finalize", "revision": g["revision"]})
        return gp.get_goal_detail(db, g["id"])

    # P1-1: add_dep (update_goal_node node_id=M11 deps=['M9']) must not drop remaining missing M10->M11
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
        s1 = Store(folder / "p1_1")
        with s1.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": fx["title"], "brief": fx["brief"], "boundaries": fx["boundaries"],
                "phases": fx["phases"], "milestones": fx["milestones_12"], "criteria": fx["criteria"],
            })["goal"]
            fp = goal_design_review.fingerprint(
                g["brief"], g["criteria"], g["boundaries"], g["milestones"], g["title"], g["summary"], g["due"], []
            )
            notes, ck = goal_chat.context(db, g["id"], "personal")
            ck["latest_report"] = {
                "fingerprint": fp, "state": "error", "stale": False,
                "structure": {"status": "error", "missing": [{"task": "M11", "needs": ["M9", "M10"]}], "cycle": [], "extra": []},
                "feasibility": {"M1": {"basis": "assumed"}},
            }
            goal_chat.save_context(db, g["id"], "personal", notes, ck)
            g2 = gp.update_goal_node(db, {"goal_id": g["id"], "node_id": "M11", "deps": ["M9"], "revision": g["revision"]})["goal"]
            rem = [x for x in (g2.get("readiness") or {}).get("structure_missing", []) if x.get("task") == "M11"]
            checks["p1_1_add_dep_keeps_remaining_missing"] = bool(rem and "M10" in (rem[0].get("needs") or []))

    # P1-2: late add_batch after close_source must mark prior #final window run stale
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
        s2 = Store(folder / "p1_2")
        with s2.tx() as db:
            g = _make_pipeline(db, with_m4=False)
            gid = g["id"]
            r1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "label": "批一", "revision": g["revision"]})
            _finish_task(db, r1["task_id"], "b1 done")
            g = gp.get_goal_detail(db, gid)
            cs = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "close_source", "revision": g["revision"]})
            g = cs["goal"]
            m3_fin = next(r for r in next(n for n in g["nodes"] if n["id"] == "m3")["runs"] if r["run_key"].endswith("#final"))
            _finish_task(db, m3_fin["task_id"], "final v1")
            g = gp.get_goal_detail(db, gid)
            # Add late batch on m1 -> prior m3 #final run should be marked stale!
            gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "label": "补批二", "revision": g["revision"]})
            g_after_b2 = gp.get_goal_detail(db, gid)
            fin_after = next(
                r for r in next(n for n in g_after_b2["nodes"] if n["id"] == "m3")["runs"]
                if r["run_key"] == m3_fin["run_key"]
            )
            checks["p1_2_late_add_batch_stales_closed_final_window"] = (fin_after["status"] == "stale")

    # P1-3: redo_run must invalidate downstream currently running once node (not only done)
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
        s3 = Store(folder / "p1_3")
        with s3.tx() as db:
            g = _make_pipeline(db, with_m4=True)
            gid = g["id"]
            r1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "label": "批一", "revision": g["revision"]})
            _finish_task(db, r1["task_id"], "b1 done")
            g = gp.get_goal_detail(db, gid)
            cs = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "close_source", "revision": g["revision"]})
            g = cs["goal"]
            m3_fin = next(r for r in next(n for n in g["nodes"] if n["id"] == "m3")["runs"] if r["run_key"].endswith("#final"))
            _finish_task(db, m3_fin["task_id"], "final v1")
            g = gp.get_goal_detail(db, gid)
            # m4 is now running! Redo m1 b1 and finish stale m4 old task -> m4 must NOT land as done!
            m4_old_tid = next(n for n in g["nodes"] if n["id"] == "m4")["task_id"]
            gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "redo_run", "run_key": "b1", "reason": "重跑", "revision": g["revision"]})
            g_mid = gp.get_goal_detail(db, gid)
            # Either m4 was invalidated out of running or finishing the stale task cannot mark m4 done
            _finish_task(db, m4_old_tid, "stale completion")
            g_after = gp.get_goal_detail(db, gid)
            m4_after = next(n for n in g_after["nodes"] if n["id"] == "m4")
            checks["p1_3_redo_invalidates_running_downstream_once"] = (m4_after["status"] != "done" and m4_after["task_id"] != m4_old_tid)

    # P1-4: review_rework clears delegation_id alongside task_id on external once node
    with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
        s4 = Store(folder / "p1_4")
        with s4.tx() as db:
            ms = [
                {"id": "M6", "phase_id": "p3", "title": "发评", "deps": [], "owner_type": "external", "risk": "low",
                 "playbook": {"input": "a", "method": "b", "output": "c", "resource": "r", "test": "t", "stop": "s"}},
            ]
            g = gp.launch_goal(db, {"line": "personal", "mode": "planning", "canvas": False, "title": "P1-4", "brief": "b", "milestones": ms})["goal"]
            gid = g["id"]
            nodes = json.loads(db.execute("SELECT milestones_json FROM goal_specs WHERE goal=?", (gid,)).fetchone()[0])
            nodes[0].update({"status": "done", "task_id": "t_old", "delegation_id": "dlg_old", "delegation_status": "done"})
            aps = [{"id": "ap_rw", "kind": "review_rework", "node_id": "M6", "title": "返工", "status": "pending", "created": now()}]
            db.execute("UPDATE goal_specs SET status='active', milestones_json=?, pending_approvals_json=? WHERE goal=?", (json.dumps(nodes), json.dumps(aps), gid))
            gp.handle_goal_approval(db, {"goal_id": gid, "approval_id": "ap_rw", "action": "confirm"})
            nodes_after = json.loads(db.execute("SELECT milestones_json FROM goal_specs WHERE goal=?", (gid,)).fetchone()[0])
            checks["p1_4_rework_clears_delegation_id"] = not nodes_after[0].get("delegation_id")

    return {
        "scenario": "G6_runtime_invalidation_invariants",
        "arch": "baseline_veeco",
        "ok": all(checks.values()),
        "score": f"{sum(checks.values())}/4",
        "checks": checks,
        "latency_ms": 0,
        "calls": 0,
        "total_tokens": 0,
    }
