"""Veeco v0.4.0 Goal Engineering — Independent Outcome Evaluator & Auto-Replan Loop.

Separates Output (steps/milestones finished) from Outcome (verifiable criteria actually met):
1. Collects real persisted evidence (git/turn changes, artifacts, deliveries, authorized repo root).
2. Evaluates each criterion outside SQLite transactions:
   - `diff`: verifies real source file modifications (catches 0-change / isolated-script proxy traps).
   - `artifact`: verifies persisted task artifacts exist.
   - `command`: safely executes allowlisted read-only/test commands inside authorized line root (no shell).
   - `human`: always yields `need_human` until explicit human sign-off.
   - `rubric`: independent LLM evaluator checks real evidence against criterion + anti-proxy rules.
3. Applies closed-loop state transitions with explicit Stop Conditions:
   - All required passed -> `review` (ready for user sign-off).
   - Only `need_human` remaining -> `review` with concise human-check summary.
   - Failed within replan budget & failure-streak limit (`autonomy == "auto"`) -> auto-appends & dispatches
     a targeted remediation milestone and records `replan_history_json`.
   - Budget exhausted / repeated same failure / non-auto -> escalates `replan_decision` approval card.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import shlex
import subprocess
import threading
import time
from typing import Any, Callable

from . import artifacts, code_changes, goals_plans, line_context, providers
from .store import Problem, confirm, create_candidate, now, one, pack, rows, uid

_EVAL_LOCK = threading.Lock()
_EVAL_INFLIGHT: set[str] = set()

# The model may propose a check, but may not choose an interpreter program,
# an executable path, or arbitrary arguments. Unknown checks need human review.
_VERIFIER_COMMANDS = {
    ("npm", "test"), ("node", "--test"), ("go", "test", "./..."),
    ("cargo", "test"), ("swift", "test"), ("git", "diff", "--check"),
    ("bash", "scripts/verify.sh", "--quick"), ("bash", "scripts/verify.sh", "--ci"),
}
_TEST_PREFIXES = (("python3", "-m", "unittest"), ("python", "-m", "unittest"),
                  ("python3", "-m", "pytest"), ("pytest",), ("node", "--test"))


def _is_safe_verifier_command(cmd: str) -> tuple[bool, list[str], str]:
    raw = str(cmd or "").strip()
    if not raw or len(raw) > 240:
        return False, [], "命令为空或过长"
    try:
        argv = shlex.split(raw)
    except ValueError:
        return False, [], "命令参数无法安全解析"
    if tuple(argv) in _VERIFIER_COMMANDS:
        return True, argv, ""
    for prefix in _TEST_PREFIXES:
        if tuple(argv[:len(prefix)]) != prefix:
            continue
        args = argv[len(prefix):]
        if all(arg in ("-q", "-v") or re.fullmatch(
                r"tests(?:/[A-Za-z0-9_-]+)*(?:/|/[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+)*[.](?:py|js|cjs|mjs))?", arg)
               for arg in args):
            return True, argv, ""
    return False, [], "验证命令不在支持的项目检查范围内，转人工核验"


def _verifier_timeout_for(argv: list[str], default_sec: float = 45.0) -> float:
    joined = " ".join(argv).lower()
    if "verify.sh" in joined or "go test ./..." in joined or "cargo test" in joined or "swift test" in joined or "npm test" in joined:
        return 180.0
    if "unittest" in joined or "pytest" in joined or "node --test" in joined:
        return 60.0
    return float(default_sec or 45.0)


def _run_verifier_command(argv: list[str], cwd: str, timeout_sec: float | None = None) -> dict[str, Any]:
    eff_timeout = _verifier_timeout_for(argv) if timeout_sec is None else float(timeout_sec)
    try:
        proc = subprocess.run(
            argv,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=eff_timeout,
            check=False,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        if len(out) > 2400:
            tail = out[:900] + f"\n…[中间省略 {len(out) - 2400} 字符]…\n" + out[-1500:]
        else:
            tail = out
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "output_tail": tail,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": -1, "output_tail": f"验证命令超过 {int(eff_timeout)}s 超时"}
    except OSError as exc:
        return {"ok": False, "returncode": -1, "output_tail": f"命令执行失败：{exc}"}


def _collect_bounded_diff_hunks(root_path: str, changed_files: list[str], max_chars: int = 8000) -> str:
    if not root_path or not changed_files or not Path(root_path).is_dir():
        return ""
    try:
        res = subprocess.run(
            ["git", "-C", root_path, "diff", "--unified=2", "HEAD", "--", *changed_files[:12]],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        txt = (res.stdout or "").strip()
        if res.returncode == 0 and txt:
            return txt[:max_chars] + ("\n…[diff 已截断]" if len(txt) > max_chars else "")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def _check_canvas_review(spec):
    if spec.get("canvas") and (spec["status"] not in ("review", "blocked")
             or any(m.get("enabled", True) and m.get("status") not in ("done", "skipped")
                    for m in goals_plans._safe_json_loads(spec["milestones_json"], []))):
        raise Problem("请等待全部画布任务交付后再验收或返工", 409)


def collect_goal_evidence_snapshot(db, store_root: Path | str | None, gid: str) -> dict[str, Any]:
    """Read-only SQLite snapshot of a Goal, its criteria, linked tasks, diffs, artifacts, and deliveries."""
    clean_gid = str(gid or "").strip()
    g_row = one(db, "SELECT * FROM goals WHERE id=?", (clean_gid,))
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (clean_gid,)).fetchone()
    if not spec_row:
        goals_plans.ensure_default_goal_spec(db, clean_gid, g_row["title"], g_row["metric"])
        spec_row = one(db, "SELECT * FROM goal_specs WHERE goal=?", (clean_gid,))
    spec = dict(spec_row)
    _check_canvas_review(spec)
    if str(spec.get("status") or "").strip().lower() == "planning":
        raise Problem("专项尚在方案共创阶段，请先确认定稿启动后再执行验收评估", 400)
    criteria = goals_plans._normalize_criteria_list(
        goals_plans._safe_json_loads(spec.get("criteria_json"), []),
        fallback_text=g_row.get("metric") or "",
    )
    boundaries = goals_plans._safe_json_loads(spec.get("boundaries_json"), [])
    milestones = goals_plans._safe_json_loads(spec.get("milestones_json"), [])
    budget = goals_plans._normalize_budget(goals_plans._safe_json_loads(spec.get("budget_json"), {}))
    prev_eval = goals_plans._safe_json_loads(spec.get("outcome_eval_json"), {})
    line_id = str(g_row["line"] or "")
    _, root_path, _ = line_context._resolve_line_root(db, line_id)

    task_rows = rows(
        db,
        """SELECT t.id, t.status, t.reason, t.updated, c.title, c.flow, c.external
           FROM tasks t JOIN candidates c ON c.id=t.id
           WHERE c.goal=? AND c.line=? ORDER BY t.created ASC""",
        (clean_gid, line_id),
    )
    task_evidence: list[dict[str, Any]] = []
    all_changed_files: list[str] = []
    seen_changed: set[str] = set()
    all_artifacts: list[dict[str, Any]] = []
    total_added = 0
    total_deleted = 0

    for tr in task_rows:
        tid = str(tr["id"])
        deliv = db.execute("SELECT body, created FROM deliveries WHERE task=? LIMIT 1", (tid,)).fetchone()
        deliv_body = str(deliv["body"] if deliv else "").strip()
        turn_changes = code_changes.list_task_turn_changes(db, tid)
        t_files: list[str] = []
        for tc in turn_changes:
            total_added += int(tc.get("added") or tc.get("added_lines") or 0)
            total_deleted += int(tc.get("removed") or tc.get("deleted_lines") or 0)
            for f_item in (tc.get("files") or []):
                p = str(f_item.get("path") if isinstance(f_item, dict) else f_item or "").strip()
                if p:
                    t_files.append(p)
                    if p not in seen_changed:
                        seen_changed.add(p)
                        all_changed_files.append(p)
        t_arts = artifacts.list_task_artifacts(db, Path(store_root) if store_root else None, tid, include_abs=False)
        for a in t_arts:
            all_artifacts.append({
                "task_id": tid,
                "id": str(a.get("id") or ""),
                "filename": str(a.get("filename") or a.get("name") or ""),
                "kind": str(a.get("kind") or ""),
            })
        task_evidence.append({
            "task_id": tid,
            "title": str(tr.get("title") or "")[:120],
            "flow": str(tr.get("flow") or ""),
            "status": str(tr.get("status") or ""),
            "external": str(tr.get("external") or ""),
            "changed_files": t_files[:30],
            "changed_files_count": len(t_files),
            "artifacts": [str(a.get("filename") or a.get("name") or "") for a in t_arts[:10]],
            "delivery_excerpt": deliv_body[:900],
        })

    # Resolve optional evaluator engine (API provider or CLI engine) outside tx
    active_prov = providers.resolve_background_provider(db, store_root)
    eval_prov = active_prov if (active_prov and active_prov.get("key_configured")) else None
    cli_spec = None
    if not eval_prov:
        try:
            from . import line_routing
            cand = line_routing._resolve_routing_engine(db, store_root)
            if isinstance(cand, dict) and cand.get("kind") == "cli":
                cli_spec = cand
        except Exception:
            cli_spec = None

    return {
        "goal_id": clean_gid,
        "revision": spec["revision"],
        "line": line_id,
        "root_path": str(root_path or ""),
        "store_root": str(store_root or ""),
        "title": str(g_row["title"] or ""),
        "metric": str(g_row.get("metric") or ""),
        "status": str(spec.get("status") or "active"),
        "autonomy": str(spec.get("autonomy") or "auto"),
        "criteria": criteria,
        "boundaries": boundaries,
        "milestones": milestones,
        "budget": budget,
        "prev_round": int(prev_eval.get("round") or 0),
        "tasks": task_evidence,
        "all_changed_files": all_changed_files,
        "total_changed_files": len(all_changed_files),
        "total_added_lines": total_added,
        "total_deleted_lines": total_deleted,
        "all_artifacts": all_artifacts,
        "eval_provider_cfg": eval_prov,
        "eval_cli_spec": cli_spec,
        "artifact_previews": [
            {
                "filename": a["filename"],
                "task_id": a["task_id"],
                "kind": a["kind"],
            }
            for a in all_artifacts[:10]
        ],
    }


def _call_llm_rubric_evaluator(
    snapshot: dict[str, Any],
    rubric_criteria: list[dict[str, Any]],
    *,
    eval_fn: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
) -> dict[str, Any] | None:
    """Invoke independent evaluator model to grade rubric criteria against concrete evidence."""
    if not rubric_criteria:
        return {"criteria": {}, "anti_proxy_warnings": [], "summary": "", "engine": "deterministic"}
    compact_ctx = {
        "目标标题": snapshot["title"],
        "真实改动文件总数": snapshot["total_changed_files"],
        "改动文件样本": snapshot["all_changed_files"][:25],
        "改动行数": f"+{snapshot['total_added_lines']} -{snapshot['total_deleted_lines']}",
        "持久化产物": [a["filename"] for a in snapshot["all_artifacts"][:16]],
        "真实代码Diff摘录": str(snapshot.get("diff_hunks") or "")[:8000],
        "命令验证实证输出": list(snapshot.get("verifier_outputs") or [])[:8],
        "里程碑交付摘要": [
            {
                "task_id": t["task_id"],
                "title": t["title"],
                "flow": t["flow"],
                "status": t["status"],
                "changed_files_count": t["changed_files_count"],
                "delivery_excerpt": t["delivery_excerpt"][:550],
            }
            for t in snapshot["tasks"][-6:]
        ],
        "待评估验收标准": [
            {
                "id": c["id"],
                "text": c["text"],
                "verifier": c.get("verifier") or "",
                "anti_proxy": c.get("anti_proxy") or "",
            }
            for c in rubric_criteria
        ],
    }
    if callable(eval_fn):
        try:
            raw = eval_fn(compact_ctx)
            if isinstance(raw, dict):
                return raw
        except Exception:
            return None
        return None

    import os
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return None

    sys_prompt = (
        "你是 Veeco 独立目标验收评估器（Goal Evaluator）。只返回一个 JSON 对象。\n"
        "请严格依据【真实证据】（真实改动文件数、产物、交付摘要）逐条判定每条验收标准是否真正达成，严防代理指标作弊：\n"
        "- 若标准要求修复代码/修改应用，但真实改动文件总数=0（只写了分析报告、建议或临时隔离验证脚本），必须判 failed 并写出 anti_proxy_violation。\n"
        "- 若证据不足以判断或需人工肉眼/真机核实，判 need_human，不得猜 passed。\n"
        "- 仅在有明确真实证据支撑时判 passed。\n"
        "输出格式：\n"
        '{"criteria":{"c1":{"status":"passed|failed|need_human","evidence":"一句具体证据","remediation_hint":"未通过时的修复指引"}},'
        '"anti_proxy_warnings":["若发现假完成/只出建议未改代码则填写"],"summary":"一句总评"}'
    )
    user_json = pack(compact_ctx)
    prov = snapshot.get("eval_provider_cfg")
    cli_spec = snapshot.get("eval_cli_spec")
    try:
        raw_text = ""
        engine_tag = ""
        if prov:
            resp = providers.call_provider_chat(
                prov,
                {
                    "model": prov.get("model") or "",
                    "messages": [
                        {"role": "system", "content": sys_prompt},
                        {"role": "user", "content": user_json},
                    ],
                    "temperature": 0.1,
                    "max_tokens": 1024,
                    "response_format": {"type": "json_object"},
                },
                timeout=45,
            )
            ch = (resp.get("choices") or [{}])[0]
            raw_text = str((ch.get("message") or {}).get("content") or "").strip()
            engine_tag = f"api:{prov.get('id') or 'provider'}"
        elif cli_spec and snapshot.get("store_root"):
            from . import secretary_pulse
            res = secretary_pulse._light_transport(
                Path(snapshot["store_root"]),
                cli_spec,
                time.monotonic() + 60.0,
                user_json,
                sys_prompt,
                "",
                f"{sys_prompt}\n\n{user_json}",
                (),
            )
            if res and res[0]:
                raw_text = str(res[0]).strip()
                engine_tag = f"cli:{cli_spec.get('cli_id') or 'cli'}"
        parsed = goals_plans._extract_json_block(raw_text) if raw_text else None
        if isinstance(parsed, dict) and isinstance(parsed.get("criteria"), dict):
            parsed["engine"] = engine_tag or "evaluator"
            return parsed
    except Exception:
        return None
    return None


def evaluate_evidence_unlocked(
    snapshot: dict[str, Any],
    *,
    eval_fn: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Run deterministic verifiers + independent LLM rubric evaluator completely outside SQLite tx."""
    stamp = now()
    criteria = [dict(c) for c in (snapshot.get("criteria") or [])]
    root_path = str(snapshot.get("root_path") or "").strip()
    all_changed = list(snapshot.get("all_changed_files") or [])
    all_arts = list(snapshot.get("all_artifacts") or [])
    anti_proxy_warnings: list[str] = []
    remediation_hints: dict[str, str] = {}
    rubric_pending: list[dict[str, Any]] = []
    engines_used: list[str] = []
    verifier_outputs: list[dict[str, Any]] = []
    # Collect bounded real git diff hunks outside SQLite tx for rubric evidence.
    if root_path and all_changed and not snapshot.get("diff_hunks"):
        snapshot = {**snapshot, "diff_hunks": _collect_bounded_diff_hunks(root_path, all_changed, max_chars=8000)}

    for c in criteria:
        # Preserve explicit human sign-off unless user triggers manual reject
        if c.get("verified_by") == "human" and c.get("status") == "passed":
            continue
        kind = str(c.get("kind") or "rubric").lower()
        verifier = str(c.get("verifier") or "").strip()

        if kind == "human":
            c["status"] = "need_human"
            c["verified_by"] = ""
            if not c.get("evidence"):
                c["evidence"] = "需你人工核验后确认达标或打回补课"
            continue

        if kind == "diff":
            engines_used.append("deterministic:diff")
            if snapshot.get("total_changed_files", 0) <= 0:
                c["status"] = "failed"
                c["verified_by"] = "deterministic"
                c["verified_at"] = stamp
                c["failure_streak"] = int(c.get("failure_streak") or 0) + 1
                msg = "关联任务未修改任何真实源码文件（0 个文件变更），不可用分析报告或临时隔离脚本冒充完成"
                c["evidence"] = msg
                c["evidence_refs"] = []
                anti_proxy_warnings.append(f"[{c['id']}] {msg}")
                remediation_hints[c["id"]] = f"必须在授权项目目录中实际修改真实源码以满足：{c['text']}"
            else:
                matched = [p for p in all_changed if not verifier or verifier.lower() in p.lower()]
                if verifier and not matched:
                    c["status"] = "failed"
                    c["verified_by"] = "deterministic"
                    c["verified_at"] = stamp
                    c["failure_streak"] = int(c.get("failure_streak") or 0) + 1
                    c["evidence"] = f"虽改动了 {len(all_changed)} 个文件，但未命中预期路径线索 `{verifier}`"
                    remediation_hints[c["id"]] = f"核实并修改与 `{verifier}` 相关的真实源码以满足：{c['text']}"
                else:
                    c["status"] = "passed"
                    c["verified_by"] = "deterministic"
                    c["verified_at"] = stamp
                    c["failure_streak"] = 0
                    sample = "、".join((matched or all_changed)[:3])
                    c["evidence"] = (
                        f"已核实真实源码改动 {len(matched or all_changed)} 个文件"
                        f"（+{snapshot.get('total_added_lines', 0)}/-{snapshot.get('total_deleted_lines', 0)}）：{sample}"
                    )
                    c["evidence_refs"] = [
                        {"kind": "diff", "id": p, "label": Path(p).name}
                        for p in (matched or all_changed)[:4]
                    ]
            continue

        if kind == "artifact":
            engines_used.append("deterministic:artifact")
            matched_arts = [
                a for a in all_arts
                if not verifier or verifier.lower() in str(a.get("filename") or "").lower()
            ]
            if matched_arts:
                c["status"] = "passed"
                c["verified_by"] = "deterministic"
                c["verified_at"] = stamp
                c["failure_streak"] = 0
                c["evidence"] = "已核实持久化产物：" + "、".join(a["filename"] for a in matched_arts[:3])
                c["evidence_refs"] = [
                    {"kind": "artifact", "id": a.get("id") or a["filename"], "label": a["filename"]}
                    for a in matched_arts[:4]
                ]
            else:
                c["status"] = "failed"
                c["verified_by"] = "deterministic"
                c["verified_at"] = stamp
                c["failure_streak"] = int(c.get("failure_streak") or 0) + 1
                c["evidence"] = f"未找到符合条件的持久化产物{f'（预期匹配 `{verifier}`）' if verifier else ''}"
                remediation_hints[c["id"]] = f"产出并保留真实持久化产物以满足：{c['text']}"
            continue

        if kind in ("command", "repro_test"):
            if not verifier or not root_path or not Path(root_path).is_dir():
                c["status"] = "need_human"
                c["verified_by"] = ""
                c["evidence"] = "缺少项目根目录或验证命令，转人工确认"
                continue
            ok_cmd, argv, why_not = _is_safe_verifier_command(verifier)
            if not ok_cmd:
                c["status"] = "need_human"
                c["verified_by"] = ""
                c["evidence"] = why_not
                continue
            root = Path(root_path).resolve()
            if any(not (root / arg).resolve().is_relative_to(root) for arg in argv[1:] if "/" in arg):
                c["status"] = "need_human"
                c["verified_by"] = ""
                c["evidence"] = "验证路径超出项目范围，转人工核验"
                continue
            if kind == "repro_test":
                def _is_test_path(fp: str) -> bool:
                    parts = [seg.lower() for seg in Path(fp).parts]
                    base = parts[-1] if parts else ""
                    if any(seg in ("tests", "test", "__tests__") for seg in parts[:-1]):
                        return True
                    return (
                        base.startswith("test_")
                        or base.endswith(("_test.py", ".test.js", ".test.mjs", ".test.ts", ".spec.js", ".spec.ts"))
                    )
                touched_tests = [p for p in all_changed if _is_test_path(p)]
                if not touched_tests:
                    c["status"] = "failed"
                    c["verified_by"] = "deterministic"
                    c["verified_at"] = stamp
                    c["failure_streak"] = int(c.get("failure_streak") or 0) + 1
                    msg = "repro_test 要求新增或修改真实回归测试文件，当前改动中未检测到测试文件"
                    c["evidence"] = msg
                    anti_proxy_warnings.append(f"[{c['id']}] {msg}")
                    remediation_hints[c["id"]] = f"先补充可复现/防回归的单元测试文件，再确保 `{verifier}` 通过"
                    continue
            engines_used.append(f"deterministic:{kind}")
            cmd_res = _run_verifier_command(argv, root_path)
            verifier_outputs.append({"id": c["id"], "cmd": verifier[:120], "ok": cmd_res["ok"], "rc": cmd_res["returncode"], "output": cmd_res["output_tail"][:1000]})
            c["verified_by"] = "deterministic"
            c["verified_at"] = stamp
            c["evidence_refs"] = [{"kind": "cmd", "id": verifier[:80], "label": f"exit {cmd_res['returncode']}"}]
            if cmd_res["ok"]:
                c["status"] = "passed"
                c["failure_streak"] = 0
                c["evidence"] = f"命令 `{verifier}` 执行通过（exit 0）" + (f"：{cmd_res['output_tail'][:240]}" if cmd_res["output_tail"] else "")
            else:
                c["status"] = "failed"
                c["failure_streak"] = int(c.get("failure_streak") or 0) + 1
                c["evidence"] = f"命令 `{verifier}` 失败（exit {cmd_res['returncode']}）：{cmd_res['output_tail'][:300]}"
                remediation_hints[c["id"]] = f"修复导致 `{verifier}` 失败的问题：{cmd_res['output_tail'][:240]}"
            continue

        # Default: rubric
        rubric_pending.append(c)

    llm_summary = ""
    if rubric_pending:
        snapshot = {**snapshot, "verifier_outputs": verifier_outputs}
        llm_res = _call_llm_rubric_evaluator(snapshot, rubric_pending, eval_fn=eval_fn)
        if llm_res and isinstance(llm_res.get("criteria"), dict):
            engines_used.append(str(llm_res.get("engine") or "evaluator"))
            llm_summary = str(llm_res.get("summary") or "").strip()[:240]
            for warn in (llm_res.get("anti_proxy_warnings") or []):
                w_txt = str(warn or "").strip()
                if w_txt and w_txt not in anti_proxy_warnings:
                    anti_proxy_warnings.append(w_txt[:220])
            crit_map = llm_res["criteria"]
            for c in rubric_pending:
                verdict_item = crit_map.get(c["id"])
                if not isinstance(verdict_item, dict):
                    c["status"] = "need_human"
                    c["evidence"] = c.get("evidence") or "评估器未返回明确结论，待人工确认"
                    continue
                st = str(verdict_item.get("status") or "need_human").strip().lower()
                if st not in ("passed", "failed", "need_human"):
                    st = "need_human"
                c["status"] = st
                c["verified_by"] = "evaluator" if st in ("passed", "failed") else ""
                c["verified_at"] = stamp
                ev_txt = str(verdict_item.get("evidence") or "").strip()[:360]
                if ev_txt:
                    c["evidence"] = ev_txt
                if st == "failed":
                    c["failure_streak"] = int(c.get("failure_streak") or 0) + 1
                    hint_txt = str(verdict_item.get("remediation_hint") or "").strip()[:240]
                    if hint_txt:
                        remediation_hints[c["id"]] = hint_txt
                elif st == "passed":
                    c["failure_streak"] = 0
        else:
            # Offline/no-model fallback: never silently pass without evidence; ask human with latest delivery excerpt.
            latest_deliv = next(
                (t["delivery_excerpt"] for t in reversed(snapshot.get("tasks") or []) if t.get("delivery_excerpt")),
                "",
            )
            for c in rubric_pending:
                c["status"] = "need_human"
                c["verified_by"] = ""
                c["verified_at"] = stamp
                if not c.get("evidence"):
                    c["evidence"] = (
                        f"已收集交付摘要，待你核对确认：{latest_deliv[:140]}"
                        if latest_deliv
                        else "尚无足够实证输出，待你核对确认"
                    )

    summary_obj = goals_plans._compute_outcome_summary(criteria, None, snapshot.get("budget"))
    next_round = int(snapshot.get("prev_round") or 0) + 1
    if not llm_summary:
        if summary_obj["verdict"] == "passed":
            llm_summary = f"全部 {summary_obj['total']} 项验收标准均已实证通过"
        elif summary_obj["failed"] > 0:
            llm_summary = f"{summary_obj['passed']}/{summary_obj['total']} 项通过，{summary_obj['failed']} 项未达标"
        elif summary_obj["need_human"] > 0:
            llm_summary = f"{summary_obj['passed']}/{summary_obj['total']} 项自动通过，{summary_obj['need_human']} 项待人工确认"
        else:
            llm_summary = f"已完成第 {next_round} 轮目标验收评估"

    return {
        "source_revision": snapshot.get("revision"),
        "round": next_round,
        "verdict": summary_obj["verdict"],
        "score_passed": summary_obj["passed"],
        "score_total": summary_obj["total"],
        "anti_proxy_warnings": anti_proxy_warnings[:6],
        "summary": llm_summary[:300],
        "evaluated_at": stamp,
        "engine": "+".join(dict.fromkeys(engines_used)) or "deterministic",
        "criteria": criteria,
        "remediation_hints": remediation_hints,
    }


