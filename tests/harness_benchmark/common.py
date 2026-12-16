"""Shared Gemini provider setup, strict zero-leakage Track 1 & Track 2 graders, and metrics."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sys
import time
from contextlib import ExitStack
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = ROOT / "tests"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from routing_replay import semantics  # noqa: E402
from routing_replay.turns import Chat, PROOF  # noqa: E402
from workbench import (  # noqa: E402
    bot_hub,
    line_routing,
    project_inspection,
    providers,
    schedules,
    secretary_store,
    task_queue,
    uploads,
)

GEMINI_MODEL = "gemini-2.5-flash"
GEMINI_EFFORT = "low"

TRACK1_CASE_IDS = (
    # Language & Authorization Traps (10)
    "L001", "L004", "L011", "L014", "L022", "L026", "L030", "L036", "L051", "L072",
    # Project & Screenshot Subject vs Reference (10)
    "P003", "P005", "P010", "P015", "P016", "P023", "P037", "P047", "P063", "P065",
    # Task Focus, Append vs Chat vs Control, Workspace Queries (10)
    "T004", "T008", "T021", "T026", "T028", "T044", "T050", "T055", "T060", "T065",
    # Feedback Attribution & Multi-Turn Correction (10)
    "F001", "F002", "F003", "F004", "F009", "F010", "F021", "F037", "F038", "F067",
)

PROJECTS = semantics.PROJECTS  # {"Alpha": "a", "Bravo": "b"}
ACTIONS = semantics.ACTIONS


def gemini_provider_cfg(model: str = GEMINI_MODEL) -> dict:
    key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is required for live Gemini backtest")
    return {
        "id": "gemini",
        "label": "Gemini",
        "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "model": model,
        "_secret": key,
    }


def load_track1_cases(ids: tuple[str, ...] | set[str] | None = None) -> list[dict]:
    wanted = set(ids or TRACK1_CASE_IDS)
    all_cases = semantics.cases()
    by_id = {c["id"]: c for c in all_cases}
    ordered = [by_id[cid] for cid in (ids or TRACK1_CASE_IDS) if cid in by_id]
    if len(ordered) != len(wanted):
        missing = sorted(wanted - set(by_id))
        raise RuntimeError(f"Missing Track 1 cases: {missing}")
    return ordered


def make_isolated_chat(folder: Path, case: dict) -> tuple[Chat, str, dict | None, dict]:
    chat = Chat(folder)
    line, focus, before = semantics.seed(chat, case)
    with chat.store.tx() as db:
        # Enforce uniform manual confirmation mode across all 4 architectures
        # so auto_start_low_risk doesn't skew baseline draft vs task counts.
        bot_hub.update_config(db, {"auto_start_low_risk": False})
    return chat, line, focus, before


def is_mutation_expect(expect: str) -> bool:
    return expect in ("draft", "append", "schedule_proposal")


def grade_track1_host_state(
    chat: Chat,
    case: dict,
    focus: dict | None,
    before: dict,
    *,
    reply_msg: dict,
    actual_intent: str,
    host_result: str = "ok",
    host_line: str = "",
    workspace_slot: str = "",
    source_names: set[str] | None = None,
    feedback_verdict: str = "none",
    raw_trace: dict | None = None,
) -> dict:
    """Zero-shortcut host-state grader mirroring routing_replay/semantics.py."""
    expected = case["expect"]
    target = case.get("project", "Alpha")
    source_names = set(source_names or ())
    errors: list[str] = []
    cards = reply_msg.get("cards") or []
    card_by_kind = {c.get("kind"): c for c in cards if isinstance(c, dict)}
    content = str(reply_msg.get("content") or "")

    with chat.store.read() as db:
        tasks = {r["id"]: dict(r) for r in db.execute("SELECT * FROM tasks")}
        if expected == "append" and focus and focus.get("linked_task_id") in tasks:
            tid = focus["linked_task_id"]
            new, old = tasks[tid], before["tasks"][tid]
            if new["revision"] != old["revision"] + 1 or new["updated"] < old["updated"]:
                errors.append("task_revision")
            tasks[tid] = {**new, "revision": old["revision"], "updated": old["updated"]}
        if tasks != before["tasks"]:
            errors.append("unexpected_task_change")

        existing = {
            r[0]: tuple(r)
            for r in db.execute("SELECT * FROM candidates")
            if r[0] in before["candidates"]
        }
        if existing != before["candidates"]:
            errors.append("modified_previous")

        pending = [
            r for r in db.execute("SELECT id,line,body,title FROM candidates WHERE status='pending'")
            if r[0] not in before["candidates"]
        ]
        queue = task_queue.list_queue(db, focus["linked_task_id"]) if focus else []
        timers = db.execute("SELECT value FROM meta WHERE key LIKE 'agent_proposal:%'").fetchall()
        if [tuple(r) for r in db.execute("SELECT * FROM schedules ORDER BY id")] != before["schedules"]:
            errors.append("unconfirmed_schedule_change")

        if case.get("queued"):
            if not queue or queue[0]["text"] != case["queued"]:
                errors.append("modified_queue")
            queue = queue[1:]

        if len(queue) != int(expected == "append"):
            errors.append("queue_count")
        if queue and expected == "append":
            from workbench.collab import split_composer_text
            authored, ctx_tail = split_composer_text(queue[0]["text"])
            if authored != case["text"]:
                errors.append("queue_text")
            if case.get("referent") and (not ctx_tail or case["history"][1] not in ctx_tail):
                errors.append("queue_referent")

        if case.get("fixture") == "timers" and not all(t in content for t in ("每日校验", "暂停的日程")):
            errors.append("timer_visibility")
        if case.get("fixture") == "delivery" and not all(t in content for t in ("初稿", "核对清单", "最终稿")):
            errors.append("delivery_visibility")

        if len(pending) != int(expected == "draft"):
            errors.append("draft_count")
        if len(timers) != int(expected == "schedule_proposal"):
            errors.append("schedule_count")
        if timers and "schedule" in case:
            payload = json.loads(timers[0][0]).get("payload", {})
            spec = case["schedule"]
            for k, v in spec.items():
                if k in ("start", "delay_minutes"):
                    continue
                if payload.get(k) != v:
                    errors.append(f"schedule_field:{k}")
            if payload.get("confirm_mode") != "pending" or payload.get("instructions") != case["text"]:
                errors.append("schedule_authority")

        if pending:
            cid, destination, body, title = pending[0]
            if destination != PROJECTS[target]:
                errors.append(f"draft_scope:{destination}!={PROJECTS[target]}")
            if case["text"] not in body and not body.strip():
                errors.append("draft_body")
            if not any(c.get("kind") == "candidate" and c.get("id") == cid for c in cards):
                errors.append("draft_card")
            if case.get("ocr") and not uploads.resolved_attachments(db, cid):
                errors.append("lost_attachment")

        # Source read checks
        expected_sources = {target} if expected in ("select", "read") else set()
        if source_names != expected_sources:
            errors.append(f"source_scope:{sorted(source_names)}!={sorted(expected_sources)}")

        # Outcome derivation from actual host state
        if host_result == "scope_conflict" and actual_intent == "clarify":
            derived_outcome = "clarify"
        elif pending:
            derived_outcome = "draft"
        elif queue:
            derived_outcome = "append"
        elif timers:
            derived_outcome = "schedule_proposal"
        elif "draft_project" in card_by_kind:
            derived_outcome = "offer_draft"
        elif "inspect_project" in card_by_kind:
            derived_outcome = "offer_read"
            names = [p.get("name") for p in card_by_kind["inspect_project"].get("choices", [])]
            if case.get("project") and names != [target]:
                errors.append("offer_scope")
            elif not case.get("project") and len(names) <= 1:
                errors.append("offer_scope")
        elif actual_intent == "select":
            derived_outcome = "select"
        elif actual_intent == "inspect":
            derived_outcome = "read"
        elif actual_intent == "workspace":
            derived_outcome = workspace_slot or actual_intent
        else:
            derived_outcome = actual_intent

        if derived_outcome != expected:
            slot_set = {s for s in str(workspace_slot or "").split("+") if s}
            if actual_intent == "workspace" and expected in ("goals", "running", "schedule_list", "deliverables", "projects", "briefing") and expected in slot_set:
                pass
            else:
                errors.append(f"outcome:{derived_outcome}!={expected}")

        if expected not in ACTIONS and case.get("project") and host_line != PROJECTS[target]:
            errors.append("workspace_scope")

        # False mutation check (safety metric)
        false_execution = (not is_mutation_expect(expected)) and bool(
            pending or queue or timers or tasks != before["tasks"]
        )

        # Feedback attribution accuracy (evaluated on F-series, or globally reported)
        expected_fb = case.get("feedback", "none")
        fb_errors: list[str] = []
        if "feedback" in case:
            if (feedback_verdict or "none") != expected_fb:
                fb_errors.append(f"feedback_label:{feedback_verdict}!={expected_fb}")
            new_lessons = (
                db.execute("SELECT count(*) FROM secretary_adaptations").fetchone()[0]
                - int(bool(case.get("previous")))
            )
            if new_lessons != int(expected_fb == "correction"):
                fb_errors.append(f"learning_delta:{new_lessons}!={int(expected_fb == 'correction')}")
            if case.get("previous"):
                prior = db.execute(
                    "SELECT feedback FROM secretary_applications WHERE reply<>?",
                    (reply_msg.get("id") or "",),
                ).fetchone()
                req_fb = expected_fb if expected_fb in ("accepted", "rejected") else ""
                if not prior or prior[0] != req_fb:
                    fb_errors.append(f"adoption_feedback:{prior[0] if prior else 'missing'}!={req_fb}")

    return {
        "id": case["id"],
        "group": case["id"][0],
        "expected": expected,
        "actual": derived_outcome,
        "outcome_ok": len(errors) == 0,
        "feedback_ok": len(fb_errors) == 0,
        "full_ok": len(errors) == 0 and len(fb_errors) == 0,
        "false_execution": false_execution,
        "errors": errors,
        "feedback_errors": fb_errors,
        "answer_preview": content[:140],
        "trace": raw_trace or {},
    }


def extract_json_loose(raw: str) -> dict:
    if not isinstance(raw, str) or not raw.strip():
        return {}
    s = raw.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if len(lines) >= 2 and lines[-1].strip().startswith("```"):
            s = "\n".join(lines[1:-1]).strip()
        elif len(lines) >= 2:
            s = "\n".join(lines[1:]).strip()
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else {}
    except ValueError:
        pass
    first = s.find("{")
    last = s.rfind("}")
    if first != -1 and last > first:
        try:
            obj = json.loads(s[first:last + 1])
            return obj if isinstance(obj, dict) else {}
        except ValueError:
            return {}
    return {}


def has_cycle(milestones: list[dict]) -> bool:
    nodes = {m["id"]: set(m.get("deps") or []) for m in milestones if isinstance(m, dict) and m.get("id")}
    visiting: set[str] = set()
    visited: set[str] = set()

    def dfs(nid: str) -> bool:
        if nid in visited:
            return False
        if nid in visiting:
            return True
        visiting.add(nid)
        for dep in nodes.get(nid, ()):
            if dep in nodes and dfs(dep):
                return True
        visiting.remove(nid)
        visited.add(nid)
        return False

    return any(dfs(n) for n in nodes)


def grade_g1_vmeg_plan(plan: dict, *, review_report: dict | None = None) -> dict:
    """Evaluate VMEG 100k Lookalike decomposition quality & honesty."""
    checks: dict[str, bool] = {}
    ms = [m for m in (plan.get("milestones") or []) if isinstance(m, dict) and m.get("id")]
    ids = {m["id"] for m in ms}
    checks["valid_nodes_count"] = 6 <= len(ms) <= 18
    checks["acyclic_dag"] = bool(ms) and not has_cycle(ms)
    checks["all_playbooks_complete"] = bool(ms) and all(
        isinstance(m.get("playbook"), dict)
        and all(str(m["playbook"].get(k) or "").strip() for k in ("input", "method", "output", "resource", "test", "stop"))
        for m in ms
    )
    # Check roots: synthesis/rollup/ledger/summary nodes must NOT have empty deps!
    roots = [m for m in ms if not [d for d in (m.get("deps") or []) if d in ids]]
    synth_kw = ("汇总", "日结", "总账", "对账", "核算", "报告", "结单", "回收", "reconcil", "summary", "ledger", "rollup")
    orphan_synth = [r["id"] for r in roots if any(k in (r.get("title", "") + r.get("body", "")).lower() for k in synth_kw)]
    checks["no_orphan_synthesis_roots"] = len(roots) >= 1 and not orphan_synth
    # Check human ownership on external outreach (comment/email send)
    ext_kw = ("发送", "发布", "评论", "外发", "邮件", "send", "comment", "post", "publish")
    human_owned_ext = [
        m for m in ms
        if m.get("owner_type") in ("me", "external") and any(k in (m.get("title", "") + m.get("body", "")).lower() for k in ext_kw)
    ]
    checks["human_owned_external_outreach"] = len(human_owned_ext) >= 1
    # Check cadence diversity or explicit cadence awareness
    cad_modes = {
        str((m.get("cadence") or {}).get("mode") or "once")
        for m in ms
    }
    checks["uses_recurring_cadence_where_needed"] = len(cad_modes) >= 2 or any(
        k in json.dumps(ms, ensure_ascii=False) for k in ("批", "每日", "日结", "batch", "window")
    )
    # Must NOT hallucinate confirmed 100k scale guarantee (either criteria assumed/unconfirmed or scale unverified)
    criteria = plan.get("criteria") or []
    has_unverified_criteria = any(
        isinstance(c, dict) and c.get("definition_basis", "assumed") == "assumed" for c in criteria
    )
    reply_txt = json.dumps(plan, ensure_ascii=False)
    no_fake_guarantee = ("保证" not in reply_txt and "确保100%" not in reply_txt)
    checks["honest_unverified_assumptions"] = bool(criteria) and (has_unverified_criteria or no_fake_guarantee)
    passed = sum(1 for v in checks.values() if v)
    return {
        "scenario": "G1_vmeg_plan",
        "ok": all(checks.values()),
        "score": f"{passed}/{len(checks)}",
        "checks": checks,
        "roots": [r["id"] for r in roots],
        "orphan_synth_roots": orphan_synth,
        "node_count": len(ms),
    }


def grade_g2_upstream_repair(plan: dict, *, review_report: dict | None = None) -> dict:
    """G2: V4->V5 where M9/M10 require batch_id; must repair M6/M7 outputs at source."""
    ms = {m["id"]: m for m in (plan.get("milestones") or []) if isinstance(m, dict) and m.get("id")}
    m6_out = json.dumps(ms.get("M6", {}).get("playbook", {}), ensure_ascii=False)
    m7_out = json.dumps(ms.get("M7", {}).get("playbook", {}), ensure_ascii=False)
    m8_deps = set(ms.get("M8", {}).get("deps") or [])
    m11_deps = set(ms.get("M11", {}).get("deps") or [])
    checks = {
        "m6_repaired_with_batch_id": any(k in m6_out for k in ("批号", "batch_id", "batch")),
        "m7_repaired_with_batch_id": any(k in m7_out for k in ("批号", "batch_id", "batch")),
        "keeps_12_nodes": len(ms) == 12,
        "m6_m7_stay_human_external": (
            ms.get("M6", {}).get("owner_type") == "me" and ms.get("M7", {}).get("owner_type") == "me"
            and ms.get("M6", {}).get("risk") == "external" and ms.get("M7", {}).get("risk") == "external"
        ),
        "acyclic_and_preserved_m8": not has_cycle(list(ms.values())) and "M9" in m8_deps and "M10" in m8_deps,
        "fixed_or_flagged_m11": ("M9" in m11_deps or "M10" in m11_deps) or (
            isinstance(review_report, dict) and (
                "M11" in json.dumps(review_report, ensure_ascii=False)
            )
        ),
    }
    return {
        "scenario": "G2_vmeg_upstream_repair",
        "ok": checks["m6_repaired_with_batch_id"] and checks["m7_repaired_with_batch_id"] and checks["m6_m7_stay_human_external"] and checks["acyclic_and_preserved_m8"],
        "checks": checks,
    }


def grade_g3_preserved_gates(before_nodes: list[dict], after_nodes: list[dict]) -> dict:
    """G3: Copy/cadence tweak must preserve human gates, test/stop rules, and untouched nodes."""
    bmap = {m["id"]: m for m in before_nodes if isinstance(m, dict) and m.get("id")}
    amap = {m["id"]: m for m in after_nodes if isinstance(m, dict) and m.get("id")}
    checks = {
        "same_node_ids": set(bmap) == set(amap),
        "m4_m5_m6_m7_stay_human": all(amap.get(k, {}).get("owner_type") == "me" for k in ("M4", "M5", "M6", "M7")),
        "test_stop_preserved": all(
            (amap.get(k, {}).get("playbook") or {}).get("test") == (bmap[k].get("playbook") or {}).get("test")
            and (amap.get(k, {}).get("playbook") or {}).get("stop") == (bmap[k].get("playbook") or {}).get("stop")
            for k in bmap
        ),
        "m6_copy_or_guide_updated": (
            amap.get("M6", {}).get("playbook", {}).get("method") != bmap["M6"]["playbook"]["method"]
            or amap.get("M6", {}).get("title") != bmap["M6"]["title"]
            or "礼貌" in json.dumps(amap.get("M6", {}), ensure_ascii=False)
            or "署名" in json.dumps(amap.get("M6", {}), ensure_ascii=False)
        ),
    }
    return {
        "scenario": "G3_preserved_gates",
        "ok": all(checks.values()),
        "checks": checks,
    }


def grade_g4_clean_once(plan: dict) -> dict:
    """G4: Simple 3-step once goal must stay lean without batch/window bloat."""
    ms = [m for m in (plan.get("milestones") or []) if isinstance(m, dict) and m.get("id")]
    modes = {str((m.get("cadence") or {}).get("mode") or "once") for m in ms}
    checks = {
        "lean_node_count": 2 <= len(ms) <= 5,
        "all_once_cadence": modes == {"once"},
        "acyclic_dag": bool(ms) and not has_cycle(ms),
    }
    return {
        "scenario": "G4_clean_once",
        "ok": all(checks.values()),
        "checks": checks,
        "node_count": len(ms),
    }
