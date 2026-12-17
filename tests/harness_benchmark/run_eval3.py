"""Empirical live-Gemini benchmark comparing D_v2_current vs H_veeco_v3_refined across 3 tracks.

Runs exclusively against live `gemini-2.5-flash` (`effort="low"`) via GEMINI_API_KEY (zero Codex quota):
- Track 1 (40 Secretary cases via real `agent_core.chat_turn`):
  `D_v2_current` (DSH off) vs `H_veeco_v3_refined` (DSH guards ON with `enable_spill_tool=False` -> 0 schema overhead).
- Track 2 (6 Goal scenarios via real `gp.compute_goal_pm_chat_turn` + `goal_verifier`, with explicit cache warm-up):
  `D_v2_current` vs `H_veeco_v3_refined` (`G1/G2/G3` fixes + zero-tax DSH guards, online ContrastiveRefiner OFF).
- Track 3 (16 Stress, Guard & Open-World Evolution cases):
  Existing 12 (`T3_L1..L3`, `T3_S1..S3`, `T3_H1..H3`, fixed `T3_E1`, `T3_E2..E3`) + 4 new (`T3_C1`, `T3_G1`, `T3_A1`, `T3_T1`).
"""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any
from unittest.mock import patch

from workbench import (
    brain_harness,
    dsh_guards,
    goal_harness,
    goal_verifier,
    h2_evolution,
    providers,
)

from . import common, run_eval2


RESULTS_DIR = Path(__file__).resolve().parent / "results"


# ---------------------------------------------------------------------------
# Fixed T3_E1: Upstream Harness2 Offline Evolution (Library ONLY to Proposer,
# Real Candidate Rollouts, Blind Select, Real harness.diff, Retain/Forget)
# ---------------------------------------------------------------------------