def dispatch_remediation_milestone(
    db,
    gid: str,
    *,
    failed_criteria_ids: list[str],
    trigger: str = "evaluator_failed",
    reason: str = "",
    remediation_hints: dict[str, str] | None = None,
    anti_proxy_warnings: list[str] | None = None,
    reset_streaks: bool = False,
) -> dict[str, Any]:
    """Append a targeted remediation milestone for failed criteria and dispatch it as a real task."""
    clean_gid = str(gid or "").strip()
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (clean_gid,))
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (clean_gid,)))
    _check_canvas_review(spec)
    stamp = now()
    criteria = goals_plans._normalize_criteria_list(
        goals_plans._safe_json_loads(spec.get("criteria_json"), []),
        allow_empty=True,
    )
    milestones = goals_plans._safe_json_loads(spec.get("milestones_json"), [])
    phases = goals_plans._normalize_phases_list(goals_plans._safe_json_loads(spec.get("phases_json"), []), milestones)
    replan_hist = goals_plans._normalize_replan_history(goals_plans._safe_json_loads(spec.get("replan_history_json"), []))
    budget = goals_plans._normalize_budget(goals_plans._safe_json_loads(spec.get("budget_json"), {}))
    pm_feed = goals_plans._normalize_pm_feed_list(goals_plans._safe_json_loads(spec.get("pm_feed_json"), []))

    target_set = set(failed_criteria_ids or [])
    target_criteria = [c for c in criteria if (not target_set or c.get("id") in target_set)]
    if not target_criteria:
        target_criteria = [c for c in criteria if c.get("status") == "failed"] or criteria[:1]

    if reset_streaks:
        for c in criteria:
            if c.get("id") in target_set:
                c["failure_streak"] = 0

    replan_round = len(replan_hist) + 1
    last_phase_id = str(phases[-1]["id"]) if phases else "p1"
    mid = f"m_replan_{replan_round}_{uid()[:4]}"
    hints = remediation_hints or {}
    gap_lines = []
    for c in target_criteria:
        hint_part = hints.get(c["id"]) or c.get("anti_proxy") or ""
        gap_lines.append(
            f"- [{c['id']}] {c['text']}\n"
            f"  当前状态/证据：{c.get('evidence') or '未达标'}"
            + (f"\n  修复要求：{hint_part}" if hint_part else "")
        )
    warn_block = ""
    if anti_proxy_warnings:
        warn_block = "\n\n【防假完成红线】\n" + "\n".join(f"- {w}" for w in anti_proxy_warnings[:4])
    user_reason = f"\n\n【补充说明】\n{reason.strip()}" if str(reason or "").strip() else ""
    body = (
        f"目标「{goal_row['title']}」第 {replan_round} 轮精准补课：请只聚焦修复以下未达标验收标准，完成后用真实证据验证。\n\n"
        f"【未达标标准】\n" + "\n".join(gap_lines) + warn_block + user_reason
    )
    title_suffix = target_criteria[0]["text"][:22] if target_criteria else "补齐未达标项"
    new_milestone = {
        "id": mid,
        "phase_id": last_phase_id,
        "title": f"补课 #{replan_round}：{title_suffix}",
        "body": body[:2000],
        "criteria": "\n".join(c["text"] for c in target_criteria)[:400],
        "owner_type": "agent",
        "owner_label": "本地 Agent",
        "owner_member_id": "",
        "owner_capability": "",
        "deps": [],
        "flow": "auto" if spec.get("canvas") else "build",
        "risk": "write",
        "enabled": True,
        "status": "pending",
        "progress": 0,
        "task_id": "",
        "excerpt": "",
        "wait_text": "",
        "is_replan": True,
    }
    milestones.append(new_milestone)
    new_idx = len(milestones) - 1
    budget["replan_rounds_used"] = int(budget.get("replan_rounds_used") or 0) + (0 if reset_streaks else 1)

    db.execute(
        """UPDATE goal_specs
           SET status='active', criteria_json=?, milestones_json=?, budget_json=?,
               revision=revision+1, updated=?
           WHERE goal=?""",
        (pack(criteria), pack(milestones), pack(budget), stamp, clean_gid),
    )
    task_id = goals_plans._dispatch_milestone_task(db, clean_gid, new_idx, auto_confirm=True)

    replan_hist.append({
        "round": replan_round,
        "trigger": trigger,
        "failed_criteria_ids": [c["id"] for c in target_criteria],
        "reason": (reason or f"{len(target_criteria)} 项验收标准未达标，自动追加补课")[:300],
        "added_milestone_id": mid,
        "task_id": task_id,
        "created": stamp,
    })
    pm_feed.append({
        "id": f"pm_{uid()[:8]}",
        "role": "vixi",
        "kind": "action",
        "time_label": goals_plans._fmt_time_hm(stamp),
        "body": f"第 {replan_round} 轮精准补课已启动（「{new_milestone['title']}」），针对未达标标准：{', '.join(c['id'] for c in target_criteria)}。",
        "created": stamp,
    })
    db.execute(
        """UPDATE goal_specs
           SET status='active', replan_history_json=?, pm_feed_json=?,
               summary=?, revision=revision+1, updated=?
           WHERE goal=?""",
        (
            pack(replan_hist[-12:]),
            pack(pm_feed[-40:]),
            f"检测到 {len(target_criteria)} 项验收未达标，正在自动补课（第 {replan_round} 轮）…",
            stamp,
            clean_gid,
        ),
    )
    return {"milestone_id": mid, "task_id": task_id, "round": replan_round}


