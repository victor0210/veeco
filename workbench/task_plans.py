"""Single-task Plan Mode confirmation engine & session compaction."""
from __future__ import annotations

import re

from .store import Problem, event, now, one, pack, rows, uid

PLAN_CONFIRM_PHASE = "制定方案"
PLAN_AUTONOMIES = ("auto", "step_confirm")


def plan_phases_for_flow(flow: str) -> list[str]:
    clean = str(flow or "brief").strip().lower()
    if clean == "build":
        return [PLAN_CONFIRM_PHASE, "研发", "测试与验收"]
    if clean == "research":
        return [PLAN_CONFIRM_PHASE, "撰写报告", "验收"]
    return [PLAN_CONFIRM_PHASE, "交付草稿", "验收"]


def has_task_plan(db, tid: str) -> bool:
    return bool(db.execute("SELECT 1 FROM task_plans WHERE task=?", (tid,)).fetchone())


def init_task_plan(db, tid: str, flow: str, autonomy: str = "auto") -> dict:
    clean_autonomy = str(autonomy or "auto").strip().lower()
    if clean_autonomy not in PLAN_AUTONOMIES:
        clean_autonomy = "auto"
    phases = plan_phases_for_flow(flow)
    stamp = now()
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_phases:" + tid, pack(phases)))
    db.execute(
        """INSERT INTO task_plans(task,status,summary,criteria_json,questions_json,steps_json,autonomy,user_note,revision,raw_plan,updated)
           VALUES(?,?,?,?,?,?,?,?,1,?,?)
           ON CONFLICT(task) DO UPDATE SET
             status='planning', summary='', criteria_json='[]', questions_json='[]', steps_json='[]',
             autonomy=excluded.autonomy, user_note='', revision=task_plans.revision+1, raw_plan='', updated=excluded.updated""",
        (tid, "planning", "", "[]", "[]", "[]", clean_autonomy, "", "", stamp),
    )
    return {"task": tid, "phases": phases, "status": "planning"}


def _normalize_plan_steps(raw_steps, fallback_title: str = "") -> list[dict]:
    steps = []
    if isinstance(raw_steps, list):
        for idx, s in enumerate(raw_steps):
            if isinstance(s, str):
                title = s.strip()
                detail = title
                risk = "low"
                enabled = True
                done = False
            elif isinstance(s, dict):
                title = str(s.get("title") or "").strip()
                detail = str(s.get("detail") or s.get("body") or title).strip()
                risk = str(s.get("risk") or "low").strip().lower()
                if risk not in ("low", "write", "external"):
                    risk = "low"
                enabled = bool(s.get("enabled", True))
                done = bool(s.get("done", False))
            else:
                continue
            if not title:
                continue
            steps.append({
                "id": str((s.get("id") if isinstance(s, dict) else None) or f"s{idx + 1}")[:32],
                "title": title[:140],
                "detail": detail[:600],
                "risk": risk,
                "enabled": enabled,
                "done": done,
            })
            if len(steps) >= 8:
                break
    if not steps:
        steps = [{
            "id": "s1",
            "title": f"处理：{fallback_title[:44] or '当前任务'}",
            "detail": "按需求推进并给出清晰结论",
            "risk": "low",
            "enabled": True,
            "done": False,
        }]
    return steps


def parse_plan_output(output: str, fallback_title: str = "", fallback_criteria: str = "") -> dict:
    """Parse structured JSON plan output, falling back gracefully to Markdown bullets."""
    from . import goals_plans as gp

    raw = gp._strip_model_markup(output)
    clean_title = str(fallback_title or "").strip()[:60]
    parsed = gp._extract_json_block(raw)
    if parsed:
        summary = gp._strip_model_markup(str(parsed.get("summary") or "")).strip()[:500]
        criteria = gp._normalize_criteria_list(parsed.get("criteria"), fallback_text=fallback_criteria, allow_empty=True)
        questions = gp._normalize_questions_list(parsed.get("questions"))
        steps = _normalize_plan_steps(parsed.get("steps"), fallback_title=clean_title)
        if not summary:
            summary = f"围绕「{clean_title}」整理了 {len(steps)} 步执行方案，确认后立即推进。" if clean_title else f"已制定 {len(steps)} 步执行方案，请确认后开始。"
        return {
            "summary": summary,
            "criteria": criteria,
            "questions": questions,
            "steps": steps,
        }

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    summary = ""
    step_lines = []
    for ln in lines:
        m = re.match(r"^(?:\d+[.)、]|[-*•])\s+(.+)$", ln)
        if m:
            txt = gp._strip_model_markup(m.group(1)).strip()
            if txt:
                step_lines.append(txt)
        elif not summary and not ln.startswith("#") and not ln.startswith("```"):
            cand_sum = gp._strip_model_markup(ln.lstrip("*")).strip()[:400]
            if cand_sum and not re.fullmatch(r"[\W_]+", cand_sum):
                summary = cand_sum
    if not summary:
        summary = (
            f"将围绕「{clean_title}」分 {len(step_lines) or 1} 步执行并给出结论，确认后开始。"
            if clean_title
            else f"已整理初步方案（{len(step_lines) or 1} 步），请核对并确认执行。"
        )
    steps = _normalize_plan_steps(
        [{"title": s[:80], "detail": s, "risk": "write" if re.search(r"修改|写入|删除|编辑|patch|write", s, re.I) else "low"} for s in step_lines[:8]],
        fallback_title=clean_title,
    )
    criteria = gp._normalize_criteria_list([], fallback_text=fallback_criteria, allow_empty=True)
    return {"summary": summary, "criteria": criteria, "questions": [], "steps": steps}


