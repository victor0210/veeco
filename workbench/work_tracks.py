"""Smart Work Tracking & Unfinished Radar Layer on top of tasks & agent_threads.

Additive-only SQLite tables (`work_tracks`, `work_track_items`) with:
- Automatic detection & periodic extraction for new sessions (`created >= radar_since_ts`)
  without backfilling historical sessions
- Unfinished-only management: `waiting_me` | `active` | `hold` | `waiting_ext`,
  with auto-closure on completion (`done`) and user `cancelled` tombstones
- Zero-cost local Resume & subtask draft extraction reusing `turn_distill`
- Checklist subtasks + 1-click split/link to child sessions (2-level max, cycle-safe, same org-line)
- Optimistic locking (`revision`), idempotent enable, and safe cascade cleanup on entity delete.
"""
from __future__ import annotations

import json
import re
import secrets
import sqlite3
from typing import Any

from . import artifacts, store, task_todolist, turn_distill
from .store import Problem, now, one, rows

SCHEMA = """
CREATE TABLE IF NOT EXISTS work_tracks (
  id TEXT PRIMARY KEY,
  entity_kind TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  line TEXT NOT NULL DEFAULT '',
  track_state TEXT NOT NULL DEFAULT 'active',
  progress_summary TEXT NOT NULL DEFAULT '',
  next_action TEXT NOT NULL DEFAULT '',
  summary_source TEXT NOT NULL DEFAULT 'manual',
  summary_turn_ref INTEGER NOT NULL DEFAULT 0,
  anchors_json TEXT NOT NULL DEFAULT '[]',
  parent_track_id TEXT NOT NULL DEFAULT '',
  snooze_until INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT 'manual',
  user_override INTEGER NOT NULL DEFAULT 0,
  override_turn_ref INTEGER NOT NULL DEFAULT 0,
  confidence INTEGER NOT NULL DEFAULT 100,
  auto_reason TEXT NOT NULL DEFAULT '',
  last_extracted_at INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  closed_at INTEGER NOT NULL DEFAULT 0,
  UNIQUE(entity_kind, entity_id)
);
CREATE INDEX IF NOT EXISTS idx_work_tracks_line_state ON work_tracks(line, track_state, updated DESC);
CREATE INDEX IF NOT EXISTS idx_work_tracks_parent ON work_tracks(parent_track_id);

CREATE TABLE IF NOT EXISTS work_track_items (
  id TEXT PRIMARY KEY,
  track_id TEXT NOT NULL REFERENCES work_tracks(id) ON DELETE CASCADE,
  line TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  sort_order INTEGER NOT NULL DEFAULT 0,
  linked_kind TEXT NOT NULL DEFAULT '',
  linked_id TEXT NOT NULL DEFAULT '',
  source_turn_ref INTEGER NOT NULL DEFAULT 0,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  done_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_work_track_items_track ON work_track_items(track_id, sort_order ASC, created ASC);
CREATE INDEX IF NOT EXISTS idx_work_track_items_linked ON work_track_items(linked_kind, linked_id);
"""

RADAR_SINCE_META_KEY = "work_tracks:radar_since_ts"
RADAR_LAST_SWEEP_META_KEY = "work_tracks:radar_last_sweep_at"
RADAR_DISMISSED_PREFIX = "work_tracks:dismissed:"
RADAR_SWEEP_INTERVAL_SEC = 300
FORGOTTEN_WAITING_ME_SEC = 4 * 3600
FORGOTTEN_ACTIVE_SEC = 24 * 3600
MAX_TRACK_AUTO_CONTINUES = 1
TRACK_AUTO_CONTINUE_PREFIX = "【未竟事项自审已自动续做】"

VALID_ENTITY_KINDS = frozenset({"task", "thread"})
VALID_LINKED_KINDS = frozenset({"task", "thread", "candidate"})
VALID_TRACK_STATES = frozenset({"waiting_me", "active", "hold", "waiting_ext", "done", "cancelled"})
OPEN_TRACK_STATES = frozenset({"waiting_me", "active", "hold", "waiting_ext"})
ACTIONABLE_TRACK_STATES = frozenset({"waiting_me", "active"})
HOLD_TRACK_STATES = frozenset({"hold", "waiting_ext"})
CLOSED_TRACK_STATES = frozenset({"done", "cancelled"})
VALID_ITEM_STATUSES = frozenset({"todo", "doing", "waiting", "done", "dropped"})
STATE_ORDER = {
    "waiting_me": 0,
    "active": 1,
    "hold": 2,
    "waiting_ext": 3,
    "done": 4,
    "cancelled": 5,
}

_WAITING_ME_CUE_RE = re.compile(
    r"(?:接下来你怎么选|你希望怎么|(?<![不无免勿别])请确认|二选一|三选一|选\s*1|回复\s*1|请告知|(?<![不无免勿别])待拍板|请提供|(?<![不无免勿别])需确认|先做哪|怎么推进|由你拍板|是否直接|你觉得哪|(?<![不无免勿别])(?<!不)需要你(?:确认|拍板|提供|登录|扫码)|优先推进哪|推进哪一|先推进哪|哪一项)",
    re.IGNORECASE,
)
_OPEN_WORK_CUE_RE = re.compile(
    r"(?:下一步|待办|待处理|待跟进|待确认|未完成|尚未|还没|后续(?:可以|需要|计划|推进|优化|改进|补充)|Phase\s*[2-9]|接下来(?:可以|需要|建议|准备)|建议(?:补充|顺手|同步)|强烈建议|非常建议|可选改进|-\s*\[\s\]|TODO|FIXME)",
    re.IGNORECASE,
)
_ASST_DONE_CUE_RE = re.compile(
    r"(?:已(?:全部)?完成|已完整落地|已修复并验证|已上线|已提交|全部通过|全过|实跑通过|均已通过|已通过验证|已解决|已闭环|已搞定|已处理完毕|已发送成功|已删除完成|均已归属)",
    re.IGNORECASE,
)
_USER_DONE_CUE_RE = re.compile(
    r"^\s*(?:搞定了|完成了|可以了|没问题了|结束了|好了谢谢|谢谢搞定了|不用管了|先这样吧|已经解决了|已解决|done|all good|lgtm|thanks[!！。.]*)\s*[!！。.~～]*$",
    re.IGNORECASE,
)
_USER_CANCEL_CUE_RE = re.compile(
    r"(?:取消(?:这个|该|吧|掉|了)|不做了|不用做了|算了(?:吧|作废|不用)|作废吧|先取消|放弃这个)",
    re.IGNORECASE,
)
_USER_HOLD_CUE_RE = re.compile(
    r"(?:先\s*hold|hold\s*一下|暂缓|先搁置|搁置一下|先放一放|回头再说|过几天再|以后再说|先暂停跟进)",
    re.IGNORECASE,
)
_TRIVIAL_PROMPT_RE = re.compile(
    r"^\s*(?:你好|您好|hi|hello|hey|在吗|在不在|测试|test|ping|123|ok|好的|谢谢|thanks|今天天气|现在几点|查一下天气|几点了|帮我算一下|翻译一下)\s*[?？!！。.~～]*$",
    re.IGNORECASE,
)
_COMPLETED_FACT_BULLET_RE = re.compile(
    r"(?:"
    r"^(?:审计留痕|代码依据|数据库核验|验证结果|验证证据|复核结果|排查结论|根因(?:分析)?|改动文件|变更说明|执行结果|核验结果|影响范围|已做修改)\s*[：:]"
    r"|(?:已(?:新增|写入|完成|修复|更新|提交|归属|通过|验证|上线|生成|处理|落实|补齐|清理|合入|部署)|均已(?:归属|完成|更新|修复))"
    r")",
    re.IGNORECASE,
)
_EXTERNAL_WAIT_RE = re.compile(
    r"(?:"
    r"请(?:[\u4e00-\u9fa5]{2,4}|同事|管理员|业务方|客户|对方|运营|BD|测试同学)(?:刷新|确认|复核|核对|查看|提供|审批|处理|验收|测试|反馈)"
    r"|等待(?:对方|同事|客户|管理员|业务方|审批|外部|刷新|生效|回复|同步)"
    r"|待(?:对方|外部|同事|管理员|客户|业务方)"
    r"|快照刷新后(?:复核|确认|查看)"
    r"|未登录生产(?:前端|后台)账号"
    r"|由(?:对方|同事|管理员|客户)(?:确认|处理|操作)"
    r")",
    re.IGNORECASE,
)
_FOLLOWUP_REC_LINE_RE = re.compile(
    r"^\s*(?:[-*•]|\d+[.、)])\s+(?:\*{1,2})?"
    r"(可选改进|建议补充|强烈建议|非常建议|非常应该补充|顺手(?:补充|优化|修复)|后续(?:优化|改进|补充|建议)|遗漏(?:项|补充)|待验证事项|待跟进事项)"
    r"(?:\*{1,2})?\s*[：:]\s*(.+)$",
    re.IGNORECASE,
)
_STRONG_RECOMMEND_CUE_RE = re.compile(
    r"(?:强烈建议|非常建议|非常应该|建议补充|建议顺手|建议同步|顺手(?:补充|补齐|优化|修复)|还需(?:补齐|补充|修复)|遗漏|待补齐|应补充|有必要补充|未完成|尚需)",
    re.IGNORECASE,
)
_OPTIONAL_DEFER_CUE_RE = re.compile(
    r"(?:可选改进|可单开|如果后续需要|若希望后续|供参考|也可考虑|非必须|锦上添花)",
    re.IGNORECASE,
)
_MULTI_CHOICE_IN_LINE_RE = re.compile(
    r"(?:，\s*或在.{2,36}(?:增加|新增|改成|改为|采用|提供)|二选一|三选一|两种方案|三种方案|方案\s*[AB12].{0,24}方案\s*[AB12])",
    re.IGNORECASE,
)
_PROD_OR_DEPLOY_RE = re.compile(
    r"(?:生产库|生产环境|生产前端|生产后台|生产账号|正式发布|上线部署|npm\s+run\s+deploy|git\s+push|发版|合入\s*master|merge\s+into\s+master)",
    re.IGNORECASE,
)
_ACTIONABLE_LOCAL_WORK_RE = re.compile(
    r"(?:修复|补齐|补充|新增|增加|优化|完善|重构|改造|清理|移除|对齐|校验|加单测|补测试|单测|回归测试|更新文档|实现|落盘|同步更新|拦截|保护|兜底|检查|接入|打点|埋点|(?:编写|修改|更新|验证|回滚)脚本|(?:提示|空态)文案|\b(?:lint|test|fix|add|update|refactor|improve)\b)",
    re.IGNORECASE,
)
_CONDITIONAL_NOOP_TIP_RE = re.compile(
    r"(?:"
    r"(?:若要|如需|如果想|若想)在?(?:真机|手机|iPhone|iPad|模拟器|桌面|浏览器).{0,40}(?:查看|预览|体验)"
    r"|Xcode\s*连线.{0,24}即可"
    r"|无需(?:你|任何|手动|手点|额外)?操作"
    r"|什么都不用(?:操作|做|点)"
    r"|已自动生效[。！!.]*$"
    r")",
    re.IGNORECASE,
)
_EXPLICIT_NOOP_CLOSURE_RE = re.compile(
    r"(?:你现在什么都不用(?:操作|做)|无需(?:你)?(?:做)?任何操作|不需要你(?:做)?任何操作|已全部完成并闭环)",
    re.IGNORECASE,
)