def apply_evaluation_and_replan(db, gid: str, eval_result: dict[str, Any]) -> dict[str, Any]:
    """Commit Goal Evaluation results and execute the closed-loop state transition (review / replan / escalate)."""
    clean_gid = str(gid or "").strip()
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (clean_gid,)).fetchone()
    if not spec_row:
        return {"action": "noop", "dispatched_task_id": ""}
    spec = dict(spec_row)
    _check_canvas_review(spec)
    if str(spec.get("status") or "").strip().lower() == "planning":
        raise Problem("专项尚在方案共创阶段，请先确认定稿启动后再执行验收评估", 400)
    if eval_result.get("source_revision") != spec["revision"]:
        raise Problem("专项已更新，请重新评估", 409)
    if spec.get("weekly_target") or spec.get("status") in ("planning", "paused", "done", "archived"):
        return {"action": "noop", "dispatched_task_id": ""}

    stamp = now()
    criteria = goals_plans._normalize_criteria_list(eval_result.get("criteria") or [], allow_empty=True)
    budget = goals_plans._normalize_budget(goals_plans._safe_json_loads(spec.get("budget_json"), {}))
    approvals = goals_plans._normalize_approvals_list(goals_plans._safe_json_loads(spec.get("pending_approvals_json"), []))
    pm_feed = goals_plans._normalize_pm_feed_list(goals_plans._safe_json_loads(spec.get("pm_feed_json"), []))

    outcome_eval_payload = {
        "round": int(eval_result.get("round") or 1),
        "verdict": str(eval_result.get("verdict") or "pending"),
        "score_passed": int(eval_result.get("score_passed") or 0),
        "score_total": int(eval_result.get("score_total") or len(criteria)),
        "anti_proxy_warnings": list(eval_result.get("anti_proxy_warnings") or [])[:6],
        "summary": str(eval_result.get("summary") or "")[:300],
        "evaluated_at": int(eval_result.get("evaluated_at") or stamp),
        "engine": str(eval_result.get("engine") or "deterministic"),
    }

    req_criteria = [c for c in criteria if c.get("required", True)] or criteria
    failed = [c for c in req_criteria if c.get("status") == "failed"]
    need_human = [c for c in req_criteria if c.get("status") == "need_human"]

    # Case A & B: Zero failed criteria -> enter review cleanly
    if not failed:
        if need_human:
            summary_txt = f"自动验收已通过，余 {len(need_human)} 项待你人工核验确认"
            feed_txt = f"第 {outcome_eval_payload['round']} 轮目标验收完成：{outcome_eval_payload['score_passed']}/{outcome_eval_payload['score_total']} 项自动通过，余 {len(need_human)} 项待你核验拍板。"
        else:
            summary_txt = f"全部 {outcome_eval_payload['score_total']} 项验收标准已实证通过，待你签收达成"
            feed_txt = f"第 {outcome_eval_payload['round']} 轮目标验收全票通过（{outcome_eval_payload['score_passed']}/{outcome_eval_payload['score_total']}），已就绪待你签收达成。"
        # Mark any stale replan_decision approvals as dismissed
        for ap in approvals:
            if ap.get("kind") == "replan_decision" and ap.get("status") == "pending":
                ap["status"] = "dismissed"
                ap["updated"] = stamp
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "vixi",
            "kind": "milestone",
            "time_label": goals_plans._fmt_time_hm(stamp),
            "body": feed_txt,
            "created": stamp,
        })
        db.execute(
            """UPDATE goal_specs
               SET status='review', criteria_json=?, outcome_eval_json=?, pending_approvals_json=?,
                   pm_feed_json=?, summary=?, revision=revision+1, updated=?
               WHERE goal=?""",
            (
                pack(criteria),
                pack(outcome_eval_payload),
                pack(approvals),
                pack(pm_feed[-40:]),
                summary_txt,
                stamp,
                clean_gid,
            ),
        )
        return {"action": "review", "dispatched_task_id": "", "verdict": outcome_eval_payload["verdict"]}

    # Case C: Failed criteria exist -> check stop conditions (including stop_on_proxy_violation) before auto-replan!
    max_rounds = int(budget["max_replan_rounds"])
    used_rounds = int(budget["replan_rounds_used"])
    max_streak = int(budget["max_same_failure_streak"])
    streak_hit = any(int(c.get("failure_streak") or 0) >= max_streak for c in failed)
    proxy_hit = bool(budget.get("stop_on_proxy_violation", True)) and bool(outcome_eval_payload["anti_proxy_warnings"])
    can_auto_replan = (
        spec.get("autonomy") == "auto"
        and used_rounds < max_rounds
        and not streak_hit
        and not proxy_hit
    )

    # Persist evaluation snapshot first
    db.execute(
        """UPDATE goal_specs
           SET criteria_json=?, outcome_eval_json=?, revision=revision+1, updated=?
           WHERE goal=?""",
        (pack(criteria), pack(outcome_eval_payload), stamp, clean_gid),
    )

    if can_auto_replan:
        re_res = dispatch_remediation_milestone(
            db,
            clean_gid,
            failed_criteria_ids=[c["id"] for c in failed],
            trigger="evaluator_failed",
            reason=outcome_eval_payload["summary"],
            remediation_hints=eval_result.get("remediation_hints") or {},
            anti_proxy_warnings=outcome_eval_payload["anti_proxy_warnings"],
        )
        return {
            "action": "replanned",
            "dispatched_task_id": str(re_res.get("task_id") or ""),
            "verdict": "failed",
        }

    # Stop condition hit (budget exhausted / repeated failure / checkpoint autonomy) -> escalate to 待拍板!
    stop_reason = (
        f"触发反代理作弊护栏（stop_on_proxy_violation）：{outcome_eval_payload['anti_proxy_warnings'][0][:120]}"
        if proxy_hit
        else (
            f"同一验收标准连续 {max_streak} 轮未通过，已停止自动重试避免空耗"
            if streak_hit
            else (f"已达自动补课上限（{used_rounds}/{max_rounds} 轮）" if used_rounds >= max_rounds else "当前为确认模式")
        )
    )
    failed_preview = "\n".join(f"• {c['text']}：{c.get('evidence') or '未达标'}" for c in failed[:4])
    if not any(a.get("kind") == "replan_decision" and a.get("status") == "pending" for a in approvals):
        approvals.insert(0, {
            "id": f"rep_{clean_gid[:8]}_{uid()[:6]}",
            "kind": "replan_decision",
            "node_id": "",
            "task_id": "",
            "delegation_id": "",
            "title": f"待拍板 · {len(failed)} 项验收标准未达标",
            "target": "目标验收闭环",
            "wait_text": stop_reason,
            "desc": f"{stop_reason}。确认后将重置计数并追加定向补课任务，或忽略并保留现状：",
            "preview_text": failed_preview[:460],
            "channel": "local",
            "status": "pending",
            "created": stamp,
            "updated": stamp,
        })
    pm_feed.append({
        "id": f"pm_{uid()[:8]}",
        "role": "vixi",
        "kind": "alert",
        "time_label": goals_plans._fmt_time_hm(stamp),
        "body": f"目标验收发现 {len(failed)} 项未达标（{stop_reason}），已置顶到待拍板等你决定是否补课重跑。",
        "created": stamp,
    })
    db.execute(
        """UPDATE goal_specs
           SET status='blocked', pending_approvals_json=?, pm_feed_json=?,
               summary=?, revision=revision+1, updated=?
           WHERE goal=?""",
        (
            pack(approvals),
            pack(pm_feed[-40:]),
            f"{len(failed)} 项验收未达标（{stop_reason}），待你拍板",
            stamp,
            clean_gid,
        ),
    )
    return {"action": "escalated", "dispatched_task_id": "", "verdict": "failed"}


