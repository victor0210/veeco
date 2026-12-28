"""Transactional personal workspace store. All mutations run under BEGIN IMMEDIATE."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

_TX_LOCAL = threading.local()


def after_commit(fn) -> None:
    """Schedule ``fn`` to run right after the enclosing ``Store.tx()`` commits,
    or execute immediately when called outside ``Store.tx()`` (e.g., raw db tests)."""
    hooks = getattr(_TX_LOCAL, "post_commit_hooks", None)
    if isinstance(hooks, list):
        hooks.append(fn)
        return
    try:
        fn()
    except Exception:
        pass


def emit_stream_signal(tid: str, etype: str, payload: dict) -> None:
    """Publish a task stream lifecycle signal (``done`` / ``stage_done``) safely post-commit."""
    def _send() -> None:
        try:
            from . import stream_bus
            stream_bus.publish(tid, etype, payload)
        except Exception:
            pass
    after_commit(_send)


class Problem(Exception):
    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.status = status
        self.extra = extra if isinstance(extra, dict) else None


def uid():
    return secrets.token_hex(12)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def field(data, key, limit=8000, default=""):
    value = data.get(key, default)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Problem(f"请检查 {key}（1–{limit} 字）")
    return value if key in ("body","output") else value.strip()


SCHEMA = """
CREATE TABLE IF NOT EXISTS lines(id TEXT PRIMARY KEY,name TEXT UNIQUE NOT NULL,share INTEGER DEFAULT 0,learn INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS goals(id TEXT PRIMARY KEY,line TEXT NOT NULL REFERENCES lines,title TEXT,metric TEXT,due TEXT);
CREATE TABLE IF NOT EXISTS targets(id TEXT PRIMARY KEY,line TEXT REFERENCES lines,name TEXT,path TEXT,kind TEXT,UNIQUE(line,name));
CREATE TABLE IF NOT EXISTS candidates(id TEXT PRIMARY KEY,line TEXT NOT NULL REFERENCES lines,goal TEXT,title TEXT,
 body TEXT,criteria TEXT,flow TEXT,agent TEXT,reviewer TEXT,target TEXT REFERENCES targets,source TEXT,external TEXT,status TEXT DEFAULT 'pending',
 version INTEGER DEFAULT 1,created INTEGER, UNIQUE(line,source,external));
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY REFERENCES candidates,line TEXT REFERENCES lines,status TEXT,
 revision INTEGER DEFAULT 1,stage INTEGER DEFAULT 0,priority INTEGER DEFAULT 1,wake INTEGER DEFAULT 0,reason TEXT DEFAULT '',
 lease TEXT DEFAULT '',expires INTEGER DEFAULT 0,tries INTEGER DEFAULT 0,created INTEGER,updated INTEGER);
CREATE TRIGGER IF NOT EXISTS task_revision AFTER UPDATE OF status,stage,priority,reason,wake,updated ON tasks WHEN NEW.revision=OLD.revision
BEGIN UPDATE tasks SET revision=OLD.revision+1 WHERE id=NEW.id; END;
CREATE TABLE IF NOT EXISTS task_recovery(
 task TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
 busy_count INTEGER NOT NULL, lost_count INTEGER NOT NULL);
CREATE TRIGGER IF NOT EXISTS reset_task_recovery AFTER UPDATE OF tries,stage ON tasks
 WHEN NEW.tries=0 OR NEW.stage<>OLD.stage
