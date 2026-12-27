"""Veeco Secretary (Veeco Bot v4) — Multi-Task DAG Graph Engine & Live Stream Hub.

Projects unified task graphs from:
1. Persisted `bot_task_nodes` / `bot_task_edges` (secretary-decomposed parallel tasks)
2. `work_tracks` + `work_track_items`
3. `collab.task_links` (`depends_on` / `synthesizes`)
4. `my_workflow_runs` + `my_workflow_node_runs`

Provides:
- Causal lineage BFS (`ancestors ∪ {id} ∪ descendants`)
- Node-level controls (`pause` / `resume` / `retry` / `unblock` with downstream wakeup)
- Lightweight in-memory pub/sub for `GET /api/bot/matters/<mid>/graph-stream` (SSE)
- Live output snapshot fallback combining `stream_bus` + `steps` + `code_changes`
"""
from __future__ import annotations

import contextlib
import queue
import re
import threading
from collections import deque
from pathlib import Path
from typing import Any, Iterator

from . import secretary_store as ss
from .secretary_store import maybe_one as one
from .store import Problem, now, pack, rows, task_phases, task_stage_specs, uid

_RUNNER_LABELS = {
    "antigravity": "Antigravity",
    "codex": "Codex",
    "claude": "Claude",
    "deepseek": "DeepSeek",
    "grokbot": "Grok",
    "local": "Local",
    "auto": "Agent",
}


def _format_runner(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return "Agent"
    low = s.lower()
    if low in _RUNNER_LABELS:
        return _RUNNER_LABELS[low]
    if low.startswith("model:"):
        return s.split(":", 1)[1].strip()[:24].capitalize() or "Model"
    if low.startswith("cli:"):
        return s.split(":", 1)[1].strip()[:24].capitalize() or "CLI"
    return s[:32]


_HEX_NAME_RE = re.compile(r"^[0-9a-fA-F]{16,}([-_.][a-zA-Z0-9_-]+)?$")
_UUID_ARTIFACT_NAME_RE = re.compile(
    r"^(?:\d{10,16}[-_.])?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
    re.I,
)
_TS_HASH_NAME_RE = re.compile(r"^\d{10,16}(?:[-_.][0-9a-zA-Z]{2,}|$)", re.I)
_BINARY_MEDIA_EXT_RE = re.compile(r"\.(?:png|jpe?g|webp|gif|svg|ico|pdf|zip|tar|gz|mp4|mov|wav|mp3|webm)$", re.I)
_NOISE_PATH_PARTS = (
    ".runtime/",
    ".pnpm-store/",
    "node_modules/",
    ".venv/",
    "/dist/",
    ".git/",
    "__pycache__/",
    ".cache/",
    ".next/",
    ".agents/",
    ".claude/",
    ".codex/",
    ".gemini/",
    ".cursor/",
    ".playwright/",
    "-evidence/",
    "/evidence/",
    "screenshots/",
    "/artifacts/",
    "/uploads/",
    "/tmp/",
    "data/tk-sample-sync-evidence/",
)


def _is_noise_change_path(fp: str) -> bool:
    s = str(fp or "").strip()
    if not s:
        return True
    low = s.lower()
    bname = Path(s).name or s
    return bool(
        _HEX_NAME_RE.match(bname)
        or _UUID_ARTIFACT_NAME_RE.match(bname)
        or _TS_HASH_NAME_RE.match(bname)
        or any(p in low for p in _NOISE_PATH_PARTS)
    )


def _sanitize_node_display_slug(slug: str, title: str = "", stage_label: str = "", node_id: str = "") -> str:
    """Guarantee node labels never expose raw timestamp/UUID/hash artifact filenames."""
    raw = str(slug or "").strip()
    if raw and not (_HEX_NAME_RE.match(raw) or _UUID_ARTIFACT_NAME_RE.match(raw) or _TS_HASH_NAME_RE.match(raw)):
        return raw
    clean_stage = re.sub(r"^\d+\s*", "", str(stage_label or "").strip())
    t_str = str(title or "").strip()
    m_rnd = re.search(r"第\s*(\d+)\s*轮", t_str) or re.search(r"_r(\d+)$", str(node_id or ""))
    if clean_stage and m_rnd:
        return _clean_node_slug(f"{clean_stage} · 第 {m_rnd.group(1)} 轮", max_len=24)
    if clean_stage:
        return _clean_node_slug(clean_stage, max_len=24)
    if t_str:
        head = t_str.split(" · ")[0].strip()
        if head and not (_HEX_NAME_RE.match(head) or _UUID_ARTIFACT_NAME_RE.match(head) or _TS_HASH_NAME_RE.match(head)):
            return _clean_node_slug(head, max_len=24)
    return _clean_node_slug(raw or node_id or "任务节点", max_len=24)


def _effective_turn_diff_stats(tr_sum: Any, fcnt: int, adds: int, dels: int) -> tuple[int, int, int]:
    """Exclude cache/agent-metadata noise paths when summary_json provides per-file entries."""
    if not isinstance(tr_sum, list) or not tr_sum:
        return fcnt, adds, dels
    dict_entries = [e for e in tr_sum if isinstance(e, dict)]
    if not dict_entries:
        return fcnt, adds, dels
    clean_entries = [
        e for e in dict_entries
        if not _is_noise_change_path(str(e.get("path") or e.get("file") or e.get("name") or ""))
    ]
    if len(clean_entries) == len(dict_entries):
        return fcnt, adds, dels
    if not clean_entries:
        return 0, 0, 0
    return (
        len(clean_entries),
        sum(int(e.get("added") or 0) for e in clean_entries),
        sum(int(e.get("removed") or 0) for e in clean_entries),
    )


def _extract_clean_diff_lines(tr_sum: Any, limit: int = 6) -> list[dict[str, Any]]:
    """Format clean, non-noise file diff entries from task_turn_changes.summary_json as terminal lines."""
    if not isinstance(tr_sum, list) or not tr_sum:
        return []
    ranked: list[tuple[int, str, str, int, int]] = []
    for entry in tr_sum:
        if not isinstance(entry, dict):
            continue
        fp = str(entry.get("path") or entry.get("file") or entry.get("name") or "").strip()
        if not fp or _is_noise_change_path(fp) or _BINARY_MEDIA_EXT_RE.search(fp):
            continue
        adds = int(entry.get("added") or 0)
        dels = int(entry.get("removed") or 0)
        st = str(entry.get("status") or "M").strip().upper()[:2] or "M"
        ranked.append((-(adds + dels), st, fp, adds, dels))
    ranked.sort(key=lambda t: (t[0], t[2]))
    out: list[dict[str, Any]] = []
    for _, st, fp, adds, dels in ranked[:limit]:
        stat_str = f" (+{adds} -{dels})" if (adds or dels) else ""
        out.append({"kind": "stdout", "text": f"{st} {fp}{stat_str}"[:280]})
    return out


def _pick_turn_change_label(tr_sum: Any, fallback: str) -> str:
    """Pick a human-readable file/summary label from task_turn_changes.summary_json."""
    if isinstance(tr_sum, dict):
        lbl = str(tr_sum.get("headline") or tr_sum.get("summary") or "").strip()
        if lbl:
            return lbl
        return fallback
    if isinstance(tr_sum, list) and tr_sum:
        ranked: list[tuple[int, int, str]] = []
        for idx, entry in enumerate(tr_sum):
            if isinstance(entry, dict):
                fp = str(entry.get("path") or entry.get("file") or entry.get("name") or "").strip()
                if not fp or _is_noise_change_path(fp) or _BINARY_MEDIA_EXT_RE.search(fp):
                    continue
                low_fp = fp.lower()
                bname = Path(fp).name or fp
                churn = int(entry.get("added") or 0) + int(entry.get("removed") or 0)
                is_doc = 1 if low_fp.startswith("docs/") or low_fp.endswith(".md") else 0
                ranked.append((0 if is_doc == 0 else 1, -churn, bname))
            elif isinstance(entry, str) and entry.strip():
                if not _is_noise_change_path(entry.strip()) and not _BINARY_MEDIA_EXT_RE.search(entry.strip()):
                    bname = Path(entry.strip()).name or entry.strip()
                    ranked.append((1, idx, bname))
        if ranked:
            ranked.sort(key=lambda t: (t[0], t[1]))
            best = ranked[0][2]
            clean_cnt = len(ranked)
            return f"{best} 等{clean_cnt}处" if clean_cnt > 1 else best
    return fallback


_MD_LINK_CLEAN_RE = re.compile(r"\[([^\]]{1,80})\]\(([^)]+)\)")
_MD_TRAIL_BRACKET_RE = re.compile(r"\s*\[[^\]]{0,32}$")
_IMG_EXT_RE = re.compile(r"^[\w./-]+\.(?:png|jpe?g|webp|gif|svg)$", re.I)
_MD_BR_RE = re.compile(r"<br\s*/?>", re.I)
_MD_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?$")


def _is_md_noise_log_line(raw: str) -> bool:
    """Return True if a raw Markdown line is a table row/separator, code fence, or heading unsuitable for log preview."""
    s = str(raw or "").strip()
    if not s:
        return True
    if s.startswith("```") or s.startswith("~~~"):
        return True
    if _MD_TABLE_SEP_RE.match(s):
        return True
    if s.startswith("|") and s.count("|") >= 2:
        return True
    if re.match(r"^#{1,6}\s+", s):
        return True
    if re.match(r"^-{3,}$|^\*{3,}$|^_{3,}$", s):
        return True
    return False


def _strip_md_plain(
    text: str,
    *,
    preserve_code: bool = False,
    first_line_only: bool = False,
    max_len: int = 200,
) -> str:
    """Convert raw Markdown snippets into clean plain text suitable for DAG cards, tags, and logs."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip() and not _MD_TABLE_SEP_RE.match(ln.strip())]
    if not lines:
        return ""
    if first_line_only:
        s = lines[0]
    else:
        s = " ".join(lines)
    s = _MD_BR_RE.sub(" ", s)
    s = _MD_LINK_CLEAN_RE.sub(r"\1", s)
    s = _MD_TRAIL_BRACKET_RE.sub("", s)
    if s.startswith("|") and s.endswith("|"):
        cells = [c.strip() for c in s.strip("|").split("|") if c.strip()]
        s = " · ".join(cells)
    s = re.sub(r"^\s*(?:[#>*]+\s+|[-•]\s+|\d+[.、]\s+)+", "", s)
    s = re.sub(r"(\*\*|__)", "", s)
    if not preserve_code:
        s = s.replace("`", "")
    s = re.sub(r"\s+", " ", s).strip(" ·-—:：,，|")
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


_BLOCKER_CLAUSE_RE = re.compile(
    r"(待返工|阻塞|卡住|超时|失败|未通过|缺权限|缺线上|缺少|证书过期|过期|异常|报错|无权限|blocked|failed|timeout|error|expired|denied)",
    re.I,
)


def _extract_blocker_summary(text: str, max_len: int = 160) -> str:
    """Return a clean blocker summary, prioritizing the actual blocking clause when a passed lead-in precedes it."""
    plain = _strip_md_plain(text, first_line_only=True, max_len=max_len)
    if not plain or len(plain) <= 14:
        return plain
    clauses = [c.strip(" ·-—:：,，。；;") for c in re.split(r"[。；;！!\n]+", plain) if c.strip(" ·-—:：,，。；;")]
    if len(clauses) >= 2 and not _BLOCKER_CLAUSE_RE.search(clauses[0]):
        for clause in clauses[1:]:
            if _BLOCKER_CLAUSE_RE.search(clause):
                return clause[: max_len - 1].rstrip() + "…" if len(clause) > max_len else clause
    return plain


def _clean_node_slug(raw: str, fallback: str = "task", max_len: int = 24) -> str:
    s = " ".join(str(raw or "").split()).strip(" ·-—:：,，。?!？！")
    if not s:
        return fallback
    if len(s) > max_len:
        return s[: max_len - 1].rstrip() + "…"
    return s


def _clean_live_progress_label(status_line: str, tool_count: int = 0) -> str:
    """Compress raw stream_bus status_line into a crisp, noise-free DAG card footer label."""
    sl = " ".join(str(status_line or "").split()).strip()
    if not sl:
        return f"已执行 {tool_count} 步" if tool_count > 0 else "执行中"
    # Strip verbose "已完成：" / "正在执行：" prefixes when followed by raw shell commands
    body = re.sub(r"^(已完成|正在执行|运行中|执行中)[：:]\s*", "", sl)
    low = body.lower()
    if any(tok in low for tok in ("http://", "https://", "curl ", "wget ")):
        return "检查接口状态"
    if re.match(r"^(python3?|node|tsx|ts-node)\s+(-c|<<|-m\s+unittest|tests/)", low) or "pytest" in low or "playwright" in low:
        return "运行校验脚本" if ("unittest" not in low and "pytest" not in low and "playwright" not in low) else "运行回归测试"
    if re.match(r"^(bash\s+scripts/verify|npm\s+test|make\s+)", low):
        return "执行构建校验"
    if re.match(r"^(git\s+)", low):
        return "检查代码变更"
    if re.match(r"^(grep|rg|find|ls|cat|head|tail|sed|awk)\s+", low):
        return "检索代码上下文"
    if '"' in body or "'" in body or "&&" in body or "|" in body:
        return f"已执行 {tool_count} 步" if tool_count > 0 else "执行中"
    cleaned = re.sub(r"\bFile\s+[^\s]+/([^\s/]+)", r"\1", body)
    if _IMG_EXT_RE.match(cleaned):
        return "视觉截图自检"
    return _clean_node_slug(cleaned, fallback=(f"已执行 {tool_count} 步" if tool_count > 0 else "执行中"), max_len=20)


def _fmt_elapsed(started_at: int, finished_at: int = 0, cur_ts: int | None = None) -> str:
    st = int(started_at or 0)
    if st <= 0:
        return ""
    end = int(finished_at or 0) or int(cur_ts or now())
    diff = max(0, end - st)
    if diff < 60:
        return f"{diff}s"
    if diff < 3600:
        m, s = divmod(diff, 60)
        return f"{m}m{s:02d}s" if s else f"{m}m"
    h, rem = divmod(diff, 3600)
    m = rem // 60
    return f"{h}h{m:02d}m" if m else f"{h}h"


def _is_auto_projected_graph(existing_nodes: list[dict[str, Any]]) -> bool:
    if not existing_nodes:
        return True
    return all(
        str(n.get("id") or "").startswith(("auto_", "tnd_", "wfnd_", "trknd_"))
        for n in existing_nodes
    )

# ── Graph SSE Pub/Sub Registry ───────────────────────────────────────────────

_GRAPH_LOCK = threading.Lock()
_GRAPH_SUBS: dict[str, set[queue.Queue]] = {}


@contextlib.contextmanager
def subscribe_graph(matter_id: str) -> Iterator[queue.Queue]:
    mid = str(matter_id or "").strip()
    q: queue.Queue = queue.Queue(maxsize=64)
    with _GRAPH_LOCK:
        _GRAPH_SUBS.setdefault(mid, set()).add(q)
    try:
        yield q
    finally:
        with _GRAPH_LOCK:
            subs = _GRAPH_SUBS.get(mid)
            if subs:
                subs.discard(q)
                if not subs:
                    _GRAPH_SUBS.pop(mid, None)


def publish_graph_event(matter_id: str, event: dict[str, Any]) -> None:
    mid = str(matter_id or "").strip()
    if not mid:
        return
    with _GRAPH_LOCK:
        targets = list(_GRAPH_SUBS.get(mid) or ())
    for q in targets:
        try:
            q.put_nowait(event)
        except queue.Full:
            try:
                q.get_nowait()
                q.put_nowait(event)
            except Exception:
                pass


def notify_task_graph_change(db, task_id: str, *, reason: str = "") -> None:
    """Schedule a post-commit `node_update` SSE signal for subscribed matters linked to `task_id`."""
    tid = str(task_id or "").strip()
    if not tid:
        return
    with _GRAPH_LOCK:
        active_subs = set(_GRAPH_SUBS.keys())
    if not active_subs:
        return
    mids: set[str] = set()
    try:
        for r in db.execute(
            "SELECT DISTINCT matter_id FROM bot_task_nodes WHERE linked_task_id=?",
            (tid,),
        ).fetchall():
            mid = str(r[0] or "").strip()
            if mid in active_subs:
                mids.add(mid)
        for r in db.execute(
            "SELECT DISTINCT matter_id FROM bot_matter_links WHERE source_kind='task' AND source_id=?",
            (tid,),
        ).fetchall():
            mid = str(r[0] or "").strip()
            if mid in active_subs:
                mids.add(mid)
    except Exception:
        return
    if not mids:
        return
    stamp = now()
    clean_reason = str(reason or "")[:64]
    from .store import after_commit
    for mid in sorted(mids):
        payload = {"type": "node_update", "matter_id": mid, "task_id": tid, "reason": clean_reason, "ts": stamp}
        after_commit(lambda m=mid, p=payload: publish_graph_event(m, p))


# ── DAG Write / Projection ───────────────────────────────────────────────────

def _map_task_status_to_node(task_status: str, reason: str = "") -> str:
    st = str(task_status or "").strip().lower()
    if st == "done":
        return "done"
    if st == "blocked":
        return "blocked"
    if st in ("running", "publishing", "remote"):
        return "running"
    if st == "paused":
        return "paused"
    if st == "failed":
        return "failed"
    if st == "waiting" and reason in ("plan_confirm", "agent_question"):
        return "blocked"
    return "waiting"


def upsert_matter_graph(
    db,
    matter_id: str,
    *,
    line: str = "",
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]] | None = None,
    replace: bool = False,
) -> dict[str, Any]:
    """Create or update a multi-task DAG for a matter (supports 1 to 50+ nodes)."""
    mid = str(matter_id or "").strip()
    mat = ss.get_matter(db, mid)
    if not mat:
        raise Problem("未找到对应事项", 404)
    eff_line = line or mat["line"]
    stamp = now()
    if replace:
        db.execute("DELETE FROM bot_task_edges WHERE matter_id=?", (mid,))
        db.execute("DELETE FROM bot_task_nodes WHERE matter_id=?", (mid,))

    slug_to_id: dict[str, str] = {}
    first_node_id = ""
    for idx, nd in enumerate(nodes):
        nid = str(nd.get("id") or "").strip() or f"nd_{uid()[:10]}"
        if not first_node_id:
            first_node_id = nid
        slug = str(nd.get("slug") or nid).strip()[:64]
        slug_to_id[slug] = nid
        slug_to_id[nid] = nid
        st = str(nd.get("status") or "waiting").strip().lower()
        if st not in ss.VALID_NODE_STATUSES:
            st = "waiting"
        stage_idx = int(nd.get("stage_idx") if nd.get("stage_idx") is not None else 0)
        stage_label = str(nd.get("stage_label") or f"阶段 {stage_idx + 1}").strip()[:48]
        unblock = nd.get("unblock_actions") if isinstance(nd.get("unblock_actions"), list) else []
        db.execute(
            """INSERT OR REPLACE INTO bot_task_nodes(
                 id, matter_id, line, parent_node_id, stage_idx, stage_label, slug, title,
                 status, runner, progress_text, error_summary, unblock_actions_json,
                 linked_task_id, linked_thread_id, sort_order, started_at, finished_at, updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                nid,
                mid,
                eff_line,
                str(nd.get("parent_node_id") or ""),
                stage_idx,
                stage_label,
                slug,
                str(nd.get("title") or slug)[:120],
                st,
                str(nd.get("runner") or "")[:40],
                str(nd.get("progress_text") or "")[:120],
                str(nd.get("error_summary") or "")[:240],
                pack(unblock),
                str(nd.get("linked_task_id") or ""),
                str(nd.get("linked_thread_id") or ""),
                int(nd.get("sort_order") if nd.get("sort_order") is not None else idx),
                int(nd.get("started_at") or (stamp if st in ("running", "done", "blocked") else 0)),
                int(nd.get("finished_at") or (stamp if st == "done" else 0)),
                int(nd.get("updated_at") or stamp),
            ),
        )

    for edge in (edges or []):
        src = slug_to_id.get(str(edge.get("src") or edge.get("src_node_id") or ""), str(edge.get("src") or edge.get("src_node_id") or ""))
        dst = slug_to_id.get(str(edge.get("dst") or edge.get("dst_node_id") or ""), str(edge.get("dst") or edge.get("dst_node_id") or ""))
        ek = str(edge.get("edge_kind") or edge.get("kind") or "depends_on").strip().lower()
        if ek not in ss.VALID_EDGE_KINDS:
            ek = "depends_on"
        if src and dst and src != dst:
            db.execute(
                """INSERT OR IGNORE INTO bot_task_edges(id, matter_id, src_node_id, dst_node_id, edge_kind)
                   VALUES(?,?,?,?,?)""",
                (f"ed_{uid()[:10]}", mid, src, dst, ek),
            )

    if first_node_id and not mat.get("graph_root_id"):
        db.execute("UPDATE bot_matters SET graph_root_id=?, updated_at=? WHERE id=?", (first_node_id, stamp, mid))

    graph = get_graph(db, mid)
    publish_graph_event(mid, {"type": "graph_snapshot", "matter_id": mid, "stats": graph["stats"], "ts": stamp})
    return graph