def update_criterion_verdict(
    db,
    gid: str,
    criterion_id: str,
    *,
    action: str,
    note: str = "",
    revision: int | None = None,
) -> dict[str, Any]:
    """Allow human sign-off (`pass`) or surgical single-criterion rework (`reject`) on one criterion."""
    clean_gid = str(gid or "").strip()
    clean_cid = str(criterion_id or "").strip()
    act = str(action or "").strip().lower()
    if not clean_gid or not clean_cid or act not in ("pass", "reject"):
        raise Problem("无效的验收标准操作参数")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (clean_gid,))
    goals_plans.ensure_default_goal_spec(db, clean_gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (clean_gid,)))
    _check_canvas_review(spec)
    if spec.get("weekly_target"):
        raise Problem("此目标按本人打卡记录跟踪，不支持单条标准验收")
    if spec.get("status") == "planning":
        raise Problem("请先确认定稿启动专项后再核验验收标准", 400)
    if revision is not None and int(revision) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    criteria = goals_plans._normalize_criteria_list(
        goals_plans._safe_json_loads(spec.get("criteria_json"), []),
        allow_empty=True,
    )
    target = next((c for c in criteria if c.get("id") == clean_cid), None)
    if not target:
        raise Problem("未找到对应的验收标准", 404)

    stamp = now()
    pm_feed = goals_plans._normalize_pm_feed_list(goals_plans._safe_json_loads(spec.get("pm_feed_json"), []))
    outcome_eval = goals_plans._safe_json_loads(spec.get("outcome_eval_json"), {})
    budget = goals_plans._normalize_budget(goals_plans._safe_json_loads(spec.get("budget_json"), {}))
    clean_note = str(note or "").strip()[:300]

    if act == "pass":
        target["status"] = "passed"
        target["verified_by"] = "human"
        target["verified_at"] = stamp
        target["failure_streak"] = 0
        if clean_note:
            target["evidence"] = f"人工确认达标：{clean_note}"
        elif not target.get("evidence") or "待" in str(target.get("evidence")):
            target["evidence"] = "已由你人工核验确认达标"
        summary_obj = goals_plans._compute_outcome_summary(criteria, outcome_eval, budget)
        next_eval = {
            **outcome_eval,
            "verdict": summary_obj["verdict"],
            "score_passed": summary_obj["passed"],
            "score_total": summary_obj["total"],
            "evaluated_at": stamp,
        }
        next_status = spec["status"]
        if summary_obj["failed"] == 0 and next_status in ("blocked", "active"):
            next_status = "review"
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "me",
            "kind": "action",
            "time_label": goals_plans._fmt_time_hm(stamp),
            "body": f"已确认验收标准「{target['text'][:36]}」达标" + (f"（{clean_note}）" if clean_note else "。"),
            "created": stamp,
        })
        db.execute(
            """UPDATE goal_specs
               SET status=?, criteria_json=?, outcome_eval_json=?, pm_feed_json=?,
                   revision=revision+1, updated=?
               WHERE goal=?""",
            (next_status, pack(criteria), pack(next_eval), pack(pm_feed[-40:]), stamp, clean_gid),
        )
        return {"ok": True, "dispatched_task_id": "", "goal": goals_plans.get_goal_detail(db, clean_gid)}

    # act == "reject": mark single criterion failed & dispatch surgical remediation task
    target["status"] = "failed"
    target["verified_by"] = "human"
    target["verified_at"] = stamp
    target["failure_streak"] = 0
    target["evidence"] = f"人工打回补课：{clean_note}" if clean_note else "人工打回，要求针对此标准补充修复"
    summary_obj = goals_plans._compute_outcome_summary(criteria, outcome_eval, budget)
    next_eval = {
        **outcome_eval,
        "verdict": "failed",
        "score_passed": summary_obj["passed"],
        "score_total": summary_obj["total"],
        "evaluated_at": stamp,
    }
    db.execute(
        """UPDATE goal_specs
           SET criteria_json=?, outcome_eval_json=?, revision=revision+1, updated=?
           WHERE goal=?""",
        (pack(criteria), pack(next_eval), stamp, clean_gid),
    )
    re_res = dispatch_remediation_milestone(
        db,
        clean_gid,
        failed_criteria_ids=[clean_cid],
        trigger="human_reject",
        reason=clean_note or f"人工打回验收标准「{target['text']}」",
        remediation_hints={clean_cid: clean_note} if clean_note else None,
        reset_streaks=True,
    )
    return {
        "ok": True,
        "dispatched_task_id": str(re_res.get("task_id") or ""),
        "goal": goals_plans.get_goal_detail(db, clean_gid),
    }