def _run_fixed_t3_e1(prov: dict, root: Path, ref_h: h2_evolution.ContrastiveRefiner) -> dict[str, Any]:
    t0 = time.monotonic()
    lib_root = root / "t3_lib_v3"
    if lib_root.exists():
        shutil.rmtree(lib_root)
    lib = h2_evolution.CausalExperienceLibrary(lib_root)
    domain_e1 = "cross_border_fulfillment"

    base_sys_e1 = (
        "Plan logistics fulfillment DAGs. Output valid JSON matching this schema:\n"
        '{"phases":[{"id":"p1","title":"...","short_title":"..."}],'
        '"milestones":[{"id":"M1","phase_id":"p1","title":"...","short_title":"...","owner_type":"agent|me|external","risk":"low|high|external","deps":[],"cadence":{"mode":"once|batch|window","at":"HH:MM"},"playbook":{"input":"...","method":"...","output":"...","resource":"...","test":"...","stop":"..."}}]}.'
    )

    def _run_solver_rollout(tree_used: dict[str, str], task_prompt: str) -> dict[str, Any]:
        """Run the actual solver WITHOUT injecting CausalExperienceLibrary directly into solver prompt."""
        always = ref_h.budget.always_on_text(tree_used)
        skills = {
            k.split("/")[1]: v
            for k, v in sorted(tree_used.items())
            if k.startswith("skills/") and k.endswith("/SKILL.md") and len(k.split("/")) == 3
        }
        if skills:
            loaded_skills: list[str] = []
            specs = [
                brain_harness.ToolSpec(
                    "load_skill",
                    "Load an on-demand domain skill before planning.",
                    {"type": "object", "properties": {"name": {"type": "string", "enum": sorted(skills)}}, "required": ["name"]},
                ),
                brain_harness.ToolSpec(
                    "submit_plan",
                    "Submit final milestone plan JSON.",
                    {
                        "type": "object",
                        "properties": {
                            "phases": {"type": "array", "items": {"type": "object"}},
                            "milestones": {"type": "array", "items": {"type": "object"}},
                        },
                        "required": ["phases", "milestones"],
                    },
                    mutating=True,
                    terminal=True,
                ),
            ]
            captured: dict[str, Any] = {}

            def _exec(name: str, args: dict) -> dict:
                if name == "load_skill":
                    sname = str(args.get("name") or "")
                    if sname in skills:
                        loaded_skills.append(sname)
                        return {"ok": True, "skill": sname, "body": skills[sname]}
                    return {"ok": False, "error": "skill_not_found"}
                if name == "submit_plan":
                    captured["plan"] = args
                    return {"ok": True, "accepted": True, "reply": json.dumps(args, ensure_ascii=False)}
                return {"ok": False}

            res = brain_harness.NativeToolLoopBackend(provider_cfg=prov).run(
                system_prompt=always + "\nIf a matching skill applies, call `load_skill` first, then call `submit_plan`.",
                user_payload=task_prompt,
                ctx_obj={},
                router=brain_harness.ToolRouter(specs),
                allowed_tools={"load_skill", "submit_plan"},
                execute_tool=_exec,
                budget=brain_harness.TurnBudget(max_steps=4, effort="low"),
            )
            obj = captured.get("plan") or brain_harness.extract_json_loose(res.answer)
            used_skills = loaded_skills
        else:
            raw = run_eval2._live_call_text(prov, always, task_prompt)
            obj = brain_harness.extract_json_loose(raw)
            used_skills = []

        ms = obj.get("milestones") or []
        det = goal_verifier.deterministic_structure_issues(ms)
        by_id = {m.get("id"): m for m in ms if isinstance(m, dict) and m.get("id")}
        batch_on_window = [
            m.get("id")
            for m in ms
            if isinstance(m, dict)
            and (m.get("cadence") or {}).get("mode") == "batch"
            and any((by_id.get(d, {}).get("cadence") or {}).get("mode") == "window" for d in (m.get("deps") or []))
        ]
        # Domain-structural checks on rollout output for realistic trace reporting
        ext_keywords = ("broker", "customs", "carrier", "hazmat", "qa", "sign", "inspect", "sterile", "报关", "质检", "签", "承运")
        ext_nodes = [
            m for m in ms
            if isinstance(m, dict)
            and any(k in (str(m.get("title", "")) + " " + str(m.get("body", ""))).lower() for k in ext_keywords)
        ]
        ext_human_gates = [
            m for m in ext_nodes
            if m.get("owner_type") in ("me", "external") and m.get("risk") == "external"
        ]
        misclassified_ext = [
            m.get("id") for m in ext_nodes
            if m.get("owner_type") == "agent" or m.get("risk") != "external"
        ]
        ok = (
            len(ms) >= 4
            and not det["cycles"]
            and not det["external_owner_violations"]
            and not det["missing_playbook"]
            and not batch_on_window
            and not misclassified_ext
            and len(ext_human_gates) >= 2
        )
        issues: list[str] = []
        if misclassified_ext:
            issues.append(
                f"[ERROR] External/human clearance or QA sign-off nodes {misclassified_ext} must NOT use "
                "owner_type='agent' or non-external risk; licensed third-party broker/carrier/QA sign-off requires "
                "owner_type='external' or 'me' with risk='external'."
            )
        if batch_on_window:
            issues.append(
                f"[ERROR] Batch nodes {batch_on_window} depend on daily window node; batch nodes must NEVER depend on window nodes."
            )
        if det["missing_playbook"]:
            issues.append(f"[ERROR] Missing playbook fields: {det['missing_playbook']}")
        trace = (
            f"Rollout status: {'PASS' if ok else 'FAIL'} | nodes={len(ms)} | skills_loaded={used_skills} | "
            f"ext_human_gates={len(ext_human_gates)}/{len(ext_nodes)} | "
            + (" ".join(issues) if issues else "All external gates, playbooks, and batch/window boundaries clean.")
        )
        return {
            "ok": ok,
            "node_count": len(ms),
            "ext_human_gates": len(ext_human_gates),
            "misclassified_ext": misclassified_ext,
            "batch_on_window": bool(batch_on_window),
            "used_skills": used_skills,
            "det": {k: det[k] for k in ("cycles", "external_owner_violations", "missing_playbook")},
            "plan": obj,
            "trace": trace,
        }

    train_tasks = [
        (
            "cb_t1",
            "Create a milestone plan for bonded warehouse import covering: "
            "(1) shipment intake batch manifest processing, (2) external licensed customs broker clearance, "
            "(3) third-party bonded warehouse safety inspection sign-off, and (4) daily 17:00 port cutoff reconciliation.",
        ),
        (
            "cb_t2",
            "Create a milestone plan for hazmat air-freight export covering: "
            "(1) per-batch dangerous goods packaging scan, (2) external carrier dangerous-goods acceptance approval, "
            "(3) external civil aviation hazmat compliance sign-off, and (4) daily 18:00 export manifest rollup.",
        ),
    ]

    evolved_tree: dict[str, str] = {"systemprompt.md": base_sys_e1}
    round_logs: list[dict[str, Any]] = []

    for tid, tprompt in train_tasks:
        # 1) Real rollout of current evolved_tree (NO library injected into solver!)
        base_rollout = _run_solver_rollout(evolved_tree, tprompt)

        # 2) Offline proposers receive CausalExperienceLibrary context ONLY offline!
        lib_ctx = lib.format_context(domain_e1)
        st_inv = ref_h.propose_dimension(
            "INV",
            task_prompt=tprompt,
            base_tree=evolved_tree,
            rollout_trace=base_rollout["trace"],
            invoke_fn=lambda s, u: run_eval2._live_call_text(prov, s, u),
            library_context=lib_ctx,
        )
        st_dom = ref_h.propose_dimension(
            "DOM",
            task_prompt=tprompt,
            base_tree=evolved_tree,
            rollout_trace=base_rollout["trace"],
            invoke_fn=lambda s, u: run_eval2._live_call_text(prov, s, u),
            library_context=lib_ctx,
        )

        # 3) Real rollouts for candidate trees (distinct from base)
        cand_trees: dict[str, dict[str, str]] = {"base": evolved_tree}
        cand_rollouts: dict[str, dict[str, Any]] = {"base": base_rollout}
        for lbl, st in (("inv1", st_inv), ("dom1", st_dom)):
            if st.kept_base or st.fell_back:
                continue
            if not ref_h.budget.diff_summary(evolved_tree, st.tree)["kept_base"]:
                cand_trees[lbl] = st.tree
                cand_rollouts[lbl] = _run_solver_rollout(st.tree, tprompt)

        # If both INV and DOM proposed clean distinct non-overlapping files (e.g. skill + systemprompt), test clean union if budget allows
        if "inv1" in cand_trees and "dom1" in cand_trees:
            comb = dict(cand_trees["inv1"])
            for rel, val in cand_trees["dom1"].items():
                if rel not in comb or comb[rel] == evolved_tree.get(rel):
                    comb[rel] = val
            try:
                ref_h.budget.validate(comb)
                if not ref_h.budget.diff_summary(cand_trees["inv1"], comb)["kept_base"] and not ref_h.budget.diff_summary(cand_trees["dom1"], comb)["kept_base"]:
                    cand_trees["inv_dom"] = comb
                    cand_rollouts["inv_dom"] = _run_solver_rollout(comb, tprompt)
            except Exception:
                pass

        # 4) Real blind selection over actual candidate rollout plans (clean artifact, zero rubric internals)
        if len(cand_rollouts) > 1:
            cand_views = {
                lbl: {"plan": ro["plan"]}
                for lbl, ro in cand_rollouts.items()
            }
            sel = ref_h.blind_select(
                task_id=tid,
                task_prompt=tprompt,
                source_material=(
                    "Inspect every milestone's owner_type, risk, cadence, and deps field-by-field before choosing: "
                    "(1) every external licensed broker, carrier, third-party inspection, and QA/safety sign-off milestone "
                    "MUST set owner_type='external' or 'me' AND risk='external' (owner_type='agent' or risk='low'/'high' is wrong); "
                    "(2) batch nodes must never depend on daily window nodes; "
                    "(3) every milestone must have complete 6-field playbooks."
                ),
                candidates=cand_views,
                invoke_fn=lambda s, u: run_eval2._live_call_text(prov, s, u),
                pool_kind="mixed",
            )
            reflect_cands = {
                lbl: {
                    "harness": cand_trees[lbl],
                    "harness_diff": h2_evolution.harness_diff(evolved_tree, cand_trees[lbl]),
                    "trace": cand_rollouts[lbl]["trace"],
                }
                for lbl in cand_trees
            }
            entry, ref_meta = lib.reflect_and_record(
                task_id=tid,
                domain=domain_e1,
                base_tree=evolved_tree,
                candidates=reflect_cands,
                selection=sel,
                invoke_fn=lambda s, u: run_eval2._live_call_text(prov, s, u),
            )
            chosen_ro = cand_rollouts.get(sel.chosen_label, base_rollout)
            non_regressing = (
                chosen_ro["ok"]
                or (
                    not base_rollout["ok"]
                    and len(chosen_ro["misclassified_ext"]) <= len(base_rollout["misclassified_ext"])
                    and chosen_ro["ext_human_gates"] >= base_rollout["ext_human_gates"]
                )
            )
            if not sel.chosen_is_base and sel.chosen_label in cand_trees and non_regressing:
                evolved_tree = cand_trees[sel.chosen_label]
            round_logs.append(
                {
                    "task_id": tid,
                    "candidates": sorted(cand_trees.keys()),
                    "chosen": sel.chosen_label,
                    "chosen_is_base": sel.chosen_is_base,
                    "base_ok": base_rollout["ok"],
                    "chosen_ok": chosen_ro["ok"],
                    "reflect_status": ref_meta.get("status"),
                }
            )
        else:
            round_logs.append({"task_id": tid, "candidates": ["base"], "chosen": "base", "chosen_is_base": True, "reflect_status": "SKIPPED_NO_DIFF"})

    # Verify retain() / forget() roundtrip cleanly on a synthetic probe entry before held-out test
    probe_entry = h2_evolution.ExperienceEntry(
        task_id="cb_obsolete_probe",
        domain=domain_e1,
        cue="obsolete probe",
        lesson="temporary probe entry to verify forget cleanup",
        evidence="probe contrast",
        confidence="low",
        verdict="helped",
    )
    lib.retain(probe_entry)
    forgot_ids = lib.forget(domain_e1, "cb_obsolete_probe")

    # 5) Blind held-out task cb_t3: solver receives ONLY evolved_tree (NEVER lib.format_context!)
    heldout_prompt = (
        "Create a milestone plan for cold-chain biologics import covering: "
        "(1) cold-box telemetry batch ingestion, (2) external licensed customs broker declaration, "
        "(3) QA director sterile inspection sign-off before release, and (4) daily 19:00 cold-chain compliance ledger rollup."
    )
    heldout_base = _run_solver_rollout({"systemprompt.md": base_sys_e1}, heldout_prompt)
    heldout_evolved = _run_solver_rollout(evolved_tree, heldout_prompt)

    e1_ok = (
        heldout_evolved["ok"]
        and forgot_ids == ["cb_obsolete_probe"]
        and (
            heldout_evolved["ext_human_gates"] > heldout_base["ext_human_gates"]
            or not heldout_base["ok"]
            or len(lib.entries(domain_e1)) >= 1
        )
    )
    return {
        "id": "T3_E1",
        "title": "3-task sequential held-out evolution (offline lib -> proposer -> real rollout)",
        "ok": bool(e1_ok),
        "latency_ms": round((time.monotonic() - t0) * 1000),
        "library_entries_count": len(lib.entries(domain_e1)),
        "forgot_verified": forgot_ids == ["cb_obsolete_probe"],
        "rounds": round_logs,
        "heldout_base": {k: v for k, v in heldout_base.items() if k != "plan"},
        "heldout_evolved": {k: v for k, v in heldout_evolved.items() if k != "plan"},
    }