BEGIN DELETE FROM task_recovery WHERE task=NEW.id; END;
CREATE TABLE IF NOT EXISTS steps(task TEXT REFERENCES tasks,stage INTEGER,output TEXT,agent TEXT,created INTEGER,
 PRIMARY KEY(task,stage));
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,task TEXT REFERENCES tasks,kind TEXT,body TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS deliveries(task TEXT PRIMARY KEY REFERENCES tasks,body TEXT,hash TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS releases(task TEXT PRIMARY KEY REFERENCES tasks,target TEXT REFERENCES targets,body TEXT,hash TEXT,
 state TEXT,attempt TEXT DEFAULT '',expires INTEGER DEFAULT 0,receipt TEXT DEFAULT '',tries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY,line TEXT REFERENCES lines,task TEXT,body TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS observations(id INTEGER PRIMARY KEY,line TEXT,flow TEXT,stage INTEGER,agent TEXT,ok INTEGER,
 reason TEXT,task TEXT REFERENCES tasks,created INTEGER,policy TEXT);
CREATE TABLE IF NOT EXISTS tips(id TEXT PRIMARY KEY,line TEXT REFERENCES lines,flow TEXT,origin TEXT REFERENCES tasks,
 advice TEXT,state TEXT,created INTEGER,UNIQUE(line,flow,advice));
CREATE TABLE IF NOT EXISTS trials(task TEXT PRIMARY KEY REFERENCES tasks,lesson TEXT REFERENCES tips,first_pass INTEGER);
CREATE TABLE IF NOT EXISTS forecasts(task TEXT PRIMARY KEY REFERENCES tasks,prediction TEXT,signal TEXT);
CREATE TABLE IF NOT EXISTS feedback(task TEXT PRIMARY KEY REFERENCES tasks,rating TEXT,lesson TEXT,version INTEGER,updated INTEGER);
CREATE TABLE IF NOT EXISTS refs(task TEXT REFERENCES tasks,note TEXT REFERENCES notes,PRIMARY KEY(task,note));
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY,line TEXT REFERENCES lines,name TEXT,kind TEXT,scope TEXT,
 token TEXT UNIQUE, enabled INTEGER DEFAULT 1, cursor TEXT DEFAULT '',health TEXT DEFAULT '待接收',UNIQUE(line,name));
CREATE TABLE IF NOT EXISTS triage(candidate TEXT PRIMARY KEY REFERENCES candidates,mode TEXT,state TEXT,after INTEGER DEFAULT 0,
 lease TEXT DEFAULT '',tries INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS incoming(source TEXT REFERENCES sources,key TEXT,result TEXT,PRIMARY KEY(source,key));
CREATE TABLE IF NOT EXISTS callbacks(token TEXT PRIMARY KEY,task TEXT UNIQUE REFERENCES tasks,lease TEXT,expires INTEGER);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,until INTEGER,id TEXT UNIQUE,name TEXT);
CREATE TABLE IF NOT EXISTS session_meta(
 token TEXT PRIMARY KEY,
 peer_device_id TEXT NOT NULL DEFAULT '',
 client_kind TEXT NOT NULL DEFAULT 'web',
 platform TEXT NOT NULL DEFAULT '',
 access_scope TEXT NOT NULL DEFAULT 'full',
 allowed_lines_json TEXT NOT NULL DEFAULT '[]',
 allow_host_exec INTEGER NOT NULL DEFAULT 0,
 created_at INTEGER NOT NULL DEFAULT 0,
 last_seen_at INTEGER NOT NULL DEFAULT 0,
 ua_hash TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS peer_hosts(
 id TEXT PRIMARY KEY,
 name TEXT NOT NULL,
 platform TEXT NOT NULL DEFAULT '',
 lan_url TEXT NOT NULL DEFAULT '',
 remote_url TEXT NOT NULL DEFAULT '',
 relay_url TEXT NOT NULL DEFAULT '',
 cert_sha256 TEXT NOT NULL DEFAULT '',
 access_scope TEXT NOT NULL DEFAULT 'full',
 allowed_lines_json TEXT NOT NULL DEFAULT '[]',
 paired_direction TEXT NOT NULL DEFAULT 'outbound',
 status TEXT NOT NULL DEFAULT 'unknown',
 last_seen_at INTEGER NOT NULL DEFAULT 0,
 last_latency_ms INTEGER NOT NULL DEFAULT 0,
 created_at INTEGER NOT NULL DEFAULT 0,
 updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS usage_records(id TEXT PRIMARY KEY,task TEXT,line TEXT,stage INTEGER,engine TEXT,model TEXT,
 input_tokens INTEGER DEFAULT 0,output_tokens INTEGER DEFAULT 0,cache_read_tokens INTEGER DEFAULT 0,
 cache_write_tokens INTEGER DEFAULT 0,cache_reported INTEGER DEFAULT 0,estimated_cost REAL DEFAULT 0.0,
 currency TEXT DEFAULT 'USD',created INTEGER,context_tokens INTEGER DEFAULT 0,context_window INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
CREATE INDEX IF NOT EXISTS idx_events_task_kind_id ON events(task,kind,id);
DROP INDEX IF EXISTS idx_events_kind_task;
CREATE INDEX IF NOT EXISTS idx_events_turn_user_task ON events(task) WHERE kind='turn_user';
CREATE INDEX IF NOT EXISTS idx_tasks_status_wake ON tasks(status,wake,priority DESC,created);
CREATE INDEX IF NOT EXISTS idx_observations_lookup ON observations(line,flow,stage,id);
CREATE INDEX IF NOT EXISTS idx_notes_line_created ON notes(line,created DESC);
CREATE INDEX IF NOT EXISTS idx_usage_created ON usage_records(created);
CREATE INDEX IF NOT EXISTS idx_usage_task_created ON usage_records(task,created DESC);
CREATE INDEX IF NOT EXISTS idx_candidates_status_created ON candidates(status,created DESC);
"""
FLOWS = {"quick": ["直接回复"], "direct": ["直接回复"], "brief": ["交付草稿", "验收"], "research": ["调研", "撰写报告", "验收"],
         "build": ["调研", "设计", "研发", "测试与验收"], "archive": ["整理原文", "核对原文"]}
PLAN_CONFIRM_PHASE = "制定方案"
BRIEF_PLANNED_PHASES = ["思考规划", "交付草稿", "验收"]
PLANNING_PHASES = frozenset({"思考规划", "制定方案", "调研", "设计"})
REVIEW_PHASES = frozenset({"核对原文", "验收", "测试与验收", "独立验收"})
MODEL_AGENTS = frozenset({
    "model:openai", "model:anthropic", "model:gemini", "model:grok", "model:deepseek", "model:qwen", "model:custom",
})
AGENTS = {"auto", "codex", "claude", "deepseek", "antigravity", "grokbot"} | MODEL_AGENTS


def is_valid_agent_spec(agent: str) -> bool:
    from . import providers
    return providers.is_valid_agent_spec(str(agent or "").strip(), allow_auto=True, allow_none=False)


def task_phases(db, task_id: str, flow: str) -> list[str]:
    row = db.execute("SELECT value FROM meta WHERE key=?", ("task_phases:" + str(task_id or ""),)).fetchone()
    if row and row["value"]:
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, list) and parsed and all(isinstance(x, str) and x.strip() for x in parsed):
                return [str(x).strip() for x in parsed]
        except (ValueError, TypeError):
            pass
    return list(FLOWS.get(flow, FLOWS["brief"]))


def task_stage_specs(db, task_id: str) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", ("task_stage_specs:" + str(task_id or ""),)).fetchone()
    if row and row["value"]:
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, list) and parsed:
                return [
                    {
                        "id": str(it.get("id") or f"stage_{i + 1}"),
                        "name": str(it.get("name") or f"环节 {i + 1}"),
                        "role": str(it.get("role") or "execute") if str(it.get("role") or "") in ("plan", "execute", "review") else "execute",
                        "role_label": str(it.get("role_label") or ""),
                        "duty": str(it.get("duty") or ""),
                        "agent": str(it.get("agent") or "auto"),
                        "skill_mode": str(it.get("skill_mode") or "").strip().lower() if str(it.get("skill_mode") or "").strip().lower() in ("auto", "pin", "off") else ("pin" if isinstance(it.get("skills"), list) and it.get("skills") else "auto"),
                        "skills": [str(s).strip()[:64] for s in (it.get("skills") or [])[:8] if str(s or "").strip()] if isinstance(it.get("skills"), list) else [],
                    }
                    for i, it in enumerate(parsed)
                    if isinstance(it, dict)
                ]
        except (ValueError, TypeError):
            pass
    return []


def task_params_map(db) -> dict[str, dict[str, str]]:
    """Return {task_or_candidate_id: compact_model_params} from SQLite meta."""
    from . import providers
    out: dict[str, dict[str, str]] = {}
    for row in meta_prefix_rows(db, "task_params:"):
        tid = row["key"].split(":", 1)[1]
        try:
            parsed = json.loads(row["value"] or "{}")
        except (ValueError, TypeError):
            parsed = {}
        cleaned = providers.compact_model_params(parsed if isinstance(parsed, dict) else {})
        if tid and cleaned:
            out[tid] = cleaned
    return out


def save_task_params(db, tid: str, raw_params, *, strict: bool = True) -> dict[str, str]:
    from . import providers
    clean_id = str(tid or "").strip()
    if not clean_id:
        return {}
    norm = providers.normalize_model_params(raw_params, strict=strict)
    compact = {k: v for k, v in norm.items() if v}
    key = "task_params:" + clean_id
    if compact:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, json.dumps(compact, ensure_ascii=False)))
    else:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
    return compact


_LINE_LAST_EXEC_PREFIX = "line_last_exec:"
_GLOBAL_LAST_EXEC_KEY = "last_exec_global"


def save_line_last_exec(
    db,
    line_id: str,
    agent: str,
    model_params: dict | None = None,
    *,
    flow: str = "",
    update_global: bool | None = None,
    skip_if_project_default: bool = False,
) -> dict | None:
    if str(flow or "").strip().lower() == "archive":
        return None
    from . import providers
    clean_agent = providers.normalize_agent_spec(str(agent or "").strip())
    if not clean_agent or clean_agent in ("local", "chat") or not is_valid_agent_spec(clean_agent):
        return None
    if clean_agent == "auto":
        pol = providers.get_routing_policy(db)
        if not (pol.get("mode") == "role" and pol.get("effective")):
            return None
    clean_line = str(line_id or "").strip()
    if skip_if_project_default and clean_line:
        lrow = db.execute("SELECT default_agent FROM line_contexts WHERE line=?", (clean_line,)).fetchone()
        if lrow and str(lrow["default_agent"] or "").strip():
            return None
    compact = (
        {}
        if _is_routing_agent(clean_agent)
        else providers.compact_model_params(model_params if isinstance(model_params, dict) else {})
    )
    rec = {"agent": clean_agent, "model_params": compact, "updated": now()}
    encoded = json.dumps(rec, ensure_ascii=False)
    key = f"{_LINE_LAST_EXEC_PREFIX}{clean_line or '__none__'}"
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, encoded))
    should_update_global = (not clean_line) if update_global is None else bool(update_global)
    if should_update_global:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_GLOBAL_LAST_EXEC_KEY, encoded))
    return rec


def get_last_exec_global(db, *, last_exec_map: dict[str, dict] | None = None) -> dict | None:
    from . import providers
    row = db.execute("SELECT value FROM meta WHERE key=?", (_GLOBAL_LAST_EXEC_KEY,)).fetchone()
    if row and row["value"]:
        try:
            parsed = json.loads(row["value"])
        except (ValueError, TypeError):
            parsed = {}
        if isinstance(parsed, dict):
            clean_agent = providers.normalize_agent_spec(str(parsed.get("agent") or "").strip())
            if clean_agent and clean_agent not in ("local", "chat") and is_valid_agent_spec(clean_agent):
                mp = (
                    {}
                    if _is_routing_agent(clean_agent)
                    else providers.compact_model_params(parsed.get("model_params") if isinstance(parsed.get("model_params"), dict) else {})
                )
                return {"agent": clean_agent, "model_params": mp, "updated": int(parsed.get("updated") or 0)}
    mp_all = last_exec_map if last_exec_map is not None else line_last_exec_map(db)
    best: dict | None = None
    for rec in mp_all.values():
        if not isinstance(rec, dict) or not rec.get("agent"):
            continue
        if best is None or int(rec.get("updated") or 0) > int(best.get("updated") or 0):
            best = rec
    return best


def line_last_exec_map(db, *, params_map: dict[str, dict] | None = None) -> dict[str, dict]:
    from . import providers
    out: dict[str, dict] = {}
    for row in meta_prefix_rows(db, _LINE_LAST_EXEC_PREFIX):
        raw_line = str(row["key"])[len(_LINE_LAST_EXEC_PREFIX):]
        line_key = "" if raw_line == "__none__" else raw_line
        try:
            parsed = json.loads(row["value"] or "{}")
        except (ValueError, TypeError):
            parsed = {}
        if not isinstance(parsed, dict):
            continue
        clean_agent = providers.normalize_agent_spec(str(parsed.get("agent") or "").strip())
        if not clean_agent or clean_agent in ("local", "chat") or not is_valid_agent_spec(clean_agent):
            continue
        mp = (
            {}
            if _is_routing_agent(clean_agent)
            else providers.compact_model_params(parsed.get("model_params") if isinstance(parsed.get("model_params"), dict) else {})
        )
        out[line_key] = {
            "agent": clean_agent,
            "model_params": mp,
            "updated": int(parsed.get("updated") or 0),
        }
    if params_map is None:
        params_map = task_params_map(db)
    for row in rows(
        db,
        """SELECT c.id, c.line, c.agent, c.created
           FROM candidates c
           WHERE c.source = '手动'
             AND c.flow != 'archive'
             AND c.status IN ('pending', 'confirmed')
             AND c.agent NOT IN ('', 'auto', 'local', 'chat')
             AND NOT EXISTS (
                 SELECT 1 FROM meta WHERE key = 'candidate:skip_last_exec:' || c.id
             )
           ORDER BY c.created DESC, c.rowid DESC""",
    ):
        lid = str(row["line"] or "").strip()
        if lid in out:
            continue
        clean_agent = providers.normalize_agent_spec(str(row["agent"] or "").strip())
        if clean_agent and is_valid_agent_spec(clean_agent):
            mp = {} if _is_routing_agent(clean_agent) else (params_map.get(row["id"]) or {})
            out[lid] = {
                "agent": clean_agent,
                "model_params": mp,
                "updated": int(row["created"] or 0),
            }
    return out


def _is_routing_agent(agent: str) -> bool:
    norm = str(agent or "").strip().lower()
    return norm == "auto" or norm.startswith("route:")


def _sync_task_phases_for_confirm(
    db,
    tid: str,
    flow: str,
    agent: str,
    *,
    dispatch_text: str | None = None,
) -> None:
    if db.execute("SELECT 1 FROM task_plans WHERE task=?", (tid,)).fetchone():
        return
    if flow == "direct":
        from . import smart_routing
        db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(["直接回复"], ensure_ascii=False)))
        smart_routing.save_task_dispatch(
            db,
            tid,
            {
                "tier": "L0",
                "label": "直连代理",
                "short_label": "直连",
                "domain": "quick",
                "domain_label": "直连代理",
                "phases": ["直接回复"],
                "shadow_steps": False,
                "cross_review": False,
                "agent": agent,
                "reason": "直连代理 · 零中间层",
                "signals": [],
            },
        )
        return
    c = db.execute("SELECT title,body,criteria,target,agent,reviewer,line FROM candidates WHERE id=?", (tid,)).fetchone()
    from . import line_context, providers, smart_routing, uploads
    all_atts = uploads.resolved_attachments(db, tid)
    cur_atts, _ = _current_round_attachments_and_materials(db, tid, all_atts, include_materials=False)
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + str(tid or ""),)).fetchone()
    task_mode = mode_row[0] if mode_row else "full"
    text = str(dispatch_text).strip() if dispatch_text is not None and str(dispatch_text).strip() else (f"{c['title']}\n{c['body']}" if c else "")
    auto_inf = db.execute("SELECT value FROM meta WHERE key=?", ("auto_flow_inferred:" + str(tid or ""),)).fetchone()
    is_auto_flow = bool(auto_inf and auto_inf["value"] == "1")
    has_target = bool(c and c["target"])
    lctx = line_context.get_line_context(db, str(c["line"] or "")) if c else {}
    has_repo_ctx = bool(lctx and lctx.get("root_path") and lctx.get("path_exists"))

    rt_dec = None
    rt_semantic_used = False
    rt_sug_flow = ""
    rt_sug_tier = ""
    rt_sug_reason = ""
    rt_sug_domain = ""
    if is_auto_flow and flow not in ("archive", "quick") and dispatch_text is None:
        from . import line_routing as _lr_disp
        rt_dec = _lr_disp.get_task_routing_decision(db, tid)
        if isinstance(rt_dec, dict) and (rt_dec.get("vision_used") or rt_dec.get("semantic_used")):
            rt_semantic_used = True
            rt_sug_flow = str(rt_dec.get("suggested_flow") or "").strip().lower()
            rt_sug_tier = str(rt_dec.get("suggested_tier") or "").strip().upper()
            rt_sug_reason = str(rt_dec.get("flow_reason") or "").strip()
            rt_sug_domain = str(rt_dec.get("suggested_domain") or "").strip().lower()
            if rt_sug_flow == "ask" and not rt_sug_tier:
                rt_sug_tier = "L1"

    ask_meta = db.execute("SELECT value FROM meta WHERE key=?", ("auto_ask_intent:" + str(tid or ""),)).fetchone()
    is_direct_ask_intent = bool(ask_meta and ask_meta["value"] == "1")
    explicit_task_reviewer = bool(
        c and str(c["reviewer"] or "").strip() not in ("", "auto", str(c["agent"] or "").strip())
    )
    is_light_ask_brief = bool(
        is_auto_flow
        and flow == "brief"
        and not has_target
        and not explicit_task_reviewer
        and (
            (rt_sug_flow == "ask" and rt_sug_tier in ("", "L0", "L1"))
            or (is_direct_ask_intent and rt_sug_flow in ("", "ask") and rt_sug_tier in ("", "L0", "L1"))
        )
    )
    if is_light_ask_brief and c:
        from . import harness as _hr_ask
        ask_requires_review = _hr_ask._requires_explicit_review(
            {"title": c["title"], "body": text, "criteria": c["criteria"]},
            feedback=False,
            verified_read=(task_mode == "sandbox"),
        )
        if not ask_requires_review:
            disp_l1 = smart_routing.classify_dispatch_tier(
                text,
                flow="brief",
                has_attachments=bool(cur_atts),
                task_mode=task_mode,
                has_target=False,
                is_direct_model=False,
                has_repo_context=has_repo_ctx,
                explicit_flow=False,
                suggested_tier="L1",
                suggested_reason=rt_sug_reason or "轻量问答与单轮验证直跑",
                suggested_domain=rt_sug_domain,
            )
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(["直接回复"], ensure_ascii=False)))
            smart_routing.save_task_dispatch(
                db,
                tid,
                {
                    **disp_l1,
                    "tier": "L1",
                    "label": "单体追踪",
                    "short_label": "L1 单体",
                    "phases": ["直接回复"],
                    "shadow_steps": False,
                    "cross_review": False,
                    "agent": agent,
                },
            )
            return

    routing: dict = {}
    if flow not in ("archive", "quick") and _is_routing_agent(agent):
        routing = providers.resolve_effective_routing_policy(
            db, agent_spec=agent, text=text, flow=flow, has_attachments=bool(cur_atts), task_mode=task_mode,
        )
        stages = routing.get("stages") or []
        if routing.get("mode") == "role" and routing.get("custom_stages") and stages and (flow != "brief" or routing.get("brief_plan", True)):
            pnames = [st["name"] for st in stages]
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(pnames, ensure_ascii=False)))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_stage_specs:" + tid, json.dumps(stages, ensure_ascii=False)))
            disp = smart_routing.classify_dispatch_tier(
                text, flow=flow, has_attachments=bool(cur_atts), task_mode=task_mode,
                has_target=has_target, has_repo_context=has_repo_ctx, explicit_flow=True, phases=pnames,
            )
            smart_routing.save_task_dispatch(db, tid, {**disp, "agent": agent})
            return
        if flow == "brief" and routing.get("brief_plan_effective"):
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(BRIEF_PLANNED_PHASES, ensure_ascii=False)))
            disp = smart_routing.classify_dispatch_tier(
                text, flow=flow, has_attachments=bool(cur_atts), task_mode=task_mode,
                has_target=has_target, has_repo_context=has_repo_ctx, explicit_flow=True, phases=BRIEF_PLANNED_PHASES,
            )
            smart_routing.save_task_dispatch(db, tid, {**disp, "agent": agent})
            return

    saved_params = task_params_map(db).get(tid, {}) if str(agent or "").startswith("model:") else {}
    is_direct_model = bool(
        flow != "archive"
        and str(agent or "").startswith("model:")
        and providers.is_direct_model_agent(db, agent, saved_params)
    )
    if is_direct_model and (flow == "quick" or is_auto_flow):
        db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(["直接回复"], ensure_ascii=False)))
        disp = smart_routing.classify_dispatch_tier(
            text, flow="quick", has_attachments=bool(cur_atts), task_mode=task_mode,
            has_target=has_target, is_direct_model=True, has_repo_context=has_repo_ctx,
        )
        smart_routing.save_task_dispatch(db, tid, {**disp, "agent": agent})
        return

    same_engine = bool(c and (c["reviewer"] in ("auto", c["agent"])))
    if same_engine and c:
        from . import composer_models as _cm_disp
        t_rules = _cm_disp.task_rules(db, tid)
        rev_rule = t_rules.get("review")
        exec_rule = t_rules.get("execute")
        eff_exec_ag = str((exec_rule or {}).get("agent") or c["agent"] or "auto").strip()
        eff_rev_ag = str((rev_rule or {}).get("agent") or "").strip()
        if eff_rev_ag and eff_rev_ag not in ("auto", eff_exec_ag):
            same_engine = False
    distinct_role_rev = bool(
        routing.get("mode") == "role"
        and routing.get("reviewer")
        and routing.get("reviewer") != "auto"
        and routing.get("reviewer") != routing.get("executor")
    )

    if is_auto_flow and flow not in ("archive", "quick"):
        disp = smart_routing.classify_dispatch_tier(
            text,
            flow=flow,
            has_attachments=bool(cur_atts),
            task_mode=task_mode,
            has_target=has_target,
            is_direct_model=is_direct_model,
            has_repo_context=has_repo_ctx,
            explicit_flow=False,
            suggested_tier=rt_sug_tier,
            suggested_reason=rt_sug_reason,
            suggested_domain=rt_sug_domain,
        )
        tier = disp["tier"]
        if tier in ("L0", "L1") and c:
            from . import harness as _hr_floor
            if _hr_floor._requires_explicit_review(
                {"title": c["title"], "body": text, "criteria": c["criteria"]},
                feedback=False,
                verified_read=(task_mode == "sandbox"),
            ):
                tier = "L2"
                rec_hr = (
                    ["研发与实现", "独立验收"]
                    if flow == "build"
                    else (["调研", "独立验收"] if flow == "research" else ["交付草稿", "验收"])
                )
                disp = {
                    **disp,
                    "tier": "L2",
                    "label": "双步闭环",
                    "short_label": "L2 双步",
                    "phases": rec_hr,
                    "cross_review": True,
                }
        if flow == "build":
            if tier in ("L0", "L1") and same_engine and not has_target and not distinct_role_rev:
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(["直接回复"], ensure_ascii=False)))
                smart_routing.save_task_dispatch(db, tid, {**disp, "agent": agent})
                return
            if tier == "L2" or (tier in ("L0", "L1") and (has_target or distinct_role_rev or not same_engine)):
                rec_b = list(disp["phases"]) if tier == "L2" else ["研发与实现", "独立验收"]
                disp_b = (
                    {**disp, "agent": agent}
                    if tier == "L2"
                    else {**disp, "tier": "L2", "label": "双步闭环", "short_label": "L2 双步", "phases": rec_b, "cross_review": True, "agent": agent}
                )
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(rec_b, ensure_ascii=False)))
                smart_routing.save_task_dispatch(db, tid, disp_b)
                return
            # True L3 -> keep full FLOWS["build"]
            db.execute("DELETE FROM meta WHERE key IN (?,?)", ("task_phases:" + tid, "task_stage_specs:" + tid))
            eff_b = list(FLOWS["build"])
            disp_b = {**disp, "tier": "L3", "label": "完整编排", "short_label": "L3 编排", "phases": eff_b, "agent": agent} if not same_engine else {**disp, "agent": agent}
            smart_routing.save_task_dispatch(db, tid, disp_b)
            return
        if flow == "brief":
            if tier == "L3":
                rec_br3 = list(disp["phases"]) if len(disp.get("phases") or ()) >= 3 else list(BRIEF_PLANNED_PHASES)
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(rec_br3, ensure_ascii=False)))
                smart_routing.save_task_dispatch(
                    db,
                    tid,
                    {**disp, "tier": "L3", "label": "完整编排", "short_label": "L3 编排", "phases": rec_br3, "cross_review": True, "agent": agent},
                )
                return
            if tier == "L2" or (tier in ("L0", "L1") and (has_target or distinct_role_rev or not same_engine)):
                rec_br2 = list(disp["phases"]) if (tier == "L2" and len(disp.get("phases") or ()) == 2) else ["交付草稿", "验收"]
                disp_br2 = (
                    {**disp, "phases": rec_br2, "agent": agent}
                    if tier == "L2"
                    else {**disp, "tier": "L2", "label": "双步闭环", "short_label": "L2 双步", "phases": rec_br2, "cross_review": True, "agent": agent}
                )
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(rec_br2, ensure_ascii=False)))
                smart_routing.save_task_dispatch(db, tid, disp_br2)
                return
            if tier in ("L0", "L1") and os.getenv("APLIOT_BRIEF_SELF_REVIEW", "0").strip().lower() not in ("1", "true", "on"):
                if not has_target and same_engine and not distinct_role_rev:
                    db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(["直接回复"], ensure_ascii=False)))
                    l1_disp = {**disp, "tier": "L1", "label": "单体追踪", "short_label": "L1 单体", "agent": agent}
                    smart_routing.save_task_dispatch(db, tid, l1_disp)
                    return
        if flow == "research":
            if tier in ("L0", "L1") and same_engine and not has_target and not distinct_role_rev:
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(["直接回复"], ensure_ascii=False)))
                smart_routing.save_task_dispatch(db, tid, {**disp, "agent": agent})
                return
            if tier == "L2" or (tier in ("L0", "L1") and (has_target or distinct_role_rev or not same_engine)):
                rec_r = list(disp["phases"]) if tier == "L2" else ["调研", "独立验收"]
                disp_r = (
                    {**disp, "agent": agent}
                    if tier == "L2"
                    else {**disp, "tier": "L2", "label": "双步闭环", "short_label": "L2 双步", "phases": rec_r, "cross_review": True, "agent": agent}
                )
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(rec_r, ensure_ascii=False)))
                smart_routing.save_task_dispatch(db, tid, disp_r)
                return
            db.execute("DELETE FROM meta WHERE key IN (?,?)", ("task_phases:" + tid, "task_stage_specs:" + tid))
            eff_r3 = list(FLOWS["research"])
            smart_routing.save_task_dispatch(
                db,
                tid,
                {**disp, "tier": "L3", "label": "完整编排", "short_label": "L3 编排", "phases": eff_r3, "cross_review": True, "agent": agent},
            )
            return

    db.execute("DELETE FROM meta WHERE key IN (?,?)", ("task_phases:" + tid, "task_stage_specs:" + tid))
    eff_phases = list(FLOWS.get(flow, FLOWS["brief"]))
    disp = smart_routing.classify_dispatch_tier(
        text,
        flow=flow,
        has_attachments=bool(cur_atts),
        task_mode=task_mode,
        has_target=has_target,
        is_direct_model=is_direct_model,
        has_repo_context=has_repo_ctx,
        explicit_flow=True,
        phases=eff_phases,
    )
    smart_routing.save_task_dispatch(db, tid, {**disp, "agent": agent})
CATALOG = {
    "verify": "内容交付后复算 SHA-256，并与交付回执比对。在 UTF-8 文本样例上可独立验证。",
    "resume": "逐阶段保存输出和输入版本；恢复时从第一个没有成功记录的阶段继续。",
}


class Store:
    @classmethod
    def open_existing(cls, root):
        """Lightweight read/tx handle for an already-initialized DB without running DDL migrations."""
        inst = cls.__new__(cls)
        inst.root = Path(root)
        inst.path = inst.root / "workbench.sqlite3"
        inst._write_version = 0
        inst._write_version_lock = threading.Lock()
        return inst

    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.root / "workbench.sqlite3"
        self._write_version = 0
        self._write_version_lock = threading.Lock()
        with self.tx() as db:
            version=db.execute("PRAGMA user_version").fetchone()[0]
            if version>5:
                raise RuntimeError("数据文件来自更高版本，请使用匹配的工作台版本")
            from .knowledge import SCHEMA as knowledge_schema
            from .workflows import SCHEMA as workflow_schema
            from .schedules import SCHEMA as schedules_schema
            from .application.im.weekly import SCHEMA as weekly_schema
            from .agent_core import SCHEMA as agent_schema
            from .artifacts import SCHEMA as artifacts_schema
            from .code_changes import SCHEMA as code_changes_schema
            from .collab import SCHEMA as collab_schema
            from .line_context import SCHEMA as line_context_schema
            from .goals_plans import SCHEMA as goals_plans_schema, ensure_schema_columns as ensure_goals_plans_columns
            from .work_tracks import SCHEMA as work_tracks_schema, ensure_schema_columns as ensure_work_tracks_columns
            from .team import SCHEMA as team_schema, ensure_line_team_columns
            from .feishu_kb import SCHEMA as feishu_kb_schema
            from .feishu_proxy import SCHEMA as feishu_proxy_schema
            from .secretary_store import SCHEMA as secretary_schema, ensure_schema_columns as ensure_secretary_columns
            from .bot_group import SCHEMA as bot_group_schema, ensure_schema_columns as ensure_bot_group_columns
            from .secretary_scope import SCHEMA as secretary_scope_schema
            from .intent_feedback import SCHEMA as intent_feedback_schema
            from .context_engine import SCHEMA as context_engine_schema
            from .my_workflows import SCHEMA as my_workflows_schema
            from .daemons import SCHEMA as daemons_schema, ensure_schema_columns as ensure_daemons_columns
            from .schedules import ensure_schema_columns as ensure_schedules_columns
            db.executescript("BEGIN IMMEDIATE;\n"+SCHEMA+knowledge_schema+workflow_schema+my_workflows_schema+schedules_schema+weekly_schema+agent_schema+artifacts_schema+code_changes_schema+collab_schema+line_context_schema+goals_plans_schema+work_tracks_schema+team_schema+feishu_kb_schema+feishu_proxy_schema+secretary_schema+bot_group_schema+secretary_scope_schema+context_engine_schema+daemons_schema+"\nPRAGMA user_version=5;")
            ensure_goals_plans_columns(db)
            ensure_work_tracks_columns(db)
            ensure_line_team_columns(db)
            ensure_secretary_columns(db)
            ensure_bot_group_columns(db)
            ensure_daemons_columns(db)
            ensure_schedules_columns(db)
            # Legacy habit tables receive bot_id above, before its feedback index.
            db.executescript("BEGIN IMMEDIATE;\n"+intent_feedback_schema)
            # Backward-compatible additive columns on usage_records (stays v5-compatible)
            usage_cols = {r[1] for r in db.execute("PRAGMA table_info(usage_records)").fetchall()}
            if "context_tokens" not in usage_cols:
                db.execute("ALTER TABLE usage_records ADD COLUMN context_tokens INTEGER DEFAULT 0")
            if "context_window" not in usage_cols:
                db.execute("ALTER TABLE usage_records ADD COLUMN context_window INTEGER DEFAULT 0")
            # Backward-compatible additive column on line_contexts (stays v5-compatible)
            lctx_cols = {r[1] for r in db.execute("PRAGMA table_info(line_contexts)").fetchall()}
            if "default_model_params" not in lctx_cols:
                db.execute("ALTER TABLE line_contexts ADD COLUMN default_model_params TEXT NOT NULL DEFAULT ''")
            # Backward-compatible additive column on session_meta for UA-based pairing dedup (stays v5-compatible)
            smeta_cols = {r[1] for r in db.execute("PRAGMA table_info(session_meta)").fetchall()}
            if "ua_hash" not in smeta_cols:
                db.execute("ALTER TABLE session_meta ADD COLUMN ua_hash TEXT NOT NULL DEFAULT ''")
            # Backfill bot:thread:<id> marker for any Veeco Bot matter threads and Bot Group member threads
            db.execute(
                "INSERT OR IGNORE INTO meta(key,value) "
                "SELECT 'bot:thread:' || thread_id, '1' FROM bot_matters WHERE trim(thread_id) <> ''"
            )
            db.execute(
                "INSERT OR IGNORE INTO meta(key,value) "
                "SELECT 'bot:thread:' || thread_id, '1' FROM bot_group_members WHERE trim(thread_id) <> ''"
            )
            try:
                from . import bot_group as _bg_mig
                _bg_mig.migrate_legacy_master_copy(db)
            except Exception:
                pass
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('personal','个人工作')")
        # Concurrent first launches may both try to upgrade a rollback journal.
        # Release the reader between attempts. Never rerun the data migration.
        for attempt in range(6):
            try:
                with closing(self.connect()) as db:
                    db.execute("PRAGMA journal_mode=WAL").fetchone()
                break
            except sqlite3.OperationalError as exc:
                if not is_sqlite_busy(exc) or attempt == 5:
                    raise
                time.sleep(0.01 * (2 ** attempt))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("PRAGMA cache_size=-16000")
        db.execute("PRAGMA temp_store=MEMORY")
        return db

    @contextmanager
    def read(self):
        """Read-only WAL snapshot transaction without acquiring SQLite's write lock."""
        db = self.connect()
        try:
            db.execute("BEGIN DEFERRED")
            yield db
        finally:
            try:
                db.rollback()
            except sqlite3.Error:
                pass
            db.close()

    @property
    def write_version(self) -> int:
        return self._write_version

    def db_fingerprint(self) -> tuple[int, int, int, int, int]:
        """Fast (~5us) cross-connection DB mutation fingerprint combining in-process write_version
        with main DB and WAL file (mtime_ns, size)."""
        try:
            st_main = os.stat(self.path)
            m_mt, m_sz = int(st_main.st_mtime_ns), int(st_main.st_size)
        except OSError:
            m_mt, m_sz = 0, 0
        try:
            st_wal = os.stat(str(self.path) + "-wal")
            w_sz = int(st_wal.st_size)
            w_mt = int(st_wal.st_mtime_ns) if w_sz > 0 else 0
        except OSError:
            w_mt, w_sz = 0, 0
        return (self._write_version, m_mt, m_sz, w_mt, w_sz)

    def bump_write_version(self) -> int:
        with self._write_version_lock:
            self._write_version += 1
            return self._write_version

    @contextmanager
    def tx(self, *, busy_timeout_ms=None):
        db = self.connect()
        prev_hooks = getattr(_TX_LOCAL, "post_commit_hooks", None)
        prev_write_db = getattr(_TX_LOCAL, "active_write_db", None)
        hooks: list = []
        _TX_LOCAL.post_commit_hooks = hooks
        _TX_LOCAL.active_write_db = db
        committed = False
        try:
            if busy_timeout_ms is not None:
                db.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
            committed = True
        except BaseException:
            db.rollback()
            raise
        finally:
            _TX_LOCAL.post_commit_hooks = prev_hooks
            _TX_LOCAL.active_write_db = prev_write_db
            db.close()
        if committed:
            self.bump_write_version()
        if committed and hooks:
            for fn in hooks:
                try:
                    fn()
                except Exception:
                    pass

    @staticmethod
    def is_write_connection(db) -> bool:
        return db is not None and getattr(_TX_LOCAL, "active_write_db", None) is db


def now():
    return int(time.time())


def rows(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]


def meta_prefix_bounds(prefix: str) -> tuple[str, str]:
    """Return inclusive/exclusive string range bounds so SQLite meta queries use PRIMARY KEY index."""
    if not prefix:
        return ("", "\U0010ffff")
    return (prefix, prefix[:-1] + chr(ord(prefix[-1]) + 1))


def meta_prefix_rows(db, prefix: str, *, columns: str = "key, value", order_by: str = "") -> list[dict]:
    lo, hi = meta_prefix_bounds(prefix)
    sql = f"SELECT {columns} FROM meta WHERE key >= ? AND key < ?"
    if order_by:
        sql += f" ORDER BY {order_by}"
    return rows(db, sql, (lo, hi))


def delete_meta_prefix(db, prefix: str) -> None:
    lo, hi = meta_prefix_bounds(prefix)
    db.execute("DELETE FROM meta WHERE key >= ? AND key < ?", (lo, hi))


def one(db, sql, args=()):
    row = db.execute(sql, args).fetchone()
    if not row:
        raise Problem("记录不存在", 404)
    return dict(row)


def event(db, task, kind, body):
    cur = db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (task,kind,body,now()))
    return cur.lastrowid


_RUN_RESET_EVENTS = frozenset({
    "confirmed", "turn_user", "followup", "resume", "retry", "rework",
    "agent_answer", "plan_approved", "plan_revised",
    "stop", "pause", "delivered", "takeover", "agent_question", "plan_ready",
})


def run_started_map(db, task_rows) -> dict[str, int]:
    """Return current-round actual execution start timestamp for running/publishing tasks.

    Queued and non-running tasks are omitted (0) so timers never include idle/prior rounds
    or queue wait time.
    """
    active = [
        t for t in (task_rows or [])
        if isinstance(t, dict) and str(t.get("status") or "") in ("running", "publishing") and t.get("id")
    ]
    if not active:
        return {}
    ids = [str(t["id"]) for t in active]
    placeholders = ",".join("?" for _ in ids)
    ev_rows = rows(
        db,
        f"SELECT task, kind, created FROM events WHERE task IN ({placeholders}) ORDER BY id ASC",
        tuple(ids),
    )
    by_task: dict[str, list[dict]] = {}
    for ev in ev_rows:
        by_task.setdefault(str(ev["task"]), []).append(ev)

    out: dict[str, int] = {}
    for t in active:
        tid = str(t["id"])
        run_start = 0
        material_reset = False
        for ev in by_task.get(tid, []):
            k = str(ev.get("kind") or "")
            ts = int(ev.get("created") or 0)
            if k in _RUN_RESET_EVENTS:
                run_start = 0
                material_reset = False
            elif k == "material":
                material_reset = True
            elif k == "start":
                if run_start == 0 or material_reset:
                    run_start = ts
                    material_reset = False
        if run_start <= 0:
            run_start = int(t.get("updated") or t.get("created") or 0)
        out[tid] = max(0, int(run_start or 0))
    return out


_ARCHIVE_FLOW_RE = re.compile(r"原文归档|逐字保留|归档原文|保留原文|原样归档")
_SYSTEM_CONTEXT_FOOTER_RE = re.compile(r"\n\n---\n(?:延续参考对话|延续参考任务|当前聚焦上下文)：[\s\S]*$")
_NODE_PROMPT_PREFIX_RE = re.compile(r"^\[节点(?:追问|插话)\s*·\s*[^\]]+\]\s*")
_DEFAULT_NON_BUILD_CRITERIA = frozenset({
    "",
    "完整回应交办内容，注明依据和待验证事项",
    "输出完整、可执行并带依据的交付物",
    "结论带来源依据、关键对比和待验证事项",
})


def _strip_node_prompt_prefix(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    lines = [_NODE_PROMPT_PREFIX_RE.sub("", ln).strip() for ln in raw.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()
_BUILD_ACTION_RE = re.compile(
    r"写代码|改代码|实际做修改|做修改|修改一下|改一下|改下|修一下|修下|修\s*bug|修复|重构|开发|实现|编码|写脚本|改样式|加单测|补单测|写单测|编译|构建|部署上线|"
    r"(?:发(?:布)?|推(?:送)?|部署|切|同步)到?(?:线上|生产|预发|测试环境|远端|\bprod\b|\bstaging\b)|"
    r"正式发版|发个?版|发起发布|执行发布|部署(?:一下|吧|上去)|合入(?:主干|分支|master|main)|合并分支|回滚(?:一下|版本|线上)|"
    r"迁移数据库|改造|调试|排查|定位问题|解决报错|新增接口|改接口|联调|跑测|跑一下测试|初步验收|提交\s*pr|"
    r"\b(?:fix|bugfix|refactor|implement|commit|deploy|release|migrate|debug|rollback)\b",
    re.I,
)
_BUILD_FLOW_RE = re.compile(
    r"写代码|改代码|实际做修改|修\s*bug|修复|重构|开发|实现|接口|单测|单元测试|集成测试|脚本|编译|构建|部署|发版|预发|回滚|样式|前端|后端|数据库|迁移|联调|跑测|"
    r"\b(?:git|pr|commit|diff|sql|css|html|python|typescript|javascript|swift|react|vue|api|cli|bug|fix|refactor)\b",
    re.I,
)
_UI_CHANGE_RE = re.compile(
    r"(?:按钮|图标|入口|控件|菜单|下拉|工具栏|顶栏|侧栏|标题栏|卡片|弹窗|下一件|主题色|配色|颜色|字号|边距|对齐|布局|\b(?:icon|hover|cursor|theme|color)\b)"
    r"[^。！？?\n]{0,32}(?:多余|碍事|不需要|去掉|删掉|移除|隐藏|闪烁|老闪|点不动|点不开|进错页面|改成|改为|改一下|改下|统一成|统一改|统一一下|调整一下|调整下|对齐)"
    r"|(?:去掉|删掉|移除|隐藏|改成|改为|统一成|统一改)[^。！？?\n]{0,20}(?:按钮|图标|入口|控件|菜单|下拉|下一件|主题色|配色|颜色|样式|#[0-9a-f]{3,8})"
    r"|(?:鼠标|悬停)[^。！？?\n]{0,24}(?:老闪|闪烁|一闪一闪)",
    re.I,
)
_ATTACHED_REMOVAL_RE = re.compile(
    r"^(?:这(?:个|里|一项|一块|处)|截图里(?:的)?这(?:个|一项))"
    r"(?:有点|有些|太|比较|感觉)?多余[，,、 ]*(?:不需要(?:了|吧)?|不用(?:了|吧)?|(?:可以)?去掉(?:吧)?)[。！!？?\s]*$"
)
_ADVICE_ONLY_RE = re.compile(r"先别(?:改|动)|暂不(?:改|动)|不要(?:实际)?(?:改|动)|(?:只|仅)(?:需|想)?(?:分析|评估|讨论|建议|看看)|(?:给|提)(?:点|些|个)?建议")
_READONLY_QUERY_RE = re.compile(
    r"看看|看一下|看下|查一下|查查|查询|查看|有哪些|做了哪些|盘点|梳理|汇总|总结|列出|统计|整理|回顾|了解下|了解|介绍|解释|说明|"
    r"文档|规范|wiki|飞书|知识库|需求清单|需求归档",
    re.I,
)
_CODE_HINT_RE = re.compile(r"\.(?:py|js|ts|tsx|jsx|css|html|swift|go|rs|java|json|sql|sh)\b|报错|异常|测试失败|修改|改动|调整|优化|验收", re.I)
_RESEARCH_FLOW_RE = re.compile(r"调研|竞品|对比|分析|研究|检索|搜集|查一下|查查|搜索一下|前两页|产品情况|市场|趋势|方案评估|报告|综述")
_DEEP_RESEARCH_RE = re.compile(r"调研|竞品|对比|分析|研究|检索|搜集|前两页|产品情况|市场|趋势|方案评估|报告|综述")
_QUICK_URL_OR_DOMAIN_RE = re.compile(
    r"https?://|\b[a-z0-9-]+\.(?:com|cn|io|ai|org|net|xin|dev|app|co|me|cc|tv|gov|edu)\b",
    re.I,
)
_QUICK_FILE_RE = re.compile(
    r"(?:^|\s)(?:/Users/|~/)|"
    r"\.(?:csv|tsv|md|markdown|json|jsonl|py|js|mjs|cjs|ts|tsx|jsx|css|html|htm|xml|yaml|yml|toml|sql|sh|zsh|swift|rs|go|c|h|cpp|xlsx|xls|pdf|png|jpg|jpeg|webp|gif|txt|svg|docx?|pptx?)\b",
    re.I,
)
_QUICK_HEAVY_RE = re.compile(
    r"导出|生成|保存|写入|创建|新建|整理|汇总|抓取|爬取|打开|点击|截图|截屏|登录|扫码|翻译|改写|润色|扩写|起草|撰写|"
    r"周报|日报|月报|方案|计划|表格|图表|PPT|PDF|CSV|Excel|Markdown|文档|邮件|飞书|微信|日程|官网|教程|步骤|"
    r"帮我(?:做|写|核|改|建|删|发|读|分析|总结|梳理)",
    re.I,
)
_QUICK_PING_RE = re.compile(
    r"^(?:test(?:ing)?\d*|demo\d*|ping|pong|hello(?:\s+world|\s+there)?|hi+(?:\s+there)?|hey+(?:\s+there)?|yo+|ok(?:ay)?|"
    r"ni\s*hao|nin\s*hao|ha\s*lou|zao(?:\s*an)?|wan\s*an|xie\s*xie|(?:ha){2,}|(?:he){2,}|emm+|"
    r"好的(?:谢谢)?|收到|测试(?:一下|下)?|试试|在吗|在么|在不在|干嘛呢|在干嘛|"
    r"你好[呀啊吗嘛]?|您好|哈喽[呀啊]?|嗨+|早|早安|早上好|下午好|晚上好|晚安|谢谢|感谢|"
    r"(?:(?:哈哈+|呵呵+|嗯+|哦+|好(?:的|吧|啦|呀)?)\s*[,，。!！\s]*)?(?:没有(?:了|啦|呢|呀)?|没啥(?:了|事)?|没事(?:了|啦)?|不用(?:了|啦)?|先这样(?:吧)?)|"
    r"no(?:pe|thing)?|哈哈+|呵呵+|嗯+|啊+|哦+|\d{1,6}|[a-z]{1,6}\d{1,4})[\s!！?？。.,，~～]*$",
    re.I,
)
_QUICK_QA_RE = re.compile(
    r"(?:你是谁|你叫什么|你能做什么|你能干嘛|有什么功能|怎么用你|介绍一下你自己|"
    r"^\s*\d+\s*[+\-*/×÷]\s*\d+|等于几|是什么意思|啥意思|怎么读|怎么拼|星期几|周几|几点|几号|日期|时差|"
    r"天气|气温|温度|下雨|下雪|冷不冷|热不热|穿什么|汇率|股价|金价|油价|币价|新闻|热搜|"
    r"咋样|怎么样|是什么|有哪些|有多少|能不能|可不可以|为什么|在哪|哪里|多远|多久|几岁|谁是)",
    re.I,
)
_READONLY_PROGRESS_QUERY_RE = re.compile(
    r"(?:(?:进展|进度|状态|近况|情况)(?:到哪|到哪里|如何|怎么样|咋样|怎样|是啥|是什么|汇总|总结|了[吗么呢]?)|"
    r"(?:到哪(?:儿|里)?了|做到哪(?:儿|里)?了|跑到哪(?:儿|里)?了|发版到哪个版本|哪个版本了|(?:现在|目前|当前)?(?:啥|什么)(?:进展|进度|状态|情况|版本))|"
    r"(?:(?:最近|本周|这周|上周|今天|昨天|近期)[^。！？?\n]{0,20}(?:做了(?:哪些|什么)|完成了(?:哪些|什么)|有什么进展|进展|改动|变化|总结|汇总))|"
    r"(?:^(?:帮我|帮忙|麻烦|请)?(?:看看|看下|看一下|查一下|查查|查询|查看|了解下|了解一下|总结(?:一下|下)?|汇总(?:一下|下)?|梳理(?:一下|下)?|盘点(?:一下|下)?|把[^。！？?\n]{0,24}(?:整理|汇总|总结|梳理))[^。！？?\n]{0,48}(?:进展|进度|状态|情况|版本|到哪|结果|汇总|总结|概况|概览|结论|要点|改动|待办))|"
    r"(?:^(?:帮我|帮忙|麻烦|请)?(?:把[^。！？?\n]{0,28}(?:整理|汇总|总结|梳理)(?:一下|下|出来)?|(?:总结|汇总|梳理|盘点)(?:一下|下)[^。！？?\n]{0,36})[。！？?!\s]*$))",
    re.I,
)
_READONLY_PROGRESS_HEAVY_RE = re.compile(
    r"导出|生成|保存|写入|创建|新建|抓取|爬取|打开|点击|截图|截屏|登录|扫码|翻译|改写|润色|扩写|起草|撰写|"
    r"整理成|汇总成|总结成|梳理成|"
    r"周报|日报|月报|方案|计划|表格|图表|PPT|PDF|CSV|Excel|Markdown|邮件|飞书|微信|日程|官网|教程|步骤|"
    r"帮我(?:做|写|核|改|建|删|发|读|分析)",
    re.I,
)
_GENERIC_SESSION_TITLES = {
    "今日工作台",
    "新对话",
    "新会话",
    "new session",
    "未命名任务",
    "延续任务",
    "后续跟进",
    "结合附带图片继续处理",
    "结合附带图片补充处理",
    "结合附带文件与图片继续处理",
    "结合附带文件与图片补充处理",
    "请分析附带图片",
    "分析所附图片内容并给出结论",
    "分析所附文件与图片内容并给出结论",
    "帮我看看",
    "看下",
    "看看",
}
_MINOR_FOLLOWUP_RE = re.compile(
    r"^(?:继续(?:吧|执行|处理|推进|往下|做|改|写)?|好(?:的|吧|了|呀|啊)?|可以(?:了|吗|呀|啊)?|行(?:吧|啊)?|"
    r"没问题|确认(?:一下|执行|通过)?|批准(?:执行)?|同意|按这个(?:来|做|执行)?|按方案(?:来|做|执行)?|就这样(?:吧)?|"
    r"开始(?:吧|执行)?|执行(?:吧)?|运行(?:吧)?|重试(?:一下)?|再试试|试试(?:看)?|再来一次|再看看|再看下|帮我再看看|"
    r"看看结果|验收(?:一下)?|提交(?:吧)?|收到|明白|知道了|谢谢|多谢|麻烦了|辛苦了|"
    r"go(?:\s+ahead)?|continue|proceed|retry|run\s+it|do\s+it|lgtm|yes|yep|sure|approved?|confirm|"
    r"looks\s+good|sounds\s+good|thanks|thank\s+you)[\s!！?？。.,，~～]*$",
    re.I,
)
_TITLE_DSML_RE = re.compile(
    r"</?(?:\s*[|｜]+\s*DSML\s*[|｜]+[^>]*|(?:antml:)?(?:function_calls|tool_call|invoke|parameter|thinking|thought)\b[^>]*)>",
    re.I,
)


def derive_task_title(raw_text: str, limit: int = 36) -> str:
    """Extract a clean single-line title from user prompt text."""
    cleaned = _SYSTEM_CONTEXT_FOOTER_RE.sub("", str(raw_text or "")).strip()
    cleaned = re.sub(r"(?:^|\n\n)\[附带上下文\]\n(?:[^\n]+(?:\n- [^\n]+)*)(?=\n\n|$)", "", cleaned).strip()
    cleaned = _TITLE_DSML_RE.sub("", cleaned).strip()
    if not cleaned:
        m_ref = re.search(r"-\s*引用任务\s*(?:#task\d+\s*[：:]\s*)?(.+?)\s*\(task:[A-Za-z0-9_-]{4,80}\)", str(raw_text or ""))
        if m_ref and m_ref.group(1).strip():
            cleaned = f"结合「{m_ref.group(1).strip()}」继续推进"
        else:
            return ""
    picked = ""
    for ln in cleaned.splitlines():
        s = ln.strip()
        if not s or s.startswith("---") or s.startswith("【工作台") or s.startswith("[system"):
            continue
        s = re.sub(r"^(?:#{1,6}|>|[-*+•])\s+", "", s).strip()
        s = " ".join(s.split()).strip()
        if s:
            picked = s
            break
    if not picked:
        return ""
    if limit > 0 and len(picked) > limit:
        return picked[: max(1, limit - 1)].rstrip() + "…"
    return picked


def is_trivial_title(text: str) -> bool:
    """Return True when title is empty, a greeting/ping, or a generic placeholder."""
    clean = derive_task_title(text, limit=180)
    if not clean or re.fullmatch(r"[\W_]+", clean):
        return True
    if clean.lower() in _GENERIC_SESSION_TITLES:
        return True
    return bool(_QUICK_PING_RE.match(clean))


def is_minor_followup_prompt(text: str) -> bool:
    """Return True when a follow-up message is only a short ack/nudge rather than a new task topic."""
    clean = derive_task_title(text, limit=180)
    if not clean:
        return True
    if is_trivial_title(clean):
        return True
    if len(clean) <= 2:
        return True
    return bool(_MINOR_FOLLOWUP_RE.match(clean))


def _manual_title_key(kind: str, item_id: str) -> str:
    clean_kind = str(kind or "").strip().lower()
    norm_kind = "thread" if clean_kind == "thread" else "task"
    return f"title_manual:{norm_kind}:{str(item_id or '').strip()}"


def is_manual_title(db, kind: str, item_id: str) -> bool:
    clean_id = str(item_id or "").strip()
    if not clean_id:
        return False
    row = db.execute("SELECT value FROM meta WHERE key=?", (_manual_title_key(kind, clean_id),)).fetchone()
    return bool(row and str(row["value"] or "").strip())


def resolve_task_titles(db, task_rows: list[dict], *, limit: int = 36) -> dict[str, dict[str, str]]:
    """Resolve both stable session_title and current-turn current_title for a batch of task rows."""
    if not task_rows:
        return {}
    tids = [str(r.get("id") or "") for r in task_rows if r.get("id")]
    if not tids:
        return {}
    manual_ids = {
        r["key"].split(":", 2)[2]
        for r in meta_prefix_rows(db, "title_manual:task:", columns="key")
        if len(r["key"].split(":", 2)) == 3
    }
    placeholders = ",".join("?" for _ in tids)
    turn_events = rows(
        db,
        f"SELECT task, id, body FROM events WHERE kind='turn_user' AND task IN ({placeholders}) ORDER BY id ASC",
        tuple(tids),
    )
    turns_by_task: dict[str, list[tuple[int, str]]] = {}
    for ev in turn_events:
        data = _parse_json_obj(ev["body"])
        try:
            rno = int(data.get("round") or 1)
        except (TypeError, ValueError):
            rno = 1
        turns_by_task.setdefault(ev["task"], []).append((rno, str(data.get("prompt") or "")))

    out: dict[str, dict[str, str]] = {}
    for r in task_rows:
        tid = str(r.get("id") or "")
        if not tid:
            continue
        raw_title = str(r.get("title") or "").strip()
        raw_body = str(r.get("body") if r.get("body") is not None else (r.get("body_excerpt") or "")).strip()
        manual = tid in manual_ids
        user_turns = turns_by_task.get(tid) or []
        is_multi_turn = len(user_turns) >= 2

        first_substantive = ""
        latest_substantive = ""
        latest_substantive_round = 0
        for rno, prompt in user_turns:
            cand = derive_task_title(prompt, limit=limit)
            if cand and not is_minor_followup_prompt(cand):
                if not first_substantive:
                    first_substantive = cand
                latest_substantive = cand
                latest_substantive_round = rno
        body_cand = derive_task_title(raw_body, limit=limit)
        body_is_substantive = bool(body_cand and not is_minor_followup_prompt(body_cand))
        if not first_substantive and body_is_substantive:
            first_substantive = body_cand

        if manual or (raw_title and not is_trivial_title(raw_title)):
            session_title = raw_title or "未命名任务"
        elif first_substantive:
            session_title = first_substantive
        else:
            session_title = raw_title or "未命名任务"

        if is_multi_turn:
            if latest_substantive and latest_substantive_round >= 2:
                current_title = latest_substantive
            elif latest_substantive and is_trivial_title(session_title):
                current_title = latest_substantive
            else:
                current_title = session_title
        else:
            if not manual and is_trivial_title(raw_title) and body_is_substantive:
                current_title = body_cand
            else:
                current_title = session_title

        out[tid] = {
            "session_title": session_title,
            "current_title": current_title,
        }
    return out


def is_quick_request(
    title: str,
    body: str,
    *,
    has_attachments: bool = False,
    exec_mode: str = "full",
    target: str = "",
) -> bool:
    """Return True when input is a trivial ping/test/greeting or short everyday Q&A/lookup."""
    if has_attachments or str(exec_mode or "").strip().lower() == "computer_use" or bool(str(target or "").strip()):
        return False
    t_str = str(title or "").strip()
    b_str = str(body or "").strip()
    if not t_str:
        combined = b_str
    elif not b_str or t_str == b_str or b_str.startswith(t_str.rstrip("…")) or t_str.rstrip("？?！!。.") == b_str.rstrip("？?！!。."):
        combined = b_str or t_str
    else:
        combined = f"{t_str}\n{b_str}"
    combined = combined.strip()
    if not combined:
        return False
    lines = [ln for ln in combined.splitlines() if ln.strip()]
    if len(lines) >= 3 or len(combined) > 80:
        return False
    if "@" in combined:
        return False
    if (
        _QUICK_URL_OR_DOMAIN_RE.search(combined)
        or _QUICK_FILE_RE.search(combined)
        or _ARCHIVE_FLOW_RE.search(combined)
        or _BUILD_FLOW_RE.search(combined)
        or _DEEP_RESEARCH_RE.search(combined)
        or _CODE_HINT_RE.search(combined)
        or _QUICK_HEAVY_RE.search(combined)
    ):
        return False
    if len(lines) == 1 and _QUICK_PING_RE.match(lines[0]):
        return True
    if len(lines) == 1 and len(combined) <= 50 and _QUICK_QA_RE.search(combined):
        return True
    if len(lines) <= 2 and len(combined) <= 80 and _READONLY_PROGRESS_QUERY_RE.search(combined):
        return True
    return False


def is_readonly_progress_query(
    title: str,
    body: str,
    *,
    has_attachments: bool = False,
    exec_mode: str = "full",
    target: str = "",
) -> bool:
    """Return True for short read-only status/progress lookups that should stay single-stage `quick`."""
    if has_attachments or str(exec_mode or "").strip().lower() == "computer_use" or bool(str(target or "").strip()):
        return False
    t_str = str(title or "").strip()
    b_str = str(body or "").strip()
    if not t_str:
        combined = b_str
    elif not b_str or t_str == b_str or b_str.startswith(t_str.rstrip("…")) or t_str.rstrip("？?！!。.") == b_str.rstrip("？?！!。."):
        combined = b_str or t_str
    else:
        combined = f"{t_str}\n{b_str}"
    combined = combined.strip()
    if not combined or len(combined) > 120 or "@" in combined:
        return False
    if (
        _QUICK_URL_OR_DOMAIN_RE.search(combined)
        or _QUICK_FILE_RE.search(combined)
        or _ARCHIVE_FLOW_RE.search(combined)
        or _BUILD_ACTION_RE.search(combined)
        or _UI_CHANGE_RE.search(combined)
        or _DEEP_RESEARCH_RE.search(combined)
        or _READONLY_PROGRESS_HEAVY_RE.search(combined)
    ):
        return False
    return bool(_READONLY_PROGRESS_QUERY_RE.search(combined))


def infer_flow(
    title: str,
    body: str,
    *,
    agent: str = "auto",
    line_ctx: dict | None = None,
    has_attachments: bool = False,
    exec_mode: str = "full",
    target: str = "",
) -> str:
    """Infer execution flow from user request and line context when flow is auto/omitted."""
    if str(agent or "").strip().lower() == "local":
        return "archive"
    clean_title = _strip_node_prompt_prefix(str(title or ""))
    clean_body = _strip_node_prompt_prefix(_SYSTEM_CONTEXT_FOOTER_RE.sub("", str(body or "")).strip())
    text = f"{clean_title}\n{clean_body}".strip()
    if _ARCHIVE_FLOW_RE.search(text):
        return "archive"
    advice_only = bool(_ADVICE_ONLY_RE.search(text))
    if not advice_only and _BUILD_ACTION_RE.search(text):
        return "build"
    readonly_query = advice_only or bool(_READONLY_QUERY_RE.search(text))
    if not readonly_query and (
        _UI_CHANGE_RE.search(text) or (has_attachments and _ATTACHED_REMOVAL_RE.fullmatch(clean_body))
    ):
        return "build"
    if not readonly_query and _BUILD_FLOW_RE.search(text):
        return "build"
    if not readonly_query and line_ctx and line_ctx.get("root_path") and line_ctx.get("path_exists") and _CODE_HINT_RE.search(text):
        return "build"
    if is_quick_request(title, clean_body, has_attachments=has_attachments, exec_mode=exec_mode, target=target) or is_readonly_progress_query(
        title, clean_body, has_attachments=has_attachments, exec_mode=exec_mode, target=target
    ):
        return "quick"
    if _RESEARCH_FLOW_RE.search(text):
        return "research"
    default_flow = str((line_ctx or {}).get("default_flow") or "").strip().lower()
    if default_flow in FLOWS:
        if readonly_query and default_flow == "build":
            return "brief"
        return default_flow
    return "brief"


def maybe_escalate_task_to_build(db, tid: str, prompt: str, *, source: str = "interject") -> dict | None:
    """Dynamically upgrade an active non-build task to `build` when user injects an implementation request."""
    clean_prompt = _strip_node_prompt_prefix(str(prompt or "").strip())
    if not clean_prompt:
        return None
    t = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    c = db.execute("SELECT * FROM candidates WHERE id=?", (tid,)).fetchone()
    if not t or not c:
        return None
    old_flow = str(c["flow"] or "brief").strip().lower()
    if old_flow in ("build", "archive", "direct") or str(c["agent"] or "").strip().lower() == "local":
        return None
    t_status = str(t["status"] or "").strip().lower()
    if t_status == "done" or (t_status == "blocked" and requires_manual_acp_recovery(t["reason"])):
        # ACP recovery commentary is not authority to replace an agreed workflow.
        # Preserve ordinary explicit non-ACP implementation requests.
        return None
    if db.execute("SELECT 1 FROM task_plans WHERE task=?", (tid,)).fetchone():
        return None

    from . import line_context, providers, smart_routing, task_todolist, uploads

    lctx = line_context.get_line_context(db, str(c["line"] or ""))
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
    task_mode = mode_row[0] if mode_row else "full"
    all_atts = uploads.resolved_attachments(db, tid)
    cur_atts, _ = _current_round_attachments_and_materials(db, tid, all_atts, include_materials=False)
    inferred = infer_flow(
        "",
        clean_prompt,
        agent=str(c["agent"] or "auto"),
        line_ctx=lctx,
        has_attachments=bool(cur_atts),
        exec_mode=task_mode,
        target=str(c["target"] or ""),
    )
    if inferred != "build":
        return None

    cur_phases = task_phases(db, tid, old_flow)
    cur_stage = max(0, min(int(t["stage"] or 0), max(0, len(cur_phases) - 1)))
    has_target = bool(c["target"])
    has_repo_ctx = bool(lctx and lctx.get("root_path") and lctx.get("path_exists"))
    saved_params = task_params_map(db).get(tid, {}) if str(c["agent"] or "").startswith("model:") else {}
    is_direct_model = bool(
        str(c["agent"] or "").startswith("model:")
        and providers.is_direct_model_agent(db, str(c["agent"] or ""), saved_params)
    )
    disp = smart_routing.classify_dispatch_tier(
        clean_prompt,
        flow="build",
        has_attachments=bool(cur_atts),
        task_mode=task_mode,
        has_target=has_target,
        is_direct_model=is_direct_model,
        has_repo_context=has_repo_ctx,
        explicit_flow=False,
    )
    same_engine = bool(c["reviewer"] in ("auto", c["agent"]))
    routing = (
        providers.resolve_effective_routing_policy(
            db,
            agent_spec=str(c["agent"] or "auto"),
            text=clean_prompt,
            flow="build",
            has_attachments=bool(cur_atts),
            task_mode=task_mode,
        )
        if _is_routing_agent(str(c["agent"] or ""))
        else {}
    )
    distinct_role_rev = bool(
        routing.get("mode") == "role"
        and routing.get("reviewer")
        and routing.get("reviewer") != "auto"
        and routing.get("reviewer") != routing.get("executor")
    )
    had_review = any(p in REVIEW_PHASES for p in cur_phases)
    want_review = bool(
        disp["tier"] in ("L2", "L3")
        or has_target
        or not same_engine
        or distinct_role_rev
        or had_review
    )
    build_tail = ["研发与实现", "独立验收"] if want_review else ["研发与实现"]

    if t_status == "running":
        # Never mutate the active running stage's semantics; append build stages immediately after it.
        pivot_stage = cur_stage + 1
        if any(p in ("研发", "研发与实现") for p in cur_phases[pivot_stage:]):
            return None
        new_phases = list(cur_phases[:pivot_stage]) + build_tail
    else:
        # Non-running task will next execute `cur_stage` with the injected instruction.
        pivot_stage = cur_stage
        new_phases = list(cur_phases[:pivot_stage]) + build_tail

    next_criteria = str(c["criteria"] or "").strip()
    if next_criteria in _DEFAULT_NON_BUILD_CRITERIA:
        next_criteria = "附真实构建验证与改动说明"

    stamp = now()
    db.execute(
        "UPDATE candidates SET flow='build', criteria=?, version=version+1 WHERE id=?",
        (next_criteria, tid),
    )
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("auto_flow_inferred:" + tid, "1"))
    db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        ("task_phases:" + tid, json.dumps(new_phases, ensure_ascii=False)),
    )

    new_tier = "L3" if len(new_phases) >= 3 else ("L2" if len(new_phases) == 2 else "L1")
    tier_meta = smart_routing.DISPATCH_TIERS.get(new_tier, smart_routing.DISPATCH_TIERS["L2"])
    cur_disp = smart_routing.get_task_dispatch(db, tid) or {}
    cur_disp.update({
        "tier": new_tier,
        "label": tier_meta["label"],
        "short_label": tier_meta["short_label"],
        "domain": "code",
        "domain_label": smart_routing.DOMAIN_LABELS.get("code", "代码与研发"),
        "phases": list(new_phases),
        "shadow_steps": True,
        "cross_review": any(p in REVIEW_PHASES for p in new_phases),
        "agent": str(c["agent"] or "auto"),
        "reason": "插话转研发 · 已动态升级为研发实现流程" if source == "interject" else "追加实现指令 · 已动态升级为研发实现流程",
        "updated_at": stamp,
    })
    smart_routing.save_task_dispatch(db, tid, cur_disp)

    cur_todo = task_todolist.get_todolist(db, tid)
    if cur_todo and isinstance(cur_todo.get("items"), list):
        kept_items = [
            dict(it)
            for it in cur_todo["items"]
            if isinstance(it, dict) and int(it.get("stage") or 0) < pivot_stage
        ]
        for offset, pname in enumerate(build_tail):
            st_idx = pivot_stage + offset
            is_rev = pname in REVIEW_PHASES
            review_label = pname if pname.startswith("独立") else f"独立{pname}"
            kept_items.append({
                "id": f"t_esc_{st_idx}",
                "title": f"{review_label}并核对关键依据" if is_rev else f"实施改动并完成「{pname}」",
                "status": "in_progress" if (t_status != "running" and offset == 0) else "pending",
                "stage": st_idx,
                "agent": "",
                "note": "",
            })
        cur_todo["items"] = kept_items[:task_todolist.MAX_ITEMS]
        cur_todo["summary"] = f"已动态升档为研发流程（{' → '.join(new_phases)}）"
        task_todolist.save_todolist(db, tid, cur_todo, bump_version=True)
    elif old_flow == "quick" and not is_direct_model and str(c["agent"] or "") != "local":
        rnd_cnt = db.execute("SELECT COUNT(*) AS c FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()
        cur_rnd = max(1, int((rnd_cnt["c"] if rnd_cnt else 1) or 1))
        task_todolist.seed_heuristic_todolist(
            db,
            tid,
            title=str(c["title"] or "").strip() or derive_task_title(clean_prompt, limit=36) or "未命名任务",
            body=clean_prompt,
            flow="build",
            agent=str(c["agent"] or "auto"),
            round_no=cur_rnd,
            line=str(c["line"] or ""),
            has_attachments=bool(cur_atts),
            task_mode=task_mode,
            is_direct_model=is_direct_model,
        )

    event(
        db,
        tid,
        "config",
        f"{'节点插话' if source == 'interject' else '运行中追加指令'}触发流程升档：{old_flow} → build（阶段：{' → '.join(new_phases)}）",
    )
    return {
        "upgraded": True,
        "old_flow": old_flow,
        "new_flow": "build",
        "old_phases": cur_phases,
        "phases": new_phases,
        "tier": new_tier,
    }


_SUPPLEMENT_WRAPPER_PREFIXES = (
    "运行中追加指令：\n",
    "研发中段追加要求（请顺手合并改完后再统一进入验收）：\n",
)


def _clean_supplement_directive(raw_text: str) -> str:
    txt = str(raw_text or "").strip()
    for pref in _SUPPLEMENT_WRAPPER_PREFIXES:
        if txt.startswith(pref):
            txt = txt[len(pref):].strip()
            break
    return _strip_node_prompt_prefix(txt)


def _promote_supplement_and_escalate(db, tid: str, prompt: str, *, source: str = "interject") -> dict | None:
    """Promote substantive supplement over a trivial ack/ping round body and escalate `quick` when needed."""
    clean_sup = _clean_supplement_directive(prompt)
    if not clean_sup:
        return None
    c = db.execute("SELECT * FROM candidates WHERE id=?", (tid,)).fetchone()
    t = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not c or not t or str(t["status"] or "").strip().lower() == "done":
        return None
    if t["status"] == "blocked" and requires_manual_acp_recovery(t["reason"]):
        return None

    # 1. If current round body was just a short ack/ping (e.g. "ok" / "好的" / "收到") and supplement is
    #    a real instruction (e.g. "发到线上吧"), merge into candidates.body so routing/prompting treat
    #    the combined intent as primary (UI turns still read turn_user + material events separately).
    cur_body = str(c["body"] or "").strip()
    if not is_minor_followup_prompt(clean_sup) and is_minor_followup_prompt(cur_body):
        merged_body = f"{cur_body}\n{clean_sup}".strip() if cur_body else clean_sup
        next_title = str(c["title"] or "").strip() or "未命名任务"
        sup_headline = derive_task_title(clean_sup, limit=36)
        if sup_headline and not is_manual_title(db, "task", tid) and is_trivial_title(next_title):
            next_title = sup_headline
        db.execute(
            "UPDATE candidates SET title=?, body=?, version=version+1 WHERE id=?",
            (next_title, merged_body[:40000], tid),
        )
        c = db.execute("SELECT * FROM candidates WHERE id=?", (tid,)).fetchone()

    # 2. First attempt full `build` escalation (handles code/fix/deploy/release supplements).
    esc = maybe_escalate_task_to_build(db, tid, clean_sup, source=source)
    if esc:
        return esc

    # 3. If task was only `quick` because initial turn was "ok" / short ping, upgrade `quick -> brief|research`
    #    when a non-quick substantive supplement arrives before stage completion.
    old_flow = str(c["flow"] or "").strip().lower()
    t_status = str(t["status"] or "").strip().lower()
    if (
        old_flow != "quick"
        or str(c["agent"] or "").strip().lower() == "local"
        or t_status == "running"
        or int(t["stage"] or 0) != 0
        or db.execute("SELECT 1 FROM task_plans WHERE task=?", (tid,)).fetchone()
    ):
        return None

    from . import line_context, providers, smart_routing, task_todolist, uploads

    saved_params = task_params_map(db).get(tid, {}) if str(c["agent"] or "").startswith("model:") else {}
    is_direct_model = bool(
        str(c["agent"] or "").startswith("model:")
        and providers.is_direct_model_agent(db, str(c["agent"] or ""), saved_params)
    )
    if is_direct_model:
        return None

    lctx = line_context.get_line_context(db, str(c["line"] or ""))
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
    task_mode = mode_row[0] if mode_row else "full"
    all_atts = uploads.resolved_attachments(db, tid)
    cur_atts, _ = _current_round_attachments_and_materials(db, tid, all_atts, include_materials=False)
    inferred = infer_flow(
        "",
        clean_sup,
        agent=str(c["agent"] or "auto"),
        line_ctx=lctx,
        has_attachments=bool(cur_atts),
        exec_mode=task_mode,
        target=str(c["target"] or ""),
    )
    if inferred in ("quick", "archive"):
        return None

    next_criteria = str(c["criteria"] or "").strip() or "完整回应交办内容，注明依据和待验证事项"
    db.execute(
        "UPDATE candidates SET flow=?, criteria=?, version=version+1 WHERE id=?",
        (inferred, next_criteria, tid),
    )
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("auto_flow_inferred:" + tid, "1"))
    _sync_task_phases_for_confirm(db, tid, inferred, str(c["agent"] or "auto"), dispatch_text=clean_sup)
    new_phases = task_phases(db, tid, inferred)
    rnd_cnt = db.execute("SELECT COUNT(*) AS c FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()
    cur_rnd = max(1, int((rnd_cnt["c"] if rnd_cnt else 1) or 1))
    task_todolist.seed_heuristic_todolist(
        db,
        tid,
        title=str(c["title"] or "").strip() or derive_task_title(clean_sup, limit=36) or "未命名任务",
        body=str(c["body"] or clean_sup),
        flow=inferred,
        agent=str(c["agent"] or "auto"),
        round_no=cur_rnd,
        line=str(c["line"] or ""),
        has_attachments=bool(cur_atts),
        task_mode=task_mode,
        is_direct_model=False,
    )
    disp = smart_routing.get_task_dispatch(db, tid)
    event(
        db,
        tid,
        "config",
        f"{'补充说明' if source == 'interject' else '运行中追加指令'}触发流程升档：quick → {inferred}（阶段：{' → '.join(new_phases)}）",
    )
    return {
        "upgraded": True,
        "old_flow": "quick",
        "new_flow": inferred,
        "old_phases": ["直接回复"],
        "phases": new_phases,
        "tier": str((disp or {}).get("tier") or "L1"),
    }


CONTROLLED_READ_ONLY_UNAVAILABLE = (
    "受控只读未启用：当前 CLI/Gateway 尚无经过验证的限定工具和路径权限桥。"
    "离线沙盒没有主动本机及实时外部工具，不能核实生产数据；请选择已有离线资料或等待受控能力接入，未扩大权限。"
)


def validate_task_exec_mode(raw) -> str:
    mode = str(raw or "full").strip().lower()
    if mode == "read_only":
        raise Problem(CONTROLLED_READ_ONLY_UNAVAILABLE, 409)
    if mode not in ("full", "sandbox", "computer_use"):
        raise Problem("无效的执行审批模式，未扩大权限", 400)
    return mode


def create_candidate(db, data, source="手动", external=None):
    validate_task_exec_mode(data.get("exec_mode"))
    line = field(data,"line",64)
    one(db,"SELECT id FROM lines WHERE id=?", (line,))
    goal = data.get("goal") or None
    if goal:
        one(db,"SELECT id FROM goals WHERE id=? AND line=?", (goal,line))
    from . import providers
    agent = providers.normalize_agent_spec(data.get("agent", "auto"))
    raw_reviewer = str(data.get("reviewer") or "").strip()
    explicit_reviewer = bool(raw_reviewer and providers.normalize_agent_spec(raw_reviewer) != "auto")
    reviewer = providers.normalize_agent_spec(raw_reviewer or (agent if agent.startswith("route:") else "auto"))
    if not is_valid_agent_spec(agent) or not is_valid_agent_spec(reviewer):
        raise Problem("未知流程或执行者")
    title = field(data,"title",180)
    body = field(data,"body",40000,default=title)
    raw_flow = str(data.get("flow") or "").strip().lower()
    is_auto_flow = raw_flow in ("", "auto", "ask") or bool(data.get("_auto_flow_inferred"))
    if raw_flow == "ask":
        flow = "brief"
    elif raw_flow in ("", "auto"):
        from . import line_context
        lctx = line_context.get_line_context(db, line)
        flow = infer_flow(
            title,
            body,
            agent=agent,
            line_ctx=lctx,
            has_attachments=bool(data.get("attachments")),
            exec_mode=str(data.get("exec_mode") or "full"),
            target=str(data.get("target") or ""),
        )
    else:
        flow = raw_flow
    if is_auto_flow and agent.startswith("model:") and not data.get("plan_mode") and not data.get("target"):
        if providers.is_direct_model_agent(db, agent, data.get("model_params") if isinstance(data.get("model_params"), dict) else None):
            flow = "quick"
    if flow not in FLOWS:
        raise Problem("未知流程或执行者")
    default_criteria = (
        "逐字保留原文并校验内容摘要"
        if flow == "archive"
        else ("" if flow in ("quick", "direct") else ("附真实构建验证与改动说明" if flow == "build" else "完整回应交办内容，注明依据和待验证事项"))
    )
    raw_criteria = data.get("criteria")
    if flow == "archive":
        criteria = "逐字保留原文并校验内容摘要"
    elif flow in ("quick", "direct") and not (isinstance(raw_criteria, str) and raw_criteria.strip()):
        criteria = ""
    else:
        criteria = field(data, "criteria", 3000) if isinstance(raw_criteria, str) and raw_criteria.strip() else default_criteria
    target = data.get("target") or None
    if target:
        one(db,"SELECT id FROM targets WHERE id=? AND line=?", (target,line))
    cid = uid()
    db.execute("""INSERT INTO candidates(id,line,goal,title,body,criteria,flow,agent,reviewer,target,source,external,created)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",(cid,line,goal,title,body,criteria,flow,agent,reviewer,target,source,external,now()))
    if flow != "archive":
        from . import composer_models
        if data.get("inherit_project_exec") is True:
            db.execute("INSERT INTO meta VALUES(?, '1')", ("candidate:inherit_exec:" + cid,))
        inherit_review = (not explicit_reviewer) and (data.get("inherit_project_exec") is not False)
        composer_models.inherit(db, cid, line, execution=agent == "auto",
                                review=inherit_review)
    if raw_flow in ("", "auto", "ask") or bool(data.get("_auto_flow_inferred")):
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("auto_flow_inferred:" + cid, "1"))
    if raw_flow == "ask":
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("auto_ask_intent:" + cid, "1"))
    raw_owner_bot = str(data.get("owner_bot_id") or "").strip()
    if raw_owner_bot or goal:
        from . import bot_group as _bg_owner
        if raw_owner_bot:
            _bg_owner.stamp_task_owner_bot(db, cid, raw_owner_bot)
        elif goal:
            g_owner_row = db.execute(
                "SELECT value FROM meta WHERE key=?",
                (_bg_owner.BOT_GOAL_OWNER_META_PREFIX + str(goal),),
            ).fetchone()
            if g_owner_row and g_owner_row["value"]:
                _bg_owner.stamp_task_owner_bot(db, cid, str(g_owner_row["value"]))
    from . import collab, knowledge
    knowledge.record_mentions_from_text(db, f"{title} {body}", line=line, task_id=cid, share_to_line=False)
    ref_items = collab.extract_task_ref_items(
        "" if source == "Agent 起草" else body,
        data.get("referenced_task_ids"),
        exclude_task_id=cid,
    )
    if ref_items:
        collab.bind_task_references(db, cid, line, ref_items)
    return cid


def archive_map(db):
    """Return {(kind, id): archived_ts} from SQLite meta keys."""
    arch = {}
    for row in meta_prefix_rows(db, "archive:"):
        parts = row["key"].split(":", 2)
        if len(parts) == 3 and str(row["value"]).isdigit():
            arch[(parts[1], parts[2])] = int(row["value"])
    return arch


def set_archived(db, kind, item_id, archived=True, *, force: bool = False):
    """Archive/hide or restore a finished/inactive task, candidate, or thread."""
    clean_kind = str(kind or "").strip()
    clean_id = str(item_id or "").strip()
    if clean_kind not in ("task", "candidate", "thread") or not clean_id or len(clean_id) > 120:
        raise Problem("无效的归档对象")
    if clean_kind == "task":
        row = one(db, "SELECT id,line,status FROM tasks WHERE id=?", (clean_id,))
        if archived and row["status"] in ("queued", "running", "publishing", "remote"):
            raise Problem("任务正在队列或执行中，请先暂停或等待完成后再归档", 409)
        if archived and not force:
            from . import daemons as _daemons
            active_dm = _daemons.running_for_tasks(db, [clean_id], mark_exited=True)
            if active_dm:
                raise Problem(
                    f"该任务仍有 {len(active_dm)} 个常驻进程运行中，归档不会停止它们。确认继续归档？",
                    409,
                    extra={
                        "code": "active_daemons",
                        "requires_confirmation": True,
                        "running_daemons": active_dm,
                    },
                )
    elif clean_kind == "candidate":
        row = one(db, "SELECT id,line,status FROM candidates WHERE id=?", (clean_id,))
        if archived and row["status"] != "pending":
            raise Problem("仅待确认候选可归档", 409)
    else:
        one(db, "SELECT id,line FROM agent_threads WHERE id=?", (clean_id,))
    key = f"archive:{clean_kind}:{clean_id}"
    if archived:
        if clean_kind == "task":
            try:
                from . import browser_auth, tab_bridge
                tab_bridge.revoke_task_grants(db, clean_id)
                browser_auth.revoke_task_grant(db, clean_id)
            except Exception:
                pass
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (key, str(now())))
        stored = int(one(db, "SELECT value FROM meta WHERE key=?", (key,))["value"])
    else:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
        stored = 0
    return {"kind": clean_kind, "id": clean_id, "archived": bool(archived), "archived_at": stored}


def pin_map(db):
    """Return {(kind, id): pinned_ts} from SQLite meta keys."""
    pins = {}
    for row in meta_prefix_rows(db, "pin:"):
        parts = row["key"].split(":", 2)
        if len(parts) == 3 and str(row["value"]).isdigit():
            pins[(parts[1], parts[2])] = int(row["value"])
    return pins


def set_pinned(db, kind, item_id, pinned=True):
    """Pin or unpin a project line, task, candidate, chat thread, or bot matter."""
    clean_kind = str(kind or "").strip().lower()
    clean_id = str(item_id or "").strip()
    if clean_kind not in ("line", "task", "candidate", "thread", "matter") or not clean_id or len(clean_id) > 120:
        raise Problem("无效的置顶对象", 400)
    matter_fp = ""
    if clean_kind == "line":
        one(db, "SELECT id FROM lines WHERE id=?", (clean_id,))
    elif clean_kind == "task":
        one(db, "SELECT id FROM tasks WHERE id=?", (clean_id,))
    elif clean_kind == "candidate":
        one(db, "SELECT id FROM candidates WHERE id=?", (clean_id,))
    elif clean_kind == "matter":
        has_bm = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone()
        if not has_bm:
            raise Problem("未找到对应事项", 404)
        m_row = one(db, "SELECT id, source_fingerprint FROM bot_matters WHERE id=?", (clean_id,))
        matter_fp = str(m_row["source_fingerprint"] or "").strip()
    else:
        one(db, "SELECT id FROM agent_threads WHERE id=?", (clean_id,))
    key = f"pin:{clean_kind}:{clean_id}"
    if pinned:
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (key, str(now())))
        stored = int(one(db, "SELECT value FROM meta WHERE key=?", (key,))["value"])
    else:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
        stored = 0

    # Keep bot_matters <-> tasks/candidates pin state bidirectionally synchronized
    if clean_kind == "matter" and matter_fp.startswith(("task:", "cand:")):
        src_id = matter_fp[5:].strip()
        if src_id:
            if pinned:
                if matter_fp.startswith("task:") and db.execute("SELECT 1 FROM tasks WHERE id=?", (src_id,)).fetchone():
                    db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"pin:task:{src_id}", str(stored)))
                elif matter_fp.startswith("cand:") and db.execute("SELECT 1 FROM candidates WHERE id=?", (src_id,)).fetchone():
                    db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"pin:candidate:{src_id}", str(stored)))
            else:
                db.execute("DELETE FROM meta WHERE key IN (?,?)", (f"pin:task:{src_id}", f"pin:candidate:{src_id}"))
    elif clean_kind in ("task", "candidate"):
        if not pinned:
            db.execute("DELETE FROM meta WHERE key IN (?,?)", (f"pin:task:{clean_id}", f"pin:candidate:{clean_id}"))
        has_bm = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone()
        if has_bm:
            linked_matters = rows(
                db,
                "SELECT id FROM bot_matters WHERE source_fingerprint IN (?,?)",
                (f"task:{clean_id}", f"cand:{clean_id}"),
            )
            for mr in linked_matters:
                mid = str(mr["id"] or "").strip()
                if not mid:
                    continue
                if pinned:
                    db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"pin:matter:{mid}", str(stored)))
                else:
                    db.execute("DELETE FROM meta WHERE key=?", (f"pin:matter:{mid}",))

    return {"ok": True, "kind": clean_kind, "id": clean_id, "pinned": bool(pinned), "pinned_at": stored}


def rename_item(db, kind: str, item_id: str, new_title: str) -> dict:
    """Rename a project line, agent chat thread, task, or pending candidate."""
    clean_kind = str(kind or "").strip().lower()
    clean_id = str(item_id or "").strip()
    title = str(new_title or "").strip()
    if clean_kind not in ("line", "thread", "task", "candidate") or not clean_id:
        raise Problem("请指定要重命名的条目", 400)

    if clean_kind == "line":
        if not title or len(title) > 60:
            raise Problem("请检查项目名称（1–60 字）")
        row = one(db, "SELECT id, name FROM lines WHERE id=?", (clean_id,))
        if title != row["name"]:
            dup = db.execute("SELECT id FROM lines WHERE name=? AND id!=?", (title, clean_id)).fetchone()
            if dup:
                raise Problem("已存在同名项目，请换一个名称", 409)
            db.execute("UPDATE lines SET name=? WHERE id=?", (title, clean_id))
        return {"ok": True, "kind": "line", "id": clean_id, "name": title, "title": title}

    if clean_kind == "thread":
        if not title or len(title) > 120:
            raise Problem("请检查会话名称（1–120 字）")
        row = one(db, "SELECT id, line, title FROM agent_threads WHERE id=?", (clean_id,))
        stamp = now()
        db.execute("UPDATE agent_threads SET title=?, updated=? WHERE id=?", (title, stamp, clean_id))
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_manual_title_key("thread", clean_id), str(stamp)))
        return {"ok": True, "kind": "thread", "id": clean_id, "title": title, "line": row["line"]}

    if not title or len(title) > 180:
        raise Problem("请检查名称（1–180 字）")
    row = one(db, "SELECT id, line, title FROM candidates WHERE id=?", (clean_id,))
    stamp = now()
    db.execute("UPDATE candidates SET title=? WHERE id=?", (title, clean_id))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_manual_title_key("task", clean_id), str(stamp)))
    has_task = db.execute("SELECT id FROM tasks WHERE id=?", (clean_id,)).fetchone()
    if has_task:
        db.execute("UPDATE tasks SET updated=? WHERE id=?", (stamp, clean_id))
    return {"ok": True, "kind": clean_kind, "id": clean_id, "title": title, "line": row["line"]}


def delete_item(db, kind: str, item_id: str) -> dict:
    """Permanently delete a task (any status), candidate, or chat thread with full FK cleanup."""
    clean_kind = str(kind or "").strip().lower()
    clean_id = str(item_id or "").strip()
    if clean_kind not in ("task", "candidate", "thread") or not clean_id:
        raise Problem("请指定要删除的条目", 400)

    if clean_kind == "thread":
        row = one(db, "SELECT id, line, title FROM agent_threads WHERE id=?", (clean_id,))
        db.execute("UPDATE schedules SET session_kind='', session_id='' WHERE session_kind='thread' AND session_id=?", (clean_id,))
        db.execute("DELETE FROM agent_messages WHERE thread=?", (clean_id,))
        db.execute(
            "DELETE FROM meta WHERE key IN (?, ?, ?, ?)",
            (f"archive:thread:{clean_id}", f"pin:thread:{clean_id}", f"thread_exec:{clean_id}", _manual_title_key("thread", clean_id)),
        )
        db.execute("DELETE FROM agent_threads WHERE id=?", (clean_id,))
        from . import work_tracks
        work_tracks.cleanup_deleted_entity(db, "thread", clean_id)
        return {
            "ok": True,
            "kind": "thread",
            "id": clean_id,
            "title": row["title"],
            "line": row["line"],
            "was_active": False,
            "stopped_task_ids": [],
            "cleanup_artifacts": [],
        }

    if clean_kind == "candidate":
        task_exists = db.execute("SELECT id FROM tasks WHERE id=?", (clean_id,)).fetchone()
        if not task_exists:
            row = one(db, "SELECT id, line, title FROM candidates WHERE id=?", (clean_id,))
            db.execute("DELETE FROM triage WHERE candidate=?", (clean_id,))
            db.execute("UPDATE weekly_packets SET candidate=NULL WHERE candidate=?", (clean_id,))
            db.execute(
                "DELETE FROM meta WHERE key IN (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (f"archive:candidate:{clean_id}", f"pin:candidate:{clean_id}", f"task_mode:{clean_id}", f"task_phases:{clean_id}", f"task_stage_specs:{clean_id}", f"task_params:{clean_id}", f"auto_flow_inferred:{clean_id}", f"task_line_routing:{clean_id}", f"bot:task_owner:{clean_id}", _manual_title_key("task", clean_id)),
            )
            db.execute("DELETE FROM candidates WHERE id=?", (clean_id,))
            from . import work_tracks
            work_tracks.cleanup_deleted_entity(db, "candidate", clean_id)
            return {
                "ok": True,
                "kind": "candidate",
                "id": clean_id,
                "title": row["title"],
                "line": row["line"],
                "was_active": False,
                "stopped_task_ids": [],
                "cleanup_artifacts": [],
            }
        clean_kind = "task"

    row = db.execute(
        "SELECT t.id, t.line, t.status, c.title FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?",
        (clean_id,),
    ).fetchone()
    if not row:
        raise Problem("任务不存在或已删除", 404)
    was_active = row["status"] in ("running", "queued", "publishing", "remote")

    db.execute("UPDATE schedules SET session_kind='', session_id='' WHERE session_kind='task' AND session_id=?", (clean_id,))
    db.execute("UPDATE schedules SET last_task_id='' WHERE last_task_id=?", (clean_id,))
    db.execute("UPDATE workflows SET origin=NULL WHERE origin=?", (clean_id,))
    db.execute("UPDATE tips SET origin=NULL WHERE origin=?", (clean_id,))
    db.execute("DELETE FROM knowledge_exports WHERE note IN (SELECT id FROM notes WHERE task=?)", (clean_id,))
    db.execute("DELETE FROM refs WHERE task=? OR note IN (SELECT id FROM notes WHERE task=?)", (clean_id, clean_id))
    db.execute("DELETE FROM notes WHERE task=?", (clean_id,))
    for tbl in (
        "steps", "events", "deliveries", "releases", "observations",
        "trials", "forecasts", "feedback", "callbacks", "task_context_cards", "task_artifacts", "task_plans",
    ):
        db.execute(f"DELETE FROM {tbl} WHERE task=?", (clean_id,))
    db.execute("DELETE FROM task_links WHERE src_task=? OR dst_task=?", (clean_id, clean_id))
    db.execute("DELETE FROM triage WHERE candidate=?", (clean_id,))
    db.execute("UPDATE weekly_packets SET candidate=NULL WHERE candidate=?", (clean_id,))
    _meta_del_keys = (
        f"task_mode:{clean_id}",
        f"turn_grant:{clean_id}",
        f"task_phases:{clean_id}",
        f"task_stage_specs:{clean_id}",
        f"task_params:{clean_id}",
        f"task_todolist:{clean_id}",
        f"task_dispatch:{clean_id}",
        f"task_trace:{clean_id}",
        f"task_question:{clean_id}",
        f"task_queue:{clean_id}",
        f"task_steer:{clean_id}",
        f"task_refs:{clean_id}",
        f"task_session:{clean_id}",
        f"followup_hint:{clean_id}",
        f"takeover:{clean_id}",
        f"task_browser_grant:{clean_id}",
        f"browser_auth_req:{clean_id}",
        f"ack:task:{clean_id}",
        f"ack:done:{clean_id}",
        f"verify:source:{clean_id}",
        f"auto_flow_inferred:{clean_id}",
        f"task_line_routing:{clean_id}",
        f"archive:task:{clean_id}",
        f"archive:candidate:{clean_id}",
        f"pin:task:{clean_id}",
        f"pin:candidate:{clean_id}",
        f"bot:task_owner:{clean_id}",
        _manual_title_key("task", clean_id),
    )
    db.execute(
        f"DELETE FROM meta WHERE key IN ({','.join('?' for _ in _meta_del_keys)})",
        _meta_del_keys,
    )
    delete_meta_prefix(db, f"stage_blocks:{clean_id}:")
    try:
        from . import task_sessions
        task_sessions.clear_task_sessions(db, clean_id)
    except Exception:
        pass
    db.execute("DELETE FROM tasks WHERE id=?", (clean_id,))
    db.execute("DELETE FROM candidates WHERE id=?", (clean_id,))
    from . import work_tracks
    work_tracks.cleanup_deleted_entity(db, "task", clean_id)
    return {
        "ok": True,
        "kind": "task",
        "id": clean_id,
        "title": row["title"],
        "line": row["line"],
        "was_active": was_active,
        "stopped_task_ids": [clean_id] if was_active else [],
        "cleanup_artifacts": [(row["line"], clean_id)],
    }


def ack_map(db):
    """Return {task_id: acked_ts} combining explicit sign-offs and user feedback."""
    acks = {}
    for row in meta_prefix_rows(db, "ack:task:"):
        tid = row["key"].removeprefix("ack:task:")
        if tid and str(row["value"]).isdigit():
            acks[tid] = max(acks.get(tid, 0), int(row["value"]))
    for row in rows(db, "SELECT task,updated FROM feedback"):
        tid = row["task"]
        ts = int(row["updated"] or 0)
        acks[tid] = max(acks.get(tid, 0), ts if ts > 0 else 1)
    return acks


def ack_tasks(db, task_ids, acked=True):
    """Explicitly mark delivered task(s) as reviewed/acknowledged (or undo) to free office desk."""
    if not isinstance(task_ids, list) or not 1 <= len(task_ids) <= 50:
        raise Problem("请选择 1–50 项")
    cleaned = []
    seen = set()
    for raw in task_ids:
        tid = str(raw or "").strip()
        if not tid or len(tid) > 120:
            raise Problem("无效的任务标识")
        if tid not in seen:
            seen.add(tid)
            cleaned.append(tid)
    out = []
    stamp = now()
    for tid in cleaned:
        row = one(db, "SELECT id,status FROM tasks WHERE id=?", (tid,))
        if acked and row["status"] != "done":
            raise Problem("仅已交付任务可标记验收", 409)
        key = "ack:task:" + tid
        if acked:
            db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (key, str(stamp)))
            stored = int(one(db, "SELECT value FROM meta WHERE key=?", (key,))["value"])
        else:
            db.execute("DELETE FROM meta WHERE key=?", (key,))
            stored = 0
        out.append({"id": tid, "acked_at": stored})
    return {"acked": bool(acked), "items": out}


def confirm(db, ids):
    if not isinstance(ids,list) or not 1 <= len(ids) <= 50:
        raise Problem("请选择 1–50 项")
    line = None
    for item in ids:
        c = one(db,"SELECT * FROM candidates WHERE id=?", (item["id"],))
        if line and line != c["line"]:
            raise Problem("请在同一组织线内批量确认")
        line = c["line"]
        if c["version"] != item.get("version") or c["status"] not in ("pending","confirmed"):
            raise Problem("候选已变化，请刷新后查看",409)
        if c["status"] == "confirmed":
            continue
        mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + c["id"],)).fetchone()
        mode = validate_task_exec_mode(mode_row[0] if mode_row else "full")
        if mode == "computer_use":
            from .agents import validate_computer_use_assignment
            validate_computer_use_assignment(c["agent"], c["flow"])
        db.execute("UPDATE candidates SET status='confirmed' WHERE id=?", (c["id"],))
        db.execute("DELETE FROM meta WHERE key IN (?,?)", ("archive:candidate:" + c["id"], "archive:task:" + c["id"]))
        cand_pin = db.execute("SELECT value FROM meta WHERE key=?", ("pin:candidate:" + c["id"],)).fetchone()
        if cand_pin:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("pin:task:" + c["id"], cand_pin["value"]))
            db.execute("DELETE FROM meta WHERE key=?", ("pin:candidate:" + c["id"],))
        db.execute("INSERT INTO tasks(id,line,status,created,updated) VALUES(?,?,'queued',?,?)",
                   (c["id"],line,now(),now()))
        from . import work_tracks, intent_feedback
        work_tracks.on_candidate_confirmed(db, c["id"])
        intent_feedback.on_candidate_confirmed(db, c["id"])
        _sync_task_phases_for_confirm(db, c["id"], c["flow"], c["agent"])
        if c["flow"] not in ("archive", "quick", "direct") and c["agent"] != "local" and not db.execute("SELECT 1 FROM task_plans WHERE task=?", (c["id"],)).fetchone():
            from . import providers as _prov_cf, smart_routing as _sr_cf, task_todolist, uploads
            disp_cf = _sr_cf.get_task_dispatch(db, c["id"])
            if not (isinstance(disp_cf, dict) and disp_cf.get("shadow_steps") is False):
                has_atts = bool(uploads.attachments_map(db).get(c["id"]))
                saved_p = task_params_map(db).get(c["id"], {}) if str(c["agent"] or "").startswith("model:") else {}
                is_dir_m = bool(str(c["agent"] or "").startswith("model:") and _prov_cf.is_direct_model_agent(db, c["agent"], saved_p))
                task_todolist.seed_heuristic_todolist(
                    db,
                    c["id"],
                    title=c["title"],
                    body=c["body"],
                    flow=c["flow"],
                    agent=c["agent"],
                    round_no=1,
                    line=line,
                    has_attachments=has_atts,
                    task_mode=mode,
                    is_direct_model=is_dir_m,
                )
        prediction = item.get("prediction")
        if prediction in ("一次通过","需要返工"):
            db.execute("INSERT INTO forecasts VALUES(?,?,?)",(c["id"],prediction,str(item.get("signal",""))[:400]))
        event(db,c["id"],"confirmed","用户已确认任务范围、验收条件和工作台交付目标")
        if not _is_routing_agent(c["agent"]) and c["agent"] != "local" and c["flow"] != "archive":
            from . import smart_routing
            smart_routing.record_manual_override(
                db, line, f"{c['title']} {c['body']}", c["flow"], c["agent"],
                task_mode=mode,
            )
        if c["flow"] != "quick":
            from . import collab
            collab.upsert_context_card(db, c["id"])
        from . import collab as _collab_ref
        stored_refs = _collab_ref.load_stored_task_references(db, c["id"])
        if stored_refs:
            _collab_ref.bind_task_references(db, c["id"], line, stored_refs)


def ingest(db, src, data):
    key = field(data,"message_id",300)
    known = db.execute("SELECT result FROM incoming WHERE source=? AND key=?", (src["id"],key)).fetchone()
    if known:
        return json.loads(known[0])
    body = field(data,"body",40000)
    task = data.get("task")
    if task:
        t = one(db,"SELECT * FROM tasks WHERE id=? AND line=?", (task,src["line"]))
        event(db,task,"material",body)
        if t["status"] == "waiting" and t["reason"] == "source:"+src["id"]:
            db.execute("DELETE FROM meta WHERE key=?", ("archive:task:" + task,))
            db.execute("UPDATE tasks SET status='queued',reason='',wake=0,updated=? WHERE id=?", (now(),task))
            _auto_sync_track(db, "task", task)
        result = {"task":task}
    else:
        cid = create_candidate(db,{"line":src["line"],"title":data.get("title") or body[:90],"body":body},
                               src["id"],key)
        from .triage import schedule
        schedule(db,cid)
        result = {"candidate":cid}
    db.execute("INSERT INTO incoming VALUES(?,?,?)",(src["id"],key,pack(result)))
    db.execute("UPDATE sources SET health=? WHERE id=?",("已接收 · "+time.strftime("%m-%d %H:%M"),src["id"]))
    return result


def task_action(db, tid, action, data):
    t = one(db,"SELECT * FROM tasks WHERE id=?", (tid,))
    if data.get("revision") != t["revision"]:
        raise Problem("任务已在其他终端更新，请刷新后重试",409)
    if action == "config":
        if t["status"] == "blocked" and requires_manual_acp_recovery(t["reason"]):
            raise Problem("ACP 受阻任务请使用「恢复当前节点」或「改用其他引擎恢复本节点」，不修改整项任务配置", 409)
        if t["status"] == "publishing":
            raise Problem("外部交付已开始，请等待核实结果", 409)
        c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
        raw_agent = data.get("agent")
        from . import providers
        next_agent = providers.normalize_agent_spec(c["agent"] if raw_agent is None or str(raw_agent).strip() == "" else str(raw_agent))
        if not is_valid_agent_spec(next_agent):
            raise Problem("未知执行者")
        mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
        task_mode = mode_row[0] if mode_row else "full"
        if task_mode == "computer_use" and not _is_routing_agent(next_agent):
            from .agents import validate_computer_use_assignment
            validate_computer_use_assignment(next_agent, c["flow"])
        db.execute("DELETE FROM meta WHERE key=?", ("candidate:inherit_exec:" + tid,))
        db.execute("DELETE FROM composer_task_models WHERE candidate=?", (tid,))
        if data.get("remember_selection") is False:
            db.execute("INSERT OR IGNORE INTO meta VALUES(?,?)", ("candidate:skip_last_exec:" + tid, "1"))
        # Explicit recovery controls change only the failed node. A generic
        # configuration update must not erase an existing plan or reviewer.
        existing_plan = bool(db.execute("SELECT 1 FROM task_plans WHERE task=?", (tid,)).fetchone())
        existing_phases = task_phases(db, tid, c["flow"])
        preserve_stage_plan = t["status"] == "blocked" or int(t["stage"] or 0) > 0 or existing_plan or (
            len(existing_phases) > 1 and data.get("preserve_phases") is True
        )
        next_reviewer = c["reviewer"] or "auto"
        db.execute("UPDATE candidates SET agent=?,reviewer=?,version=version+1 WHERE id=?", (next_agent, next_reviewer, tid))
        saved_params = {}
        if _is_routing_agent(next_agent):
            save_task_params(db, tid, {}, strict=True)
        elif "model_params" in data:
            saved_params = save_task_params(db, tid, data.get("model_params"), strict=True)
        else:
            saved_params = task_params_map(db).get(tid, {})
        is_dir_next = bool(providers.is_direct_model_agent(db, next_agent, saved_params))
        if not preserve_stage_plan and (is_dir_next or next_agent == "local" or c["flow"] in ("archive", "quick")):
            from . import task_todolist
            task_todolist.delete_todolist(db, tid)
        rebuild_stages = (not preserve_stage_plan and t["status"] != "done" and int(t["stage"] or 0) == 0
                          and data.get("preserve_phases") is not True)
        if rebuild_stages and is_dir_next and c["flow"] != "archive":
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + tid, json.dumps(["直接回复"], ensure_ascii=False)))
        elif rebuild_stages:
            _sync_task_phases_for_confirm(db, tid, c["flow"], next_agent)
        stamp = now()
        db.execute("UPDATE tasks SET revision=revision+1,updated=? WHERE id=?", (stamp, tid))
        param_parts = [v for v in (saved_params.get("model"), saved_params.get("effort"), saved_params.get("speed"), saved_params.get("context_window")) if v]
        detail_txt = next_agent + (f"（{' · '.join(param_parts)}）" if param_parts else "")
        event(db, tid, "config", f"已切换调度配置为 {detail_txt}")
        return
    if t["status"] == "done":
        raise Problem("任务已交付",409)
    if action == "priority":
        p = int(data["priority"])
        if p not in (0,1,2):
            raise Problem("无效优先级")
        db.execute("UPDATE tasks SET priority=? WHERE id=?",(p,tid))
    elif action == "reference":
        note = field(data,"note",64)
        one(db,"SELECT id FROM notes WHERE id=?", (note,))
        db.execute("INSERT OR IGNORE INTO refs VALUES(?,?)", (tid,note))
        db.execute("UPDATE tasks SET updated=? WHERE id=?",(now(),tid))
        event(db,tid,"reference","已授权本任务引用笔记 "+note)
    elif action == "material":
        from . import rework
        if t["status"] == "waiting" and rework.has_intent(db, tid):
            from . import task_queue, uploads, collab
            atts = data.get("attachment_ids") or []
            if atts:
                uploads.resolve_chat_attachments(db, t["line"], atts)
            text = str(data.get("body") or "").strip()
            refs = collab.extract_task_ref_items(text, data.get("referenced_task_ids"), exclude_task_id=tid)
            if refs:
                collab.bind_task_references(db, tid, t["line"], refs)
            task_queue.enqueue_message(db, tid, text, attachment_ids=atts, source="interject")
            _auto_sync_track(db, "task", tid)
            return {"appended":True,"revision":one(db,"SELECT revision FROM tasks WHERE id=?",(tid,))["revision"],"stage":t["stage"]}
        req_interrupt = bool(data.get("interrupt", True))
        if t["status"] == "publishing" and req_interrupt:
            raise Problem("外部交付正在进行中，无法立即插队，请使用 /queue 排入下一轮或等待发布完成", 409)
        if t["status"] in ("running", "remote", "queued") and (t["status"] == "queued" or req_interrupt):
            from . import turn_grant
            if db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + str(tid),)).fetchone():
                raise Problem("该免确认任务正受单轮授权保护，暂不支持中途插队或排队；请等待本轮完成后再发起新对话", 409)
        emit_graph_event = bool(data.get("emit_graph_event", True))
        steer_source = str(data.get("source") or "interject").strip()[:32] or "interject"
        att_ids = data.get("attachment_ids")
        added_atts = []
        if att_ids:
            from . import uploads
            added_atts = uploads.append_attachments(db, tid, t["line"], att_ids)
        raw_body = str(data.get("body") or "").strip()
        if not raw_body and added_atts:
            raw_body = "结合附带图片补充处理"
        clean_body = field({"body": raw_body}, "body", 40000)
        from . import collab as _collab_mat
        mat_ref_items = _collab_mat.extract_task_ref_items(
            clean_body,
            data.get("referenced_task_ids"),
            exclude_task_id=tid,
        )
        if mat_ref_items:
            _collab_mat.bind_task_references(db, tid, t["line"], mat_ref_items)
        stamp = now()
        ev_id = event(db, tid, action, clean_body)
        if added_atts and ev_id:
            from . import uploads
            uploads.bind_message_attachments(db, "event_attachments", ev_id, added_atts)
        if not added_atts:
            from . import task_queue
            if task_queue._is_accept_current_result_answer(clean_body):
                c_row = one(db, "SELECT flow FROM candidates WHERE id=?", (tid,))
                phases = task_phases(db, tid, c_row["flow"])
                specs = task_stage_specs(db, tid)
                cur_stage = int(t["stage"] or 0)
                cur_is_review = (
                    (specs[cur_stage].get("role") == "review")
                    if (0 <= cur_stage < len(specs))
                    else (0 <= cur_stage < len(phases) and phases[cur_stage] in REVIEW_PHASES)
                )
                has_draft_step = bool(
                    db.execute(
                        "SELECT 1 FROM steps WHERE task=? AND trim(coalesce(output,''))!='' LIMIT 1",
                        (tid,),
                    ).fetchone()
                )
                can_direct_finalize = has_draft_step and (
                    t["status"] in ("blocked", "paused", "waiting")
                    or (t["status"] in ("running", "remote") and cur_is_review and cur_stage > 0)
                )
                if can_direct_finalize:
                    was_running = t["status"] in ("running", "remote")
                    if was_running:
                        try:
                            from . import perf_trace
                            perf_trace.mark_running_interrupted(db, tid, status="interrupted", reason="用户确认保留当前结果，直接收口交付")
                        except Exception:
                            pass
                    finalized = finalize_preserved_draft(db, tid, accept_note=clean_body)
                    res_fin = {"finalized": True, "status": finalized["status"], "revision": finalized["revision"]}
                    if was_running:
                        res_fin["cancel_ids"] = [tid]
                        if t["lease"]:
                            res_fin["cancel_leases"] = {tid: str(t["lease"])}
                    return res_fin
        should_interrupt = t["status"] in ("running", "remote") and req_interrupt
        if should_interrupt:
            old_lease = str(t["lease"] or "")
            c_row_int = one(db, "SELECT flow FROM candidates WHERE id=?", (tid,))
            phases_int = task_phases(db, tid, c_row_int["flow"])
            specs_int = task_stage_specs(db, tid)

            def _is_rev_idx(idx: int) -> bool:
                if 0 <= idx < len(specs_int) and specs_int[idx].get("role"):
                    return specs_int[idx].get("role") == "review"
                return 0 <= idx < len(phases_int) and phases_int[idx] in REVIEW_PHASES

            cur_stage_int = max(0, int(t["stage"] or 0))
            target_stage = cur_stage_int
            if cur_stage_int > 0 and _is_rev_idx(cur_stage_int):
                while target_stage > 0 and _is_rev_idx(target_stage):
                    target_stage -= 1
            if target_stage == 0:
                db.execute("DELETE FROM steps WHERE task=?", (tid,))
            else:
                db.execute("DELETE FROM steps WHERE task=? AND stage>=?", (tid, target_stage))
            new_rev = int(t["revision"] or 0) + 1
            db.execute(
                """UPDATE tasks SET status='queued',stage=?,lease='',expires=0,tries=0,reason='',wake=0,
                   revision=?,updated=? WHERE id=?""",
                (target_stage, new_rev, stamp, tid),
            )
            _promote_supplement_and_escalate(db, tid, clean_body, source="interject")
            from . import task_queue as _tq_steer
            fb = _tq_steer.set_steer_feedback(
                db, tid, state="restarting", text=clean_body, source=steer_source, stage=target_stage, revision=new_rev
            )
            try:
                from . import bot_hub
                bot_hub.sync_matter_on_task_steer(db, tid, clean_body, interrupted=True, emit_graph_event=emit_graph_event)
            except Exception:
                pass
            try:
                from . import perf_trace
                perf_trace.mark_running_interrupted(db, tid, status="interrupted", reason="运行中补充指令重跑")
            except Exception:
                pass
            _auto_sync_track(db, "task", tid)
            return {
                "interrupted": True,
                "cancel_ids": [tid],
                "cancel_leases": ({tid: old_lease} if old_lease else {}),
                "revision": new_rev,
                "stage": target_stage,
                "steer_feedback": fb,
            }
        _promote_supplement_and_escalate(db, tid, clean_body, source="interject")
        db.execute("UPDATE tasks SET updated=? WHERE id=?", (stamp, tid))
        if t["status"] == "queued":
            from . import task_queue as _tq_app
            fb = _tq_app.set_steer_feedback(
                db, tid, state="appended", text=clean_body, source=steer_source, stage=int(t["stage"] or 0), revision=int(t["revision"] or 0)
            )
            try:
                from . import bot_hub
                bot_hub.sync_matter_on_task_steer(db, tid, clean_body, interrupted=False, emit_graph_event=emit_graph_event)
            except Exception:
                pass
            return {
                "appended": True,
                "revision": int(t["revision"] or 0),
                "stage": int(t["stage"] or 0),
                "steer_feedback": fb,
            }
    elif action in ("retry_review", "retry_stage") or (action == "resume" and str(data.get("runner") or "").strip()):
        release = db.execute("SELECT state FROM releases WHERE task=?", (tid,)).fetchone()
        if release:
            raise Problem("外部交付已开始，请等待核实结果", 409)
        if t["status"] not in ("blocked", "paused", "waiting"):
            raise Problem("任务当前无需重试验收", 409)
        c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
        if c["flow"] == "archive":
            raise Problem("原文归档任务不支持切换验收引擎", 400)
        stage = int(t["stage"] or 0)
        phases = task_phases(db, tid, c["flow"])
        specs = task_stage_specs(db, tid)
        stage_spec = specs[stage] if 0 <= stage < len(specs) else None
        phase_name = phases[stage] if 0 <= stage < len(phases) else ""
        is_review = (stage_spec["role"] == "review") if stage_spec else (phase_name in REVIEW_PHASES)
        if not is_review and action == "retry_review":
            raise Problem("当前阶段不是独立验收节点，无法执行仅重试验收", 409)
        if not is_review and t["status"] != "blocked":
            raise Problem("非验收节点仅支持恢复当前受阻阶段", 409)
        if not 0 <= stage < len(phases):
            raise Problem("当前阶段已失效，请刷新后重试", 409)
        # New stage-scoped route requires the exact observed stage and task
        # revision. Existing review clients may omit expected_stage unless this
        # is a manually-recoverable ACP failure; they must never replay it.
        expected_stage = data.get("expected_stage")
        if action == "retry_stage" or not is_review or requires_manual_acp_recovery(t["reason"]) or expected_stage is not None:
            if type(expected_stage) is not int or expected_stage != stage:
                raise Problem("任务阶段已变化，请刷新后重新选择恢复节点", 409)

        from . import agents as _ag_rr, providers as _prov_rr, task_sessions as _ts_rr, workflow_hub as _wh_rr
        stage_key = (stage_spec.get("id") if stage_spec else "") or ("review" if is_review else "execute")
        live_stage = _wh_rr.get_stage_runtime(db, stage_key) or {}
        live_guard = live_stage.get("guardrails") if isinstance(live_stage, dict) and isinstance(live_stage.get("guardrails"), dict) else {}
        spec_guard = stage_spec.get("guardrails") if isinstance(stage_spec, dict) and isinstance(stage_spec.get("guardrails"), dict) else {}
        indep_guard = bool(
            is_review and stage > 0
            and (
                live_guard.get("independent_reviewer")
                or spec_guard.get("independent_reviewer")
                or phase_name in ("独立验收", "测试与验收")
            )
        )
        prev_row = db.execute("SELECT agent FROM steps WHERE task=? AND stage=?", (tid, stage - 1)).fetchone() if stage > 0 else None
        prev_runner = str(prev_row["agent"] or "").strip().lower() if prev_row and prev_row["agent"] else ""

        mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
        task_mode = validate_task_exec_mode(mode_row[0] if mode_row else "full")
        raw_runner = str(data.get("runner") or "").strip()
        chosen_runner = ""
        if raw_runner:
            from . import turn_grant
            if db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + tid,)).fetchone():
                raise Problem("任务受单轮授权保护，不能切引擎重放", 409)
            norm_runner = _prov_rr.normalize_agent_spec(raw_runner).strip().lower()
            if norm_runner not in _ag_rr.SAFE_LOCAL_REVIEW_RUNNERS:
                raise Problem("仅支持切换至本机已就绪的本地引擎（如 Codex / Antigravity），不会自动切换到额外付费服务", 400)
            avail_override = data.get("_available_runners")
            avail_set = {str(x).strip().lower() for x in (avail_override if avail_override is not None else _ag_rr.available())}
            if is_review:
                from . import acceptance
                authors = acceptance.affected_authors(db, tid, phases)
                indep_guard = indep_guard or bool(authors)
                avail_set = eligible_reviewers(db, avail_set) - authors
            if norm_runner not in avail_set:
                raise Problem(f"本机未检测到已配置的 {norm_runner} 引擎，请先手动配置并确认登录后再试", 400)
            if task_mode == "sandbox" and norm_runner == "gemini":
                raise Problem("Gemini CLI 的无工具沙盒通道未经验证，不能恢复离线任务", 409)
            if task_mode == "computer_use":
                _ag_rr.validate_computer_use_assignment(norm_runner, c["flow"])
            if indep_guard and prev_runner and norm_runner == prev_runner:
                raise Problem("该验收节点已开启独立验收门禁，不能复用上一阶段执行引擎，请选择其他已就绪本地引擎", 409)
            chosen_runner = norm_runner
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                (f"task_runner_override:{tid}:{stage}", chosen_runner),
            )

        _ts_rr.clear_task_sessions(db, tid, lane="review" if is_review else "exec")
        db.execute("DELETE FROM meta WHERE key IN (?, ?, ?, ?)", (
            "archive:task:" + tid, "takeover:" + tid, "task_question:" + tid,
            f"task_failover_count:{tid}:{stage}",
        ))
        from . import task_todolist
        todo = task_todolist.get_todolist(db, tid)
        if todo:
            for item in todo["items"]:
                if int(item.get("stage") or 0) == stage and item["status"] in ("failed", "in_progress"):
                    item["status"] = "pending"
                    item["note"] = "待恢复当前节点"
            todo["summary"] = "待恢复当前节点，前序产物已保留"
            task_todolist.save_todolist(db, tid, todo)
        try:
            from . import stream_bus
            stream_bus.reset(tid)
        except Exception:
            pass
        new_rev = int(t["revision"] or 0) + 1
        db.execute(
            """UPDATE tasks SET status='queued',reason='',wake=0,lease='',expires=0,tries=0,revision=?,updated=? WHERE id=?""",
            (new_rev, now(), tid),
        )
        label = "仅重试验收节点" if is_review else "仅恢复当前节点"
        ev_msg = f"{label}（阶段 {stage + 1} · {phase_name}）"
        if chosen_runner:
            ev_msg += f"，改用 {chosen_runner} 引擎"
        ev_msg += "，保留前序及现有产物与阶段计划"
        event(db, tid, "retry_review" if is_review else "retry_stage", ev_msg)
        _auto_sync_track(db, "task", tid)
        return {"ok": True, "stage": stage, "runner": chosen_runner, "revision": new_rev}
    elif action in ("pause","stop","resume","wait"):
        state = {"pause":"paused","stop":"paused","resume":"queued","wait":"waiting"}[action]
        release = db.execute("SELECT state FROM releases WHERE task=?",(tid,)).fetchone()
        if release:
            if action == "wait" or (action in ("pause","stop") and release[0] != "ready"):
                raise Problem("外部交付已开始，请等待核实结果",409)
            if action == "resume":
                state = "publishing"
                db.execute("UPDATE releases SET tries=0 WHERE task=?",(tid,))
        if action == "stop" and t["status"] == "paused":
            return
        if action == "resume" and t["status"] not in ("blocked","paused","waiting"):
            raise Problem("任务当前无需恢复",409)
        if action == "resume" and not release:
            if requires_manual_acp_recovery(t["reason"]):
                raise Problem("ACP 副作用尚未核实，必须从当前受阻节点的明确恢复入口操作", 409)
            mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
            validate_task_exec_mode(mode_row[0] if mode_row else "full")
        reason, wake = ("已手动停止" if action == "stop" else ""), 0
        if action == "wait":
            wake = int(data.get("wake") or 0)
            src = data.get("source")
            if src:
                one(db,"SELECT id FROM sources WHERE id=? AND line=? AND enabled=1", (src,t["line"]))
                reason = "source:"+src
            elif wake <= now():
                raise Problem("请指定未来复查时间或已绑定的信息源")
        if action == "resume":
            if t["status"] == "blocked" and not release:
                c = one(db, "SELECT flow FROM candidates WHERE id=?", (tid,))
                stage = int(t["stage"] or 0)
                phases = task_phases(db, tid, c["flow"])
                specs = task_stage_specs(db, tid)
                is_review = specs[stage]["role"] == "review" if 0 <= stage < len(specs) else (
                    0 <= stage < len(phases) and phases[stage] in REVIEW_PHASES
                )
                from . import task_sessions
                task_sessions.clear_task_sessions(db, tid, lane="review" if is_review else "exec")
            db.execute("DELETE FROM meta WHERE key IN (?, ?, ?)", ("archive:task:" + tid, "takeover:" + tid, "task_question:" + tid))
            try:
                from . import stream_bus
                stream_bus.reset(tid)
            except Exception:
                pass
        db.execute("""UPDATE tasks SET status=?,reason=?,wake=?,lease='',expires=0,tries=0,updated=? WHERE id=?""",
                   (state,reason,wake,now(),tid))
        event(db,tid,action,reason)
        if action == "stop":
            db.execute("DELETE FROM meta WHERE key IN (?, ?, ?)", (
                "takeover:" + tid, "task_question:" + tid,
                f"task_failover_count:{tid}:{int(t['stage'] or 0)}",
            ))
            from . import task_todolist
            todo = task_todolist.get_todolist(db, tid)
            if todo:
                for item in todo["items"]:
                    if int(item.get("stage") or 0) == int(t["stage"] or 0) and item["status"] in ("failed", "in_progress"):
                        item["status"] = "pending"
                        item["note"] = "已手动停止（未验收）"
                todo["summary"] = "已手动停止；保留产物，未验收"
                task_todolist.save_todolist(db, tid, todo)
            try:
                from . import browser_auth, tab_bridge
                tab_bridge.revoke_task_grants(db, tid)
                browser_auth.revoke_task_grant(db, tid)
            except Exception:
                pass
        if action in ("pause", "stop", "wait"):
            if action in ("pause", "stop"):
                from . import task_queue as _tq_ps
                _tq_ps.clear_steer_feedback(db, tid)
            try:
                from . import perf_trace
                perf_trace.mark_running_interrupted(db, tid, status=state, reason=reason or action)
            except Exception:
                pass
            emit_stream_signal(tid, "done", {"tid": tid, "status": state})
        _auto_sync_track(db, "task", tid)
    else:
        raise Problem("未知动作")


def steer_task(
    db,
    tid: str,
    body: str,
    *,
    revision: int | None = None,
    attachment_ids: list[str] | None = None,
    referenced_task_ids: list[str] | None = None,
    source: str = "interject",
    emit_graph_event: bool = True,
) -> dict:
    """Atomically inject or interrupt-requeue an active (`running`/`remote`/`queued`) task."""
    t = one(db, "SELECT id, status, revision FROM tasks WHERE id=?", (tid,))
    if t["status"] == "publishing":
        raise Problem("外部交付正在进行中，无法立即插队，请使用 /queue 排入下一轮或等待发布完成", 409)
    if t["status"] not in ("running", "remote", "queued"):
        raise Problem("当前任务未在运行或排队中，无法插队", 409)
    if t["status"] == "queued":
        c = one(db, "SELECT flow FROM candidates WHERE id=?", (tid,))
        stage = one(db, "SELECT stage FROM tasks WHERE id=?", (tid,))["stage"]
        if stage >= len(task_phases(db, tid, c["flow"])):
            raise Problem("旧回合已交付，排队要求将作为新回合接续；请勿立即插话",409)
    eff_rev = int(t["revision"] or 0) if revision is None else revision
    payload = {
        "revision": eff_rev,
        "body": body,
        "interrupt": True,
        "source": source,
        "emit_graph_event": emit_graph_event,
    }
    if attachment_ids:
        payload["attachment_ids"] = list(attachment_ids)
    if referenced_task_ids:
        payload["referenced_task_ids"] = list(referenced_task_ids)
    res = task_action(db, tid, "material", payload)
    return res if isinstance(res, dict) else {"revision": eff_rev}


def stop_line_tasks(db, line_id: str) -> dict:
    """Stop all active/queued/waiting tasks in a project line."""
    clean_id = str(line_id or "").strip()
    if not clean_id:
        raise Problem("请指定项目")
    one(db, "SELECT id FROM lines WHERE id=?", (clean_id,))
    candidates = rows(
        db,
        "SELECT id FROM tasks WHERE line=? AND status IN ('queued','running','waiting','remote')",
        (clean_id,),
    )
    stopped_ids = []
    stamp = now()
    for row in candidates:
        tid = row["id"]
        rel = db.execute("SELECT state FROM releases WHERE task=?", (tid,)).fetchone()
        if rel and rel[0] != "ready":
            continue
        db.execute(
            "UPDATE tasks SET status='paused',reason='已手动停止',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
            (stamp, tid),
        )
        event(db, tid, "stop", "已手动停止")
        from . import task_queue as _tq_sl
        _tq_sl.clear_steer_feedback(db, tid)
        try:
            from . import browser_auth, tab_bridge
            tab_bridge.revoke_task_grants(db, tid)
            browser_auth.revoke_task_grant(db, tid)
        except Exception:
            pass
        try:
            from . import stream_bus
            stream_bus.publish(tid, "done", {"tid": tid, "status": "paused"})
        except Exception:
            pass
        stopped_ids.append(tid)
        _auto_sync_track(db, "task", tid)
    return {"line": clean_id, "stopped_task_ids": stopped_ids, "count": len(stopped_ids)}


def _auto_sync_track(db, entity_kind: str, entity_id: str) -> None:
    try:
        from . import work_tracks
        work_tracks.auto_sync_entity(db, entity_kind, entity_id)
    except Exception:
        pass
    if entity_kind == "task" and entity_id:
        try:
            from . import bot_hub
            bot_hub.notify_bot_thread_task_attention(db, entity_id)
        except Exception:
            pass
        try:
            from . import secretary_graph
            secretary_graph.notify_task_graph_change(db, entity_id, reason="task_sync")
        except Exception:
            pass


def _parse_json_obj(raw):
    try:
        val = json.loads(raw or "{}")
        return val if isinstance(val, dict) else {}
    except ValueError:
        return {}


def _public_cand_attachments(db, tid):
    row = db.execute("SELECT value FROM meta WHERE key=?", ("cand_attachments:" + tid,)).fetchone()
    if not row:
        return []
    try:
        items = json.loads((row["value"] if isinstance(row, sqlite3.Row) else row[0]) or "[]")
    except ValueError:
        return []
    from . import uploads

    return [
        uploads._strip_public(it)
        for it in items if isinstance(it, dict)
    ]


def _current_round_attachments_and_materials(db, tid: str, all_atts: list[dict], *, include_materials: bool = True):
    """Scope attachments and supplement materials strictly to the active multi-turn round."""
    turn_rows = rows(
        db,
        "SELECT id, body FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC",
        (tid,),
    )
    if len(turn_rows) <= 1:
        mats = rows(db, "SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id DESC LIMIT 10", (tid,)) if include_materials else []
        return all_atts, list(reversed(mats))
    latest_ev = turn_rows[0]
    latest_eid = int(latest_ev["id"] or 0)
    latest_data = _parse_json_obj(latest_ev["body"])
    cur_att_ids = {
        str(a.get("id") or "")
        for a in (latest_data.get("attachments") or [])
        if isinstance(a, dict) and a.get("id")
    }
    mat_rows = rows(
        db,
        "SELECT id, body FROM events WHERE task=? AND kind='material' AND id>? ORDER BY id DESC LIMIT 10",
        (tid, latest_eid),
    )
    if mat_rows:
        from . import uploads
        ev_att_map = uploads.message_attachments_map(db, "event_attachments", [r["id"] for r in mat_rows])
        for items in ev_att_map.values():
            for it in (items or []):
                if isinstance(it, dict) and it.get("id"):
                    cur_att_ids.add(str(it["id"]))
    cur_atts = [a for a in all_atts if str(a.get("id") or "") in cur_att_ids] if cur_att_ids else []
    mats = [{"body": r["body"]} for r in reversed(mat_rows)] if include_materials else []
    return cur_atts, mats


def _current_round_qa_context(db, tid: str) -> dict | None:
    """Return latest in-round pre-question progress (`agent_question` detail_body/context) for lossless fallback/handoff."""
    last_u = db.execute(
        "SELECT id FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC LIMIT 1",
        (tid,),
    ).fetchone()
    min_id = int(last_u["id"]) if last_u else 0
    q_rows = rows(
        db,
        "SELECT id, body, created FROM events WHERE task=? AND kind='agent_question' AND id>? ORDER BY id DESC LIMIT 3",
        (tid, min_id),
    )
    if not q_rows:
        return None
    latest_q = _parse_json_obj(q_rows[0]["body"])
    if not isinstance(latest_q, dict):
        return None
    detail = str(latest_q.get("detail_body") or "").strip()
    ctx = str(latest_q.get("context") or "").strip()
    question = str(latest_q.get("question") or "").strip()
    if not (detail or ctx or question):
        return None
    if len(detail) > 8000:
        detail = detail[:8000] + "\n…（提问前阶段进展过长，已截断）"
    ans_rows = rows(
        db,
        "SELECT body FROM events WHERE task=? AND kind='agent_answer' AND id>? ORDER BY id ASC LIMIT 3",
        (tid, int(q_rows[0]["id"] or 0)),
    )
    answers = []
    for ar in ans_rows:
        parsed_a = _parse_json_obj(ar["body"])
        a_txt = str(parsed_a.get("answer") or "").strip()
        if a_txt:
            answers.append(a_txt[:1500])
    out = {
        "stage": int(latest_q.get("stage") or 0),
        "asked_by": str(latest_q.get("asked_by") or ""),
        "question": question[:600],
        "context": ctx[:400],
        "bullets": [str(b)[:160] for b in (latest_q.get("bullets") or [])[:4] if str(b or "").strip()],
        "detail_body": detail,
    }
    if answers:
        out["user_answers"] = answers
    return out


def _initial_turn_attachments(db, tid):
    """Return Round-1 candidate attachments excluding any later supplement (material) event uploads."""
    atts = _public_cand_attachments(db, tid)
    if not atts:
        return []
    mat_ids = [r["id"] for r in rows(db, "SELECT id FROM events WHERE task=? AND kind='material'", (tid,))]
    if not mat_ids:
        return atts
    from . import uploads
    ev_att_map = uploads.message_attachments_map(db, "event_attachments", mat_ids)
    sup_ids = {
        str(it.get("id") or "")
        for items in ev_att_map.values()
        for it in (items or [])
        if isinstance(it, dict) and it.get("id")
    }
    if not sup_ids:
        return atts
    return [a for a in atts if str(a.get("id") or "") not in sup_ids]


def _save_stage_blocks(db, tid: str, stage: int, output: str) -> list[dict]:
    from . import a2ui, stream_bus
    try:
        blocks = stream_bus.export_stage_blocks(tid, final_body=output)
    except Exception:
        blocks = a2ui.extract_a2ui_blocks_from_text(output)
    if blocks:
        db.execute(
            "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
            (f"stage_blocks:{tid}:{stage}", pack(blocks)),
        )
    return blocks


def _load_stage_blocks(db, tid: str, stage: int) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (f"stage_blocks:{tid}:{stage}",)).fetchone()
    if not row:
        return []
    try:
        val = json.loads((row["value"] if isinstance(row, sqlite3.Row) else row[0]) or "[]")
    except ValueError:
        return []
    return val if isinstance(val, list) else []


def _collect_round_blocks(db, tid: str, body: str, *, draft_stage: int | None = None, review_stage: int | None = None) -> list[dict]:
    from . import a2ui
    primary: list[dict] = []
    if draft_stage is not None:
        primary = _load_stage_blocks(db, tid, draft_stage)
    if not primary:
        # Check highest available stage_blocks for this task
        rows_sb = meta_prefix_rows(db, f"stage_blocks:{tid}:", order_by="key")
        for r in rows_sb:
            try:
                parsed = json.loads(r["value"] or "[]")
            except ValueError:
                parsed = []
            if isinstance(parsed, list) and parsed:
                primary = parsed
                break
    merged = a2ui.finalize_stream_blocks(primary, final_body=body, force_done=True)
    if review_stage is not None and review_stage != draft_stage:
        rev_blocks = _load_stage_blocks(db, tid, review_stage)
        rev_tools = [b for b in rev_blocks if isinstance(b, dict) and b.get("type") == "tool_group"]
        if rev_tools:
            # Insert verification tool_group right before final deliverable text block
            insert_at = max(0, len(merged) - 1) if (merged and merged[-1].get("type") == "text") else len(merged)
            merged[insert_at:insert_at] = rev_tools
    return merged


def _normalize_turn_quotes(raw_quotes) -> list[dict]:
    if not isinstance(raw_quotes, list):
        return []
    out: list[dict] = []
    seen: set[tuple] = set()
    for item in raw_quotes[:8]:
        if not isinstance(item, dict):
            continue
        try:
            rno = int(item.get("round") or 0)
        except (TypeError, ValueError):
            rno = 0
        if rno < 1:
            continue
        role = str(item.get("role") or "assistant").strip().lower()
        if role not in ("user", "assistant"):
            role = "assistant"
        excerpt = str(item.get("excerpt") or "").strip()[:800]
        title = str(item.get("title") or item.get("label") or "").strip()[:120]
        anchor = str(item.get("anchor") or f"ses-r-{rno}").strip()[:64] or f"ses-r-{rno}"
        dedup_key = (rno, role, excerpt[:60])
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        out.append({
            "round": rno,
            "role": role,
            "excerpt": excerpt,
            "title": title,
            "anchor": anchor,
        })
        if len(out) >= 4:
            break
    return out


def _round_preflight_decisions(db, tid: str) -> list[dict]:
    """Return preflight auto-decisions recorded during the latest user round."""
    last_u = db.execute(
        "SELECT id FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC LIMIT 1",
        (tid,),
    ).fetchone()
    min_id = int(last_u["id"]) if last_u else 0
    ev_rows = rows(
        db,
        "SELECT body FROM events WHERE task=? AND kind='preflight_decision' AND id>? ORDER BY id",
        (tid, min_id),
    )
    out: list[dict] = []
    for r in ev_rows:
        parsed = _parse_json_obj(r["body"])
        if parsed and parsed.get("chosen"):
            out.append(parsed)
    return out


def _record_assistant_turn(
    db,
    tid,
    body,
    verdict="",
    agent="",
    stamp=None,
    *,
    blocks: list[dict] | None = None,
    distill_meta: dict | None = None,
):
    from . import turn_distill
    round_no = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0])
    resolved_blocks = blocks if blocks is not None else _collect_round_blocks(db, tid, body)
    c_row = db.execute("SELECT flow FROM candidates WHERE id=?", (tid,)).fetchone()
    flow_val = str(c_row["flow"]) if c_row else "brief"
    resolved_distill = distill_meta if isinstance(distill_meta, dict) else turn_distill.distill_turn_output(
        body,
        flow=flow_val,
        auto_decisions=_round_preflight_decisions(db, tid),
    )
    payload = {
        "round": round_no,
        "text": body,
        "verdict": (verdict or "")[:1200],
        "agent": agent or "",
        "at": stamp if stamp is not None else now(),
        "blocks": resolved_blocks,
        "distill": resolved_distill,
    }
    event(db, tid, "turn_assistant", pack(payload))


def task_turns(db, tid, *, task_row=None, candidate_row=None):
    """Return ordered multi-turn user/assistant rounds for a task."""
    c = candidate_row or one(db, "SELECT id,title,body,agent,flow,created FROM candidates WHERE id=?", (tid,))
    t = task_row if task_row is not None else db.execute("SELECT status,updated FROM tasks WHERE id=?", (tid,)).fetchone()
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
    cur_mode = mode_row[0] if mode_row else "full"
    ev_rows = rows(db, "SELECT id,kind,body,created FROM events WHERE task=? AND kind IN ('turn_user','turn_assistant') ORDER BY id", (tid,))
    turns = []
    has_user = False
    has_assistant = False
    for ev in ev_rows:
        data = _parse_json_obj(ev["body"])
        role = "user" if ev["kind"] == "turn_user" else "assistant"
        if role == "user":
            has_user = True
            text = str(data.get("prompt") or "")
        else:
            has_assistant = True
            text = str(data.get("text") or "")
        try:
            round_no = int(data.get("round") or 1)
        except (TypeError, ValueError):
            round_no = 1
        from . import a2ui, turn_distill
        raw_blocks = data.get("blocks") if (role == "assistant" and isinstance(data.get("blocks"), list)) else None
        raw_distill = data.get("distill") if (role == "assistant" and isinstance(data.get("distill"), dict)) else None
        if role == "assistant" and text:
            raw_distill = turn_distill.ensure_fresh_distill(raw_distill, text, flow=c["flow"])
        turns.append({
            "round": round_no,
            "role": role,
            "text": text,
            "blocks": raw_blocks if raw_blocks else (a2ui.extract_a2ui_blocks_from_text(text) if role == "assistant" else []),
            "distill": raw_distill if role == "assistant" else None,
            "verdict": str(data.get("verdict") or "") if role == "assistant" else "",
            "agent": str(data.get("agent") or ""),
            "exec_mode": str(data.get("exec_mode") or "") if role == "user" else "",
            "attachments": data.get("attachments") if (role == "user" and isinstance(data.get("attachments"), list)) else [],
            "quotes": _normalize_turn_quotes(data.get("quotes")) if role == "user" else [],
            "referenced_task_ids": list(data.get("referenced_task_ids") or []) if (role == "user" and isinstance(data.get("referenced_task_ids"), list)) else [],
            "at": int(data.get("at") or ev["created"] or 0),
            "_eid": ev["id"],
        })
    if not has_user:
        turns.append({
            "round": 1,
            "role": "user",
            "text": c["body"],
            "blocks": [],
            "verdict": "",
            "agent": c["agent"],
            "exec_mode": cur_mode,
            "attachments": _initial_turn_attachments(db, tid),
            "at": int(c["created"] or 0),
            "_eid": 0,
        })
    if not has_assistant:
        from . import turn_distill
        deliv = db.execute("SELECT body,created FROM deliveries WHERE task=?", (tid,)).fetchone()
        if deliv:
            step0 = db.execute("SELECT agent FROM steps WHERE task=? ORDER BY stage LIMIT 1", (tid,)).fetchone()
            turns.append({
                "round": 1,
                "role": "assistant",
                "text": deliv["body"],
                "blocks": _collect_round_blocks(db, tid, deliv["body"]),
                "distill": turn_distill.distill_turn_output(
                    deliv["body"],
                    flow=c["flow"],
                    auto_decisions=_round_preflight_decisions(db, tid),
                ),
                "verdict": "",
                "agent": step0["agent"] if step0 else c["agent"],
                "exec_mode": "",
                "attachments": [],
                "at": int(deliv["created"] or (t["updated"] if t else c["created"]) or 0),
                "_eid": 0,
            })
        elif t and t["status"] in ("done", "publishing"):
            step_last = db.execute("SELECT output,agent,created FROM steps WHERE task=? ORDER BY stage LIMIT 1", (tid,)).fetchone()
            if step_last:
                turns.append({
                    "round": 1,
                    "role": "assistant",
                    "text": step_last["output"],
                    "blocks": _collect_round_blocks(db, tid, step_last["output"]),
                    "distill": turn_distill.distill_turn_output(
                        step_last["output"],
                        flow=c["flow"],
                        auto_decisions=_round_preflight_decisions(db, tid),
                    ),
                    "verdict": "",
                    "agent": step_last["agent"],
                    "exec_mode": "",
                    "attachments": [],
                    "at": int(step_last["created"] or 0),
                    "_eid": 0,
                })
    turns.sort(key=lambda item: (item["round"], 0 if item["role"] == "user" else 1, item["_eid"]))
    for item in turns:
        item.pop("_eid", None)
    return turns


def continue_task(db, tid, data, *, preserve_flow=False):
    """Continue a follow-up turn inside the SAME task & workstation, preserving full history."""
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
    if c.get("goal") and db.execute("SELECT 1 FROM goal_specs WHERE goal=? AND canvas=1",
                                    (c["goal"],)).fetchone() and t["status"] == "done":
        raise Problem("画布任务已交付。请回到专项与 Vixi 讨论并追加任务，保留已交接的原始结果。", 409)
    if data.get("revision") is not None and data.get("revision") != t["revision"]:
        raise Problem("任务已在其他终端更新，请刷新后重试", 409)
    if t["status"] in ("running", "publishing"):
        raise Problem("当前回合仍在推进中，请等待本轮完成后再追问", 409)
    raw_prompt = data.get("prompt") if data.get("prompt") is not None else data.get("body")
    if not str(raw_prompt or "").strip() and data.get("attachment_ids"):
        raw_prompt = "结合附带文件与图片继续处理"
    prompt = field({"prompt": raw_prompt}, "prompt", 40000)
    if not preserve_flow:
        from . import rework
        preserve_flow = rework.prepare_direct_followup(db, tid)
    from . import knowledge
    knowledge.record_mentions_from_text(db, prompt, line=c["line"], task_id=tid, share_to_line=False)
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
    cur_mode = mode_row[0] if mode_row else "full"
    raw_mode = data.get("exec_mode")
    mode = (cur_mode if raw_mode is None or str(raw_mode).strip() == "" else str(raw_mode)).strip().lower()
    mode = validate_task_exec_mode(mode)
    raw_agent = data.get("agent")
    from . import providers
    agent = providers.normalize_agent_spec(c["agent"] if raw_agent is None or str(raw_agent).strip() == "" else str(raw_agent))
    if not is_valid_agent_spec(agent):
        raise Problem("未知执行者")
    if agent != c["agent"] or "model_params" in data:
        db.execute("DELETE FROM meta WHERE key=?", ("candidate:inherit_exec:" + tid,))
        db.execute("DELETE FROM composer_task_models WHERE candidate=? AND scene='execute'", (tid,))
    next_flow = c["flow"]
    next_criteria = c["criteria"]
    if _is_routing_agent(agent):
        eff_follow_params = {}
    elif "model_params" in data:
        eff_follow_params = providers.compact_model_params(data.get("model_params"))
    elif agent == c["agent"]:
        eff_follow_params = task_params_map(db).get(tid, {})
    else:
        eff_follow_params = {}
    is_direct_followup = (
        not preserve_flow
        and not data.get("plan_mode")
        and next_flow != "archive"
        and not c["target"]
        and providers.is_direct_model_agent(db, agent, eff_follow_params)
    )
    is_quick_followup = (
        not preserve_flow
        and not data.get("plan_mode")
        and next_flow != "archive"
        and is_quick_request(
            "",
            prompt,
            has_attachments=bool(data.get("attachment_ids")),
            exec_mode=mode,
            target=str(c["target"] or ""),
        )
    )
    is_direct_locked = (c["flow"] == "direct")
    explicit_req_flow = str(data.get("flow") or "").strip().lower()
    if is_direct_locked:
        next_flow = "direct"
        next_criteria = ""
    elif is_direct_followup or is_quick_followup:
        next_flow = "quick"
        if next_criteria in _DEFAULT_NON_BUILD_CRITERIA:
            next_criteria = ""
        if is_direct_followup:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("auto_flow_inferred:" + tid, "1"))
    elif not preserve_flow and not explicit_req_flow and next_flow in ("quick", "brief", "research"):
        from . import line_context
        lctx = line_context.get_line_context(db, c["line"])
        clean_follow = _strip_node_prompt_prefix(prompt)
        inferred_flow = infer_flow(
            clean_follow.splitlines()[0][:80] if clean_follow else c["title"],
            clean_follow,
            agent=agent,
            line_ctx=lctx,
            has_attachments=bool(data.get("attachment_ids")),
            exec_mode=mode,
            target=str(c["target"] or ""),
        )
        should_upgrade = (next_flow == "quick" and inferred_flow != "quick") or (
            next_flow in ("brief", "research") and inferred_flow == "build"
        )
        if should_upgrade:
            old_flow_ct = next_flow
            next_flow = inferred_flow
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("auto_flow_inferred:" + tid, "1"))
            if not str(next_criteria or "").strip() or (
                next_flow == "build" and str(next_criteria or "").strip() in _DEFAULT_NON_BUILD_CRITERIA
            ):
                next_criteria = (
                    "逐字保留原文并校验内容摘要"
                    if next_flow == "archive"
                    else ("附真实构建验证与改动说明" if next_flow == "build" else "完整回应交办内容，注明依据和待验证事项")
                )
            if old_flow_ct in ("brief", "research") and next_flow == "build":
                event(db, tid, "config", f"追问触发流程升档：{old_flow_ct} → build")
    if mode == "computer_use":
        from .agents import validate_computer_use_assignment
        validate_computer_use_assignment(agent, next_flow)
    user_turn_count = db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0]
    if user_turn_count == 0:
        event(db, tid, "turn_user", pack({
            "round": 1,
            "prompt": c["body"],
            "agent": c["agent"],
            "exec_mode": cur_mode,
            "attachments": _initial_turn_attachments(db, tid),
            "at": int(c["created"] or 0),
        }))
        has_asst = db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_assistant'", (tid,)).fetchone()[0]
        if not has_asst:
            deliv = db.execute("SELECT body,created FROM deliveries WHERE task=?", (tid,)).fetchone()
            if deliv:
                step0 = db.execute("SELECT agent FROM steps WHERE task=? ORDER BY stage LIMIT 1", (tid,)).fetchone()
                _record_assistant_turn(
                    db, tid, deliv["body"], "",
                    step0["agent"] if step0 else c["agent"],
                    int(deliv["created"] or t["updated"] or now()),
                )
            else:
                step0 = db.execute("SELECT output,agent,created FROM steps WHERE task=? ORDER BY stage LIMIT 1", (tid,)).fetchone()
                if step0:
                    _record_assistant_turn(
                        db, tid, step0["output"], "",
                        step0["agent"] or c["agent"],
                        int(step0["created"] or t["updated"] or now()),
                    )
        user_turn_count = 1
    next_round = user_turn_count + 1
    att_ids = data.get("attachment_ids")
    new_atts = []
    if att_ids:
        from . import uploads
        new_atts = uploads.append_attachments(db, tid, c["line"], att_ids)
    next_reviewer = c["reviewer"] or "auto"
    if _is_routing_agent(next_reviewer) and agent.startswith("route:"):
        next_reviewer = agent
    stamp = now()
    next_title = str(c["title"] or "").strip() or "未命名任务"
    prompt_headline = derive_task_title(prompt, limit=36)
    if (
        prompt_headline
        and not is_minor_followup_prompt(prompt_headline)
        and not is_manual_title(db, "task", tid)
        and is_trivial_title(next_title)
    ):
        next_title = prompt_headline
    db.execute("UPDATE candidates SET title=?,body=?,flow=?,criteria=?,agent=?,reviewer=?,version=version+1 WHERE id=?",
               (next_title, prompt, next_flow, next_criteria, agent, next_reviewer, tid))
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + tid, mode))
    if _is_routing_agent(agent):
        save_task_params(db, tid, {}, strict=True)
    elif "model_params" in data:
        save_task_params(db, tid, data.get("model_params"), strict=True)
    elif agent != c["agent"]:
        save_task_params(db, tid, {}, strict=True)
    clean_quotes = _normalize_turn_quotes(data.get("quotes"))
    from . import collab as _collab_fu
    fu_ref_items = _collab_fu.extract_task_ref_items(
        prompt,
        data.get("referenced_task_ids"),
        exclude_task_id=tid,
    )
    fu_ref_ids = [r["id"] for r in fu_ref_items]
    if fu_ref_items:
        _collab_fu.bind_task_references(db, tid, c["line"], fu_ref_items)
    event(db, tid, "turn_user", pack({
        "round": next_round,
        "prompt": prompt,
        "agent": agent,
        "exec_mode": mode,
        "attachments": new_atts,
        **({"quotes": clean_quotes} if clean_quotes else {}),
        **({"referenced_task_ids": fu_ref_ids} if fu_ref_ids else {}),
        "at": stamp,
    }))
    from . import acceptance
    amendments = acceptance.read(db, tid)
    if amendments.pop("review_only", None):
        acceptance.save(db, tid, amendments)
    db.execute("DELETE FROM steps WHERE task=?", (tid,))
    db.execute("DELETE FROM deliveries WHERE task=?", (tid,))
    db.execute("DELETE FROM releases WHERE task=?", (tid,))
    db.execute(
        "DELETE FROM meta WHERE key IN (?,?,?,?,?,?,?,?)",
        ("ack:task:" + tid, "ack:done:" + tid, "verify:source:" + tid, "archive:task:" + tid, "takeover:" + tid, "followup_hint:" + tid, "task_question:" + tid, "task_steer:" + tid),
    )
    rt_prev_ct = db.execute("SELECT value FROM meta WHERE key=?", ("task_line_routing:" + tid,)).fetchone()
    if rt_prev_ct and rt_prev_ct["value"]:
        try:
            rt_obj_ct = json.loads(rt_prev_ct["value"])
            if isinstance(rt_obj_ct, dict) and rt_obj_ct.get("suggested_tier"):
                rt_obj_ct["suggested_tier"] = ""
                rt_obj_ct["flow_reason"] = ""
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_line_routing:" + tid, pack(rt_obj_ct)))
        except Exception:
            pass
    try:
        from . import secretary_prep as _sp_ct
        if _sp_ct.has_explicit_verify_request(prompt):
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("verify:explicit:" + tid, str(stamp)))
    except Exception:
        pass
    delete_meta_prefix(db, f"stage_blocks:{tid}:")
    if data.get("plan_mode") and next_flow != "direct":
        if next_flow in ("quick", "archive"):
            next_flow = "brief"
            if not str(next_criteria or "").strip():
                next_criteria = "完整回应交办内容，注明依据和待验证事项"
            db.execute("UPDATE candidates SET flow=?,criteria=? WHERE id=?", (next_flow, next_criteria, tid))
        from . import goals_plans
        goals_plans.init_task_plan(db, tid, next_flow, autonomy=str(data.get("plan_autonomy") or "auto"))
    else:
        db.execute("DELETE FROM task_plans WHERE task=?", (tid,))
    _sync_task_phases_for_confirm(db, tid, next_flow, agent, dispatch_text=prompt)
    from . import providers as _prov_ct, task_todolist
    saved_ct_params = task_params_map(db).get(tid, {}) if str(agent or "").startswith("model:") else {}
    is_dir_ct = bool(str(agent or "").startswith("model:") and _prov_ct.is_direct_model_agent(db, agent, saved_ct_params))
    if next_flow not in ("archive", "quick", "direct") and agent != "local" and not is_dir_ct and not data.get("plan_mode"):
        task_todolist.seed_heuristic_todolist(
            db,
            tid,
            title=next_title,
            body=prompt,
            flow=next_flow,
            agent=agent,
            round_no=next_round,
            line=c["line"],
            has_attachments=bool(new_atts),
            task_mode=mode,
            is_direct_model=is_dir_ct,
        )
    elif is_dir_ct or agent == "local" or next_flow in ("archive", "quick", "direct"):
        task_todolist.delete_todolist(db, tid)
    db.execute("""UPDATE tasks SET status='queued',stage=0,lease='',expires=0,tries=0,reason='',wake=0,
                  revision=revision+1,updated=? WHERE id=?""", (stamp, tid))
    db.execute("DELETE FROM meta WHERE key=?", ("task_rework_intent:" + tid,))
    event(db, tid, "followup", f"第 {next_round} 轮继续追问（{mode} · {agent}）")
    try:
        from . import bot_hub
        bot_hub.sync_matter_on_task_followup(db, tid, round_no=next_round)
    except Exception:
        pass
    _auto_sync_track(db, "task", tid)
    try:
        from . import stream_bus
        stream_bus.reset(tid)
    except Exception:
        pass
    resolved_titles = resolve_task_titles(db, [{"id": tid, "title": next_title, "body": prompt}]).get(tid, {})
    return {
        "id": tid,
        "round": next_round,
        "exec_mode": mode,
        "agent": agent,
        "title": resolved_titles.get("session_title") or next_title,
        "current_title": resolved_titles.get("current_title") or next_title,
        "turns": task_turns(db, tid),
    }


def fork_task(db, tid: str, up_to_round: int, *, title: str = "") -> dict:
    """Fork a new done task session preserving only turns up to `up_to_round` in the same org line."""
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
    turns = task_turns(db, tid, task_row=t, candidate_row=c)
    if not turns:
        raise Problem("当前会话暂无可分支的历史轮次", 400)
    try:
        target_round = int(up_to_round or 0)
    except (TypeError, ValueError):
        target_round = 0
    max_round = max(int(tr.get("round") or 1) for tr in turns)
    if target_round < 1 or target_round > max_round:
        raise Problem(f"无效的分支轮次（需在 1–{max_round} 之间）", 400)
    kept = [tr for tr in turns if int(tr.get("round") or 1) <= target_round]
    kept_users = [tr for tr in kept if tr.get("role") == "user"]
    kept_assts = [tr for tr in kept if tr.get("role") == "assistant"]
    if not kept_users:
        raise Problem("目标轮次缺少提问记录，无法创建分支", 400)

    resolved_parent = resolve_task_titles(db, [c]).get(tid, {})
    parent_title = str(resolved_parent.get("session_title") or c["title"] or "未命名任务").strip()
    clean_custom = str(title or "").strip()[:120]
    if clean_custom:
        fork_title = clean_custom
    else:
        suffix = f" · 分支#{target_round}"
        base_clean = parent_title.split(" · 分支#")[0].strip() or parent_title
        fork_title = (base_clean[: max(8, 36 - len(suffix))] + suffix)

    last_u = kept_users[-1]
    last_a = next((a for a in reversed(kept_assts) if int(a.get("round") or 0) == target_round), None) or (kept_assts[-1] if kept_assts else None)
    deliv_body = str((last_a or {}).get("text") or "").strip()
    if not deliv_body:
        deliv_body = f"已从「{parent_title}」第 {target_round} 轮创建分支，请继续追问。"

    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
    cur_mode = str(mode_row["value"] or "full") if mode_row else "full"
    params_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_params:" + tid,)).fetchone()

    stamp = now()
    new_tid = uid()
    fork_agent = c["agent"] or "auto"
    fork_reviewer = c["reviewer"] or "auto"
    db.execute(
        """INSERT INTO candidates(id,line,goal,title,body,criteria,flow,agent,reviewer,target,source,external,status,version,created)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            new_tid,
            c["line"],
            c["goal"] or "",
            fork_title,
            str(last_u.get("text") or c["body"] or ""),
            c["criteria"] or "",
            c["flow"] or "brief",
            fork_agent,
            fork_reviewer,
            None,
            "fork",
            f"fork:{tid}:{target_round}:{new_tid}",
            "confirmed",
            1,
            stamp,
        ),
    )
    db.execute(
        """INSERT INTO tasks(id,line,status,revision,stage,priority,wake,reason,lease,expires,tries,created,updated)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (new_tid, c["line"], "done", 1, 0, int(t["priority"] or 1), 0, "", "", 0, 0, stamp, stamp),
    )
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_mode:" + new_tid, cur_mode))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_manual_title_key("task", new_tid), str(stamp)))
    if params_row and params_row["value"]:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_params:" + new_tid, params_row["value"]))
    owner_row = db.execute("SELECT value FROM meta WHERE key=?", ("bot:task_owner:" + tid,)).fetchone()
    inherited_owner = str(owner_row["value"]).strip() if (owner_row and owner_row["value"]) else ""
    if not inherited_owner:
        try:
            from . import bot_group as _bg_fk
            own_fk = _bg_fk.collect_bot_source_ownership(db)
            inherited_owner = str((own_fk.get("raw_task_owners") or {}).get(tid) or "").strip()
        except Exception:
            inherited_owner = ""
    if inherited_owner:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("bot:task_owner:" + new_tid, inherited_owner))
    fork_origin = {
        "parent_task": tid,
        "parent_title": parent_title,
        "round": target_round,
        "at": stamp,
    }
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("fork_origin:" + new_tid, pack(fork_origin)))

    for tr in kept:
        if tr.get("role") == "user":
            payload = {
                "round": int(tr.get("round") or 1),
                "prompt": str(tr.get("text") or ""),
                "agent": str(tr.get("agent") or c["agent"] or "auto"),
                "exec_mode": str(tr.get("exec_mode") or cur_mode),
                "attachments": tr.get("attachments") if isinstance(tr.get("attachments"), list) else [],
                "at": int(tr.get("at") or stamp),
            }
            if tr.get("quotes"):
                payload["quotes"] = _normalize_turn_quotes(tr.get("quotes"))
            event(db, new_tid, "turn_user", pack(payload))
        else:
            payload = {
                "round": int(tr.get("round") or 1),
                "text": str(tr.get("text") or ""),
                "verdict": str(tr.get("verdict") or "")[:1200],
                "agent": str(tr.get("agent") or c["agent"] or ""),
                "at": int(tr.get("at") or stamp),
                "blocks": tr.get("blocks") if isinstance(tr.get("blocks"), list) else [],
            }
            event(db, new_tid, "turn_assistant", pack(payload))

    db.execute(
        "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
        (new_tid, deliv_body, digest(deliv_body), int((last_a or {}).get("at") or stamp)),
    )
    event(db, new_tid, "fork", f"从「{parent_title}」第 {target_round} 轮创建分支会话")
    return {
        "id": new_tid,
        "line": c["line"],
        "title": fork_title,
        "round": target_round,
        "fork_origin": fork_origin,
        "turns": task_turns(db, new_tid),
    }


def _resolve_auto_agent(db, c, pool, atts, peer_contexts, *, is_plan: bool, is_review: bool, cu_ordered: list[str] | None = None, task_mode: str = "full", remote: bool = False, stage_spec: dict | None = None, agent_spec: str = "auto", exclude_runner: str = "", route_meta_out: dict | None = None):
    pool_set = {a for a in pool if a and a != "local"}
    running_peer_engines = {
        str(p.get("agent") or "")
        for p in peer_contexts
        if p.get("status") == "running" and p.get("agent") in pool_set
    }
    if not remote:
        from . import line_routing, providers, smart_routing
        text = f"{c.get('title', '')}\n{c.get('body', '')}"
        rt_dec = line_routing.get_task_routing_decision(db, str(c.get("id") or "")) if c.get("id") else None
        sug_domain = ""
        if isinstance(rt_dec, dict) and (rt_dec.get("vision_used") or rt_dec.get("semantic_used")):
            sug_domain = str(rt_dec.get("suggested_domain") or "").strip().lower()
            if not sug_domain and str(rt_dec.get("suggested_flow") or "").strip().lower() == "build":
                sug_domain = "code"
        routing = providers.resolve_effective_routing_policy(
            db,
            agent_spec=agent_spec or "auto",
            text=text,
            flow=str(c.get("flow") or "brief"),
            has_attachments=bool(atts),
            task_mode=task_mode,
        )
        stage_kind = "plan" if is_plan else ("review" if is_review else "execute")
        route_pool = set(cu_ordered) if cu_ordered is not None else pool_set
        if route_pool:
            res = smart_routing.resolve_route(
                db,
                text=text,
                flow=str(c.get("flow") or "brief"),
                stage=int(c.get("stage") or 0),
                stage_kind=stage_kind,
                line=str(c.get("line") or "personal"),
                pool=route_pool,
                running_peers=running_peer_engines,
                has_attachments=bool(atts),
                task_mode=task_mode,
                routing_policy=routing,
                stage_spec=stage_spec,
                exclude_runner=exclude_runner if is_review else "",
                suggested_domain=sug_domain,
            )
            if res.get("agent") in route_pool:
                if isinstance(route_meta_out, dict):
                    route_meta_out.update(res)
                return res["agent"]
    if cu_ordered is not None:
        return cu_ordered[0] if cu_ordered else ""
    if atts and "antigravity" in pool_set:
        return "antigravity"
    from .learning import ORDER, choose
    balanced = [a for a in ORDER if a in pool_set and a not in running_peer_engines]
    if running_peer_engines and balanced:
        return choose(db, c["line"], c["flow"], c["stage"], set(balanced))
    return choose(db, c["line"], c["flow"], c["stage"], pool_set)


_BUSY_LIMIT = 6
_LOST_LIMIT = 3
_SQLITE_BUSY_RE = re.compile(
    r"\b(?:database(?: (?:table|schema))? is (?:locked|busy)|sqlite_(?:busy|locked)(?:_\w+)?)\b", re.I,
)


def is_sqlite_busy(error):
    return bool(_SQLITE_BUSY_RE.search(str(error)))


def _recover_execution(db, task, cause):
    """Refund this claim only. Keep independent, stage-local bounds on automatic retries."""
    from . import task_todolist

    tid = task["id"]
    counts = db.execute("SELECT busy_count,lost_count FROM task_recovery WHERE task=?", (tid,)).fetchone()
    busy, lost = tuple(counts) if counts else (0, 0)
    delay = 0
    blocked = False
    if cause == "busy":
        busy += 1
        blocked = busy >= _BUSY_LIMIT
        reason = f"数据库写入繁忙（{busy}/{_BUSY_LIMIT}）"
        if not blocked:
            delay = _retry_backoff_seconds(busy, "")
    elif cause == "expired":
        lost += 1
        blocked = lost >= _LOST_LIMIT
        reason = f"执行节点失联，租约已到期（{lost}/{_LOST_LIMIT}）"
    elif cause == "restart":
        reason = "服务重启，准备续做当前阶段"
    else:
        raise ValueError(cause)
    if blocked:
        reason += "，已达自动恢复上限，请检查后重试当前阶段"
        from . import task_queue as _tq_rec
        _tq_rec.clear_steer_feedback(db, tid)
    elif delay:
        reason += f"，{delay} 秒后自动重试"
    elif cause == "expired":
        reason += "，已重新排队"
    stamp = now()
    status = "blocked" if blocked else "queued"
    db.execute(
        """UPDATE tasks SET status=?,lease='',expires=0,tries=max(0,tries-1),
           reason=?,wake=?,updated=? WHERE id=?""",
        (status, reason, stamp + delay if delay else 0, stamp, tid),
    )
    # The reset trigger clears counters on tries=0 for every normal stage/user reset.
    # Restore them only here, in the same transaction as the refunded claim.
    db.execute("INSERT OR REPLACE INTO task_recovery(task,busy_count,lost_count) VALUES(?,?,?)",
               (tid, busy, lost))
    event(db, tid, "error" if blocked else "recovery", reason)
    if cause != "restart":
        task_todolist.on_stage_finished(db, tid, stage=task["stage"], phases=[], status=status, error=reason)
        if blocked:
            candidate = one(db, "SELECT goal FROM candidates WHERE id=?", (tid,))
            if candidate["goal"]:
                from . import goals_plans
                goals_plans.on_goal_task_blocked(db, tid, reason)
        emit_stream_signal(tid, "done", {"tid": tid, "stage": task["stage"], "status": status})
    _auto_sync_track(db, "task", tid)


def recover_orphaned_leases(db) -> int:
    """Restarting the daemon does not consume an execution or recovery attempt."""
    interrupted = rows(db, "SELECT id,stage FROM tasks WHERE status='running'")
    for task in interrupted:
        _recover_execution(db, task, "restart")
    return len(interrupted)


def eligible_reviewers(db, available, exclude=""):
    """Filter the claiming worker's pool using only this device's persisted signals."""
    from . import agent_quota, providers
    cfg = providers._load_config(db)
    enabled = (cfg.get("cli_overrides") or {}).get("enabled_agents") or {}
    health = cfg.get("cli_health") or {}
    quotas = (agent_quota._load_persisted_snapshot(db) or {}).get("by_agent", {})
    cooldowns = agent_quota.get_active_cooldowns(db)
    pool = set(available) - {"local", "grokbot", exclude, ""} - set(cooldowns)
    for engine in tuple(pool):
        info = health.get(engine) or (cfg.get("custom_agents") or {}).get(engine) or {}
        if engine.startswith("model:"):
            info = (cfg.get("providers") or {}).get(engine.split(":",1)[1]) or {}
        status = str(info.get("health_status") or "").lower()
        quota = quotas.get(engine) or {}
        if (enabled.get(engine) is False or info.get("enabled") is False
                or status not in ("", "healthy", "untested")
                or (info.get("last_error") and status != "healthy")
                or quota.get("status") in ("exhausted", "auth_required", "expired")
                or (quota.get("min_remaining_pct") == 0 and quota.get("status") != "ok")):
            pool.remove(engine)
    return pool


def claim(db, available, line=None, *, remote=False):
    stamp = now()
    # Handle expired peer inquiries before generic wake-to-queued transition
    expired_peers = rows(
        db,
        "SELECT id, reason FROM tasks WHERE status='waiting' AND wake>0 AND wake<=? AND reason LIKE 'peer_inquiry:%'",
        (stamp,),
    )
    if expired_peers:
        from . import team
        for ep in expired_peers:
            inq_id = str(ep["reason"] or "").removeprefix("peer_inquiry:").strip()
            if inq_id:
                team.on_inquiry_timeout(db, ep["id"], inq_id)
    sync_wake_ids = [
        str(r["id"])
        for r in rows(
            db,
            """SELECT t.id FROM tasks t
               JOIN work_tracks wt ON wt.entity_kind='task' AND wt.entity_id=t.id
               WHERE t.status='waiting' AND t.wake>0 AND t.wake<=?""",
            (stamp,),
        )
    ]
    db.execute("DELETE FROM meta WHERE key IN (SELECT 'archive:task:' || id FROM tasks WHERE status='waiting' AND wake>0 AND wake<=?)", (stamp,))
    db.execute("UPDATE tasks SET status='queued',wake=0,reason='' WHERE status='waiting' AND wake>0 AND wake<=? AND reason NOT LIKE 'peer_inquiry:%'",(stamp,))
    for expired in rows(db, "SELECT id,stage FROM tasks WHERE status='running' AND expires<=?", (stamp,)):
        _recover_execution(db, expired, "expired")
    for wid in sync_wake_ids:
        _auto_sync_track(db, "task", wid)
    jobs = rows(db,"""SELECT c.*,t.stage,t.tries,t.status AS task_state,r.task IS NOT NULL AS recovering
                    FROM tasks t JOIN candidates c ON c.id=t.id
                    LEFT JOIN task_recovery r ON r.task=t.id
                    WHERE (t.status='queued' OR (t.status='waiting'
                      AND EXISTS (SELECT 1 FROM meta WHERE key='task_rework_intent:' || t.id)
                      AND EXISTS (SELECT 1 FROM meta WHERE key='task_queue:' || t.id)))
                      AND t.wake<=? AND (? IS NULL OR t.line=?)
                    ORDER BY t.priority DESC,t.created""",(stamp,line,line))
    worker_pool = set(available)
    for c in jobs:
        available = worker_pool
        if c.get("goal"):
            canvas = db.execute("SELECT status,canvas_holds_json,milestones_json FROM goal_specs WHERE goal=? AND canvas=1", (c["goal"],)).fetchone()
            if canvas:
                if canvas["status"] in ("paused","planning","done","archived"):
                    continue
                if canvas["canvas_holds_json"] != "{}":
                    held = json.loads(canvas["canvas_holds_json"])
                    ms_list = json.loads(canvas["milestones_json"])
                    held_match = any(m.get("task_id") == c["id"] and m.get("phase_id") in held for m in ms_list)
                    if not held_match:
                        r_row = db.execute("SELECT node FROM goal_node_runs WHERE task_id=?", (c["id"],)).fetchone()
                        if r_row and any(m.get("id") == r_row["node"] and m.get("phase_id") in held for m in ms_list):
                            held_match = True
                    if held_match:
                        continue
        from . import uploads
        atts = uploads.resolved_attachments(db, c["id"])
        current_turn_atts, round_materials = _current_round_attachments_and_materials(db, c["id"], atts)
        mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + c["id"],)).fetchone()
        try:
            task_mode = validate_task_exec_mode(mode_row[0] if mode_row else "full")
        except Problem as exc:
            db.execute("UPDATE tasks SET status='blocked',reason=?,updated=? WHERE id=?", (str(exc), stamp, c["id"]))
            event(db, c["id"], "error", str(exc))
            _auto_sync_track(db, "task", c["id"])
            continue
        phases = task_phases(db, c["id"], c["flow"])
        stage = c["stage"]
        if stage >= len(phases):
            if not remote:
                from . import rework
                rework.promote(db, c["id"])
            continue
        if c.get("task_state") != "queued":
            continue
        phase_name = phases[stage]
        specs = task_stage_specs(db, c["id"])
        stage_spec = specs[stage] if 0 <= stage < len(specs) else None
        is_review = (stage_spec["role"] == "review") if stage_spec else (phase_name in REVIEW_PHASES)
        is_plan = (stage_spec["role"] == "plan") if stage_spec else ((not is_review) and (phase_name in PLANNING_PHASES))
        if task_mode == "computer_use":
            from .agents import computer_use_capabilities, exec_mode
            if remote or exec_mode() == "sandbox" or c["flow"] == "archive":
                if not remote:
                    msg = ("服务端处于 sandbox 安全模式，已暂停授权操作电脑任务" if exec_mode() == "sandbox"
                           else "「原文归档」仅支持 local 对比，不支持授权操作电脑")
                    db.execute("UPDATE tasks SET reason=? WHERE id=? AND reason!=?", (msg, c["id"], msg))
                continue
        if remote and c["flow"]=="build" and c["target"] and one(db,"SELECT kind FROM targets WHERE id=?",(c["target"],))["kind"]=="project":
            continue
        agent = "local" if c["flow"] == "archive" else (c["reviewer"] if is_review else c["agent"])
        from . import composer_models
        scene_config = composer_models.task_rules(db, c["id"]).get("review" if is_review else "execute")
        if is_review and not _is_routing_agent(agent):
            scene_config = None
        fo_ov = None
        if scene_config and c["flow"] != "archive":
            agent = scene_config["agent"]
        if c["flow"] != "archive":
            fo_ov = db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{c['id']}:{stage}",)).fetchone()
            if fo_ov and str(fo_ov[0] or "").strip():
                fo_cand = str(fo_ov[0]).strip()
                if fo_cand not in available:
                    db.execute("UPDATE tasks SET status='blocked',reason=?,updated=? WHERE id=?",
                               ("当前节点指定的恢复引擎不再就绪，请重新选择；未自动切换", stamp, c["id"]))
                    continue
                agent = fo_cand
        if remote and c["flow"] != "archive" and agent != "grokbot":
            continue
        is_direct_proxy = (c["flow"] == "direct") or bool(
            db.execute("SELECT 1 FROM meta WHERE key=?", ("task_direct_proxy:" + c["id"],)).fetchone()
        )
        from . import collab
        peer_contexts = collab.build_peer_contexts(db, c["id"]) if (c["flow"] not in ("archive", "quick") and not is_direct_proxy) else []
        stage_key = (stage_spec.get("id") if stage_spec else "") or ("plan" if is_plan else ("review" if is_review else "execute"))
        live_stage = {}
        dispatch_eval: dict = {}
        if c["flow"] != "archive" and not is_direct_proxy and not remote:
            from . import workflow_hub
            live_stage = workflow_hub.get_stage_runtime(db, stage_key) or {}
        runtime_stage = live_stage if (isinstance(live_stage, dict) and live_stage.get("id")) else (stage_spec or {})
        guard_cfg = runtime_stage.get("guardrails") if isinstance(runtime_stage, dict) and isinstance(runtime_stage.get("guardrails"), dict) else {}
        if c["flow"] != "archive" and not is_direct_proxy and not remote and isinstance(runtime_stage, dict):
            if (
                runtime_stage.get("dispatch_rules")
                or guard_cfg.get("pre_block_rules")
                or runtime_stage.get("gate") == "confirm"
            ):
                from . import workflow_hub
                dispatch_eval = workflow_hub.evaluate_stage_dispatch(
                    runtime_stage,
                    f"{c['title']}\n{c['body']}",
                    available_agents=available,
                )
        if dispatch_eval.get("blocked"):
            approved_row = db.execute(
                "SELECT value FROM meta WHERE key=?",
                (f"guard_approved:{c['id']}:{stage}",),
            ).fetchone()
            if not approved_row:
                from . import task_queue, task_todolist
                reasons = "；".join(dispatch_eval.get("block_reasons") or ["触发节点阻断红线"])
                stage_title = str((stage_spec or {}).get("name") or runtime_stage.get("label") or phase_name or "当前环节")
                q_obj = {
                    "id": uid(),
                    "kind": "guard_block",
                    "question": f"「{stage_title}」触发自动阻断审批：{reasons}。是否确认放行继续执行？",
                    "options": [
                        {"label": "确认放行", "recommended": True},
                        {"label": "暂不放行", "recommended": False},
                    ],
                    "allow_freeform": True,
                    "asked_by": "guardrail",
                    "stage": stage,
                    "created": now(),
                }
                task_queue.set_pending_question(db, c["id"], q_obj)
                event(
                    db,
                    c["id"],
                    "guard_blocked",
                    pack({
                        "stage": stage,
                        "stage_key": stage_key,
                        "reasons": dispatch_eval.get("block_reasons") or [],
                        "matched_rules": dispatch_eval.get("matched_rules") or [],
                    }),
                )
                db.execute(
                    "UPDATE tasks SET status='waiting',lease='',tries=0,reason=?,updated=? WHERE id=?",
                    ("agent_question", now(), c["id"]),
                )
                task_todolist.on_stage_finished(
                    db, c["id"], stage=stage, phases=phases, status="blocked", runner="guardrail",
                )
                _auto_sync_track(db, "task", c["id"])
                emit_stream_signal(c["id"], "done", {"tid": c["id"], "stage": stage, "status": "waiting", "reason": "agent_question"})
                continue
        from . import acceptance, task_todolist
        version = acceptance.read(db,c["id"]) if is_review else {}
        additions = acceptance.checklist(version, phases) if version.get("items") else []
        indep_guard = bool(is_review and stage > 0 and (additions or
            phase_name in ("独立验收","测试与验收") or guard_cfg.get("independent_reviewer")
            or ((stage_spec or {}).get("guardrails") or {}).get("independent_reviewer")))
        prev_runner = ""
        if is_review and stage > 0:
            prev_row = db.execute("SELECT agent FROM steps WHERE task=? AND stage=?", (c["id"], stage - 1)).fetchone()
            if prev_row and prev_row["agent"]:
                prev_runner = str(prev_row["agent"])
        route_agent = str(dispatch_eval.get("selected_agent") or "").strip()
        route_meta: dict = {}
        if is_review and c["flow"] != "archive":
            if remote:
                continue
            available = eligible_reviewers(db, worker_pool, prev_runner if indep_guard else "")
            if additions:
                # Exclude the actual author of every affected stage, even for multi-stage plans.
                authors = {r["stage"]: r["agent"] for r in rows(db,
                    "SELECT stage,agent FROM steps WHERE task=?", (c["id"],))}
                affected = {authors.get(i["stage"]) for i in additions}
                available = available - affected if all(affected) else set()
            if task_mode == "computer_use":
                available &= set(computer_use_capabilities()["supported"])
            if task_mode == "sandbox":
                available.discard("gemini")
            stage_agent = str((stage_spec or {}).get("agent") or "").strip()
            if not fo_ov and _is_routing_agent(agent) and stage_agent and not _is_routing_agent(stage_agent):
                agent = stage_agent
            if agent == "auto" and route_agent not in available:
                from . import providers as review_providers
                policy = review_providers.get_routing_policy(db)
                configured = policy.get("reviewer") if policy.get("mode") == "role" else None
                if configured in available and configured != prev_runner:
                    agent = configured
                else:
                    preferred = available - {prev_runner}
                    agent = next((a for a in ("codex", "antigravity") if a in preferred), agent)
            if (not available or (indep_guard and not prev_runner)
                    or (not _is_routing_agent(agent) and agent not in available)):
                reason = f"等待同设备可用验收引擎（指定：{agent}，执行：{prev_runner or '未知'}）；未自动改派"
                db.execute("UPDATE tasks SET status='blocked',reason=?,updated=? WHERE id=?", (reason,stamp,c["id"]))
                event(db,c["id"],"error",reason)
                task_todolist.on_stage_finished(db,c["id"],stage=stage,phases=phases,status="blocked",runner="guardrail",error=reason)
                _auto_sync_track(db,"task",c["id"])
                continue
        if task_mode == "computer_use":
            from .agents import computer_use_capabilities
            cu_supported = computer_use_capabilities()["supported"]
            cu_avail = [a for a in cu_supported if a in available]
            cu_pool = [a for a in cu_avail if a != prev_runner] if (indep_guard and prev_runner and len(cu_avail) > 1 and any(a != prev_runner for a in cu_avail)) else cu_avail
            if _is_routing_agent(agent):
                if route_agent and route_agent in cu_pool:
                    agent = route_agent
                    event(db, c["id"], "route_match", pack({"stage": stage, "stage_key": stage_key, "agent": agent, "matched_rules": dispatch_eval.get("matched_rules") or []}))
                else:
                    agent = _resolve_auto_agent(
                        db, c, cu_pool, current_turn_atts, peer_contexts,
                        is_plan=is_plan, is_review=is_review, cu_ordered=cu_pool, task_mode=task_mode, remote=remote, stage_spec=stage_spec, agent_spec=agent,
                        exclude_runner=prev_runner, route_meta_out=route_meta,
                    )
            elif agent not in cu_supported:
                if not remote:
                    eng_list = " / ".join(cu_supported) if cu_supported else "支持电脑操控的引擎"
                    msg = f"引擎「{agent}」不支持授权操作电脑（当前支持：{eng_list}）"
                    db.execute("UPDATE tasks SET reason=? WHERE id=? AND reason!=?", (msg, c["id"], msg))
                continue
        elif _is_routing_agent(agent):
            cand_pool = [a for a in available if a != prev_runner] if (indep_guard and prev_runner and len(available) > 1 and any(a != prev_runner for a in available)) else available
            if route_agent and route_agent in cand_pool:
                agent = route_agent
                event(db, c["id"], "route_match", pack({"stage": stage, "stage_key": stage_key, "agent": agent, "matched_rules": dispatch_eval.get("matched_rules") or []}))
            else:
                agent = _resolve_auto_agent(
                    db, c, cand_pool, current_turn_atts, peer_contexts,
                    is_plan=is_plan, is_review=is_review, task_mode=task_mode, remote=remote, stage_spec=stage_spec, agent_spec=agent,
                    exclude_runner=prev_runner, route_meta_out=route_meta,
                )
        if indep_guard and agent == prev_runner:
            db.execute("UPDATE tasks SET reason=? WHERE id=?", ("等待独立验收执行者", c["id"]))
            continue
        if agent not in available:
            if remote:
                continue
            msg = ("当前节点缺少支持操作电脑的执行入口（请检查 antigravity / codex / cua-driver 配置）"
                   if task_mode == "computer_use" and not agent
                   else "当前节点缺少执行入口：" + str(agent or "自动调度"))
            db.execute("UPDATE tasks SET reason=? WHERE id=? AND reason!=?",(msg,c["id"],msg))
            continue
        from . import turn_grant
        lease = uid()
        if remote and db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + c["id"],)).fetchone():
            continue
        protected, authorization, hold = turn_grant.claim_scope(
            db, c, execution=not (is_plan or is_review), remote=remote, mode=task_mode, runner=agent,
            extra=bool(atts or c["target"]), has_material=bool(round_materials), lease=lease,
        )
        if hold:
            db.execute("UPDATE tasks SET status='blocked',reason=?,updated=? WHERE id=?", (hold,stamp,c["id"]))
            event(db, c["id"], "authorization_hold", hold)
            continue
        if protected and (is_plan or is_review):
            task_mode = "sandbox"
        _claim_t0 = time.monotonic()
        _kb_trace = {"query_len": 0, "matched": [], "skipped": []}
        _task_row_ts = db.execute("SELECT updated FROM tasks WHERE id=?", (c["id"],)).fetchone()
        _queue_wait_ms = max(0, (stamp - int(_task_row_ts["updated"] or stamp)) * 1000) if _task_row_ts else 0
        primary_concrete = bool(c["agent"] and not _is_routing_agent(c["agent"]) and c["agent"] != "local")
        switched_from_primary = bool(primary_concrete and agent != c["agent"])
        params_row = None if switched_from_primary else db.execute("SELECT value FROM meta WHERE key=?", ("task_params:" + c["id"],)).fetchone()
        raw_task_params = {}
        if params_row and params_row["value"]:
            try:
                parsed_p = json.loads(params_row["value"])
                if isinstance(parsed_p, dict):
                    from . import providers
                    raw_task_params = providers.compact_model_params(parsed_p)
            except (ValueError, TypeError):
                raw_task_params = {}
        dispatch_profile = None
        if not scene_config and _is_routing_agent(c["agent"]) and c["flow"] != "archive":
            from . import providers, smart_routing
            stage_params = {}
            eff_pol = providers.resolve_effective_routing_policy(
                db,
                agent_spec=c["agent"],
                text=f"{c['title']}\n{c['body']}",
                flow=c["flow"],
                has_attachments=bool(current_turn_atts),
                task_mode=task_mode,
            )
            if eff_pol.get("kind") == "skill_dispatch":
                dispatch_profile = {
                    "id": str(eff_pol.get("profile_id") or ""),
                    "name": str(eff_pol.get("profile_name") or ""),
                    "thinking_model": str(eff_pol.get("thinking_model") or ""),
                    "thinking_model_params": dict(eff_pol.get("thinking_model_params") or {}),
                    "model_pool": [dict(m) for m in (eff_pol.get("model_pool") or [])],
                    "dispatch_skill": str(eff_pol.get("dispatch_skill") or ""),
                    "dispatch_skill_slug": str(eff_pol.get("dispatch_skill_slug") or ""),
                }
            if stage_spec and isinstance(stage_spec.get("model_params"), dict) and stage_spec.get("model_params") and (stage_spec.get("agent") == agent or stage_spec.get("agent") == "auto"):
                stage_params = providers.compact_model_params(stage_spec.get("model_params"))
            else:
                if eff_pol.get("kind") == "skill_dispatch":
                    if (is_plan or is_review) and agent == eff_pol.get("thinking_model") and eff_pol.get("thinking_model_params"):
                        stage_params = providers.compact_model_params(eff_pol.get("thinking_model_params"))
                    else:
                        same_agent_entries = [
                            m for m in (eff_pol.get("model_pool") or [])
                            if isinstance(m, dict) and m.get("agent") == agent
                        ]
                        if len(same_agent_entries) > 1:
                            sd_pick = smart_routing.resolve_route(
                                db,
                                text=f"{c['title']}\n{c['body']}",
                                flow=c["flow"],
                                stage=stage,
                                stage_kind="execute",
                                line=c["line"],
                                pool={agent},
                                running_peers=set(),
                                has_attachments=bool(current_turn_atts),
                                task_mode=task_mode,
                                routing_policy=eff_pol,
                                stage_spec=stage_spec,
                            )
                            if isinstance(sd_pick.get("model_params"), dict) and sd_pick.get("model_params"):
                                stage_params = providers.compact_model_params(sd_pick.get("model_params"))
                        if not stage_params and same_agent_entries:
                            matched_pool_entry = next((m for m in same_agent_entries if m.get("model_params")), None)
                            if matched_pool_entry:
                                stage_params = providers.compact_model_params(matched_pool_entry.get("model_params"))
                if not stage_params and eff_pol.get("mode") == "role":
                    want_role = "plan" if is_plan else ("review" if is_review else "execute")
                    pol_stages = list(eff_pol.get("stages") or [])
                    iter_stages = reversed(pol_stages) if want_role == "review" else pol_stages
                    for pst in iter_stages:
                        if pst.get("role") == want_role and pst.get("agent") == agent and pst.get("model_params"):
                            stage_params = providers.compact_model_params(pst.get("model_params"))
                            break
                    if not stage_params and not is_plan and not is_review and eff_pol.get("executor_fallback") == agent and eff_pol.get("executor_fallback_params"):
                        stage_params = providers.compact_model_params(eff_pol.get("executor_fallback_params"))
                if not stage_params:
                    feat = smart_routing.classify_task_features(
                        f"{c['title']}\n{c['body']}",
                        flow=c["flow"],
                        has_attachments=bool(current_turn_atts),
                        task_mode=task_mode,
                    )
                    lane_key = "computer_use" if task_mode == "computer_use" else ("quick" if c["flow"] == "quick" else feat.get("domain", "analysis"))
                    lp_map = eff_pol.get("lane_override_params") if isinstance(eff_pol.get("lane_override_params"), dict) else {}
                    ov_map = eff_pol.get("lane_overrides") if isinstance(eff_pol.get("lane_overrides"), dict) else {}
                    if ov_map.get(lane_key) == agent and lp_map.get(lane_key):
                        stage_params = providers.compact_model_params(lp_map.get(lane_key))
            if stage_params:
                raw_task_params = {**stage_params, **raw_task_params}
        if dispatch_eval.get("selected_agent") == agent and isinstance(dispatch_eval.get("selected_model_params"), dict) and dispatch_eval.get("selected_model_params"):
            from . import providers
            dp = providers.compact_model_params(dispatch_eval.get("selected_model_params"))
            if dp:
                user_params = {}
                if params_row and params_row["value"]:
                    try:
                        parsed_u = json.loads(params_row["value"])
                        if isinstance(parsed_u, dict):
                            user_params = providers.compact_model_params(parsed_u)
                    except (ValueError, TypeError):
                        user_params = {}
                raw_task_params = {**raw_task_params, **dp, **user_params}
        if scene_config:
            raw_task_params = scene_config["params"]
        from . import providers as _prov_mod
        raw_task_params = _prov_mod.sanitize_cli_model_params(agent, raw_task_params)
        is_direct_model_claim = _prov_mod.is_direct_model_agent(db, agent, raw_task_params)
        _kb_trace = None
        if c["flow"] == "quick" or is_direct_model_claim or is_direct_proxy:
            notes = [] if is_direct_proxy else rows(db,"""SELECT n.id,n.body FROM notes n WHERE EXISTS
                            (SELECT 1 FROM refs r WHERE r.task=? AND r.note=n.id) ORDER BY created DESC LIMIT 5""",
                         (c["id"],))
            documents = []
            shared = []
            memory_trace = []
        else:
            # Explicit user references always take priority (never gated by auto-memory budget)
            explicit_refs = rows(db,"""SELECT n.id,n.body FROM notes n WHERE EXISTS
                            (SELECT 1 FROM refs r WHERE r.task=? AND r.note=n.id) ORDER BY created DESC LIMIT 5""",
                         (c["id"],))
            from .learning import select_task_memory
            auto_notes, memory_trace = select_task_memory(db, c, stage=stage, phase_name=phase_name)
            seen_ids = {r["id"] for r in explicit_refs}
            notes = list(explicit_refs) + [n for n in auto_notes if n["id"] not in seen_ids]
            from .knowledge import context_with_trace as knowledge_context_with_trace
            clean_kb_body = _SYSTEM_CONTEXT_FOOTER_RE.sub("", str(c["body"] or "")).strip()
            raw_crit = str(c["criteria"] or "").strip()
            non_bp_crit = "" if raw_crit in {
                "完整回应交办内容，注明依据和待验证事项",
                "附真实构建验证与改动说明",
                "逐字保留原文并校验内容摘要",
            } else raw_crit[:200]
            kb_query = f"{clean_kb_body[:500]} {non_bp_crit}".strip() or str(c["title"] or "")
            documents, _kb_trace = knowledge_context_with_trace(db, c["line"], query=kb_query, flow=c["flow"], task_id=c["id"])
            notes.extend(documents)
            if documents:
                event(db,c["id"],"knowledge","本阶段知识版本："+pack([
                    {"source":d["id"],"name":d["name"],"revision":d["revision"]} for d in documents]))
            if memory_trace:
                event(db,c["id"],"memory",pack({"stage":stage,"items":memory_trace}))
            shared = meta_prefix_rows(db, "shared:", columns="key")
        # A clarification can revise a parameter, never a skill or task reference.
        routing_material = [] if protected else round_materials
        material = round_materials
        if authorization and authorization.get("decisions"):
            # Discard superseded legacy material from the prompt, never from the audit trail.
            material = [{"body": "用户针对提问的答复：" + pack([x["answer"] for x in authorization["decisions"]])}]
        db.execute("UPDATE tasks SET status='running',lease=?,expires=?,tries=tries+1,reason='',wake=0,updated=? WHERE id=?",
                   (lease,stamp+90,stamp,c["id"]))
        try:
            from . import task_queue as _tq_cl
            cur_steer = _tq_cl.get_steer_feedback(db, c["id"])
            if cur_steer and str(cur_steer.get("state") or "") in ("restarting", "appended"):
                _tq_cl.set_steer_feedback(
                    db,
                    c["id"],
                    state="injected",
                    text=str(cur_steer.get("text") or ""),
                    source=str(cur_steer.get("source") or ""),
                    stage=int(stage),
                    revision=int(cur_steer.get("revision") or 0),
                )
        except Exception:
            pass
        event(db,c["id"],"start",phases[stage]+" · "+agent)
        try:
            from . import smart_routing as _sr_disp
            cur_disp = _sr_disp.get_task_dispatch(db, c["id"]) or _sr_disp.classify_dispatch_tier(
                f"{c['title']}\n{c['body']}",
                flow=c["flow"],
                has_attachments=bool(current_turn_atts),
                task_mode=task_mode,
                has_target=bool(c.get("target")),
                is_direct_model=is_direct_model_claim,
                phases=phases,
            )
            if route_meta.get("reason"):
                cur_disp["reason"] = route_meta["reason"]
            elif not cur_disp.get("reason"):
                cur_disp["reason"] = f"指派引擎 → {agent}"
            cur_disp["agent"] = agent
            _sr_disp.save_task_dispatch(db, c["id"], cur_disp)
        except Exception:
            pass
        _auto_sync_track(db, "task", c["id"])
        cur_todo = None
        has_task_plan = bool(db.execute("SELECT 1 FROM task_plans WHERE task=?", (c["id"],)).fetchone())
        try:
            from . import smart_routing as _sr_cl
            disp_cl = _sr_cl.get_task_dispatch(db, c["id"])
        except Exception:
            disp_cl = None
        disable_shadow = bool(
            is_direct_proxy
            or (isinstance(disp_cl, dict) and disp_cl.get("shadow_steps") is False)
        )
        if c["flow"] not in ("archive", "quick") and c["agent"] != "local" and not is_direct_model_claim and not disable_shadow:
            try:
                from . import task_todolist
                cur_todo = task_todolist.on_stage_claimed(
                    db,
                    c["id"],
                    stage=stage,
                    phase_name=phase_name,
                    runner=agent,
                    phases=phases,
                    round_no=max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (c["id"],)).fetchone()[0]),
                    candidate_row=c,
                    stage_specs=specs,
                    task_mode=task_mode,
                    has_attachments=bool(current_turn_atts),
                    is_direct_model=is_direct_model_claim,
                )
            except Exception:
                cur_todo = None
        elif (is_direct_model_claim or disable_shadow or c["flow"] in ("archive", "quick") or c["agent"] == "local") and not has_task_plan:
            try:
                from . import task_todolist
                task_todolist.delete_todolist(db, c["id"])
            except Exception:
                pass
        if peer_contexts:
            event(db,c["id"],"collab","已注入协作上下文：" + "、".join(p["title"][:24] for p in peer_contexts))
        from . import line_context
        proj_ctx = line_context.build_prompt_context(
            db, c["line"], include_excerpts=(not is_direct_model_claim and not is_direct_proxy),
        )
        direct_projects_index: list[dict] = []
        if is_direct_proxy:
            if isinstance(proj_ctx, dict):
                proj_ctx = {
                    k: v
                    for k, v in proj_ctx.items()
                    if k in ("name", "root_path", "root_name", "path_exists", "git_branch", "git_mode")
                }
            has_bound_dir = bool(isinstance(proj_ctx, dict) and proj_ctx.get("root_path") and proj_ctx.get("path_exists"))
            if not has_bound_dir:
                for prow in rows(
                    db,
                    "SELECT l.id, l.name, lc.root_path FROM lines l JOIN line_contexts lc ON lc.line=l.id WHERE COALESCE(lc.root_path,'')!='' ORDER BY l.name LIMIT 30",
                ):
                    rp = str(prow.get("root_path") or "").strip()
                    if not rp:
                        continue
                    try:
                        rp_path = Path(rp).expanduser()
                        if not rp_path.is_dir():
                            continue
                        branch = line_context.detect_git_branch(rp_path)
                    except OSError:
                        continue
                    direct_projects_index.append({
                        "id": str(prow["id"]),
                        "name": str(prow["name"] or prow["id"]),
                        "root_path": str(rp_path),
                        "git_branch": branch,
                    })
        raw_turns = task_turns(db, c["id"], candidate_row=c)
        prior_qa = _current_round_qa_context(db, c["id"]) if c["flow"] != "archive" else None
        if prior_qa and authorization and authorization.get("decisions"):
            prior_qa["user_answers"] = [x["answer"] for x in authorization["decisions"]]
            prior_qa["earlier_checks"] = authorization.pop("earlier_checks", [])
        handoff_ctx = None
        if c["flow"] not in ("archive", "quick") and not is_direct_model_claim and not is_direct_proxy:
            try:
                from . import handoff
                handoff_ctx = handoff.build_handoff_context(
                    db,
                    c["id"],
                    target_agent=agent,
                    turns=raw_turns,
                    prior_qa=prior_qa,
                )
            except Exception:
                handoff_ctx = None
        if not is_direct_model_claim and not is_direct_proxy:
            try:
                from . import skills as skill_hub, workflow_hub
                skill_prompt_parts = [str(c["body"] or "")]
                for m_row in routing_material:
                    if m_row.get("body"):
                        skill_prompt_parts.append(str(m_row["body"]))
                for tr in reversed(raw_turns):
                    if tr.get("role") == "user" and tr.get("text"):
                        skill_prompt_parts.append(str(tr["text"]))
                        break
                stage_key = (stage_spec.get("id") if stage_spec else "") or ("plan" if is_plan else ("review" if is_review else "execute"))
                live_stage = workflow_hub.get_stage_runtime(db, stage_key) if c["flow"] != "archive" else {}
                stage_skill_mode = "auto"
                stage_skills: list[str] = []
                stage_label = str((stage_spec or {}).get("name") or (live_stage or {}).get("label") or phase_name or "")
                if stage_spec and (stage_spec.get("skills") or stage_spec.get("skill_mode") in ("pin", "off")):
                    stage_skill_mode = str(stage_spec.get("skill_mode") or ("pin" if stage_spec.get("skills") else "auto"))
                    stage_skills = list(stage_spec.get("skills") or [])
                elif isinstance(live_stage, dict) and (live_stage.get("skills") or live_stage.get("skill_mode") in ("pin", "off")):
                    stage_skill_mode = str(live_stage.get("skill_mode") or ("pin" if live_stage.get("skills") else "auto"))
                    stage_skills = list(live_stage.get("skills") or [])
                sk_ctx = skill_hub.prompt_skill_context(
                    db,
                    c["line"],
                    prompt_text="\n".join(skill_prompt_parts),
                    extra_slugs=stage_skills,
                    stage_skill_mode=stage_skill_mode,
                    stage_label=stage_label,
                )
                if sk_ctx:
                    proj_ctx = {**(proj_ctx if isinstance(proj_ctx, dict) else {}), **sk_ctx}
            except Exception:
                pass
        if proj_ctx and (proj_ctx.get("root_path") or proj_ctx.get("doc_files")):
            event(db, c["id"], "project_context", pack({
                "name": proj_ctx.get("name") or "",
                "root_name": proj_ctx.get("root_name") or "",
                "git_branch": proj_ctx.get("git_branch") or "",
                "git_mode": proj_ctx.get("git_mode") or "direct",
                "docs": [{"name": d["name"], "hash": d["hash"]} for d in (proj_ctx.get("doc_files") or [])],
            }))
        eff_ctx = raw_task_params.get("context_window") or ""
        if not eff_ctx:
            from . import providers
            if agent in ("codex", "claude", "antigravity", "gemini") or str(agent or "").startswith("cli:"):
                eff_ctx = providers.cli_agent_params(agent, db=db).get("context_window") or ""
            elif str(agent or "").startswith("model:"):
                eff_ctx = (providers.resolve_active_provider(db, None, agent.split(":", 1)[1]) or {}).get("context_window") or ""
        turn_cap, older_limit, recent_limit = {
            "1m": (40, 16000, 32000),
            "400k": (24, 10000, 20000),
            "200k": (16, 6000, 16000),
        }.get(eff_ctx, (12, 3500, 12000))
        conv = []
        if len(raw_turns) > 1:
            _internal_mat_prefixes = (
                "验收返工：",
                "【用户已批准执行方案】",
                "【中枢预检已自动拍板】",
                "【未竟事项自审已自动续做】",
                "授权仓库上下文：",
                "项目测试运行记录：",
            )
            all_mat_rows = rows(
                db,
                "SELECT id, body FROM events WHERE task=? AND kind='material' ORDER BY id ASC",
                (c["id"],),
            )
            user_mats = [
                (int(r["id"] or 0), str(r["body"] or "").strip())
                for r in all_mat_rows
                if not protected and str(r["body"] or "").strip() and not str(r["body"] or "").strip().startswith(_internal_mat_prefixes)
            ]
            mats_by_raw_idx: dict[int, list[str]] = {}
            if user_mats:
                tu_rows = rows(
                    db,
                    "SELECT id, body FROM events WHERE task=? AND kind='turn_user' ORDER BY id ASC",
                    (c["id"],),
                )
                round_eids: dict[int, int] = {}
                for ev_r in tu_rows:
                    rno = int(_parse_json_obj(ev_r["body"]).get("round") or 0)
                    if rno >= 1 and rno not in round_eids:
                        round_eids[rno] = int(ev_r["id"] or 0)
                user_raw = [(i, t_row) for i, t_row in enumerate(raw_turns) if t_row.get("role") == "user"]
                u_turns = [
                    (
                        i,
                        round_eids.get(int(t_row.get("round") or 1))
                        or (int(tu_rows[pos]["id"] or 0) if pos < len(tu_rows) else 0),
                    )
                    for pos, (i, t_row) in enumerate(user_raw)
                ]
                for u_pos, (t_idx, u_eid) in enumerate(u_turns):
                    next_u_eid = u_turns[u_pos + 1][1] if u_pos + 1 < len(u_turns) else None
                    matched = [
                        body for m_id, body in user_mats
                        if (u_pos == 0 or m_id > u_eid) and (next_u_eid is None or m_id < next_u_eid)
                    ]
                    if matched:
                        mats_by_raw_idx[t_idx] = matched
            recent = raw_turns[-turn_cap:]
            base_idx = len(raw_turns) - len(recent)
            for idx, tr in enumerate(recent):
                limit = recent_limit if idx >= len(recent) - 2 else older_limit
                txt = tr["text"]
                turn_mats = mats_by_raw_idx.get(base_idx + idx) if tr.get("role") == "user" else None
                if turn_mats:
                    txt = (txt + "\n\n【本轮补充与提问答复】\n" + "\n".join(f"- {b}" for b in turn_mats)).strip()
                if len(txt) > limit:
                    txt = txt[:limit] + "\n…（历史轮次过长，已截断）"
                entry = {
                    "round": tr["round"], "role": tr["role"], "agent": tr["agent"],
                    "exec_mode": tr["exec_mode"], "at": tr["at"], "text": txt,
                }
                if tr.get("quotes"):
                    entry["quotes"] = tr["quotes"]
                conv.append(entry)
        quoted_turns = []
        latest_user_turn = next((tr for tr in reversed(raw_turns) if tr.get("role") == "user"), None)
        if latest_user_turn and latest_user_turn.get("quotes"):
            by_round: dict[int, dict[str, dict]] = {}
            for tr in raw_turns:
                rno = int(tr.get("round") or 0)
                if rno >= 1:
                    by_round.setdefault(rno, {})[str(tr.get("role") or "")] = tr
            for q in latest_user_turn["quotes"]:
                qr = int(q.get("round") or 0)
                pair = by_round.get(qr) or {}
                u_txt = str((pair.get("user") or {}).get("text") or "")
                a_txt = str((pair.get("assistant") or {}).get("text") or "")
                if len(u_txt) > older_limit:
                    u_txt = u_txt[:older_limit] + "\n…（已截断）"
                if len(a_txt) > recent_limit:
                    a_txt = a_txt[:recent_limit] + "\n…（已截断）"
                quoted_turns.append({
                    "round": qr,
                    "role": q.get("role") or "assistant",
                    "title": q.get("title") or "",
                    "excerpt": q.get("excerpt") or "",
                    "user_prompt": u_txt,
                    "assistant_reply": a_txt,
                })
        referenced_tasks = []
        try:
            ref_explicit = list(collab.load_stored_task_references(db, c["id"]))
            if latest_user_turn and latest_user_turn.get("referenced_task_ids"):
                ref_explicit.extend(latest_user_turn["referenced_task_ids"])
            ref_text_parts = [str(c["body"] or "")]
            if latest_user_turn and latest_user_turn.get("text"):
                ref_text_parts.append(str(latest_user_turn["text"]))
            for m_row in routing_material:
                if isinstance(m_row, dict) and m_row.get("body"):
                    ref_text_parts.append(str(m_row["body"]))
            ref_items_all = collab.extract_task_ref_items(
                "\n\n".join(ref_text_parts),
                ref_explicit,
                exclude_task_id=c["id"],
            )
            if ref_items_all:
                referenced_tasks = collab.build_referenced_task_contexts(
                    db,
                    ref_items_all,
                    exclude_task_id=c["id"],
                    current_line=c["line"],
                )
                if referenced_tasks:
                    event(
                        db,
                        c["id"],
                        "context_ref",
                        "已加载 @ 引用任务上下文：" + "、".join(
                            f"{r['ref_tag']} {str(r.get('title') or '')[:22]}" for r in referenced_tasks
                        ),
                    )
        except Exception:
            referenced_tasks = []
        try:
            from . import stream_bus
            stream_bus.start_stage(c["id"], phase=phases[stage], runner=agent)
        except Exception:
            pass
        browser_slot = ""
        browser_pool_root = ""
        try:
            slot_scope = get_browser_slot_scope(db)
            from . import browser_pool
            bp_root = browser_pool.pool_root_for_db(db)
            browser_pool_root = str(bp_root)
            if slot_scope == "shared":
                browser_slot = browser_pool.SHARED_PRIMARY_SLOT
            elif slot_scope != "agent":
                lrow = db.execute("SELECT name FROM lines WHERE id=?", (c["line"],)).fetchone()
                lname = str(lrow["name"] or "") if lrow else ""
                browser_slot = browser_pool.slot_for_line(c["line"], lname, create=True, root=bp_root)["slot"]
        except Exception:
            browser_slot = ""
        try:
            from . import perf_trace
            _round_no_trace = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (c["id"],)).fetchone()[0])
            perf_trace.record_stage_claim(
                db,
                c["id"],
                stage=stage,
                phase=phases[stage],
                runner=agent,
                flow=c["flow"],
                agent_spec=c["agent"],
                reviewer_spec=c["reviewer"],
                exec_mode=task_mode,
                phases=phases,
                round_no=_round_no_trace,
                claim_prep_ms=int((time.monotonic() - _claim_t0) * 1000),
                kb_trace=_kb_trace,
                memory_count=len(memory_trace),
                peer_count=len(peer_contexts),
                route_reason=("dispatch_rule" if route_agent else ("independent_reviewer" if indep_guard else "auto_policy")),
                model_params=raw_task_params,
                queue_wait_ms=_queue_wait_ms,
            )
        except Exception:
            pass
        team_dir_hint = ""
        if c["flow"] != "archive" and not is_direct_proxy and not remote:
            try:
                from . import team
                team_dir_hint = team.build_prompt_directory_hint(db, c["line"])
            except Exception:
                team_dir_hint = ""
        session_plan = None
        try:
            from . import task_sessions
            _cur_round_no = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (c["id"],)).fetchone()[0])
            _known_wd = ""
            if (
                isinstance(proj_ctx, dict)
                and proj_ctx.get("path_exists")
                and proj_ctx.get("root_path")
                and proj_ctx.get("git_mode") in ("serial", "direct")
                and task_mode in ("full", "computer_use")
                and phases[stage] != PLAN_CONFIRM_PHASE
            ):
                _known_wd = str(proj_ctx["root_path"])
            try:
                _wt_row = db.execute("SELECT value FROM meta WHERE key=?", (f"goal_wt_active:{c['id']}",)).fetchone()
                if _wt_row and _wt_row["value"]:
                    _wt_obj = json.loads(_wt_row["value"])
                    _wt_dir = str((_wt_obj or {}).get("worktree") or "").strip()
                    if _wt_dir and task_mode in ("full", "computer_use") and phases[stage] != PLAN_CONFIRM_PHASE:
                        _known_wd = _wt_dir
            except (TypeError, ValueError):
                pass
            session_plan = task_sessions.resolve_session_plan(
                db,
                c["id"],
                runner=agent,
                flow=c["flow"],
                is_review=is_review,
                exec_mode=task_mode,
                plan_readonly=(phases[stage] == PLAN_CONFIRM_PHASE),
                work_dir=_known_wd,
                current_round=_cur_round_no,
                current_stage=stage,
                current_phase=phases[stage],
                current_att_ids=[str(a.get("id") or "") for a in current_turn_atts if isinstance(a, dict) and a.get("id")],
            )
        except Exception:
            session_plan = None
        try:
            from . import bot_hub as _bot_hub_mod
            troubleshooting_policy = str(_bot_hub_mod.get_config(db).get("troubleshooting_policy") or "auto_fix_or_confirm")
        except Exception:
            troubleshooting_policy = "auto_fix_or_confirm"
        try:
            from . import browser_auth as _b_auth_mod
            authorized_local_browser = _b_auth_mod.effective_local_browser_domains(db, c["id"], c["line"])
        except Exception:
            authorized_local_browser = {"line": c["line"], "default_mode": "ask_on_auth_wall", "domains": [], "has_task_grant": False}
        if protected:
            session_plan = None
            if authorization:
                event(db, c["id"], "authorization_used", "本轮明确授权已用于当前执行阶段")
        return {**c, "acceptance_items": additions, "acceptance_version":version.get("version",0),
                "turn_authorization": authorization, "protected_turn": protected,
                "phase":phases[stage],"stage_role":stage_spec["role"] if stage_spec else "","stage_role_label":stage_spec.get("role_label","") if stage_spec else "","stage_duty":stage_spec["duty"] if stage_spec else "","plan_readonly":(phases[stage]==PLAN_CONFIRM_PHASE),"troubleshooting_policy":troubleshooting_policy,"authorized_local_browser":authorized_local_browser,"runner":agent,"available_runners":sorted(available),"prev_runner":prev_runner,"indep_guard":indep_guard,"browser_slot":browser_slot,"browser_pool_root":browser_pool_root,"lease":lease,"notes":notes,"attachments":atts,"current_turn_attachments":current_turn_atts,
                "exec_mode":task_mode,"model_params":raw_task_params,"dispatch_profile":dispatch_profile,"conversation":conv,"quoted_turns":quoted_turns,"referenced_tasks":referenced_tasks,"peer_contexts":peer_contexts,"project_context":proj_ctx,"todolist":cur_todo,"handoff_context":handoff_ctx,"prior_stage_progress":prior_qa,"session_plan":session_plan,"team_directory_hint":team_dir_hint,
                "direct_proxy":bool(is_direct_proxy),"direct_projects_index":direct_projects_index,"shadow_steps":(not disable_shadow),
                **({"_mcp_isolate":False} if is_direct_proxy else {}),
                "shared":[CATALOG[k["key"].split(":")[-1]] for k in shared],
                "materials":material,"previous":rows(db,"SELECT stage,output FROM steps WHERE task=? AND stage<? ORDER BY stage",(c["id"],stage))}
    return None


BROWSER_SLOT_SCOPE_KEY = "browser:slot_scope"
BROWSER_SLOT_SCOPES = ("shared", "line", "agent")
DEFAULT_BROWSER_SLOT_SCOPE = "shared"


def get_browser_slot_scope(db) -> str:
    """Return active browser slot isolation policy ('shared' default for right-panel embedded Chromium, or 'line' / 'agent')."""
    row = db.execute("SELECT value FROM meta WHERE key=?", (BROWSER_SLOT_SCOPE_KEY,)).fetchone()
    raw = str(row["value"] or "").strip().lower() if row else ""
    return raw if raw in BROWSER_SLOT_SCOPES else DEFAULT_BROWSER_SLOT_SCOPE


def set_browser_slot_scope(db, scope: str) -> str:
    clean = str(scope or "").strip().lower()
    if clean not in BROWSER_SLOT_SCOPES:
        raise Problem("不支持的浏览器模式（仅支持 shared / line / agent）", 400)
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (BROWSER_SLOT_SCOPE_KEY, clean))
    return clean


_TAKEOVER_GATE_RE = re.compile(
    r"/sorry/index|recaptcha|hcaptcha|turnstile|人机验证|滑块验证|安全验证|扫码登录|2fa|验证码|实时接管|\[need_takeover",
    re.IGNORECASE,
)
_TAKEOVER_HALT_RE = re.compile(
    r"已立即停止|已停止|暂无法获取|无法继续|无法获取|无法完成|已暂停|需要人工|请先完成|请在\s*veeco|完成验证|完成登录|解除验证|防绕过|\[need_takeover",
    re.IGNORECASE,
)


def detect_browser_takeover_output(output: str, runner: str = "", default_slot: str = "") -> dict | None:
    """Detect whether an intermediate worker output halted due to a browser CAPTCHA/login gate."""
    txt = str(output or "").strip()
    if not txt:
        return None
    if not _TAKEOVER_GATE_RE.search(txt) or not _TAKEOVER_HALT_RE.search(txt):
        return None
    if len(txt) > 1500:
        head = txt[:900]
        if "[need_takeover" not in head.lower() and not _TAKEOVER_HALT_RE.search(head):
            return None
    low = txt.lower()
    slot = ""
    m_line = re.search(r"\b(line_[a-z0-9][a-z0-9_-]{0,25})\b", low)
    if m_line:
        slot = m_line.group(1)
    if not slot:
        m_cmd = re.search(r"apliot-browser\s+(?:ensure|group-open|goto|visible|headless)\s+([a-z0-9_-]{2,32})\b", low)
        if m_cmd:
            slot = m_cmd.group(1)
    if not slot:
        for cand in ("antigravity", "codex", "deepseek", "claude", "shared"):
            if cand in low:
                slot = cand
                break
    if not slot and default_slot:
        slot = str(default_slot).strip().lower()
    if not slot:
        norm_runner = str(runner or "").strip().lower()
        slot = norm_runner if norm_runner in ("antigravity", "codex", "deepseek", "claude") else "shared"
    return {"slot": slot, "reason": txt[:300]}


_PERMANENT_ERROR_RE = re.compile(
    r"authentication required|please run ['\"]?[^'\"]*login|not logged in|login required|"
    r"invalid[_ ]?api[_ ]?key|incorrect api key|missing api key|api[_ ]?key.*(?:missing|invalid|required)|"
    r"unauthorized|forbidden|\(401\)|\(403\)|http (?:401|403)|accessdenied|"
    r"credential.*expir|token.*expir|workspace trust required|do you trust the contents|pass --trust|"
    r"permission denied|operation not permitted|eacces|eperm|sandbox.*denied|interactive.*required|"
    r"insufficient_quota|billing_hard_limit|credit balance is too low|out of credits|"
    r"command not found|no such file or directory|enoent|unknown option|unrecognized option|"
    r"invalid argument|model_not_found|model is not supported|unrecognized key|config invalid|"
    r"context_length_exceeded|maximum context length|prompt is too long|\(400\)|\(404\)|\(422\)|"
    r"http 426|\(426\)|status 426|upgrade required|客户端版本过旧|"
    r"http 421|\(421\)|status 421|subscription[_ ]?(?:has[_ ]?)?expired|订阅(?:已)?到期|订阅(?:已)?过期|套餐(?:已)?到期|套餐(?:已)?过期|提供方接口错误|"
    r"未配置|未检测到|未找到.*(?:cli|命令)|命令未就绪|需要登录|尚未登录|鉴权失败|凭证已过期|余额不足|额度已用尽|配额已耗尽",
    re.I,
)

_TRANSIENT_RETRYABLE_ERROR_RE = re.compile(
    r"etimedout|econnreset|econnrefused|ehostunreach|enetunreach|epipe|eai_again|"
    r"temporary failure in name resolution|getaddrinfo|name or service not known|"
    r"connection (?:reset|refused|aborted|closed)|network is unreachable|remote end closed|"
    r"incomplete read|chunkedencodingerror|broken pipe|ssl.*eof|tls handshake|"
    r"stream.*(?:closed|interrupted|reset|ended prematurely)|timed out|timeout|"
    r"rate[_ -]?limit|too many requests|\(429\)|http 429|status 429|overloaded|server_error|"
    r"bad gateway|service unavailable|gateway timeout|temporarily unavailable|try again later|"
    r"\((?:500|502|503|504|520|522|524)\)|http (?:500|502|503|504)|"
    r"resource temporarily unavailable|"
    r"连接超时|执行超时|网络超时|请求超时|连接中断|连接被重置|网络异常|网络不可达|服务繁忙|请求过于频繁|触发限流|临时不可用",
    re.I,
)

_RATE_LIMIT_RE = re.compile(r"rate[_ -]?limit|too many requests|\(429\)|http 429|status 429|请求过于频繁|触发限流", re.I)
_FAILOVER_ELIGIBLE_RE = re.compile(
    r"rate[_ -]?limit|too many requests|\(429\)|http 429|status 429|overloaded|"
    r"insufficient_quota|billing_hard_limit|credit balance is too low|out of credits|"
    r"service unavailable|\(503\)|http 503|请求过于频繁|触发限流|服务繁忙|余额不足|额度已用尽|配额已耗尽",
    re.I,
)
MAX_STAGE_FAILOVERS = 2


class _SkipFailover(Exception):
    pass


def requires_manual_acp_recovery(error: str) -> bool:
    return str(error or "").startswith((
        "ACP 需人工恢复：", "antigravity (ACP) 未返回文本输出",
        "antigravity (ACP) 执行超时", "antigravity (ACP) 连续",
    ))


def is_failover_eligible_error(error: str) -> bool:
    return not requires_manual_acp_recovery(error) and bool(_FAILOVER_ELIGIBLE_RE.search(str(error or "")))


def is_transient_retryable_error(error: str) -> bool:
    txt = str(error or "").strip()
    if not txt or requires_manual_acp_recovery(txt) or _PERMANENT_ERROR_RE.search(txt):
        return False
    return bool(is_sqlite_busy(txt) or _TRANSIENT_RETRYABLE_ERROR_RE.search(txt))


def get_review_recovery_info(db, tid: str, *, task_row=None, available_runners=None) -> dict | None:
    """Legacy acceptance-only boundary."""
    return get_stage_recovery_info(db, tid, task_row=task_row, available_runners=available_runners, review_only=True)


def get_stage_recovery_info(db, tid: str, *, task_row=None, available_runners=None, review_only=False) -> dict | None:
    """Return safe recovery options for the current blocked stage only."""
    t = dict(task_row) if isinstance(task_row, dict) else None
    if t is None:
        row = db.execute(
            "SELECT t.*, c.flow, c.agent, c.reviewer FROM tasks t JOIN candidates c ON t.id=c.id WHERE t.id=?",
            (tid,),
        ).fetchone()
        if not row:
            return None
        t = dict(row)
    if t.get("status") != "blocked" or t.get("flow") == "archive":
        return None
    if db.execute("SELECT 1 FROM releases WHERE task=?", (tid,)).fetchone():
        return None
    stage = int(t.get("stage") or 0)
    phases = task_phases(db, tid, str(t.get("flow") or "brief"))
    specs = task_stage_specs(db, tid)
    stage_spec = specs[stage] if 0 <= stage < len(specs) else None
    phase_name = phases[stage] if 0 <= stage < len(phases) else ""
    is_review = (stage_spec["role"] == "review") if stage_spec else (phase_name in REVIEW_PHASES)
    if review_only and not is_review:
        return None
    if not 0 <= stage < len(phases):
        return None

    from . import agents as _ag_rr, workflow_hub as _wh_rr
    stage_key = (stage_spec.get("id") if stage_spec else "") or ("review" if is_review else "execute")
    live_stage = _wh_rr.get_stage_runtime(db, stage_key) or {}
    live_guard = live_stage.get("guardrails") if isinstance(live_stage, dict) and isinstance(live_stage.get("guardrails"), dict) else {}
    spec_guard = stage_spec.get("guardrails") if isinstance(stage_spec, dict) and isinstance(stage_spec.get("guardrails"), dict) else {}
    indep_guard = bool(
        is_review and stage > 0
        and (
            live_guard.get("independent_reviewer")
            or spec_guard.get("independent_reviewer")
            or phase_name in ("独立验收", "测试与验收")
        )
    )
    prev_row = db.execute("SELECT agent FROM steps WHERE task=? AND stage=?", (tid, stage - 1)).fetchone() if stage > 0 else None
    prev_runner = str(prev_row["agent"] or "").strip().lower() if prev_row and prev_row["agent"] else ""

    failed_runner = ""
    ov_row = db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{tid}:{stage}",)).fetchone()
    if ov_row and str(ov_row[0] or "").strip():
        failed_runner = str(ov_row[0]).strip().lower()
    if not failed_runner:
        reason_txt = str(t.get("reason") or "")
        m_eng = re.search(r"独立验收引擎（([^）]+)）", reason_txt)
        if m_eng:
            failed_runner = m_eng.group(1).strip().lower()
    if not failed_runner:
        cand_rev = str((t.get("reviewer") if is_review else "") or t.get("agent") or "").strip().lower()
        if cand_rev in _ag_rr.SAFE_LOCAL_REVIEW_RUNNERS:
            failed_runner = cand_rev

    avail_set = {
        str(x).strip().lower()
        for x in (available_runners if available_runners is not None else _ag_rr.available())
    }
    if is_review:
        from . import acceptance
        authors = acceptance.affected_authors(db, tid, phases)
        avail_set = eligible_reviewers(db, avail_set, prev_runner if indep_guard or authors else "") - authors
    mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
    try:
        task_mode = validate_task_exec_mode(mode_row[0] if mode_row else "full")
    except Problem:
        return None
    cu_supported = set(_ag_rr.computer_use_capabilities().get("supported") or ()) if task_mode == "computer_use" else None

    from . import turn_grant
    turn_locked = bool(db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + tid,)).fetchone())
    alt_runners: list[str] = []
    for cand in _ag_rr.SAFE_LOCAL_REVIEW_RUNNERS:
        if turn_locked:
            continue
        if cand not in avail_set:
            continue
        if task_mode == "sandbox" and cand == "gemini":
            continue
        if failed_runner and cand == failed_runner:
            continue
        if indep_guard and prev_runner and cand == prev_runner:
            continue
        if cu_supported is not None and cand not in cu_supported:
            continue
        alt_runners.append(cand)

    return {
        "can_retry_review": is_review,
        "can_retry_stage": True,
        "revision": int(t.get("revision") or 0),
        "stage": stage,
        "phase": phase_name,
        "failed_runner": failed_runner,
        "prev_runner": prev_runner,
        "indep_guard": indep_guard,
        "alternative_runners": alt_runners,
    }


def _retry_backoff_seconds(tries: int, error: str) -> int:
    step = max(0, int(tries or 1) - 1)
    base_unit = 10 if _RATE_LIMIT_RE.search(str(error or "")) else 4
    return min(60, base_unit * (2 ** step) + secrets.randbelow(3))


def finish(db, job, result=None, error=None):
    tid = job["id"]
    t_row = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not t_row:
        raise Problem("任务已删除或领取失效", 409)
    t = dict(t_row)
    if t["status"] != "running" or t["lease"] != job["lease"] or t["expires"] <= now():
        raise Problem("领取已失效",409)
    c = one(db,"SELECT * FROM candidates WHERE id=?", (tid,))
    stage = t["stage"]
    phases = task_phases(db, tid, c["flow"])
    last = stage == len(phases) - 1
    specs = task_stage_specs(db, tid)
    stage_spec = specs[stage] if 0 <= stage < len(specs) else None
    is_review = (stage_spec["role"] == "review") if stage_spec else ((0 <= stage < len(phases)) and (phases[stage] in REVIEW_PHASES))
    from .learning import observe
    from . import task_todolist
    if not (error and is_transient_retryable_error(error) and is_sqlite_busy(error)):
        from . import task_queue as _tq_fin
        _tq_fin.clear_steer_feedback(db, tid)
    if error:
        retryable = is_transient_retryable_error(error)
        if retryable and is_sqlite_busy(error):
            _recover_execution(db, t, "busy")
            return
        observe(db,job,False,error)
        # Runtime quota/rate-limit cooldown & automatic transparent failover before blocking/retrying same dead runner.
        old_runner = str(job.get("runner") or "").strip()
        if is_review and old_runner:
            from . import agents as review_agents, agent_quota
            info = review_agents.classify_provider_error(str(error),runner=old_runner,is_review=True,is_error=True)
            if info or is_failover_eligible_error(error):
                agent_quota.record_engine_cooldown(db,old_runner,seconds=300,
                    reason=(info or {}).get("kind","quota"))
                if (info or {}).get("kind") == "provider_subscription_expired":
                    from . import providers as review_config
                    config = review_config._load_config(db)
                    config.setdefault("cli_health", {}).setdefault(old_runner, {}).update(
                        health_status="auth_required", last_error="subscription expired", last_checked_at=now())
                    review_config._save_config(db, config)
        if not is_review and c["flow"] != "direct" and is_failover_eligible_error(error) and old_runner:
            from . import agent_quota, handoff, providers, smart_routing, task_sessions
            is_hard_exhaust = bool(re.search(
                r"insufficient_quota|billing_hard_limit|credit balance|out of credits|overloaded|额度已用尽|配额已耗尽|余额不足",
                str(error),
                re.I,
            ))
            cd_sec = 300.0 if is_hard_exhaust else 90.0
            agent_quota.record_engine_cooldown(db, old_runner, seconds=cd_sec, reason=error[:160])
            fo_key = f"task_failover_count:{tid}:{stage}"
            fo_row = db.execute("SELECT value FROM meta WHERE key=?", (fo_key,)).fetchone()
            fo_count = int(fo_row[0] or 0) if (fo_row and str(fo_row[0] or "").isdigit()) else 0
            raw_agent_spec = str(c.get("agent") or "auto").strip().lower()
            was_pinned = raw_agent_spec not in ("", "auto") and not raw_agent_spec.startswith("route:")
            if fo_count < MAX_STAGE_FAILOVERS:
                try:
                    t_mode_row = db.execute("SELECT value FROM meta WHERE key=?", (f"task_mode:{tid}",)).fetchone()
                    t_mode = str(t_mode_row[0] or "full") if t_mode_row else "full"
                    pol = providers.resolve_effective_routing_policy(
                        db,
                        agent_spec=str(c.get("agent") or "auto"),
                        text=f"{c.get('title') or ''} {c.get('body') or ''}",
                        flow=c["flow"],
                        has_attachments=bool(job.get("attachments")),
                        task_mode=t_mode,
                    )
                    fb_pref = str(pol.get("executor_fallback") or "").strip()
                    if fb_pref.lower() in ("", "auto", "none"):
                        fb_pref = ""
                    # Honor explicit user runner pin on transient 429 (keep exponential backoff)
                    # unless it is hard quota/overload exhaustion or user configured executor_fallback.
                    if was_pinned and not is_hard_exhaust and not fb_pref:
                        raise _SkipFailover()
                    avail = set(job.get("available_runners") or ())
                    avail.discard(old_runner)
                    avail.discard("local")
                    if t_mode == "computer_use":
                        try:
                            from . import agents as _agents_mod
                            _cu_sup = set(_agents_mod.computer_use_capabilities().get("supported") or ("antigravity",))
                        except Exception:
                            _cu_sup = {"antigravity"}
                        avail = {a for a in avail if a in _cu_sup}
                    # Honor independent reviewer separation (never bounce review onto exec runner)
                    prev_runner = str(job.get("prev_runner") or "").strip()
                    if is_review and job.get("indep_guard", True) and prev_runner:
                        avail.discard(prev_runner)
                    cooled = set(agent_quota.get_active_cooldowns(db).keys())
                    healthy = {a for a in avail if a.lower() not in cooled}
                    cand_pool = healthy or avail
                    if cand_pool:
                        if fb_pref in cand_pool:
                            next_runner = fb_pref
                        else:
                            route_alt = smart_routing.resolve_route(
                                db,
                                text=f"{c.get('title') or ''} {c.get('body') or ''}",
                                flow=c["flow"],
                                stage=stage,
                                stage_kind="review" if is_review else "execute",
                                line=c["line"],
                                pool=cand_pool,
                                has_attachments=bool(job.get("attachments")),
                                task_mode=t_mode,
                                routing_policy={**pol, "mode": "auto"},
                                exclude_runner=prev_runner if is_review else old_runner,
                            )
                            next_runner = str(route_alt.get("agent") or "").strip()
                        if next_runner and next_runner != old_runner:
                            task_sessions.clear_task_sessions(db, tid, lane="review" if is_review else "exec")
                            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (fo_key, str(fo_count + 1)))
                            db.execute(
                                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                                (f"task_runner_override:{tid}:{stage}", next_runner),
                            )
                            db.execute(
                                "UPDATE tasks SET status='queued',lease='',reason=?,wake=?,updated=? WHERE id=?",
                                (f"failover:{old_runner}->{next_runner}", now() + 1, now(), tid),
                            )
                            fo_payload = {"from": old_runner, "to": next_runner, "pinned": was_pinned, "reason": error[:200], "attempt": fo_count + 1}
                            event(db, tid, "failover", pack(fo_payload))
                            try:
                                ctx_note = handoff.build_handoff_context(db, tid, target_agent=next_runner)
                                if ctx_note:
                                    event(db, tid, "material", f"【故障切换交接 {old_runner} → {next_runner}】{ctx_note[:1200]}")
                            except Exception:
                                pass
                            _auto_sync_track(db, "task", tid)
                            emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "queued", "failover": fo_payload})
                            return
                except _SkipFailover:
                    pass
                except Exception:
                    pass
        blocked = is_review or (not retryable) or (t["tries"] >= 3)
        backoff_sec = 0 if blocked else _retry_backoff_seconds(t["tries"], error)
        db.execute("UPDATE tasks SET status=?,lease='',reason=?,wake=?,updated=? WHERE id=?",
                   ("blocked" if blocked else "queued",error[:2000],0 if blocked else now()+backoff_sec,now(),tid))
        event(db,tid,"error",error[:2000])
        task_todolist.on_stage_finished(
            db, tid, stage=stage, phases=phases,
            status="blocked" if blocked else "queued",
            runner=str(job.get("runner") or ""), error=error,
        )
        if blocked and c["goal"]:
            from . import goals_plans
            goals_plans.on_goal_task_blocked(db, tid, error[:300])
        _auto_sync_track(db, "task", tid)
        emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "blocked" if blocked else "queued"})
        return
    output = field(result,"output",100000)
    db.execute("DELETE FROM meta WHERE key IN (?,?)", (f"task_runner_override:{tid}:{stage}", f"task_failover_count:{tid}:{stage}"))
    if isinstance(result, dict) and isinstance(result.get("usage"), dict):
        try:
            from . import usage as usage_mod
            model_name = str(
                result.get("model")
                or (job.get("model_params") or {}).get("model")
                or job.get("runner")
                or ""
            )
            usage_mod.record_usage(
                db,
                task_id=tid,
                line_id=c["line"],
                stage=stage,
                engine=str(job.get("runner") or ""),
                model=model_name,
                usage_data=result.get("usage"),
            )
        except Exception:
            pass
    if isinstance(result, dict) and isinstance(result.get("_session"), dict):
        try:
            from . import task_sessions
            sess_meta = result.get("_session") or {}
            sp = job.get("session_plan") if isinstance(job.get("session_plan"), dict) else {}
            _cur_rno = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0])
            task_sessions.record_session_turn(
                db,
                tid,
                lane=str(sess_meta.get("lane") or sp.get("lane") or ("review" if is_review else "exec")),
                runner=str(sess_meta.get("runner") or job.get("runner") or ""),
                exec_mode=str(sess_meta.get("exec_mode") or job.get("exec_mode") or "full"),
                plan_readonly=bool(sess_meta.get("plan_readonly") if "plan_readonly" in sess_meta else job.get("plan_readonly")),
                work_dir=str(sess_meta.get("work_dir") or sp.get("work_dir") or ""),
                session_id=str(sess_meta.get("session_id") or ""),
                model=str(result.get("model") or sess_meta.get("model") or ""),
                round_no=_cur_rno,
                stage=stage,
                phase=phases[stage] if 0 <= stage < len(phases) else str(job.get("phase") or ""),
                watermark_event_id=int(sp.get("claim_event_id") or 0),
                sent_att_ids=list(sess_meta.get("sent_att_ids") or []),
                usage=result.get("usage") if isinstance(result.get("usage"), dict) else None,
                messages_snapshot=sess_meta.get("messages_snapshot") if isinstance(sess_meta.get("messages_snapshot"), list) else None,
                resumed=bool(sess_meta.get("resumed")),
            )
        except Exception:
            pass
    if not is_review:
        from . import browser_auth, task_queue, team, turn_distill
        pending_b_req = browser_auth.get_pending_auth_request(db, tid)
        if pending_b_req is not None:
            raw_b_q = browser_auth.build_browser_auth_question(
                db,
                task_id=tid,
                line=c["line"],
                url=str(pending_b_req.get("url") or pending_b_req.get("domain") or ""),
                reason=str(pending_b_req.get("reason") or ""),
                stage=stage,
                phase=phases[stage] if 0 <= stage < len(phases) else "",
            )
            clean_out_b = turn_distill.strip_protocol_blocks(output).strip()
            fb_ctx_b = ""
            fb_bul_b: list[str] = []
            if clean_out_b:
                dist_b = turn_distill.distill_turn_output(clean_out_b)
                fb_ctx_b = str(dist_b.get("headline") or "")
                fb_bul_b = list(dist_b.get("bullets") or [])[:3]
            q_b_norm = task_queue._normalize_question_obj(
                raw_b_q,
                asked_by=str(job.get("runner") or ""),
                stage=stage,
                fallback_context=fb_ctx_b,
                fallback_bullets=fb_bul_b,
                fallback_detail=clean_out_b,
                source="browser_auth",
            )
            db.execute("DELETE FROM meta WHERE key=?", (browser_auth.AUTH_REQ_PREFIX + tid,))
            if q_b_norm is not None:
                task_queue.set_pending_question(db, tid, q_b_norm)
                event(db, tid, "agent_question", pack(q_b_norm))
                db.execute(
                    "UPDATE tasks SET status='waiting',lease='',tries=0,reason=?,updated=? WHERE id=?",
                    ("agent_question", now(), tid),
                )
                task_todolist.on_stage_finished(
                    db, tid, stage=stage, phases=phases, status="blocked",
                    runner=str(job.get("runner") or ""),
                )
                _auto_sync_track(db, "task", tid)
                emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "waiting", "reason": "agent_question"})
                return
        peer_req = team.detect_peer_inquiry(output)
        if peer_req is not None:
            try:
                inq = team.create_outbound_inquiry(
                    db,
                    line_id=c["line"],
                    source_task_id=tid,
                    source_task_stage=stage,
                    source_task_title=str(c["title"] or ""),
                    target_capability=peer_req.get("target_capability") or "",
                    target_member_id=peer_req.get("target_member_id") or "",
                    question=peer_req.get("question") or "",
                    context_summary=peer_req.get("context_summary") or "",
                    suggested_options=peer_req.get("suggested_options") or [],
                    urgency=peer_req.get("urgency") or "blocking",
                    timeout_sec=int(peer_req.get("timeout_sec") or 3600),
                )
                task_todolist.on_stage_finished(
                    db, tid, stage=stage, phases=phases, status="blocked",
                    runner=str(job.get("runner") or ""),
                )
                from . import team_client
                team_client.wake_team_sync()
                emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "waiting", "reason": f"peer_inquiry:{inq['id']}"})
                return
            except Problem as pexc:
                # Personal line or invalid target -> safely degrade to local agent_question
                q_fb = {
                    "id": uid(),
                    "kind": "peer_fallback",
                    "question": peer_req.get("question") or "请确认下一步决策",
                    "context": f"跨人询问未外发（{pexc}），已转为本机待拍板。",
                    "options": (peer_req.get("suggested_options") or [])[:4],
                    "allow_freeform": True,
                    "asked_by": str(job.get("runner") or ""),
                    "stage": stage,
                    "source": "peer_fallback",
                    "created": now(),
                }
                task_queue.set_pending_question(db, tid, q_fb)
                event(db, tid, "agent_question", pack(q_fb))
                db.execute(
                    "UPDATE tasks SET status='waiting',lease='',tries=0,reason=?,updated=? WHERE id=?",
                    ("agent_question", now(), tid),
                )
                task_todolist.on_stage_finished(
                    db, tid, stage=stage, phases=phases, status="blocked",
                    runner=str(job.get("runner") or ""),
                )
                _auto_sync_track(db, "task", tid)
                emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "waiting", "reason": "agent_question"})
                return
        q_obj = task_queue.detect_agent_question(
            output,
            asked_by=str(job.get("runner") or ""),
            stage=stage,
        )
        if q_obj is None and isinstance(result, dict) and result.get("requested_questions"):
            q_obj = task_queue.build_tool_questions(
                result.get("requested_questions"),
                asked_by=str(job.get("runner") or ""),
                stage=stage,
                output=output,
            )
        if q_obj is not None:
            prior_auto = len(_round_preflight_decisions(db, tid))
            verdict_pf = turn_distill.evaluate_question_preflight(
                q_obj,
                task_text=f"{c['title']}\n{c['body']}",
                prior_auto_count=prior_auto,
            )
            q_obj["triage"] = verdict_pf
            if not job.get("protected_turn") and verdict_pf.get("action") == "auto_resolve" and verdict_pf.get("chosen"):
                dec_payload = {
                    "question": str(q_obj.get("question") or "")[:240],
                    "chosen": str(verdict_pf.get("chosen") or "")[:120],
                    "alternatives": list(verdict_pf.get("alternatives") or [])[:3],
                    "category": verdict_pf.get("category") or "implementation",
                    "risk": verdict_pf.get("risk") or "low",
                    "cost": verdict_pf.get("cost") or "low",
                    "reason": verdict_pf.get("reason") or "",
                    "stage": stage,
                    "asked_by": str(job.get("runner") or ""),
                }
                event(db, tid, "preflight_decision", pack(dec_payload))
                event(
                    db,
                    tid,
                    "material",
                    (
                        f"【中枢预检已自动拍板】针对实现层问题「{dec_payload['question'][:140]}」，"
                        f"预检评估为低风险可逆工程决策，已按最优推荐项「{dec_payload['chosen']}」直接推进，"
                        "无需等待人工确认。请直接执行该方案并在最终总结中一句说明（用户如需改用备选方案可在结果卡一键切换）。"
                    ),
                )
                db.execute(
                    "UPDATE tasks SET status='queued',lease='',tries=0,reason='',wake=0,updated=? WHERE id=?",
                    (now(), tid),
                )
                _auto_sync_track(db, "task", tid)
                emit_stream_signal(tid, "stage_done", {"tid": tid, "stage": stage, "status": "queued"})
                return
            if job.get("turn_authorization") and q_obj.get("kind") == "question":
                q_obj["grant_bound"] = True
            task_queue.set_pending_question(db, tid, q_obj)
            event(db, tid, "agent_question", pack(q_obj))
            db.execute(
                "UPDATE tasks SET status='waiting',lease='',tries=0,reason=?,updated=? WHERE id=?",
                ("agent_question", now(), tid),
            )
            task_todolist.on_stage_finished(
                db, tid, stage=stage, phases=phases, status="blocked",
                runner=str(job.get("runner") or ""),
            )
            _auto_sync_track(db, "task", tid)
            emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "waiting", "reason": "agent_question"})
            return
        takeover = detect_browser_takeover_output(output, str(job.get("runner") or ""), default_slot=str(job.get("browser_slot") or ""))
        if takeover is not None:
            blocked_url = ""
            try:
                from . import browser_pool
                blocked_url = browser_pool.get_slot_active_url(takeover["slot"])
            except Exception:
                blocked_url = ""
            blocked_dom = browser_auth.extract_url_domain(blocked_url)
            b_probe = browser_auth.probe_local_browsers() if blocked_dom else {}
            observe(db, job, False, "浏览器触发验证/登录，等待人工接管")
            event(db, tid, "takeover", output[:2000])
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (
                    "takeover:" + tid,
                    json.dumps(
                        {
                            "slot": takeover["slot"],
                            "blocked_url": blocked_url,
                            "blocked_at": now(),
                            "reason": takeover["reason"],
                            **({"local_browser_domain": blocked_dom, "local_browser_name": b_probe.get("primary_browser") or "本地浏览器"} if blocked_dom else {}),
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
            db.execute(
                "UPDATE tasks SET status='blocked',lease='',tries=0,reason=?,updated=? WHERE id=?",
                (output[:2000], now(), tid),
            )
            task_todolist.on_stage_finished(
                db, tid, stage=stage, phases=phases, status="blocked",
                runner=str(job.get("runner") or ""), takeover=True,
            )
            if c["goal"]:
                from . import goals_plans
                goals_plans.on_goal_task_blocked(db, tid, "浏览器触发验证/登录，等待人工接管")
            _auto_sync_track(db, "task", tid)
            emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "blocked", "reason": "takeover"})
            return
    if is_review and "acceptance_version" in job:
        from . import acceptance
        if acceptance.record(db,job,result):
            updated = one(db,"SELECT status FROM tasks WHERE id=?",(tid,))["status"]
            event(db,tid,"verify",output)
            task_todolist.on_stage_finished(db,tid,stage=stage,phases=phases,status=updated,runner=job["runner"])
            _auto_sync_track(db,"task",tid)
            emit_stream_signal(tid,"done",{"tid":tid,"stage":stage,"status":updated})
            return
    if is_review and result.get("pass") is not True:
        # Preserve draft & rejection verdict when halting for user input, instead of retrying blindly.
        from . import workflow_hub
        review_key = (stage_spec.get("id") if stage_spec else "") or "review"
        review_stage = workflow_hub.get_stage_runtime(db, review_key) if c["flow"] != "archive" else {}
        review_guard = review_stage.get("guardrails") if isinstance(review_stage, dict) and isinstance(review_stage.get("guardrails"), dict) else {}
        auto_reject = bool(review_guard.get("auto_reject", True))
        try:
            max_rejects = max(1, min(6, int(review_guard.get("max_reject_loops") or 3)))
        except (TypeError, ValueError):
            max_rejects = 3
        last_reset = db.execute(
            "SELECT id FROM events WHERE task=? AND kind IN ('turn_user','resume','agent_answer','delivered') ORDER BY id DESC LIMIT 1",
            (tid,),
        ).fetchone()
        min_rej_id = int(last_reset["id"]) if last_reset else 0
        failures = db.execute(
            "SELECT count(*) FROM events WHERE task=? AND kind='rejected' AND id>?",
            (tid, min_rej_id),
        ).fetchone()[0] + 1
        will_block = (not auto_reject) or bool(result.get("need_input")) or failures >= max_rejects
        previous = one(db,"SELECT agent FROM steps WHERE task=? AND stage=?",(tid,stage-1))
        observe(db,{**job,"runner":previous["agent"],"stage":stage-1},False,"交付物未通过验收")
        event(db,tid,"rejected",output[:4000])
        if not will_block:
            event(db,tid,"material","验收返工："+output[:2000])
            db.execute("DELETE FROM steps WHERE task=? AND stage>=?",(tid,stage-1))
        else:
            from . import task_queue
            q_rev = task_queue.build_review_block_question(
                output,
                asked_by=str(job.get("runner") or ""),
                stage=stage,
                need_input=bool(result.get("need_input")),
                raw_questions=result.get("questions") if isinstance(result, dict) else None,
            )
            if q_rev:
                task_queue.set_pending_question(db, tid, q_rev)
        db.execute("UPDATE tasks SET status=?,stage=?,lease='',tries=0,reason=?,updated=? WHERE id=?",
                   ("blocked" if will_block else "queued",stage-1,output[:2000],now(),tid))
        task_todolist.on_stage_finished(
            db, tid, stage=stage, phases=phases,
            status="blocked" if will_block else "queued",
            runner=str(job.get("runner") or ""), rejected=True,
        )
        if will_block and c["goal"]:
            from . import goals_plans
            goals_plans.on_goal_task_blocked(db, tid, output[:300])
        _auto_sync_track(db, "task", tid)
        emit_stream_signal(
            tid,
            "done" if will_block else "stage_done",
            {"tid": tid, "stage": stage, "status": "blocked" if will_block else "queued"},
        )
        return
    observe(db,job,True,"阶段结果已接收")
    db.execute("INSERT OR REPLACE INTO steps VALUES(?,?,?,?,?)",(tid,stage,output,job["runner"],now()))
    _save_stage_blocks(db, tid, stage, output)
    phase_name = phases[stage] if 0 <= stage < len(phases) else ""
    if phase_name == PLAN_CONFIRM_PHASE and not last:
        from . import goals_plans
        goals_plans.on_plan_stage_finished(db, tid, output)
        _auto_sync_track(db, "task", tid)
        emit_stream_signal(tid, "done", {"tid": tid, "stage": stage, "status": "waiting", "reason": "plan_confirm"})
        return
    if not last and not is_review and _is_routing_agent(c["agent"]) and (
        (stage_spec and stage_spec.get("role") == "plan") or phase_name in PLANNING_PHASES
    ):
        try:
            from . import providers, smart_routing
            eff_pol = providers.resolve_effective_routing_policy(
                db, agent_spec=c["agent"], text=f"{c['title']}\n{c['body']}", flow=c["flow"],
            )
            if eff_pol.get("kind") == "skill_dispatch" and eff_pol.get("model_pool"):
                directive = smart_routing.parse_thinking_dispatch_directive(output, eff_pol["model_pool"])
                if directive and specs:
                    next_specs = [dict(s) for s in specs]
                    updated_dispatch = {}
                    exec_ent = directive.get("executor")
                    rev_ent = directive.get("reviewer")
                    if isinstance(exec_ent, dict) and exec_ent.get("agent"):
                        for idx_s in range(stage + 1, len(next_specs)):
                            if next_specs[idx_s].get("role") == "execute":
                                next_specs[idx_s]["agent"] = exec_ent["agent"]
                                next_specs[idx_s]["model_params"] = dict(exec_ent.get("model_params") or {})
                                updated_dispatch["executor"] = exec_ent["agent"]
                                updated_dispatch["executor_label"] = exec_ent.get("label") or exec_ent["agent"]
                                break
                    if isinstance(rev_ent, dict) and rev_ent.get("agent"):
                        for idx_s in range(stage + 1, len(next_specs)):
                            if next_specs[idx_s].get("role") == "review":
                                next_specs[idx_s]["agent"] = rev_ent["agent"]
                                next_specs[idx_s]["model_params"] = dict(rev_ent.get("model_params") or {})
                                updated_dispatch["reviewer"] = rev_ent["agent"]
                                updated_dispatch["reviewer_label"] = rev_ent.get("label") or rev_ent["agent"]
                                break
                    if updated_dispatch:
                        db.execute(
                            "INSERT OR REPLACE INTO meta VALUES(?,?)",
                            ("task_stage_specs:" + tid, json.dumps(next_specs, ensure_ascii=False)),
                        )
                        event(
                            db,
                            tid,
                            "dispatch_decision",
                            pack({
                                "profile_id": eff_pol.get("profile_id") or "",
                                "profile_name": eff_pol.get("profile_name") or "",
                                "reason": directive.get("reason") or "",
                                **updated_dispatch,
                            }),
                        )
        except Exception:
            pass
    from . import collab, turn_distill
    skipped_final_review = False
    if (
        not last
        and not is_review
        and isinstance(result, dict)
        and not job.get("protected_turn")
        and result.get("_turn_had_code_changes") is False
        and not result.get("_turn_had_new_artifacts")
        and not c["target"]
        and (stage + 1) == (len(phases) - 1)
    ):
        next_stage_idx = stage + 1
        next_spec = specs[next_stage_idx] if 0 <= next_stage_idx < len(specs) else None
        next_is_rev = (next_spec.get("role") == "review") if isinstance(next_spec, dict) else (phases[next_stage_idx] in REVIEW_PHASES)
        if next_is_rev:
            auto_inf_row = db.execute("SELECT value FROM meta WHERE key=?", ("auto_flow_inferred:" + tid,)).fetchone()
            is_auto_flow_fin = bool(auto_inf_row and auto_inf_row["value"] == "1")
            same_eng_fin = c["reviewer"] in ("auto", c["agent"])
            distinct_next_spec = bool(
                isinstance(next_spec, dict)
                and str(next_spec.get("agent") or "auto") not in ("", "auto", str(job.get("runner") or ""), str(c["agent"] or ""))
            )
            indep_rev_fin = False
            if c["flow"] != "archive":
                try:
                    from . import workflow_hub as _wh_skip
                    rev_key_skip = (next_spec.get("id") if isinstance(next_spec, dict) else "") or "review"
                    rev_rt = _wh_skip.get_stage_runtime(db, rev_key_skip) or {}
                    rev_g = rev_rt.get("guardrails") if isinstance(rev_rt, dict) and isinstance(rev_rt.get("guardrails"), dict) else {}
                    indep_rev_fin = bool(rev_g.get("independent_reviewer"))
                except Exception:
                    indep_rev_fin = False
            if is_auto_flow_fin and same_eng_fin and not distinct_next_spec and not indep_rev_fin:
                from . import task_queue as _tq_skip
                has_pending_q = bool(_tq_skip.list_queue(db, tid))
                last_u_row = db.execute("SELECT id, created FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
                min_u_id = int(last_u_row["id"]) if last_u_row else 0
                min_u_ts = int(last_u_row["created"]) if last_u_row else 0
                v_exp_row = db.execute("SELECT value FROM meta WHERE key=?", ("verify:explicit:" + tid,)).fetchone()
                has_explicit_verify = bool(v_exp_row and str(v_exp_row["value"] or "").isdigit() and int(v_exp_row["value"]) >= min_u_ts)
                ans_ev = db.execute(
                    "SELECT body FROM events WHERE task=? AND kind='agent_answer' AND id>? ORDER BY id DESC LIMIT 1",
                    (tid, min_u_id),
                ).fetchone()
                if not has_pending_q and not has_explicit_verify and ans_ev:
                    ans_parsed = _parse_json_obj(ans_ev["body"])
                    ans_text = str(ans_parsed.get("answer") or "")
                    # Skip redundant same-engine review only when user's Q&A reply did NOT ask to edit/fix code or run formal review
                    asks_code_or_review = bool(re.search(
                        r"(?:继续修复|修改代码|改一下代码|重新实现|补写|补单测|补齐测试|重新验收|做独立验收|帮我验收|验收一下|上线发布|发\s*prod|发布生产)",
                        ans_text,
                        re.I,
                    ))
                    if not asks_code_or_review:
                        event(db, tid, "stage_skip", "本轮问答续办未产生代码改动，已跳过同引擎冗余复核并直接交付")
                        last = True
                        skipped_final_review = True
    if last:
        try:
            from . import browser_auth, tab_bridge
            tab_bridge.revoke_task_grants(db, tid)
            browser_auth.revoke_task_grant(db, tid)
        except Exception:
            pass
        if is_review and stage > 0:
            raw_body = one(db,"SELECT output FROM steps WHERE task=? AND stage=?", (tid,stage-1))["output"]
            draft_row = db.execute("SELECT agent FROM steps WHERE task=? AND stage=?", (tid, stage - 1)).fetchone()
            draft_agent = draft_row["agent"] if draft_row else job["runner"]
            verdict = output
            clean_body = raw_body if c["flow"] == "archive" else (turn_distill.strip_protocol_blocks(raw_body) or raw_body)
            round_blocks = _collect_round_blocks(db, tid, clean_body, draft_stage=stage - 1, review_stage=stage)
        else:
            raw_body = output
            draft_agent = job["runner"]
            verdict = ""
            clean_body = raw_body if c["flow"] in ("archive", "direct") else (turn_distill.strip_protocol_blocks(raw_body) or raw_body)
            round_blocks = _collect_round_blocks(db, tid, clean_body, draft_stage=stage)

        # Unfinished/recommended follow-up Self-Review Gate:
        # Before halting to ask or passively listing open items, self-review whether low-risk
        # reversible high-value items can be executed directly without interrupting the user.
        if not c["target"] and c["flow"] not in ("archive", "direct"):
            try:
                from . import task_queue as tq_check, work_tracks
                if not tq_check.list_queue(db, tid):
                    prior_auto_reviews = sum(
                        1 for d in _round_preflight_decisions(db, tid)
                        if str(d.get("kind") or "") == "track_auto_review"
                    )
                    review = work_tracks.review_unfinished_followup(
                        db,
                        "task",
                        tid,
                        raw_output=raw_body,
                        prior_auto_count=prior_auto_reviews,
                    )
                    if (
                        review.get("can_auto_continue")
                        and review.get("action") == "auto_execute"
                        and review.get("auto_items")
                    ):
                        auto_items = review["auto_items"]
                        prev_head, _, _ = turn_distill._extract_prose_summary_parts(clean_body)
                        dec_payload = {
                            "kind": "track_auto_review",
                            "question": "未竟/建议补充项自审",
                            "chosen": "；".join(str(x.get("title") or "")[:48] for x in auto_items[:2]),
                            "items": [str(x.get("title") or "")[:120] for x in auto_items[:4]],
                            "alternatives": [],
                            "category": "implementation",
                            "risk": "low",
                            "cost": "low",
                            "reason": str(review.get("reason") or "自审判定为低风险可逆补充项，免审批直接续做"),
                            "stage": stage,
                            "asked_by": str(draft_agent or job.get("runner") or ""),
                        }
                        event(db, tid, "preflight_decision", pack(dec_payload))
                        event(
                            db,
                            tid,
                            "material",
                            work_tracks.build_auto_continue_material(
                                auto_items,
                                prev_summary=prev_head or clean_body[:360],
                                skipped_approval=(review.get("approval_items") or []) + (review.get("external_items") or []),
                            ),
                        )
                        next_stage = (stage - 1) if (is_review and stage > 0) else stage
                        db.execute("DELETE FROM steps WHERE task=? AND stage>=?", (tid, next_stage))
                        db.execute(
                            "UPDATE tasks SET status='queued',stage=?,lease='',tries=0,reason='',wake=0,updated=? WHERE id=?",
                            (next_stage, now(), tid),
                        )
                        _auto_sync_track(db, "task", tid)
                        emit_stream_signal(tid, "stage_done", {"tid": tid, "stage": stage, "status": "queued"})
                        return
            except Exception:
                pass

        distill_meta = turn_distill.distill_turn_output(
            raw_body,
            flow=c["flow"],
            auto_decisions=_round_preflight_decisions(db, tid),
        )
        body = clean_body
        checksum = digest(body)
        if c["target"]:
            db.execute("INSERT OR REPLACE INTO releases(task,target,body,hash,state) VALUES(?,?,?,?,'ready')",(tid,c["target"],body,checksum))
            _record_assistant_turn(db, tid, body, verdict, draft_agent, now(), blocks=round_blocks, distill_meta=distill_meta)
            db.execute("UPDATE tasks SET status='publishing',stage=stage+1,lease='',tries=0,updated=? WHERE id=?",(now(),tid))
            db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + tid, "takeover:" + tid))
            event(db,tid,"release","阶段验收通过，等待授权目标交付")
            task_todolist.on_stage_finished(
                db, tid, stage=stage, phases=phases, status="publishing",
                runner=str(job.get("runner") or ""), is_last=True,
            )
            if c["flow"] != "quick":
                collab.on_task_finished(db, tid)
            _auto_sync_track(db, "task", tid)
            emit_stream_signal(tid, "stage_done", {"tid": tid, "stage": stage, "status": "publishing"})
            return
        archive(db,tid,body,verdict,"工作台", draft_agent=draft_agent, blocks=round_blocks, distill_meta=distill_meta)
    next_stage_val = len(phases) if (last and skipped_final_review) else (stage + 1)
    db.execute("UPDATE tasks SET status=?,stage=?,tries=0,lease='',reason='',wake=0,updated=? WHERE id=?",
               ("done" if last else "queued", next_stage_val, now(), tid))
    if last:
        db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + tid, "takeover:" + tid))
    emit_stream_signal(tid, "done" if last else "stage_done", {"tid": tid, "stage": stage, "status": "done" if last else "queued"})
    task_todolist.on_stage_finished(
        db, tid, stage=stage, phases=phases,
        status="done" if last else "queued",
        runner=str(job.get("runner") or ""), is_last=last,
    )
    from . import task_queue as tq_mod
    tq_mod.mark_active_merged_items_done(db, tid, stage_idx=stage, is_last=last)

    def _collect_q_payload(q_list: list[dict]) -> tuple[str, list[str], list[str]]:
        text_out = "\n\n".join(str(x.get("text") or "").strip() for x in q_list if str(x.get("text") or "").strip())
        atts_out: list[str] = []
        seen_a: set[str] = set()
        qids: list[str] = []
        for x in q_list:
            qid = str(x.get("id") or "").strip()
            if qid:
                qids.append(qid)
            for aid in (x.get("attachment_ids") or []):
                s_aid = str(aid or "").strip()
                if s_aid and s_aid not in seen_a:
                    seen_a.add(s_aid)
                    atts_out.append(s_aid)
        return text_out, atts_out, qids

    if last:
        queued_items = tq_mod.pop_all_queued(db, tid)
        if queued_items:
            combined_q, queued_att_ids, q_ids = _collect_q_payload(queued_items)
            if combined_q or queued_att_ids:
                eff_q_text = combined_q or "结合附带文件与图片继续处理"
                cont_payload = {"prompt": eff_q_text}
                if queued_att_ids:
                    cont_payload["attachment_ids"] = queued_att_ids
                cont_res = continue_task(db, tid, cont_payload)
                tq_mod.mark_merged_items_by_queue_ids(
                    db,
                    tid,
                    q_ids,
                    "running",
                    stage_idx=len(phases),
                    round_num=int((cont_res or {}).get("round") or 2),
                )
                return
    else:
        next_stage = stage + 1
        next_is_review = bool(
            next_stage < len(phases)
            and (
                (next_stage < len(specs) and specs[next_stage].get("role") == "review")
                or phases[next_stage] in REVIEW_PHASES
            )
        )
        if not next_is_review:
            # Planning -> Design / Coding: inject co_design & mid_exec items immediately into next stage; hold tail_followup
            consumed_q, _kept_q = tq_mod.pop_selected_queued(
                db, tid, lambda it: str(it.get("integration_mode") or "").lower() != "tail_followup"
            )
            if consumed_q:
                combined_q, queued_att_ids, q_ids = _collect_q_payload(consumed_q)
                if combined_q or queued_att_ids:
                    eff_q_text = combined_q or "结合附带文件与图片继续处理"
                    added_q_atts = []
                    if queued_att_ids:
                        from . import uploads
                        added_q_atts = uploads.append_attachments(db, tid, c["line"], queued_att_ids)
                    ev_id = event(db, tid, "material", "运行中追加指令：\n" + eff_q_text[:4000])
                    if added_q_atts and ev_id:
                        from . import uploads
                        uploads.bind_message_attachments(db, "event_attachments", ev_id, added_q_atts)
                    _promote_supplement_and_escalate(db, tid, eff_q_text, source="queued_followup")
                    tq_mod.mark_merged_items_by_queue_ids(db, tid, q_ids, "running", stage_idx=next_stage)
        else:
            # Execute -> Review boundary:
            # 1) Manual user queue messages (no integration_mode) preserve direct stage material injection.
            # 2) Auto-merged mid_exec/co_design items trigger 1 concise coding supplement pass BEFORE review
            #    so acceptance verifies A + B together.
            # 3) tail_followup items stay safely queued until review finishes, then trigger Round 2.
            rnd_cnt = db.execute("SELECT COUNT(*) AS c FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()
            cur_rnd = max(1, int((rnd_cnt["c"] if rnd_cnt else 1) or 1))
            mid_flag_key = f"task_mid_exec_done:{tid}:{cur_rnd}:{stage}"
            already_mid = db.execute("SELECT 1 FROM meta WHERE key=?", (mid_flag_key,)).fetchone()
            mid_q: list[dict] = []
            if not already_mid:
                mid_q, _kept_q = tq_mod.pop_selected_queued(
                    db,
                    tid,
                    lambda it: str(it.get("integration_mode") or "").lower() in ("mid_exec", "co_design"),
                )
            manual_q, _kept_q2 = tq_mod.pop_selected_queued(
                db,
                tid,
                lambda it: not str(it.get("integration_mode") or "").strip(),
            )
            if mid_q:
                combined_q, queued_att_ids, q_ids = _collect_q_payload(mid_q + manual_q)
                if combined_q or queued_att_ids:
                    eff_q_text = combined_q or "结合附带文件与图片继续处理"
                    added_q_atts = []
                    if queued_att_ids:
                        from . import uploads
                        added_q_atts = uploads.append_attachments(db, tid, c["line"], queued_att_ids)
                    ev_id = event(
                        db,
                        tid,
                        "material",
                        "研发中段追加要求（请顺手合并改完后再统一进入验收）：\n" + eff_q_text[:4000],
                    )
                    if added_q_atts and ev_id:
                        from . import uploads
                        uploads.bind_message_attachments(db, "event_attachments", ev_id, added_q_atts)
                    esc_mid = maybe_escalate_task_to_build(db, tid, eff_q_text, source="queued_followup")
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (mid_flag_key, "1"))
                    if esc_mid:
                        tq_mod.mark_merged_items_by_queue_ids(db, tid, q_ids, "running", stage_idx=next_stage)
                    else:
                        db.execute("UPDATE tasks SET status='queued', stage=?, updated=? WHERE id=?", (stage, now(), tid))
                        tq_mod.mark_merged_items_by_queue_ids(db, tid, q_ids, "running", stage_idx=stage)
            elif manual_q:
                combined_q, queued_att_ids, q_ids = _collect_q_payload(manual_q)
                if combined_q or queued_att_ids:
                    eff_q_text = combined_q or "结合附带文件与图片继续处理"
                    added_q_atts = []
                    if queued_att_ids:
                        from . import uploads
                        added_q_atts = uploads.append_attachments(db, tid, c["line"], queued_att_ids)
                    ev_id = event(db, tid, "material", "运行中追加指令：\n" + eff_q_text[:4000])
                    if added_q_atts and ev_id:
                        from . import uploads
                        uploads.bind_message_attachments(db, "event_attachments", ev_id, added_q_atts)
                    _promote_supplement_and_escalate(db, tid, eff_q_text, source="queued_followup")
                    tq_mod.mark_merged_items_by_queue_ids(db, tid, q_ids, "running", stage_idx=next_stage)
    if c["flow"] != "quick":
        if last:
            collab.on_task_finished(db, tid)
        else:
            collab.upsert_context_card(db, tid)
    if last and c["goal"] and not job.get("_defer_goal_advance"):
        from . import goals_plans
        goals_plans.on_goal_task_finished(db, tid)
    if last:
        try:
            from . import team
            team.on_delegated_task_finished(db, tid)
        except Exception:
            pass
        _auto_sync_track(db, "task", tid)


def finalize_preserved_draft(db, tid: str, *, accept_note: str = "") -> dict:
    """Accept the preserved draft stage and complete delivery without re-running rework or review."""
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    from . import task_queue as _tq_fd
    _tq_fd.clear_steer_feedback(db, tid)
    c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
    phases = task_phases(db, tid, c["flow"])
    specs = task_stage_specs(db, tid)
    last_idx = max(0, len(phases) - 1)
    last_is_review = (
        (specs[last_idx].get("role") == "review")
        if (0 <= last_idx < len(specs))
        else (phases[last_idx] in REVIEW_PHASES if phases else False)
    )
    if last_is_review and last_idx > 0:
        draft_row = db.execute(
            "SELECT stage, output, agent FROM steps WHERE task=? AND stage<? ORDER BY stage DESC LIMIT 1",
            (tid, last_idx),
        ).fetchone()
    else:
        draft_row = db.execute(
            "SELECT stage, output, agent FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1",
            (tid,),
        ).fetchone()
    if not draft_row or not str(draft_row["output"] or "").strip():
        try:
            from . import browser_auth, tab_bridge
            tab_bridge.revoke_task_grants(db, tid)
            browser_auth.revoke_task_grant(db, tid)
        except Exception:
            pass
        note_txt = str(accept_note or "").strip()[:200]
        reason = f"已按用户确认保留当前状态，暂不继续修改（{note_txt}）" if note_txt else "已按用户确认保留当前状态，暂不继续修改"
        db.execute(
            "UPDATE tasks SET status='blocked', lease='', reason=?, wake=0, updated=? WHERE id=?",
            (reason, now(), tid),
        )
        _auto_sync_track(db, "task", tid)
        return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))

    from . import collab, task_todolist, turn_distill
    try:
        from . import browser_auth, tab_bridge
        tab_bridge.revoke_task_grants(db, tid)
        browser_auth.revoke_task_grant(db, tid)
    except Exception:
        pass

    draft_stage = int(draft_row["stage"])
    raw_body = str(draft_row["output"] or "")
    draft_agent = str(draft_row["agent"] or c["agent"] or "")
    clean_body = raw_body if c["flow"] == "archive" else (turn_distill.strip_protocol_blocks(raw_body) or raw_body)
    round_blocks = _collect_round_blocks(db, tid, clean_body, draft_stage=draft_stage)
    distill_meta = turn_distill.distill_turn_output(
        raw_body,
        flow=c["flow"],
        auto_decisions=_round_preflight_decisions(db, tid),
    )
    note_clean = str(accept_note or "").strip().replace("\n", " ")[:200]
    verdict = (
        f"用户已确认保留当前结果，暂不继续修改（{note_clean}），已直接采纳第 {draft_stage + 1} 阶段产物交付。"
        if note_clean
        else f"用户已确认保留当前结果，暂不继续修改，已直接采纳第 {draft_stage + 1} 阶段产物交付。"
    )
    done_stage = max(len(phases), int(t["stage"] or 0) + 1)
    checksum = digest(clean_body)

    if c["target"]:
        db.execute(
            "INSERT OR REPLACE INTO releases(task,target,body,hash,state) VALUES(?,?,?,?,'ready')",
            (tid, c["target"], clean_body, checksum),
        )
        _record_assistant_turn(db, tid, clean_body, verdict, draft_agent, now(), blocks=round_blocks, distill_meta=distill_meta)
        db.execute(
            "UPDATE tasks SET status='publishing', stage=?, lease='', tries=0, reason='', wake=0, revision=revision+1, updated=? WHERE id=?",
            (done_stage, now(), tid),
        )
        db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + tid, "takeover:" + tid))
        event(db, tid, "release", "用户已确认保留当前结果，等待授权目标交付")
        task_todolist.on_stage_finished(
            db, tid, stage=last_idx, phases=phases, status="publishing",
            runner=draft_agent, is_last=True,
        )
        if c["flow"] != "quick":
            collab.on_task_finished(db, tid)
        _auto_sync_track(db, "task", tid)
        return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))

    archive(db, tid, clean_body, verdict, "工作台", draft_agent=draft_agent, blocks=round_blocks, distill_meta=distill_meta)
    db.execute(
        "UPDATE tasks SET status='done', stage=?, tries=0, lease='', reason='', wake=0, revision=revision+1, updated=? WHERE id=?",
        (done_stage, now(), tid),
    )
    db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + tid, "takeover:" + tid))
    emit_stream_signal(tid, "done", {"tid": tid, "stage": last_idx, "status": "done"})
    task_todolist.on_stage_finished(
        db, tid, stage=last_idx, phases=phases, status="done",
        runner=draft_agent, is_last=True,
    )
    if c["flow"] != "quick":
        collab.on_task_finished(db, tid)
    if c["goal"]:
        from . import goals_plans
        goals_plans.on_goal_task_finished(db, tid)
    _auto_sync_track(db, "task", tid)
    return one(db, "SELECT * FROM tasks WHERE id=?", (tid,))


def archive(db,tid,body,verdict,target_name, *, draft_agent="", blocks: list[dict] | None = None, distill_meta: dict | None = None):
    checksum = digest(body)
    stamp = now()
    c = one(db,"SELECT line,title,agent,flow FROM candidates WHERE id=?", (tid,))
    db.execute("INSERT OR REPLACE INTO deliveries VALUES(?,?,?,?)",(tid,body,checksum,stamp))
    if digest(one(db,"SELECT body FROM deliveries WHERE task=?", (tid,))["body"]) != checksum:
        raise Problem("交付回读失败",500)
    _record_assistant_turn(db, tid, body, verdict, draft_agent or c["agent"], stamp, blocks=blocks, distill_meta=distill_meta)
    if not (c["flow"] in ("quick", "direct") and not verdict):
        phases=rows(db,"SELECT stage,agent FROM steps WHERE task=? ORDER BY stage",(tid,))
        issues=rows(db,"SELECT body FROM events WHERE task=? AND kind IN ('error','rejected','verify') ORDER BY id DESC LIMIT 3",(tid,))
        trail="阶段执行者："+"、".join(str(p["stage"]+1)+" "+p["agent"] for p in phases)
        lessons="\n执行中遇到："+"；".join(x["body"][:240] for x in issues) if issues else ""
        note=c["title"]+"\n"+verdict[:2400]+"\n"+trail+lessons
        note_id = uid()
        db.execute("INSERT INTO notes VALUES(?,?,?,?,?)",(note_id,c["line"],tid,note,now()))
        db.execute("""INSERT INTO knowledge_exports(source,note)
                      SELECT id,? FROM knowledge_sources WHERE line=? AND enabled=1 AND writable=1""",
                   (note_id,c["line"]))
        db.execute("""UPDATE knowledge_sources SET due=0 WHERE line=? AND enabled=1 AND writable=1 AND lease=''""",
                   (c["line"],))
    if one(db,"SELECT share FROM lines WHERE id=?",(c["line"],))["share"]:
        db.execute("INSERT OR IGNORE INTO meta VALUES(?,?)",("shared:"+c["line"]+":verify","1"))
    from .learning import settle_tip
    settle_tip(db,tid)
    event(db,tid,"delivered",target_name+"已交付 · SHA-256 "+checksum)