def on_plan_stage_finished(db, tid: str, output: str) -> None:
    from . import goals_plans as gp

    cand = one(db, "SELECT title,body,criteria FROM candidates WHERE id=?", (tid,))
    effective_title = gp._clean_prompt_headline(cand.get("body") or "", cand.get("title") or "")
    parsed = parse_plan_output(output, fallback_title=effective_title, fallback_criteria=cand["criteria"])
    stamp = now()
    existing = db.execute("SELECT revision,autonomy FROM task_plans WHERE task=?", (tid,)).fetchone()
    if existing:
        db.execute(
            """UPDATE task_plans SET status='awaiting_confirm',summary=?,criteria_json=?,questions_json=?,
               steps_json=?,raw_plan=?,revision=revision+1,updated=? WHERE task=?""",
            (
                parsed["summary"],
                pack(parsed["criteria"]),
                pack(parsed["questions"]),
                pack(parsed["steps"]),
                str(output or "")[:20000],
                stamp,
                tid,
            ),
        )
    else:
        db.execute(
            """INSERT INTO task_plans(task,status,summary,criteria_json,questions_json,steps_json,autonomy,user_note,revision,raw_plan,updated)
               VALUES(?,?,?,?,?,?,?,?,1,?,?)""",
            (
                tid,
                "awaiting_confirm",
                parsed["summary"],
                pack(parsed["criteria"]),
                pack(parsed["questions"]),
                pack(parsed["steps"]),
                "auto",
                "",
                str(output or "")[:20000],
                stamp,
            ),
        )
    db.execute(
        "UPDATE tasks SET status='waiting',stage=1,lease='',tries=0,reason='plan_confirm',wake=0,updated=? WHERE id=?",
        (stamp, tid),
    )
    event(db, tid, "plan_ready", parsed["summary"])
    try:
        from . import work_tracks
        work_tracks.auto_sync_entity(db, "task", tid)
    except Exception:
        pass


def _row_to_plan_dict(row, fallback_title: str = "") -> dict:
    from . import goals_plans as gp

    if not row:
        return {}
    raw_summary = str(row["summary"] or "")
    steps = gp._safe_json_loads(row["steps_json"], [])
    criteria = gp._safe_json_loads(row["criteria_json"], [])
    needs_heal = bool(
        re.search(r"DSML|function_calls|tool_call", raw_summary, re.IGNORECASE)
        or (steps and len(steps) == 1 and str(steps[0].get("detail") or "") == "按计划完成核心改动与本地核验")
    )
    if needs_heal:
        re_parsed = parse_plan_output(row.get("raw_plan") or raw_summary, fallback_title=fallback_title)
        raw_summary = re_parsed["summary"]
        if not steps or (len(steps) == 1 and str(steps[0].get("detail") or "") == "按计划完成核心改动与本地核验"):
            steps = re_parsed["steps"]
        criteria = [c for c in criteria if str(c.get("text") or "").strip() not in gp._GENERIC_PLAN_CRITERIA]
    return {
        "task": row["task"],
        "status": row["status"],
        "summary": raw_summary,
        "criteria": criteria,
        "questions": gp._safe_json_loads(row["questions_json"], []),
        "steps": steps,
        "autonomy": row["autonomy"] if row["autonomy"] in PLAN_AUTONOMIES else "auto",
        "user_note": row["user_note"] or "",
        "revision": int(row["revision"] or 1),
        "updated": int(row["updated"] or 0),
    }