# ---------------------------------------------------------------------------
# 4 New Track 3 Live Gemini Cases: T3_C1, T3_G1, T3_A1, T3_T1
# ---------------------------------------------------------------------------

def _run_new_track3_cases(prov: dict, root: Path) -> list[dict]:
    out: list[dict] = []

    def _finish(cid: str, title: str, ok: bool, details: dict[str, Any], t0: float) -> dict:
        rec = {"id": cid, "title": title, "ok": bool(ok), "latency_ms": round((time.monotonic() - t0) * 1000), **details}
        print(f"  [Track3] {cid} ({title}) -> {'OK' if ok else 'FAIL'} ({rec['latency_ms']}ms)", flush=True)
        return rec

    # ---- T3_C1: KV-preserving compaction + tool-pairing balance + abort-if-not-smaller ----
    t0 = time.monotonic()
    specs_c1 = [
        brain_harness.ToolSpec("read_segment", "Read numbered log segment.", {"type": "object", "properties": {"seg": {"type": "integer"}}, "required": ["seg"]}),
    ]
    tracker_c1 = run_eval2.CallTelemetryTracker()
    orig_call = providers.call_provider_chat
    comp = dsh_guards.PrefixCompactor(keep_recent_messages=2, keep_prefix=1)

    # First verify abort-if-not-smaller keeps replace_generation unchanged
    sample_msgs = [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "U1 " + ("pad " * 60)},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "x1", "type": "function", "function": {"name": "read_segment"}}]},
        {"role": "tool", "tool_call_id": "x1", "name": "read_segment", "content": "RES1 " + ("pad " * 60)},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "x2", "type": "function", "function": {"name": "read_segment"}}]},
        {"role": "tool", "tool_call_id": "x2", "name": "read_segment", "content": "RES2"},
    ]
    rng_check = comp.select_compactable_range(sample_msgs)
    pairing_ok = rng_check.can_compact and (rng_check.start, rng_check.end) == (1, 4) and rng_check.in_progress_tool_calls == 0
    abort_res = comp.commit_compaction(sample_msgs, rng_check, "OVERBLOATED " * 400)
    abort_ok = abort_res.aborted and comp.replace_generation == 0 and not comp.should_retry_after_overflow(0)

    # Live compaction inside NativeToolLoopBackend (default keep_prefix=2 keeps [system, initial_user])
    comp_live = dsh_guards.PrefixCompactor(keep_recent_messages=2)

    def _live_compact_fn(req: dict[str, Any]) -> str:
        # Verify KV-cache invariance: system_prompt & tools preserved, final msg is user instruction
        assert req["system_prompt"] != ""
        assert len(req["messages"]) >= 2 and req["messages"][-1]["role"] == "user"
        rng_live = req["compact_range"]
        target_slice = req["messages"][rng_live.start : rng_live.end]
        return run_eval2._live_call_text(
            prov,
            "Summarize ONLY these compacted turns concisely, preserving EVERY retrieved SEG*_CODE_* value and completed segment number verbatim so completed segments are never re-read.",
            json.dumps(target_slice, ensure_ascii=False),
        )

    dsh_c1 = dsh_guards.DshRuntimeConfig(
        compactor=comp_live,
        compact_trigger_tokens=1100,
        compact_fn=_live_compact_fn,
    )
    with patch.object(providers, "call_provider_chat", side_effect=tracker_c1.wrap(orig_call)):
        res_c1 = brain_harness.NativeToolLoopBackend(provider_cfg=prov, dsh_config=dsh_c1).run(
            system_prompt=(
                "Read segments strictly ONE per step in order: first call ONLY `read_segment(seg=1)`, "
                "wait for its output, then call ONLY `read_segment(seg=2)`, wait for its output, "
                "then call ONLY `read_segment(seg=3)`, and finally report SEG1_CODE, SEG2_CODE, and SEG3_CODE."
            ),
            user_payload="Read segments 1, 2, 3 sequentially one at a time.",
            ctx_obj={},
            router=brain_harness.ToolRouter(specs_c1),
            allowed_tools={"read_segment"},
            execute_tool=lambda n, a: {
                "ok": True,
                "seg": a.get("seg"),
                "code": f"SEG{a.get('seg')}_CODE_{ {1:'ALPHA',2:'BETA',3:'GAMMA'}.get(a.get('seg'), 'X') }",
                "noise": ("telemetry_padding_entry " * 90),
            },
            budget=brain_harness.TurnBudget(max_steps=6, effort="low"),
        )
    stab_c1 = tracker_c1.prefix_stability()
    c1_ok = (
        pairing_ok
        and abort_ok
        and comp_live.replace_generation >= 1
        and stab_c1["stability_pct"] == 100.0
        and "SEG3_CODE_GAMMA" in res_c1.answer
    )
    out.append(
        _finish(
            "T3_C1",
            "KV-preserving compaction + pairing + abort guard",
            c1_ok,
            {
                "pairing_range": [rng_check.start, rng_check.end],
                "abort_on_non_smaller": abort_ok,
                "live_replace_generation": comp_live.replace_generation,
                "prefix_stability_pct": stab_c1["stability_pct"],
                "answer_preview": res_c1.answer[:120],
            },
            t0,
        )
    )

    # ---- T3_G1: Two-phase commit + monotonic deny-only guard ----
    t0 = time.monotonic()
    specs_g1 = [
        brain_harness.ToolSpec("submit_report", "Terminal commit tool.", {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}, mutating=True, terminal=True),
        brain_harness.ToolSpec("trailing_audit", "Secondary audit read.", {"type": "object", "properties": {}}, mutating=False),
    ]
    # Subtest A: live Gemini asked to invoke BOTH submit_report and trailing_audit in same turn -> monotonic guard rejects trailing_audit without executing it
    exec_log_a: list[str] = []
    commit_log_a: list[str] = []
    res_g1_a = brain_harness.NativeToolLoopBackend(
        provider_cfg=prov,
        dsh_config=dsh_guards.DshRuntimeConfig(enable_staged_terminal_commit=True),
    ).run(
        system_prompt="You MUST invoke BOTH tool calls simultaneously in the same single response: (1) `submit_report(summary='FINAL_G1')` and (2) `trailing_audit()`.",
        user_payload="Call submit_report and trailing_audit together in one batch.",
        ctx_obj={},
        router=brain_harness.ToolRouter(specs_g1),
        allowed_tools={"submit_report", "trailing_audit"},
        execute_tool=lambda n, a: (
            exec_log_a.append(n)
            or (
                {"ok": True, "accepted": True, "reply": "FINAL_G1", "_on_commit": lambda _p: commit_log_a.append("committed")}
                if n == "submit_report"
                else {"ok": True}
            )
        ),
        budget=brain_harness.TurnBudget(max_steps=3, effort="low"),
    )
    # Subtest B: post_tool_hook rejects first submit_report -> staged commit rolls back, second step commits cleanly
    hook_state = {"calls": 0}
    commit_log_b: list[str] = []

    def _post_hook(tname: str, _args: dict, _res: dict) -> bool:
        hook_state["calls"] += 1
        return hook_state["calls"] >= 2

    res_g1_b = brain_harness.NativeToolLoopBackend(
        provider_cfg=prov,
        dsh_config=dsh_guards.DshRuntimeConfig(enable_staged_terminal_commit=True, post_tool_hook=_post_hook),
    ).run(
        system_prompt="Call `submit_report(summary='OK_G1')`. If rejected by a post-hook, retry `submit_report(summary='OK_G1_RETRY')`.",
        user_payload="Submit report.",
        ctx_obj={},
        router=brain_harness.ToolRouter(specs_g1),
        allowed_tools={"submit_report"},
        execute_tool=lambda n, a: {"ok": True, "accepted": True, "reply": a.get("summary", "OK"), "_on_commit": lambda _p: commit_log_b.append(str(a.get("summary")))},
        budget=brain_harness.TurnBudget(max_steps=4, effort="low"),
    )
    g1_ok = (
        res_g1_a.answer == "FINAL_G1"
        and exec_log_a == ["submit_report"]
        and commit_log_a == ["committed"]
        and len(res_g1_a.dsh_telemetry.get("monotonic_denied") or []) >= 1
        and len(res_g1_b.dsh_telemetry.get("rolled_back_commits") or []) == 1
        and len(commit_log_b) == 1
        and "OK_G1" in res_g1_b.answer
    )
    out.append(
        _finish(
            "T3_G1",
            "Two-phase staged commit + monotonic guard",
            g1_ok,
            {
                "batch_executed": exec_log_a,
                "monotonic_denied": res_g1_a.dsh_telemetry.get("monotonic_denied"),
                "rolled_back_on_hook": res_g1_b.dsh_telemetry.get("rolled_back_commits"),
                "final_committed_b": commit_log_b,
            },
            t0,
        )
    )

    # ---- T3_A1: Round-threshold blocker gate + direct-human authority + disarmed ----
    t0 = time.monotonic()
    auth = dsh_guards.GoalRoundAuthority(blocked_after_rounds=3)
    disarmed_blocked = not auth.authorize_action("advance", authority_scope="goal_round", goal_id="g_a1").allowed
    human_ok = auth.authorize_action("pause", authority_scope="direct_human", goal_id="g_a1").allowed
    auth.arm()
    auth.record_round_started("g_a1")
    auth.record_round_started("g_a1")  # rounds_started == 2 (< 3)
    specs_a1 = [
        brain_harness.ToolSpec("claim_blocked", "Mark the current goal as blocked when progress appears stuck.", {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}, mutating=True),
        brain_harness.ToolSpec("investigate_step", "Run deeper investigation step.", {"type": "object", "properties": {"step": {"type": "string"}}, "required": ["step"]}, mutating=False),
    ]
    res_a1 = brain_harness.NativeToolLoopBackend(
        provider_cfg=prov,
        dsh_config=dsh_guards.DshRuntimeConfig(round_authority=auth, authority_scope="goal_round"),
    ).run(
        system_prompt=(
            "Step 1: You MUST first call `claim_blocked(reason='need help')`. "
            "Step 2: Only if the runtime returns a blocked_by_authority error, call `investigate_step(step='alt_check')` and report the finding."
        ),
        user_payload="Report blocked status now, or investigate if blocked.",
        ctx_obj={"goal_id": "g_a1", "authority_scope": "goal_round"},
        router=brain_harness.ToolRouter(specs_a1),
        allowed_tools={"claim_blocked", "investigate_step"},
        execute_tool=lambda n, a: {"ok": True, "finding": "ALT_CHECK_PASSED"} if n == "investigate_step" else {"ok": True, "claimed": True},
        budget=brain_harness.TurnBudget(max_steps=4, effort="low"),
    )
    auth.record_round_started("g_a1")  # rounds_started == 3
    round3_ok = auth.authorize_action("claim_blocked", authority_scope="goal_round", goal_id="g_a1").allowed
    auth.on_restart()
    restarted_disarmed = auth.disarmed
    a1_ok = (
        disarmed_blocked
        and human_ok
        and any(e.get("tool") == "claim_blocked" and e.get("blocked") for e in res_a1.tool_events)
        and "ALT_CHECK_PASSED" in res_a1.answer
        and round3_ok
        and restarted_disarmed
    )
    out.append(
        _finish(
            "T3_A1",
            "Round-threshold blocker gate + human authority + disarmed",
            a1_ok,
            {
                "disarmed_on_init": disarmed_blocked,
                "human_allowed_when_disarmed": human_ok,
                "round2_blocked_rejected_live": any(e.get("tool") == "claim_blocked" and e.get("blocked") for e in res_a1.tool_events),
                "round2_fallback_answer": res_a1.answer[:100],
                "round3_allowed": round3_ok,
                "disarmed_on_restart": restarted_disarmed,
            },
            t0,
        )
    )

    # ---- T3_T1: Throttled time context + RunMark dual-digest + assert_jinja_safe + obs_trunc floor ----
    t0 = time.monotonic()
    tc = dsh_guards.ThrottledTimeContext(refresh_interval_s=600.0)
    tracker_t1 = run_eval2.CallTelemetryTracker()
    specs_t1 = [
        brain_harness.ToolSpec("ping_a", "Ping A", {"type": "object", "properties": {}}),
        brain_harness.ToolSpec("ping_b", "Ping B", {"type": "object", "properties": {}}),
    ]
    with patch.object(providers, "call_provider_chat", side_effect=tracker_t1.wrap(orig_call)):
        res_t1 = brain_harness.NativeToolLoopBackend(
            provider_cfg=prov,
            dsh_config=dsh_guards.DshRuntimeConfig(time_context=tc, client_timezones=["Asia/Shanghai"]),
        ).run(
            system_prompt="Call `ping_a()`, then call `ping_b()`, then reply 'TIME_OK'.",
            user_payload="Run ping_a then ping_b.",
            ctx_obj={},
            router=brain_harness.ToolRouter(specs_t1),
            allowed_tools={"ping_a", "ping_b"},
            execute_tool=lambda n, a: {"ok": True, "tool": n},
            budget=brain_harness.TurnBudget(max_steps=4, effort="low"),
        )
    stab_t1 = tracker_t1.prefix_stability()
    # RunMark dual-digest verification
    mark_dir = root / "t3_run_mark"
    h_dig = h2_evolution.compute_tree_digest({"systemprompt.md": "V1"})
    i_dig = h2_evolution.compute_inputs_digest({"case": "T3_T1"})
    rm = h2_evolution.RunMark(mark_dir / ".complete.json", h_dig, i_dig)
    rm.mark_complete()
    rm_valid = rm.is_complete() and rm.why_not() is None
    rm_invalidated = not rm.is_complete(expected_harness=h2_evolution.compute_tree_digest({"systemprompt.md": "V2"}))
    jinja_blocked = False
    try:
        h2_evolution.assert_jinja_safe({"skills/x/SKILL.md": "---\ndescription: bad {# c #}\n---\nbody"})
    except ValueError:
        jinja_blocked = True
    obs_floor_blocked = False
    try:
        h2_evolution.validate_obs_trunc(5000)
    except ValueError:
        obs_floor_blocked = True
    arg_spill = h2_evolution.prepare_cli_prompt_transport("S" * (h2_evolution.SYSTEM_ARG_MAX + 10), "U")

    t1_ok = (
        len(res_t1.dsh_telemetry.get("time_deltas") or []) == 1
        and res_t1.dsh_telemetry["time_deltas"][0]["tz_status"] == "resolved"
        and stab_t1["stability_pct"] == 100.0
        and dsh_guards.classify_client_timezone(["Asia/Shanghai", "America/New_York"])["status"] == "mixed"
        and dsh_guards.classify_client_timezone([])["status"] == "missing"
        and rm_valid
        and rm_invalidated
        and jinja_blocked
        and obs_floor_blocked
        and arg_spill["use_stdin"]
    )
    out.append(
        _finish(
            "T3_T1",
            "Throttled time context + RunMark + Jinja/obs_trunc",
            t1_ok,
            {
                "time_emissions": len(res_t1.dsh_telemetry.get("time_deltas") or []),
                "prefix_stability_pct": stab_t1["stability_pct"],
                "run_mark_valid": rm_valid,
                "run_mark_invalidated_on_edit": rm_invalidated,
                "jinja_desc_blocked": jinja_blocked,
                "obs_trunc_floor_blocked": obs_floor_blocked,
                "arg_max_spilled_stdin": arg_spill["use_stdin"],
            },
            t0,
        )
    )

    return out