def evaluate_goal(
    store,
    gid: str,
    *,
    eval_fn: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    max_conflict_retries: int = 2,
) -> dict[str, Any]:
    """Full 3-phase Goal Evaluation (read snapshot -> evaluate outside tx -> commit & replan) with 409 retry."""
    last_exc: Problem | None = None
    for attempt in range(max(1, int(max_conflict_retries or 0) + 1)):
        with store.read() as db:
            snap = collect_goal_evidence_snapshot(db, store.root, gid)
        eval_res = evaluate_evidence_unlocked(snap, eval_fn=eval_fn)
        try:
            with store.tx() as db:
                # Re-preserve explicit human passed verdicts committed concurrently during evaluation
                cur_spec = db.execute("SELECT criteria_json FROM goal_specs WHERE goal=?", (str(gid or "").strip(),)).fetchone()
                if cur_spec:
                    cur_crit = {
                        str(x.get("id") or ""): x
                        for x in goals_plans._safe_json_loads(cur_spec["criteria_json"], [])
                        if isinstance(x, dict)
                    }
                    merged_crit = []
                    for c_ev in (eval_res.get("criteria") or []):
                        c_live = cur_crit.get(str(c_ev.get("id") or ""))
                        if c_live and c_live.get("verified_by") == "human":
                            merged_crit.append(c_live)
                        else:
                            merged_crit.append(c_ev)
                    eval_res = {**eval_res, "criteria": merged_crit}
                    eval_res["score_passed"] = sum(1 for x in merged_crit if x.get("status") == "passed")
                    eval_res["score_total"] = len(merged_crit)
                outcome = apply_evaluation_and_replan(db, gid, eval_res)
                detail = goals_plans.get_goal_detail(db, gid)
            return {**outcome, "eval": eval_res, "goal": detail}
        except Problem as exc:
            if exc.status == 409 and attempt < max_conflict_retries:
                last_exc = exc
                time.sleep(0.05 * (attempt + 1))
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise Problem("专项评估冲突重试耗尽", 409)