def get_task_plan(db, tid: str) -> dict | None:
    from . import goals_plans as gp

    row = db.execute(
        "SELECT p.*, c.title AS _cand_title, c.body AS _cand_body FROM task_plans p LEFT JOIN candidates c ON c.id=p.task WHERE p.task=?",
        (tid,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    fb = gp._clean_prompt_headline(d.get("_cand_body") or "", d.get("_cand_title") or "")
    return _row_to_plan_dict(d, fallback_title=fb)


def task_plans_map(db) -> dict[str, dict]:
    from . import goals_plans as gp

    out = {}
    for row in rows(
        db,
        "SELECT p.*, c.title AS _cand_title, c.body AS _cand_body FROM task_plans p LEFT JOIN candidates c ON c.id=p.task",
    ):
        fb = gp._clean_prompt_headline(row.get("_cand_body") or "", row.get("_cand_title") or "")
        out[row["task"]] = _row_to_plan_dict(row, fallback_title=fb)
    return out


def confirm_task_plan(db, data: dict) -> dict:
    from . import goals_plans as gp

    tid = str(data.get("id") or data.get("task") or "").strip()
    decision = str(data.get("decision") or "approve").strip().lower()
    if not tid or decision not in ("approve", "revise", "cancel"):
        raise Problem("无效的方案确认请求")
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    cand = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
    plan_row = db.execute("SELECT * FROM task_plans WHERE task=?", (tid,)).fetchone()
    if not plan_row:
        raise Problem("当前任务没有待确认的执行方案", 404)
    plan = dict(plan_row)

    req_id = str(data.get("request_id") or "").strip()[:120]
    if req_id:
        known = db.execute("SELECT value FROM meta WHERE key=?", (f"plan_req:{tid}:{req_id}",)).fetchone()
        if known:
            return {"ok": True, "id": tid, "decision": decision, "plan": get_task_plan(db, tid)}

    if data.get("revision") is not None and int(data["revision"]) != int(plan["revision"]):
        raise Problem("方案已在其他终端更新，请刷新后重试", 409)

    stamp = now()
    if decision == "cancel":
        db.execute(
            "UPDATE task_plans SET status='cancelled',revision=revision+1,updated=? WHERE task=?",
            (stamp, tid),
        )
        db.execute(
            "UPDATE tasks SET status='paused',reason='已取消执行方案',wake=0,lease='',updated=? WHERE id=?",
            (stamp, tid),
        )
        event(db, tid, "plan_cancelled", "用户取消了当前执行方案")
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
    elif decision == "revise":
        note = str(data.get("user_note") or data.get("feedback") or "").strip()[:2000]
        if not note:
            raise Problem("请输入需要调整方案的意见")
        db.execute(
            "UPDATE task_plans SET status='revising',user_note=?,revision=revision+1,updated=? WHERE task=?",
            (note, stamp, tid),
        )
        db.execute("DELETE FROM steps WHERE task=? AND stage=0", (tid,))
        db.execute("DELETE FROM meta WHERE key=?", (f"task_question:{tid}",))
        db.execute(
            "UPDATE tasks SET status='queued',stage=0,reason='',wake=0,lease='',tries=0,updated=? WHERE id=?",
            (stamp, tid),
        )
        event(db, tid, "material", f"方案修订意见：{note}")
        event(db, tid, "plan_revised", note)
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
    else:
        if plan["status"] not in ("awaiting_confirm", "planning", "revising"):
            raise Problem("当前方案状态无需重复批准", 409)
        criteria = (
            gp._normalize_criteria_list(data["criteria"], fallback_text="", allow_empty=True)
            if "criteria" in data
            else gp._safe_json_loads(plan["criteria_json"], [])
        )
        raw_qs = data.get("questions") if "questions" in data else gp._safe_json_loads(plan["questions_json"], [])
        questions = gp._normalize_questions_list(raw_qs)
        steps = (
            _normalize_plan_steps(data["steps"], fallback_title=cand["title"])
            if "steps" in data
            else gp._safe_json_loads(plan["steps_json"], [])
        )
        if not any(s.get("enabled", True) for s in steps):
            raise Problem("请至少保留一个执行步骤")
        autonomy = str(data.get("autonomy") or plan["autonomy"] or "auto").strip().lower()
        if autonomy not in PLAN_AUTONOMIES:
            autonomy = "auto"
        user_note = str(data.get("user_note") or "").strip()[:2000]
        new_criteria_text = gp._format_criteria_metric(criteria, fallback=cand["criteria"])

        db.execute(
            """UPDATE task_plans SET status='approved',criteria_json=?,questions_json=?,steps_json=?,
               autonomy=?,user_note=?,revision=revision+1,updated=? WHERE task=?""",
            (pack(criteria), pack(questions), pack(steps), autonomy, user_note, stamp, tid),
        )
        db.execute("UPDATE candidates SET criteria=?,version=version+1 WHERE id=?", (new_criteria_text, tid))

        lines = ["【用户已批准执行方案】"]
        if plan["summary"]:
            lines.append(f"方案概述：{plan['summary']}")
        checked_c = [c["text"] for c in criteria if c.get("checked", True)]
        if checked_c:
            lines.append("验收标准：\n" + "\n".join(f"- {x}" for x in checked_c))
        q_lines = []
        for q in questions:
            ans = str(q.get("custom") or q.get("answer") or "").strip()
            if ans:
                q_lines.append(f"- {q['question']} → {ans}")
        if q_lines:
            lines.append("已确认决策：\n" + "\n".join(q_lines))
        enabled_s = [s for s in steps if s.get("enabled", True)]
        lines.append(
            "批准执行步骤：\n"
            + "\n".join(f"{i + 1}. {s['title']}" + (f"（{s['detail']}）" if s.get("detail") and s["detail"] != s["title"] else "") for i, s in enumerate(enabled_s))
        )
        if user_note:
            lines.append(f"补充指示：{user_note}")
        lines.append("推进策略：" + ("全自动推进直至验收交付" if autonomy == "auto" else "关键节点留意提示"))
        compiled = "\n\n".join(lines)

        event(db, tid, "material", compiled)
        event(db, tid, "plan_approved", plan["summary"] or "已批准执行方案")
        next_stage = max(1, int(t["stage"] or 0))
        db.execute("DELETE FROM meta WHERE key=?", (f"task_question:{tid}",))
        db.execute(
            "UPDATE tasks SET status='queued',stage=?,reason='',wake=0,lease='',tries=0,updated=? WHERE id=?",
            (next_stage, stamp, tid),
        )
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
        if cand["agent"] == "auto":
            from . import task_todolist
            from .store import task_phases
            rnd = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0])
            task_todolist.sync_from_approved_plan(
                db, tid, steps, task_phases(db, tid, cand["flow"]), round_no=rnd,
            )

    if req_id:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"plan_req:{tid}:{req_id}", "1"))
    return {"ok": True, "id": tid, "decision": decision, "plan": get_task_plan(db, tid)}