_COLLAB_BADGE_MAP: dict[str, dict[str, str]] = {
    "co_design": {"mode": "co_design", "label": "协同", "full_label": "协同汇入设计"},
    "mid_exec": {"mode": "mid_exec", "label": "补改", "full_label": "研发中段补改"},
    "tail_followup": {"mode": "tail_followup", "label": "续跑", "full_label": "验收后续跑"},
    "parallel_branch": {"mode": "parallel_branch", "label": "并行", "full_label": "无冲突并行分支"},
    "sequence_wait": {"mode": "sequence_wait", "label": "接续", "full_label": "冲突串行接续"},
}


def _find_merged_item_for_node(db, linked_tid: str, node_id: str) -> dict[str, Any] | None:
    if not linked_tid or not str(node_id or "").startswith("auto_mrg_"):
        return None
    try:
        from . import task_queue
        suffix = str(node_id).rsplit("_", 1)[-1]
        for mi in task_queue.list_merged_items(db, linked_tid):
            if str(mi.get("id") or "").endswith(suffix):
                return mi
        for qi in task_queue.list_queue(db, linked_tid):
            if str(qi.get("id") or "").endswith(suffix):
                return {
                    "id": str(qi.get("id") or ""),
                    "title": str(qi.get("title") or qi.get("text") or "")[:64],
                    "body": str(qi.get("text") or ""),
                    "integration_mode": str(qi.get("integration_mode") or "tail_followup"),
                    "target_stage_idx": int(qi.get("target_stage_idx") or 0),
                    "status": "waiting",
                    "reason": str(qi.get("reason") or "排队等待主任务当前阶段完成后执行"),
                    "attachment_ids": list(qi.get("attachment_ids") or []),
                }
    except Exception:
        return None
    return None


def _derive_node_collab_badge(db, nd: dict[str, Any]) -> dict[str, str] | None:
    nid = str(nd.get("id") or "")
    linked_tid = str(nd.get("linked_task_id") or "")
    if nid.startswith("auto_mrg_") and linked_tid:
        mi = _find_merged_item_for_node(db, linked_tid, nid)
        imode = str((mi or {}).get("integration_mode") or "").lower()
        if imode in _COLLAB_BADGE_MAP:
            return dict(_COLLAB_BADGE_MAP[imode])
    if nid.startswith("tnd_") and linked_tid:
        try:
            from . import collab
            parent_info = collab.get_collab_parent(db, linked_tid)
            if parent_info:
                imode = str(parent_info.get("integration_mode") or "").lower()
                if imode in _COLLAB_BADGE_MAP:
                    return dict(_COLLAB_BADGE_MAP[imode])
        except Exception:
            pass
    prog = str(nd.get("progress_text") or "")
    if prog.startswith("协同汇入"):
        return dict(_COLLAB_BADGE_MAP["co_design"])
    if prog.startswith("中段插话"):
        return dict(_COLLAB_BADGE_MAP["mid_exec"])
    if prog.startswith("验收后续跑"):
        return dict(_COLLAB_BADGE_MAP["tail_followup"])
    if prog.startswith("并行分支"):
        return dict(_COLLAB_BADGE_MAP["parallel_branch"])
    if prog.startswith("冲突接续"):
        return dict(_COLLAB_BADGE_MAP["sequence_wait"])
    return None


def _task_done_progress_label(db, tid: str, trow: dict[str, Any] | None = None) -> str:
    """Return a semantic completion label (`已汇总` / `已回复` / `已整理` / `已完成` / `已交付`) for DAG nodes."""
    try:
        from . import bot_hub
        row = trow if isinstance(trow, dict) else {}
        flow = str(row.get("flow") or "")
        title = str(row.get("title") or "")
        body = str(row.get("body") or "")
        target = str(row.get("target") or "")
        changed_fc = int(row.get("changed_files_count") or 0)
        arts_cnt = int(row.get("artifacts_count") or 0)
        if tid and (not target or changed_fc == 0 or arts_cnt == 0):
            meta_r = one(
                db,
                """SELECT COALESCE(c.target, '') AS target,
                          COALESCE((SELECT MAX(tc.files_count) FROM task_turn_changes tc WHERE tc.task=c.id), 0) AS fc,
                          COALESCE((SELECT COUNT(*) FROM task_artifacts a WHERE a.task=c.id), 0) AS ac
                   FROM candidates c WHERE c.id=?""",
                (tid,),
            )
            if meta_r:
                target = target or str(meta_r.get("target") or "")
                changed_fc = max(changed_fc, int(meta_r.get("fc") or 0))
                arts_cnt = max(arts_cnt, int(meta_r.get("ac") or 0))
        sem_kind = bot_hub.classify_task_semantic_kind(
            flow,
            changed_files_count=changed_fc,
            artifacts_count=arts_cnt,
            has_target=bool(target.strip()),
            title=title,
            body=body,
        )
        return bot_hub.semantic_done_label(sem_kind)
    except Exception:
        return "已完成"


