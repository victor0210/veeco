"""Brain-planned and continuously monitored live Task Todolist for auto routing mode."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

from .store import event, now, rows, task_phases, task_stage_specs

TODOLIST_META_PREFIX = "task_todolist:"
VALID_STATUSES = ("pending", "in_progress", "done", "failed", "skipped")
MAX_ITEMS = 16
MONITOR_THROTTLE_SEC = 12.0

_LOCK = threading.Lock()
_PLAN_INFLIGHT: set[tuple[str, int]] = set()
_MONITOR_INFLIGHT: set[str] = set()
_MONITOR_STATE: dict[str, tuple[float, str]] = {}

_AGENT_SHORT_LABELS = {
    "antigravity": "Antigravity",
    "codex": "Codex",
    "claude": "Claude",
    "deepseek": "DeepSeek",
    "grokbot": "Grok",
    "local": "Local",
}


def _meta_key(tid: str) -> str:
    return f"{TODOLIST_META_PREFIX}{str(tid or '').strip()}"


def _agent_label(agent: str) -> str:
    raw = str(agent or "").strip()
    if not raw or raw == "auto":
        return ""
    if raw in _AGENT_SHORT_LABELS:
        return _AGENT_SHORT_LABELS[raw]
    if raw.startswith("model:"):
        return raw.split(":", 1)[1].capitalize()
    if raw.startswith("cli:"):
        return raw.split(":", 1)[1]
    return raw


def _extract_json_block(raw: str) -> dict | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```\s*$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        parsed = json.loads(m.group(0))
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, TypeError):
        return None


def _normalize_items(raw_items, *, max_stage: int = 0) -> list[dict]:
    if not isinstance(raw_items, list):
        return []
    stamp = now()
    out: list[dict] = []
    seen_ids: set[str] = set()
    for idx, raw in enumerate(raw_items[:MAX_ITEMS]):
        if isinstance(raw, str):
            raw = {"title": raw}
        if not isinstance(raw, dict):
            continue
        title = " ".join(str(raw.get("title") or "").split()).strip()[:120]
        if not title:
            continue
        item_id = str(raw.get("id") or f"t{idx + 1}").strip()[:40] or f"t{idx + 1}"
        if item_id in seen_ids:
            item_id = f"t{idx + 1}_{len(seen_ids)}"
        seen_ids.add(item_id)
        status = str(raw.get("status") or "pending").strip().lower()
        if status not in VALID_STATUSES:
            status = "pending"
        try:
            st = int(raw.get("stage", 0))
        except (TypeError, ValueError):
            st = 0
        st = max(0, min(max_stage, st)) if max_stage >= 0 else max(0, st)
        note = " ".join(str(raw.get("note") or "").split()).strip()[:140]
        agent = str(raw.get("agent") or "").strip()[:48]
        try:
            upd = int(raw.get("updated_at") or stamp)
        except (TypeError, ValueError):
            upd = stamp
        out.append({
            "id": item_id,
            "title": title,
            "status": status,
            "stage": st,
            "agent": agent,
            "note": note,
            "updated_at": upd,
        })
    return out


def _normalize_todolist(raw: dict | None, *, default_round: int = 1) -> dict | None:
    if not isinstance(raw, dict):
        return None
    items = _normalize_items(raw.get("items"), max_stage=99)
    if not items:
        return None
    try:
        version = max(1, int(raw.get("version") or 1))
    except (TypeError, ValueError):
        version = 1
    try:
        rnd = max(1, int(raw.get("round") or default_round))
    except (TypeError, ValueError):
        rnd = default_round
    source = str(raw.get("source") or "heuristic").strip().lower()
    if source not in ("heuristic", "brain", "plan", "agent"):
        source = "heuristic"
    mode = str(raw.get("mode") or "routing").strip().lower()
    if mode not in ("routing", "shadow"):
        mode = "routing"
    default_lbl = "执行清单" if source == "agent" else ("旁路追踪" if mode == "shadow" else "调度大脑")
    brain_label = " ".join(str(raw.get("brain_label") or default_lbl).split()).strip()[:48] or default_lbl
    summary = " ".join(str(raw.get("summary") or "").split()).strip()[:160]
    try:
        updated_at = int(raw.get("updated_at") or now())
    except (TypeError, ValueError):
        updated_at = now()
    return {
        "version": version,
        "round": rnd,
        "mode": mode,
        "source": source,
        "brain_label": brain_label,
        "summary": summary,
        "items": items,
        "updated_at": updated_at,
    }


def get_todolist(db, tid: str) -> dict | None:
    clean_id = str(tid or "").strip()
    if not clean_id:
        return None
    row = db.execute("SELECT value FROM meta WHERE key=?", (_meta_key(clean_id),)).fetchone()
    if not row or not row["value"]:
        return None
    try:
        parsed = json.loads(row["value"])
    except (ValueError, TypeError):
        return None
    return _normalize_todolist(parsed)


def todolists_map(db) -> dict[str, dict]:
    from .store import meta_prefix_rows

    out: dict[str, dict] = {}
    for row in meta_prefix_rows(db, TODOLIST_META_PREFIX):
        key = str(row.get("key") or "")
        tid = key[len(TODOLIST_META_PREFIX):].strip()
        if not tid or not row.get("value"):
            continue
        try:
            parsed = json.loads(row["value"])
        except (ValueError, TypeError):
            continue
        norm = _normalize_todolist(parsed)
        if norm:
            out[tid] = norm
    return out


def save_todolist(db, tid: str, todo: dict, *, bump_version: bool = True) -> dict | None:
    clean_id = str(tid or "").strip()
    if not clean_id:
        return None
    existing = get_todolist(db, clean_id)
    norm = _normalize_todolist(todo)
    if not norm:
        return None
    if existing and bump_version:
        norm["version"] = int(existing.get("version") or 1) + 1
    elif not existing:
        norm["version"] = max(1, int(norm.get("version") or 1))
    norm["updated_at"] = now()
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (_meta_key(clean_id), json.dumps(norm, ensure_ascii=False)),
    )
    return norm


def delete_todolist(db, tid: str) -> None:
    clean_id = str(tid or "").strip()
    if clean_id:
        db.execute("DELETE FROM meta WHERE key=?", (_meta_key(clean_id),))


def _feature_summary(title: str, body: str, flow: str, has_attachments: bool, task_mode: str) -> tuple[str, str]:
    try:
        from . import smart_routing
        feat = smart_routing.classify_task_features(
            f"{title}\n{body}".strip(),
            flow=flow or "brief",
            has_attachments=has_attachments,
            task_mode=task_mode or "full",
        )
        domain = str(feat.get("domain") or "analysis")
        label = smart_routing.DOMAIN_LABELS.get(domain, "常规任务")
        return domain, label
    except Exception:
        return "analysis", "常规任务"


def _is_routing_spec(agent: str) -> bool:
    norm = str(agent or "").strip().lower()
    return norm == "auto" or norm.startswith("route:")


def should_use_todolist(
    *,
    agent: str = "auto",
    flow: str = "brief",
    title: str = "",
    body: str = "",
    phases: list[str] | None = None,
    has_attachments: bool = False,
    task_mode: str = "full",
    has_plan: bool = False,
    is_direct_model: bool = False,
) -> bool:
    clean_flow = str(flow or "brief").strip().lower()
    clean_agent = str(agent or "").strip().lower()
    if clean_flow in ("archive", "quick") or clean_agent == "local" or is_direct_model:
        return False
    if has_plan:
        return True
    clean_phases = [str(p).strip() for p in (phases or []) if str(p).strip()]
    if len(clean_phases) <= 1 and not has_attachments and str(task_mode or "full").strip().lower() != "computer_use":
        domain, _ = _feature_summary(title, body, clean_flow, has_attachments, task_mode)
        if domain == "quick":
            return False
    return True


def _heuristic_items(
    *,
    title: str,
    body: str,
    flow: str,
    phases: list[str],
    stage_specs: list[dict] | None,
    has_attachments: bool,
    task_mode: str,
) -> tuple[list[dict], str]:
    domain, domain_label = _feature_summary(title, body, flow, has_attachments, task_mode)
    clean_phases = [str(p).strip() for p in (phases or []) if str(p).strip()] or ["交付"]
    specs = stage_specs or []
    items: list[dict] = []

    if len(clean_phases) == 1:
        p0 = clean_phases[0]
        if domain == "code":
            titles = ["定位关联代码与排查现状", "完成实现调整与自检验证", f"整理改动说明并{p0}"]
        elif domain == "browser":
            titles = ["打开目标页面并采集上下文", "执行核对与关键交互操作", f"整理核验结果并{p0}"]
        elif domain == "vision":
            titles = ["识别附件图片中的核心信息", "结合需求分析定位要点", f"输出结构化结论并{p0}"]
        else:
            titles = ["梳理需求范围与已有背景", "完成分析提炼与核心内容", f"自检完整性并{p0}"]
        for idx, step_title in enumerate(titles):
            items.append({
                "id": f"t{idx + 1}",
                "title": step_title,
                "status": "in_progress" if idx == 0 else "pending",
                "stage": 0,
                "agent": "",
                "note": "",
            })
        return items, f"按{domain_label}特征拆解为 {len(items)} 步"

    for s_idx, pname in enumerate(clean_phases):
        spec = specs[s_idx] if s_idx < len(specs) and isinstance(specs[s_idx], dict) else None
        spec_duty = str((spec or {}).get("duty") or "").strip()
        spec_agent = _agent_label(str((spec or {}).get("agent") or ""))
        if s_idx == 0 and len(clean_phases) >= 2:
            if "思考" in pname or "规划" in pname or "方案" in pname or "调研" in pname:
                titles_for_stage = [
                    "阅读上下文并拆解关键执行要点",
                    spec_duty[:80] if spec_duty else f"完成{pname}并明确执行边界",
                ]
            elif domain == "code":
                titles_for_stage = ["定位关联模块与现状分析", f"实施改动并执行「{pname}」"]
            else:
                titles_for_stage = ["梳理需求与背景资料", f"完成「{pname}」阶段核心产出"]
        elif "验收" in pname or "测试" in pname or "核" in pname:
            review_label = pname if pname.startswith("独立") else f"独立{pname}"
            titles_for_stage = [spec_duty[:80] if spec_duty else f"{review_label}并核对关键依据"]
        else:
            titles_for_stage = [spec_duty[:80] if spec_duty else f"推进「{pname}」并完善交付细节"]

        for sub_title in titles_for_stage:
            idx = len(items)
            items.append({
                "id": f"t{idx + 1}",
                "title": sub_title,
                "status": "in_progress" if idx == 0 else "pending",
                "stage": s_idx,
                "agent": spec_agent if idx == 0 else "",
                "note": "",
            })
            if len(items) >= MAX_ITEMS:
                break
        if len(items) >= MAX_ITEMS:
            break

    return items, f"按{domain_label}与 {len(clean_phases)} 个阶段拆解推进"


def seed_heuristic_todolist(
    db,
    tid: str,
    *,
    title: str = "",
    body: str = "",
    flow: str = "brief",
    agent: str = "auto",
    phases: list[str] | None = None,
    stage_specs: list[dict] | None = None,
    round_no: int = 1,
    line: str = "personal",
    has_attachments: bool = False,
    task_mode: str = "full",
    is_direct_model: bool = False,
) -> dict | None:
    eff_phases = list(phases) if phases else task_phases(db, tid, flow)
    if not should_use_todolist(
        agent=agent,
        flow=flow,
        title=title,
        body=body,
        phases=eff_phases,
        has_attachments=has_attachments,
        task_mode=task_mode,
        is_direct_model=is_direct_model,
    ):
        delete_todolist(db, tid)
        return None
    eff_specs = stage_specs if stage_specs is not None else task_stage_specs(db, tid)
    items, summary = _heuristic_items(
        title=title,
        body=body,
        flow=flow,
        phases=eff_phases,
        stage_specs=eff_specs,
        has_attachments=has_attachments,
        task_mode=task_mode,
    )
    is_routing = _is_routing_spec(agent)
    payload = {
        "version": 1,
        "round": max(1, int(round_no or 1)),
        "mode": "routing" if is_routing else "shadow",
        "source": "heuristic",
        "brain_label": "调度大脑" if is_routing else "旁路追踪",
        "summary": summary,
        "items": items,
    }
    return save_todolist(db, tid, payload, bump_version=True)


def sync_from_approved_plan(db, tid: str, plan_steps: list[dict], phases: list[str], *, round_no: int = 1) -> dict | None:
    enabled = [s for s in (plan_steps or []) if isinstance(s, dict) and s.get("enabled", True)]
    if not enabled:
        return get_todolist(db, tid)
    clean_phases = [str(p).strip() for p in (phases or []) if str(p).strip()]
    exec_stage = 1 if len(clean_phases) > 1 and clean_phases[0] == "制定方案" else 0
    review_stage = len(clean_phases) - 1 if len(clean_phases) > exec_stage + 1 else exec_stage
    items: list[dict] = []
    for idx, step in enumerate(enabled[:MAX_ITEMS - (1 if review_stage > exec_stage else 0)]):
        st_title = " ".join(str(step.get("title") or "").split()).strip()
        if not st_title:
            continue
        items.append({
            "id": str(step.get("id") or f"p{idx + 1}"),
            "title": st_title,
            "status": "in_progress" if idx == 0 else "pending",
            "stage": exec_stage,
            "agent": "",
            "note": "",
        })
    if review_stage > exec_stage and len(items) < MAX_ITEMS:
        rev_name = clean_phases[review_stage]
        items.append({
            "id": "p_review",
            "title": f"{rev_name}与交付核对",
            "status": "pending",
            "stage": review_stage,
            "agent": "",
            "note": "",
        })
    if not items:
        return get_todolist(db, tid)
    return save_todolist(
        db,
        tid,
        {
            "round": max(1, int(round_no or 1)),
            "mode": "routing",
            "source": "plan",
            "brain_label": "已批准方案",
            "summary": f"按已批准方案拆解为 {len(items)} 步推进",
            "items": items,
        },
        bump_version=True,
    )


def _promote_stage_items(items: list[dict], *, active_stage: int, runner_label: str = "") -> str:
    active_title = ""
    found_active = False
    for it in items:
        st = int(it.get("stage") or 0)
        if st < active_stage:
            if it["status"] != "skipped":
                it["status"] = "done"
        elif st == active_stage:
            if it["status"] in ("done", "skipped"):
                continue
            if not found_active:
                it["status"] = "in_progress"
                if runner_label:
                    it["agent"] = runner_label
                found_active = True
                active_title = it["title"]
            elif it["status"] == "in_progress":
                it["status"] = "pending"
        else:
            if it["status"] == "in_progress":
                it["status"] = "pending"
    if not found_active:
        for it in items:
            if it["status"] not in ("done", "skipped"):
                it["status"] = "in_progress"
                if runner_label:
                    it["agent"] = runner_label
                active_title = it["title"]
                break
    return active_title


def on_stage_claimed(
    db,
    tid: str,
    *,
    stage: int,
    phase_name: str,
    runner: str,
    phases: list[str],
    round_no: int = 1,
    candidate_row: dict | None = None,
    stage_specs: list[dict] | None = None,
    task_mode: str = "full",
    has_attachments: bool = False,
    is_direct_model: bool = False,
) -> dict | None:
    cand = candidate_row or {}
    cand_flow = str(cand.get("flow") or "brief").strip().lower()
    if cand_flow in ("archive", "quick") or is_direct_model:
        return None
    todo = get_todolist(db, tid)
    if todo is None:
        todo = seed_heuristic_todolist(
            db,
            tid,
            title=str(cand.get("title") or ""),
            body=str(cand.get("body") or ""),
            flow=cand_flow,
            agent=str(cand.get("agent") or "auto"),
            phases=phases,
            stage_specs=stage_specs,
            round_no=round_no,
            line=str(cand.get("line") or "personal"),
            has_attachments=has_attachments,
            task_mode=task_mode,
            is_direct_model=is_direct_model,
        )
    if not todo:
        return None
    runner_label = _agent_label(runner)
    active_title = _promote_stage_items(todo["items"], active_stage=int(stage or 0), runner_label=runner_label)
    if runner_label and active_title:
        todo["summary"] = f"已调度 {runner_label} 推进：{active_title[:48]}"
    elif phase_name:
        todo["summary"] = f"正在推进「{phase_name}」"
    return save_todolist(db, tid, todo, bump_version=True)


_VERIFY_TOOL_RE = re.compile(r"\b(?:pytest|unittest|verify|test|vitest|jest|npm\s+test|cargo\s+test|go\s+test|eslint|tsc|check)\b|自检|验收|测试", re.I)
_EDIT_TOOL_RE = re.compile(r"\b(?:edit|write|patch|replace|apply|create_file|save_file|mkdir)\b|修改|写入|编辑|改动", re.I)


def sync_from_stream_signals(
    db,
    tid: str,
    *,
    stage: int = 0,
    runner: str = "",
    snap: dict | None = None,
) -> dict | None:
    """Tier-1 zero-cost shadow step tracker driven directly by native stream_bus tool/text events."""
    clean_id = str(tid or "").strip()
    if not clean_id:
        return None
    cur = get_todolist(db, clean_id)
    if not cur:
        return None
    if snap is None:
        try:
            from . import stream_bus
            snap = stream_bus.get_snapshot(clean_id)
        except Exception:
            snap = None
    if not isinstance(snap, dict):
        return None
    agent_steps = snap.get("todo_steps")
    if isinstance(agent_steps, list) and agent_steps:
        runner_lbl = _agent_label(runner)
        clean_agent_items: list[dict] = []
        for idx, raw_st in enumerate(agent_steps[:MAX_ITEMS]):
            if not isinstance(raw_st, dict):
                continue
            title = " ".join(str(raw_st.get("title") or "").split()).strip()[:120]
            if not title:
                continue
            st_val = str(raw_st.get("status") or "pending").strip().lower()
            if st_val not in VALID_STATUSES:
                st_val = "pending"
            clean_agent_items.append({
                "id": f"a{idx + 1}",
                "title": title,
                "status": st_val,
                "stage": int(stage or 0),
                "agent": runner_lbl,
                "note": "",
                "updated_at": now(),
            })
        if clean_agent_items:
            active_it = next((it for it in clean_agent_items if it["status"] == "in_progress"), None)
            done_cnt = sum(1 for it in clean_agent_items if it["status"] == "done")
            cur["source"] = "agent"
            cur["brain_label"] = "执行清单"
            cur["items"] = clean_agent_items
            if active_it:
                cur["summary"] = f"{active_it['title'][:48]}（{done_cnt}/{len(clean_agent_items)}）"
            else:
                cur["summary"] = f"已完成 {done_cnt}/{len(clean_agent_items)} 步"
            return save_todolist(db, clean_id, cur, bump_version=True)
    # Protect agent-authored checklists (`update_steps` / `TodoWrite` / `update_plan`) from heuristic overwrite
    if cur.get("source") == "agent":
        return cur
    s_tools = list(snap.get("tools") or [])
    if not s_tools and isinstance(snap.get("blocks"), list):
        for blk in snap["blocks"]:
            if isinstance(blk, dict) and blk.get("type") == "tool_group":
                s_tools.extend(t for t in (blk.get("tools") or []) if isinstance(t, dict))
    s_text = str(snap.get("text") or "").strip()
    if not s_tools and not s_text:
        return None

    stage_items = [it for it in cur["items"] if int(it.get("stage") or 0) == int(stage or 0)]
    if not stage_items:
        return None

    has_edit = False
    has_verify = False
    latest_note = ""
    for tl in s_tools:
        if not isinstance(tl, dict):
            continue
        blob = " ".join(str(tl.get(k) or "") for k in ("kind", "name", "label", "cmd", "path"))
        if _VERIFY_TOOL_RE.search(blob):
            has_verify = True
        elif _EDIT_TOOL_RE.search(blob) or tl.get("added") or tl.get("removed"):
            has_edit = True
        lbl = str(tl.get("label") or tl.get("cmd") or tl.get("path") or tl.get("name") or "").strip()
        if lbl:
            latest_note = lbl[:90]

    target_idx = 0
    if len(stage_items) >= 3:
        if has_verify or (has_edit and len(s_text) >= 180):
            target_idx = len(stage_items) - 1
        elif has_edit or len(s_tools) >= 3:
            target_idx = 1
        else:
            target_idx = 0
    elif len(stage_items) == 2:
        if has_edit or has_verify or len(s_tools) >= 2 or len(s_text) >= 180:
            target_idx = 1
        else:
            target_idx = 0

    changed = False
    runner_lbl = _agent_label(runner)
    for idx, it in enumerate(stage_items):
        if idx < target_idx:
            if it["status"] not in ("done", "skipped"):
                it["status"] = "done"
                if runner_lbl and not it.get("agent"):
                    it["agent"] = runner_lbl
                changed = True
        elif idx == target_idx:
            if it["status"] != "in_progress":
                it["status"] = "in_progress"
                if runner_lbl and not it.get("agent"):
                    it["agent"] = runner_lbl
                changed = True
            if latest_note and it.get("note") != latest_note:
                it["note"] = latest_note
                changed = True
    if changed:
        active_it = stage_items[target_idx]
        prefix = f"{runner_lbl}：" if runner_lbl else ""
        cur["summary"] = f"{prefix}{active_it['title'][:36]}" + (f" · {latest_note[:30]}" if latest_note else "")
        return save_todolist(db, clean_id, cur, bump_version=True)
    return cur


def on_stage_finished(
    db,
    tid: str,
    *,
    stage: int,
    phases: list[str],
    status: str = "queued",
    runner: str = "",
    error: str = "",
    rejected: bool = False,
    takeover: bool = False,
    is_last: bool = False,
) -> dict | None:
    todo = get_todolist(db, tid)
    if not todo:
        return None
    items = todo["items"]
    runner_label = _agent_label(runner)
    cur_stage = int(stage or 0)

    if error:
        err_note = " ".join(str(error or "").split()).strip()[:110]
        target = next((it for it in items if it["status"] == "in_progress"), None) or next(
            (it for it in items if int(it.get("stage") or 0) == cur_stage and it["status"] != "done"), None
        )
        if target:
            target["status"] = "failed" if status == "blocked" else "in_progress"
            if err_note:
                target["note"] = err_note
        todo["summary"] = "阶段执行受阻，待排查" if status == "blocked" else "阶段遇到异常，正在重试"
        return save_todolist(db, tid, todo, bump_version=True)

    if takeover:
        target = next((it for it in items if it["status"] == "in_progress"), None) or next(
            (it for it in items if int(it.get("stage") or 0) == cur_stage), None
        )
        if target:
            target["status"] = "in_progress"
            target["note"] = "等待人工在专属浏览器完成验证或登录"
        todo["summary"] = "等待专属浏览器接管验证"
        return save_todolist(db, tid, todo, bump_version=True)

    if rejected:
        prev_stage = max(0, cur_stage - 1)
        for it in items:
            st = int(it.get("stage") or 0)
            if st >= cur_stage and it["status"] != "skipped":
                it["status"] = "pending"
            elif st == prev_stage and it["status"] != "skipped":
                it["status"] = "pending"
        rework_title = _promote_stage_items(items, active_stage=prev_stage)
        target = next((it for it in items if it["status"] == "in_progress"), None)
        if target:
            target["note"] = "验收未通过，正在按意见返工"
        todo["summary"] = f"验收退回返工：{rework_title[:48]}" if rework_title else "验收未通过，正在返工"
        return save_todolist(db, tid, todo, bump_version=True)

    if is_last:
        for it in items:
            if it["status"] != "skipped":
                it["status"] = "done"
                if not it["agent"] and runner_label and int(it.get("stage") or 0) >= cur_stage:
                    it["agent"] = runner_label
        todo["summary"] = "全部环节已完成并交付"
        return save_todolist(db, tid, todo, bump_version=True)

    # Non-final stage succeeded -> mark stage items done and promote stage+1
    for it in items:
        if int(it.get("stage") or 0) <= cur_stage and it["status"] != "skipped":
            it["status"] = "done"
            if not it["agent"] and runner_label and int(it.get("stage") or 0) == cur_stage:
                it["agent"] = runner_label
    next_stage = cur_stage + 1
    next_title = _promote_stage_items(items, active_stage=next_stage)
    next_phase = phases[next_stage] if 0 <= next_stage < len(phases) else ""
    if next_title:
        todo["summary"] = f"已进入「{next_phase or '下一阶段'}」：{next_title[:44]}"
    elif next_phase:
        todo["summary"] = f"准备进入「{next_phase}」"
    return save_todolist(db, tid, todo, bump_version=True)


def _resolve_brain_caller(db, store_root: Path | str | None, chat_fn=None, *, agent_spec: str = ""):
    if chat_fn is not None:
        return {"provider": None, "label": "调度大脑", "chat_fn": chat_fn}
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return None
    from . import providers

    preferred_id: str | None = None
    if str(agent_spec or "").strip().lower().startswith("route:"):
        try:
            eff_pol = providers.resolve_effective_routing_policy(db, agent_spec=agent_spec)
            if eff_pol.get("kind") == "skill_dispatch":
                tm = str(eff_pol.get("thinking_model") or "").strip().lower()
                if tm.startswith("model:"):
                    pid, sub_m = providers.parse_model_agent_id(tm)
                    mp_m = str((eff_pol.get("thinking_model_params") or {}).get("model") or "").strip()
                    model_ov = mp_m or sub_m
                    preferred_id = f"{pid}:{model_ov}" if (pid and model_ov) else pid
        except Exception:
            preferred_id = None

    active_prov = providers.resolve_background_provider(db, store_root, preferred_id=preferred_id) if preferred_id else None
    if not active_prov:
        active_prov = providers.resolve_background_provider(db, store_root)
    if active_prov and active_prov.get("key_configured") and active_prov.get("manually_configured", True):
        label = str(active_prov.get("label") or active_prov.get("id") or "AI 大脑").strip()
        return {
            "provider": active_prov,
            "label": f"{label} 大脑" if "大脑" not in label else label,
            "chat_fn": lambda payload, timeout=10: providers.call_provider_chat(active_prov, payload, timeout=timeout),
        }
    return None


def _run_brain_plan(store, tid: str, round_no: int, *, chat_fn=None) -> None:
    try:
        if not Path(store.path).exists():
            return
        with store.tx() as db:
            t_row = db.execute("SELECT id, status, stage, line FROM tasks WHERE id=?", (tid,)).fetchone()
            c_row = db.execute("SELECT title, body, flow, criteria, agent FROM candidates WHERE id=?", (tid,)).fetchone()
            if (
                not t_row
                or not c_row
                or t_row["status"] == "done"
                or str(c_row["agent"] or "").strip().lower() == "local"
                or c_row["flow"] in ("archive", "quick")
            ):
                return
            todo = get_todolist(db, tid)
            if todo and (todo["source"] in ("brain", "plan") or int(todo.get("round") or 1) > round_no):
                return
            phases = task_phases(db, tid, c_row["flow"])
            brain = _resolve_brain_caller(db, store.root, chat_fn=chat_fn, agent_spec=str(c_row["agent"] or ""))
            if not brain:
                return
            stage_now = int(t_row["stage"] or 0)
            prompt_ctx = {
                "title": str(c_row["title"] or "")[:140],
                "body": str(c_row["body"] or "")[:1200],
                "criteria": str(c_row["criteria"] or "")[:400],
                "phases": phases,
                "current_stage": stage_now,
            }
        prompt = (
            "你是个人 AI 工作台的调度大脑，负责把用户任务拆解为清晰、可追踪的执行清单（Todolist）。\n"
            "请结合任务目标与 phases 阶段列表，生成 3–6 个精炼具体的中文待办步骤，每个步骤映射到对应的 stage 索引（0 到 len(phases)-1）。\n"
            "严格只输出一个 JSON 对象，不要 markdown 说明：\n"
            '{"summary":"一句话说明调度拆解思路（<=45字）","items":[{"title":"步骤标题（<=30字）","stage":0}]}\n'
            f"任务上下文：{json.dumps(prompt_ctx, ensure_ascii=False)}"
        )
        payload = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 650}
        if brain.get("provider") and brain["provider"].get("model"):
            payload["model"] = brain["provider"]["model"]
        resp = brain["chat_fn"](payload, timeout=10)
        choices = resp.get("choices") or []
        msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
        parsed = _extract_json_block(msg.get("content") if isinstance(msg, dict) else "")
        raw_items = parsed.get("items") if isinstance(parsed, dict) else None
        if not isinstance(raw_items, list) or not raw_items:
            return
        max_st = max(0, len(phases) - 1)
        clean_items = _normalize_items(raw_items, max_stage=max_st)
        if not clean_items:
            return

        with store.tx() as db:
            t_now = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid,)).fetchone()
            if not t_now or t_now["status"] == "done":
                return
            cur = get_todolist(db, tid)
            if cur and (cur["source"] in ("plan", "agent") or int(cur.get("round") or 1) > round_no):
                return
            cur_stage = int(t_now["stage"] or 0)
            cur_runner = _agent_label(
                next((it.get("agent") for it in (cur or {}).get("items", []) if it.get("status") == "in_progress" and it.get("agent")), "")
            )
            _promote_stage_items(clean_items, active_stage=cur_stage, runner_label=cur_runner)
            new_summary = " ".join(str(parsed.get("summary") or "").split()).strip()[:120]
            saved = save_todolist(
                db,
                tid,
                {
                    "round": round_no,
                    "mode": (cur or {}).get("mode") or ("routing" if _is_routing_spec(c_row["agent"]) else "shadow"),
                    "source": "brain",
                    "brain_label": brain["label"],
                    "summary": new_summary or (cur or {}).get("summary") or f"调度大脑已拆解 {len(clean_items)} 个环节",
                    "items": clean_items,
                },
                bump_version=True,
            )
            if saved:
                event(db, tid, "brain_plan", f"{brain['label']} 已拆解 {len(clean_items)} 项执行清单")
    except Exception:
        return
    finally:
        with _LOCK:
            _PLAN_INFLIGHT.discard((tid, round_no))


def plan_with_brain_async(store, job: dict, *, round_no: int = 1, chat_fn=None, sync: bool = False) -> bool:
    tid = str((job or {}).get("id") or "").strip()
    agent_str = str((job or {}).get("agent") or "").strip().lower()
    if (
        not tid
        or agent_str == "local"
        or str((job or {}).get("flow") or "").strip().lower() in ("archive", "quick")
    ):
        return False
    if chat_fn is None and (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return False
    key = (tid, max(1, int(round_no or 1)))
    with _LOCK:
        if key in _PLAN_INFLIGHT:
            return False
        _PLAN_INFLIGHT.add(key)
    if sync:
        _run_brain_plan(store, tid, key[1], chat_fn=chat_fn)
        return True
    threading.Thread(
        target=_run_brain_plan,
        args=(store, tid, key[1]),
        kwargs={"chat_fn": chat_fn},
        daemon=True,
    ).start()
    return True


def _strip_markdown_note(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if raw.startswith("|") and "|" in raw[1:]:
        return ""
    if re.match(r"^(?:#+\s*)?(?:\*{1,2})?(?:核心结论|当前可接入|待验证事项|依据与备注)(?:\*{1,2})?[：:]", raw):
        return ""
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)
    cleaned = re.sub(r"(?:==|\*\*|__|~~|`+)", "", cleaned)
    cleaned = re.sub(r"^\s*(?:#+\s*|[-*•]\s+|\d+\.\s+)", "", cleaned)
    cleaned = " ".join(cleaned.split()).strip()
    return cleaned[:90]


def _apply_note_fallback(store, tid: str, *, stage: int, latest_line: str, round_no: int) -> None:
    clean_line = _strip_markdown_note(latest_line)
    if not clean_line or not Path(store.path).exists():
        return
    with store.tx() as db:
        t_now = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid,)).fetchone()
        if not t_now or t_now["status"] in ("done", "paused"):
            return
        cur = get_todolist(db, tid)
        if not cur or cur.get("source") == "agent" or int(cur.get("round") or 1) > round_no:
            return
        target = next((it for it in cur["items"] if it["status"] == "in_progress" and int(it.get("stage") or 0) == int(stage or 0)), None) or next(
            (it for it in cur["items"] if int(it.get("stage") or 0) == int(stage or 0) and it["status"] != "done"), None
        )
        if not target or target.get("note") == clean_line:
            return
        target["note"] = clean_line
        save_todolist(db, tid, cur, bump_version=True)


def _run_brain_monitor(
    store,
    tid: str,
    *,
    stage: int,
    phase: str,
    runner: str,
    live_lines: list[str],
    stage_output: str,
    round_no: int,
    chat_fn=None,
) -> None:
    try:
        if not Path(store.path).exists():
            return
        with store.tx() as db:
            t_row = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid,)).fetchone()
            c_row = db.execute("SELECT agent, flow FROM candidates WHERE id=?", (tid,)).fetchone()
            if (
                not t_row
                or not c_row
                or t_row["status"] == "done"
                or str(c_row["agent"] or "").strip().lower() == "local"
                or c_row["flow"] in ("archive", "quick")
            ):
                return
            # Tier-1 zero-cost native signal sync before optional LLM brain monitor
            sync_from_stream_signals(db, tid, stage=int(stage or 0), runner=runner)
            cur = get_todolist(db, tid)
            if not cur or cur.get("source") == "agent" or int(cur.get("round") or 1) > round_no:
                return
            brain = _resolve_brain_caller(db, store.root, chat_fn=chat_fn, agent_spec=str(c_row["agent"] or ""))
            if not brain and cur.get("source") == "heuristic":
                default_lbl = "旁路追踪" if cur.get("mode") == "shadow" else "调度大脑"
                if cur.get("brain_label") != default_lbl:
                    cur["brain_label"] = default_lbl
                    save_todolist(db, tid, cur, bump_version=True)
            cur_stage = int(t_row["stage"] or 0)
            snapshot_todo = {
                "summary": cur.get("summary") or "",
                "items": [
                    {"id": it["id"], "title": it["title"], "status": it["status"], "stage": it["stage"], "note": it.get("note") or ""}
                    for it in cur["items"]
                ],
            }
        if not brain:
            if live_lines:
                _apply_note_fallback(store, tid, stage=stage, latest_line=live_lines[-1], round_no=round_no)
            return

        telemetry = "\n".join(str(x) for x in live_lines[-10:]) if live_lines else str(stage_output or "")[:1200]
        prompt = (
            "你是调度大脑，正在持续监控执行节点（Agent）的实时工作流并同步更新任务 Todolist。\n"
            "请根据当前 stage、执行节点与最新执行输出，判断同阶段各子步骤的状态（done/in_progress/pending），补充不超过 30 字的精炼 note（若无进展则保留原状），并给出一句当前总览 summary。\n"
            "严格只输出 JSON：\n"
            '{"summary":"当前总览（<=45字）","updates":[{"id":"步骤id","status":"done|in_progress|pending","note":"简短动态"}]}\n'
            f"当前阶段：stage={stage}（{phase}），执行者={_agent_label(runner) or runner}\n"
            f"当前清单：{json.dumps(snapshot_todo, ensure_ascii=False)}\n"
            f"最新输出片段：\n{telemetry}"
        )
        payload = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.1, "max_tokens": 450}
        if brain.get("provider") and brain["provider"].get("model"):
            payload["model"] = brain["provider"]["model"]
        resp = brain["chat_fn"](payload, timeout=8)
        choices = resp.get("choices") or []
        msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
        parsed = _extract_json_block(msg.get("content") if isinstance(msg, dict) else "")
        if not isinstance(parsed, dict):
            return

        updates_by_id = {
            str(u.get("id") or "").strip(): u
            for u in (parsed.get("updates") or [])
            if isinstance(u, dict) and u.get("id")
        }
        new_summary = " ".join(str(parsed.get("summary") or "").split()).strip()[:120]

        if not Path(store.path).exists():
            return
        with store.tx() as db:
            t_now = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid,)).fetchone()
            if not t_now or t_now["status"] == "done":
                return
            latest = get_todolist(db, tid)
            if not latest or latest.get("source") == "agent" or int(latest.get("round") or 1) > round_no:
                return
            live_stage = int(t_now["stage"] or 0)
            changed = False
            runner_lbl = _agent_label(runner)
            for it in latest["items"]:
                st = int(it.get("stage") or 0)
                if st < live_stage:
                    if it["status"] not in ("done", "skipped"):
                        it["status"] = "done"
                        changed = True
                    continue
                if st > live_stage:
                    continue
                upd = updates_by_id.get(it["id"])
                if not upd:
                    continue
                next_st = str(upd.get("status") or "").strip().lower()
                if next_st in ("pending", "in_progress", "done") and next_st != it["status"]:
                    it["status"] = next_st
                    if next_st in ("in_progress", "done") and runner_lbl and not it.get("agent"):
                        it["agent"] = runner_lbl
                    changed = True
                next_note = " ".join(str(upd.get("note") or "").split()).strip()[:110]
                if next_note and next_note != it.get("note"):
                    it["note"] = next_note
                    changed = True
            # Ensure at least one active item in live_stage if none are in_progress and any remain pending
            stage_items = [it for it in latest["items"] if int(it.get("stage") or 0) == live_stage]
            if stage_items and not any(it["status"] == "in_progress" for it in stage_items):
                nxt = next((it for it in stage_items if it["status"] == "pending"), None)
                if nxt:
                    nxt["status"] = "in_progress"
                    if runner_lbl and not nxt.get("agent"):
                        nxt["agent"] = runner_lbl
                    changed = True
            if new_summary and new_summary != latest.get("summary"):
                latest["summary"] = new_summary
                changed = True
            if changed:
                if latest["source"] == "heuristic":
                    latest["brain_label"] = brain["label"]
                save_todolist(db, tid, latest, bump_version=True)
    except Exception:
        return
    finally:
        with _LOCK:
            _MONITOR_INFLIGHT.discard(tid)


def monitor_progress_async(
    store,
    tid: str,
    *,
    stage: int,
    phase: str = "",
    runner: str = "",
    live_lines: list[str] | None = None,
    stage_output: str = "",
    round_no: int = 1,
    force: bool = False,
    chat_fn=None,
    sync: bool = False,
) -> bool:
    clean_id = str(tid or "").strip()
    if not clean_id:
        return False
    lines_list = [str(x).strip() for x in (live_lines or []) if str(x).strip()]
    out_str = str(stage_output or "").strip()
    if not lines_list and not out_str:
        return False
    sig = hashlib.sha1(f"{stage}:{runner}:{'|'.join(lines_list[-4:])}:{out_str[:240]}".encode("utf-8", "replace")).hexdigest()
    now_mono = time.monotonic()
    with _LOCK:
        if clean_id in _MONITOR_INFLIGHT:
            return False
        prev_ts, prev_sig = _MONITOR_STATE.get(clean_id, (0.0, ""))
        if not force and (sig == prev_sig or (now_mono - prev_ts) < MONITOR_THROTTLE_SEC):
            return False
        _MONITOR_STATE[clean_id] = (now_mono, sig)
        _MONITOR_INFLIGHT.add(clean_id)

    if sync:
        _run_brain_monitor(
            store,
            clean_id,
            stage=int(stage or 0),
            phase=phase,
            runner=runner,
            live_lines=lines_list,
            stage_output=out_str,
            round_no=max(1, int(round_no or 1)),
            chat_fn=chat_fn,
        )
        return True
    threading.Thread(
        target=_run_brain_monitor,
        args=(store, clean_id),
        kwargs={
            "stage": int(stage or 0),
            "phase": phase,
            "runner": runner,
            "live_lines": lines_list,
            "stage_output": out_str,
            "round_no": max(1, int(round_no or 1)),
            "chat_fn": chat_fn,
        },
        daemon=True,
    ).start()
    return True