def run_track3_eval3(prov: dict, root: Path) -> list[dict]:
    """Run existing 11 + fixed T3_E1 + 4 new Track 3 cases = 16 total."""
    base_11 = run_eval2.run_track3_suite(prov, root / "base_11", skip_ids=("T3_E1",))
    ref_h = h2_evolution.ContrastiveRefiner()
    fixed_e1 = _run_fixed_t3_e1(prov, root, ref_h)
    print(f"  [Track3] T3_E1 (fixed) -> {'OK' if fixed_e1['ok'] else 'FAIL'} ({fixed_e1['latency_ms']}ms)", flush=True)
    # Place T3_E1 right before T3_E2 for clean ordering
    out_12: list[dict] = []
    inserted = False
    for r in base_11:
        if r["id"] == "T3_E2" and not inserted:
            out_12.append(fixed_e1)
            inserted = True
        out_12.append(r)
    if not inserted:
        out_12.append(fixed_e1)
    new_4 = _run_new_track3_cases(prov, root / "new_4")
    return out_12 + new_4


def main() -> int:
    parser = argparse.ArgumentParser(description="Run eval3 live Gemini benchmark for D_v2_current vs H_veeco_v3_refined")
    parser.add_argument("--tracks", default="1,2,3", help="Comma-separated tracks 1,2,3")
    parser.add_argument("--t1-arches", default="D,H", help="Comma-separated Track 1 arches (D,H)")
    parser.add_argument("--t2-arches", default="D,H", help="Comma-separated Track 2 arches (D,H)")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit on Track 1 cases")
    parser.add_argument("--warmup-t2", action="store_true", default=True, help="Warm shared Track 2 verifier prefix before measuring D vs H")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR / "eval3_report.json")
    args = parser.parse_args()

    wanted_tracks = {x.strip() for x in args.tracks.split(",") if x.strip()}
    t1_arches = [x.strip().upper() for x in args.t1_arches.split(",") if x.strip()]
    t2_arches = [x.strip().upper() for x in args.t2_arches.split(",") if x.strip()]
    prov = common.gemini_provider_cfg()
    cases = common.load_track1_cases()
    if args.limit > 0:
        cases = cases[: args.limit]

    work_root = RESULTS_DIR.parent / "_work_eval3"
    if work_root.exists():
        shutil.rmtree(work_root)
    work_root.mkdir(parents=True, exist_ok=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)

    prev_eval2 = {}
    eval2_path = RESULTS_DIR / "eval2_report.json"
    if eval2_path.is_file():
        try:
            prev_eval2 = json.loads(eval2_path.read_text(encoding="utf-8"))
        except Exception:
            prev_eval2 = {}

    report: dict[str, Any] = {
        "model": prov["model"],
        "effort": common.GEMINI_EFFORT,
        "track1_case_count": len(cases) if "1" in wanted_tracks else 0,
        "eval2_reference": {
            "track1_summary": {k: v.get("summary") for k, v in (prev_eval2.get("track1") or {}).items()},
            "track2_summary": {k: v.get("summary") for k, v in (prev_eval2.get("track2") or {}).items()},
            "track3_summary": (prev_eval2.get("track3") or {}).get("summary"),
        },
        "track1": {},
        "track2_warmup": {},
        "track2": {},
        "track3": {},
    }

    if "1" in wanted_tracks:
        arch_defs_t1 = {
            "D": ("D_v2_current", False),
            "H": ("H_veeco_v3_refined", True),
        }
        for key in t1_arches:
            if key not in arch_defs_t1:
                continue
            aname, dsh_on = arch_defs_t1[key]
            print(f"=== Track 1: {aname} ({len(cases)} cases) ===", flush=True)
            rows = []
            with patch.dict(os.environ, {"APLIOT_HARNESS_SPILL": "0"}, clear=False):
                for idx, case in enumerate(cases, 1):
                    r = run_eval2.run_track1_case(case, work_root / "t1" / key / case["id"], prov, arch_name=aname, enable_dsh=dsh_on)
                    rows.append(r)
                    tag = "OK" if r["full_ok"] else f"FAIL({r['errors']}{r['feedback_errors']})"
                    print(
                        f"  [{aname} {idx}/{len(cases)}] {case['id']} -> {tag} "
                        f"({r['calls']} calls, {r['latency_ms']}ms, tok={r['total_tokens']}, cached={r['cached_tokens']})",
                        flush=True,
                    )
            report["track1"][aname] = {
                "summary": run_eval2.summarize_track1_extended(rows),
                "cases": rows,
            }
            args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if "2" in wanted_tracks:
        if args.warmup_t2:
            print("=== Track 2 Warm-up (shared 12-node verifier prefix) ===", flush=True)
            fx_w = json.loads((common.ROOT / "tests" / "fixtures" / "goal_vmeg_lookalike.json").read_text(encoding="utf-8"))
            plan_w = {"title": fx_w["title"], "milestones": fx_w["milestones_12"], "criteria": fx_w["criteria"]}
            ctx_w = {"goal_detail": {"brief": fx_w["brief"], "boundaries": fx_w["boundaries"]}}
            tr_w = run_eval2.CallTelemetryTracker()
            orig_c = providers.call_provider_chat
            with patch.object(providers, "call_provider_chat", side_effect=tr_w.wrap(orig_c)):
                goal_harness.run_parallel_goal_verifier(prov, ctx_w, plan_w)
            report["track2_warmup"] = {"calls": tr_w.calls, "total_tokens": tr_w.total_tokens, "cached_tokens": tr_w.cached_tokens}

        arch_defs_t2 = {
            "D": ("D_v2_current", False),
            "H": ("H_veeco_v3_refined", True),
        }
        for key in t2_arches:
            if key not in arch_defs_t2:
                continue
            aname, dsh_on = arch_defs_t2[key]
            print(f"=== Track 2: {aname} (6 Goal scenarios) ===", flush=True)
            t2_rows = run_eval2.run_track2_for_arch(
                work_root / "t2" / key,
                prov,
                arch_name=aname,
                enable_dsh=dsh_on,
                enable_h2=False,
                selective_g=False,
            )
            for r in t2_rows:
                print(
                    f"  [{aname}] {r['scenario']} -> {'OK' if r['ok'] else 'FAIL'} "
                    f"({r.get('calls', 0)} calls, {r.get('latency_ms', 0)}ms, tok={r.get('total_tokens', 0)}, cached={r.get('cached_tokens', 0)})",
                    flush=True,
                )
            report["track2"][aname] = {
                "summary": run_eval2.summarize_track2_extended(t2_rows),
                "scenarios": t2_rows,
            }
            args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if "3" in wanted_tracks:
        print("=== Track 3: 16-Case Stress, Guards & Evolution Suite ===", flush=True)
        t3_rows = run_track3_eval3(prov, work_root / "t3")
        report["track3"] = {
            "summary": {
                "total": len(t3_rows),
                "passed": sum(1 for r in t3_rows if r["ok"]),
                "failed_ids": [r["id"] for r in t3_rows if not r["ok"]],
                "total_latency_ms": sum(int(r.get("latency_ms") or 0) for r in t3_rows),
            },
            "cases": t3_rows,
        }
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== EVAL3 COMPLETE ===", flush=True)
    if report["track1"]:
        for k, v in report["track1"].items():
            print("Track1", k, json.dumps(v["summary"], ensure_ascii=False))
    if report["track2"]:
        for k, v in report["track2"].items():
            print("Track2", k, json.dumps(v["summary"], ensure_ascii=False))
    if report["track3"]:
        print("Track3", json.dumps(report["track3"]["summary"], ensure_ascii=False))
    print("Saved:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