def compact_session(db, kind: str, target_id: str) -> dict:
    """Create a compact summary checkpoint for a task session or agent chat thread."""
    clean_kind = str(kind or "").strip().lower()
    tid = str(target_id or "").strip()
    if not tid or clean_kind not in ("task", "thread"):
        raise Problem("请指定需要压缩的会话")
    stamp = now()
    if clean_kind == "task":
        t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
        from .store import task_turns
        turns = task_turns(db, tid, task_row=t, candidate_row=c)
        from . import semantic_compaction
        summary = f"已压缩 {len(turns)} 轮对话上下文：\n" + semantic_compaction.build_deterministic_summary(
            goal_text=f"{c.get('title') or ''}\n{c.get('body') or ''}".strip(),
            messages=[
                {
                    "role": ("user" if tr["role"] == "user" else "assistant"),
                    "content": str(tr.get("text") or ""),
                }
                for tr in turns
            ],
        )
        event(db, tid, "material", f"【会话上下文压缩摘要】\n{summary}")
        event(db, tid, "compact", summary[:400])
        try:
            from . import task_sessions
            task_sessions.clear_task_sessions(db, tid)
            semantic_compaction.consume_precompact(db, tid, "exec")
        except Exception:
            pass
        return {"ok": True, "kind": "task", "id": tid, "summary": summary}

    thread = one(db, "SELECT * FROM agent_threads WHERE id=?", (tid,))
    msgs = rows(
        db,
        "SELECT rowid,role,content,created FROM agent_messages WHERE thread=? ORDER BY created ASC,rowid ASC",
        (tid,),
    )
    from . import semantic_compaction
    summary = semantic_compaction.build_deterministic_summary(
        goal_text=str(thread.get("title") or ""),
        messages=[{"role": str(m.get("role") or ""), "content": str(m.get("content") or "")} for m in msgs],
    )
    upto_rowid = max((int(m.get("rowid") or 0) for m in msgs), default=0)
    # Persist watermark in meta so agent_messages adjacency (used by intent_memory.record) stays intact.
    semantic_compaction.save_thread_compact_watermark(db, tid, upto_rowid, summary)
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, tid))
    from .agent_core import get_thread
    return {"ok": True, "kind": "thread", "id": tid, "summary": summary, "upto_rowid": upto_rowid, "thread": get_thread(db, tid)}