def schedule_goal_evaluation_async(
    store,
    gid: str,
    *,
    wake_fn: Callable[[], Any] | None = None,
    eval_fn: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
) -> bool:
    """Kick off background Goal Evaluation outside SQLite tx (deduplicated per goal ID)."""
    clean_gid = str(gid or "").strip()
    if not clean_gid:
        return False
    with _EVAL_LOCK:
        if clean_gid in _EVAL_INFLIGHT:
            return False
        _EVAL_INFLIGHT.add(clean_gid)

    def _run() -> None:
        try:
            res = evaluate_goal(store, clean_gid, eval_fn=eval_fn)
            if res.get("dispatched_task_id") and callable(wake_fn):
                try:
                    wake_fn()
                except Exception:
                    pass
        except Exception as exc:
            import sys
            print(f"[goal_evaluator] async eval failed for {clean_gid}: {exc}", file=sys.stderr, flush=True)
            try:
                with store.tx() as _edb:
                    sp = _edb.execute("SELECT pm_feed_json FROM goal_specs WHERE goal=?", (clean_gid,)).fetchone()
                    if sp is not None:
                        pm_feed = goals_plans._normalize_pm_feed_list(goals_plans._safe_json_loads(sp["pm_feed_json"], []))
                        st = now()
                        pm_feed.append({
                            "id": f"pm_{uid()[:8]}",
                            "role": "vixi",
                            "kind": "alert",
                            "time_label": goals_plans._fmt_time_hm(st),
                            "body": f"自动验收评估异常：{str(exc)[:200]}",
                            "created": st,
                        })
                        _edb.execute("UPDATE goal_specs SET pm_feed_json=?, updated=? WHERE goal=?", (pack(pm_feed[-40:]), st, clean_gid))
            except Exception:
                pass
        finally:
            with _EVAL_LOCK:
                _EVAL_INFLIGHT.discard(clean_gid)

    threading.Thread(target=_run, daemon=True, name=f"veeco-goal-eval-{clean_gid[:8]}").start()
    return True