def _attach_integrated_subtasks(
    db,
    primary_tid: str,
    trow: dict[str, Any],
    phases: list[str],
    nodes_out: list[dict[str, Any]],
    edges_out: list[dict[str, Any]],
    stamp: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Attach stage-aware merged follow-ups (`co_design`/`mid_exec`/`tail_followup`) and collaborative child tasks
    (`parallel_branch`/`sequence_wait`) directly onto the host task's stage DAG without destroying its pipeline."""
    from . import collab, task_queue

    merged_items = task_queue.list_merged_items(db, primary_tid)
    queued_raw = task_queue.list_queue(db, primary_tid)
    recorded_qids = {str(m.get("queue_item_id") or "") for m in merged_items if m.get("queue_item_id")}
    legacy_q = [q for q in queued_raw if str(q.get("id") or "") not in recorded_qids]
    children = collab.list_collab_children(db, primary_tid)
    if not merged_items and not legacy_q and not children:
        return nodes_out, edges_out

    # Ensure even a 1-stage host task has its own primary anchor node before attaching sub-tasks
    if not nodes_out:
        t_status = str(trow.get("status") or "")
        t_reason = str(trow.get("reason") or "")
        st0 = _map_task_status_to_node(t_status, t_reason)
        if st0 == "waiting" and t_status == "queued":
            st0 = "running"
        p0_lbl = phases[0] if phases else "主任务"
        done_lbl0 = _task_done_progress_label(db, primary_tid, trow)
        nodes_out.append(
            {
                "id": f"auto_st_{primary_tid[:8]}_0",
                "stage_idx": 0,
                "stage_label": f"01 {p0_lbl}",
                "slug": _clean_node_slug(str(trow.get("title") or p0_lbl), max_len=24),
                "title": str(trow.get("title") or p0_lbl)[:100],
                "status": st0,
                "runner": _format_runner(str(trow.get("agent") or "")),
                "progress_text": done_lbl0 if st0 == "done" else ("执行中" if st0 == "running" else "等待中"),
                "error_summary": (_extract_blocker_summary(t_reason, max_len=160) or "执行受阻") if st0 == "blocked" else "",
                "linked_task_id": primary_tid,
                "sort_order": 0,
                "started_at": int(trow.get("created") or 0),
                "finished_at": int(trow.get("updated") or 0) if st0 == "done" else 0,
                "updated_at": int(trow.get("updated") or stamp),
            }
        )

    base_by_stage: dict[int, list[str]] = {}
    stage_labels: dict[int, str] = {}
    for nd in nodes_out:
        sidx = int(nd.get("stage_idx") or 0)
        base_by_stage.setdefault(sidx, []).append(str(nd["id"]))
        if sidx not in stage_labels and nd.get("stage_label"):
            stage_labels[sidx] = str(nd["stage_label"])
    max_base_stage = max(base_by_stage.keys()) if base_by_stage else 0
    tail_stage_idx = max_base_stage + 1
    t_agent_lbl = _format_runner(str(trow.get("agent") or ""))
    t_status_host = str(trow.get("status") or "")
    next_sort = len(nodes_out)

    all_merged: list[dict[str, Any]] = list(merged_items)
    for qi in legacy_q:
        all_merged.append(
            {
                "id": str(qi.get("id") or f"q_{next_sort}"),
                "title": str(qi.get("title") or qi.get("text") or "排队追加要求")[:64],
                "body": str(qi.get("text") or ""),
                "integration_mode": str(qi.get("integration_mode") or "tail_followup"),
                "target_stage_idx": int(qi.get("target_stage_idx") or tail_stage_idx),
                "status": "waiting",
                "reason": str(qi.get("reason") or "排队等待当前阶段完成后续跑"),
                "created_at": int(qi.get("created") or stamp),
                "activated_at": 0,
                "finished_at": 0,
            }
        )

    has_tail_node = False
    for mi in all_merged:
        imode = str(mi.get("integration_mode") or "tail_followup").lower()
        mi_id = str(mi.get("id") or f"m_{next_sort}")
        nid = f"auto_mrg_{primary_tid[:6]}_{mi_id[-8:]}"
        m_st = str(mi.get("status") or "waiting").lower()
        if t_status_host == "done" and m_st == "running":
            m_st = "done"
        if m_st not in ("waiting", "running", "done", "blocked", "paused"):
            m_st = "waiting"

        if imode in ("co_design", "mid_exec"):
            sidx = max(0, min(int(mi.get("target_stage_idx") or 0), max_base_stage))
            slabel = stage_labels.get(sidx) or (f"{sidx + 1:02d} {phases[sidx]}" if sidx < len(phases) else f"{sidx + 1:02d} 协同阶段")
            if imode == "co_design":
                prog = (
                    "协同汇入 · 已随阶段交付" if m_st == "done"
                    else ("协同汇入 · 已并入当前阶段" if m_st == "running" else "协同汇入 · 待进入设计研发")
                )
            else:
                prog = (
                    "中段插话 · 已合并交付" if m_st == "done"
                    else ("中段插话 · 研发增量补改中" if m_st == "running" else "中段插话 · 研发收尾前补改")
                )
        else:
            has_tail_node = True
            sidx = tail_stage_idx
            slabel = f"{tail_stage_idx + 1:02d} 后续续跑"
            prog = (
                "验收后续跑 · 已交付" if m_st == "done"
                else ("验收后续跑 · 续跑推进中" if m_st == "running" else "验收后续跑 · 等待本轮验收")
            )

        nodes_out.append(
            {
                "id": nid,
                "stage_idx": sidx,
                "stage_label": slabel,
                "slug": _clean_node_slug(str(mi.get("title") or "补充要求"), fallback="补充要求", max_len=24),
                "title": str(mi.get("title") or mi.get("body") or "补充协同要求")[:100],
                "status": m_st,
                "runner": t_agent_lbl,
                "progress_text": prog[:60],
                "error_summary": "",
                "linked_task_id": primary_tid,
                "sort_order": next_sort,
                "started_at": int(mi.get("activated_at") or mi.get("created_at") or 0) if m_st in ("running", "done") else 0,
                "finished_at": int(mi.get("finished_at") or 0) if m_st == "done" else 0,
                "updated_at": int(mi.get("finished_at") or mi.get("activated_at") or mi.get("created_at") or stamp),
            }
        )
        next_sort += 1

        if imode in ("co_design", "mid_exec"):
            if sidx > 0 and base_by_stage.get(sidx - 1):
                for sn in base_by_stage[sidx - 1]:
                    edges_out.append({"src_node_id": sn, "dst_node_id": nid, "edge_kind": "context_ref"})
            if base_by_stage.get(sidx + 1):
                for dn in base_by_stage[sidx + 1]:
                    edges_out.append({"src_node_id": nid, "dst_node_id": dn, "edge_kind": "depends_on"})
        else:
            for sn in base_by_stage.get(max_base_stage, []):
                edges_out.append({"src_node_id": sn, "dst_node_id": nid, "edge_kind": "depends_on"})

    for ch in children:
        ctid = str(ch.get("child_task_id") or "").strip()
        if not ctid or ctid == primary_tid:
            continue
        crow = one(
            db,
            """SELECT t.id, t.line, t.status, t.stage, t.reason, t.created, t.updated,
                      c.title, c.body, c.flow, c.agent
               FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?""",
            (ctid,),
        )
        if not crow:
            continue
        imode = str(ch.get("integration_mode") or "parallel_branch").lower()
        cst = _map_task_status_to_node(str(crow.get("status") or ""), str(crow.get("reason") or ""))
        c_runner = _format_runner(str(crow.get("agent") or ""))
        nid = f"tnd_{ctid[:10]}"
        if imode == "parallel_branch":
            sidx = max(0, min(int(ch.get("anchor_stage_idx") or 0), max_base_stage))
            slabel = stage_labels.get(sidx) or (f"{sidx + 1:02d} {phases[sidx]}" if sidx < len(phases) else f"{sidx + 1:02d} 并行阶段")
            prog = (
                "并行分支 · 已独立验收" if cst == "done"
                else (
                    _extract_blocker_summary(str(crow.get("reason") or ""), max_len=48) or "并行分支受阻"
                    if cst == "blocked"
                    else ("并行分支 · 独立推进中" if cst == "running" else "并行分支 · 排队启动")
                )
            )
            if sidx > 0 and base_by_stage.get(sidx - 1):
                for sn in base_by_stage[sidx - 1]:
                    edges_out.append({"src_node_id": sn, "dst_node_id": nid, "edge_kind": "context_ref"})
        else:
            sidx = tail_stage_idx
            slabel = f"{tail_stage_idx + 1:02d} 后续续跑" if has_tail_node else f"{tail_stage_idx + 1:02d} 冲突接续"
            prog = (
                "冲突接续 · 已交付" if cst == "done"
                else (
                    _extract_blocker_summary(str(crow.get("reason") or ""), max_len=48) or "接续任务受阻"
                    if cst == "blocked"
                    else ("冲突接续 · 已唤醒推进" if cst == "running" else "冲突接续 · 等待前置释放")
                )
            )
            for sn in base_by_stage.get(max_base_stage, []):
                edges_out.append({"src_node_id": sn, "dst_node_id": nid, "edge_kind": "depends_on"})

        nodes_out.append(
            {
                "id": nid,
                "stage_idx": sidx,
                "stage_label": slabel,
                "slug": _clean_node_slug(str(crow.get("title") or ctid), fallback=ctid[:10], max_len=24),
                "title": str(crow.get("title") or ctid)[:100],
                "status": cst,
                "runner": c_runner,
                "progress_text": prog[:60],
                "error_summary": (_extract_blocker_summary(str(crow.get("reason") or ""), max_len=160) or "执行受阻") if cst == "blocked" else "",
                "linked_task_id": ctid,
                "sort_order": next_sort,
                "started_at": int(crow.get("created") or 0) if cst in ("running", "done", "blocked") else 0,
                "finished_at": int(crow.get("updated") or 0) if cst == "done" else 0,
                "updated_at": int(crow.get("updated") or stamp),
            }
        )
        next_sort += 1

    return nodes_out, edges_out


def _build_task_auto_graph(
    db,
    matter: dict[str, Any],
    task_ids: list[str],
    track_ids: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build truthful multi-node DAG nodes & edges from real Veeco task data.

    Sources (in richness order, 100% grounded in real DB + stream_bus):
    1. `collab.task_links` multi-task cluster (topologically layered)
    2. `task_todolist:<tid>` items grouped by `task_phases`
    3. `task_plans.steps_json` enabled steps
    4. `work_track_items` attached to the task or matter
    5. Real multi-stage pipeline (`task_stage_specs` / `task_phases` / `FLOWS`) enriched with `steps` & `task_turn_changes`
    """
    from . import task_todolist

    mid = str(matter["id"])
    line = str(matter.get("line") or "")
    stamp = now()
    nodes_out: list[dict[str, Any]] = []
    edges_out: list[dict[str, Any]] = []

    def _load_task(tid: str) -> dict[str, Any] | None:
        return one(
            db,
            """SELECT t.id, t.line, t.status, t.stage, t.reason, t.created, t.updated,
                      c.title, c.body, c.flow, c.agent, c.reviewer
               FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?""",
            (tid,),
        )

    # Check collaborative task_links cluster ONLY for explicit multi-task matters or synthesis clusters;
    # for a single host task with multi-stage phases or collab children, preserve its stage pipeline
    # and attach merged/parallel/sequenced nodes onto the exact target stages instead!
    primary_tid = task_ids[0] if task_ids else ""
    trow = _load_task(primary_tid) if primary_tid else None
    clinks: list[dict[str, Any]] = []
    if task_ids:
        try:
            ph = ",".join("?" for _ in task_ids)
            clinks = rows(
                db,
                f"SELECT src_task, dst_task, kind FROM task_links WHERE src_task IN ({ph}) OR dst_task IN ({ph})",
                tuple(task_ids + task_ids),
            )
        except Exception:
            clinks = []

    use_flat_cluster = bool(
        clinks
        and (
            len(task_ids) >= 2
            or any(str(cl.get("kind") or "") == "synthesizes" for cl in clinks)
        )
    )
    if use_flat_cluster:
        all_tids: list[str] = []
        for tid in task_ids:
            if tid and tid not in all_tids:
                all_tids.append(tid)
        for cl in clinks:
            for col in ("src_task", "dst_task"):
                v = str(cl.get(col) or "")
                if v and v not in all_tids:
                    all_tids.append(v)
        loaded = {tid: _load_task(tid) for tid in all_tids}
        valid_tids = [tid for tid in all_tids if loaded.get(tid)]
        if len(valid_tids) >= 2:
            # Topological longest-path stage assignment (fallback to 0 / 1)
            in_deg: dict[str, int] = {tid: 0 for tid in valid_tids}
            adj: dict[str, list[str]] = {tid: [] for tid in valid_tids}
            for cl in clinks:
                s, d = str(cl.get("src_task") or ""), str(cl.get("dst_task") or "")
                if s in in_deg and d in in_deg and s != d and d not in adj[s]:
                    adj[s].append(d)
                    in_deg[d] += 1
            stage_of: dict[str, int] = {tid: 0 for tid in valid_tids}
            q = deque([tid for tid in valid_tids if in_deg[tid] == 0])
            visited: set[str] = set()
            while q:
                cur = q.popleft()
                visited.add(cur)
                for nxt in adj[cur]:
                    stage_of[nxt] = max(stage_of[nxt], stage_of[cur] + 1)
                    in_deg[nxt] -= 1
                    if in_deg[nxt] == 0:
                        q.append(nxt)
            for idx, tid in enumerate(valid_tids):
                if tid not in visited:
                    stage_of[tid] = 0 if idx == 0 else 1

            stage_titles = {0: "01 上游任务", 1: "02 协同推进", 2: "03 联调汇总", 3: "04 发布验收"}
            tid_to_nid: dict[str, str] = {}
            for idx, tid in enumerate(valid_tids):
                trow = loaded[tid]
                assert trow is not None
                nid = f"tnd_{tid[:10]}"
                tid_to_nid[tid] = nid
                st = _map_task_status_to_node(str(trow["status"] or ""), str(trow["reason"] or ""))
                sidx = min(3, stage_of.get(tid, 0))
                t_steps = rows(db, "SELECT stage FROM steps WHERE task=?", (tid,))
                phases = task_phases(db, tid, str(trow.get("flow") or "brief"))
                done_lbl = _task_done_progress_label(db, tid, trow)
                prog = (
                    done_lbl
                    if st == "done"
                    else (
                        str(trow.get("reason") or "执行受阻")[:60]
                        if st == "blocked"
                        else (
                            "已暂停"
                            if st == "paused"
                            else (f"{min(len(t_steps), len(phases))}/{len(phases)} 阶段" if len(phases) >= 2 else "执行中")
                        )
                    )
                )
                nodes_out.append(
                    {
                        "id": nid,
                        "stage_idx": sidx,
                        "stage_label": stage_titles.get(sidx, f"{sidx + 1:02d} 协同阶段"),
                        "slug": _clean_node_slug(str(trow["title"] or tid), fallback=tid[:10], max_len=24),
                        "title": str(trow["title"] or tid)[:100],
                        "status": st,
                        "runner": _format_runner(str(trow.get("agent") or "")),
                        "progress_text": prog,
                        "error_summary": str(trow.get("reason") or "")[:200] if st == "blocked" else "",
                        "linked_task_id": tid,
                        "sort_order": idx,
                        "started_at": int(trow.get("created") or 0),
                        "finished_at": int(trow.get("updated") or 0) if st == "done" else 0,
                        "updated_at": int(trow.get("updated") or stamp),
                    }
                )
            for cl in clinks:
                s_nid = tid_to_nid.get(str(cl.get("src_task") or ""))
                d_nid = tid_to_nid.get(str(cl.get("dst_task") or ""))
                if s_nid and d_nid and s_nid != d_nid:
                    edges_out.append({"src_node_id": s_nid, "dst_node_id": d_nid, "edge_kind": "depends_on"})
            return nodes_out, edges_out

    # Primary single-task decomposition (todolist / plan / work_track_items / multi-stage flow)
    if trow:
        tid = str(trow["id"])
        t_status = str(trow.get("status") or "")
        t_reason = str(trow.get("reason") or "")
        t_stage = int(trow.get("stage") or 0)
        t_flow = str(trow.get("flow") or "brief")
        t_agent = _format_runner(str(trow.get("agent") or ""))
        t_created = int(trow.get("created") or 0)
        t_updated = int(trow.get("updated") or stamp)
        t_done_lbl = _task_done_progress_label(db, tid, trow)
        phases = task_phases(db, tid, t_flow)
        specs = task_stage_specs(db, tid)
        step_rows = rows(db, "SELECT stage, output, agent, created FROM steps WHERE task=? ORDER BY created ASC", (tid,))
        steps_by_stage: dict[int, list[dict[str, Any]]] = {}
        for sr in step_rows:
            steps_by_stage.setdefault(int(sr.get("stage") or 0), []).append(sr)
        turn_rows = rows(
            db,
            "SELECT round, files_count, added, removed, summary_json, created FROM task_turn_changes WHERE task=? ORDER BY round ASC",
            (tid,),
        )

        # Collect linked work_track_items
        t_track_ids = list(track_ids)
        try:
            for wt in rows(db, "SELECT id FROM work_tracks WHERE entity_kind='task' AND entity_id=?", (tid,)):
                if wt["id"] not in t_track_ids:
                    t_track_ids.append(str(wt["id"]))
        except Exception:
            pass
        track_items: list[dict[str, Any]] = []
        if t_track_ids:
            try:
                ph = ",".join("?" for _ in t_track_ids)
                track_items = rows(
                    db,
                    f"SELECT * FROM work_track_items WHERE track_id IN ({ph}) ORDER BY sort_order ASC, created ASC LIMIT 24",
                    tuple(t_track_ids),
                )
            except Exception:
                track_items = []

        # Live stream snapshot (if currently running)
        live_snap: dict[str, Any] | None = None
        try:
            from . import stream_bus
            s = stream_bus.get_snapshot(tid)
            if isinstance(s, dict):
                live_snap = s
        except Exception:
            live_snap = None

        # 2a. Brain-planned task_todolist items (richest live breakdown!)
        # Shadow todolists (`mode == "shadow"`) provide inline progress milestones without hijacking DAG node topology.
        todo = task_todolist.get_todolist(db, tid)
        raw_todo_items = list(todo.get("items") or []) if isinstance(todo, dict) else []
        is_shadow_todo = bool(isinstance(todo, dict) and todo.get("mode") == "shadow")
        todo_items = [] if is_shadow_todo else raw_todo_items

        # 2b. task_plans enabled steps
        plan_steps: list[dict[str, Any]] = []
        if not todo_items:
            prow = one(db, "SELECT status, steps_json FROM task_plans WHERE task=?", (tid,))
            if prow and prow.get("steps_json") and str(prow.get("status") or "") != "cancelled":
                parsed_steps = ss.json_loads(prow.get("steps_json"), [])
                if isinstance(parsed_steps, list):
                    plan_steps = [s for s in parsed_steps if isinstance(s, dict) and s.get("enabled", True) and str(s.get("title") or "").strip()]

        def _stage_label(idx: int) -> str:
            if 0 <= idx < len(phases):
                return f"{idx + 1:02d} {phases[idx]}"
            return f"{idx + 1:02d} 阶段 {idx + 1}"

        def _stage_status(idx: int) -> str:
            if t_status == "done":
                return "done"
            if idx < t_stage:
                return "done"
            if idx == t_stage:
                mapped = _map_task_status_to_node(t_status, t_reason)
                if mapped == "waiting" and t_status == "queued":
                    return "running"
                return mapped
            return "waiting"

        if len(todo_items) >= 2:
            stage_node_ids: dict[int, list[str]] = {}
            max_sidx = max([len(phases) - 1] + [int(it.get("stage") or 0) for it in todo_items])
            for idx, it in enumerate(todo_items):
                sidx = max(0, min(max_sidx, int(it.get("stage") or 0)))
                nid = f"auto_td_{tid[:8]}_{idx}"
                st_raw = str(it.get("status") or "pending").lower()
                st = {"done": "done", "skipped": "done", "in_progress": "running", "failed": "blocked"}.get(st_raw, "waiting")
                if t_status == "done" and st != "blocked":
                    st = "done"
                elif t_status == "blocked" and st == "running":
                    st = "blocked"
                elif t_status == "paused" and st == "running":
                    st = "paused"
                runner_lbl = _format_runner(str(it.get("agent") or trow.get("agent") or ""))
                note = str(it.get("note") or "").strip()
                prog = note[:48] if note else (t_done_lbl if st == "done" else ("执行中" if st == "running" else ("已暂停" if st == "paused" else "等待上游")))
                nodes_out.append(
                    {
                        "id": nid,
                        "stage_idx": sidx,
                        "stage_label": _stage_label(sidx),
                        "slug": _clean_node_slug(str(it.get("title") or f"step-{idx + 1}"), max_len=24),
                        "title": str(it.get("title") or f"步骤 {idx + 1}")[:100],
                        "status": st,
                        "runner": runner_lbl,
                        "progress_text": prog,
                        "error_summary": (_extract_blocker_summary(note or t_reason, max_len=160) or "执行受阻") if st == "blocked" else "",
                        "linked_task_id": tid,
                        "sort_order": idx,
                        "started_at": t_created if st in ("done", "running", "blocked") else 0,
                        "finished_at": int(it.get("updated_at") or t_updated) if st == "done" else 0,
                        "updated_at": int(it.get("updated_at") or t_updated),
                    }
                )
                stage_node_ids.setdefault(sidx, []).append(nid)
            # Connect stage-to-stage causal edges
            ordered_stages = sorted(stage_node_ids.keys())
            for i in range(len(ordered_stages) - 1):
                srcs = stage_node_ids[ordered_stages[i]]
                dsts = stage_node_ids[ordered_stages[i + 1]]
                for sn in srcs:
                    for dn in dsts:
                        edges_out.append({"src_node_id": sn, "dst_node_id": dn, "edge_kind": "depends_on"})
            # If all todos landed in 1 stage, chain them sequentially across 2 columns so DAG reads left-to-right
            if len(ordered_stages) == 1 and len(nodes_out) >= 2:
                half = max(1, (len(nodes_out) + 1) // 2)
                for idx, nd in enumerate(nodes_out):
                    col = 0 if idx < half else 1
                    nd["stage_idx"] = col
                    nd["stage_label"] = _stage_label(col) if col < len(phases) else ("01 执行步骤" if col == 0 else "02 收口验证")
                for a in nodes_out[:half]:
                    for b in nodes_out[half:]:
                        edges_out.append({"src_node_id": a["id"], "dst_node_id": b["id"], "edge_kind": "depends_on"})
            return _attach_integrated_subtasks(db, tid, trow, phases, nodes_out, edges_out, stamp)

        if len(plan_steps) >= 2:
            stage_node_ids = {}
            num_cols = max(2, min(len(phases), len(plan_steps)))
            active_mapped = _map_task_status_to_node(t_status, t_reason)
            if active_mapped == "waiting" and t_status == "queued":
                active_mapped = "running"
            first_undone = True
            for idx, ps in enumerate(plan_steps[:12]):
                sidx = min(num_cols - 1, (idx * num_cols) // len(plan_steps))
                nid = f"auto_pl_{tid[:8]}_{idx}"
                is_done = bool(ps.get("done")) or t_status == "done"
                if is_done:
                    st = "done"
                elif first_undone:
                    st = active_mapped if active_mapped != "done" else "running"
                    first_undone = False
                else:
                    st = "waiting"
                nodes_out.append(
                    {
                        "id": nid,
                        "stage_idx": sidx,
                        "stage_label": _stage_label(sidx),
                        "slug": _clean_node_slug(str(ps.get("title") or f"plan-{idx + 1}"), max_len=24),
                        "title": str(ps.get("title") or f"计划步骤 {idx + 1}")[:100],
                        "status": st,
                        "runner": t_agent,
                        "progress_text": str(ps.get("detail") or (t_done_lbl if st == "done" else ("执行中" if st == "running" else ("已暂停" if st == "paused" else "等待上游"))))[:48],
                        "error_summary": (_strip_md_plain(t_reason, first_line_only=True, max_len=160) or "执行受阻") if st == "blocked" else "",
                        "linked_task_id": tid,
                        "sort_order": idx,
                        "started_at": t_created if st in ("done", "running", "blocked") else 0,
                        "finished_at": t_updated if st == "done" else 0,
                        "updated_at": t_updated,
                    }
                )
                stage_node_ids.setdefault(sidx, []).append(nid)
            ordered_stages = sorted(stage_node_ids.keys())
            for i in range(len(ordered_stages) - 1):
                for sn in stage_node_ids[ordered_stages[i]]:
                    for dn in stage_node_ids[ordered_stages[i + 1]]:
                        edges_out.append({"src_node_id": sn, "dst_node_id": dn, "edge_kind": "depends_on"})
            return _attach_integrated_subtasks(db, tid, trow, phases, nodes_out, edges_out, stamp)

        if len(track_items) >= 2:
            stage_node_ids = {}
            for idx, ti in enumerate(track_items[:12]):
                ti_st = str(ti.get("status") or "todo").lower()
                if ti_st == "done":
                    st, sidx, slbl = "done", 0, "01 已完成子项"
                elif ti_st in ("doing", "in_progress", "active"):
                    st, sidx, slbl = ("paused" if t_status == "paused" else "running"), 1, "02 推进中"
                elif ti_st == "blocked":
                    st, sidx, slbl = "blocked", 1, "02 推进中"
                else:
                    st, sidx, slbl = "waiting", 2, "03 待推进"
                nid = f"trknd_{str(ti['id'])[:10]}"
                nodes_out.append(
                    {
                        "id": nid,
                        "stage_idx": sidx,
                        "stage_label": slbl,
                        "slug": _clean_node_slug(str(ti.get("title") or f"item-{idx + 1}"), max_len=24),
                        "title": str(ti.get("title") or f"子项 {idx + 1}")[:100],
                        "status": st,
                        "runner": t_agent,
                        "progress_text": str(ti.get("note") or (t_done_lbl if st == "done" else ("执行中" if st == "running" else ("已暂停" if st == "paused" else "等待推进"))))[:48],
                        "error_summary": str(ti.get("note") or "子项受阻")[:200] if st == "blocked" else "",
                        "linked_task_id": tid,
                        "sort_order": idx,
                        "started_at": int(ti.get("created") or t_created),
                        "finished_at": int(ti.get("done_at") or 0) if st == "done" else 0,
                        "updated_at": int(ti.get("updated") or t_updated),
                    }
                )
                stage_node_ids.setdefault(sidx, []).append(nid)
            ordered_stages = sorted(stage_node_ids.keys())
            for i in range(len(ordered_stages) - 1):
                for sn in stage_node_ids[ordered_stages[i]]:
                    for dn in stage_node_ids[ordered_stages[i + 1]]:
                        edges_out.append({"src_node_id": sn, "dst_node_id": dn, "edge_kind": "depends_on"})
            return _attach_integrated_subtasks(db, tid, trow, phases, nodes_out, edges_out, stamp)

        # 2c. Multi-stage flow pipeline (`build` 4 stages / `research` 3 stages / `brief` 2 stages)
        #     enriched with real `steps` & `task_turn_changes` rounds!
        if len(phases) >= 2:
            stage_node_ids = {}
            prev_stage_end = 0
            latest_clean_diff: tuple[int, int, int] = (0, 0, 0)
            if turn_rows:
                last_tr = turn_rows[-1]
                last_sum = ss.json_loads(last_tr.get("summary_json"), {})
                latest_clean_diff = _effective_turn_diff_stats(
                    last_sum,
                    int(last_tr.get("files_count") or 0),
                    int(last_tr.get("added") or 0),
                    int(last_tr.get("removed") or 0),
                )
            for sidx, pname in enumerate(phases):
                spec = specs[sidx] if sidx < len(specs) else {}
                spec_agent = str(spec.get("agent") or "")
                runner_lbl = _format_runner(spec_agent if (spec_agent and spec_agent != "auto") else str(trow.get("agent") or ""))
                st = _stage_status(sidx)
                s_rows = steps_by_stage.get(sidx, [])
                s_created = int(s_rows[0]["created"]) if s_rows else (t_created if sidx == 0 else 0)
                if st in ("running", "blocked"):
                    live_ts = int((live_snap or {}).get("started_at") or (live_snap or {}).get("updated_at") or 0)
                    if live_snap and not live_snap.get("done") and live_ts:
                        s_created = live_ts
                    else:
                        s_created = max(s_created, prev_stage_end) or t_updated or t_created
                        if s_created and (stamp - s_created) > 6 * 3600 and t_updated > s_created:
                            s_created = t_updated
                s_finished = int(s_rows[-1]["created"]) if (s_rows and st == "done") else (t_updated if st == "done" else 0)
                if s_finished:
                    prev_stage_end = s_finished

                if st == "done":
                    prog = t_done_lbl
                elif st == "blocked":
                    prog = _extract_blocker_summary(t_reason, max_len=48) or "等待处理"
                elif st == "paused":
                    prog = "已暂停"
                elif st == "running":
                    if live_snap and not live_snap.get("done"):
                        t_cnt = len(live_snap.get("tools") or [])
                        sl = str(live_snap.get("status_line") or "").strip()
                        prog = _clean_live_progress_label(sl, tool_count=t_cnt)
                    elif latest_clean_diff[0] > 0:
                        fcnt, adds, dels = latest_clean_diff
                        prog = f"{fcnt} 文件 +{adds} -{dels}"
                    else:
                        prog = "执行中"
                else:
                    prog = f"等待{phases[sidx - 1]}完成" if sidx > 0 else "排队等待"

                nid = f"auto_st_{tid[:8]}_{sidx}"
                duty = str(spec.get("duty") or "").strip()
                nodes_out.append(
                    {
                        "id": nid,
                        "stage_idx": sidx,
                        "stage_label": _stage_label(sidx),
                        "slug": _clean_node_slug(pname, max_len=24),
                        "title": f"{pname}" + (f" · {duty[:40]}" if duty else ""),
                        "status": st,
                        "runner": runner_lbl,
                        "progress_text": prog[:60],
                        "error_summary": (_extract_blocker_summary(t_reason, max_len=160) or "执行受阻") if st == "blocked" else "",
                        "linked_task_id": tid,
                        "sort_order": sidx,
                        "started_at": s_created or (t_created if st in ("running", "blocked", "done") else 0),
                        "finished_at": s_finished,
                        "updated_at": s_finished or t_updated,
                    }
                )
                stage_node_ids.setdefault(sidx, []).append(nid)

            ordered_stages = sorted(stage_node_ids.keys())
            for i in range(len(ordered_stages) - 1):
                src_sidx = ordered_stages[i]
                dst_sidx = ordered_stages[i + 1]
                for sn in stage_node_ids[src_sidx]:
                    for dn in stage_node_ids[dst_sidx]:
                        edges_out.append({"src_node_id": sn, "dst_node_id": dn, "edge_kind": "depends_on"})
            return _attach_integrated_subtasks(db, tid, trow, phases, nodes_out, edges_out, stamp)

        # 2d. Even a 1-stage task upgrades to a multi-node DAG when it receives merged/parallel/sequenced sub-tasks
        nodes_out, edges_out = _attach_integrated_subtasks(db, tid, trow, phases, nodes_out, edges_out, stamp)
        if len(nodes_out) >= 2:
            return nodes_out, edges_out

    # 3. Standalone work_track with >= 2 work_track_items
    if track_ids:
        try:
            ph = ",".join("?" for _ in track_ids)
            track_items = rows(
                db,
                f"SELECT * FROM work_track_items WHERE track_id IN ({ph}) ORDER BY sort_order ASC, created ASC LIMIT 24",
                tuple(track_ids),
            )
        except Exception:
            track_items = []
        if len(track_items) >= 2:
            stage_node_ids = {}
            for idx, ti in enumerate(track_items[:12]):
                ti_st = str(ti.get("status") or "todo").lower()
                if ti_st == "done":
                    st, sidx, slbl = "done", 0, "01 已完成"
                elif ti_st in ("doing", "in_progress", "active"):
                    st, sidx, slbl = "running", 1, "02 推进中"
                elif ti_st == "blocked":
                    st, sidx, slbl = "blocked", 1, "02 推进中"
                else:
                    st, sidx, slbl = "waiting", 2, "03 待推进"
                nid = f"trknd_{str(ti['id'])[:10]}"
                nodes_out.append(
                    {
                        "id": nid,
                        "stage_idx": sidx,
                        "stage_label": slbl,
                        "slug": _clean_node_slug(str(ti.get("title") or f"item-{idx + 1}"), max_len=24),
                        "title": str(ti.get("title") or f"子项 {idx + 1}")[:100],
                        "status": st,
                        "runner": "Track",
                        "progress_text": str(ti.get("note") or ("已完成" if st == "done" else ("推进中" if st == "running" else "待推进")))[:48],
                        "error_summary": str(ti.get("note") or "子项受阻")[:200] if st == "blocked" else "",
                        "linked_task_id": "",
                        "sort_order": idx,
                        "started_at": int(ti.get("created") or 0),
                        "finished_at": int(ti.get("done_at") or 0) if st == "done" else 0,
                        "updated_at": int(ti.get("updated") or stamp),
                    }
                )
                stage_node_ids.setdefault(sidx, []).append(nid)
            ordered_stages = sorted(stage_node_ids.keys())
            for i in range(len(ordered_stages) - 1):
                for sn in stage_node_ids[ordered_stages[i]]:
                    for dn in stage_node_ids[ordered_stages[i + 1]]:
                        edges_out.append({"src_node_id": sn, "dst_node_id": dn, "edge_kind": "depends_on"})
            return nodes_out, edges_out

    return nodes_out, edges_out


def graph_needs_external_sync(db, matter: dict[str, Any]) -> bool:
    """Fast read-only check: return True only when bot_task_nodes may drift from linked external entities."""
    mid = str(matter.get("id") or "").strip()
    if not mid:
        return False
    links = ss.list_matter_links(db, mid, exclude_kinds=("feishu_item",))
    if not links:
        return False
    existing_nodes = rows(db, "SELECT id, status, linked_task_id FROM bot_task_nodes WHERE matter_id=?", (mid,))
    if any(lk.get("source_kind") in ("workflow_run", "work_track") for lk in links):
        # Workflow runs / work tracks can mutate asynchronously; sync unless all existing nodes are terminal and no active run exists.
        if not existing_nodes:
            return True
        if any(str(n.get("status") or "") not in ("done", "cancelled") for n in existing_nodes):
            return True
    task_ids = [str(lk["source_id"]) for lk in links if lk.get("source_kind") == "task" and lk.get("source_id")]
    if not task_ids:
        return False
    by_task = {str(n["linked_task_id"]): n for n in existing_nodes if n.get("linked_task_id")}
    # Any non-terminal node in graph requires syncing.
    if any(str(n.get("status") or "") not in ("done", "cancelled") for n in existing_nodes):
        return True
    placeholders = ",".join("?" for _ in task_ids)
    trows = rows(
        db,
        f"SELECT id, status, reason FROM tasks WHERE id IN ({placeholders})",
        tuple(task_ids),
    )
    if not existing_nodes:
        if any(str(tr.get("status") or "") not in ("done", "cancelled") for tr in trows):
            return True
        auto_nodes, _ = _build_task_auto_graph(db, matter, task_ids, [])
        return len(auto_nodes) >= 2
    for tr in trows:
        tid = str(tr["id"])
        st = str(tr.get("status") or "")
        if st not in ("done", "cancelled"):
            return True
        nd = by_task.get(tid)
        if nd and _map_task_status_to_node(st, str(tr.get("reason") or "")) != str(nd.get("status") or ""):
            return True
    return False


def _project_external_sources_into_graph(db, matter: dict[str, Any]) -> None:
    """Auto-project linked tasks, work_tracks, collab links, and workflow runs into bot_task_nodes."""
    mid = matter["id"]
    links = ss.list_matter_links(db, mid, exclude_kinds=("feishu_item",))
    if not links:
        return
    existing_nodes = rows(db, "SELECT * FROM bot_task_nodes WHERE matter_id=?", (mid,))
    by_task = {str(n["linked_task_id"]): n for n in existing_nodes if n.get("linked_task_id")}
    stamp = now()

    # 1. If manually authored DAG exists (non-auto node IDs), preserve topology & sync linked task statuses only
    if existing_nodes and not _is_auto_projected_graph(existing_nodes):
        for tid, nd in by_task.items():
            trow = one(
                db,
                "SELECT t.status, t.reason, t.updated, c.agent FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?",
                (tid,),
            )
            if not trow:
                continue
            mapped = _map_task_status_to_node(str(trow["status"] or ""), str(trow["reason"] or ""))
            err = (str(trow["reason"] or "") if mapped in ("blocked", "failed") else "")[:240]
            if mapped != nd["status"] or err != str(nd["error_summary"] or ""):
                db.execute(
                    "UPDATE bot_task_nodes SET status=?, error_summary=?, updated_at=? WHERE id=?",
                    (mapped, err, int(trow["updated"] or stamp), nd["id"]),
                )
        return

    # Preserve manual pause overrides only for nodes without a linked task
    # (nodes backed by a real task derive paused/running directly from tasks.status
    # so resuming via the embedded composer never gets stuck in 'paused').
    paused_ids = {
        str(n["id"])
        for n in existing_nodes
        if str(n.get("status") or "") == "paused" and not str(n.get("linked_task_id") or "").strip()
    }

    # 2. Linked workflow_run -> project my_workflow_node_runs
    wf_links = [lk for lk in links if lk["source_kind"] == "workflow_run"]
    if wf_links:
        wf_nodes: list[dict[str, Any]] = []
        wf_edges: list[dict[str, Any]] = []
        for lk in wf_links:
            run_id = lk["source_id"]
            try:
                nruns = rows(
                    db,
                    "SELECT * FROM my_workflow_node_runs WHERE run_id=? ORDER BY step_index ASC, rowid ASC",
                    (run_id,),
                )
            except Exception:
                nruns = []
            prev_nid = ""
            for idx, nr in enumerate(nruns):
                nid = f"wfnd_{run_id[:6]}_{idx}"
                st_raw = str(nr.get("status") or "pending").lower()
                st = {"done": "done", "completed": "done", "running": "running", "waiting_gate": "blocked", "failed": "blocked"}.get(st_raw, "waiting")
                if nid in paused_ids and st == "running":
                    st = "paused"
                wf_nodes.append(
                    {
                        "id": nid,
                        "parent_node_id": prev_nid,
                        "stage_idx": idx,
                        "stage_label": f"{idx + 1:02d} 步骤 {idx + 1}",
                        "slug": _clean_node_slug(str(nr.get("node_id") or f"step-{idx + 1}"), max_len=24),
                        "title": str(nr.get("title") or nr.get("node_id") or f"步骤 {idx + 1}")[:100],
                        "status": st,
                        "runner": _format_runner(str(nr.get("agent") or "Workflow")),
                        "progress_text": str(nr.get("summary") or "")[:80],
                        "error_summary": str(nr.get("error") or "")[:200],
                        "linked_task_id": str(nr.get("task_id") or ""),
                        "sort_order": idx,
                        "started_at": int(nr.get("started_at") or 0),
                        "finished_at": int(nr.get("finished_at") or 0),
                        "updated_at": stamp,
                    }
                )
                if prev_nid:
                    wf_edges.append({"src_node_id": prev_nid, "dst_node_id": nid, "edge_kind": "depends_on"})
                prev_nid = nid
        if len(wf_nodes) >= 2:
            _write_auto_graph(db, matter, wf_nodes, wf_edges, stamp)
            return

    # 3. Real task / collab links / todolist / plan / multi-stage flow / work_track_items
    task_ids = [lk["source_id"] for lk in links if lk["source_kind"] == "task"]
    track_ids = [lk["source_id"] for lk in links if lk["source_kind"] == "work_track"]
    if not task_ids and not track_ids:
        return
    auto_nodes, auto_edges = _build_task_auto_graph(db, matter, task_ids, track_ids)
    if len(auto_nodes) >= 2:
        for nd in auto_nodes:
            if nd["id"] in paused_ids and nd["status"] == "running":
                nd["status"] = "paused"
        _write_auto_graph(db, matter, auto_nodes, auto_edges, stamp)


def _write_auto_graph(
    db,
    matter: dict[str, Any],
    nodes_out: list[dict[str, Any]],
    edges_out: list[dict[str, Any]],
    stamp: int,
) -> None:
    mid = str(matter["id"])
    line = str(matter.get("line") or "")
    db.execute("DELETE FROM bot_task_edges WHERE matter_id=?", (mid,))
    db.execute("DELETE FROM bot_task_nodes WHERE matter_id=?", (mid,))
    for idx, nd in enumerate(nodes_out):
        db.execute(
            """INSERT OR REPLACE INTO bot_task_nodes(
                 id, matter_id, line, parent_node_id, stage_idx, stage_label, slug, title,
                 status, runner, progress_text, error_summary, unblock_actions_json,
                 linked_task_id, linked_thread_id, sort_order, started_at, finished_at, updated_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                str(nd["id"]),
                mid,
                line,
                str(nd.get("parent_node_id") or ""),
                int(nd.get("stage_idx") or 0),
                str(nd.get("stage_label") or f"阶段 {idx + 1}")[:48],
                str(nd.get("slug") or nd["id"])[:64],
                str(nd.get("title") or nd.get("slug") or "")[:120],
                str(nd.get("status") or "waiting"),
                str(nd.get("runner") or "Agent")[:40],
                str(nd.get("progress_text") or "")[:120],
                str(nd.get("error_summary") or "")[:240],
                "[]",
                str(nd.get("linked_task_id") or ""),
                str(nd.get("linked_thread_id") or ""),
                int(nd.get("sort_order") if nd.get("sort_order") is not None else idx),
                int(nd.get("started_at") or 0),
                int(nd.get("finished_at") or 0),
                int(nd.get("updated_at") or stamp),
            ),
        )
    for ed in edges_out:
        s = str(ed.get("src_node_id") or "")
        d = str(ed.get("dst_node_id") or "")
        if s and d and s != d:
            db.execute(
                "INSERT OR IGNORE INTO bot_task_edges(id, matter_id, src_node_id, dst_node_id, edge_kind) VALUES(?,?,?,?,?)",
                (f"ed_{uid()[:10]}", mid, s, d, str(ed.get("edge_kind") or "depends_on")),
            )


def ensure_auto_projected_graphs(db, matters: list[dict[str, Any]]) -> None:
    """Batch auto-project real DAGs for active tracking & verify matters so sidebar trees & node statuses stay current."""
    for m in matters:
        if not m:
            continue
        bucket = str(m.get("bucket") or "")
        sub_bucket = str(m.get("sub_bucket") or "")
        is_tracking = bucket == "tracking"
        is_verify = bucket == "todo" and sub_bucket in ("verify", "recent_done")
        if not is_tracking and not is_verify:
            continue
        try:
            _project_external_sources_into_graph(db, m)
            if not is_tracking:
                continue
            cnt = one(
                db,
                """SELECT COUNT(*) AS tot,
                          SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS dn,
                          SUM(CASE WHEN status IN ('blocked','failed') THEN 1 ELSE 0 END) AS blk
                   FROM bot_task_nodes WHERE matter_id=?""",
                (m["id"],),
            )
            if cnt and int(cnt["tot"] or 0) >= 2:
                tot = int(cnt["tot"] or 0)
                dn = int(cnt["dn"] or 0)
                blk = int(cnt["blk"] or 0)
                next_meta = f"{dn}/{tot}"
                next_sub = "blocked" if blk > 0 else (sub_bucket if sub_bucket == "waiting_ext" else "running")
                if m.get("one_line_meta") != next_meta or m.get("sub_bucket") != next_sub:
                    db.execute(
                        "UPDATE bot_matters SET one_line_meta=?, sub_bucket=? WHERE id=? AND bucket='tracking'",
                        (next_meta, next_sub, m["id"]),
                    )
        except Exception:
            continue


def compute_lineage(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    focus_node_id: str,
) -> dict[str, Any]:
    """Compute BFS causal lineage (ancestors ∪ {focus} ∪ descendants)."""
    fid = str(focus_node_id or "").strip()
    valid_ids = {str(n["id"]) for n in nodes}
    if not fid or fid not in valid_ids:
        return {"focus_node_id": "", "ancestors": [], "descendants": [], "lineage_ids": [], "lineage_edges": []}

    parents: dict[str, list[str]] = {}
    children: dict[str, list[str]] = {}
    for e in edges:
        s = str(e["src_node_id"])
        d = str(e["dst_node_id"])
        children.setdefault(s, []).append(d)
        parents.setdefault(d, []).append(s)

    anc: set[str] = set()
    q = deque([fid])
    while q:
        cur = q.popleft()
        for p in parents.get(cur, ()):
            if p not in anc and p in valid_ids:
                anc.add(p)
                q.append(p)

    desc: set[str] = set()
    q = deque([fid])
    while q:
        cur = q.popleft()
        for c in children.get(cur, ()):
            if c not in desc and c in valid_ids:
                desc.add(c)
                q.append(c)

    lineage = anc | {fid} | desc
    lineage_edges = [
        f"{e['src_node_id']}->{e['dst_node_id']}"
        for e in edges
        if e["src_node_id"] in lineage and e["dst_node_id"] in lineage
    ]
    return {
        "focus_node_id": fid,
        "ancestors": sorted(anc),
        "descendants": sorted(desc),
        "lineage_ids": sorted(lineage),
        "lineage_edges": lineage_edges,
    }


def get_graph(db, matter_id: str, *, sync_external: bool = False, focus_node_id: str = "") -> dict[str, Any]:
    mid = str(matter_id or "").strip()
    mat = ss.get_matter(db, mid)
    if not mat:
        raise Problem("未找到对应事项", 404)
    if sync_external:
        _project_external_sources_into_graph(db, mat)

    raw_nodes = rows(
        db,
        "SELECT * FROM bot_task_nodes WHERE matter_id=? ORDER BY stage_idx ASC, sort_order ASC, id ASC",
        (mid,),
    )
    cur_ts = now()
    nodes: list[dict[str, Any]] = []
    for r in raw_nodes:
        h = ss.hydrate_node(r)
        if not h:
            continue
        clean_slug = _sanitize_node_display_slug(
            str(h.get("slug") or ""),
            str(h.get("title") or ""),
            str(h.get("stage_label") or ""),
            str(h.get("id") or ""),
        )
        if clean_slug != h.get("slug"):
            h["slug"] = clean_slug
            if _TS_HASH_NAME_RE.search(str(h.get("title") or "")) or _UUID_ARTIFACT_NAME_RE.search(str(h.get("title") or "")):
                h["title"] = clean_slug
        if h.get("error_summary"):
            h["error_summary"] = _strip_md_plain(str(h["error_summary"]), first_line_only=True, max_len=160)
        h["elapsed_text"] = _fmt_elapsed(h.get("started_at", 0), h.get("finished_at", 0), cur_ts=cur_ts)
        cbadge = _derive_node_collab_badge(db, h)
        if cbadge:
            h["collab_badge"] = cbadge
        nodes.append(h)
    edges = rows(db, "SELECT * FROM bot_task_edges WHERE matter_id=? ORDER BY id ASC", (mid,))

    stages_map: dict[int, dict[str, Any]] = {}
    counts = {"total": len(nodes), "done": 0, "running": 0, "blocked": 0, "waiting": 0, "paused": 0, "failed": 0}
    for nd in nodes:
        if not nd:
            continue
        st = str(nd["status"])
        if st in counts:
            counts[st] += 1
        sidx = int(nd["stage_idx"])
        if sidx not in stages_map:
            stages_map[sidx] = {
                "stage_idx": sidx,
                "stage_label": nd["stage_label"] or f"阶段 {sidx + 1}",
                "total": 0,
                "done": 0,
                "running": 0,
                "blocked": 0,
                "waiting": 0,
                "node_ids": [],
            }
        stg = stages_map[sidx]
        stg["total"] += 1
        if st in stg:
            stg[st] += 1
        stg["node_ids"].append(nd["id"])

    stages = [stages_map[k] for k in sorted(stages_map.keys())]
    default_focus = focus_node_id
    if not default_focus and nodes:
        # Priority: highest stage_idx with a running node (first in sort_order), then blocked/paused/waiting
        for pref in ("running", "blocked", "paused", "waiting"):
            cands = [n for n in nodes if n and n["status"] == pref]
            if cands:
                max_stg = max(int(n["stage_idx"]) for n in cands)
                hit = next((n["id"] for n in cands if int(n["stage_idx"]) == max_stg), "")
                if hit:
                    default_focus = hit
                    break
        if not default_focus:
            default_focus = nodes[-1]["id"]  # type: ignore[index]

    lineage = compute_lineage(nodes, edges, default_focus)  # type: ignore[arg-type]
    return {
        "matter_id": mid,
        "is_multi_task": len(nodes) >= 2,
        "nodes": nodes,
        "edges": edges,
        "stages": stages,
        "stats": counts,
        "default_focus_node_id": default_focus,
        "lineage": lineage,
    }


_RAW_LOG_NOISE_RE = re.compile(
    r"^(?:"
    r"\$\s+|"
    r"运行命令\s*[:：]|"
    r"[✓✔]\s*(?:搜索|运行命令)\b|"
    r"搜索\s+https?://|"
    r"\[\d{2}:\d{2}:\d{2}\]|"
    r"Traceback\s+\(|"
    r"File\s+\"|"
    r"[A-Z][A-Z0-9_]{2,}=|"
    r"(?:base|dir|path)=/|"
    r"(?:rg|grep|git|python3?|node|npm|npx|curl|tail|head|cat|sed|awk|ls|find|aws)\s+|"
    r"\d+:\s*|"
    r"/(?:tmp|var|etc|opt|usr|aws)/"
    r")",
    re.IGNORECASE,
)
_META_PREAMBLE_RE = re.compile(
    r"^(?:我用\s*\w+\s*skill|按\s*\w+\s*模式|使用\s*caveman\s*模式)",
    re.IGNORECASE,
)
_BARE_FILENAME_RE = re.compile(
    r"^[A-Za-z0-9._-]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|css|scss|html|json|md|yml|yaml|toml|sql|sh|swift|go|rs|java|kt|vue)(?:\s*等\s*\d+\s*处)?$",
    re.IGNORECASE,
)
_PURE_PUNCT_RE = re.compile(r"^[\s\[\]{}()<>.,;:!?'\"`~_\-=/\\|+*#]+$")
_MD_TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?$")
_MD_HR_RE = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")


def _is_raw_log_line(line: str) -> bool:
    s = str(line or "").strip()
    if not s or _PURE_PUNCT_RE.match(s):
        return True
    if _RAW_LOG_NOISE_RE.match(s):
        return True
    if s.startswith("```") or s.startswith("~~~"):
        return True
    # Pure filesystem path or URL line
    if re.match(r"^(?:https?://\S+|(?:/[A-Za-z0-9._-]+){3,})$", s):
        return True
    return False


_MD_LINK_RE = re.compile(r"!?\[([^\]]+)\]\(([^)\s]+)\)")
_MD_TRUNC_LINK_RE = re.compile(r"!?\[([^\]]+)\]\((?:file://|https?://|/)[^\s)]*$")


def _clean_summary_line(line: str) -> str:
    """Strip raw local file/truncated markdown link URLs while preserving readable labels & clickable web links."""
    def _repl(m: re.Match[str]) -> str:
        full = m.group(0)
        lbl = m.group(1).strip()
        url = m.group(2).strip()
        if not lbl:
            return ""
        # Keep valid clickable web links intact so rich Markdown renderers can render <a> tags
        if not full.startswith("!") and re.match(r"^https?://", url, re.IGNORECASE):
            return full
        return lbl
    out = _MD_LINK_RE.sub(_repl, line)
    out = _MD_TRUNC_LINK_RE.sub(lambda m: m.group(1).strip(), out)
    return re.sub(r"\s{2,}", " ", out).strip()


def _truncate_clean_md(text: str, max_chars: int) -> str:
    """Truncate summary text cleanly without slicing mid-backtick, mid-bold, or mid-word."""
    s = str(text or "").strip()
    if len(s) <= max_chars:
        return s
    cut = s[: max(1, max_chars - 1)]
    # Prefer breaking at the last newline or sentence boundary if reasonably close to limit
    min_keep = max(40, int(max_chars * 0.55))
    best = -1
    for sep in ("\n", "。", "；", "！", "？", ". ", "; "):
        pos = cut.rfind(sep)
        if pos >= min_keep:
            cand = pos + (0 if sep == "\n" else len(sep.rstrip()))
            if cand > best:
                best = cand
    if best >= min_keep:
        cut = cut[:best].rstrip()
    else:
        # Avoid cutting in the middle of an ASCII token/path
        sp = cut.rfind(" ")
        if sp >= min_keep:
            cut = cut[:sp].rstrip()
        else:
            cut = cut.rstrip()
    # Close or strip dangling inline code / bold delimiters so _botMd never renders broken tokens
    if cut.count("`") % 2 == 1:
        last_bt = cut.rfind("`")
        if last_bt >= 0:
            cut = cut[:last_bt].rstrip()
    if cut.count("**") % 2 == 1:
        last_b = cut.rfind("**")
        if last_b >= 0:
            cut = cut[:last_b].rstrip()
    cut = cut.rstrip("([{\"'`·、，,;:- ")
    return (cut + "…") if cut else s[: max(1, max_chars - 1)] + "…"


def _extract_clean_result_summary(
    raw_text: str,
    *,
    max_lines: int = 5,
    max_chars: int = 440,
    prefer_tail: bool = False,
) -> str:
    """Distill human-readable conclusions/findings from text while stripping raw shell/log dumps."""
    src = str(raw_text or "").strip()
    if not src:
        return ""
    in_fence = False
    clean_lines: list[str] = []
    meta_fallback: list[str] = []
    for raw_ln in src.splitlines():
        s = raw_ln.strip()
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence or not s:
            continue
        # Preserve GFM table separator rows when immediately following a pipe table header
        if _MD_TABLE_SEP_RE.match(s):
            if clean_lines and "|" in clean_lines[-1]:
                clean_lines.append(s)
            continue
        if _is_raw_log_line(s):
            continue
        # Strip leading markdown heading markers & local file link URLs while preserving web links, tables & emphasis
        s_clean = _clean_summary_line(re.sub(r"^#{1,6}\s+", "", s).strip())
        if not s_clean or _is_raw_log_line(s_clean):
            continue
        if _META_PREAMBLE_RE.match(s_clean):
            meta_fallback.append(_truncate_clean_md(s_clean, 220))
            continue
        if clean_lines and clean_lines[-1] == s_clean:
            continue
        is_table_row = "|" in s_clean and (s_clean.startswith("|") or s_clean.endswith("|"))
        line_limit = 420 if (is_table_row or "](http" in s_clean) else 220
        clean_lines.append(_truncate_clean_md(s_clean, line_limit))

    picked = clean_lines or meta_fallback
    if not picked:
        return ""
    if len(picked) > max_lines:
        picked = picked[-max_lines:] if prefer_tail else picked[:max_lines]
    # Avoid orphan GFM separator row at the start if tail-sliced mid-table
    while picked and _MD_TABLE_SEP_RE.match(picked[0]):
        picked = picked[1:]
    if not picked:
        return ""
    out_parts: list[str] = []
    total = 0
    for ln in picked:
        if out_parts and total + len(ln) + 1 > max_chars:
            break
        out_parts.append(ln)
        total += len(ln) + 1
    return _truncate_clean_md("\n".join(out_parts), max_chars)


def _clean_rich_delivery_markdown(raw_text: str, *, max_chars: int = 60000) -> str:
    """Preserve rich Markdown (tables, headings, web & local file links, code fences, paragraphs)
    for completed DAG node deliveries while filtering raw shell dumps and meta preambles."""
    src = str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not src:
        return ""
    in_fence = False
    out_lines: list[str] = []
    meta_fallback: list[str] = []
    has_non_empty = False
    for raw_ln in src.splitlines():
        s = raw_ln.strip()
        if s.startswith("```") or s.startswith("~~~"):
            in_fence = not in_fence
            out_lines.append(raw_ln.rstrip())
            has_non_empty = True
            continue
        if in_fence:
            out_lines.append(raw_ln.rstrip())
            continue
        if not s:
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue
        if _MD_TABLE_SEP_RE.match(s) or _MD_HR_RE.match(s):
            out_lines.append(raw_ln.rstrip())
            has_non_empty = True
            continue
        if _is_raw_log_line(s):
            continue
        if not has_non_empty and _META_PREAMBLE_RE.match(s):
            meta_fallback.append(s)
            continue
        cleaned_ln = _MD_TRUNC_LINK_RE.sub(lambda m: m.group(1).strip(), raw_ln.rstrip())
        out_lines.append(cleaned_ln)
        has_non_empty = True
    while out_lines and out_lines[-1] == "":
        out_lines.pop()
    result = "\n".join(out_lines).strip()
    if not result and meta_fallback:
        result = "\n".join(meta_fallback).strip()
    if not result:
        return ""
    if len(result) > max_chars:
        result = result[:max_chars].rstrip() + "\n\n…"
    return result


def _fmt_idle_zh(idle_sec: int) -> str:
    s = max(0, int(idle_sec or 0))
    if s < 20:
        return "刚刚活跃"
    if s < 60:
        return f"{s} 秒前活跃"
    if s < 3600:
        return f"{s // 60} 分钟前活跃"
    return f"{s // 3600} 小时前活跃"


def get_node_live_snapshot(db, matter_id: str, node_id: str, *, store_root: Path | None = None) -> dict[str, Any]:
    """Build node-focused executive summary + collapsible live output snapshot."""
    mid = str(matter_id or "").strip()
    nid = str(node_id or "").strip()
    nd = ss.hydrate_node(one(db, "SELECT * FROM bot_task_nodes WHERE matter_id=? AND id=?", (mid, nid)))
    if not nd:
        raise Problem("未找到对应任务节点", 404)
    cur_ts = now()
    clean_slug = _sanitize_node_display_slug(
        str(nd.get("slug") or ""),
        str(nd.get("title") or ""),
        str(nd.get("stage_label") or ""),
        str(nd.get("id") or ""),
    )
    if clean_slug != nd.get("slug"):
        nd["slug"] = clean_slug
        if _TS_HASH_NAME_RE.search(str(nd.get("title") or "")) or _UUID_ARTIFACT_NAME_RE.search(str(nd.get("title") or "")):
            nd["title"] = clean_slug
    if nd.get("error_summary"):
        nd["error_summary"] = _strip_md_plain(str(nd["error_summary"]), first_line_only=True, max_len=160)
    nd["elapsed_text"] = _fmt_elapsed(nd.get("started_at", 0), nd.get("finished_at", 0), cur_ts=cur_ts)

    # Upstream & downstream nodes
    up_rows = rows(
        db,
        """SELECT n.id, n.slug, n.title, n.status, n.stage_label
           FROM bot_task_edges e JOIN bot_task_nodes n ON n.id = e.src_node_id
           WHERE e.matter_id=? AND e.dst_node_id=?""",
        (mid, nid),
    )
    down_rows = rows(
        db,
        """SELECT n.id, n.slug, n.title, n.status, n.stage_label
           FROM bot_task_edges e JOIN bot_task_nodes n ON n.id = e.dst_node_id
           WHERE e.matter_id=? AND e.src_node_id=?""",
        (mid, nid),
    )
    for rel_row in (*up_rows, *down_rows):
        rel_row["slug"] = _sanitize_node_display_slug(
            str(rel_row.get("slug") or ""),
            str(rel_row.get("title") or ""),
            str(rel_row.get("stage_label") or ""),
            str(rel_row.get("id") or ""),
        )

    linked_tid = str(nd.get("linked_task_id") or "").strip()
    stream_lines: list[dict[str, Any]] = []
    live_steps: list[dict[str, Any]] = []
    milestones: list[dict[str, Any]] = []
    step_source = ""
    cmd_label = ""
    brief_text = ""
    brief_from_output = False
    stream_text = ""
    stream_status_line = ""
    stream_age_sec: int | None = None
    raw_step_count = 0
    step_outputs: list[str] = []
    delivery_body = ""
    live_active = nd["status"] == "running"
    files_changed = 0
    additions = 0
    deletions = 0

    nd_status = str(nd.get("status") or "")
    if linked_tid:
        is_stage_node = str(nd.get("id") or "").startswith("auto_st_")
        nd_stage_idx = int(nd.get("stage_idx") or 0)
        live_tool_files: set[str] = set()
        live_tool_adds = 0
        live_tool_dels = 0

        # 1. Live in-memory stream_bus snapshot (only for running/blocked nodes so done/waiting stages don't inherit current stream)
        if nd_status in ("running", "blocked"):
            try:
                from . import stream_bus
                snap = stream_bus.get_snapshot(linked_tid)
                if snap and isinstance(snap, dict):
                    live_active = not bool(snap.get("done", False))
                    if snap.get("age_sec") is not None:
                        stream_age_sec = max(0, int(snap.get("age_sec") or 0))
                    s_status = str(snap.get("status_line") or "").strip()
                    stream_status_line = s_status
                    s_text = str(snap.get("text") or "").strip()
                    stream_text = s_text
                    s_tools = list(snap.get("tools") or [])
                    if not s_tools and isinstance(snap.get("blocks"), list):
                        for blk in snap["blocks"]:
                            if isinstance(blk, dict) and blk.get("type") == "tool_group":
                                s_tools.extend(t for t in (blk.get("tools") or []) if isinstance(t, dict))
                    if s_text:
                        first_para = next((p.strip() for p in s_text.splitlines() if p.strip() and not p.strip().startswith("[")), "")
                        if first_para:
                            brief_text = first_para[:220]
                            brief_from_output = True
                    if not brief_text and s_status:
                        brief_text = s_status[:220]
                    if s_tools:
                        tot_t = len(s_tools)
                        raw_step_count = max(raw_step_count, tot_t)
                        step_source = "tools"
                        recent_tools = s_tools[-6:]
                        for idx, tl in enumerate(recent_tools):
                            if not isinstance(tl, dict):
                                continue
                            t_name = str(tl.get("label") or tl.get("summary") or tl.get("title") or tl.get("cmd") or tl.get("name") or f"工具调用 {idx + 1}").strip()
                            t_cmd = str(tl.get("cmd") or tl.get("command") or tl.get("detail") or (t_name if tl.get("kind") in ("shell", "exec", "command") else "")).strip()
                            if t_cmd:
                                cmd_label = t_cmd if t_cmd.startswith("$ ") else f"$ {t_cmd}"
                                cmd_label = cmd_label[:160]
                            if tl.get("path"):
                                live_tool_files.add(str(tl["path"]))
                            live_tool_adds += int(tl.get("added") or 0)
                            live_tool_dels += int(tl.get("removed") or 0)
                            is_last_live = live_active and (idx == len(recent_tools) - 1) and str(tl.get("status") or "").lower() not in ("done", "ok", "completed")
                            t_st = "running" if is_last_live else ("blocked" if str(tl.get("status") or "").lower() in ("error", "failed") else "done")
                            dur = str(tl.get("duration") or tl.get("elapsed") or ("running" if t_st == "running" else "")).strip()
                            live_steps.append(
                                {
                                    "index": max(1, tot_t - len(recent_tools) + idx + 1),
                                    "total": tot_t,
                                    "title": t_name[:120],
                                    "status": t_st,
                                    "meta": dur or ("running" if t_st == "running" else ""),
                                }
                            )
                        # Extract real terminal output lines from the latest tool if available
                        for tl in reversed(recent_tools):
                            if isinstance(tl, dict) and str(tl.get("output") or "").strip():
                                for ln in str(tl["output"]).splitlines()[-8:]:
                                    if ln.strip():
                                        stream_lines.append({"kind": "stdout", "text": ln.strip()[:300]})
                                break
                    if not stream_lines and s_text:
                        for ln in s_text.splitlines()[-8:]:
                            if ln.strip():
                                stream_lines.append({"kind": "stdout", "text": ln.strip()[:300]})
                    elif not stream_lines and snap.get("thinking"):
                        for ln in str(snap.get("thinking") or "").splitlines()[-6:]:
                            if ln.strip():
                                stream_lines.append({"kind": "log", "text": ln.strip()[:300]})
            except Exception:
                pass

        # 2. Brain-planned task_todolist items (always extract into human-readable milestones; also fallback for live_steps)
        if nd_status != "waiting":
            try:
                from . import task_todolist
                todo = task_todolist.get_todolist(db, linked_tid)
                has_explicit_plan = bool(
                    one(db, "SELECT 1 FROM task_plans WHERE task=? AND COALESCE(status,'')!='cancelled'", (linked_tid,))
                )
                is_heuristic_shadow = bool(
                    isinstance(todo, dict)
                    and todo.get("mode") == "shadow"
                    and todo.get("source") == "heuristic"
                    and (is_stage_node or has_explicit_plan)
                )
                t_items = [] if is_heuristic_shadow else (list(todo.get("items") or []) if isinstance(todo, dict) else [])
                if t_items:
                    tot_ti = len(t_items)
                    parsed_todo: list[dict[str, Any]] = []
                    for idx, it in enumerate(t_items[:8]):
                        st_raw = str(it.get("status") or "pending").lower()
                        st_m = {"done": "done", "skipped": "done", "in_progress": "running", "failed": "blocked"}.get(st_raw, "queued")
                        note_meta = str(it.get("note") or "").strip()[:24]
                        default_meta = "running" if st_m == "running" else ("queued" if st_m == "queued" else "")
                        parsed_todo.append(
                            {
                                "index": idx + 1,
                                "total": tot_ti,
                                "title": str(it.get("title") or "")[:120],
                                "status": st_m,
                                "meta": note_meta or default_meta,
                            }
                        )
                    milestones = parsed_todo
                    if not live_steps:
                        live_steps = list(parsed_todo)
                        step_source = "todolist"
                        raw_step_count = max(raw_step_count, tot_ti)
            except Exception:
                pass

        # 2b. Confirmed task_plans steps fallback when todolist is absent
        if not milestones and nd_status != "waiting":
            try:
                prow = one(db, "SELECT status, steps_json FROM task_plans WHERE task=?", (linked_tid,))
                if prow and prow.get("steps_json") and str(prow.get("status") or "") != "cancelled":
                    parsed_ps = ss.json_loads(prow.get("steps_json"), [])
                    enabled_ps = [
                        ps for ps in (parsed_ps if isinstance(parsed_ps, list) else [])
                        if isinstance(ps, dict) and ps.get("enabled", True) and str(ps.get("title") or "").strip()
                    ]
                    if enabled_ps:
                        tot_ps = len(enabled_ps)
                        first_undone = True
                        parsed_plan: list[dict[str, Any]] = []
                        for idx, ps in enumerate(enabled_ps[:8]):
                            is_done_ps = bool(ps.get("done")) or nd_status == "done"
                            if is_done_ps:
                                st_m = "done"
                            elif first_undone:
                                st_m = "blocked" if nd_status == "blocked" else "running"
                                first_undone = False
                            else:
                                st_m = "queued"
                            parsed_plan.append(
                                {
                                    "index": idx + 1,
                                    "total": tot_ps,
                                    "title": _strip_md_plain(str(ps.get("title") or ""), max_len=120),
                                    "status": st_m,
                                    "meta": "running" if st_m == "running" else ("queued" if st_m == "queued" else ""),
                                }
                            )
                        milestones = parsed_plan
                        if not live_steps:
                            live_steps = list(parsed_plan)
                            step_source = "plan"
                            raw_step_count = max(raw_step_count, tot_ps)
            except Exception:
                pass

        # 3. Persisted steps table (filter by node stage_idx for stage nodes; skip for waiting nodes)
        if nd_status != "waiting":
            if is_stage_node:
                step_rows = rows(
                    db,
                    "SELECT stage, output, agent, created FROM steps WHERE task=? AND stage=? ORDER BY created DESC LIMIT 4",
                    (linked_tid, nd_stage_idx),
                )
            else:
                step_rows = rows(
                    db,
                    "SELECT stage, output, agent, created FROM steps WHERE task=? ORDER BY created DESC LIMIT 4",
                    (linked_tid,),
                )
            if step_rows:
                step_outputs = [str(sr.get("output") or "").strip() for sr in step_rows if str(sr.get("output") or "").strip()]
                if not brief_text:
                    latest_out = str(step_rows[0].get("output") or "").strip()
                    first_ln = _strip_md_plain(latest_out, preserve_code=True, first_line_only=True, max_len=220)
                    if first_ln:
                        brief_text = first_ln
                        brief_from_output = True
                if not stream_lines:
                    brief_plain = _strip_md_plain(brief_text, preserve_code=False, first_line_only=True, max_len=260)
                    cand_lines: list[dict[str, Any]] = []
                    for sr in reversed(step_rows):
                        txt = str(sr.get("output") or "").strip()
                        if txt:
                            for ln in txt.splitlines()[:12]:
                                if _is_md_noise_log_line(ln):
                                    continue
                                clean_ln = _strip_md_plain(ln, preserve_code=False, first_line_only=True, max_len=260)
                                if clean_ln:
                                    cand_lines.append({"kind": "step", "text": clean_ln, "created": int(sr.get("created") or 0)})
                    deduped = [item for item in cand_lines if not brief_plain or item["text"] != brief_plain]
                    stream_lines.extend((deduped or cand_lines)[:6])

        # 3b. Persisted delivery body for completed nodes
        if nd_status == "done":
            try:
                d_row = one(db, "SELECT body FROM deliveries WHERE task=? ORDER BY created DESC LIMIT 1", (linked_tid,))
                if d_row and str(d_row.get("body") or "").strip():
                    delivery_body = str(d_row["body"]).strip()
            except Exception:
                pass

        # 4. Real git/code diff stats from task_turn_changes (per-round for round nodes; latest snapshot otherwise to avoid multi-round double-counting)
        turn_diff_lines: list[dict[str, Any]] = []
        if nd_status != "waiting":
            try:
                m_rnd = re.search(r"_r(\d+)$", str(nd.get("id") or ""))
                if m_rnd:
                    cc = one(
                        db,
                        "SELECT files_count AS fcnt, added AS adds, removed AS dels, summary_json FROM task_turn_changes WHERE task=? AND round=? LIMIT 1",
                        (linked_tid, int(m_rnd.group(1))),
                    )
                else:
                    cc = one(
                        db,
                        "SELECT files_count AS fcnt, added AS adds, removed AS dels, summary_json FROM task_turn_changes WHERE task=? ORDER BY round DESC LIMIT 1",
                        (linked_tid,),
                    )
                if cc:
                    cc_sum = ss.json_loads(cc.get("summary_json"), {})
                    files_changed, additions, deletions = _effective_turn_diff_stats(
                        cc_sum,
                        int(cc.get("fcnt") or 0),
                        int(cc.get("adds") or 0),
                        int(cc.get("dels") or 0),
                    )
                    turn_diff_lines = _extract_clean_diff_lines(cc_sum, limit=6)
            except Exception:
                pass
            if files_changed == 0 and (live_tool_files or live_tool_adds or live_tool_dels):
                files_changed = max(len(live_tool_files), 1 if (live_tool_adds or live_tool_dels) else 0)
                additions = live_tool_adds
                deletions = live_tool_dels
            if not stream_lines and turn_diff_lines:
                stream_lines.extend(turn_diff_lines)
            elif not stream_lines and is_stage_node and nd_status == "running" and nd_stage_idx > 0:
                prev_step = one(
                    db,
                    "SELECT output FROM steps WHERE task=? AND stage=? ORDER BY created DESC LIMIT 1",
                    (linked_tid, nd_stage_idx - 1),
                )
                if prev_step and str(prev_step.get("output") or "").strip():
                    prev_ln = _strip_md_plain(str(prev_step.get("output") or ""), first_line_only=True, max_len=200)
                    if prev_ln:
                        stream_lines.append({"kind": "log", "text": f"承接上一阶段输出：{prev_ln}"})
                        stream_lines.append({"kind": "log", "text": f"正在推进「{nd.get('slug') or nd.get('title')}」，等待实时输出…"})

        # 5. Task body fallback for brief_text
        if not brief_text and nd_status != "waiting":
            c_row = one(db, "SELECT title, body FROM candidates WHERE id=?", (linked_tid,))
            if c_row:
                body_ln = next((ln.strip() for ln in str(c_row.get("body") or "").splitlines() if ln.strip()), "")
                brief_text = body_ln[:200] or str(c_row.get("title") or "")[:160]

    if not stream_lines:
        if nd["status"] == "blocked":
            stream_lines.append({"kind": "error", "text": nd["error_summary"] or "节点已阻塞，等待放行或补充权限"})
        elif nd["status"] == "running":
            prog_txt = str(nd.get("progress_text") or "").strip()
            is_generic_prog = bool(
                not prog_txt
                or prog_txt in ("执行中", "进行中", "已交付", "已完成", "已汇总", "已回复", "已整理")
                or re.match(r"^(?:第\s*\d+\s*轮|\d+\s*文件\s*\+\d+\s*-\d+)$", prog_txt)
            )
            if not is_generic_prog:
                stream_lines.append({"kind": "log", "text": prog_txt})
            else:
                stream_lines.append({"kind": "log", "text": f"正在推进「{nd.get('slug') or nd.get('title')}」，等待实时输出…"})
        elif nd["progress_text"]:
            stream_lines.append({"kind": "log", "text": nd["progress_text"]})

    if not brief_text:
        if nd["status"] == "blocked":
            brief_text = f"节点「{nd.get('slug') or nd.get('title')}」执行受阻：{nd.get('error_summary') or '需要放行或补充权限'}"
        elif nd.get("title") and nd.get("title") != nd.get("slug"):
            brief_text = str(nd["title"])
        elif nd.get("progress_text"):
            brief_text = f"当前进展：{nd['progress_text']}"
        else:
            brief_text = f"正在推进节点「{nd.get('slug') or nd.get('title')}」"

    if not cmd_label:
        runner_cmd = (nd.get("runner") or "agent").lower()
        cmd_label = f"$ {runner_cmd} run {nd.get('slug') or nd.get('id')}"

    # Build executive-level status health, progress summary, and distilled result
    started_at = int(nd.get("started_at") or 0)
    finished_at = int(nd.get("finished_at") or 0)
    updated_at = int(nd.get("updated_at") or 0)
    elapsed_sec = max(0, (finished_at or cur_ts) - started_at) if started_at > 0 else 0
    if stream_age_sec is not None:
        idle_sec = stream_age_sec
    elif updated_at > 0:
        idle_sec = max(0, cur_ts - updated_at)
    else:
        idle_sec = 0

    done_ms = sum(1 for ms in milestones if ms.get("status") == "done")
    total_ms = len(milestones)
    active_ms = next((ms for ms in milestones if ms.get("status") in ("running", "blocked")), None)

    if nd_status in ("blocked", "failed"):
        health_code = "blocked"
        health_label = "进度受阻"
        health_detail = str(nd.get("error_summary") or "节点受阻，等待放行或补充权限")
    elif nd_status == "done":
        health_code = "done"
        health_label = "已正常完成"
        det_bits: list[str] = []
        if elapsed_sec > 0 and nd.get("elapsed_text"):
            det_bits.append(f"耗时 {nd['elapsed_text']}")
        if total_ms:
            det_bits.append(f"已完成 {done_ms}/{total_ms} 项")
        if files_changed > 0:
            det_bits.append(f"改动 {files_changed} 文件 +{additions} -{deletions}")
        health_detail = " · ".join(det_bits) if det_bits else "已完成本节点交付"
    elif nd_status == "paused":
        health_code = "paused"
        health_label = "已暂停"
        health_detail = (
            "已手动暂停，在下方发送说明或留空回车即可继续"
            if str(nd.get("linked_task_id") or "").strip()
            else "已手动暂停，点击右上角「恢复」可继续推进"
        )
    elif nd_status == "waiting":
        health_code = "waiting"
        health_label = "等待上游"
        pending_ups = [str(u.get("slug") or u.get("title") or "") for u in up_rows if u.get("status") != "done"]
        if pending_ups:
            health_detail = f"等待「{' / '.join(pending_ups[:2])}」完成后自动启动"
        else:
            health_detail = "等待前置阶段完成"
    else:
        is_slow = (idle_sec >= 150 and elapsed_sec >= 180) or (not live_active and idle_sec >= 120)
        health_code = "slow" if is_slow else "normal"
        health_label = "长时间无新动态" if is_slow else "进度正常"
        det_bits = []
        if elapsed_sec > 0 and nd.get("elapsed_text"):
            det_bits.append(f"已运行 {nd['elapsed_text']}")
        if is_slow:
            if idle_sec >= 3600:
                idle_h = idle_sec // 3600
                idle_m = (idle_sec % 3600) // 60
                idle_txt = f"{idle_h} 小时 {idle_m} 分钟" if idle_m else f"{idle_h} 小时"
            else:
                idle_txt = f"{max(1, idle_sec // 60)} 分钟"
            det_bits.append(f"已 {idle_txt}无新输出，可插话催办或展开日志核查")
        else:
            det_bits.append(_fmt_idle_zh(idle_sec))
        if total_ms:
            det_bits.append(f"已完成 {done_ms}/{total_ms} 项")
        elif raw_step_count > 0:
            det_bits.append(f"已执行 {raw_step_count} 步操作")
        health_detail = " · ".join(det_bits)

    if nd_status in ("blocked", "failed"):
        progress_summary = f"节点已暂停等待处理：{nd.get('error_summary') or '需要放行或补充信息'}"
    elif nd_status == "done":
        if total_ms:
            progress_summary = f"全部 {done_ms}/{total_ms} 项已执行完成"
        elif files_changed > 0:
            progress_summary = f"已完成本节点任务，涉及 {files_changed} 个文件改动"
        else:
            progress_summary = "已完成本节点任务并产出阶段结果"
    elif nd_status == "paused":
        progress_summary = "执行已暂停，等待手动恢复"
    elif nd_status == "waiting":
        progress_summary = health_detail
    else:
        if total_ms and active_ms:
            progress_summary = f"已完成 {done_ms}/{total_ms} 项，正在推进「{active_ms.get('title', '')}」"
        elif stream_status_line and not _is_raw_log_line(stream_status_line):
            st_clean = stream_status_line[:180].strip()
            progress_summary = f"正在处理 {st_clean}" if _BARE_FILENAME_RE.match(st_clean) else st_clean
        elif nd.get("progress_text") and not _is_raw_log_line(str(nd["progress_text"])):
            prog_clean = str(nd["progress_text"]).strip()
            if _BARE_FILENAME_RE.match(prog_clean):
                progress_summary = f"正在修改 {prog_clean}（已执行 {raw_step_count} 步）" if raw_step_count > 0 else f"正在修改 {prog_clean}"
            elif re.match(r"^[A-Za-z0-9._/-]{1,24}$", prog_clean):
                progress_summary = f"正在推进「{nd.get('slug') or nd.get('title')}」（已执行 {raw_step_count} 步）" if raw_step_count > 0 else f"正在推进「{nd.get('slug') or nd.get('title')}」"
            elif raw_step_count > 0 and prog_clean in ("执行中", "进行中"):
                progress_summary = f"{prog_clean}（已执行 {raw_step_count} 步）"
            else:
                progress_summary = prog_clean
        elif raw_step_count > 0:
            progress_summary = f"正在持续推进中（已执行 {raw_step_count} 项操作）"
        else:
            progress_summary = f"正在推进「{nd.get('slug') or nd.get('title')}」"

    result_title = {
        "done": "交付结果",
        "blocked": "受阻说明与当前结果",
        "failed": "失败原因与当前结果",
        "waiting": "待承接目标",
        "paused": "当前已产出结果",
    }.get(nd_status, "当前阶段结论")

    result_summary = ""
    if nd_status == "done":
        done_cands = [step_outputs[0] if step_outputs else "", delivery_body]
        if brief_from_output:
            done_cands.append(brief_text)
        for cand_src in done_cands:
            extracted = _clean_rich_delivery_markdown(cand_src, max_chars=60000)
            if extracted:
                result_summary = extracted
                break
        if not result_summary:
            result_summary = str(nd.get("progress_text") or "本节点已完成，点击右上角「打开完整会话」可查看完整记录。")
    elif nd_status == "waiting":
        clean_title = str(nd.get("title") or "").strip()
        if clean_title and clean_title != str(nd.get("slug") or "").strip():
            result_summary = clean_title
        else:
            result_summary = f"待上游完成后启动「{nd.get('slug') or nd.get('title')}」，完成后将在此汇总结果。"
    elif nd_status in ("blocked", "failed"):
        partial = (
            _extract_clean_result_summary(stream_text, max_lines=5, max_chars=480, prefer_tail=True)
            or (_extract_clean_result_summary(step_outputs[0], max_lines=5, max_chars=480, prefer_tail=False) if step_outputs else "")
        )
        err_txt = str(nd.get("error_summary") or "").strip()
        if err_txt and partial and err_txt not in partial:
            result_summary = f"卡点：{err_txt}\n{partial}"
        else:
            result_summary = err_txt or partial or "执行被拦截，需要放行或补充权限后继续。"
    else:
        run_cands = [
            (stream_text, True),
            (step_outputs[0] if step_outputs else "", False),
        ]
        if brief_from_output:
            run_cands.append((brief_text, False))
        for cand_src, use_tail in run_cands:
            extracted = _extract_clean_result_summary(cand_src, max_lines=5, max_chars=480, prefer_tail=use_tail)
            if extracted:
                result_summary = extracted
                break
        if not result_summary:
            if files_changed > 0:
                result_summary = f"正在执行中（本阶段已改动 {files_changed} 个文件），暂未输出最终结论；完成后将在此汇总结果。"
            elif linked_tid and str(nd.get("id") or "").startswith("auto_st_") and int(nd.get("stage_idx") or 0) > 0:
                result_summary = "正在承接上一阶段推进中，本阶段暂未输出最终结论；完成后将在此汇总结果。"
            else:
                result_summary = "正在执行中，暂未输出阶段结论；完成后将在此汇总最终结果。"

    integration_meta: dict[str, Any] | None = None
    cbadge = _derive_node_collab_badge(db, nd)
    if cbadge:
        nd["collab_badge"] = cbadge
    nid_str = str(nd.get("id") or "")
    if nid_str.startswith("auto_mrg_") and linked_tid:
        mi = _find_merged_item_for_node(db, linked_tid, nid_str)
        if mi:
            imode = str(mi.get("integration_mode") or "tail_followup").lower()
            binfo = _COLLAB_BADGE_MAP.get(imode, _COLLAB_BADGE_MAP["tail_followup"])
            integration_meta = {
                "kind": "merged_item",
                "mode": imode,
                "label": binfo["label"],
                "full_label": binfo["full_label"],
                "reason": str(mi.get("reason") or ""),
                "user_prompt": str(mi.get("body") or mi.get("title") or ""),
                "target_stage_name": str(mi.get("target_stage_name") or nd.get("stage_label") or ""),
                "attachment_ids": list(mi.get("attachment_ids") or []),
            }
            if nd_status == "waiting" and integration_meta["user_prompt"]:
                result_title = "已并入的追加需求"
                result_summary = integration_meta["user_prompt"]
                if integration_meta["reason"]:
                    progress_summary = integration_meta["reason"]
    elif nid_str.startswith("tnd_") and linked_tid:
        try:
            from . import collab
            pinfo = collab.get_collab_parent(db, linked_tid)
            if pinfo:
                imode = str(pinfo.get("integration_mode") or "parallel_branch").lower()
                binfo = _COLLAB_BADGE_MAP.get(imode, _COLLAB_BADGE_MAP["parallel_branch"])
                c_body_row = one(db, "SELECT title, body FROM candidates WHERE id=?", (linked_tid,))
                integration_meta = {
                    "kind": "collab_child",
                    "mode": imode,
                    "label": binfo["label"],
                    "full_label": binfo["full_label"],
                    "parent_task_id": str(pinfo.get("parent_task_id") or ""),
                    "reason": str(pinfo.get("reason") or ""),
                    "user_prompt": str((c_body_row or {}).get("body") or (c_body_row or {}).get("title") or "")[:2000],
                }
        except Exception:
            pass

    return {
        "node": nd,
        "upstream": up_rows,
        "downstream": down_rows,
        "linked_task_id": linked_tid,
        "stream_url": f"/api/task/{linked_tid}/stream" if linked_tid else "",
        "live_active": live_active,
        "diff_summary": {"files": files_changed, "additions": additions, "deletions": deletions},
        "cmd_label": cmd_label,
        "brief_text": brief_text,
        "live_steps": live_steps,
        "stream_lines": stream_lines,
        # Executive summary fields (additive, backward-compatible)
        "health": {
            "code": health_code,
            "label": health_label,
            "detail": health_detail,
            "idle_seconds": idle_sec,
            "elapsed_seconds": elapsed_sec,
        },
        "progress_summary": progress_summary,
        "result_title": result_title,
        "result_summary": result_summary,
        "milestones": milestones,
        "step_source": step_source,
        "raw_step_count": max(raw_step_count, len(live_steps)),
        "last_activity_at": cur_ts - idle_sec if idle_sec <= cur_ts else cur_ts,
        **({"integration_meta": integration_meta} if integration_meta else {}),
    }


def get_task_live_snapshot(
    db,
    matter_id: str,
    task_id: str,
    *,
    store_root: Path | None = None,
) -> dict[str, Any] | None:
    """Build a read-safe live execution snapshot for a single-task matter (stream_bus + shadow steps + diff + dispatch)."""
    tid = str(task_id or "").strip()
    if not tid:
        return None
    trow = one(
        db,
        """SELECT t.id, t.line, t.status, t.stage, t.reason, t.created, t.updated,
                  c.title, c.body, c.flow, c.agent, c.reviewer, c.target
           FROM tasks t JOIN candidates c ON c.id = t.id
           WHERE t.id=?""",
        (tid,),
    )
    if not trow:
        return None

    cur_ts = now()
    t_status = str(trow.get("status") or "queued")
    t_stage = int(trow.get("stage") or 0)
    t_reason = str(trow.get("reason") or "")
    t_flow = str(trow.get("flow") or "brief")
    t_agent = str(trow.get("agent") or "auto")
    t_created = int(trow.get("created") or cur_ts)
    t_updated = int(trow.get("updated") or cur_ts)
    phases = task_phases(db, tid, t_flow)
    phase_name = phases[t_stage] if 0 <= t_stage < len(phases) else (phases[-1] if phases else "执行中")

    nd_status = _map_task_status_to_node(t_status, t_reason)
    if nd_status == "waiting" and t_status == "queued":
        nd_status = "running"

    # Dispatch tier metadata (persisted or derived on-the-fly)
    dispatch_info: dict[str, Any] = {}
    try:
        from . import smart_routing
        stored_disp = smart_routing.get_task_dispatch(db, tid)
        if stored_disp:
            dispatch_info = dict(stored_disp)
        else:
            dispatch_info = smart_routing.classify_dispatch_tier(
                f"{trow.get('title') or ''}\n{trow.get('body') or ''}",
                flow=t_flow,
                has_target=bool(trow.get("target")),
                phases=phases,
            )
            dispatch_info["agent"] = t_agent
    except Exception:
        dispatch_info = {
            "tier": "L1" if len(phases) <= 1 else ("L2" if len(phases) == 2 else "L3"),
            "label": "单体追踪" if len(phases) <= 1 else ("双步闭环" if len(phases) == 2 else "完整编排"),
            "short_label": "L1 单体" if len(phases) <= 1 else ("L2 双步" if len(phases) == 2 else "L3 编排"),
            "reason": "",
            "agent": t_agent,
        }

    runner_raw = str(dispatch_info.get("agent") or t_agent or "Agent")
    runner_lbl = _format_runner(runner_raw)

    # Latest run start timestamp for accurate elapsed duration
    started_at = t_created
    try:
        st_ev = one(db, "SELECT created FROM events WHERE task=? AND kind='start' ORDER BY id DESC LIMIT 1", (tid,))
        if st_ev and int(st_ev.get("created") or 0) > 0:
            started_at = int(st_ev["created"])
    except Exception:
        pass
    finished_at = t_updated if t_status == "done" else 0
    elapsed_text = _fmt_elapsed(started_at, finished_at, cur_ts=cur_ts)
    elapsed_sec = max(0, (finished_at or cur_ts) - started_at) if started_at > 0 else 0

    stream_lines: list[dict[str, Any]] = []
    live_steps: list[dict[str, Any]] = []
    milestones: list[dict[str, Any]] = []
    step_source = ""
    cmd_label = ""
    stream_text = ""
    thinking_snippet = ""
    stream_status_line = ""
    stream_age_sec: int | None = None
    raw_step_count = 0
    live_active = t_status in ("running", "queued", "publishing")
    files_changed = 0
    additions = 0
    deletions = 0
    live_tool_files: set[str] = set()
    live_tool_adds = 0
    live_tool_dels = 0
    s_tools: list[dict[str, Any]] = []

    # 1. Live in-memory stream_bus snapshot
    if t_status in ("running", "queued", "blocked", "waiting", "publishing"):
        try:
            from . import stream_bus
            snap = stream_bus.get_snapshot(tid)
            if isinstance(snap, dict):
                live_active = (not bool(snap.get("done", False))) or (t_status == "running")
                if snap.get("age_sec") is not None:
                    stream_age_sec = max(0, int(snap.get("age_sec") or 0))
                if snap.get("runner"):
                    runner_lbl = _format_runner(str(snap["runner"]))
                stream_status_line = str(snap.get("status_line") or "").strip()
                stream_text = str(snap.get("text") or "").strip()
                raw_think = str(snap.get("thinking") or "").strip()
                if raw_think:
                    think_lines = [ln.strip() for ln in raw_think.splitlines() if ln.strip()]
                    thinking_snippet = " ".join(think_lines[-2:])[:180]
                s_tools = list(snap.get("tools") or [])
                if not s_tools and isinstance(snap.get("blocks"), list):
                    for blk in snap["blocks"]:
                        if isinstance(blk, dict) and blk.get("type") == "tool_group":
                            s_tools.extend(t for t in (blk.get("tools") or []) if isinstance(t, dict))
                if s_tools:
                    tot_t = len(s_tools)
                    raw_step_count = max(raw_step_count, tot_t)
                    step_source = "tools"
                    recent_tools = s_tools[-8:]
                    for idx, tl in enumerate(recent_tools):
                        if not isinstance(tl, dict):
                            continue
                        t_name = str(tl.get("label") or tl.get("summary") or tl.get("title") or tl.get("cmd") or tl.get("name") or f"工具调用 {idx + 1}").strip()
                        t_cmd = str(tl.get("cmd") or tl.get("command") or tl.get("detail") or (t_name if tl.get("kind") in ("shell", "exec", "command") else "")).strip()
                        if t_cmd:
                            cmd_label = (t_cmd if t_cmd.startswith("$ ") else f"$ {t_cmd}")[:160]
                        if tl.get("path"):
                            live_tool_files.add(str(tl["path"]))
                        live_tool_adds += int(tl.get("added") or 0)
                        live_tool_dels += int(tl.get("removed") or 0)
                        is_last_live = live_active and (idx == len(recent_tools) - 1) and str(tl.get("status") or "").lower() not in ("done", "ok", "completed")
                        t_st = "running" if is_last_live else ("blocked" if str(tl.get("status") or "").lower() in ("error", "failed") else "done")
                        dur = str(tl.get("duration") or tl.get("elapsed") or ("running" if t_st == "running" else "")).strip()
                        live_steps.append(
                            {
                                "index": max(1, tot_t - len(recent_tools) + idx + 1),
                                "total": tot_t,
                                "title": t_name[:120],
                                "status": t_st,
                                "meta": dur or ("running" if t_st == "running" else ""),
                            }
                        )
                    for tl in reversed(recent_tools):
                        if isinstance(tl, dict) and str(tl.get("output") or "").strip():
                            for ln in str(tl["output"]).splitlines()[-10:]:
                                if ln.strip():
                                    stream_lines.append({"kind": "stdout", "text": ln.strip()[:300]})
                            break
                if stream_text and not stream_lines:
                    for ln in stream_text.splitlines()[-10:]:
                        if ln.strip():
                            stream_lines.append({"kind": "stdout", "text": ln.strip()[:300]})
                elif thinking_snippet and not stream_lines:
                    stream_lines.append({"kind": "log", "text": thinking_snippet})
        except Exception:
            pass

    # 2. Shadow / Brain task_todolist milestones (reflecting live stream_bus tool progress in-memory without writing DB)
    todo_snapshot: dict[str, Any] | None = None
    try:
        from . import task_todolist
        todo = task_todolist.get_todolist(db, tid)
        t_items = list(todo.get("items") or []) if isinstance(todo, dict) else []
        if t_flow not in ("archive", "quick") and isinstance(todo, dict) and t_items:
            todo_snapshot = todo
        if t_items:
            tot_ti = len(t_items)
            # In-memory Tier-1 signal progression if currently running with active tool calls
            inferred_active_idx = -1
            latest_tool_note = ""
            if t_status == "running" and s_tools:
                has_edit = any(
                    task_todolist._EDIT_TOOL_RE.search(" ".join(str(tl.get(k) or "") for k in ("kind", "name", "label", "cmd", "path")))
                    or tl.get("added") or tl.get("removed")
                    for tl in s_tools if isinstance(tl, dict)
                )
                has_verify = any(
                    task_todolist._VERIFY_TOOL_RE.search(" ".join(str(tl.get(k) or "") for k in ("kind", "name", "label", "cmd", "path")))
                    for tl in s_tools if isinstance(tl, dict)
                )
                for tl in reversed(s_tools):
                    if isinstance(tl, dict):
                        lbl = str(tl.get("label") or tl.get("cmd") or tl.get("path") or tl.get("name") or "").strip()
                        if lbl:
                            latest_tool_note = lbl[:42]
                            break
                if tot_ti >= 3:
                    inferred_active_idx = (tot_ti - 1) if (has_verify or (has_edit and len(stream_text) >= 180)) else (1 if (has_edit or len(s_tools) >= 3) else 0)
                elif tot_ti == 2:
                    inferred_active_idx = 1 if (has_edit or has_verify or len(s_tools) >= 2) else 0

            for idx, it in enumerate(t_items[:8]):
                st_raw = str(it.get("status") or "pending").lower()
                st_m = {"done": "done", "skipped": "done", "in_progress": "running", "failed": "blocked"}.get(st_raw, "queued")
                if t_status == "done" and st_m != "blocked":
                    st_m = "done"
                elif t_status == "running" and inferred_active_idx >= 0 and int(it.get("stage") or 0) == t_stage:
                    if idx < inferred_active_idx:
                        st_m = "done"
                    elif idx == inferred_active_idx:
                        st_m = "running"
                note_meta = str(it.get("note") or "").strip()[:32]
                if st_m == "running" and latest_tool_note and not note_meta:
                    note_meta = latest_tool_note
                milestones.append(
                    {
                        "index": idx + 1,
                        "total": tot_ti,
                        "title": str(it.get("title") or "")[:120],
                        "status": st_m,
                        "meta": note_meta or ("执行中" if st_m == "running" else ("待推进" if st_m == "queued" else "")),
                    }
                )
            if not live_steps:
                live_steps = list(milestones)
                step_source = "todolist"
                raw_step_count = max(raw_step_count, tot_ti)
    except Exception:
        pass

    # 3. Persisted steps / deliveries
    step_rows = rows(db, "SELECT stage, output, agent, created FROM steps WHERE task=? ORDER BY created DESC LIMIT 4", (tid,))
    step_outputs = [str(sr.get("output") or "").strip() for sr in step_rows if str(sr.get("output") or "").strip()]
    delivery_body = ""
    delivery_created = 0
    try:
        d_row = one(db, "SELECT body, created FROM deliveries WHERE task=? ORDER BY created DESC LIMIT 1", (tid,))
        if d_row and str(d_row.get("body") or "").strip():
            delivery_body = str(d_row["body"]).strip()
            delivery_created = int(d_row.get("created") or 0)
    except Exception:
        pass

    # 4. Code diff stats & universal workbench basic info (attachments, artifacts, turn_changes)
    turn_changes_list: list[dict[str, Any]] = []
    turn_diff_lines: list[dict[str, Any]] = []
    try:
        from . import code_changes
        turn_changes_list = code_changes.list_task_turn_changes(db, tid)
    except Exception:
        turn_changes_list = []
    try:
        cc = one(
            db,
            "SELECT files_count AS fcnt, added AS adds, removed AS dels, summary_json FROM task_turn_changes WHERE task=? ORDER BY round DESC LIMIT 1",
            (tid,),
        )
        if cc:
            cc_sum = ss.json_loads(cc.get("summary_json"), {})
            files_changed, additions, deletions = _effective_turn_diff_stats(
                cc_sum, int(cc.get("fcnt") or 0), int(cc.get("adds") or 0), int(cc.get("dels") or 0)
            )
            turn_diff_lines = _extract_clean_diff_lines(cc_sum, limit=6)
    except Exception:
        pass
    if files_changed == 0 and (live_tool_files or live_tool_adds or live_tool_dels):
        files_changed = max(len(live_tool_files), 1 if (live_tool_adds or live_tool_dels) else 0)
        additions = live_tool_adds
        deletions = live_tool_dels

    user_attachments: list[dict[str, Any]] = []
    try:
        from . import uploads
        user_attachments = uploads.attachments_map(db).get(tid, [])
    except Exception:
        user_attachments = []

    task_artifacts: list[dict[str, Any]] = []
    workspace_dir = ""
    if store_root is not None:
        try:
            from . import artifacts
            task_artifacts = artifacts.list_task_artifacts(db, store_root, tid, include_abs=True)
            workspace_dir = str(artifacts.task_workspace(store_root, str(trow.get("line") or ""), tid, create=False))
        except Exception:
            task_artifacts = []
            workspace_dir = ""

    if not stream_lines:
        if turn_diff_lines:
            stream_lines.extend(turn_diff_lines)
        else:
            try:
                ev_rows = rows(
                    db,
                    "SELECT kind, body, created FROM events WHERE task=? AND kind IN ('start','step','done','error','rejected') ORDER BY id DESC LIMIT 6",
                    (tid,),
                )
                for ev in reversed(ev_rows):
                    ev_txt = _strip_md_plain(str(ev.get("body") or ""), preserve_code=False, first_line_only=True, max_len=200)
                    if ev_txt and not _is_md_noise_log_line(ev_txt):
                        stream_lines.append({"kind": "error" if ev.get("kind") in ("error", "rejected") else "log", "text": ev_txt})
            except Exception:
                pass
        if not stream_lines and t_status != "done" and step_outputs:
            for ln in step_outputs[0].splitlines()[:12]:
                if _is_md_noise_log_line(ln):
                    continue
                cl = _strip_md_plain(ln, preserve_code=False, first_line_only=True, max_len=260)
                if cl:
                    stream_lines.append({"kind": "step", "text": cl})
                    if len(stream_lines) >= 6:
                        break

    idle_sec = stream_age_sec if stream_age_sec is not None else max(0, cur_ts - t_updated)
    done_ms = sum(1 for ms in milestones if ms.get("status") == "done")
    total_ms = len(milestones)
    active_ms = next((ms for ms in milestones if ms.get("status") in ("running", "blocked")), None)

    if t_status == "blocked":
        health_code = "blocked"
        health_label = "进度受阻"
        health_detail = t_reason or "执行受阻，需要人工介入或重试"
    elif t_status == "done":
        health_code = "done"
        health_label = "已完成"
        bits = [f"耗时 {elapsed_text}"] if elapsed_text else []
        if total_ms:
            bits.append(f"完成 {done_ms}/{total_ms} 步")
        if files_changed > 0:
            bits.append(f"改动 {files_changed} 文件 +{additions} -{deletions}")
        health_detail = " · ".join(bits) or "已完成交付"
    elif t_status == "waiting":
        health_code = "waiting"
        health_label = "等待确认" if t_reason in ("plan_confirm", "agent_question") else "等待中"
        health_detail = "等待你确认方案或回答问题" if t_reason in ("plan_confirm", "agent_question") else (t_reason or "排队等待中")
    else:
        is_slow = (idle_sec >= 150 and elapsed_sec >= 180) or (not live_active and idle_sec >= 120)
        health_code = "slow" if is_slow else "normal"
        health_label = "长时间无新动态" if is_slow else ("排队中" if t_status == "queued" else "进度正常")
        bits = [f"已运行 {elapsed_text}"] if elapsed_text else []
        bits.append(_fmt_idle_zh(idle_sec))
        if total_ms:
            bits.append(f"{done_ms}/{total_ms} 步")
        elif raw_step_count > 0:
            bits.append(f"已执行 {raw_step_count} 步工具")
        health_detail = " · ".join(bits)

    if t_status == "done":
        progress_summary = f"已完成全部 {done_ms}/{total_ms} 步" if total_ms else "任务已完成交付"
    elif t_status == "blocked":
        progress_summary = f"执行受阻：{t_reason or '等待处理'}"
    elif active_ms:
        progress_summary = f"正在推进「{active_ms['title']}」" + (f" · {active_ms['meta']}" if active_ms.get("meta") and active_ms["meta"] not in ("执行中", "running") else "")
    elif stream_status_line and not _is_raw_log_line(stream_status_line):
        progress_summary = stream_status_line[:180]
    elif thinking_snippet:
        progress_summary = thinking_snippet
    else:
        progress_summary = f"正在由 {runner_lbl} 推进「{phase_name}」"

    result_title = "交付正文" if t_status == "done" else "实时输出"
    if t_status == "done":
        result_summary = delivery_body or (step_outputs[0] if step_outputs else "")
        if len(result_summary) > 60000:
            result_summary = result_summary[:60000].rstrip() + "\n\n…"
    else:
        result_summary = stream_text[-4800:] if stream_text else (step_outputs[0][:1600] if step_outputs else "")

    can_upgrade_verify = bool(
        t_status in ("running", "queued", "waiting")
        and len(phases) <= 1
        and t_flow not in ("archive", "quick")
    )

    user_prompt = str(trow.get("body") or trow.get("title") or "").strip()

    return {
        "task_id": tid,
        "matter_id": str(matter_id or ""),
        "status": t_status,
        "node_status": nd_status,
        "runner": runner_lbl,
        "raw_agent": t_agent,
        "flow": t_flow,
        "phases": phases,
        "stage": t_stage,
        "phase_name": phase_name,
        "dispatch": dispatch_info,
        "can_upgrade_verify": can_upgrade_verify,
        "stream_url": f"/api/task/{tid}/stream",
        "live_active": live_active,
        "elapsed_text": elapsed_text,
        "worked_sec": elapsed_sec,
        "cmd_label": cmd_label or f"$ {runner_lbl.lower()} run {tid[:8]}",
        "health": {
            "code": health_code,
            "label": health_label,
            "detail": health_detail,
            "idle_seconds": idle_sec,
            "elapsed_seconds": elapsed_sec,
        },
        "progress_summary": progress_summary,
        "todolist": todo_snapshot,
        "milestones": milestones,
        "step_source": step_source,
        "live_steps": live_steps,
        "stream_lines": stream_lines,
        "stream_text": stream_text[-4800:] if stream_text else "",
        "thinking_snippet": thinking_snippet,
        "diff_summary": {"files": files_changed, "additions": additions, "deletions": deletions},
        "result_title": result_title,
        "result_summary": result_summary,
        "raw_step_count": max(raw_step_count, len(live_steps)),
        "updated_at": t_updated,
        "delivery_created": delivery_created or (t_updated if t_status == "done" else 0),
        "user_prompt": user_prompt,
        "user_attachments": user_attachments,
        "artifacts": task_artifacts,
        "turn_changes": turn_changes_list,
        "workspace_dir": workspace_dir,
    }


def control_node(
    db,
    matter_id: str,
    node_id: str,
    op: str,
    *,
    note: str = "",
) -> dict[str, Any]:
    """Pause, resume, retry, or unblock a DAG node (propagating to linked task & waking downstream)."""
    mid = str(matter_id or "").strip()
    nid = str(node_id or "").strip()
    clean_op = str(op or "").strip().lower()
    if clean_op not in ("pause", "resume", "retry", "unblock", "complete"):
        raise Problem(f"不支持的节点操作：{clean_op}")
    nd = ss.hydrate_node(one(db, "SELECT * FROM bot_task_nodes WHERE matter_id=? AND id=?", (mid, nid)))
    if not nd:
        raise Problem("未找到对应任务节点", 404)

    stamp = now()
    woken_downstream: list[str] = []
    linked_tid = str(nd.get("linked_task_id") or "").strip()
    if linked_tid:
        from .store import requires_manual_acp_recovery
        linked = db.execute("SELECT status,stage,reason FROM tasks WHERE id=?", (linked_tid,)).fetchone()
        if linked and (
            (linked["status"] == "blocked" and requires_manual_acp_recovery(linked["reason"]))
            or (nd.get("status") == "blocked" and requires_manual_acp_recovery(nd.get("error_summary")))
        ):
            raise Problem("ACP 受阻节点必须从带阶段及版本校验的任务恢复/停止入口处理；不可通过旧节点控制放行下游", 409)

    if clean_op == "pause":
        next_status = "paused"
        next_err = nd["error_summary"]
        next_prog = note or "已由用户手动暂停"
        if linked_tid:
            pause_reason = note or "已手动停止"
            db.execute(
                "UPDATE tasks SET status='paused', reason=?, wake=0, lease='', expires=0, tries=0, updated=? WHERE id=?",
                (pause_reason, stamp, linked_tid),
            )
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (linked_tid, "pause", pause_reason, stamp),
            )
            try:
                from . import stream_bus
                stream_bus.publish(linked_tid, "done", {"tid": linked_tid, "status": "paused"})
            except Exception:
                pass
    elif clean_op in ("resume", "retry"):
        next_status = "running"
        next_err = ""
        next_prog = note or ("重试执行中…" if clean_op == "retry" else "已恢复执行…")
        if linked_tid:
            db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + linked_tid, "takeover:" + linked_tid))
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (linked_tid, "resume", note or f"节点控制触发 {clean_op}（{nd.get('slug') or nid}）", stamp),
            )
            db.execute(
                "UPDATE tasks SET status='queued', lease='', tries=0, wake=0, reason='', updated=? WHERE id=?",
                (stamp, linked_tid),
            )
    elif clean_op == "complete":
        next_status = "done"
        next_err = ""
        next_prog = note or "已完成"
        if linked_tid:
            db.execute("UPDATE tasks SET status='done', reason='', updated=? WHERE id=?", (stamp, linked_tid))
    else:  # unblock
        next_status = "running"
        next_err = ""
        next_prog = note or "已解除阻塞，继续推进…"
        if linked_tid:
            db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + linked_tid, "takeover:" + linked_tid))
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (linked_tid, "resume", note or f"节点解阻放行（{nd.get('slug') or nid}）", stamp),
            )
            db.execute(
                "UPDATE tasks SET status='queued', lease='', tries=0, wake=0, reason='', updated=? WHERE id=?",
                (stamp, linked_tid),
            )
        # Wake direct waiting downstream nodes whose other dependencies are done/running
        down_ids = [
            str(r["dst_node_id"])
            for r in rows(db, "SELECT dst_node_id FROM bot_task_edges WHERE matter_id=? AND src_node_id=?", (mid, nid))
        ]
        for did in down_ids:
            drow = one(db, "SELECT id, status FROM bot_task_nodes WHERE matter_id=? AND id=?", (mid, did))
            if drow and drow["status"] == "waiting":
                # Check if any OTHER upstream node is blocked/failed
                bad_up = one(
                    db,
                    """SELECT 1 FROM bot_task_edges e
                       JOIN bot_task_nodes n ON n.id = e.src_node_id
                       WHERE e.matter_id=? AND e.dst_node_id=? AND n.id != ? AND n.status IN ('blocked','failed')
                       LIMIT 1""",
                    (mid, did, nid),
                )
                if not bad_up:
                    db.execute(
                        "UPDATE bot_task_nodes SET status='running', progress_text=?, updated_at=? WHERE id=?",
                        ("上游已解阻，已唤醒推进", stamp, did),
                    )
                    woken_downstream.append(did)

    finished_at = stamp if next_status == "done" else int(nd.get("finished_at") or 0)
    db.execute(
        """UPDATE bot_task_nodes
           SET status=?, error_summary=?, progress_text=?, finished_at=?, updated_at=?
           WHERE id=?""",
        (next_status, next_err, next_prog[:120], finished_at, stamp, nid),
    )

    # Refresh parent matter sub_bucket (if no blocked nodes left -> tracking/running)
    blocked_cnt_row = one(
        db,
        "SELECT COUNT(*) AS c FROM bot_task_nodes WHERE matter_id=? AND status='blocked'",
        (mid,),
    )
    blocked_cnt = int(blocked_cnt_row["c"] or 0) if blocked_cnt_row else 0
    done_cnt_row = one(
        db,
        "SELECT COUNT(*) AS c FROM bot_task_nodes WHERE matter_id=? AND status='done'",
        (mid,),
    )
    total_cnt_row = one(db, "SELECT COUNT(*) AS c FROM bot_task_nodes WHERE matter_id=?", (mid,))
    done_cnt = int(done_cnt_row["c"] or 0) if done_cnt_row else 0
    total_cnt = int(total_cnt_row["c"] or 0) if total_cnt_row else 0
    if total_cnt >= 2:
        new_sub = "blocked" if blocked_cnt > 0 else "running"
        db.execute(
            "UPDATE bot_matters SET sub_bucket=?, one_line_meta=?, updated_at=? WHERE id=? AND bucket='tracking'",
            (new_sub, f"{done_cnt}/{total_cnt}", stamp, mid),
        )

    graph = get_graph(db, mid, focus_node_id=nid)
    publish_graph_event(
        mid,
        {
            "type": "node_update",
            "matter_id": mid,
            "node_id": nid,
            "status": next_status,
            "woken_downstream": woken_downstream,
            "stats": graph["stats"],
            "ts": stamp,
        },
    )
    return {
        "ok": True,
        "node": ss.hydrate_node(one(db, "SELECT * FROM bot_task_nodes WHERE id=?", (nid,))),
        "woken_downstream": woken_downstream,
        "graph": graph,
    }