def ensure_schema_columns(db) -> None:
    """Backward-compatible additive columns on `work_tracks` (stays v5-compatible)."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(work_tracks)").fetchall()}
    additions = (
        ("origin", "TEXT NOT NULL DEFAULT 'manual'"),
        ("user_override", "INTEGER NOT NULL DEFAULT 0"),
        ("override_turn_ref", "INTEGER NOT NULL DEFAULT 0"),
        ("confidence", "INTEGER NOT NULL DEFAULT 100"),
        ("auto_reason", "TEXT NOT NULL DEFAULT ''"),
        ("last_extracted_at", "INTEGER NOT NULL DEFAULT 0"),
    )
    for col_name, col_def in additions:
        if col_name not in cols:
            db.execute(f"ALTER TABLE work_tracks ADD COLUMN {col_name} {col_def}")
    db.execute(
        "INSERT OR IGNORE INTO meta(key, value) VALUES(?, ?)",
        (RADAR_SINCE_META_KEY, str(now())),
    )


def get_radar_since_ts(db) -> int:
    row = db.execute("SELECT value FROM meta WHERE key=?", (RADAR_SINCE_META_KEY,)).fetchone()
    if row and str(row["value"] or "").isdigit():
        return int(row["value"])
    ts = now()
    try:
        db.execute("INSERT OR IGNORE INTO meta(key, value) VALUES(?, ?)", (RADAR_SINCE_META_KEY, str(ts)))
    except Exception:
        pass
    return ts


def get_radar_status(db) -> dict[str, Any]:
    since_ts = get_radar_since_ts(db)
    sweep_row = db.execute("SELECT value FROM meta WHERE key=?", (RADAR_LAST_SWEEP_META_KEY,)).fetchone()
    last_sweep_at = int(sweep_row["value"]) if sweep_row and str(sweep_row["value"] or "").isdigit() else 0
    counts = {
        "waiting_me": 0,
        "active": 0,
        "hold": 0,
        "waiting_ext": 0,
        "done": 0,
        "cancelled": 0,
        "open": 0,
        "actionable": 0,
        "paused": 0,
        "closed": 0,
        "auto_open": 0,
    }
    for r in rows(db, "SELECT track_state, origin FROM work_tracks"):
        st = str(r.get("track_state") or "active")
        if st in counts:
            counts[st] += 1
        if st in OPEN_TRACK_STATES:
            counts["open"] += 1
            if str(r.get("origin") or "manual") == "auto":
                counts["auto_open"] += 1
        if st in ACTIONABLE_TRACK_STATES:
            counts["actionable"] += 1
        elif st in HOLD_TRACK_STATES:
            counts["paused"] += 1
        elif st in CLOSED_TRACK_STATES:
            counts["closed"] += 1
    return {
        "enabled": True,
        "since_ts": since_ts,
        "last_sweep_at": last_sweep_at,
        "sweep_interval_sec": RADAR_SWEEP_INTERVAL_SEC,
        "counts": counts,
    }


def _dismissed_key(entity_kind: str, entity_id: str) -> str:
    return f"{RADAR_DISMISSED_PREFIX}{entity_kind}:{entity_id}"


def _is_dismissed(db, entity_kind: str, entity_id: str) -> bool:
    r = db.execute("SELECT 1 FROM meta WHERE key=?", (_dismissed_key(entity_kind, entity_id),)).fetchone()
    return bool(r)


def _compute_forgotten(state: str, last_activity_at: int, *, cur_ts: int) -> tuple[int, bool]:
    idle_sec = max(0, cur_ts - int(last_activity_at or 0)) if last_activity_at else 0
    if state == "waiting_me" and idle_sec >= FORGOTTEN_WAITING_ME_SEC:
        return idle_sec, True
    if state == "active" and idle_sec >= FORGOTTEN_ACTIVE_SEC:
        return idle_sec, True
    return idle_sec, False


def _new_track_id() -> str:
    return "trk_" + secrets.token_hex(6)


def _new_item_id() -> str:
    return "wti_" + secrets.token_hex(6)


def _clean_text(val: Any, max_len: int) -> str:
    s = re.sub(r"\s+", " ", str(val or "")).strip()
    if len(s) > max_len:
        s = s[:max_len].rstrip()
    return s


def _parse_anchors(raw: Any) -> list[dict[str, str]]:
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw or "[]")
        except (ValueError, TypeError):
            parsed = []
    elif isinstance(raw, list):
        parsed = raw
    else:
        parsed = []
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for it in parsed:
        if not isinstance(it, dict):
            continue
        kind = str(it.get("kind") or "turn").strip().lower()
        if kind not in ("turn", "artifact", "note"):
            kind = "turn"
        ref = str(it.get("ref") or "").strip()[:160]
        label = _clean_text(it.get("label") or ref, 80)
        if not ref or not label:
            continue
        key = (kind, ref)
        if key in seen:
            continue
        seen.add(key)
        aid = str(it.get("id") or f"anc_{secrets.token_hex(4)}").strip()[:40]
        out.append({"id": aid, "kind": kind, "ref": ref, "label": label})
        if len(out) >= 12:
            break
    return out


def _validate_entity_kind(kind: Any) -> str:
    k = str(kind or "").strip().lower()
    if k not in VALID_ENTITY_KINDS:
        raise Problem("仅支持追踪任务或对话会话", 400)
    return k


def _validate_track_state(state: Any, *, default: str = "active") -> str:
    s = str(state or "").strip().lower()
    if not s:
        return default
    if s not in VALID_TRACK_STATES:
        raise Problem("无效的跟进状态", 400)
    return s


def _validate_item_status(status: Any, *, default: str = "todo") -> str:
    s = str(status or "").strip().lower()
    if not s:
        return default
    if s not in VALID_ITEM_STATUSES:
        raise Problem("无效的子任务状态", 400)
    return s


def _resolve_host(db, entity_kind: str, entity_id: str) -> dict[str, Any]:
    kind = _validate_entity_kind(entity_kind)
    eid = str(entity_id or "").strip()
    if not eid:
        raise Problem("缺少追踪对象 ID", 400)
    if kind == "task":
        row = db.execute(
            """SELECT t.id, t.line, t.status, t.updated, t.created, t.reason, c.title, c.body, c.flow, c.agent, c.target
               FROM tasks t JOIN candidates c ON c.id = t.id WHERE t.id = ?""",
            (eid,),
        ).fetchone()
        if not row:
            raise Problem("任务不存在或已删除", 404)
        d = dict(row)
        tinfo = store.resolve_task_titles(db, [d]).get(eid)
        if tinfo:
            d["title"] = tinfo["session_title"]
            d["current_title"] = tinfo["current_title"]
        else:
            d["current_title"] = d["title"]
        arch = db.execute("SELECT value FROM meta WHERE key=?", (f"archive:task:{eid}",)).fetchone()
        d["archived_at"] = int(arch["value"]) if arch and str(arch["value"]).isdigit() else 0
        d["entity_kind"] = "task"
        return d

    row = db.execute(
        "SELECT id, line, title, created, updated FROM agent_threads WHERE id = ?",
        (eid,),
    ).fetchone()
    if not row:
        raise Problem("对话会话不存在或已删除", 404)
    d = dict(row)
    arch = db.execute("SELECT value FROM meta WHERE key=?", (f"archive:thread:{eid}",)).fetchone()
    d["archived_at"] = int(arch["value"]) if arch and str(arch["value"]).isdigit() else 0
    d["status"] = "thread"
    d["current_title"] = d["title"]
    d["entity_kind"] = "thread"
    return d


def _latest_turn_ref(db, entity_kind: str, entity_id: str) -> int:
    if entity_kind == "task":
        r = db.execute(
            "SELECT MAX(id) AS mx FROM events WHERE task=? AND kind IN ('turn_assistant','delivered','turn_user')",
            (entity_id,),
        ).fetchone()
        return int(r["mx"] or 0) if r else 0
    r = db.execute(
        "SELECT MAX(rowid) AS mx FROM agent_messages WHERE thread=?",
        (entity_id,),
    ).fetchone()
    return int(r["mx"] or 0) if r else 0


def _batch_latest_turn_refs(db, task_ids: list[str], thread_ids: list[str]) -> dict[tuple[str, str], int]:
    out: dict[tuple[str, str], int] = {}
    if task_ids:
        ph = ",".join("?" for _ in task_ids)
        for r in rows(
            db,
            f"SELECT task, MAX(id) AS mx FROM events WHERE task IN ({ph}) AND kind IN ('turn_assistant','delivered','turn_user') GROUP BY task",
            tuple(task_ids),
        ):
            out[("task", str(r["task"]))] = int(r["mx"] or 0)
    if thread_ids:
        ph = ",".join("?" for _ in thread_ids)
        for r in rows(
            db,
            f"SELECT thread, MAX(rowid) AS mx FROM agent_messages WHERE thread IN ({ph}) GROUP BY thread",
            tuple(thread_ids),
        ):
            out[("thread", str(r["thread"]))] = int(r["mx"] or 0)
    return out


def _batch_host_titles(db, pairs: list[tuple[str, str]]) -> dict[tuple[str, str], dict[str, Any]]:
    out: dict[tuple[str, str], dict[str, Any]] = {}
    task_ids = sorted({eid for k, eid in pairs if k in ("task", "candidate") and eid})
    thread_ids = sorted({eid for k, eid in pairs if k == "thread" and eid})

    if task_ids:
        ph = ",".join("?" for _ in task_ids)
        t_rows = rows(
            db,
            f"""SELECT t.id, t.line, t.status, t.updated, t.created, c.title, c.body
                FROM tasks t JOIN candidates c ON c.id = t.id WHERE t.id IN ({ph})""",
            tuple(task_ids),
        )
        tinfo = store.resolve_task_titles(db, t_rows) if t_rows else {}
        seen_t = set()
        for r in t_rows:
            tid = str(r["id"])
            seen_t.add(tid)
            ti = tinfo.get(tid)
            title = ti["session_title"] if ti else r["title"]
            info = {
                "kind": "task",
                "id": tid,
                "line": r["line"] or "",
                "title": title,
                "status": r["status"] or "queued",
                "updated": int(r["updated"] or 0),
            }
            out[("task", tid)] = info
            out[("candidate", tid)] = info
        missing_c = [cid for cid in task_ids if cid not in seen_t]
        if missing_c:
            ph2 = ",".join("?" for _ in missing_c)
            for c in rows(
                db,
                f"SELECT id, line, title, status, created FROM candidates WHERE id IN ({ph2})",
                tuple(missing_c),
            ):
                cid = str(c["id"])
                info = {
                    "kind": "candidate",
                    "id": cid,
                    "line": c["line"] or "",
                    "title": c["title"] or "",
                    "status": "candidate_" + str(c["status"] or "pending"),
                    "updated": int(c["created"] or 0),
                }
                out[("candidate", cid)] = info
                out[("task", cid)] = info

    if thread_ids:
        ph = ",".join("?" for _ in thread_ids)
        for th in rows(
            db,
            f"SELECT id, line, title, updated FROM agent_threads WHERE id IN ({ph})",
            tuple(thread_ids),
        ):
            tid = str(th["id"])
            out[("thread", tid)] = {
                "kind": "thread",
                "id": tid,
                "line": th["line"] or "",
                "title": th["title"] or "新会话",
                "status": "thread",
                "updated": int(th["updated"] or 0),
            }
    return out


def _is_stale(summary_turn_ref: int, latest_turn_ref: int) -> bool:
    return bool(latest_turn_ref > 0 and summary_turn_ref > 0 and latest_turn_ref > summary_turn_ref)


def tracks_summary_map(db) -> dict[tuple[str, str], dict[str, Any]]:
    """Lightweight per-entity tracking summary map for `/api/state` snapshot."""
    t_rows = rows(db, "SELECT * FROM work_tracks")
    if not t_rows:
        return {}
    counts: dict[str, tuple[int, int]] = {}
    for r in rows(
        db,
        """SELECT track_id,
                  SUM(CASE WHEN status != 'dropped' THEN 1 ELSE 0 END) AS total_cnt,
                  SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_cnt
           FROM work_track_items GROUP BY track_id""",
    ):
        counts[str(r["track_id"])] = (int(r["total_cnt"] or 0), int(r["done_cnt"] or 0))

    by_id = {str(r["id"]): r for r in t_rows}
    parent_pairs: list[tuple[str, str]] = []
    task_ids: list[str] = []
    thread_ids: list[str] = []
    for r in t_rows:
        if r["entity_kind"] == "task":
            task_ids.append(str(r["entity_id"]))
        elif r["entity_kind"] == "thread":
            thread_ids.append(str(r["entity_id"]))
        pid = str(r.get("parent_track_id") or "")
        if pid and pid in by_id:
            pr = by_id[pid]
            parent_pairs.append((str(pr["entity_kind"]), str(pr["entity_id"])))

    latest_refs = _batch_latest_turn_refs(db, task_ids, thread_ids)
    host_activity: dict[tuple[str, str], int] = {}
    host_statuses: dict[tuple[str, str], str] = {}
    if task_ids:
        ph = ",".join("?" for _ in task_ids)
        for tr in rows(db, f"SELECT id, status, updated FROM tasks WHERE id IN ({ph})", tuple(task_ids)):
            host_activity[("task", str(tr["id"]))] = int(tr["updated"] or 0)
            host_statuses[("task", str(tr["id"]))] = str(tr["status"] or "")
    if thread_ids:
        ph = ",".join("?" for _ in thread_ids)
        for thr in rows(db, f"SELECT id, updated FROM agent_threads WHERE id IN ({ph})", tuple(thread_ids)):
            host_activity[("thread", str(thr["id"]))] = int(thr["updated"] or 0)
            host_statuses[("thread", str(thr["id"]))] = "thread"
    parent_hosts = _batch_host_titles(db, parent_pairs) if parent_pairs else {}
    cur_ts = now()

    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in t_rows:
        tid = str(r["id"])
        ek = str(r["entity_kind"])
        eid = str(r["entity_id"])
        total_cnt, done_cnt = counts.get(tid, (0, 0))
        pid = str(r.get("parent_track_id") or "")
        p_title = ""
        p_kind = ""
        p_eid = ""
        if pid and pid in by_id:
            pr = by_id[pid]
            p_kind = str(pr["entity_kind"])
            p_eid = str(pr["entity_id"])
            phost = parent_hosts.get((p_kind, p_eid))
            if phost:
                p_title = str(phost.get("title") or "")
        latest_ref = latest_refs.get((ek, eid), 0)
        summary_ref = int(r.get("summary_turn_ref") or 0)
        st = str(r.get("track_state") or "active")
        host_st = host_statuses.get((ek, eid), "")
        last_act = max(host_activity.get((ek, eid), 0), int(r.get("updated") or 0))
        idle_sec, is_forgotten = _compute_forgotten(st, last_act, cur_ts=cur_ts)
        # Quantize idle_seconds for /api/state summaries so ETag remains stable across 1.5s-8s polls.
        if not is_forgotten:
            stable_idle_sec = 0
        elif idle_sec >= 86400:
            stable_idle_sec = (idle_sec // 86400) * 86400
        else:
            stable_idle_sec = (idle_sec // 3600) * 3600
        next_act_str = str(r.get("next_action") or "").strip()
        can_self_review = bool(
            ek == "task"
            and st == "active"
            and host_st not in ("running", "queued")
            and (next_act_str or total_cnt > done_cnt)
        )
        out[(ek, eid)] = {
            "id": tid,
            "state": st,
            "host_status": host_st,
            "progress_summary": str(r.get("progress_summary") or ""),
            "next_action": str(r.get("next_action") or ""),
            "subtasks_total": total_cnt,
            "subtasks_done": done_cnt,
            "can_ai_self_review": can_self_review,
            "has_stale_summary": _is_stale(summary_ref, latest_ref),
            "parent_track_id": pid,
            "parent_entity_kind": p_kind,
            "parent_entity_id": p_eid,
            "parent_title": p_title,
            "snooze_until": int(r.get("snooze_until") or 0),
            "origin": str(r.get("origin") or "manual"),
            "user_override": bool(r.get("user_override") or 0),
            "confidence": int(r.get("confidence") if r.get("confidence") is not None else 100),
            "auto_reason": str(r.get("auto_reason") or ""),
            "last_extracted_at": int(r.get("last_extracted_at") or 0),
            "last_activity_at": last_act,
            "idle_seconds": stable_idle_sec,
            "is_forgotten": is_forgotten,
            "revision": int(r.get("revision") or 1),
            "updated": int(r.get("updated") or 0),
            "closed_at": int(r.get("closed_at") or 0),
        }
    return out


def _enrich_track_row(db, row: dict[str, Any], *, host_info: dict[str, Any] | None = None) -> dict[str, Any]:
    tid = str(row["id"])
    ek = str(row["entity_kind"])
    eid = str(row["entity_id"])
    host = host_info or _resolve_host(db, ek, eid)
    raw_items = rows(
        db,
        "SELECT * FROM work_track_items WHERE track_id=? ORDER BY sort_order ASC, created ASC",
        (tid,),
    )
    link_pairs = [
        (str(it["linked_kind"]), str(it["linked_id"]))
        for it in raw_items
        if it.get("linked_kind") and it.get("linked_id")
    ]
    pid = str(row.get("parent_track_id") or "")
    parent_row = None
    if pid:
        prow = db.execute("SELECT id, entity_kind, entity_id, track_state FROM work_tracks WHERE id=?", (pid,)).fetchone()
        if prow:
            parent_row = dict(prow)
            link_pairs.append((str(parent_row["entity_kind"]), str(parent_row["entity_id"])))
    host_map = _batch_host_titles(db, link_pairs) if link_pairs else {}

    items: list[dict[str, Any]] = []
    total_cnt = 0
    done_cnt = 0
    for it in raw_items:
        st = str(it.get("status") or "todo")
        if st != "dropped":
            total_cnt += 1
            if st == "done":
                done_cnt += 1
        lk = str(it.get("linked_kind") or "")
        lid = str(it.get("linked_id") or "")
        linked_obj = None
        if lk and lid:
            linfo = host_map.get((lk, lid))
            if linfo:
                linked_obj = {
                    "kind": linfo["kind"],
                    "id": linfo["id"],
                    "title": linfo["title"],
                    "status": linfo["status"],
                    "updated": linfo["updated"],
                }
        items.append({
            "id": str(it["id"]),
            "track_id": tid,
            "line": str(it.get("line") or row.get("line") or ""),
            "title": str(it.get("title") or ""),
            "note": str(it.get("note") or ""),
            "status": st,
            "sort_order": int(it.get("sort_order") or 0),
            "linked_kind": linked_obj["kind"] if linked_obj else lk,
            "linked_id": linked_obj["id"] if linked_obj else lid,
            "linked": linked_obj,
            "source_turn_ref": int(it.get("source_turn_ref") or 0),
            "created": int(it.get("created") or 0),
            "updated": int(it.get("updated") or 0),
            "done_at": int(it.get("done_at") or 0),
        })

    parent_info = None
    if parent_row:
        phost = host_map.get((str(parent_row["entity_kind"]), str(parent_row["entity_id"])))
        if phost:
            parent_info = {
                "track_id": str(parent_row["id"]),
                "entity_kind": str(parent_row["entity_kind"]),
                "entity_id": str(parent_row["entity_id"]),
                "title": str(phost.get("title") or ""),
                "state": str(parent_row.get("track_state") or "active"),
            }

    latest_ref = _latest_turn_ref(db, ek, eid)
    summary_ref = int(row.get("summary_turn_ref") or 0)
    anchors = _parse_anchors(row.get("anchors_json"))
    st = str(row.get("track_state") or "active")
    host_st = str(host.get("status") or "")
    last_act = max(int(host.get("updated") or 0), int(row.get("updated") or 0))
    idle_sec, is_forgotten = _compute_forgotten(st, last_act, cur_ts=now())
    next_act_str = str(row.get("next_action") or "").strip()
    can_self_review = bool(
        ek == "task"
        and st == "active"
        and host_st not in ("running", "queued")
        and (next_act_str or total_cnt > done_cnt)
    )

    return {
        "id": tid,
        "entity_kind": ek,
        "entity_id": eid,
        "line": str(row.get("line") or host.get("line") or ""),
        "title": str(host.get("title") or ""),
        "host_status": host_st,
        "host_archived_at": int(host.get("archived_at") or 0),
        "state": st,
        "track_state": st,
        "progress_summary": str(row.get("progress_summary") or ""),
        "next_action": str(row.get("next_action") or ""),
        "summary_source": str(row.get("summary_source") or "manual"),
        "summary_turn_ref": summary_ref,
        "latest_turn_ref": latest_ref,
        "has_stale_summary": _is_stale(summary_ref, latest_ref),
        "can_ai_self_review": can_self_review,
        "anchors": anchors,
        "parent_track_id": pid,
        "parent": parent_info,
        "parent_title": parent_info["title"] if parent_info else "",
        "snooze_until": int(row.get("snooze_until") or 0),
        "origin": str(row.get("origin") or "manual"),
        "user_override": bool(row.get("user_override") or 0),
        "confidence": int(row.get("confidence") if row.get("confidence") is not None else 100),
        "auto_reason": str(row.get("auto_reason") or ""),
        "last_extracted_at": int(row.get("last_extracted_at") or 0),
        "last_activity_at": last_act,
        "idle_seconds": idle_sec,
        "is_forgotten": is_forgotten,
        "revision": int(row.get("revision") or 1),
        "created": int(row.get("created") or 0),
        "updated": int(row.get("updated") or 0),
        "closed_at": int(row.get("closed_at") or 0),
        "subtasks_total": total_cnt,
        "subtasks_done": done_cnt,
        "items": items,
    }


def get_track_detail(db, track_id: str) -> dict[str, Any]:
    tid = str(track_id or "").strip()
    row = one(db, "SELECT * FROM work_tracks WHERE id=?", (tid,))
    return _enrich_track_row(db, row)


def get_track_detail_for_entity(db, entity_kind: str, entity_id: str) -> dict[str, Any] | None:
    ek = str(entity_kind or "").strip().lower()
    eid = str(entity_id or "").strip()
    if ek not in VALID_ENTITY_KINDS or not eid:
        return None
    row = db.execute(
        "SELECT * FROM work_tracks WHERE entity_kind=? AND entity_id=?",
        (ek, eid),
    ).fetchone()
    if not row:
        return None
    try:
        return _enrich_track_row(db, dict(row))
    except Problem:
        return None


def list_tracks(
    db,
    *,
    line: str = "",
    state: str = "",
    include_done: bool = False,
) -> dict[str, Any]:
    clean_line = str(line or "").strip()
    clean_state = str(state or "").strip().lower()
    if clean_state and clean_state not in VALID_TRACK_STATES:
        raise Problem("无效的跟进状态筛选", 400)

    all_rows = rows(
        db,
        "SELECT * FROM work_tracks WHERE (?='' OR line=?) ORDER BY updated DESC",
        (clean_line, clean_line),
    )
    task_ids = [str(r["entity_id"]) for r in all_rows if r.get("entity_kind") == "task" and r.get("entity_id")]
    thread_ids = [str(r["entity_id"]) for r in all_rows if r.get("entity_kind") == "thread" and r.get("entity_id")]
    valid_tasks: set[str] = set()
    if task_ids:
        ph = ",".join("?" for _ in task_ids)
        valid_tasks = {
            str(x["id"])
            for x in rows(
                db,
                f"SELECT t.id FROM tasks t JOIN candidates c ON c.id = t.id WHERE t.id IN ({ph})",
                tuple(task_ids),
            )
        }
    valid_threads: set[str] = set()
    if thread_ids:
        ph = ",".join("?" for _ in thread_ids)
        valid_threads = {
            str(x["id"])
            for x in rows(
                db,
                f"SELECT id FROM agent_threads WHERE id IN ({ph})",
                tuple(thread_ids),
            )
        }
    arch_keys = [f"archive:task:{i}" for i in valid_tasks] + [f"archive:thread:{i}" for i in valid_threads]
    archived_hosts: set[tuple[str, str]] = set()
    if arch_keys:
        ph = ",".join("?" for _ in arch_keys)
        for mr in rows(db, f"SELECT key, value FROM meta WHERE key IN ({ph})", tuple(arch_keys)):
            val = str(mr.get("value") or "").strip()
            if val.isdigit() and int(val) > 0:
                parts = str(mr.get("key") or "").split(":", 2)
                if len(parts) == 3:
                    archived_hosts.add((parts[1], parts[2]))

    counts = {
        "waiting_me": 0,
        "active": 0,
        "hold": 0,
        "waiting_ext": 0,
        "done": 0,
        "cancelled": 0,
        "open": 0,
        "actionable": 0,
        "paused": 0,
        "closed": 0,
    }
    enriched: list[dict[str, Any]] = []
    for r in all_rows:
        ek = str(r.get("entity_kind") or "")
        eid = str(r.get("entity_id") or "")
        if ek not in VALID_ENTITY_KINDS:
            continue
        if (ek == "task" and eid not in valid_tasks) or (ek == "thread" and eid not in valid_threads):
            continue
        st = str(r.get("track_state") or "active")
        if (ek, eid) in archived_hosts and st not in CLOSED_TRACK_STATES:
            continue
        if st in counts:
            counts[st] += 1
        if st in OPEN_TRACK_STATES:
            counts["open"] += 1
        if st in ACTIONABLE_TRACK_STATES:
            counts["actionable"] += 1
        elif st in HOLD_TRACK_STATES:
            counts["paused"] += 1
        elif st in CLOSED_TRACK_STATES:
            counts["closed"] += 1
        if clean_state:
            if st != clean_state:
                continue
        elif not include_done and st in CLOSED_TRACK_STATES:
            continue
        try:
            detail = _enrich_track_row(db, r)
        except Problem:
            continue
        enriched.append(detail)

    enriched.sort(
        key=lambda x: (
            STATE_ORDER.get(x["state"], 9),
            0 if x.get("is_forgotten") else 1,
            -int(x.get("last_activity_at") or x.get("updated") or 0),
        )
    )
    return {"tracks": enriched, "counts": counts, "radar": get_radar_status(db)}


def _extract_turn_event_text(raw: Any, *, keys: tuple[str, ...]) -> str:
    """Extract human text from a `turn_user` / `turn_assistant` event body (JSON or plain text)."""
    s = str(raw or "").strip()
    if not s:
        return ""
    if s.startswith("{") and s.endswith("}"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                for k in keys:
                    v = obj.get(k)
                    if isinstance(v, str) and v.strip():
                        return v.strip()
        except ValueError:
            pass
    return s


def _is_completed_fact_bullet(text: str) -> bool:
    s = _clean_text(turn_distill.strip_md_inline(text), 240)
    if not s:
        return True
    if _WAITING_ME_CUE_RE.search(s) or _EXTERNAL_WAIT_RE.search(s) or _STRONG_RECOMMEND_CUE_RE.search(s):
        return False
    return bool(_COMPLETED_FACT_BULLET_RE.search(s))


def _get_autopilot_mode(db) -> str:
    try:
        from . import workflow_hub
        raw = workflow_hub._load_stored_hub(db)
        mode = str((raw or {}).get("autopilot_mode") or "checkpoint").strip().lower()
        return mode if mode in ("checkpoint", "full_auto") else "checkpoint"
    except Exception:
        return "checkpoint"


def _extract_followup_candidates(
    clean_prose: str,
    todo_payload: dict[str, Any],
    *,
    latest_ref: int = 0,
) -> list[dict[str, Any]]:
    """Extract structured candidate follow-up items (options, steps, recommendations, external waits)."""
    candidates: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _push(raw_title: str, raw_note: str = "", *, kind: str = "step", label_prefix: str = "") -> None:
        title = _clean_text(turn_distill.strip_md_inline(raw_title), 120)
        note = _clean_text(turn_distill.strip_md_inline(raw_note), 200)
        if len(title) < 3:
            return
        nk = re.sub(r"[\W_]+", "", title.lower())
        if not nk or nk in seen_keys:
            return
        seen_keys.add(nk)
        candidates.append({
            "title": title,
            "note": note,
            "kind": kind,
            "label_prefix": label_prefix,
            "source_turn_ref": latest_ref,
        })

    options = todo_payload.get("options") if isinstance(todo_payload.get("options"), list) else []
    steps = todo_payload.get("steps") if isinstance(todo_payload.get("steps"), list) else []
    for opt in options:
        if isinstance(opt, dict):
            _push(str(opt.get("label") or opt.get("title") or ""), str(opt.get("detail") or ""), kind="option")
    for st in steps:
        if isinstance(st, dict) and not st.get("done"):
            st_title = str(st.get("title") or "")
            st_detail = str(st.get("detail") or "")
            combined = f"{st_title} {st_detail}"
            if _EXTERNAL_WAIT_RE.search(combined):
                _push(st_title, st_detail, kind="external_verify")
            elif _OPTIONAL_DEFER_CUE_RE.search(combined) and not _STRONG_RECOMMEND_CUE_RE.search(combined):
                _push(st_title, st_detail, kind="optional_rec")
            else:
                _push(st_title, st_detail, kind="step")

    # Scan prose lines for explicit follow-up recommendations & external verify items
    # (including inside trailing "依据与待验证事项" sections so they are properly triaged)
    in_fence = False
    for raw_line in str(clean_prose or "").splitlines():
        line = raw_line.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line:
            continue
        m = _FOLLOWUP_REC_LINE_RE.match(raw_line)
        if not m:
            continue
        lbl = _clean_text(m.group(1), 30)
        body = _clean_text(turn_distill.strip_md_inline(m.group(2)), 200)
        if len(body) < 4:
            continue
        if "待验证" in lbl:
            if _EXTERNAL_WAIT_RE.search(body):
                _push(body, "", kind="external_verify", label_prefix=lbl)
            elif _ACTIONABLE_LOCAL_WORK_RE.search(body):
                _push(body, "", kind="step", label_prefix=lbl)
            else:
                _push(body, "", kind="external_verify", label_prefix=lbl)
        elif ("可选" in lbl or _OPTIONAL_DEFER_CUE_RE.search(body)) and not _STRONG_RECOMMEND_CUE_RE.search(f"{lbl} {body}"):
            _push(body, "", kind="optional_rec", label_prefix=lbl)
        else:
            _push(body, "", kind="strong_rec", label_prefix=lbl)

    return candidates[:8]


def classify_followup_item(
    item: dict[str, Any],
    *,
    context_text: str = "",
    autopilot_mode: str = "checkpoint",
) -> dict[str, Any]:
    """Self-review a single unfinished or recommended item: auto-execute vs approval vs external wait."""
    title = _clean_text(item.get("title") or "", 120)
    note = _clean_text(item.get("note") or "", 200)
    kind = str(item.get("kind") or "step").strip().lower()
    prefix = str(item.get("label_prefix") or "").strip()
    combined = f"{prefix} {title} {note}".strip()

    def _result(verdict: str, category: str, reason: str) -> dict[str, Any]:
        return {
            "title": title,
            "note": note,
            "kind": kind,
            "source_turn_ref": int(item.get("source_turn_ref") or 0),
            "verdict": verdict,
            "category": category,
            "reason": reason,
        }

    # 1. Waiting on another person or external system refresh -> never spin or ask agent to do it
    if kind == "external_verify" or _EXTERNAL_WAIT_RE.search(combined):
        return _result("external_wait", "external", "等待外部人员或系统刷新确认，无需 Agent 继续执行")

    # 2. High-risk / irreversible / production / deployment -> always require human approval
    if turn_distill._HIGH_RISK_RE.search(combined) or _PROD_OR_DEPLOY_RE.search(combined):
        return _result("needs_approval", "high_risk", "涉及生产环境、对外影响或不可逆高风险操作，需你审批")

    # 3. Missing private info / human login / credentials -> always require human input
    if turn_distill._MISSING_INFO_RE.search(combined):
        return _result("needs_approval", "missing_info", "缺少私有前提或需人工登录/验证")

    # 3.5. Conditional viewing tips or already-effective reassurance -> skip without creating TODO noise
    if (
        _CONDITIONAL_NOOP_TIP_RE.search(combined)
        and not _STRONG_RECOMMEND_CUE_RE.search(combined)
        and not _WAITING_ME_CUE_RE.search(combined)
        and kind != "option"
    ):
        return _result("optional_skip", "optional", "条件性查看说明或已生效提示，无需纳入待办")

    # 4. Subjective preference / product direction fork / multi-option choice -> require human choice
    if (
        kind == "option"
        or turn_distill._PREFERENCE_RE.search(combined)
        or _MULTI_CHOICE_IN_LINE_RE.search(combined)
    ):
        if kind == "optional_rec":
            return _result("optional_skip", "optional", "含可选产品方向分叉，按非必做项略过以免打扰")
        return _result("needs_approval", "preference", "涉及产品行为/方案取舍或主观偏好，需你拍板")

    # 5. Concrete, low-risk, reversible local work -> auto-execute!
    has_action = bool(_ACTIONABLE_LOCAL_WORK_RE.search(combined))
    is_strong = kind in ("step", "strong_rec") or bool(_STRONG_RECOMMEND_CUE_RE.search(combined))
    if is_strong and has_action:
        return _result("auto_execute", "implementation", "自审判定为低风险可逆高价值项，免审批直接续做")

    if kind == "optional_rec":
        if autopilot_mode == "full_auto" and has_action:
            return _result("auto_execute", "implementation", "全自动托管模式：低风险可选优化直接顺手落地")
        return _result("optional_skip", "optional", "低优先级可选建议，不强制打断也不制造待办噪音")

    # 6. Ambiguous non-actionable step -> safe ask-user fallback
    return _result("needs_approval", "decision", "具体执行边界不明确，留待你确认")


def _active_task_blocker_flags(db, eid: str, host_status: str, host_reason: str = "") -> tuple[bool, bool]:
    """Return `(has_pending_q, has_takeover)` only when host task is not actively running/queued/done."""
    st = str(host_status or "").strip().lower()
    if st in ("running", "queued", "done"):
        return False, False
    rsn = str(host_reason or "").strip().lower()
    has_pending_q = bool(st == "waiting" and rsn in ("agent_question", "plan_confirm", "takeover"))
    if not has_pending_q:
        q_row = db.execute(
            "SELECT value FROM meta WHERE key IN (?, ?) AND value != '' LIMIT 1",
            (f"task_question:{eid}", f"pending_question:{eid}"),
        ).fetchone()
        if q_row and q_row["value"]:
            has_pending_q = True
    tk_row = db.execute("SELECT value FROM meta WHERE key=?", (f"takeover:{eid}",)).fetchone()
    has_takeover = bool(tk_row and tk_row["value"])
    return has_pending_q, has_takeover


def review_unfinished_followup(
    db,
    entity_kind: str,
    entity_id: str,
    *,
    raw_output: str | None = None,
    store_root=None,
    prior_auto_count: int = 0,
) -> dict[str, Any]:
    """Self-review unfinished & recommended follow-up items for a session.

    Decides whether extracted items can be directly executed without interrupting the user
    (`auto_execute`), genuinely need user approval (`waiting_me`), are waiting on external
    parties (`waiting_ext`), or require no further tracking (`done`/`ignore`).
    """
    host = _resolve_host(db, entity_kind, entity_id)
    ek = host["entity_kind"]
    eid = str(host["id"])
    latest_ref = _latest_turn_ref(db, ek, eid)
    latest_text = raw_output if raw_output is not None else _latest_assistant_text(db, ek, eid)
    clean_prose = turn_distill.strip_protocol_blocks(latest_text)
    tail_prose = clean_prose[-1600:] if len(clean_prose) > 1600 else clean_prose
    todo_payload = turn_distill._extract_todo_from_prose(clean_prose) if clean_prose.strip() else {"steps": [], "options": []}
    options = todo_payload.get("options") if isinstance(todo_payload.get("options"), list) else []
    autopilot_mode = _get_autopilot_mode(db)

    candidates = _extract_followup_candidates(clean_prose, todo_payload, latest_ref=latest_ref)
    classified = [
        classify_followup_item(it, context_text=clean_prose, autopilot_mode=autopilot_mode)
        for it in candidates
    ]

    auto_items = [it for it in classified if it["verdict"] == "auto_execute"]
    approval_items = [it for it in classified if it["verdict"] == "needs_approval"]
    external_items = [it for it in classified if it["verdict"] == "external_wait"]
    skipped_items = [it for it in classified if it["verdict"] == "optional_skip"]

    has_pending_q = False
    has_takeover = False
    exec_mode = "full"
    if ek == "task":
        has_pending_q, has_takeover = _active_task_blocker_flags(
            db, eid, str(host.get("status") or ""), str(host.get("reason") or "")
        )
        mode_row = db.execute("SELECT value FROM meta WHERE key=?", (f"task_mode:{eid}",)).fetchone()
        if mode_row and mode_row["value"]:
            exec_mode = str(mode_row["value"]).strip().lower()

    has_waiting_cue = bool(_WAITING_ME_CUE_RE.search(tail_prose))
    has_blocking_approval = bool(
        has_pending_q
        or has_takeover
        or len(options) >= 2
        or has_waiting_cue
        or any(it["category"] == "missing_info" for it in approval_items)
    )

    flow = str(host.get("flow") or "").strip().lower()
    target = str(host.get("target") or "").strip()
    can_auto_continue = bool(
        ek == "task"
        and exec_mode != "sandbox"
        and flow != "archive"
        and not target
        and int(prior_auto_count or 0) < MAX_TRACK_AUTO_CONTINUES
        and len(auto_items) >= 1
        and not has_blocking_approval
    )

    if can_auto_continue:
        action = "auto_execute"
        recommended_state = "active"
        if len(auto_items) == 1:
            reason = f"自审判定低风险可逆，免审批直接续做：{auto_items[0]['title'][:48]}"
        else:
            reason = f"自审判定 {len(auto_items)} 项低风险可逆补充内容，免审批直接续做"
        next_action = _clean_text(auto_items[0]["title"], 160)
    elif has_takeover or has_pending_q or len(options) >= 2 or approval_items or has_waiting_cue:
        action = "waiting_me"
        recommended_state = "waiting_me"
        if has_takeover:
            reason = "等待你人工接管验证/登录"
        elif has_pending_q:
            reason = "含待你确认的问题或方案"
        elif len(options) >= 2:
            reason = f"自审需你拍板：有 {len(options)} 个可选方向"
        elif approval_items:
            reason = f"自审需你审批：{approval_items[0]['reason']}"
        else:
            reason = "自审发现待你确认的后续选择"
        if len(options) >= 2 and len(approval_items) >= 2:
            next_action = _clean_text(f"确认推进方向：{approval_items[0]['title']} 或 {approval_items[1]['title']}", 160)
        elif approval_items:
            next_action = _clean_text(approval_items[0]["title"], 160)
        else:
            next_action = ""
    elif auto_items:
        # Actionable local items exist, but auto-continue cap reached or thread/sandbox host
        action = "active"
        recommended_state = "active"
        reason = f"自审识别 {len(auto_items)} 项待续做事项（已达自动续做上限或非任务上下文）"
        next_action = _clean_text(auto_items[0]["title"], 160)
    elif external_items:
        action = "waiting_ext"
        recommended_state = "waiting_ext"
        reason = "自审：等待外部人员或系统确认，无需 Agent 继续操作"
        next_action = _clean_text(external_items[0]["title"], 160)
    else:
        action = "done"
        recommended_state = "done"
        reason = "自审无必须继续处理的未竟事项"
        next_action = ""

    return {
        "action": action,
        "can_auto_continue": can_auto_continue,
        "recommended_state": recommended_state,
        "autopilot_mode": autopilot_mode,
        "reason": _clean_text(reason, 120),
        "next_action": next_action,
        "auto_items": auto_items,
        "approval_items": approval_items,
        "external_items": external_items,
        "skipped_items": skipped_items,
        "candidates": classified,
    }


def suggest_track_draft(db, entity_kind: str, entity_id: str, store_root=None) -> dict[str, Any]:
    """Zero-cost (<20ms) deterministic Resume & candidate subtask draft extraction."""
    host = _resolve_host(db, entity_kind, entity_id)
    ek = host["entity_kind"]
    eid = str(host["id"])
    latest_ref = _latest_turn_ref(db, ek, eid)
    latest_text = ""
    has_pending_q = False
    suggested_anchors: list[dict[str, str]] = []

    if ek == "task":
        deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (eid,)).fetchone()
        if deliv and deliv["body"]:
            latest_text = str(deliv["body"])
        else:
            ev = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='turn_assistant' ORDER BY id DESC LIMIT 1",
                (eid,),
            ).fetchone()
            if ev and ev["body"]:
                latest_text = _extract_turn_event_text(ev["body"], keys=("text", "body", "content"))
            else:
                step = db.execute(
                    "SELECT output FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1",
                    (eid,),
                ).fetchone()
                if step and step["output"]:
                    latest_text = str(step["output"])
        has_pending_q, _ = _active_task_blocker_flags(
            db, eid, str(host.get("status") or ""), str(host.get("reason") or "")
        )

        # Auto-attach latest artifacts (max 3)
        if store_root is not None:
            arts = artifacts.list_task_artifacts(db, store_root, eid, include_abs=False)
            for a in arts[:3]:
                aid = str(a.get("id") or "")
                aname = _clean_text(a.get("name") or a.get("rel_path") or "", 64)
                if aid and aname:
                    suggested_anchors.append({
                        "id": f"anc_{aid[:8]}",
                        "kind": "artifact",
                        "ref": aid,
                        "label": aname,
                    })
        else:
            for a in rows(db, "SELECT id, name FROM task_artifacts WHERE task=? ORDER BY created DESC LIMIT 3", (eid,)):
                aid = str(a.get("id") or "")
                aname = _clean_text(a.get("name") or "", 64)
                if aid and aname:
                    suggested_anchors.append({
                        "id": f"anc_{aid[:8]}",
                        "kind": "artifact",
                        "ref": aid,
                        "label": aname,
                    })
        # Also include latest turn anchor if multi-turn
        ucnt_row = db.execute("SELECT count(*) AS cnt FROM events WHERE task=? AND kind='turn_user'", (eid,)).fetchone()
        round_no = max(1, int(ucnt_row["cnt"] or 1)) if ucnt_row else 1
        suggested_anchors.append({
            "id": f"anc_r{round_no}",
            "kind": "turn",
            "ref": f"ses-r-{round_no}",
            "label": f"第 {round_no} 轮上下文",
        })
    else:
        msg = db.execute(
            "SELECT id, content FROM agent_messages WHERE thread=? AND role='assistant' ORDER BY rowid DESC LIMIT 1",
            (eid,),
        ).fetchone()
        if msg and msg["content"]:
            latest_text = str(msg["content"])

    clean_prose = turn_distill.strip_protocol_blocks(latest_text)
    headline = ""
    bullets: list[str] = []
    todo_payload: dict[str, Any] = {"steps": [], "options": []}
    if clean_prose.strip():
        headline, bullets, _ = turn_distill._extract_prose_summary_parts(clean_prose)
        todo_payload = turn_distill._extract_todo_from_prose(clean_prose)

    review = review_unfinished_followup(db, ek, eid, raw_output=latest_text, store_root=store_root)
    suggested_items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    def _add_candidate_item(raw_title: str, raw_note: str = "") -> None:
        t = _clean_text(turn_distill.strip_md_inline(raw_title), 120)
        if len(t) < 3:
            return
        nk = re.sub(r"[\W_]+", "", t.lower())
        if not nk or nk in seen_titles:
            return
        seen_titles.add(nk)
        suggested_items.append({
            "title": t,
            "note": _clean_text(turn_distill.strip_md_inline(raw_note), 200),
            "source_turn_ref": latest_ref,
        })

    # Prioritize genuine actionable items (approval + auto_execute + external_wait), skip low-priority optional footnotes
    for it in (review["approval_items"] + review["auto_items"] + review["external_items"]):
        _add_candidate_item(str(it.get("title") or ""), str(it.get("note") or ""))
    suggested_items = suggested_items[:6]

    progress_summary = _clean_text(headline or (bullets[0] if bullets else ""), 280)
    if not progress_summary:
        fallback = _clean_text(turn_distill.strip_md_inline(clean_prose[:320]), 280)
        progress_summary = fallback or _clean_text(host.get("title") or "", 280)

    options = todo_payload.get("options") if isinstance(todo_payload.get("options"), list) else []
    open_steps = [
        st for st in (todo_payload.get("steps") or [])
        if isinstance(st, dict) and not st.get("done")
    ]
    next_action = str(review.get("next_action") or "").strip()
    if not next_action and suggested_items:
        if len(suggested_items) >= 2 and options:
            next_action = _clean_text(f"确认推进方向：{suggested_items[0]['title']} 或 {suggested_items[1]['title']}", 160)
        else:
            next_action = _clean_text(suggested_items[0]["title"], 160)
    elif not next_action and open_steps:
        for st in open_steps:
            st_title = _clean_text(turn_distill.strip_md_inline(str(st.get("title") or "")), 160)
            if st_title and not _is_completed_fact_bullet(st_title):
                next_action = st_title
                break

    needs_me = bool(
        has_pending_q
        or len(options) >= 2
        or review.get("recommended_state") == "waiting_me"
        or _WAITING_ME_CUE_RE.search(clean_prose[-1200:] if len(clean_prose) > 1200 else clean_prose)
    )
    if needs_me:
        recommended_state = "waiting_me"
    elif review.get("recommended_state") == "waiting_ext":
        recommended_state = "waiting_ext"
    else:
        recommended_state = "active"

    return {
        "entity_kind": ek,
        "entity_id": eid,
        "line": str(host.get("line") or ""),
        "title": str(host.get("title") or ""),
        "recommended_state": recommended_state,
        "progress_summary": progress_summary,
        "next_action": next_action,
        "suggested_items": suggested_items,
        "suggested_anchors": suggested_anchors[:6],
        "latest_turn_ref": latest_ref,
        "self_review": {
            "action": review["action"],
            "reason": review["reason"],
            "auto_count": len(review["auto_items"]),
            "approval_count": len(review["approval_items"]),
            "external_count": len(review["external_items"]),
            "autopilot_mode": review["autopilot_mode"],
        },
    }


def _check_expected_revision(db, track_row: dict[str, Any], expected_revision: Any) -> None:
    if expected_revision is None or str(expected_revision).strip() == "":
        return
    try:
        exp = int(expected_revision)
    except (TypeError, ValueError):
        raise Problem("无效的版本号 expected_revision", 400)
    cur_rev = int(track_row.get("revision") or 1)
    if exp != cur_rev:
        latest = _enrich_track_row(db, track_row)
        raise Problem(
            "该跟进项已在其他终端更新，请查看最新状态后再保存",
            409,
            extra={"conflict": True, "track": latest},
        )


def _insert_items(db, track_id: str, line: str, raw_items: list[Any], *, stamp: int) -> None:
    if not isinstance(raw_items, list):
        return
    cur_max = db.execute(
        "SELECT COALESCE(MAX(sort_order), 0) AS mx FROM work_track_items WHERE track_id=?",
        (track_id,),
    ).fetchone()
    order = int(cur_max["mx"] or 0)
    existing_titles = {
        str(r["title"]).strip().lower()
        for r in rows(db, "SELECT title FROM work_track_items WHERE track_id=?", (track_id,))
    }
    for raw in raw_items[:20]:
        if isinstance(raw, str):
            title = _clean_text(raw, 120)
            note = ""
            st = "todo"
            src_ref = 0
        elif isinstance(raw, dict):
            title = _clean_text(raw.get("title"), 120)
            note = _clean_text(raw.get("note"), 200)
            st = _validate_item_status(raw.get("status"), default="todo")
            src_ref = int(raw.get("source_turn_ref") or 0)
        else:
            continue
        if not title or title.lower() in existing_titles:
            continue
        existing_titles.add(title.lower())
        order += 100
        done_at = stamp if st == "done" else 0
        db.execute(
            """INSERT INTO work_track_items(id, track_id, line, title, note, status, sort_order, linked_kind, linked_id, source_turn_ref, created, updated, done_at)
               VALUES(?,?,?,?,?,?,?,'','',?,?,?,?)""",
            (_new_item_id(), track_id, line, title, note, st, order, src_ref, stamp, stamp, done_at),
        )


def _prune_stale_auto_items(db, track_id: str, keep_titles: set[str] | None = None) -> int:
    """Remove obsolete auto-extracted, unlinked `todo` items without touching manual or active subtasks."""
    cur_rows = rows(
        db,
        "SELECT id, title FROM work_track_items WHERE track_id=? AND source_turn_ref>0 AND linked_id='' AND status='todo'",
        (track_id,),
    )
    if not cur_rows:
        return 0
    keep = {str(t or "").strip().lower() for t in (keep_titles or set()) if str(t or "").strip()}
    del_ids = [
        str(r["id"])
        for r in cur_rows
        if not keep or str(r.get("title") or "").strip().lower() not in keep
    ]
    if not del_ids:
        return 0
    ph = ",".join("?" for _ in del_ids)
    db.execute(f"DELETE FROM work_track_items WHERE track_id=? AND id IN ({ph})", (track_id, *del_ids))
    return len(del_ids)


def enable_track(db, data: dict[str, Any], *, store_root=None) -> dict[str, Any]:
    """Idempotently enable tracking on a task or thread."""
    ek = _validate_entity_kind(data.get("entity_kind"))
    eid = str(data.get("entity_id") or "").strip()
    host = _resolve_host(db, ek, eid)
    stamp = now()
    latest_ref = _latest_turn_ref(db, ek, eid)

    existing = db.execute(
        "SELECT * FROM work_tracks WHERE entity_kind=? AND entity_id=?",
        (ek, eid),
    ).fetchone()
    # Explicit enable clears any prior auto-dismissal tombstone
    db.execute("DELETE FROM meta WHERE key=?", (_dismissed_key(ek, eid),))

    if existing:
        ex = dict(existing)
        # Idempotent re-enable: if it was closed, or caller supplied explicit updates, apply cleanly
        updates: dict[str, Any] = {}
        if "track_state" in data or "state" in data:
            updates["track_state"] = _validate_track_state(data.get("track_state") or data.get("state"), default=ex["track_state"])
        elif ex["track_state"] in CLOSED_TRACK_STATES:
            updates["track_state"] = "active"
        if "progress_summary" in data and data.get("progress_summary") is not None:
            updates["progress_summary"] = _clean_text(data.get("progress_summary"), 280)
        if "next_action" in data and data.get("next_action") is not None:
            updates["next_action"] = _clean_text(data.get("next_action"), 160)
        if "anchors" in data and isinstance(data.get("anchors"), list):
            updates["anchors_json"] = json.dumps(_parse_anchors(data.get("anchors")), ensure_ascii=False)
        if "snooze_until" in data and data.get("snooze_until") is not None:
            updates["snooze_until"] = max(0, int(data.get("snooze_until") or 0))
        if isinstance(data.get("title"), str) and data.get("title").strip():
            new_title = data["title"].strip()
            if new_title != host["title"]:
                store.rename_item(db, ek, eid, new_title)
        if updates:
            next_state = updates.get("track_state", ex["track_state"])
            closed_at = stamp if next_state in CLOSED_TRACK_STATES else 0
            u_override = 1 if next_state in (HOLD_TRACK_STATES | CLOSED_TRACK_STATES) else 0
            o_turn_ref = latest_ref if u_override else 0
            db.execute(
                """UPDATE work_tracks
                   SET track_state=?, progress_summary=?, next_action=?, anchors_json=?, snooze_until=?,
                       summary_turn_ref=?, user_override=?, override_turn_ref=?, revision=revision+1, updated=?, closed_at=?
                   WHERE id=?""",
                (
                    next_state,
                    updates.get("progress_summary", ex["progress_summary"]),
                    updates.get("next_action", ex["next_action"]),
                    updates.get("anchors_json", ex["anchors_json"]),
                    updates.get("snooze_until", ex["snooze_until"]),
                    latest_ref or int(ex.get("summary_turn_ref") or 0),
                    u_override,
                    o_turn_ref,
                    stamp,
                    closed_at,
                    ex["id"],
                ),
            )
        if isinstance(data.get("items"), list) and data["items"]:
            _insert_items(db, str(ex["id"]), str(ex["line"] or host["line"]), data["items"], stamp=stamp)
        return {"ok": True, "created": False, "track": get_track_detail(db, str(ex["id"]))}

    auto_prefill = bool(data.get("auto_prefill", True))
    draft = suggest_track_draft(db, ek, eid, store_root=store_root) if auto_prefill else {}

    raw_state = data.get("track_state") or data.get("state") or draft.get("recommended_state") or "active"
    track_state = _validate_track_state(raw_state, default="active")
    progress_summary = (
        _clean_text(data.get("progress_summary"), 280)
        if data.get("progress_summary") is not None
        else _clean_text(draft.get("progress_summary"), 280)
    )
    next_action = (
        _clean_text(data.get("next_action"), 160)
        if data.get("next_action") is not None
        else _clean_text(draft.get("next_action"), 160)
    )
    summary_source = "manual" if (data.get("progress_summary") is not None or data.get("next_action") is not None) else ("distill" if auto_prefill else "manual")
    anchors = _parse_anchors(data.get("anchors") if "anchors" in data else draft.get("suggested_anchors") or [])
    snooze_until = max(0, int(data.get("snooze_until") or 0))
    closed_at = stamp if track_state in CLOSED_TRACK_STATES else 0
    origin = "auto" if str(data.get("origin") or "manual").strip().lower() == "auto" else "manual"
    u_override = 1 if (origin == "manual" and track_state in (HOLD_TRACK_STATES | CLOSED_TRACK_STATES)) else 0
    o_turn_ref = latest_ref if u_override else 0

    if isinstance(data.get("title"), str) and data.get("title").strip():
        new_title = data["title"].strip()
        if new_title != host["title"]:
            store.rename_item(db, ek, eid, new_title)

    tid = _new_track_id()
    db.execute(
        """INSERT INTO work_tracks(
             id, entity_kind, entity_id, line, track_state, progress_summary, next_action,
             summary_source, summary_turn_ref, anchors_json, parent_track_id, snooze_until,
             origin, user_override, override_turn_ref, confidence, auto_reason, last_extracted_at,
             revision, created, updated, closed_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,'',?,?,?,?,?,?,?,1,?,?,?)""",
        (
            tid,
            ek,
            eid,
            str(host.get("line") or ""),
            track_state,
            progress_summary,
            next_action,
            summary_source,
            latest_ref,
            json.dumps(anchors, ensure_ascii=False),
            snooze_until,
            origin,
            u_override,
            o_turn_ref,
            int(data.get("confidence") if data.get("confidence") is not None else 100),
            _clean_text(data.get("auto_reason") or "", 120),
            stamp if origin == "auto" else 0,
            stamp,
            stamp,
            closed_at,
        ),
    )

    if "items" in data:
        items_to_add = data.get("items") if isinstance(data.get("items"), list) else []
    elif auto_prefill:
        items_to_add = draft.get("suggested_items") or []
    else:
        items_to_add = []
    if items_to_add:
        _insert_items(db, tid, str(host.get("line") or ""), items_to_add, stamp=stamp)

    return {"ok": True, "created": True, "track": get_track_detail(db, tid)}


def update_track(db, data: dict[str, Any]) -> dict[str, Any]:
    tid = str(data.get("track_id") or data.get("id") or "").strip()
    if not tid:
        raise Problem("缺少 track_id", 400)
    row = one(db, "SELECT * FROM work_tracks WHERE id=?", (tid,))
    _check_expected_revision(db, row, data.get("expected_revision"))

    ek = str(row["entity_kind"])
    eid = str(row["entity_id"])
    host = _resolve_host(db, ek, eid)
    stamp = now()

    if isinstance(data.get("title"), str) and data.get("title").strip():
        new_title = data["title"].strip()
        if new_title != host["title"]:
            store.rename_item(db, ek, eid, new_title)

    next_state = (
        _validate_track_state(data.get("track_state") or data.get("state"))
        if ("track_state" in data or "state" in data)
        else str(row["track_state"])
    )
    progress_summary = (
        _clean_text(data.get("progress_summary"), 280)
        if "progress_summary" in data
        else str(row["progress_summary"])
    )
    next_action = (
        _clean_text(data.get("next_action"), 160)
        if "next_action" in data
        else str(row["next_action"])
    )
    summary_source = str(row.get("summary_source") or "manual")
    if data.get("summary_source") in ("manual", "distill"):
        summary_source = str(data["summary_source"])
    elif "progress_summary" in data or "next_action" in data:
        summary_source = "manual"

    snooze_until = int(row.get("snooze_until") or 0)
    if "snooze_until" in data:
        try:
            snooze_until = max(0, int(data.get("snooze_until") or 0))
        except (TypeError, ValueError):
            raise Problem("无效的复查时间戳", 400)
    if next_state not in HOLD_TRACK_STATES and "snooze_until" not in data:
        snooze_until = 0

    anchors_json = str(row.get("anchors_json") or "[]")
    if "anchors" in data:
        anchors_json = json.dumps(_parse_anchors(data.get("anchors")), ensure_ascii=False)

    latest_ref = _latest_turn_ref(db, ek, eid)
    summary_turn_ref = int(row.get("summary_turn_ref") or 0)
    if data.get("mark_summary_fresh") or "progress_summary" in data or "next_action" in data:
        if latest_ref > 0:
            summary_turn_ref = latest_ref

    user_override = int(row.get("user_override") or 0)
    override_turn_ref = int(row.get("override_turn_ref") or 0)
    if "track_state" in data or "state" in data:
        if next_state in (HOLD_TRACK_STATES | CLOSED_TRACK_STATES):
            user_override = 1
            override_turn_ref = latest_ref
        elif next_state in ACTIONABLE_TRACK_STATES:
            user_override = 0
            override_turn_ref = 0

    closed_at = int(row.get("closed_at") or 0)
    if next_state in CLOSED_TRACK_STATES and str(row["track_state"]) not in CLOSED_TRACK_STATES:
        closed_at = stamp
    elif next_state not in CLOSED_TRACK_STATES:
        closed_at = 0

    next_auto_reason = (
        ""
        if (("track_state" in data or "state" in data) and next_state != str(row["track_state"]))
        else str(row.get("auto_reason") or "")
    )

    db.execute(
        """UPDATE work_tracks
           SET track_state=?, progress_summary=?, next_action=?, summary_source=?, summary_turn_ref=?,
               anchors_json=?, snooze_until=?, user_override=?, override_turn_ref=?, auto_reason=?,
               revision=revision+1, updated=?, closed_at=?
           WHERE id=?""",
        (
            next_state,
            progress_summary,
            next_action,
            summary_source,
            summary_turn_ref,
            anchors_json,
            snooze_until,
            user_override,
            override_turn_ref,
            next_auto_reason,
            stamp,
            closed_at,
            tid,
        ),
    )
    return {"ok": True, "track": get_track_detail(db, tid)}


def disable_track(db, data: dict[str, Any]) -> dict[str, Any]:
    tid = str(data.get("track_id") or data.get("id") or "").strip()
    if not tid:
        raise Problem("缺少 track_id", 400)
    row = db.execute("SELECT id, entity_kind, entity_id, origin FROM work_tracks WHERE id=?", (tid,)).fetchone()
    if not row:
        return {"ok": True, "removed": False, "track_id": tid}
    ek = str(row["entity_kind"])
    eid = str(row["entity_id"])
    # Remember dismissal so auto-radar never re-adds a session the user explicitly dismissed
    if str(row["origin"] or "manual") == "auto" or data.get("dismiss_auto", True):
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (_dismissed_key(ek, eid), str(now())))
    db.execute("UPDATE work_tracks SET parent_track_id='' WHERE parent_track_id=?", (tid,))
    db.execute("DELETE FROM work_track_items WHERE track_id=?", (tid,))
    db.execute("DELETE FROM work_tracks WHERE id=?", (tid,))
    return {
        "ok": True,
        "removed": True,
        "track_id": tid,
        "entity_kind": ek,
        "entity_id": eid,
    }


def upsert_track_item(db, data: dict[str, Any]) -> dict[str, Any]:
    tid = str(data.get("track_id") or "").strip()
    if not tid:
        raise Problem("缺少 track_id", 400)
    track = one(db, "SELECT * FROM work_tracks WHERE id=?", (tid,))
    _check_expected_revision(db, track, data.get("expected_revision"))
    stamp = now()
    item_id = str(data.get("item_id") or data.get("id") or "").strip()

    if item_id:
        existing = one(db, "SELECT * FROM work_track_items WHERE id=? AND track_id=?", (item_id, tid))
        title = _clean_text(data.get("title"), 120) if "title" in data else str(existing["title"])
        if not title:
            raise Problem("子任务标题不能为空（1–120 字）", 400)
        note = _clean_text(data.get("note"), 200) if "note" in data else str(existing["note"])
        status = _validate_item_status(data.get("status"), default=str(existing["status"])) if "status" in data else str(existing["status"])
        sort_order = int(data["sort_order"]) if "sort_order" in data and data["sort_order"] is not None else int(existing["sort_order"])
        done_at = int(existing.get("done_at") or 0)
        if status == "done" and str(existing["status"]) != "done":
            done_at = stamp
        elif status != "done":
            done_at = 0
        db.execute(
            """UPDATE work_track_items
               SET title=?, note=?, status=?, sort_order=?, updated=?, done_at=?
               WHERE id=? AND track_id=?""",
            (title, note, status, sort_order, stamp, done_at, item_id, tid),
        )
    else:
        title = _clean_text(data.get("title"), 120)
        if not title:
            raise Problem("请输入子任务标题（1–120 字）", 400)
        note = _clean_text(data.get("note"), 200)
        status = _validate_item_status(data.get("status"), default="todo")
        if "sort_order" in data and data["sort_order"] is not None:
            sort_order = int(data["sort_order"])
        else:
            cur_max = db.execute("SELECT COALESCE(MAX(sort_order), 0) AS mx FROM work_track_items WHERE track_id=?", (tid,)).fetchone()
            sort_order = int(cur_max["mx"] or 0) + 100
        src_ref = int(data.get("source_turn_ref") or 0)
        done_at = stamp if status == "done" else 0
        item_id = _new_item_id()
        db.execute(
            """INSERT INTO work_track_items(
                 id, track_id, line, title, note, status, sort_order, linked_kind, linked_id, source_turn_ref, created, updated, done_at
               ) VALUES(?,?,?,?,?,?,?,'','',?,?,?,?)""",
            (item_id, tid, str(track["line"] or ""), title, note, status, sort_order, src_ref, stamp, stamp, done_at),
        )

    db.execute("UPDATE work_tracks SET revision=revision+1, updated=? WHERE id=?", (stamp, tid))
    return {"ok": True, "item_id": item_id, "track": get_track_detail(db, tid)}


def delete_track_item(db, data: dict[str, Any]) -> dict[str, Any]:
    tid = str(data.get("track_id") or "").strip()
    item_id = str(data.get("item_id") or data.get("id") or "").strip()
    if not tid or not item_id:
        raise Problem("缺少 track_id 或 item_id", 400)
    track = one(db, "SELECT * FROM work_tracks WHERE id=?", (tid,))
    _check_expected_revision(db, track, data.get("expected_revision"))
    existing = db.execute(
        "SELECT id, linked_kind, linked_id FROM work_track_items WHERE id=? AND track_id=?",
        (item_id, tid),
    ).fetchone()
    if not existing:
        return {"ok": True, "removed": False, "track": get_track_detail(db, tid)}

    lk = str(existing["linked_kind"] or "")
    lid = str(existing["linked_id"] or "")
    db.execute("DELETE FROM work_track_items WHERE id=? AND track_id=?", (item_id, tid))
    if lk in VALID_ENTITY_KINDS and lid:
        other = db.execute(
            "SELECT 1 FROM work_track_items WHERE track_id=? AND linked_kind=? AND linked_id=? LIMIT 1",
            (tid, lk, lid),
        ).fetchone()
        if not other:
            db.execute(
                "UPDATE work_tracks SET parent_track_id='' WHERE entity_kind=? AND entity_id=? AND parent_track_id=?",
                (lk, lid, tid),
            )
    stamp = now()
    db.execute("UPDATE work_tracks SET revision=revision+1, updated=? WHERE id=?", (stamp, tid))
    return {"ok": True, "removed": True, "track": get_track_detail(db, tid)}


def link_track_item(db, data: dict[str, Any]) -> dict[str, Any]:
    """Link or unlink an existing same-line session to a subtask (2-level max, cycle-safe)."""
    tid = str(data.get("track_id") or "").strip()
    item_id = str(data.get("item_id") or "").strip()
    if not tid or not item_id:
        raise Problem("缺少 track_id 或 item_id", 400)
    track = one(db, "SELECT * FROM work_tracks WHERE id=?", (tid,))
    _check_expected_revision(db, track, data.get("expected_revision"))
    item = one(db, "SELECT * FROM work_track_items WHERE id=? AND track_id=?", (item_id, tid))

    raw_lk = str(data.get("linked_kind") or "").strip().lower()
    raw_lid = str(data.get("linked_id") or "").strip()
    stamp = now()

    # Unlink
    if not raw_lk or not raw_lid:
        old_lk = str(item.get("linked_kind") or "")
        old_lid = str(item.get("linked_id") or "")
        db.execute(
            "UPDATE work_track_items SET linked_kind='', linked_id='', updated=? WHERE id=?",
            (stamp, item_id),
        )
        if old_lk in VALID_ENTITY_KINDS and old_lid:
            db.execute(
                "UPDATE work_tracks SET parent_track_id='' WHERE entity_kind=? AND entity_id=? AND parent_track_id=?",
                (old_lk, old_lid, tid),
            )
        db.execute("UPDATE work_tracks SET revision=revision+1, updated=? WHERE id=?", (stamp, tid))
        return {"ok": True, "track": get_track_detail(db, tid)}

    if raw_lk not in VALID_LINKED_KINDS:
        raise Problem("仅支持关联任务或对话会话", 400)

    # 2-level depth cap: child track cannot have sub-sessions of its own
    if str(track.get("parent_track_id") or "").strip():
        raise Problem("当前会话已是子任务，Phase 1 最多支持 2 层父子关联", 400)

    # Self-link guard
    if raw_lk == track["entity_kind"] and raw_lid == track["entity_id"]:
        raise Problem("不能将子任务关联到当前会话自身", 400)

    # Resolve target entity and enforce org-line isolation (VEECO-PROD-002)
    target_line = ""
    if raw_lk == "candidate":
        crow = db.execute("SELECT id, line FROM candidates WHERE id=?", (raw_lid,)).fetchone()
        if not crow:
            raise Problem("关联目标不存在", 404)
        target_line = str(crow["line"] or "")
        # Promote linked_kind to task if already confirmed
        if db.execute("SELECT 1 FROM tasks WHERE id=?", (raw_lid,)).fetchone():
            raw_lk = "task"
    else:
        target_host = _resolve_host(db, raw_lk, raw_lid)
        target_line = str(target_host.get("line") or "")

    track_line = str(track.get("line") or "")
    if track_line and target_line and target_line != track_line:
        raise Problem("为保护组织线隔离，子任务仅可关联同一项目内的会话", 403)

    # Cycle & depth check on target's track (if any)
    if raw_lk in VALID_ENTITY_KINDS:
        target_trk = db.execute(
            "SELECT id, parent_track_id FROM work_tracks WHERE entity_kind=? AND entity_id=?",
            (raw_lk, raw_lid),
        ).fetchone()
        if target_trk:
            t_tid = str(target_trk["id"])
            if t_tid == tid:
                raise Problem("不能循环关联到自身", 400)
            has_children = db.execute(
                "SELECT 1 FROM work_tracks WHERE parent_track_id=? LIMIT 1",
                (t_tid,),
            ).fetchone()
            if has_children:
                raise Problem("目标会话已包含子会话，不能再作为子任务挂载（最多 2 层）", 409)
            existing_parent = str(target_trk["parent_track_id"] or "")
            if existing_parent and existing_parent != tid:
                raise Problem("目标会话已隶属其他父任务，请先解除原关联", 409)
            db.execute("UPDATE work_tracks SET parent_track_id=?, updated=? WHERE id=?", (tid, stamp, t_tid))
        else:
            # Create lightweight child track with parent_track_id so child view shows "隶属：<父任务>"
            child_tid = _new_track_id()
            child_ref = _latest_turn_ref(db, raw_lk, raw_lid)
            db.execute(
                """INSERT INTO work_tracks(
                     id, entity_kind, entity_id, line, track_state, progress_summary, next_action,
                     summary_source, summary_turn_ref, anchors_json, parent_track_id, snooze_until,
                     revision, created, updated, closed_at
                   ) VALUES(?,?,?,?,'active','',?,'manual',?,'[]',?,0,1,?,?,0)""",
                (child_tid, raw_lk, raw_lid, target_line or track_line, _clean_text(item["title"], 160), child_ref, tid, stamp, stamp),
            )

    db.execute(
        "UPDATE work_track_items SET linked_kind=?, linked_id=?, updated=? WHERE id=?",
        (raw_lk, raw_lid, stamp, item_id),
    )
    db.execute("UPDATE work_tracks SET revision=revision+1, updated=? WHERE id=?", (stamp, tid))
    return {"ok": True, "track": get_track_detail(db, tid)}


def split_track_item(db, data: dict[str, Any]) -> dict[str, Any]:
    """Split a subtask into a new independent same-line session (candidate or direct confirmed task)."""
    tid = str(data.get("track_id") or "").strip()
    item_id = str(data.get("item_id") or "").strip()
    if not tid or not item_id:
        raise Problem("缺少 track_id 或 item_id", 400)
    track = one(db, "SELECT * FROM work_tracks WHERE id=?", (tid,))
    _check_expected_revision(db, track, data.get("expected_revision"))
    if str(track.get("parent_track_id") or "").strip():
        raise Problem("当前会话已是子任务，Phase 1 最多支持 2 层父子拆分", 400)

    item = one(db, "SELECT * FROM work_track_items WHERE id=? AND track_id=?", (item_id, tid))
    if item.get("linked_id"):
        raise Problem("该子任务已关联独立会话，请先解绑后再拆分", 409)

    parent_host = _resolve_host(db, str(track["entity_kind"]), str(track["entity_id"]))
    parent_line = str(track.get("line") or parent_host.get("line") or "").strip()
    if not parent_line or not db.execute("SELECT 1 FROM lines WHERE id=?", (parent_line,)).fetchone():
        fallback_line = db.execute("SELECT id FROM lines ORDER BY rowid ASC LIMIT 1").fetchone()
        if not fallback_line:
            raise Problem("未找到可用项目线，无法拆分子会话", 400)
        parent_line = str(fallback_line["id"])

    mode = str(data.get("mode") or "direct").strip().lower()
    if mode not in ("candidate", "direct"):
        raise Problem("无效的拆分模式（仅支持 candidate 或 direct）", 400)

    user_prompt = str(data.get("prompt") or "").strip()
    ctx_parts = [f"【父任务背景】{parent_host['title']}"]
    if track.get("progress_summary"):
        ctx_parts.append(f"当前进展：{track['progress_summary']}")
    ctx_parts.append(f"【本次拆分子任务】{item['title']}")
    if item.get("note"):
        ctx_parts.append(f"子任务说明：{item['note']}")
    if user_prompt:
        ctx_parts.append(f"\n补充要求：\n{user_prompt}")
    body = "\n".join(ctx_parts)

    agent = str(data.get("agent") or parent_host.get("agent") or "auto").strip()
    flow = str(data.get("flow") or "").strip().lower() or "auto"
    cid = store.create_candidate(
        db,
        {
            "line": parent_line,
            "title": _clean_text(item["title"], 180),
            "body": body,
            "flow": flow,
            "agent": agent,
            "reviewer": agent,
        },
        source="track_split",
    )

    stamp = now()
    linked_kind = "candidate"
    if mode == "direct":
        store.confirm(db, [{"id": cid, "version": 1}])
        linked_kind = "task"
        # Create child work_track linked back to parent
        child_tid = _new_track_id()
        db.execute(
            """INSERT INTO work_tracks(
                 id, entity_kind, entity_id, line, track_state, progress_summary, next_action,
                 summary_source, summary_turn_ref, anchors_json, parent_track_id, snooze_until,
                 revision, created, updated, closed_at
               ) VALUES(?,?,?,?,'active','',?,'manual',0,'[]',?,0,1,?,?,0)""",
            (child_tid, "task", cid, parent_line, _clean_text(item["title"], 160), tid, stamp, stamp),
        )

    next_item_status = "doing" if str(item["status"]) == "todo" else str(item["status"])
    db.execute(
        "UPDATE work_track_items SET linked_kind=?, linked_id=?, status=?, updated=? WHERE id=?",
        (linked_kind, cid, next_item_status, stamp, item_id),
    )
    db.execute("UPDATE work_tracks SET revision=revision+1, updated=? WHERE id=?", (stamp, tid))
    return {
        "ok": True,
        "mode": mode,
        "created_kind": linked_kind,
        "created_id": cid,
        "track": get_track_detail(db, tid),
    }


def on_candidate_confirmed(db, candidate_id: str) -> None:
    """When a split-created candidate is manually confirmed into a task, link its child track."""
    cid = str(candidate_id or "").strip()
    if not cid:
        return
    linked_items = rows(
        db,
        "SELECT id, track_id, line, title FROM work_track_items WHERE linked_kind='candidate' AND linked_id=?",
        (cid,),
    )
    if not linked_items:
        return
    stamp = now()
    for it in linked_items:
        db.execute(
            "UPDATE work_track_items SET linked_kind='task', updated=? WHERE id=?",
            (stamp, it["id"]),
        )
    first = linked_items[0]
    parent_tid = str(first["track_id"])
    existing = db.execute(
        "SELECT id, parent_track_id FROM work_tracks WHERE entity_kind='task' AND entity_id=?",
        (cid,),
    ).fetchone()
    if existing:
        if not str(existing["parent_track_id"] or ""):
            db.execute("UPDATE work_tracks SET parent_track_id=?, updated=? WHERE id=?", (parent_tid, stamp, existing["id"]))
    else:
        db.execute(
            """INSERT INTO work_tracks(
                 id, entity_kind, entity_id, line, track_state, progress_summary, next_action,
                 summary_source, summary_turn_ref, anchors_json, parent_track_id, snooze_until,
                 revision, created, updated, closed_at
               ) VALUES(?,?,?,?,'active','',?,'manual',0,'[]',?,0,1,?,?,0)""",
            (_new_track_id(), "task", cid, str(first.get("line") or ""), _clean_text(first.get("title"), 160), parent_tid, stamp, stamp),
        )


def cleanup_deleted_entity(db, entity_kind: str, entity_id: str) -> None:
    """Safely clean up work_tracks & dangling subtask links when a task/candidate/thread is deleted."""
    ek = str(entity_kind or "").strip().lower()
    eid = str(entity_id or "").strip()
    if not eid:
        return
    # Clear links pointing to this entity
    if ek in ("task", "candidate"):
        db.execute(
            "UPDATE work_track_items SET linked_kind='', linked_id='' WHERE linked_kind IN ('task','candidate') AND linked_id=?",
            (eid,),
        )
    else:
        db.execute(
            "UPDATE work_track_items SET linked_kind='', linked_id='' WHERE linked_kind=? AND linked_id=?",
            (ek, eid),
        )

    # Clear parent pointers on children before deleting this track
    if ek in VALID_ENTITY_KINDS:
        db.execute("DELETE FROM meta WHERE key=?", (_dismissed_key(ek, eid),))
        row = db.execute(
            "SELECT id FROM work_tracks WHERE entity_kind=? AND entity_id=?",
            (ek, eid),
        ).fetchone()
        if row:
            tid = str(row["id"])
            db.execute("UPDATE work_tracks SET parent_track_id='' WHERE parent_track_id=?", (tid,))
            db.execute("DELETE FROM work_track_items WHERE track_id=?", (tid,))
            db.execute("DELETE FROM work_tracks WHERE id=?", (tid,))


# ---------------------------------------------------------------------------
# Smart Unfinished-Matters Radar (New Sessions Only + Periodic Extraction)
# ---------------------------------------------------------------------------

def _latest_user_turn_ref(db, entity_kind: str, entity_id: str) -> int:
    if entity_kind == "task":
        r = db.execute(
            "SELECT MAX(id) AS mx FROM events WHERE task=? AND kind IN ('turn_user', 'agent_answer', 'plan_approved', 'plan_revised', 'resume')",
            (entity_id,),
        ).fetchone()
        return int(r["mx"] or 0) if r else 0
    r = db.execute(
        "SELECT MAX(rowid) AS mx FROM agent_messages WHERE thread=? AND role='user'",
        (entity_id,),
    ).fetchone()
    return int(r["mx"] or 0) if r else 0


def _latest_user_text(db, entity_kind: str, entity_id: str, host: dict[str, Any]) -> tuple[str, int]:
    if entity_kind == "task":
        cnt_row = db.execute(
            "SELECT count(*) AS cnt FROM events WHERE task=? AND kind='turn_user'",
            (entity_id,),
        ).fetchone()
        cnt = int(cnt_row["cnt"] or 0) if cnt_row else 0
        row = db.execute(
            "SELECT body FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC LIMIT 1",
            (entity_id,),
        ).fetchone()
        raw_user = _extract_turn_event_text(row["body"], keys=("prompt", "text", "body")) if row and row["body"] else ""
        txt = raw_user or str(host.get("body") or host.get("title") or "").strip()
        return txt, max(cnt, 1 if txt else 0)
    cnt_row = db.execute(
        "SELECT count(*) AS cnt FROM agent_messages WHERE thread=? AND role='user'",
        (entity_id,),
    ).fetchone()
    cnt = int(cnt_row["cnt"] or 0) if cnt_row else 0
    row = db.execute(
        "SELECT content FROM agent_messages WHERE thread=? AND role='user' ORDER BY rowid DESC LIMIT 1",
        (entity_id,),
    ).fetchone()
    txt = str(row["content"] or "").strip() if row and row["content"] else ""
    return txt, cnt


def _latest_assistant_text(db, entity_kind: str, entity_id: str) -> str:
    if entity_kind == "task":
        deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (entity_id,)).fetchone()
        if deliv and deliv["body"]:
            return str(deliv["body"])
        ev = db.execute(
            "SELECT body FROM events WHERE task=? AND kind='turn_assistant' ORDER BY id DESC LIMIT 1",
            (entity_id,),
        ).fetchone()
        if ev and ev["body"]:
            return _extract_turn_event_text(ev["body"], keys=("text", "body", "content"))
        step = db.execute(
            "SELECT output FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1",
            (entity_id,),
        ).fetchone()
        if step and step["output"]:
            return str(step["output"])
        return ""
    msg = db.execute(
        "SELECT content FROM agent_messages WHERE thread=? AND role='assistant' AND runtime<>'briefing' ORDER BY rowid DESC LIMIT 1",
        (entity_id,),
    ).fetchone()
    return str(msg["content"]) if msg and msg["content"] else ""


def assess_session_for_radar(
    db,
    entity_kind: str,
    entity_id: str,
    *,
    store_root=None,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """Deterministic zero-cost assessment of whether a session is an unfinished matter.

    Returns:
      decision: 'waiting_me' | 'active' | 'hold' | 'done' | 'cancelled' | 'ignore'
      confidence: 0..100
      reason: concise Chinese explanation
      draft: suggest_track_draft() payload when relevant
    """
    host = _resolve_host(db, entity_kind, entity_id)
    ek = host["entity_kind"]
    eid = str(host["id"])
    if int(host.get("archived_at") or 0) > 0:
        return {"decision": "ignore", "confidence": 0, "reason": "会话已归档", "draft": None}

    user_text, user_turns = _latest_user_text(db, ek, eid, host)
    asst_text = _latest_assistant_text(db, ek, eid)
    clean_asst = turn_distill.strip_protocol_blocks(asst_text)
    head_asst = clean_asst[:600]
    tail_asst = clean_asst[-1600:] if len(clean_asst) > 1600 else clean_asst

    # 1. Explicit user closure / cancel / hold commands in latest user turn
    if user_text:
        short_user = user_text.strip()
        if len(short_user) <= 60:
            if _USER_CANCEL_CUE_RE.search(short_user):
                return {"decision": "cancelled", "confidence": 95, "reason": "你在会话中明确取消了该事项", "draft": None}
            if _USER_DONE_CUE_RE.match(short_user):
                return {"decision": "done", "confidence": 95, "reason": "你在会话中已确认完成", "draft": None}
            if _USER_HOLD_CUE_RE.search(short_user):
                draft = suggest_track_draft(db, ek, eid, store_root=store_root)
                return {"decision": "hold", "confidence": 90, "reason": "你在会话中提到先暂缓处理", "draft": draft}

    # 2. Task-level explicit blocking / waiting / paused / in-progress signals
    host_status = str(host.get("status") or "")
    host_reason = str(host.get("reason") or "")
    has_pending_q = False
    has_takeover = False
    open_todo_items = 0
    if ek == "task":
        has_pending_q, has_takeover = _active_task_blocker_flags(db, eid, host_status, host_reason)
        tlist = task_todolist.get_todolist(db, eid)
        is_idle_shadow = bool(
            isinstance(tlist, dict)
            and tlist.get("mode") == "shadow"
            and tlist.get("source") == "heuristic"
            and host_status == "queued"
        )
        if tlist and not is_idle_shadow and isinstance(tlist.get("items"), list):
            open_todo_items = sum(
                1 for it in tlist["items"]
                if isinstance(it, dict) and str(it.get("status") or "") not in ("completed", "done", "skipped")
            )

    if has_takeover:
        draft = suggest_track_draft(db, ek, eid, store_root=store_root)
        return {"decision": "waiting_me", "confidence": 98, "reason": "等待你人工接管验证/登录", "draft": draft}
    if has_pending_q:
        draft = suggest_track_draft(db, ek, eid, store_root=store_root)
        return {"decision": "waiting_me", "confidence": 96, "reason": "含待你确认的问题或方案", "draft": draft}
    if ek == "task" and host_status in ("blocked", "paused"):
        draft = suggest_track_draft(db, ek, eid, store_root=store_root)
        reason = "任务执行已暂停，等待恢复" if host_status == "paused" else "任务遇到阻塞，需人工处理"
        return {"decision": "waiting_me", "confidence": 92, "reason": reason, "draft": draft}
    if ek == "task" and host_status == "publishing":
        draft = suggest_track_draft(db, ek, eid, store_root=store_root)
        return {"decision": "waiting_me", "confidence": 92, "reason": "阶段结果待最终交付确认", "draft": draft}

    # Skip trivial 1-turn greetings or empty threads
    if user_turns == 0 and not clean_asst.strip():
        return {"decision": "ignore", "confidence": 0, "reason": "空会话", "draft": None}
    if user_turns <= 1 and _TRIVIAL_PROMPT_RE.match(user_text or "") and len(clean_asst) < 300:
        return {"decision": "ignore", "confidence": 0, "reason": "简短闲聊或单次速查", "draft": None}

    # 3. Extract structured draft, self-review triage & signals from latest assistant prose
    draft = suggest_track_draft(db, ek, eid, store_root=store_root)
    review = review_unfinished_followup(db, ek, eid, raw_output=asst_text, store_root=store_root)
    suggested_items = draft.get("suggested_items") or []
    todo_payload = turn_distill._extract_todo_from_prose(clean_asst) if clean_asst.strip() else {"steps": [], "options": []}
    options = todo_payload.get("options") if isinstance(todo_payload.get("options"), list) else []
    open_steps = [s for s in (todo_payload.get("steps") or []) if isinstance(s, dict) and not s.get("done")]
    has_waiting_cue = bool(_WAITING_ME_CUE_RE.search(tail_asst))
    has_open_cue = bool(_OPEN_WORK_CUE_RE.search(tail_asst))
    has_done_cue = bool(
        _ASST_DONE_CUE_RE.search(head_asst)
        or _ASST_DONE_CUE_RE.search(tail_asst)
        or _EXPLICIT_NOOP_CLOSURE_RE.search(head_asst)
    )

    # Active running/queued non-trivial task
    if ek == "task" and host_status in ("running", "queued"):
        flow = str(host.get("flow") or "")
        body_len = len(str(host.get("body") or ""))
        if user_turns >= 2 or open_todo_items > 0 or (flow != "quick" and body_len >= 24) or body_len >= 60:
            reason = f"任务推进中（余 {open_todo_items} 步）" if open_todo_items > 0 else "任务正在后台推进中"
            return {"decision": "active", "confidence": 82, "reason": reason, "draft": draft}
        return {"decision": "ignore", "confidence": 40, "reason": "短时一次性任务执行中", "draft": draft}

    # Waiting-me cue or multiple options awaiting user decision
    if len(options) >= 2 or (has_waiting_cue and not has_done_cue):
        reason = f"自审需你拍板：有 {len(options)} 个可选方向" if len(options) >= 2 else "回复中有待你确认的后续选择"
        return {"decision": "waiting_me", "confidence": 90, "reason": reason, "draft": draft}
    if has_waiting_cue and (len(open_steps) >= 1 or has_open_cue):
        return {"decision": "waiting_me", "confidence": 85, "reason": "已完成阶段工作，待你确认下一步", "draft": draft}

    # Self-review verdict for approval-gated items
    if review["approval_items"]:
        ap_reason = (
            review["reason"]
            if review["action"] == "waiting_me"
            else f"自审需你审批：{review['approval_items'][0]['reason']}"
        )
        return {"decision": "waiting_me", "confidence": 86, "reason": _clean_text(ap_reason, 120), "draft": draft}

    # Self-review verdict for actionable local follow-up items (when idle / not yet auto-continued)
    if review["auto_items"]:
        cnt = len(review["auto_items"])
        return {
            "decision": "active",
            "confidence": 84,
            "reason": f"自审识别 {cnt} 项低风险可续做事项（可免审批直接执行）",
            "draft": draft,
        }

    # Self-review verdict when ONLY external verification/person wait remains
    if review["external_items"]:
        return {
            "decision": "waiting_ext",
            "confidence": 84,
            "reason": review["reason"],
            "draft": draft,
        }

    # Self-review confirmed closed: no remaining steps/options/actionable items
    if (
        review["action"] == "done"
        and not open_steps
        and not options
        and open_todo_items == 0
        and not has_waiting_cue
        and (has_done_cue or (ek == "task" and host_status == "done" and not suggested_items))
    ):
        return {"decision": "done", "confidence": 88, "reason": "自审确认事项已完成闭环，无剩余必做项", "draft": draft}

    # Explicit completion check: task delivered cleanly with completion cues and NO open steps/options
    if has_done_cue and not open_steps and not options and open_todo_items == 0 and not review["auto_items"]:
        return {"decision": "done", "confidence": 88, "reason": "对话显示事项已完成闭环", "draft": draft}

    # Open checklist steps / multi-turn ongoing work
    if len(open_steps) >= 1 or open_todo_items >= 1:
        cnt = max(len(open_steps), open_todo_items)
        return {"decision": "active", "confidence": 84, "reason": f"提炼出 {cnt} 项未完成步骤", "draft": draft}

    if user_turns >= 2:
        if has_open_cue or len(suggested_items) >= 1:
            return {"decision": "active", "confidence": 78, "reason": f"多轮待续做（第 {user_turns} 轮，尚有后续事项）", "draft": draft}
        # Multi-turn task/thread without explicit completion phrase: still ongoing if substantive
        if not has_done_cue and (len(clean_asst) >= 160 or ek == "thread"):
            return {"decision": "active", "confidence": 70, "reason": f"多轮持续沟通（第 {user_turns} 轮，尚未收尾）", "draft": draft}
        return {"decision": "done", "confidence": 76, "reason": "本轮已交付且无剩余待办", "draft": draft}

    # Single-turn substantial task/thread with explicit open next steps (skip pure optional footnotes)
    if has_open_cue and not review["skipped_items"] and (len(clean_asst) >= 180 or len(suggested_items) >= 1):
        return {"decision": "active", "confidence": 72, "reason": "回复包含待跟进的下一步事项", "draft": draft}

    # Otherwise: completed 1-shot Q&A -> do not create noise; auto-close if already auto-tracked
    if ek == "task" and host_status == "done":
        return {"decision": "done", "confidence": 78, "reason": "单轮任务已交付完成", "draft": draft}
    return {"decision": "ignore", "confidence": 20, "reason": "单次问答，无需纳入未竟事项", "draft": draft}


def is_internal_bot_or_matter_thread(db, thread_id: str) -> bool:
    """Return True if `thread_id` is an internal Veeco Bot / Bot Group / Bot Matter thread.

    Internal Bot orchestration threads (e.g. the persistent main Veeco Bot chat,
    sub-bot group threads, or a task/feishu/team matter's dedicated conversation
    thread) must NOT be captured as standalone `work_tracks` — they would either
    pollute tracking with the main chat itself or duplicate the task matter card.
    """
    tid = str(thread_id or "").strip()
    if not tid:
        return False
    try:
        if db.execute("SELECT 1 FROM meta WHERE key=?", (f"bot:thread:{tid}",)).fetchone():
            return True
        if db.execute(
            "SELECT 1 FROM meta WHERE key='veeco_bot:active_thread_id' AND value=?",
            (tid,),
        ).fetchone():
            return True
    except sqlite3.OperationalError:
        pass
    try:
        if db.execute("SELECT 1 FROM bot_group_members WHERE thread_id=? LIMIT 1", (tid,)).fetchone():
            return True
    except sqlite3.OperationalError:
        pass
    try:
        if db.execute(
            """SELECT 1 FROM bot_matters
               WHERE thread_id=? AND source_fingerprint NOT LIKE 'track:%'
               LIMIT 1""",
            (tid,),
        ).fetchone():
            return True
    except sqlite3.OperationalError:
        pass
    return False


def auto_sync_entity(
    db,
    entity_kind: str,
    entity_id: str,
    *,
    store_root=None,
    now_ts: int | None = None,
    respect_cutoff: bool = True,
) -> dict[str, Any]:
    """Automatically assess and sync one session into `work_tracks` (new sessions only).

    Guarantees:
    - Never backfills historical sessions (`created < radar_since_ts`) unless already tracked.
    - Never reopens user `cancelled` or dismissed sessions.
    - Respects user `hold` / `done` overrides unless snooze is due or user sent a new turn.
    - Automatically transitions `auto` tracks to `done` once completed.
    - Never overwrites user hand-written `progress_summary` / `next_action` (`summary_source='manual'`).
    """
    ek = str(entity_kind or "").strip().lower()
    eid = str(entity_id or "").strip()
    if ek not in VALID_ENTITY_KINDS or not eid:
        return {"action": "skip_invalid"}
    cur_ts = now() if now_ts is None else int(now_ts)
    try:
        host = _resolve_host(db, ek, eid)
    except Problem:
        return {"action": "skip_missing"}

    existing_row = db.execute(
        "SELECT * FROM work_tracks WHERE entity_kind=? AND entity_id=?",
        (ek, eid),
    ).fetchone()
    existing = dict(existing_row) if existing_row else None

    # Never capture internal Veeco Bot / Bot Group / Bot Matter threads as standalone work_tracks;
    # self-heal any previously leaked auto-tracks by closing them cleanly.
    if ek == "thread" and is_internal_bot_or_matter_thread(db, eid):
        if existing is None:
            return {"action": "skip_internal_thread"}
        tid = str(existing["id"])
        cur_state = str(existing.get("track_state") or "active")
        origin = str(existing.get("origin") or "manual")
        if origin == "auto" and cur_state in OPEN_TRACK_STATES:
            _prune_stale_auto_items(db, tid, keep_titles=set())
            db.execute(
                """UPDATE work_tracks
                   SET track_state='done', next_action='', auto_reason=?,
                       last_extracted_at=?, revision=revision+1, updated=?, closed_at=?
                   WHERE id=?""",
                ("内部 Bot/事项会话，已自动移出未竟追踪", cur_ts, cur_ts, cur_ts, tid),
            )
            return {"action": "auto_closed", "track_id": tid, "state": "done"}
        return {"action": "skip_internal_thread", "track_id": tid}

    latest_ref = _latest_turn_ref(db, ek, eid)
    latest_user_ref = _latest_user_turn_ref(db, ek, eid)

    # Zero-backfill guard: never scan historical sessions that have no existing track
    if existing is None:
        if _is_dismissed(db, ek, eid):
            return {"action": "skip_dismissed"}
        if respect_cutoff:
            cutoff = get_radar_since_ts(db)
            host_created = int(host.get("created") or 0)
            if host_created < cutoff:
                return {"action": "skip_historical"}
    else:
        tid = str(existing["id"])
        cur_state = str(existing.get("track_state") or "active")
        origin = str(existing.get("origin") or "manual")
        user_override = int(existing.get("user_override") or 0)
        override_ref = int(existing.get("override_turn_ref") or 0)
        snooze_until = int(existing.get("snooze_until") or 0)

        # User explicitly cancelled -> permanent tombstone unless user manually reopens
        if cur_state == "cancelled":
            return {"action": "skip_cancelled", "track_id": tid}

        # Scheduled hold/waiting_ext revisit time reached -> wake up into waiting_me
        if cur_state in HOLD_TRACK_STATES and snooze_until > 0 and snooze_until <= cur_ts:
            db.execute(
                """UPDATE work_tracks
                   SET track_state='waiting_me', snooze_until=0, user_override=0, override_turn_ref=0,
                       auto_reason=?, last_extracted_at=?, revision=revision+1, updated=?, closed_at=0
                   WHERE id=?""",
                ("已到设定的复查时间", cur_ts, cur_ts, tid),
            )
            return {"action": "woken", "track_id": tid, "state": "waiting_me"}

        # If user archived the host session, auto-close auto-tracked rows
        if int(host.get("archived_at") or 0) > 0:
            if origin == "auto" and cur_state in OPEN_TRACK_STATES:
                db.execute(
                    """UPDATE work_tracks
                       SET track_state='done', auto_reason=?, last_extracted_at=?, revision=revision+1, updated=?, closed_at=?
                       WHERE id=?""",
                    ("会话已归档，自动移出未竟事项", cur_ts, cur_ts, cur_ts, tid),
                )
                return {"action": "auto_closed", "track_id": tid, "state": "done"}
            return {"action": "skip_archived", "track_id": tid}

        # Respect manual hold/done unless user sent a brand new message after override
        has_new_user_turn = bool(latest_user_ref > 0 and latest_user_ref > override_ref)
        if user_override and cur_state in (HOLD_TRACK_STATES | {"done"}) and not has_new_user_turn:
            db.execute("UPDATE work_tracks SET last_extracted_at=? WHERE id=?", (cur_ts, tid))
            return {"action": "skip_user_override", "track_id": tid}

    assess = assess_session_for_radar(db, ek, eid, store_root=store_root, now_ts=cur_ts)
    decision = str(assess.get("decision") or "ignore")
    confidence = int(assess.get("confidence") or 0)
    reason = _clean_text(assess.get("reason") or "", 120)
    draft = assess.get("draft") if isinstance(assess.get("draft"), dict) else None

    if existing is None:
        if decision not in ("waiting_me", "active", "waiting_ext") or confidence < 60:
            return {"action": "ignored", "decision": decision}
        draft = draft or suggest_track_draft(db, ek, eid, store_root=store_root)
        tid = _new_track_id()
        anchors = _parse_anchors(draft.get("suggested_anchors") or [])
        db.execute(
            """INSERT INTO work_tracks(
                 id, entity_kind, entity_id, line, track_state, progress_summary, next_action,
                 summary_source, summary_turn_ref, anchors_json, parent_track_id, snooze_until,
                 origin, user_override, override_turn_ref, confidence, auto_reason, last_extracted_at,
                 revision, created, updated, closed_at
               ) VALUES(?,?,?,?,?,?,?,'distill',?,?,'',0,'auto',0,0,?,?,?,1,?,?,0)""",
            (
                tid,
                ek,
                eid,
                str(host.get("line") or ""),
                decision,
                _clean_text(draft.get("progress_summary"), 280),
                _clean_text(draft.get("next_action"), 160),
                latest_ref,
                json.dumps(anchors, ensure_ascii=False),
                confidence,
                reason,
                cur_ts,
                cur_ts,
                cur_ts,
            ),
        )
        items_to_add = draft.get("suggested_items") or []
        if items_to_add:
            _insert_items(db, tid, str(host.get("line") or ""), items_to_add, stamp=cur_ts)
        return {"action": "created", "track_id": tid, "state": decision}

    # Existing track update
    tid = str(existing["id"])
    cur_state = str(existing.get("track_state") or "active")
    origin = str(existing.get("origin") or "manual")
    summary_source = str(existing.get("summary_source") or "manual")
    summary_ref = int(existing.get("summary_turn_ref") or 0)

    next_state = cur_state
    host_status = str(host.get("status") or "")
    is_live_task = (ek == "task" and host_status in ("running", "queued"))
    if origin == "auto":
        if is_live_task and decision in ("active", "ignore"):
            next_state = "active"
        elif decision in ("done", "cancelled", "hold", "waiting_ext", "waiting_me", "active"):
            next_state = decision
    else:
        # Manual track: never auto-close unless user explicitly said done/cancel in latest turn
        if decision in ("done", "cancelled") and confidence >= 95:
            next_state = decision
        elif cur_state == "active" and decision == "waiting_me" and confidence >= 90:
            next_state = "waiting_me"
        elif cur_state == "waiting_me" and is_live_task and decision in ("active", "ignore"):
            next_state = "active"
        elif cur_state == "waiting_me" and decision not in ("waiting_me", "hold", "cancelled") and str(existing.get("auto_reason") or "").strip():
            next_state = "active"

    progress_summary = str(existing.get("progress_summary") or "")
    next_action = str(existing.get("next_action") or "")
    anchors_json = str(existing.get("anchors_json") or "[]")
    next_summary_ref = summary_ref

    # Refresh extracted summary whenever not hand-edited (`summary_source != 'manual'`),
    # and always clear stale auto-extracted `next_action` and obsolete `todo` items when closing.
    pruned_items = 0
    if summary_source != "manual":
        has_new_turn = bool(latest_ref > summary_ref)
        draft = draft or suggest_track_draft(db, ek, eid, store_root=store_root)
        if draft.get("progress_summary"):
            progress_summary = _clean_text(draft.get("progress_summary"), 280)
        if next_state in CLOSED_TRACK_STATES:
            next_action = ""
        else:
            next_action = _clean_text(draft.get("next_action") or "", 160)
        if draft.get("suggested_anchors") and anchors_json in ("", "[]"):
            anchors_json = json.dumps(_parse_anchors(draft.get("suggested_anchors")), ensure_ascii=False)
        if latest_ref > 0:
            next_summary_ref = max(summary_ref, latest_ref)
        is_auto_unoverridden = (origin == "auto" and not int(existing.get("user_override") or 0))
        if is_auto_unoverridden and next_state in CLOSED_TRACK_STATES:
            pruned_items = _prune_stale_auto_items(db, tid, keep_titles=set())
        elif is_auto_unoverridden and next_state in ACTIONABLE_TRACK_STATES:
            keep_titles = {
                str(x.get("title") or "").strip().lower()
                for x in (draft.get("suggested_items") or [])
                if isinstance(x, dict) and str(x.get("title") or "").strip()
            }
            pruned_items = _prune_stale_auto_items(db, tid, keep_titles=keep_titles)
        if has_new_turn and next_state in ACTIONABLE_TRACK_STATES and draft.get("suggested_items"):
            _insert_items(db, tid, str(existing.get("line") or host.get("line") or ""), draft["suggested_items"], stamp=cur_ts)

    closed_at = int(existing.get("closed_at") or 0)
    if next_state in CLOSED_TRACK_STATES and cur_state not in CLOSED_TRACK_STATES:
        closed_at = cur_ts
    elif next_state not in CLOSED_TRACK_STATES:
        closed_at = 0

    if is_live_task and next_state == "active":
        next_auto_reason = reason if decision == "active" else "任务正在后台推进中"
    elif origin != "auto" and next_state == "active" and decision != "active":
        next_auto_reason = ""
    elif origin != "auto" and next_state == cur_state and decision != next_state:
        next_auto_reason = str(existing.get("auto_reason") or "")
    else:
        next_auto_reason = reason or str(existing.get("auto_reason") or "")

    cur_line = str(existing.get("line") or "")
    host_line = str(host.get("line") or "")
    next_line = host_line if host_line != cur_line else cur_line

    changed = (
        next_state != cur_state
        or next_line != cur_line
        or progress_summary != str(existing.get("progress_summary") or "")
        or next_action != str(existing.get("next_action") or "")
        or next_auto_reason != str(existing.get("auto_reason") or "")
        or pruned_items > 0
    )
    next_rev = int(existing.get("revision") or 1) + (1 if changed else 0)
    next_updated = cur_ts if changed else int(existing.get("updated") or cur_ts)
    next_override = 0 if (next_state in ACTIONABLE_TRACK_STATES and cur_state != next_state) else int(existing.get("user_override") or 0)

    db.execute(
        """UPDATE work_tracks
           SET line=?, track_state=?, progress_summary=?, next_action=?, summary_turn_ref=?, anchors_json=?,
               user_override=?, confidence=?, auto_reason=?, last_extracted_at=?, revision=?, updated=?, closed_at=?
           WHERE id=?""",
        (
            next_line,
            next_state,
            progress_summary,
            next_action,
            next_summary_ref,
            anchors_json,
            next_override,
            confidence if origin == "auto" else int(existing.get("confidence") or 100),
            next_auto_reason,
            cur_ts,
            next_rev,
            next_updated,
            closed_at,
            tid,
        ),
    )
    if next_line != cur_line:
        db.execute("UPDATE work_track_items SET line=?, updated=? WHERE track_id=?", (next_line, cur_ts, tid))
    if next_state in CLOSED_TRACK_STATES and cur_state not in CLOSED_TRACK_STATES:
        return {"action": "auto_closed", "track_id": tid, "state": next_state}
    return {"action": "updated" if changed else "unchanged", "track_id": tid, "state": next_state}


def sweep_new_sessions_in_db(db, *, store_root=None, now_ts: int | None = None, limit: int = 80) -> dict[str, Any]:
    """Transaction-local sweep of new sessions (`created >= radar_since_ts`) plus due snoozes."""
    cur_ts = now() if now_ts is None else int(now_ts)
    stats = {"checked": 0, "created": 0, "updated": 0, "auto_closed": 0, "woken": 0}
    cutoff = get_radar_since_ts(db)
    targets: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _push(ek: str, eid: str) -> None:
        pair = (ek, str(eid))
        if pair not in seen:
            seen.add(pair)
            targets.append(pair)

    # 1. Due hold/waiting_ext tracks (even if created before cutoff)
    for r in rows(
        db,
        """SELECT entity_kind, entity_id FROM work_tracks
           WHERE track_state IN ('hold', 'waiting_ext') AND snooze_until > 0 AND snooze_until <= ?""",
        (cur_ts,),
    ):
        _push(str(r["entity_kind"]), str(r["entity_id"]))

    # 2. Existing open tracks (manual or auto: reconcile live state & completion without backfilling untracked history)
    for r in rows(
        db,
        """SELECT entity_kind, entity_id FROM work_tracks
           WHERE track_state IN ('waiting_me', 'active', 'hold', 'waiting_ext')
           ORDER BY updated DESC LIMIT ?""",
        (limit,),
    ):
        _push(str(r["entity_kind"]), str(r["entity_id"]))

    # 3. New non-archived tasks created >= cutoff
    for r in rows(
        db,
        """SELECT t.id FROM tasks t
           LEFT JOIN meta m ON m.key = 'archive:task:' || t.id
           WHERE t.created >= ? AND m.value IS NULL
           ORDER BY t.updated DESC LIMIT ?""",
        (cutoff, limit),
    ):
        _push("task", str(r["id"]))

    # 4. New non-archived agent threads created >= cutoff (excluding internal Bot/Secretary/Group threads)
    for r in rows(
        db,
        """SELECT th.id FROM agent_threads th
           LEFT JOIN meta m ON m.key = 'archive:thread:' || th.id
           WHERE th.created >= ? AND m.value IS NULL
             AND NOT EXISTS (SELECT 1 FROM meta mb WHERE mb.key = 'bot:thread:' || th.id)
             AND NOT EXISTS (SELECT 1 FROM meta ma WHERE ma.key = 'veeco_bot:active_thread_id' AND ma.value = th.id)
             AND NOT EXISTS (SELECT 1 FROM bot_matters bm WHERE bm.thread_id = th.id AND bm.source_fingerprint NOT LIKE 'track:%')
           ORDER BY th.updated DESC LIMIT ?""",
        (cutoff, limit),
    ):
        tid_cand = str(r["id"])
        if not is_internal_bot_or_matter_thread(db, tid_cand):
            _push("thread", tid_cand)

    for ek, eid in targets:
        stats["checked"] += 1
        try:
            res = auto_sync_entity(db, ek, eid, store_root=store_root, now_ts=cur_ts, respect_cutoff=True)
        except Exception:
            continue
        act = str(res.get("action") or "")
        if act in stats:
            stats[act] += 1

    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (RADAR_LAST_SWEEP_META_KEY, str(cur_ts)),
    )
    radar = get_radar_status(db)
    return {"ok": True, **stats, "radar": radar}


def sweep_new_sessions(store_obj, *, now_ts: int | None = None, limit: int = 80) -> dict[str, Any]:
    """Periodic extraction sweep: inspects ONLY new sessions (`created >= radar_since_ts`) plus due snoozes."""
    with store_obj.tx() as db:
        return sweep_new_sessions_in_db(db, store_root=store_obj.root, now_ts=now_ts, limit=limit)


def build_auto_continue_material(
    auto_items: list[dict[str, Any]],
    *,
    prev_summary: str = "",
    skipped_approval: list[dict[str, Any]] | None = None,
) -> str:
    """Build internal material prompt instructing the agent to execute self-reviewed follow-up items."""
    lines = [
        f"{TRACK_AUTO_CONTINUE_PREFIX}中枢对本轮提炼出的未竟/建议补充项完成了自审，确认以下 {len(auto_items)} 项属于低风险、可逆且高价值的本地补充内容（不涉及高风险/生产变更、主观偏好或缺失私有信息），免审批直接续做："
    ]
    for idx, it in enumerate(auto_items[:4], 1):
        title = _clean_text(it.get("title") or "", 140)
        note = _clean_text(it.get("note") or "", 180)
        lines.append(f"{idx}. {title}" + (f"（{note}）" if note else ""))
    if prev_summary:
        lines.append(f"\n上一阶段已产出要点：{prev_summary[:500]}")
    if skipped_approval:
        held = "；".join(_clean_text(x.get("title") or "", 80) for x in skipped_approval[:3] if x.get("title"))
        if held:
            lines.append(f"注意：以下需人工审批或外部确认的事项不得擅自执行，仅在最终回复末尾简要列出：{held}")
    lines.append(
        "\n执行要求：请直接在当前工作区完成上述免审批项并做必要验证，然后输出一份整合后的完整最终回复（包含上一阶段成果与本次自动补充结果，结尾一句说明自审已顺手补齐的内容），不要再次停下汇报小步进展或反问确认。"
    )
    return "\n".join(lines)


def trigger_track_self_review(db, track_id: str, *, store_root=None) -> dict[str, Any]:
    """Manually trigger self-review on an existing track: auto-continue low-risk items or reclassify state."""
    tid = str(track_id or "").strip()
    track = one(db, "SELECT * FROM work_tracks WHERE id=?", (tid,))
    ek = str(track["entity_kind"])
    eid = str(track["entity_id"])
    host = _resolve_host(db, ek, eid)
    if ek == "task" and str(host.get("status") or "") in ("running", "queued"):
        return {
            "ok": True,
            "verdict": "running",
            "continued": False,
            "message": "该任务正在后台自动执行中，无需重复触发",
            "track": get_track_detail(db, tid),
        }

    review = review_unfinished_followup(db, ek, eid, store_root=store_root, prior_auto_count=0)
    action = str(review.get("action") or "done")
    cur_ts = now()
    continued = False
    message = str(review.get("reason") or "已完成自审")

    if action == "auto_execute" and ek == "task" and review.get("auto_items"):
        auto_items = review["auto_items"]
        prev_summary = str(track.get("progress_summary") or "")
        prompt = build_auto_continue_material(
            auto_items,
            prev_summary=prev_summary,
            skipped_approval=(review.get("approval_items") or []) + (review.get("external_items") or []),
        )
        store.continue_task(db, eid, {"prompt": prompt})
        db.execute(
            """UPDATE work_tracks
               SET track_state='active', auto_reason=?, next_action=?, last_extracted_at=?,
                   revision=revision+1, updated=?, closed_at=0
               WHERE id=?""",
            (
                _clean_text(f"自审通过，已自动续做 {len(auto_items)} 项低风险补充内容", 120),
                _clean_text(auto_items[0]["title"], 160),
                cur_ts,
                cur_ts,
                tid,
            ),
        )
        continued = True
        message = f"自审通过：已免审批自动续做 {len(auto_items)} 项（{auto_items[0]['title'][:36]}）"
    else:
        target_state = (
            "waiting_me" if action == "waiting_me"
            else ("waiting_ext" if action == "waiting_ext"
                  else ("done" if action == "done" else str(track.get("track_state") or "active")))
        )
        if target_state in CLOSED_TRACK_STATES:
            next_act = ""
            if str(track.get("origin") or "manual") == "auto":
                _prune_stale_auto_items(db, tid, keep_titles=set())
        else:
            next_act = str(review.get("next_action") or track.get("next_action") or "")
        closed_at = cur_ts if target_state == "done" else 0
        db.execute(
            """UPDATE work_tracks
               SET track_state=?, auto_reason=?, next_action=?, last_extracted_at=?,
                   revision=revision+1, updated=?, closed_at=?
               WHERE id=?""",
            (
                target_state,
                _clean_text(review.get("reason") or "", 120),
                _clean_text(next_act, 160),
                cur_ts,
                cur_ts,
                closed_at,
                tid,
            ),
        )
        if target_state == "waiting_ext":
            message = "自审判定为等待外部确认，已切为「等待外部」"
        elif target_state == "waiting_me":
            message = f"{review.get('reason') or '自审判定需你审批'}，已切为「待我处理」"
        elif target_state == "done":
            message = "自审无剩余必做项，已自动标为完成并移出未竟事项"

    return {
        "ok": True,
        "verdict": action,
        "continued": continued,
        "message": message,
        "review": review,
        "track": get_track_detail(db, tid),
    }


def poll_loop(store_obj, stop) -> None:
    """Background daemon loop for periodic unfinished-matters extraction."""
    if stop.wait(5):
        return
    while not stop.is_set():
        try:
            sweep_new_sessions(store_obj)
        except Exception:
            pass
        stop.wait(RADAR_SWEEP_INTERVAL_SEC)
