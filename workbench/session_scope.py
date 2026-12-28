"""Strict default-deny authorization & payload filtering for line-scoped peer sessions (`P0-2`, `VEECO-PROD-002`)."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .store import Problem


def is_line_scoped(sinfo: dict[str, Any] | None) -> bool:
    return bool(isinstance(sinfo, dict) and str(sinfo.get("access_scope") or "full") == "lines")


def session_scope_cache_tag(sinfo: dict[str, Any] | None) -> tuple[Any, ...]:
    if not is_line_scoped(sinfo):
        return ("full", (), True)
    allowed = tuple(sorted(str(x) for x in (sinfo or {}).get("allowed_lines") or [] if str(x or "").strip()))
    return ("lines", allowed, bool((sinfo or {}).get("allow_host_exec")))


def _assert_line_in_allowed(line_val: str, allowed: set[str], label: str = "该工作线") -> None:
    clean = str(line_val or "").strip()
    if not clean or clean not in allowed:
        raise Problem(f"当前协作会话无权访问{label}（仅限授权工作线：{', '.join(sorted(allowed)) or '无'}）", 403)


def _lookup_line(db, sql: str, params: tuple[Any, ...], not_found_msg: str = "目标对象不存在") -> str:
    row = db.execute(sql, params).fetchone()
    if not row:
        raise Problem(not_found_msg, 404)
    return str(row[0] or "")


def enforce_scoped_endpoint_access(
    db,
    raw_path_with_query: str,
    method: str,
    data: dict[str, Any] | None,
    sinfo: dict[str, Any] | None,
    *,
    headers: Any = None,
) -> None:
    """Default-Deny allowlist gate executed on every authenticated request when `access_scope == 'lines'` (`P0-2`)."""
    if not is_line_scoped(sinfo):
        return
    allowed = {str(x).strip() for x in ((sinfo or {}).get("allowed_lines") or []) if str(x or "").strip()}
    if not allowed:
        raise Problem("当前协作会话未绑定任何已授权工作线", 403)
    allow_exec = bool((sinfo or {}).get("allow_host_exec"))

    parsed = urlsplit(str(raw_path_with_query or "/"))
    path = parsed.path or "/"
    qs = parse_qs(parsed.query)
    verb = str(method or "GET").upper()
    payload = data if isinstance(data, dict) else {}

    if path == "/api/send/receipt" and verb == "POST":
        # Receipt keys include authenticated session, allowed lines and execution grant.
        return

    def _assert_scoped_owner_bot(raw_bid: Any) -> None:
        bid = str(raw_bid or "").strip()
        if not bid:
            return
        if bid == "master":
            raise Problem("当前协作会话仅限在已授权工作线分身操作，无权访问或归属宿主全局主 Bot", 403)
        m_row = db.execute(
            "SELECT line, is_master FROM bot_group_members WHERE id=? AND archived=0",
            (bid,),
        ).fetchone()
        if not m_row or bool(m_row[1]):
            raise Problem("无权访问该 Bot", 403)
        _assert_line_in_allowed(str(m_row[0] or ""), allowed)

    def _assert_not_master_thread(th_id: str) -> None:
        clean_th = str(th_id or "").strip()
        if not clean_th:
            return
        master_act = db.execute(
            "SELECT value FROM meta WHERE key IN ('veeco_bot:active_thread_id', 'bot_hub:thread_id')"
        ).fetchall()
        if any(str(r[0] or "").strip() == clean_th for r in master_act):
            raise Problem("当前协作会话无权访问宿主全局主 Bot 会话", 403)
        owner_m = db.execute(
            "SELECT value FROM meta WHERE key=?",
            ("bot:thread_member:" + clean_th,),
        ).fetchone()
        if owner_m and str(owner_m[0] or "").strip() == "master":
            raise Problem("当前协作会话无权访问宿主全局主 Bot 会话", 403)
        m_th = db.execute(
            "SELECT 1 FROM bot_group_members WHERE thread_id=? AND is_master=1",
            (clean_th,),
        ).fetchone()
        if m_th:
            raise Problem("当前协作会话无权访问宿主全局主 Bot 会话", 403)

    # ── 1. Read-only global/filtered endpoints ──
    if verb == "GET":
        if path in (
            "/api/state",
            "/api/bot/v4/workspace",
            "/api/bot/group",
            "/api/terminal/info",
            "/api/office/skins",
            "/api/ui/prefs",
        ):
            q_line = str((qs.get("line") or [""])[0] or "").strip()
            if q_line and q_line != "all" and q_line not in allowed:
                _assert_line_in_allowed(q_line, allowed)
            if path == "/api/bot/v4/workspace":
                _assert_scoped_owner_bot((qs.get("owner_bot") or [""])[0])
            return

        if path in ("/api/search/chats", "/api/artifacts", "/api/tracks"):
            q_line = str((qs.get("line") or [""])[0] or "").strip()
            if q_line and q_line != "all":
                _assert_line_in_allowed(q_line, allowed)
            return

        if path in ("/api/line/files", "/api/line/tree", "/api/line/file-preview", "/api/line/file-raw", "/api/line/git"):
            q_line = str((qs.get("line") or [""])[0] or "").strip()
            _assert_line_in_allowed(q_line, allowed)
            return

        if path.startswith("/api/line/context/"):
            lid = path.removeprefix("/api/line/context/").strip("/")
            _assert_line_in_allowed(lid, allowed)
            return

        if path.startswith("/api/candidate/"):
            cid = path.removeprefix("/api/candidate/").strip("/")
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (cid,)), allowed)
            return

        if path.startswith("/api/task/"):
            rem = path.removeprefix("/api/task/").strip("/")
            tid = rem.split("/", 1)[0].strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (tid,)), allowed)
            return

        if path == "/api/daemons/active":
            q_line = str((qs.get("line") or [""])[0] or "").strip()
            if q_line and q_line != "all":
                _assert_line_in_allowed(q_line, allowed)
            return

        if path.startswith("/api/tasks/") and path.endswith("/daemons"):
            tid = path.removeprefix("/api/tasks/").removesuffix("/daemons").strip("/")
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM tasks WHERE id=?", (tid,)), allowed)
            return

        if path.startswith("/api/daemons/") and path.endswith("/logs"):
            did = path.removeprefix("/api/daemons/").removesuffix("/logs").strip("/")
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM task_daemons WHERE id=?", (did,)), allowed)
            return

        if path.startswith("/api/goal/"):
            gid = path.removeprefix("/api/goal/").strip("/")
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM goals WHERE id=?", (gid,)), allowed)
            return

        if path.startswith("/api/agent/thread/"):
            th_id = path.removeprefix("/api/agent/thread/").strip("/")
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM agent_threads WHERE id=?", (th_id,)), allowed)
            return

        if path.startswith("/api/bot/group/members/") and path.endswith("/thread"):
            mid = path.removeprefix("/api/bot/group/members/").removesuffix("/thread").strip("/")
            if mid == "master":
                raise Problem("当前协作会话无权查看宿主全局主 Bot 历史，请切换至授权工作线分身", 403)
            m_row = db.execute("SELECT line, is_master FROM bot_group_members WHERE id=?", (mid,)).fetchone()
            if not m_row or int(m_row["is_master"] or 0) == 1:
                raise Problem("无权访问该 Bot 会话", 403)
            _assert_line_in_allowed(str(m_row["line"] or ""), allowed)
            return

        if path.startswith("/api/bot/matters/"):
            rem = path.removeprefix("/api/bot/matters/").strip("/")
            mid = rem.split("/", 1)[0].strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM bot_matters WHERE id=?", (mid,)), allowed)
            return

        if path.startswith("/api/artifact/") and (path.endswith("/raw") or path.endswith("/preview") or path.endswith("/html-preview")):
            aid = path.removeprefix("/api/artifact/").rsplit("/", 1)[0].strip("/")
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM task_artifacts WHERE id=?", (aid,)), allowed)
            return

    if verb == "HEAD" and path.startswith("/api/artifact/") and path.endswith("/raw"):
        aid = path.removeprefix("/api/artifact/").removesuffix("/raw").strip("/")
        _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM task_artifacts WHERE id=?", (aid,)), allowed)
        return

    if verb in ("GET", "HEAD") and path.startswith("/api/office/upload/"):
        aid = path.removeprefix("/api/office/upload/").strip("/")
        row = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
        if not row or not row[0]:
            raise Problem("附件不存在", 404)
        try:
            um = json.loads(row[0])
        except (ValueError, TypeError):
            um = {}
        _assert_line_in_allowed(str((um or {}).get("line") or ""), allowed, "该附件")
        return

    # ── 2. Authorized workline mutations ──
    if verb == "POST":
        if path in ("/api/candidate", "/api/candidate/run"):
            req_line = str(payload.get("line") or "").strip()
            _assert_line_in_allowed(req_line, allowed)
            _assert_scoped_owner_bot(payload.get("owner_bot_id"))
            payload["auto_line"] = False
            if not allow_exec:
                payload["exec_mode"] = "sandbox"
            return

        if path == "/api/bot/thread/record-task":
            req_line = str(payload.get("line") or "").strip()
            if req_line:
                _assert_line_in_allowed(req_line, allowed)
            _assert_scoped_owner_bot(payload.get("bot_id") or payload.get("owner_bot_id"))
            item_id = str(payload.get("task_id") or payload.get("candidate_id") or "").strip()
            if not item_id:
                raise Problem("缺少任务或候选 ID", 400)
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (item_id,)), allowed)
            th_id = str(payload.get("thread_id") or "").strip()
            if not th_id:
                raise Problem("受限协作会话必须指定已授权工作线分身会话", 403)
            _assert_not_master_thread(th_id)
            th_row = db.execute("SELECT line FROM agent_threads WHERE id=?", (th_id,)).fetchone()
            if not th_row:
                raise Problem("会话不存在", 404)
            th_line = str(th_row[0] or "").strip()
            if not th_line:
                mat_row = db.execute("SELECT line FROM bot_matters WHERE thread_id=? LIMIT 1", (th_id,)).fetchone()
                th_line = str((mat_row[0] if mat_row else "") or "").strip()
            _assert_line_in_allowed(th_line, allowed)
            return

        if path == "/api/confirm":
            items = payload.get("items") if isinstance(payload.get("items"), list) else []
            if not items:
                raise Problem("请选择待确认项")
            for it in items:
                cid = str((it.get("id") if isinstance(it, dict) else it) or "").strip()
                _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (cid,)), allowed)
            return

        if path in (
            "/api/task/action",
            "/api/task/followup",
            "/api/task/question/answer",
            "/api/task/plan/confirm",
            "/api/task/queue/add",
            "/api/task/queue/edit",
            "/api/task/queue/delete",
            "/api/task/queue/steer",
            "/api/task/fork",
        ):
            tid = str(payload.get("id") or payload.get("task_id") or "").strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (tid,)), allowed)
            if not allow_exec:
                if payload.get("exec_mode") == "computer_use":
                    raise Problem("当前协作会话无权开启本机电脑操作（Computer-Use）", 403)
                if path in ("/api/task/followup", "/api/task/fork"):
                    payload["exec_mode"] = "sandbox"
                if path == "/api/task/question/answer":
                    from . import task_queue
                    q_obj = task_queue.get_pending_question(db, tid)
                    if isinstance(q_obj, dict) and str(q_obj.get("kind") or "") == "browser_auth":
                        dismissed = bool(payload.get("dismissed"))
                        opt_id = str(payload.get("option_id") or "").strip()
                        opt_idx = payload.get("option_index")
                        raw_ans = str(payload.get("answer") or "").strip()
                        q_opts = q_obj.get("options") if isinstance(q_obj.get("options"), list) else []
                        if not opt_id and isinstance(opt_idx, int) and 0 <= opt_idx < len(q_opts):
                            opt_id = str((q_opts[opt_idx] or {}).get("option_id") or "").strip()
                        if not opt_id and raw_ans:
                            for qo in q_opts:
                                if isinstance(qo, dict) and str(qo.get("label") or "").strip() == raw_ans:
                                    opt_id = str(qo.get("option_id") or "").strip()
                                    break
                        if not dismissed and opt_id in ("opt_local_once", "opt_local_remember"):
                            raise Problem("受限协作会话无权授权或记住宿主本人的日常个人浏览器登录态", 403)
            return

        if path == "/api/task/ack":
            ids = payload.get("ids") if isinstance(payload.get("ids"), list) else ([payload.get("id")] if payload.get("id") else [])
            for raw_tid in ids:
                tid = str(raw_tid or "").strip()
                if tid:
                    _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (tid,)), allowed)
            return

        if path == "/api/bot/ack-all":
            _assert_line_in_allowed(str(payload.get("line") or ""), allowed)
            return

        if path == "/api/office/upload":
            hdr_line = str(headers.get("X-Veeco-Line") or "") if headers is not None and hasattr(headers, "get") else ""
            up_line = str(payload.get("line") or (qs.get("line") or [""])[0] or hdr_line).strip()
            _assert_line_in_allowed(up_line, allowed)
            return

        if path == "/api/artifact/upload":
            tid = str(payload.get("task") or "").strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (tid,)), allowed)
            return

        if path == "/api/artifact/delete":
            aid = str(payload.get("id") or "").strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM task_artifacts WHERE id=?", (aid,)), allowed)
            return

        if path in ("/api/agent/chat", "/api/bot/dispatch"):
            req_line = str(payload.get("line") or "").strip()
            _assert_line_in_allowed(req_line, allowed)
            _assert_scoped_owner_bot(payload.get("bot_member_id") or payload.get("owner_bot_id"))
            th_id = str(payload.get("thread_id") or "").strip()
            if th_id:
                _assert_not_master_thread(th_id)
                th_row = db.execute("SELECT line FROM agent_threads WHERE id=?", (th_id,)).fetchone()
                if not th_row:
                    raise Problem("会话不存在", 404)
                _assert_line_in_allowed(str(th_row[0] or ""), allowed)
            ref_ids = payload.get("referenced_task_ids") if isinstance(payload.get("referenced_task_ids"), list) else []
            for rtid in ref_ids:
                if str(rtid or "").strip():
                    _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (str(rtid).strip(),)), allowed)
            if not allow_exec:
                payload["exec_mode"] = "sandbox"
                if str(payload.get("approval_mode") or "").strip().lower() != "review":
                    payload["approval_mode"] = "sandbox"
            return

        if path == "/api/agent/thread":
            _assert_line_in_allowed(str(payload.get("line") or ""), allowed)
            return

        if path in ("/api/goal", "/api/goal/launch", "/api/goal/propose"):
            _assert_line_in_allowed(str(payload.get("line") or ""), allowed)
            _assert_scoped_owner_bot(payload.get("owner_bot_id") or payload.get("bot_member_id"))
            return

        if path == "/api/goal/plan":
            gid = str(payload.get("goal_id") or payload.get("id") or "").strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM goals WHERE id=?", (gid,)), allowed)
            _assert_scoped_owner_bot(payload.get("owner_bot_id") or payload.get("bot_member_id"))
            return

        if path in ("/api/goal/action", "/api/goal/approval", "/api/goal/criterion", "/api/goal/node/create", "/api/goal/node/update", "/api/goal/evaluate"):
            gid = str(payload.get("goal_id") or payload.get("id") or "").strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM goals WHERE id=?", (gid,)), allowed)
            return

        if path in ("/api/archive", "/api/pin", "/api/rename", "/api/delete"):
            kind = str(payload.get("kind") or "").strip().lower()
            eid = str(payload.get("id") or "").strip()
            if kind == "line":
                raise Problem("当前协作会话无权修改或删除宿主工作线配置", 403)
            tbl_map = {
                "task": "candidates",
                "candidate": "candidates",
                "thread": "agent_threads",
                "matter": "bot_matters",
            }
            tbl = tbl_map.get(kind)
            if not tbl or not eid:
                raise Problem("无效的操作目标", 400)
            _assert_line_in_allowed(_lookup_line(db, f"SELECT line FROM {tbl} WHERE id=?", (eid,)), allowed)
            return

        if path == "/api/feedback":
            tid = str(payload.get("task") or payload.get("id") or "").strip()
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM candidates WHERE id=?", (tid,)), allowed)
            return

        if path.startswith("/api/daemons/") and (path.endswith("/stop") or path.endswith("/restart")):
            suffix = "/stop" if path.endswith("/stop") else "/restart"
            did = path.removeprefix("/api/daemons/").removesuffix(suffix).strip("/")
            _assert_line_in_allowed(_lookup_line(db, "SELECT line FROM task_daemons WHERE id=?", (did,)), allowed)
            return

    raise Problem("当前协作会话仅获授权访问指定工作线，无权执行宿主管理或跨线操作", 403)


# ── Payload Filtering for `lines`-Scoped Sessions (`P0-2`) ───────────────────

def filter_snapshot_for_session(snap: dict[str, Any], sinfo: dict[str, Any] | None) -> dict[str, Any]:
    """Filter `/api/state` (desktop & mobile) strictly to `allowed_lines` and scrub host-admin secrets (`P0-2`)."""
    if not is_line_scoped(sinfo) or not isinstance(snap, dict):
        return snap
    allowed = {str(x).strip() for x in ((sinfo or {}).get("allowed_lines") or []) if str(x or "").strip()}
    out = dict(snap)

    # Filter lines & scrub host filesystem `root_path`
    if isinstance(out.get("lines"), list):
        filtered_lines = []
        for ln in out["lines"]:
            if not isinstance(ln, dict) or str(ln.get("id") or "") not in allowed:
                continue
            ln_copy = dict(ln)
            if isinstance(ln_copy.get("context"), dict):
                ctx_copy = dict(ln_copy["context"])
                ctx_copy["root_path"] = ""
                ln_copy["context"] = ctx_copy
            filtered_lines.append(ln_copy)
        out["lines"] = filtered_lines

    for list_key in (
        "candidates",
        "tasks",
        "goals",
        "workflows",
        "schedules",
        "knowledge_sources",
        "notes",
        "sources",
        "targets",
        "tips",
        "patterns",
        "engine_receipts",
        "learning",
        "reviews",
        "agent_threads",
        "my_workflows",
        "pending_workflow_gates",
    ):
        if isinstance(out.get(list_key), list):
            filtered_items = []
            for it in out[list_key]:
                if not (isinstance(it, dict) and str(it.get("line") or "") in allowed):
                    continue
                if list_key in ("candidates", "tasks", "goals") and (
                    it.get("effective_owner_bot_id") == "master" or it.get("owner_bot_id") == "master"
                ):
                    it = {**it, "owner_bot_name": ""}
                filtered_items.append(it)
            out[list_key] = filtered_items

    if isinstance(out.get("tab_grants"), list):
        out["tab_grants"] = [
            it for it in out["tab_grants"]
            if isinstance(it, dict) and str(it.get("line_id") or "") in allowed
        ]

    allowed_cand_ids = {str(c.get("id")) for c in (out.get("candidates") or []) if isinstance(c, dict)}
    allowed_task_ids = {str(t.get("id")) for t in (out.get("tasks") or []) if isinstance(t, dict)}

    if isinstance(out.get("weekly_packets"), list):
        out["weekly_packets"] = [
            p for p in out["weekly_packets"]
            if isinstance(p, dict) and str(p.get("candidate") or "") in allowed_cand_ids
        ]
    if isinstance(out.get("collab_links"), list):
        out["collab_links"] = [
            lk for lk in out["collab_links"]
            if isinstance(lk, dict)
            and str(lk.get("src_task") or "") in allowed_task_ids
            and str(lk.get("dst_task") or "") in allowed_task_ids
        ]
    if isinstance(out.get("context_cards"), list):
        out["context_cards"] = [
            cd for cd in out["context_cards"]
            if isinstance(cd, dict) and str(cd.get("task") or "") in allowed_task_ids
        ]

    for dict_key in ("line_last_exec", "project_model_rules", "office_layouts"):
        if isinstance(out.get(dict_key), dict):
            out[dict_key] = {k: v for k, v in out[dict_key].items() if str(k) in allowed}

    if isinstance(out.get("agent_proposals"), dict):
        out["agent_proposals"] = {
            k: v for k, v in out["agent_proposals"].items()
            if isinstance(v, dict) and str(v.get("line") or "") in allowed
        }

    if isinstance(out.get("bot_group"), dict):
        out["bot_group"] = filter_bot_group_for_session(out["bot_group"], sinfo)
    if isinstance(out.get("bot"), dict):
        out["bot"] = filter_bot_overview_for_session(out["bot"], sinfo)

    # Scrub host-admin & cross-line telemetry
    if "tasks_total" in out:
        out["tasks_total"] = len(out.get("tasks") or [])
    out.pop("tasks_truncated", None)
    out["browser_pool"] = {"slots": []}
    out["work_tracks_radar"] = {}
    out["autopilot_digest"] = {}
    out["notch_seen"] = {}
    out["team"] = {"connected": False, "orgs": []}
    out["peers"] = []
    out["ssh_nodes"] = []
    out["mcp_hub"] = {"servers": []}
    out["usage_summary"] = {}
    out["remote_relay"] = {}
    out["remote_screen_sessions"] = []
    out["access_scope"] = "lines"
    out["allowed_lines"] = sorted(allowed)
    return out


def _scrub_matter_for_scoped(m: dict[str, Any]) -> dict[str, Any]:
    mc = dict(m)
    mc["line_root_path"] = ""
    mc["line_short_path"] = ""
    if mc.get("effective_owner_bot_id") == "master" or mc.get("owner_bot_id") == "master":
        mc["owner_bot_name"] = ""
    return mc


def filter_bot_workspace_for_session(payload: dict[str, Any], sinfo: dict[str, Any] | None) -> dict[str, Any]:
    if not is_line_scoped(sinfo) or not isinstance(payload, dict):
        return payload
    allowed = {str(x).strip() for x in ((sinfo or {}).get("allowed_lines") or []) if str(x or "").strip()}
    out = dict(payload)

    for k in ("items", "matters", "archived_matters", "tasks", "candidates", "goals"):
        if isinstance(out.get(k), list):
            out[k] = [
                _scrub_matter_for_scoped(it)
                for it in out[k]
                if isinstance(it, dict) and str(it.get("line") or "") in allowed
            ]

    if isinstance(out.get("groups"), list):
        filtered_groups = []
        for grp in out["groups"]:
            if not isinstance(grp, dict):
                continue
            g_copy = dict(grp)
            if isinstance(g_copy.get("items"), list):
                g_copy["items"] = [
                    _scrub_matter_for_scoped(it)
                    for it in g_copy["items"]
                    if isinstance(it, dict) and str(it.get("line") or "") in allowed
                ]
            if isinstance(g_copy.get("matters"), list):
                g_copy["matters"] = [
                    _scrub_matter_for_scoped(it)
                    for it in g_copy["matters"]
                    if isinstance(it, dict) and str(it.get("line") or "") in allowed
                ]
            filtered_groups.append(g_copy)
        out["groups"] = filtered_groups

    if isinstance(out.get("lines"), list):
        out["lines"] = [
            {**ln, "root_path": "", "short_path": ""}
            for ln in out["lines"]
            if isinstance(ln, dict) and str(ln.get("id") or "") in allowed
        ]

    if isinstance(out.get("search"), dict):
        s_copy = dict(out["search"])
        for sk in ("items", "results", "matters", "archived"):
            if isinstance(s_copy.get(sk), list):
                s_copy[sk] = [
                    _scrub_matter_for_scoped(it)
                    for it in s_copy[sk]
                    if isinstance(it, dict) and str(it.get("line") or "") in allowed
                ]
        if isinstance(s_copy.get("buckets"), list):
            nb = []
            for bk in s_copy["buckets"]:
                if isinstance(bk, dict):
                    bk_c = dict(bk)
                    if isinstance(bk_c.get("items"), list):
                        bk_c["items"] = [
                            _scrub_matter_for_scoped(it)
                            for it in bk_c["items"]
                            if isinstance(it, dict) and str(it.get("line") or "") in allowed
                        ]
                    if bk_c.get("items"):
                        bk_c["count"] = len(bk_c["items"])
                        nb.append(bk_c)
            s_copy["buckets"] = nb
        out["search"] = s_copy

    allowed_fps = {
        str(m.get("source_fingerprint") or "")
        for m in (out.get("matters") or [])
        if isinstance(m, dict) and m.get("source_fingerprint")
    }
    if isinstance(out.get("task_progress"), dict):
        out["task_progress"] = {
            k: v for k, v in out["task_progress"].items() if str(k) in allowed_fps
        }

    if isinstance(out.get("cooldown"), list):
        out["cooldown"] = [
            it for it in out["cooldown"]
            if isinstance(it, dict) and str(it.get("line") or "") in allowed
        ]
    elif isinstance(out.get("cooldown"), dict) and isinstance(out["cooldown"].get("items"), list):
        cd_copy = dict(out["cooldown"])
        cd_copy["items"] = [
            it for it in cd_copy["items"]
            if isinstance(it, dict) and str(it.get("line") or "") in allowed
        ]
        out["cooldown"] = cd_copy

    for rule_key in ("proposals", "habits", "habit_lessons", "routing_corrections", "task_tips"):
        if isinstance(out.get(rule_key), list):
            out[rule_key] = [
                it for it in out[rule_key]
                if isinstance(it, dict) and str(it.get("line") or "") in allowed
            ]
    out["pending_proposals_count"] = sum(
        1 for p in (out.get("proposals") or []) if isinstance(p, dict) and p.get("status") == "pending"
    )
    out["approved_proposals_count"] = sum(
        1 for p in (out.get("proposals") or []) if isinstance(p, dict) and p.get("status") == "approved"
    )
    out["active_lessons_count"] = sum(
        1 for l in (out.get("habit_lessons") or []) if isinstance(l, dict) and l.get("lesson_enabled")
    )

    # Recompute workspace counts strictly over filtered items
    if isinstance(out.get("counts"), dict):
        mats = [m for m in (out.get("matters") or []) if isinstance(m, dict)]
        archs = [m for m in (out.get("archived_matters") or []) if isinstance(m, dict)]
        todo_m = [m for m in mats if m.get("bucket") == "todo"]
        track_m = [m for m in mats if m.get("bucket") == "tracking"]
        info_m = [m for m in mats if m.get("bucket") == "info"]
        c_copy = dict(out["counts"])
        c_copy.update({
            "all": len(todo_m) + len(track_m),
            "todo": len(todo_m),
            "todo_urgent": sum(1 for m in todo_m if m.get("sub_bucket") == "urgent"),
            "todo_decision": sum(1 for m in todo_m if m.get("sub_bucket") == "decision"),
            "todo_verify": sum(1 for m in todo_m if m.get("sub_bucket") == "verify"),
            "todo_recent_done": sum(1 for m in todo_m if m.get("sub_bucket") == "recent_done"),
            "tracking": len(track_m),
            "tracking_blocked": sum(1 for m in track_m if m.get("sub_bucket") == "blocked"),
            "tracking_running": sum(1 for m in track_m if m.get("sub_bucket") == "running"),
            "tracking_followup": sum(1 for m in track_m if m.get("sub_bucket") == "followup"),
            "tracking_waiting_ext": sum(1 for m in track_m if m.get("sub_bucket") == "waiting_ext"),
            "info": len(info_m),
            "info_digest": sum(1 for m in info_m if m.get("sub_bucket") == "digest"),
            "info_muted": sum(1 for m in info_m if m.get("sub_bucket") == "muted"),
            "archived": len(archs),
            "archived_matched": len(archs),
            "pinned": sum(1 for m in (*mats, *archs) if int(m.get("pinned_at") or 0) > 0),
        })
        out["counts"] = c_copy

    if isinstance(out.get("bot_group"), dict):
        out["bot_group"] = filter_bot_group_for_session(out["bot_group"], sinfo)
    return out


def filter_bot_overview_for_session(ov: dict[str, Any], sinfo: dict[str, Any] | None) -> dict[str, Any]:
    if not is_line_scoped(sinfo) or not isinstance(ov, dict):
        return ov
    allowed = {str(x).strip() for x in ((sinfo or {}).get("allowed_lines") or []) if str(x or "").strip()}
    out = dict(ov)
    for k in ("items", "matters", "tasks", "candidates", "goals", "alerts", "deliveries", "pending", "recent"):
        if isinstance(out.get(k), list):
            out[k] = [
                _scrub_matter_for_scoped(it) for it in out[k]
                if isinstance(it, dict) and str(it.get("line") or "") in allowed
            ]
    if isinstance(out.get("buckets"), dict):
        out["buckets"] = {
            bk: [
                _scrub_matter_for_scoped(it) for it in b_list
                if isinstance(it, dict) and str(it.get("line") or "") in allowed
            ]
            for bk, b_list in out["buckets"].items()
            if isinstance(b_list, list)
        }
    if isinstance(out.get("members"), list):
        out["members"] = [
            m for m in out["members"]
            if isinstance(m, dict)
            and not m.get("is_master")
            and str(m.get("id") or "") != "master"
            and str(m.get("line") or "") in allowed
        ]
    if isinstance(out.get("lines"), list):
        out["lines"] = [
            ln for ln in out["lines"]
            if isinstance(ln, dict) and str(ln.get("id") or "") in allowed
        ]
    out["active_thread_id"] = ""
    out["top_preview"] = ""
    out["counts"] = {}
    out["by_source"] = {}
    return out


def sanitize_reply_for_session(payload: Any, sinfo: dict[str, Any] | None) -> Any:
    """Universal defensive response scrubber for `lines`-scoped colleague sessions."""
    if not is_line_scoped(sinfo) or not isinstance(payload, dict):
        return payload
    allowed = {str(x).strip() for x in ((sinfo or {}).get("allowed_lines") or []) if str(x or "").strip()}
    out = dict(payload)
    if "tasks" in out and "candidates" in out and "lines" in out:
        out = filter_snapshot_for_session(out, sinfo)
    elif "matters" in out and "counts" in out and "archived_matters" in out:
        out = filter_bot_workspace_for_session(out, sinfo)
    elif "members" in out and "shared_memories" in out:
        out = filter_bot_group_for_session(out, sinfo)
    elif "buckets" in out and "config" in out:
        out = filter_bot_overview_for_session(out, sinfo)
    if isinstance(out.get("state"), dict):
        st_filtered = filter_snapshot_for_session(out["state"], sinfo)
        if isinstance(st_filtered.get("devices"), list):
            st_filtered = dict(st_filtered)
            st_filtered["devices"] = [
                d for d in st_filtered["devices"] if isinstance(d, dict) and d.get("current")
            ]
        out["state"] = st_filtered
    if isinstance(out.get("devices"), list):
        out["devices"] = [d for d in out["devices"] if isinstance(d, dict) and d.get("current")]
    if isinstance(out.get("overview"), dict):
        out["overview"] = filter_bot_overview_for_session(out["overview"], sinfo)
    if isinstance(out.get("bot_group"), dict):
        out["bot_group"] = filter_bot_group_for_session(out["bot_group"], sinfo)
    for single_key in ("matter", "goal", "task", "candidate"):
        if isinstance(out.get(single_key), dict):
            out[single_key] = _scrub_matter_for_scoped(out[single_key])
    for list_key in ("goals", "matters", "tasks", "candidates"):
        if isinstance(out.get(list_key), list):
            out[list_key] = [
                _scrub_matter_for_scoped(it)
                for it in out[list_key]
                if isinstance(it, dict) and str(it.get("line") or "") in allowed
            ]
    if (out.get("effective_owner_bot_id") == "master" or out.get("owner_bot_id") == "master") and "owner_bot_name" in out:
        out["owner_bot_name"] = ""
    return out


def filter_bot_group_for_session(payload: dict[str, Any], sinfo: dict[str, Any] | None) -> dict[str, Any]:
    if not is_line_scoped(sinfo) or not isinstance(payload, dict):
        return payload
    allowed = {str(x).strip() for x in ((sinfo or {}).get("allowed_lines") or []) if str(x or "").strip()}
    out = dict(payload)
    if isinstance(out.get("members"), list):
        out["members"] = [
            m for m in out["members"]
            if isinstance(m, dict)
            and not m.get("is_master")
            and str(m.get("id") or "") != "master"
            and str(m.get("line") or "") in allowed
        ]
    if isinstance(out.get("shared_memories"), list):
        out["shared_memories"] = [
            ({**sm, "bot_name": ""} if (str(sm.get("bot_id") or "") == "master") else sm)
            for sm in out["shared_memories"]
            if isinstance(sm, dict)
            and str(sm.get("line") or "") in allowed
            and str(sm.get("bot_id") or "") != "master"
        ]
    return out
