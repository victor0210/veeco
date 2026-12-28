"""Codex CLI + DeepSeek Agent Core with scoped MCP tools and SQLite conversation history."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time

from . import agy_core, providers
from .deepseek_bridge import (
    DEEPSEEK_DEFAULT_BASE,
    DEEPSEEK_MODELS,
    DeepSeekResponsesBridge,
    call_deepseek_chat,
)
from .mcp_server import ScopedToolbox, extract_weekly_clues
from .store import (
    Problem,
    Store,
    derive_task_title,
    field,
    is_manual_title,
    is_minor_followup_prompt,
    is_trivial_title,
    now,
    one,
    pack,
    rows,
    save_line_last_exec,
    uid,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_threads(
 id TEXT PRIMARY KEY, line TEXT NOT NULL DEFAULT '', title TEXT NOT NULL,
 model TEXT NOT NULL DEFAULT 'deepseek-chat', runtime TEXT NOT NULL DEFAULT 'auto',
 created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS agent_messages(
 id TEXT PRIMARY KEY, thread TEXT NOT NULL REFERENCES agent_threads ON DELETE CASCADE,
 role TEXT NOT NULL, content TEXT NOT NULL, runtime TEXT NOT NULL DEFAULT '',
 model TEXT NOT NULL DEFAULT '', tools TEXT NOT NULL DEFAULT '[]',
 cards TEXT NOT NULL DEFAULT '[]', created INTEGER NOT NULL);
"""

_CONFIRM_INTENT_RE = re.compile(r"(?:同意|确认派工|立即派工|帮我确认|直接确认|确认生成|确认录入|通过任务|\bapprove\b|\bconfirm\b)", re.I)
_DRAFT_INTENT_RE = re.compile(r"(?:交办|起草|新建|创建|帮我建|帮我整理|写成|整理成|归档|调研|草拟|\bdraft\b|\bcreate\s+task\b)", re.I)
_BLOCKED_INTENT_RE = re.compile(r"(?:例外|阻塞|异常|卡住|回执|失败|\bblocked\b)", re.I)
_ACTIVE_INTENT_RE = re.compile(r"(?:进度|进行中|执行中|跑得怎么样|运行中|\brunning\b|\bactive\b)", re.I)
_DONE_INTENT_RE = re.compile(r"(?:交付|报告|结果|已完成|产物|\bdone\b|\bdeliverable\b)", re.I)
_KNOWLEDGE_INTENT_RE = re.compile(r"(?:知识|经验|手册|规范|检查项|反馈|\bknowledge\b)", re.I)
_KB_CONNECT_INTENT_RE = re.compile(
    r"(?:(?:接入|集成|绑定|挂载|关联|导入|同步|连接|添加).{0,24}(?:知识库|知识源|文档|飞书|钉钉|notion|confluence|语雀|网页|本地|目录|vault|markdown|\.md|https?://))"
    r"|(?:(?:飞书|钉钉|notion|confluence|语雀|https?://[^\s]+).{0,24}(?:知识库|知识源|文档|接入|集成|挂载|绑定|同步|只读|回写))",
    re.I,
)
_GOAL_INTENT_RE = re.compile(
    r"(?:(?:设定|设置|新建|创建|立项|新增|制定|定一个?).{0,10}(?:长期)?目标)|(?:目标立项|拆解里程碑|\bcreate\s+goal\b|\bset\s+goal\b)",
    re.I,
)
_SCHEDULE_INTENT_RE = re.compile(
    r"(?:(?:设置|创建|新建|加一个?|安排).{0,8}(?:定时|定期|周期|循环|提醒))|(?:(?:每天|每日|每周|每星期|每月|每(?:隔)?\s*\d+\s*小时|工作日|周一到周五).{1,36}(?:执行|汇总|发|查|巡检|生成|提醒|同步|跑|报告|复盘))",
    re.I,
)
_SCHEDULE_LIST_INTENT_RE = re.compile(
    r"(?:(?:查看|看看|列出|有哪些|管理|当前|现有|查一下).{0,8}(?:定时任务|定时计划|周期任务))|(?:^(?:定时任务|我的定时任务)[？?]*$)",
    re.I,
)
_PAGE_CONTEXT_HINTS = {
    "knowledge": "当前位于「知识库」视图：优先引导用户以对话方式集成、探测、调整或检索各类异构知识源（调用 propose_knowledge_source / search_knowledge），同时完全支持跨页面直接创建任务、设定目标或安排定时任务。",
    "projects": "当前位于「长期目标」视图：优先引导立项与里程碑拆解（调用 propose_goal），同时完全支持直接接入知识源、创建定时任务或起草待确认任务。",
    "schedules": "当前位于「定时任务」视图：优先引导解析周期并生成定时任务提案（调用 propose_schedule），同时完全支持直接设定目标、接入知识源或起草待确认任务。",
    "skills": "当前位于「Skills」视图：可协助讨论技能组合，同时完全支持直接起草任务、接入知识源、设定目标或创建定时任务。",
    "workflow": "当前位于「流程编排」视图：可协助编排流程或跨页面起草任务、设定目标、接入知识源与定时任务。",
    "agent": "当前位于「Agent 工作台」主对话视图：用户可直接在一个会话内完成任务交办、目标立项、定时任务创建与知识库集成，全部走统一结构化确认卡。",
    "bot": "当前位于「Veeco Bot」第一层总代理对话视图：你负责帮用户管理全局上下文（站内任务、未竟雷达、飞书消息与 Team 协作），按用户配置的策略插槽降噪并优先给出简洁判断；讨论、提问、核查和附件阅读在当前对话回答。仅明确交办时起草待确认任务。",
}
_ENGINE_INTENT_RE = re.compile(r"(?:引擎|codex|deepseek|模型|就绪|配置|\bengine\b)", re.I)
_COMPUTER_USE_INTENT_RE = re.compile(r"(?:computer[-_\s]?use|操作电脑|控制电脑|授权.*?电脑|桌面操作|使用我的电脑|操控电脑)", re.I)
_COMPUTER_USE_QUERY_RE = re.compile(r"(?:哪些|哪个|支不支持|支持情况|能支持|能不能|支持吗|可用吗|怎么用)", re.I)


def codex_executable() -> str | None:
    """Detect codex CLI binary without trusting or modifying user auth files."""
    custom = (os.getenv("APLIOT_CODEX_BIN") or "").strip()
    if custom:
        found = shutil.which(custom)
        if found:
            return found
        return custom if Path(custom).is_file() and os.access(custom, os.X_OK) else None
    return shutil.which("codex")


def agent_status(db, store_root: Path | str | None = None, *, prov_state: dict | None = None) -> dict:
    """Report honest readiness state separately from runtime execution and live verification."""
    codex_bin = codex_executable()
    prov_summary = prov_state if isinstance(prov_state, dict) else providers.list_providers(db, store_root)
    active_prov = providers.resolve_active_provider(db, store_root)
    active_is_local = bool(active_prov and providers.is_local_provider(active_prov))
    has_enabled_agent = bool(prov_summary.get("enabled_cli_agents") or prov_summary.get("enabled_custom_agents"))
    default_engine = prov_summary.get("default_engine") or {}
    ds_entry = next((p for p in prov_summary["items"] if p["id"] == "deepseek"), None)
    key_ok = bool((os.getenv("DEEPSEEK_API_KEY") or "").strip()) or bool(ds_entry and ds_entry.get("key_configured"))
    mode = (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower()
    if mode == "local":
        preferred = "local-deterministic"
    elif mode == "deepseek-direct" and key_ok:
        preferred = "deepseek-direct"
    elif mode == "codex-deepseek" and codex_bin and key_ok:
        preferred = "codex-deepseek"
    elif active_prov and active_prov["id"] != "deepseek" and not (active_is_local and has_enabled_agent):
        preferred = "provider-direct"
    elif codex_bin and key_ok:
        preferred = "codex-deepseek"
    elif key_ok:
        preferred = "deepseek-direct"
    else:
        preferred = "local-deterministic"
    from .store import meta_prefix_rows
    verified_rows = meta_prefix_rows(db, "agent_verified:")
    verified = {
        r["key"].removeprefix("agent_verified:"): int(r["value"])
        for r in verified_rows
        if str(r["value"]).isdigit()
    }
    if preferred == "provider-direct" and active_prov:
        default_model = active_prov["model"]
        models = list(active_prov["models"])
        active_label = active_prov["label"]
    else:
        default_model = (os.getenv("APLIOT_DEEPSEEK_MODEL") or "deepseek-chat").strip()
        if default_model not in DEEPSEEK_MODELS:
            default_model = "deepseek-chat"
        models = list(DEEPSEEK_MODELS)
        active_label = "DeepSeek" if preferred in ("codex-deepseek", "deepseek-direct") else "本地确定性编排"
    return {
        "codex_cli_detected": bool(codex_bin),
        "deepseek_key_configured": key_ok,
        "deepseek_base_url": (os.getenv("DEEPSEEK_BASE_URL") or DEEPSEEK_DEFAULT_BASE).strip().rstrip("/"),
        "configured_mode": mode,
        "preferred_runtime": preferred,
        "active_provider": active_prov["id"] if active_prov else "",
        "active_provider_label": active_label,
        "active_provider_is_local": active_is_local,
        "has_enabled_agent": has_enabled_agent,
        "default_engine": default_engine,
        "provider_protocol": active_prov["protocol"] if active_prov else "",
        "provider_ready": bool(prov_summary["any_ai_ready"]),
        "agent_core": agy_core.core_status(),
        "models": models,
        "default_model": default_model,
        "verified": verified,
        # DeepSeek reachability: a probe or any successful DeepSeek-backed turn.
        "deepseek_verified": max(
            (verified.get(k, 0) for k in ("deepseek-api", "deepseek-direct", "codex-deepseek")), default=0
        ),
        # Codex chain only counts once a real codex-deepseek turn succeeded.
        "codex_verified": verified.get("codex-deepseek", 0),
    }


VERIFY_PAYLOAD = {"messages": [{"role": "user", "content": "ping"}], "max_tokens": 1, "stream": False}


def verify_deepseek(store: Store, *, chat_fn=None) -> dict:
    """Send one synthetic probe (no workspace data) and record API reachability only."""
    caller = chat_fn or call_deepseek_chat
    with store.tx() as db:
        status = agent_status(db)
    if not status["deepseek_key_configured"]:
        raise Problem("未配置 DEEPSEEK_API_KEY 环境变量", 400)
    # Runs outside any SQLite transaction.
    caller({"model": status["default_model"], **VERIFY_PAYLOAD})
    with store.tx() as db:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("agent_verified:deepseek-api", str(now())))
        return agent_status(db)


def _toml_str(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def build_codex_config(bridge_base_url: str, model: str, data_root: Path, line: str) -> str:
    """Render isolated CODEX_HOME config.toml referencing bridge token env and scoped MCP server."""
    import sys

    args = [
        _toml_str("-m"),
        _toml_str("workbench.mcp_server"),
        _toml_str("--data"),
        _toml_str(str(data_root)),
        _toml_str("--line"),
        _toml_str(line or ""),
    ]
    return "\n".join([
        f"model = {_toml_str(model)}",
        'model_provider = "apliot_deepseek"',
        "",
        "[model_providers.apliot_deepseek]",
        'name = "DeepSeek via Apliot Bridge"',
        f"base_url = {_toml_str(bridge_base_url)}",
        'env_key = "APLIOT_BRIDGE_TOKEN"',
        'wire_api = "responses"',
        "",
        "[mcp_servers.apliot]",
        f"command = {_toml_str(sys.executable)}",
        f"args = [{', '.join(args)}]",
        "",
    ])


def _decode_message(row: dict) -> dict:
    item = dict(row)
    for key in ("tools", "cards"):
        try:
            item[key] = json.loads(item.get(key) or "[]")
        except ValueError:
            item[key] = []
    if item.get("role") == "assistant":
        from . import a2ui
        item["blocks"] = a2ui.build_agent_message_blocks(
            str(item.get("content") or ""),
            item.get("tools") if isinstance(item.get("tools"), list) else [],
            item.get("cards") if isinstance(item.get("cards"), list) else [],
        )
    return item


def _load_thread_exec_map(db) -> dict[str, tuple[str, dict]]:
    from .store import meta_prefix_rows

    out: dict[str, tuple[str, dict]] = {}
    for row in meta_prefix_rows(db, "thread_exec:"):
        tid = row["key"].removeprefix("thread_exec:")
        if not tid:
            continue
        try:
            parsed = json.loads(row["value"] or "{}")
        except ValueError:
            parsed = {}
        if isinstance(parsed, dict):
            ea = str(parsed.get("agent") or "").strip().lower()
            ep = providers.compact_model_params(parsed.get("model_params") if isinstance(parsed.get("model_params"), dict) else {})
            out[tid] = (ea, ep)
    return out


def _save_thread_exec(db, thread_id: str, exec_agent: str, model_params: dict | None) -> None:
    clean_agent = str(exec_agent or "").strip().lower()
    compact = providers.compact_model_params(model_params if isinstance(model_params, dict) else {})
    key = "thread_exec:" + thread_id
    if not clean_agent and not compact:
        db.execute("DELETE FROM meta WHERE key=?", (key,))
        return
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (key, json.dumps({"agent": clean_agent, "model_params": compact}, ensure_ascii=False)),
    )


def save_thread_exec(db, thread_id: str, exec_agent: str, model_params: dict | None, model: str | None = None) -> dict:
    tid = str(thread_id or "").strip()
    if not tid:
        raise Problem("缺少会话 ID", 400)
    one(db, "SELECT id FROM agent_threads WHERE id=?", (tid,))
    _save_thread_exec(db, tid, exec_agent, model_params)
    clean_model = str(model or "").strip()
    if clean_model:
        db.execute("UPDATE agent_threads SET model=? WHERE id=?", (clean_model[:80], tid))
    return get_thread(db, tid)


BOT_THREAD_META_PREFIX = "bot:thread:"


def _not_bot_thread_sql(db, alias: str = "agent_threads") -> str:
    clauses = [f"NOT EXISTS (SELECT 1 FROM meta mb WHERE mb.key = '{BOT_THREAD_META_PREFIX}' || {alias}.id)"]
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone():
        clauses.append(f"NOT EXISTS (SELECT 1 FROM bot_matters bm WHERE bm.thread_id = {alias}.id)")
    return " AND ".join(clauses)


def list_threads(db, line: str | None = None) -> list[dict]:
    cols = (
        "agent_threads.*, "
        "COALESCE(CAST(m.value AS INTEGER), 0) AS archived_at, "
        "COALESCE(CAST(mp.value AS INTEGER), 0) AS pinned_at, "
        "(SELECT count(*) FROM agent_messages msg WHERE msg.thread=agent_threads.id) AS msg_count, "
        "COALESCE("
        "(SELECT substr(msg.content, 1, 240) FROM agent_messages msg WHERE msg.thread=agent_threads.id AND msg.role='assistant' AND msg.runtime<>'briefing' AND trim(msg.content)<>'' ORDER BY msg.created DESC, msg.rowid DESC LIMIT 1), "
        "(SELECT substr(msg.content, 1, 240) FROM agent_messages msg WHERE msg.thread=agent_threads.id AND msg.role='user' AND trim(msg.content)<>'' ORDER BY msg.created DESC, msg.rowid DESC LIMIT 1), "
        "(SELECT substr(msg.content, 1, 240) FROM agent_messages msg WHERE msg.thread=agent_threads.id AND trim(msg.content)<>'' ORDER BY msg.created DESC, msg.rowid DESC LIMIT 1), "
        "''"
        ") AS last_excerpt"
    )
    join = "LEFT JOIN meta m ON m.key = 'archive:thread:' || agent_threads.id LEFT JOIN meta mp ON mp.key = 'pin:thread:' || agent_threads.id"
    not_bot = _not_bot_thread_sql(db, "agent_threads")
    order = "ORDER BY CASE WHEN m.value IS NOT NULL THEN 1 ELSE 0 END ASC, agent_threads.updated DESC, agent_threads.rowid DESC LIMIT 80"
    if line is None:
        items = rows(db, f"SELECT {cols} FROM agent_threads {join} WHERE {not_bot} {order}")
    else:
        items = rows(db, f"SELECT {cols} FROM agent_threads {join} WHERE agent_threads.line=? AND {not_bot} {order}", (line,))
    exec_map = _load_thread_exec_map(db)
    for it in items:
        ea, ep = exec_map.get(it["id"], ("", {}))
        it["exec_agent"] = ea
        it["exec_params"] = ep
    return items


def get_thread(db, thread_id: str) -> dict:
    thread = one(db, "SELECT * FROM agent_threads WHERE id=?", (thread_id,))
    arch_row = db.execute("SELECT value FROM meta WHERE key=?", ("archive:thread:" + thread_id,)).fetchone()
    thread["archived_at"] = int(arch_row["value"]) if arch_row and str(arch_row["value"]).isdigit() else 0
    pin_row = db.execute("SELECT value FROM meta WHERE key=?", ("pin:thread:" + thread_id,)).fetchone()
    thread["pinned_at"] = int(pin_row["value"]) if pin_row and str(pin_row["value"]).isdigit() else 0
    ea, ep = _load_thread_exec_map(db).get(thread_id, ("", {}))
    thread["exec_agent"] = ea
    thread["exec_params"] = ep
    msgs = rows(db, "SELECT * FROM agent_messages WHERE thread=? ORDER BY created ASC,rowid ASC", (thread_id,))
    from . import uploads
    msg_att_map = uploads.message_attachments_map(db, "agent_msg_attachments", [m["id"] for m in msgs if m.get("role") == "user"])
    from . import task_receipts
    task_receipts.project(db, msgs)
    decoded = []
    for m in msgs:
        item = _decode_message(m)
        if item.get("role") == "user" and item.get("id") in msg_att_map:
            item["attachments"] = msg_att_map[item["id"]]
        decoded.append(item)
    thread["messages"] = decoded
    return thread


def _initial_briefing(db, line: str) -> tuple[str, list[dict]]:
    cond = "line=?" if line else "1=1"
    tcond = "t.line=?" if line else "1=1"
    args = (line,) if line else ()
    line_label = one(db, "SELECT name FROM lines WHERE id=?", (line,))["name"] if line else "全部组织线"
    cands = rows(
        db,
        f"SELECT id,title,flow FROM candidates WHERE status='pending' AND {cond} AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:candidate:' || candidates.id) ORDER BY created DESC,rowid DESC LIMIT 5",
        args,
    )
    blocked = rows(
        db,
        f"SELECT t.id,c.title FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.status='blocked' AND {tcond} AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:' || t.id) ORDER BY t.updated DESC LIMIT 3",
        args,
    )
    active_n = db.execute(f"SELECT count(*) FROM tasks t WHERE t.status NOT IN ('blocked','done') AND {tcond} AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:' || t.id)", args).fetchone()[0]
    done_n = db.execute(f"SELECT count(*) FROM tasks t WHERE t.status='done' AND {tcond} AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:task:' || t.id)", args).fetchone()[0]

    cards = []
    if blocked:
        cards.append({"kind": "exception", "id": blocked[0]["id"], "note": "需要你核对的例外停靠"})
    if cands:
        cards.append({"kind": "candidate", "id": cands[0]["id"], "note": "当前最优先待确认"})

    lines_txt = [f"当前工作范围：**{line_label}**。"]
    if blocked or cands:
        lines_txt.append(
            f"工作台目前有 **{len(cands)}** 项待确认、**{len(blocked)}** 项例外停靠、**{active_n}** 项推进中、**{done_n}** 项已交付。"
            " 我已把最需要你关注 live 卡片放在下面，你可以直接点按处理，或用自然语言让我起草交办、梳理周报线索、查询知识经验。"
        )
    else:
        lines_txt.append(
            f"工作台目前没有待确认或阻塞事项（进行中 {active_n} · 已交付 {done_n}）。"
            " 你可以直接告诉我你想交办什么任务、贴入一段客户反馈，或让我查看已绑定流程和引擎状态。"
        )
    return "\n\n".join(lines_txt), cards


def create_thread(
    db,
    line: str = "",
    title: str = "今日工作台",
    model: str | None = None,
    store_root: Path | str | None = None,
    include_briefing: bool = True,
) -> dict:
    clean_line = (line or "").strip()
    if clean_line:
        one(db, "SELECT id FROM lines WHERE id=?", (clean_line,))
    status = agent_status(db, store_root)
    chosen_model = (model or status["default_model"] or "deepseek-chat").strip()[:120]
    if status["preferred_runtime"] in ("codex-deepseek", "deepseek-direct") and chosen_model not in DEEPSEEK_MODELS:
        raise Problem("不支持的 DeepSeek 模型")
    if not chosen_model:
        raise Problem("请指定有效的模型名称")
    clean_title = (title or "今日工作台").strip()[:120] or "今日工作台"
    tid = uid()
    stamp = now()
    db.execute(
        "INSERT INTO agent_threads(id,line,title,model,runtime,created,updated) VALUES(?,?,?,?,?,?,?)",
        (tid, clean_line, clean_title, chosen_model, status["preferred_runtime"], stamp, stamp),
    )
    if include_briefing:
        intro_text, intro_cards = _initial_briefing(db, clean_line)
        db.execute(
            "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
            (uid(), tid, "assistant", intro_text, "briefing", chosen_model, "[]", pack(intro_cards), stamp),
        )
    return get_thread(db, tid)


def ensure_thread(db, line: str = "", store_root: Path | str | None = None) -> dict:
    clean_line = (line or "").strip()
    not_bot = _not_bot_thread_sql(db, "agent_threads")
    row = db.execute(
        f"SELECT id FROM agent_threads WHERE line=? AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:thread:' || agent_threads.id) AND {not_bot} ORDER BY updated DESC,rowid DESC LIMIT 1",
        (clean_line,),
    ).fetchone()
    if row:
        return get_thread(db, row["id"])
    return create_thread(db, line=clean_line, store_root=store_root)


def _summarize_tool_result(name: str, result: dict) -> str:
    if "error" in result:
        return str(result["error"])
    if name == "get_workspace_briefing":
        c = result.get("counts") or {}
        return f"待确认 {c.get('pending_candidates',0)} · 例外 {c.get('blocked',0)} · 进行中 {c.get('active',0)} · 已交付 {c.get('done',0)}"
    if name == "list_candidates":
        return f"读取 {len(result.get('candidates') or [])} 条待确认候选"
    if name == "inspect_candidate":
        return f"查看候选「{result.get('title','')}」v{result.get('version',1)}"
    if name == "list_tasks":
        return f"读取 {len(result.get('tasks') or [])} 条任务"
    if name == "inspect_task":
        return f"查看任务「{result.get('title','')}」({result.get('status','')})"
    if name == "search_knowledge":
        return f"命中知识源 {len(result.get('knowledge_sources') or [])} · 经验 {len(result.get('notes') or [])}"
    if name == "list_workflows":
        return f"列出 {len(result.get('workflows') or [])} 个固定流程"
    if name == "list_goals":
        return f"核对 {len(result.get('goals') or [])} 项长期目标与风险"
    if name == "get_today_focus":
        return "汇总今日优先行动清单"
    if name == "draft_candidate":
        return f"已起草待确认候选「{result.get('title','')}」"
    if name == "propose_knowledge_source":
        return f"已生成知识源接入协议「{result.get('name','')}」({result.get('connector','')})"
    if name == "propose_goal":
        return f"已生成目标立项提案「{result.get('title','')}」"
    if name == "propose_schedule":
        return f"已生成定时任务提案「{result.get('title','')}」({result.get('summary','')})"
    if name == "propose_card":
        return f"挂载 {result.get('kind','')} 交互卡"
    return "已完成"


def _format_project_prompt_block(store: Store, line: str, user_text: str = "") -> str:
    clean_line = str(line or "").strip()
    from contextlib import closing
    from . import line_context

    proj = None
    if clean_line:
        with closing(store.connect()) as db:
            proj = line_context.build_prompt_context(db, clean_line, include_excerpts=True)
    if (not proj or not proj.get("root_path")) and user_text:
        mentioned = line_context.detect_mentioned_project_path(user_text)
        if mentioned:
            proj = line_context.build_ad_hoc_prompt_context(mentioned, line_id=clean_line)
    if not proj:
        return ""
    parts = [f"项目上下文（{proj.get('name') or clean_line or '会话指定目录'}）："]
    if proj.get("root_path"):
        branch = f" · 分支 {proj['git_branch']}" if proj.get("git_branch") else ""
        status = "可用" if proj.get("path_exists") else "目录暂不可达"
        parts.append(f"- 本地目录：`{proj['root_path']}`（{status}{branch} · 模式：{proj.get('git_mode', 'direct')}）")
    if proj.get("instructions"):
        parts.append(f"- 项目指令：{proj['instructions'][:1000]}")
    if proj.get("doc_excerpts"):
        doc_lines = []
        for doc in proj["doc_excerpts"][:3]:
            doc_lines.append(f"[{doc['name']} #{doc['hash']}]\n{doc['content'][:1200]}")
        parts.append("- 项目规范摘录：\n" + "\n\n".join(doc_lines))
    return "\n".join(parts) + "\n"


def _format_bound_knowledge_block(store: Store, line: str, user_text: str = "", *, thread_id: str = "") -> str:
    from contextlib import closing
    from . import knowledge

    with closing(store.connect()) as db:
        docs = knowledge.context(db, line, query=user_text, thread_id=thread_id)
    if not docs:
        return ""
    lines_out = ["本会话 / 项目已引用的知识库摘录（仅针对已 @ 引用或项目共享的知识源）："]
    for doc in docs[:3]:
        lines_out.append(f"[{doc['name']} #{str(doc.get('revision') or '')[:8]}]\n{str(doc.get('body') or '')[:1200]}")
    return "\n".join(lines_out) + "\n"


def _system_prompt(
    store: Store,
    line: str,
    user_text: str = "",
    *,
    runtime_label: str = "",
    model_name: str = "",
    page_context: str = "agent",
    thread_id: str = "",
    focused_context: dict | None = None,
    referenced_tasks: list[dict] | None = None,
    allowed_lines: list[str] | set[str] | tuple[str, ...] | None = None,
) -> str:
    brief = ScopedToolbox(store, line=line).call("get_workspace_briefing", {})
    counts = brief["counts"]
    cu = brief.get("computer_use") or {}
    cu_supported = "、".join(cu.get("supported") or []) or "无"
    cu_unsupported = "、".join(k for k, v in (cu.get("engines") or {}).items() if not v.get("supported")) or "deepseek、grokbot、local"
    scope_desc = f"单一组织线 `{line}`（严格隔离，禁止读取或操作其他组织线）" if line else "全部组织线只读总览（起草新任务未指定时默认归入 `personal`）"
    proj_block = _format_project_prompt_block(store, line, user_text=user_text)
    kb_block = _format_bound_knowledge_block(store, line, user_text=user_text, thread_id=thread_id)
    ref_task_block = ""
    if referenced_tasks:
        try:
            from . import collab
            ref_task_block = collab.format_referenced_tasks_prompt_block(referenced_tasks)
        except Exception:
            ref_task_block = ""
    ctx_hint = _PAGE_CONTEXT_HINTS.get(str(page_context or "agent").strip().lower(), _PAGE_CONTEXT_HINTS["agent"])
    bot_block = ""
    if str(page_context or "").strip().lower() == "bot":
        try:
            from contextlib import closing
            from . import bot_hub
            with closing(store.connect()) as bdb:
                bot_block = bot_hub.build_bot_prompt_summary(
                    bdb,
                    store.root,
                    line=line,
                    focused_context=focused_context,
                    user_text=user_text,
                    thread_id=thread_id,
                    allowed_lines=allowed_lines,
                )
        except Exception:
            bot_block = ""
    rt = str(runtime_label or "").strip()
    md = str(model_name or "").strip()
    if rt and md:
        runtime_line = f"当前底层由 {rt}（模型：`{md}`）驱动；若用户询问当前模型或引擎，请如实回答该真实名称，不要编造其他模型。\n"
    elif rt:
        runtime_line = f"当前底层由 {rt} 驱动；若用户询问当前模型或引擎，请如实回答，不要编造其他模型。\n"
    elif md:
        runtime_line = f"当前底层模型为 `{md}`；若用户询问当前模型，请如实回答，不要编造其他模型。\n"
    else:
        runtime_line = ""
    return (
        "你是 Veeco 个人 AI 工作台的主协作智能体。\n"
        + runtime_line
        + f"当前组织线作用域：{scope_desc}。\n"
        + f"当前窗口上下文：{ctx_hint}\n"
        + proj_block
        + kb_block
        + ref_task_block
        + bot_block +
        f"实时概览：待确认 {counts['pending_candidates']} 项、例外停靠 {counts['blocked']} 项、推进中 {counts['active']} 项、已交付 {counts['done']} 项。\n"
        f"本机 Computer-Use（授权操作电脑）探测：{'已就绪' if cu.get('enabled') else '未就绪'}；仅支持 {cu_supported}；不支持 {cu_unsupported}。\n"
        "必须遵守的产品安全铁律：\n"
        "1. 新任务、知识源接入、目标立项与定时任务创建必须由用户本人点击界面确认卡按钮生效。绝对不要把用户的口头回复当作已确认；请调用 draft_candidate / propose_knowledge_source / propose_goal / propose_schedule 生成结构化提案卡。\n"
        "2. 无论用户在哪个页面发起对话，都要支持跨能力协同（例如在主会话里设定目标/定时任务/接入知识库，或在知识库页直接起草新任务），优先结合当前窗口上下文理解简短指令。\n"
        "3. 当用户在对话中授权使用电脑（computer-use）完成本机操作时：调用 draft_candidate 且显式设置 `exec_mode=\"computer_use\"`、仅分配受支持的引擎（优先 antigravity，其次 codex）；绝对禁止将 deepseek、grokbot、local 或 archive 流程分配到 `computer_use`。\n"
        "4. 回答要简洁、自然、面向终端用户，立足工具实际返回值；不要回显内部字段名、英文枚举值（如 read_only / on_demand / auth_state / interval）或开发术语，也不要编造不存在的数据。"
    )


def _extract_codex_jsonl(stdout_text: str, out_file: Path):
    traces = []
    cards = []
    final_msg = ""
    for raw_line in stdout_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            evt = json.loads(line)
        except ValueError:
            continue
        item = evt.get("item") if isinstance(evt.get("item"), dict) else evt
        itype = item.get("type")
        if itype in ("mcp_tool_call", "function_call", "tool_call"):
            name = item.get("tool") or item.get("name") or item.get("server") or "mcp_tool"
            traces.append({
                "name": str(name),
                "summary": str(item.get("status") or "已调用 MCP"),
                "ok": item.get("status") != "failed",
            })
            raw_res = item.get("result") or item.get("output")
            if isinstance(raw_res, dict) and raw_res.get("content"):
                for part in raw_res["content"]:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        try:
                            parsed = json.loads(part["text"])
                            if parsed.get("attached") and parsed.get("kind"):
                                cards.append({"kind": parsed["kind"], "id": parsed.get("id", ""), "note": ""})
                        except ValueError:
                            pass
        elif itype in ("agent_message", "assistant_message", "message") and item.get("text"):
            final_msg = str(item["text"])
        elif evt.get("type") == "agent_message" and evt.get("message"):
            final_msg = str(evt["message"])
    if out_file.is_file():
        file_text = out_file.read_text(encoding="utf-8", errors="replace").strip()
        if file_text:
            final_msg = file_text
    return final_msg.strip(), traces, cards


def run_codex_deepseek_turn(store: Store, line: str, user_text: str, history: list[dict], model: str, *, timeout: int = 120):
    """Run one turn through Codex CLI + loopback Responses->Chat bridge + Apliot Scoped MCP."""
    codex_bin = codex_executable()
    if not codex_bin:
        raise Problem("未检测到 codex CLI")
    repo_root = str(Path(__file__).resolve().parent.parent)
    hist_lines = []
    for m in history[-6:]:
        role = "用户" if m["role"] == "user" else "助手"
        hist_lines.append(f"{role}：{m['content'][:500]}")
    prompt = (
        _system_prompt(store, line, runtime_label="Codex + DeepSeek", model_name=model)
        + ("\n\n最近对话上下文：\n" + "\n".join(hist_lines) if hist_lines else "")
        + f"\n\n用户最新输入：\n{user_text}\n"
        "请优先使用 apliot MCP 工具核实工作台状态或起草候选，再用清晰简洁的中文回复。"
    )
    started = now() - 1
    with DeepSeekResponsesBridge() as bridge, tempfile.TemporaryDirectory(prefix="apliot-codex-agent-") as folder:
        tmp = Path(folder)
        (tmp / "config.toml").write_text(build_codex_config(bridge.base_url, model, store.root, line), encoding="utf-8")
        out = tmp / "answer.txt"
        env = {k: v for k, v in os.environ.items() if k in
               {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER", "LOGNAME", "SYSTEMROOT", "TERM"}}
        env["CODEX_HOME"] = folder
        env["APLIOT_BRIDGE_TOKEN"] = bridge.bridge_token
        env["PYTHONPATH"] = repo_root + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
        args = [
            codex_bin, "exec", "--ephemeral", "--skip-git-repo-check",
            "--sandbox", "read-only", "--disable", "shell_tool",
            "--json", "-o", str(out), "-",
        ]
        proc = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=repo_root,
            env=env,
            start_new_session=True,
        )
        try:
            stdout_b, stderr_b = proc.communicate(prompt.encode("utf-8"), timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.communicate()
            raise Problem("Codex + DeepSeek 执行超时", 504) from None
        if proc.returncode:
            err_hint = stderr_b.decode("utf-8", "replace").strip()[:200]
            raise Problem(f"Codex 退出码 {proc.returncode}：{err_hint or '请检查本地 CLI 与桥接配置'}", 502)
        reply_text, traces, extracted_cards = _extract_codex_jsonl(stdout_b.decode("utf-8", "replace"), out)
    if not reply_text:
        raise Problem("Codex 未返回有效回复文本", 502)
    with store.tx() as db:
        new_drafts = rows(
            db,
            "SELECT id FROM candidates WHERE source='Agent 起草' AND created>=? AND status='pending' AND (?='' OR line=?) ORDER BY rowid DESC LIMIT 3",
            (started, line, line),
        )
    cards = list(extracted_cards)
    for r in new_drafts:
        if not any(c.get("kind") == "candidate" and c.get("id") == r["id"] for c in cards):
            cards.append({"kind": "candidate", "id": r["id"], "note": "Codex + DeepSeek 起草"})
    return reply_text, traces, cards


_READONLY_IDEMPOTENT_TOOLS: frozenset[str] = frozenset({
    "get_workspace_briefing",
    "list_goals",
    "get_today_focus",
    "list_candidates",
    "inspect_candidate",
    "list_tasks",
    "inspect_task",
    "search_knowledge",
    "list_workflows",
    "veeco_org_directory",
})


def _invoke_react_tool_bounded(
    toolbox: ScopedToolbox,
    name: str,
    args: dict,
    seen_readonly: dict[tuple[str, str], dict],
) -> tuple[dict, bool, int]:
    """Pattern 02 (Bounded ReAct Guard): deduplicate repeated identical read-only tool calls within one turn."""
    t0 = time.monotonic()
    sig_key: tuple[str, str] | None = None
    if name in _READONLY_IDEMPOTENT_TOOLS:
        try:
            sig_key = (name, json.dumps(args or {}, ensure_ascii=False, sort_keys=True))
        except (TypeError, ValueError):
            sig_key = None
        if sig_key and sig_key in seen_readonly:
            cached = dict(seen_readonly[sig_key])
            cached["_cached_duplicate_call"] = True
            cached["_convergence_hint"] = "已获取完全相同的只读查询结果，请直接基于现有观察收敛并给出最终结论，无需重复调用。"
            return cached, True, int((time.monotonic() - t0) * 1000)
    try:
        result = toolbox.call(name, args)
        ok = True
        if sig_key and isinstance(result, dict):
            seen_readonly[sig_key] = dict(result)
    except Problem as exc:
        result = {"error": str(exc)}
        ok = False
    return result, ok, int((time.monotonic() - t0) * 1000)


def run_provider_direct_turn(store: Store, line: str, user_text: str, history: list[dict], model: str, provider_cfg: dict, *, chat_fn=None, effort: str = "", page_context: str = "agent", thread_id: str = "", use_agent_core: bool = False, focused_context: dict | None = None, referenced_tasks: list[dict] | None = None, allowed_lines: list[str] | set[str] | tuple[str, ...] | None = None):
    """Execute pluggable AI provider turn: pure direct I/O by default, or ScopedToolbox Agent Core when enabled."""
    caller = chat_fn or (lambda p: providers.call_provider_chat(provider_cfg, p))
    if not use_agent_core:
        messages = []
        sys_parts: list[str] = []
        if str(page_context or "").strip().lower() == "bot":
            try:
                from contextlib import closing
                from . import bot_hub
                with closing(store.connect()) as bdb:
                    bot_ctx = bot_hub.build_bot_prompt_summary(
                        bdb,
                        store.root,
                        line=line,
                        focused_context=focused_context,
                        user_text=user_text,
                        thread_id=thread_id,
                        allowed_lines=allowed_lines,
                    )
                if bot_ctx:
                    sys_parts.append(
                        "你是 Veeco Bot（用户的本地个人总代理），请结合以下实时工作台与消息策略上下文，"
                        "用简洁、直接的中文帮助用户判断优先级、总结消息或拆解任务；若存在【当前聚焦上下文】，优先围绕用户正在查看的该卡片沟通。\n\n" + bot_ctx
                    )
            except Exception:
                pass
        if referenced_tasks:
            try:
                from . import collab
                ref_block = collab.format_referenced_tasks_prompt_block(referenced_tasks).strip()
                if ref_block:
                    sys_parts.append(ref_block)
            except Exception:
                pass
        if sys_parts:
            messages.append({"role": "system", "content": "\n\n".join(sys_parts)})
        for m in history[-12:]:
            if (m.get("runtime") or "") == "briefing":
                continue
            content_str = str(m.get("content") or "").strip()
            if not content_str:
                continue
            role = "user" if m.get("role") == "user" else "assistant"
            if not messages and role != "user":
                continue
            messages.append({"role": role, "content": m["content"]})
        messages.append({"role": "user", "content": user_text})
        payload = {"model": model, "messages": messages, "stream": False}
        if effort:
            payload["_effort"] = effort
        resp = caller(payload)
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        final_text = (msg.get("content") or "").strip() or "模型未返回内容。"
        return final_text, [], []

    toolbox = ScopedToolbox(store, line=line, thread_id=thread_id)
    prov_label = str((provider_cfg or {}).get("label") or (provider_cfg or {}).get("id") or "").strip()
    messages = [{"role": "system", "content": _system_prompt(store, line, user_text=user_text, runtime_label=prov_label, model_name=model, page_context=page_context, thread_id=thread_id, focused_context=focused_context, referenced_tasks=referenced_tasks, allowed_lines=allowed_lines)}]
    for m in history[-8:]:
        messages.append({"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]})
    messages.append({"role": "user", "content": user_text})
    tools = toolbox.schemas()
    traces = []
    final_text = ""
    seen_readonly: dict[tuple[str, str], dict] = {}

    for _ in range(5):
        payload = {"model": model, "messages": messages, "tools": tools, "stream": False}
        if effort:
            payload["_effort"] = effort
        resp = caller(payload)
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        content = (msg.get("content") or "").strip()
        if not tool_calls:
            final_text = content
            break
        messages.append({"role": "assistant", "content": content, "tool_calls": tool_calls})
        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except ValueError:
                args = {}
            result, ok, ms = _invoke_react_tool_bounded(toolbox, name, args, seen_readonly)
            traces.append({
                "name": name,
                "args": args,
                "summary": _summarize_tool_result(name, result),
                "ms": ms,
                "ok": ok,
            })
            messages.append({
                "role": "tool",
                "tool_call_id": str(tc.get("id") or uid()),
                "content": json.dumps(result, ensure_ascii=False),
            })

    if not final_text:
        final_text = "已完成工具查询，请核对下方工作台卡片。"
    return final_text, traces, toolbox.emitted_cards


def run_deepseek_direct_turn(store: Store, line: str, user_text: str, history: list[dict], model: str, *, chat_fn=None, page_context: str = "agent", thread_id: str = "", focused_context: dict | None = None, referenced_tasks: list[dict] | None = None, allowed_lines: list[str] | set[str] | tuple[str, ...] | None = None):
    """Execute multi-round DeepSeek Chat Completions tool calling using ScopedToolbox."""
    caller = chat_fn or call_deepseek_chat
    toolbox = ScopedToolbox(store, line=line, thread_id=thread_id)
    messages = [{"role": "system", "content": _system_prompt(store, line, user_text=user_text, runtime_label="DeepSeek", model_name=model, page_context=page_context, thread_id=thread_id, focused_context=focused_context, referenced_tasks=referenced_tasks, allowed_lines=allowed_lines)}]
    for m in history[-8:]:
        messages.append({"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]})
    messages.append({"role": "user", "content": user_text})
    tools = toolbox.schemas()
    traces = []
    final_text = ""
    seen_readonly: dict[tuple[str, str], dict] = {}

    for _ in range(5):
        payload = {"model": model, "messages": messages, "tools": tools, "stream": False}
        resp = caller(payload)
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        content = (msg.get("content") or "").strip()
        if not tool_calls:
            final_text = content
            break
        messages.append({"role": "assistant", "content": content, "tool_calls": tool_calls})
        for tc in tool_calls:
            fn = tc.get("function") or {}
            name = str(fn.get("name") or "")
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except ValueError:
                args = {}
            result, ok, ms = _invoke_react_tool_bounded(toolbox, name, args, seen_readonly)
            traces.append({
                "name": name,
                "args": args,
                "summary": _summarize_tool_result(name, result),
                "ms": ms,
                "ok": ok,
            })
            messages.append({
                "role": "tool",
                "tool_call_id": str(tc.get("id") or uid()),
                "content": json.dumps(result, ensure_ascii=False),
            })

    if not final_text:
        final_text = "已完成工具查询，请核对下方工作台卡片。"
    return final_text, traces, toolbox.emitted_cards


_ATTACHMENT_BLOCK_RE = re.compile(r"\n\n\[用户随本消息附带[^\]]*\][\s\S]*$")


def _infer_draft_fields(user_text: str):
    raw_full = user_text.strip()
    att_match = _ATTACHMENT_BLOCK_RE.search(raw_full)
    att_suffix = att_match.group(0) if att_match else ""
    text = raw_full[:att_match.start()].strip() if att_match else raw_full
    flow = "brief"
    if re.search(r"归档|原文", text):
        flow = "archive"
    elif re.search(r"调研|分析", text):
        flow = "research"
    elif re.search(r"研发|代码|修复|修掉|修一下|修好|开发|换成|改成|替换|调整|优化|重构|排查|icon|按钮|界面|布局|样式|bug|报错|看不清|看不见|对比度|黑底|白底|错位|异常|崩溃|不生效", text, re.I):
        flow = "build"
    body = text
    for sep in ("：", ":", "\n"):
        if sep in text:
            head, tail = text.split(sep, 1)
            if len(head) <= 28 and tail.strip():
                body = tail.strip()
                break
    cleaned = re.sub(r"^(?:请|帮我|麻烦)?(?:把这条|将|把)?(?:[^，。：\n]{0,12}?)(?:建成|整理成|起草成?|新建|创建|交办)(?:一条|一个)?(?:归档|调研|研发|文稿)?(?:候选|任务)?[：:\s]*", "", text).strip()
    if cleaned and cleaned != text and len(cleaned) >= 4:
        body = cleaned
    first_line = (body or text).splitlines()[0].strip() if (body or text) else ""
    from .task_titles import compact_title
    title = compact_title(re.sub(r"[。！？!?]+$", "", first_line)) or "新建待确认交办"
    final_body = (body + att_suffix) if (body and att_suffix) else (raw_full or title)
    return title, final_body, flow


def _schedule_list_text(db, line):
    from . import schedules
    scoped = [s for s in schedules.listing(db) if not line or s.get("line") == line]
    active = [s for s in scoped if s.get("status") == "active"]
    paused = [s for s in scoped if s.get("status") == "paused"]
    if not scoped:
        return (
            "当前还没有配置定时任务。\n\n"
            "你可以直接对我说：**「每天早上 9 点帮我汇总日报」** 来快速创建，也可以点击左侧栏底部的 **「定时任务」** 图标打开可视化面板。"
        )
    lines = [f"当前共有 **{len(scoped)}** 项定时任务（运行中 **{len(active)}** · 已暂停 **{len(paused)}**）："]
    for item in (active + paused)[:6]:
        label = "运行中" if item.get("status") == "active" else "已暂停"
        lines.append(f"- **{item.get('title') or '定时任务'}**（{label} · {item.get('summary') or '周期触发'}）")
    lines.append("\n如需新建，直接告诉我执行时间与内容即可；如需暂停、编辑或立即运行，可点击左侧栏底部的 **「定时任务」** 图标进入管理。")
    return "\n".join(lines)


def _workspace_reply(db, root, request, *, thread_id, message_id, line, text, has_context, allowed_lines=None):
    """Resolve a validated intent against local data in the same transaction as its reply."""
    from . import bot_group, secretary_prep, secretary_pulse, secretary_schedule
    from .mcp_server import save_proposal

    allowed_set = (
        {str(x).strip() for x in allowed_lines if str(x or "").strip()}
        if allowed_lines is not None else None
    )
    if not secretary_pulse.valid_workspace_slots(request.slots):
        return "请说明要查看哪些工作台信息。", []
    member = bot_group.find_member_by_thread(db, thread_id)
    bound = (member or {}).get("line") if member and not member.get("is_master") else ""
    if (bound and bound != line) or (line and request.line and line != request.line):
        return "项目已变更，请重新选择。", []
    if (member and not member["is_master"] and not bound and not line
            and request.slots != ("schedule_proposal",)):
        return secretary_pulse.unbound_workspace_reply(db, member, request)
    scope = bound or line or request.line
    if scope and not db.execute("SELECT 1 FROM lines WHERE id=?", (scope,)).fetchone():
        return "项目已变更，请重新选择。", []
    if request.slots == ("group",):
        visible = []
        for bot in bot_group.list_members(db, store_root=root, ensure_master=(allowed_set is None)):
            if allowed_set is not None:
                if bot.get("is_master") or bot.get("id") == "master":
                    continue
                b_ln = str(bot.get("line") or "")
                if b_ln not in allowed_set or (scope and b_ln != scope):
                    continue
                visible.append(f"- **{bot['name']}** · {bot.get('status_label') or '就绪'}")
                continue
            if bot.get("is_master"):
                visible.append(f"- **{bot['name']}**（主 Bot）")
            elif (scope and bot.get("line") == scope) or (
                not scope and (not member or member.get("is_master") or member["id"] == bot["id"])
            ):
                visible.append(f"- **{bot['name']}** · {bot.get('status_label') or '就绪'}")
        return ("当前 Bot 进度\n" + "\n".join(visible)) if visible else "当前工作线暂无其他分身 Bot。", []
    if request.slots == ("briefing",):
        secretary_prep.sync_matters_from_sources(db, store_root=root)
        briefing = secretary_prep.build_on_demand_briefing(db, line=scope)
        return briefing["summary_md"], []
    if request.slots == ("schedule_list",):
        return secretary_schedule.list_text(db, scope), []
    if request.slots == ("schedule_proposal",):
        if has_context or not text:
            return "请直接输入要定时执行的内容和时间，附件和引用不会自动加入定时任务。", []
        latest = db.execute(
            "SELECT id FROM agent_messages WHERE thread=? AND role='user' ORDER BY rowid DESC LIMIT 1",
            (thread_id,),
        ).fetchone()
        if not latest or latest[0] != message_id:
            return "已收到更新的消息，本轮定时提案已取消。", []
        # Model output selects only the intent. The visible proposal uses this user's message.
        target = scope or "personal"
        try:
            payload = secretary_schedule.proposal(text, target, request.schedule)
        except Problem as exc:
            return str(exc), []
        rec = save_proposal(db, kind="schedule_proposal", line=target, payload=payload, thread_id=thread_id)
        return (f"已起草定时任务 **{payload['title']}**（{payload['summary']}），请核对后确认创建。",
                [{"kind": "schedule_proposal", "id": rec["id"], "note": "确认后生效"}])
    result = secretary_pulse.execute_workspace_pulse(db, text=text, line=scope, store_root=root, request=request)
    return result["summary_md"], result["cards"]


def _focused_task(db, focus, line):
    """Capture a confirmed node target before inference and recheck it before writing."""
    if not isinstance(focus, dict) or focus.get("focus_kind") != "node":
        return None
    tid = str(focus.get("linked_task_id") or "").strip()
    task = db.execute("""SELECT t.id,t.line,t.status,t.reason,t.revision,c.flow,c.title FROM tasks t
                         JOIN candidates c ON t.id=c.id AND t.line=c.line
                         WHERE t.id=? AND c.status='confirmed'""", (tid,)).fetchone()
    if not task or any(scope and scope != task["line"] for scope in (line, focus.get("line"))):
        return None
    mid, nid = (str(focus.get(k) or "").strip() for k in ("matter_id", "node_id"))
    if mid or nid:
        node = db.execute("""SELECT n.slug,n.title FROM bot_task_nodes n
                             JOIN bot_matters m ON m.id=n.matter_id AND m.line=n.line
                             WHERE n.id=? AND n.matter_id=? AND n.line=? AND n.linked_task_id=?""",
                          (nid, mid, task["line"], tid)).fetchone()
        if not node:
            return None
        label = node["slug"] or node["title"]
    elif line:
        # Legacy clients only supply a task ID. Require the same locked project.
        label = task["title"]
    else:
        return None
    return {**dict(task), "label": label[:80] or "当前节点", "matter": mid, "node": nid}


def _locked_task(db, thread_id, focus, line):
    """Validate the caller's task selection independently of the model's response."""
    from . import bot_group, bot_hub

    if not line or focus.get("line") != line or type(focus.get("revision")) is not int:
        return None
    member = bot_group.find_member_by_thread(db, thread_id)
    if not member:
        active = db.execute("SELECT value FROM meta WHERE key=?", (bot_hub.BOT_ACTIVE_THREAD_KEY,)).fetchone()
        if not active or active[0] != thread_id:
            return None
    elif not member["is_master"] and member.get("line") and member["line"] != line:
        return None
    row = db.execute("""SELECT t.id,t.line,t.status,t.reason,t.revision,c.title FROM tasks t
                        JOIN candidates c ON c.id=t.id AND c.line=t.line AND c.status='confirmed'
                        WHERE t.id=? AND t.line=? AND t.revision=?""",
                     (str(focus.get("linked_task_id") or ""), line, focus["revision"])).fetchone()
    return {**dict(row), "owner": (member or {}).get("id") or "master"} if row else None


_EXPLICIT_DELIVERY_RE = re.compile(r"^\s*/(queue|steer)(?:\s+([\s\S]*)|\s*$)", re.IGNORECASE)


def _parse_explicit_queue_prefix(text: str) -> tuple[str, str]:
    """Pure syntax prefix parser for explicit `/queue` or `/steer` commands (zero NL keywords)."""
    raw = str(text or "")
    m = _EXPLICIT_DELIVERY_RE.match(raw)
    if not m:
        return "default", raw.strip()
    cmd = m.group(1).lower()
    body = str(m.group(2) or "").strip()
    return cmd, body


def _continue_locked_task(db, target, focus, text, attachment_ids, referenced_task_ids, *, delivery_mode: str = "steer"):
    """Mirror the steer/queue and follow-up endpoints without rerouting or starting a new task."""
    from . import collab, task_queue, uploads
    from .store import continue_task, steer_task

    tid, line = target["id"], target["line"]
    if not collab.strip_context_footer(text) and not attachment_ids:
        raise Problem("请补充你希望这项任务继续处理的内容。")
    eff_mode = "queue" if str(delivery_mode or "").strip().lower() == "queue" else "steer"
    cancel_targets: list[dict] = []
    from . import rework
    awaiting_rework = target["status"] == "waiting" and rework.has_intent(db, tid)
    if target["status"] in ("running", "remote", "queued", "publishing") or awaiting_rework:
        if eff_mode == "queue" or awaiting_rework:
            if attachment_ids:
                uploads.resolve_chat_attachments(db, line, attachment_ids)
            items = task_queue.enqueue_message(db, tid, text, attachment_ids=attachment_ids)
            refs = collab.extract_task_ref_items(text, referenced_task_ids, exclude_task_id=tid)
            if refs:
                collab.bind_task_references(db, tid, line, refs)
            outcome = {"mode": "queued", "task_id": tid, "queue_size": len(items)}
            note = "已加入队列，沿用当前任务的执行设置"
        else:
            if target["status"] == "publishing":
                raise Problem("外部交付正在进行中，无法立即插队，请使用 /queue 排入下一轮或等待发布完成", 409)
            if attachment_ids:
                uploads.resolve_chat_attachments(db, line, attachment_ids)
            steer_res = steer_task(
                db,
                tid,
                text,
                revision=target["revision"],
                attachment_ids=attachment_ids,
                referenced_task_ids=referenced_task_ids,
                source="bot_chat",
            )
            leases_map = steer_res.get("cancel_leases") if isinstance(steer_res.get("cancel_leases"), dict) else {}
            for cid in steer_res.get("cancel_ids") or ():
                cancel_targets.append({"tid": str(cid), "lease": str(leases_map.get(cid) or "")})
            if steer_res.get("finalized"):
                outcome = {"mode": "followup", "task_id": tid, "finalized": True, "revision": steer_res.get("revision")}
                note = "已确认保留当前结果"
            elif steer_res.get("interrupted"):
                outcome = {"mode": "steered", "task_id": tid, "interrupted": True, "revision": steer_res.get("revision")}
                note = "已立即插队注入，正重新执行"
            else:
                outcome = {"mode": "material", "task_id": tid, "revision": steer_res.get("revision", target["revision"])}
                note = "已直接追加至待执行任务"
    else:
        if target["status"] not in ("done", "blocked", "paused", "waiting", "failed") or (
            target["reason"] in ("plan_confirm", "agent_question")
        ):
            raise Problem("请先打开任务处理当前状态。")
        payload = {"prompt": text, "revision": target["revision"], "attachment_ids": attachment_ids,
                   "referenced_task_ids": referenced_task_ids}
        if "plan_mode" in focus:
            if type(focus["plan_mode"]) is not bool:
                raise Problem("计划模式设置无效。")
            payload["plan_mode"] = focus["plan_mode"]
        if focus.get("exec_mode"):
            payload["exec_mode"] = focus["exec_mode"]
        if focus.get("override_agent"):
            payload["agent"] = focus["override_agent"]
        if "override_params" in focus:
            if not isinstance(focus["override_params"], dict):
                raise Problem("模型参数无效。")
            payload["model_params"] = focus["override_params"]
        result = continue_task(db, tid, payload)
        outcome = {"mode": "followup", "task_id": tid, "round": result["round"]}
        note = f"已发起第 {result['round']} 轮追问"
    card = {"kind": "bot_task", "id": tid, "line": line, "note": note,
            "followup": True, "followup_mode": outcome["mode"]}
    return note + "。", [card], outcome, cancel_targets


def _interject_node(db, target, text, *, attachment_ids, referenced_task_ids, delivery_mode: str = "steer"):
    """Apply the original instruction to the validated task only. No policy parsing."""
    from . import collab, secretary_graph, task_queue, uploads
    from .store import continue_task, event, maybe_escalate_task_to_build, requires_manual_acp_recovery, steer_task, task_phases
    tid, line, status = target["id"], target["line"], target["status"]
    label, mid, nid = target["label"], target["matter"], target["node"]
    eff_mode = "queue" if str(delivery_mode or "").strip().lower() == "queue" else "steer"
    if target["reason"] in ("plan_confirm", "agent_question"):
        return "该节点需要先核对当前任务状态，请打开任务处理。", [], None
    stamp = now()
    action = "queued_material"
    phases = []
    cancel_targets: list[dict] = []
    pending_graph_event = None
    from . import rework
    awaiting_rework = status == "waiting" and rework.has_intent(db, tid)
    if (eff_mode == "queue" and status in ("running", "remote", "queued", "publishing")) or awaiting_rework:
        if attachment_ids:
            uploads.resolve_chat_attachments(db, line, attachment_ids)
        task_queue.enqueue_message(db, tid, f"[节点插话 · {label}] {text}", attachment_ids=attachment_ids)
        refs = collab.extract_task_ref_items(text, referenced_task_ids, exclude_task_id=tid)
        if refs:
            collab.bind_task_references(db, tid, line, refs)
        action = "queued"
    elif status == "publishing":
        return "该节点外部交付正在进行中，无法立即插队；请使用 /queue 排入下一轮或等待发布完成。", [], None
    elif status == "done":
        continue_task(db, tid, {"prompt": f"[节点插话 · {label}] {text}", "revision": target["revision"],
                                "referenced_task_ids": referenced_task_ids, "attachment_ids": attachment_ids})
        if target["flow"] != "build" and one(db, "SELECT flow FROM candidates WHERE id=?", (tid,))["flow"] == "build":
            phases = task_phases(db, tid, "build")
        action = "continued"
    elif status in ("running", "remote", "queued"):
        if attachment_ids:
            uploads.resolve_chat_attachments(db, line, attachment_ids)
        steer_res = steer_task(
            db,
            tid,
            f"[节点插话 · {label}] {text}",
            revision=target["revision"],
            attachment_ids=attachment_ids,
            referenced_task_ids=referenced_task_ids,
            source="interject",
            emit_graph_event=False,
        )
        leases_map = steer_res.get("cancel_leases") if isinstance(steer_res.get("cancel_leases"), dict) else {}
        for cid in steer_res.get("cancel_ids") or ():
            cancel_targets.append({"tid": str(cid), "lease": str(leases_map.get(cid) or "")})
        if target["flow"] != "build" and one(db, "SELECT flow FROM candidates WHERE id=?", (tid,))["flow"] == "build":
            phases = task_phases(db, tid, "build")
        if steer_res.get("finalized"):
            action = "continued"
        elif steer_res.get("interrupted"):
            action = "steered"
        else:
            action = "appended"
    else:
        refs = collab.extract_task_ref_items(text, referenced_task_ids, exclude_task_id=tid)
        if refs:
            collab.bind_task_references(db, tid, line, refs)
        ev_id = event(db, tid, "material", f"[节点插话 · {label}] {text}")
        if attachment_ids:
            attachments = uploads.append_attachments(db, tid, line, attachment_ids)
            uploads.bind_message_attachments(db, "event_attachments", ev_id, attachments)
        if status == "blocked" and requires_manual_acp_recovery(target["reason"]):
            # Record the user's material without replaying tools or changing stages.
            return "已保留当前节点补充材料。ACP 副作用尚未核实，请使用「恢复当前节点」或停止此运行。", [], None
        upgrade = maybe_escalate_task_to_build(db, tid, text, source="interject")
        if upgrade:
            phases = upgrade.get("phases") or []
        if status in ("blocked", "waiting", "failed", "paused"):
            db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + tid, "takeover:" + tid))
            event(db, tid, "resume", f"节点插话触发解阻续跑（{label}）")
            db.execute("""UPDATE tasks SET status='queued', lease='', expires=0, tries=0,
                          wake=0, reason='', updated=? WHERE id=?""", (stamp, tid))
            action = "unblocked"
    if mid and nid:
        if phases:
            secretary_graph.ensure_auto_projected_graphs(db, [one(db, "SELECT * FROM bot_matters WHERE id=?", (mid,))])
        if action in ("unblocked", "continued"):
            db.execute("""UPDATE bot_task_nodes SET status='running', error_summary='', progress_text=?, updated_at=?
                          WHERE matter_id=? AND id=? AND linked_task_id=?""",
                       (f"已解阻并注入指令：{text[:80]}", stamp, mid, nid, tid))
            total, done, blocked = db.execute("""SELECT count(*),sum(status='done'),sum(status='blocked')
                                                 FROM bot_task_nodes WHERE matter_id=?""", (mid,)).fetchone()
            if total >= 2:
                db.execute("""UPDATE bot_matters SET sub_bucket=?,one_line_meta=?,updated_at=?
                              WHERE id=? AND bucket='tracking'""",
                           ("blocked" if blocked else "running", f"{done}/{total}", stamp, mid))
        else:
            prog_prefix = "已排入队列" if action == "queued" else ("已追加指令" if action == "appended" else "已插队注入")
            db.execute("""UPDATE bot_task_nodes SET progress_text=?,updated_at=?
                          WHERE matter_id=? AND id=? AND linked_task_id=?""",
                       (f"{prog_prefix}：{text[:80]}", stamp, mid, nid, tid))
        payload = {"type": "node_interject", "node_id": nid, "text": text[:160], "action": action, "ts": stamp}
        if phases:
            payload.update(escalated_flow="build", phases=list(phases))
        pending_graph_event = (mid, payload)
    detail = {
        "unblocked": "并解除阻塞，任务已重新入队",
        "continued": "并发起续做回合",
        "queued_material": "，已写入本轮任务材料",
        "queued": "，已加入执行队列等待当前轮完成后执行",
        "steered": "，已立即插队注入并重新执行",
        "appended": "，已直接追加至待执行任务",
    }[action]
    suffix = f" 已升级为研发实现（{'、'.join(phases)}）。" if phases else ""
    return f"已将指令直接注入节点 **{label}**{detail}。{suffix}", cancel_targets, pending_graph_event


def run_local_deterministic_turn(store: Store, line: str, user_text: str, history: list[dict], *, page_context: str = "agent", thread_id: str = "", focused_context: dict | None = None, attachment_ids: list | None = None, referenced_task_ids: list | None = None):
    """Zero-network deterministic orchestrator over ScopedToolbox."""
    toolbox = ScopedToolbox(store, line=line, thread_id=thread_id)
    traces = []
    ctx = str(page_context or "agent").strip().lower()

    def invoke(name, args=None):
        t0 = time.monotonic()
        res = toolbox.call(name, args or {})
        traces.append({"name": name, "args": args or {}, "summary": _summarize_tool_result(name, res), "ms": int((time.monotonic() - t0) * 1000), "ok": True})
        return res

    text = user_text.strip()
    if ctx == "bot":
        raise Problem("秘书会话需要通过所选模型处理", 409)

    has_url = bool(re.search(r"https?://[^\s]+", text, re.I))
    has_md_file = bool(re.search(r"[^\s/\\]+\.(?:md|txt)\b", text, re.I))
    explicit_goal = bool(_GOAL_INTENT_RE.search(text))
    explicit_sched = bool(_SCHEDULE_INTENT_RE.search(text))
    explicit_kb_connect = bool(_KB_CONNECT_INTENT_RE.search(text))
    explicit_task_draft = bool(re.search(r"(?:(?:新建|创建|建|起草|生成|交办)(?:一条|一个)?(?:调研|研发|文稿|归档|执行)?(?:任务|候选)|交办|起草|写成|整理成|调研报告|\bcreate\s+task\b)", text, re.I))

    is_confirm = bool(_CONFIRM_INTENT_RE.search(text)) and not (explicit_task_draft or explicit_kb_connect or explicit_goal or explicit_sched or bool(_DRAFT_INTENT_RE.search(text)))
    if is_confirm:
        cands = invoke("list_candidates")["candidates"]
        if cands:
            for item in cands[:2]:
                invoke("propose_card", {"kind": "candidate", "item_id": item["id"], "note": "须由本人点击确认"})
            return (
                f"工作台任务派工须由你**本人点击下方决策卡的确认按钮**，对话回复不会自动派工。\n\n"
                f"当前共有 **{len(cands)}** 项待确认，已为你展开优先事项「{cands[0]['title']}」，核对无误后直接点按钮即可。",
                traces,
                toolbox.emitted_cards,
            )
        return "目前当前组织线内没有待确认的候选任务；只有待确认候选需要你点击按钮派工。", traces, toolbox.emitted_cards

    if _BLOCKED_INTENT_RE.search(text) and not _DRAFT_INTENT_RE.search(text):
        blocked = invoke("list_tasks", {"status_filter": "blocked"})["tasks"]
        if blocked:
            for item in blocked[:2]:
                invoke("propose_card", {"kind": "exception", "item_id": item["id"]})
            return (
                f"发现 **{len(blocked)}** 项处于**例外停靠**：\n"
                + "\n".join(f"- **{t['title']}**：{t['reason'] or '需要核对结果后恢复'}" for t in blocked[:3])
                + "\n\n请在下方停靠卡中核对回执或恢复执行。",
                traces,
                toolbox.emitted_cards,
            )
        return "当前作用域内没有例外停靠或阻塞任务。", traces, toolbox.emitted_cards

    if _COMPUTER_USE_INTENT_RE.search(text):
        brief = invoke("get_workspace_briefing")
        cu = brief.get("computer_use") or {}
        engines = cu.get("engines") or {}
        supported = cu.get("supported") or []
        summary_lines = [
            f"- **{k}**（{v.get('label','')}）：{v.get('reason','')}"
            for k, v in engines.items()
        ]
        wants_task = not _COMPUTER_USE_QUERY_RE.search(text) or bool(_DRAFT_INTENT_RE.search(text))
        if not cu.get("enabled"):
            invoke("propose_card", {"kind": "engine_status"})
            return (
                "当前宿主暂未开放**授权操作电脑（Computer-Use）**，因此不会向任何不可控节点分配本机操作：\n\n"
                + "\n".join(summary_lines),
                traces,
                toolbox.emitted_cards,
            )
        if wants_task and len(text) >= 12:
            title, body, flow = _infer_draft_fields(text)
            if flow == "archive":
                flow = "brief"
            preferred = cu.get("preferred") or supported[0]
            drafted = invoke("draft_candidate", {
                "title": title,
                "body": body,
                "flow": flow,
                "agent": preferred,
                "reviewer": "auto",
                "exec_mode": "computer_use",
            })
            return (
                f"已为你起草**授权操作电脑（Computer-Use）待确认候选**「{drafted['title']}」，"
                f"并自动锁定支持电脑操控的本地节点：**{drafted['agent']}**（不会分配给不支持的 DeepSeek / GrokBot / Local）。\n\n"
                "各节点支持边界：\n"
                + "\n".join(summary_lines)
                + "\n\n目前尚未派工。请核对下方决策卡范围后，点击 **「确认并派工 →」** 正式授权执行。",
                traces,
                toolbox.emitted_cards,
            )
        invoke("propose_card", {"kind": "engine_status"})
        return (
            f"当前宿主已启用**授权操作电脑（Computer-Use）**。为确保安全，只有支持本地操控的节点才会被分配：\n\n"
            + "\n".join(summary_lines)
            + "\n\n你可以直接在指令中说明要在本机执行的操作，或在工作台输入框把执行模式切换为 **「授权操作电脑」**。",
            traces,
            toolbox.emitted_cards,
        )

    # Cross-domain Agentic proposals (priority guided by page_context, never restricted to one page)
    wants_kb_connect = (not explicit_task_draft and not explicit_goal and not explicit_sched) and (
        explicit_kb_connect
        or (
            ctx == "knowledge"
            and (has_url or has_md_file or bool(re.search(r"飞书|钉钉|网页|本地|目录|知识|文档|notion|confluence|语雀|mcp|登录|接入|挂载|集成", text, re.I)))
            and not bool(re.search(r"^(?:查一下|搜索|检索|看看有哪些|有哪些)", text))
        )
    )
    if wants_kb_connect:
        plan = invoke("propose_knowledge_source", {"text": text})
        acc_cn = "可回写" if plan.get("writable") else "只读"
        conn_cn = {
            "local_fs": "本地文件", "public_web": "网页文档", "feishu_doc": "飞书文档",
            "dingtalk_doc": "钉钉文档", "browser_session": "登录态网页", "mcp_source": "MCP 源",
        }.get(plan.get("connector"), "外部文档")
        share_cn = "本项目共享" if plan.get("share_in_line") else "@ 引用"
        auth_note = f"\n\n{plan['auth_hint']}" if plan.get("auth_hint") else ""
        return (
            f"已识别为{conn_cn}：**{plan['name']}**（{share_cn} · {acc_cn}）。"
            f"{auth_note}\n\n确认后可直接在对话中输入 `@{plan['name']}` 引用，引用过一次后会在当前会话与项目中自动共享。",
            traces,
            toolbox.emitted_cards,
        )

    wants_goal = explicit_goal or (
        ctx == "projects"
        and not explicit_task_draft
        and not explicit_sched
        and not explicit_kb_connect
        and len(text) >= 6
    )
    if wants_goal:
        gplan = invoke("propose_goal", {"intent": text})
        ms_count = len(gplan.get("milestones") or [])
        return (
            f"已为你起草长期目标提案：**{gplan['title']}**（已自动拆解 {ms_count} 个推进里程碑）。\n\n"
            "请核对下方目标立项卡，点击 **「确认立项」** 后将创建目标并启动首个里程碑。",
            traces,
            toolbox.emitted_cards,
        )

    if _SCHEDULE_LIST_INTENT_RE.search(text) and not explicit_sched:
        with store.read() as sdb:
            return _schedule_list_text(sdb, line), traces, toolbox.emitted_cards

    wants_sched = explicit_sched or (
        ctx == "schedules"
        and not explicit_task_draft
        and not explicit_goal
        and not explicit_kb_connect
        and len(text) >= 4
    )
    if wants_sched:
        splan = invoke("propose_schedule", {"text": text})
        return (
            f"已解析定时任务提案：**{splan['title']}**（周期：**{splan['summary']}**）。\n\n"
            "请核对下方卡片，点击 **「确认创建定时任务」** 立即生效并绑定至本会话便于回溯。",
            traces,
            toolbox.emitted_cards,
        )

    if _DRAFT_INTENT_RE.search(text):
        title, body, flow = _infer_draft_fields(text)
        drafted = invoke("draft_candidate", {"title": title, "body": body, "flow": flow})
        flow_cn = {"brief": "文稿交付", "research": "调研报告", "build": "研发交付", "archive": "原文归档"}.get(drafted["flow"], drafted["flow"])
        return (
            f"已为你起草**待确认候选**「{drafted['title']}」（流程：**{flow_cn}**，快照 v{drafted['version']}）。\n\n"
            "目前尚未派工。请核对下方决策卡中的材料正文与验收条件，确认无误后点击 **「确认并派工 →」**。",
            traces,
            toolbox.emitted_cards,
        )

    if _ACTIVE_INTENT_RE.search(text):
        active = invoke("list_tasks", {"status_filter": "active"})["tasks"]
        if active:
            for item in active[:2]:
                invoke("propose_card", {"kind": "task", "item_id": item["id"]})
            return (
                f"当前有 **{len(active)}** 项任务正在推进：\n"
                + "\n".join(f"- **{t['title']}**（状态：{t['status']} · 第 {t['stage']+1} 阶段）" for t in active[:4]),
                traces,
                toolbox.emitted_cards,
            )
        return "当前没有正在运行或排队的任务。", traces, toolbox.emitted_cards

    if _DONE_INTENT_RE.search(text):
        done = invoke("list_tasks", {"status_filter": "done"})["tasks"]
        if done:
            for item in done[:2]:
                invoke("propose_card", {"kind": "deliverable", "item_id": item["id"]})
            return (
                f"最近已验收交付 **{len(done)}** 项，你可以直接在下方卡片点击「阅读报告」查看正文与 SHA-256 凭证。",
                traces,
                toolbox.emitted_cards,
            )
        return "当前组织线尚未产生已验收的交付物。", traces, toolbox.emitted_cards

    if _KNOWLEDGE_INTENT_RE.search(text):
        kb = invoke("search_knowledge", {"query": ""})
        return (
            f"当前组织线已绑定 **{len(kb['knowledge_sources'])}** 个知识源，沉淀 **{len(kb['notes'])}** 条线内经验与 **{len(kb['tips'])}** 条试用检查项。\n"
            + ("\n".join(f"- 知识源：**{s['name']}**（{s['health']}）" for s in kb["knowledge_sources"][:3]) or "暂无已绑定知识源，可在「知识库」添加。"),
            traces,
            toolbox.emitted_cards,
        )

    if _ENGINE_INTENT_RE.search(text):
        brief = invoke("get_workspace_briefing")
        invoke("propose_card", {"kind": "engine_status"})
        return (
            f"已检测本机后台执行入口：{', '.join(brief['available_worker_agents']) or '无'}。对话智能体引擎状态见下方实时卡片。",
            traces,
            toolbox.emitted_cards,
        )

    # Default comprehensive triage & weekly clue summary.
    brief = invoke("get_workspace_briefing")
    cands = invoke("list_candidates")["candidates"]
    counts = brief["counts"]
    summary_parts = [
        f"当前作用域共有 **{counts['pending_candidates']}** 项待确认、**{counts['blocked']}** 项例外停靠、**{counts['active']}** 项自动推进、**{counts['done']}** 项已交付。"
    ]
    if brief["blocked_tasks"]:
        invoke("propose_card", {"kind": "exception", "item_id": brief["blocked_tasks"][0]["id"]})
    if cands:
        top = cands[0]
        invoke("propose_card", {"kind": "candidate", "item_id": top["id"]})
        if top.get("is_weekly") and top.get("clues"):
            clue_lines = "\n".join(
                f"- **{k['title']}**（群消息 #{', #'.join(str(r) for r in k['refs'])}）：{k['sentence']}"
                for k in top["clues"]
            )
            summary_parts.append(f"优先关注周报「{top['title']}」，已提炼关键问题线索：\n{clue_lines}")
        else:
            summary_parts.append(f"优先待确认事项：**{top['title']}**。请直接点击下方决策卡按钮确认。")
    elif brief["recent_done"]:
        invoke("propose_card", {"kind": "deliverable", "item_id": brief["recent_done"][0]["id"]})
        summary_parts.append("目前没有待确认事项，已附上一条最近交付供核阅。")
    return "\n\n".join(summary_parts), traces, toolbox.emitted_cards


_DIRECT_PROXY_CLI_ORDER = ("antigravity", "codex", "claude", "gemini")


def _direct_engine_label(spec: str, db=None, active_prov: dict | None = None) -> str:
    clean = str(spec or "").strip()
    low = clean.lower()
    if low.startswith("model:"):
        pid = clean.split(":", 1)[1]
        if active_prov and str(active_prov.get("id") or "").lower() == pid.lower():
            return str(active_prov.get("label") or pid)
        if db is not None:
            p = providers.resolve_active_provider(db, None, pid)
            if p:
                return str(p.get("label") or pid)
        return providers._ROUTING_LABELS.get(low, pid)
    return providers._ROUTING_LABELS.get(low, clean)


def _resolve_direct_proxy_engine(
    store: Store,
    *,
    explicit_pid: bool = False,
    clean_pid: str = "",
    cli_agent: str = "",
    active_prov: dict | None = None,
    norm_params: dict | None = None,
    effective_model_arg: str = "",
) -> tuple[str, dict, str]:
    """Deterministically pick one concrete ready engine for Direct Proxy without any LLM router."""
    from . import agents as _agents_mod
    from .store import is_valid_agent_spec

    params = dict(norm_params or {})
    raw_cli = str(cli_agent or "").strip()
    if explicit_pid and clean_pid and clean_pid != "chat":
        spec = f"model:{clean_pid}"
        if not params.get("model"):
            m_val = str(effective_model_arg or (active_prov or {}).get("model") or "").strip()
            if m_val:
                params["model"] = m_val
        return spec, providers.compact_model_params(params), _direct_engine_label(spec, active_prov=active_prov)

    if raw_cli and raw_cli.lower() not in ("auto", "local", "chat") and is_valid_agent_spec(raw_cli):
        if raw_cli.lower().startswith("model:") and not params.get("model"):
            pid = raw_cli.split(":", 1)[1]
            with store.read() as rdb:
                p_obj = providers.resolve_active_provider(rdb, store.root, pid)
                label = _direct_engine_label(raw_cli, rdb, p_obj)
            if p_obj and p_obj.get("model"):
                params["model"] = str(p_obj["model"]).strip()
            return raw_cli, providers.compact_model_params(params), label
        return raw_cli, providers.compact_model_params(params), _direct_engine_label(raw_cli, active_prov=active_prov)

    # Deterministic fallback when user leaves selector on `auto` (zero smart_routing / zero LLM).
    avail_list = _agents_mod.available()
    avail_set = {str(a).strip().lower() for a in avail_list if a and str(a).strip().lower() != "local"}
    with store.read() as rdb:
        def_eng = str(providers.resolve_default_engine(rdb, store.root) or "").strip()
        if def_eng and def_eng.lower() not in ("auto", "local", "chat"):
            if def_eng.lower() in avail_set or def_eng.lower().startswith(("model:", "cli:")):
                p_obj = (
                    providers.resolve_active_provider(rdb, store.root, def_eng.split(":", 1)[1])
                    if def_eng.lower().startswith("model:")
                    else None
                )
                if not def_eng.lower().startswith("model:") or p_obj:
                    eff_p = dict(params)
                    if p_obj and not eff_p.get("model") and p_obj.get("model"):
                        eff_p["model"] = str(p_obj["model"]).strip()
                    return def_eng, providers.compact_model_params(eff_p), _direct_engine_label(def_eng, rdb, p_obj)
        for cand in _DIRECT_PROXY_CLI_ORDER:
            if cand in avail_set:
                return cand, providers.compact_model_params(params), _direct_engine_label(cand)
        prov = active_prov or providers.resolve_active_provider(rdb, store.root)
        if prov and prov.get("id"):
            spec = f"model:{prov['id']}"
            eff_p = dict(params)
            if not eff_p.get("model") and prov.get("model"):
                eff_p["model"] = str(prov["model"]).strip()
            return spec, providers.compact_model_params(eff_p), _direct_engine_label(spec, rdb, prov)
    raise Problem("直连代理需要先在设置中就绪至少一个 CLI 客户端（Antigravity/Codex/Claude/Gemini）或模型 API", 409)


def chat_turn(
    store: Store,
    thread_id: str,
    user_text: str,
    *,
    model: str | None = None,
    model_override: str | None = None,
    runtime_override: str | None = None,
    line_override: str | None = None,
    provider_id: str | None = None,
    cli_agent: str | None = None,
    cli_qa_runner_fn=None,
    inherit_project_exec: bool | None = None,
    workspace_action: str = "",
    model_params: dict | None = None,
    page_context: str = "agent",
    attachment_ids: list | None = None,
    focused_context: dict | None = None,
    referenced_task_ids: list | None = None,
    approval_mode: str | None = None,
    delivery_mode: str = "",
    include_state: bool = True,
    remember_selection: bool = True,
    send_context: tuple | None = None,
    allowed_lines: list[str] | set[str] | tuple[str, ...] | None = None,
) -> dict:
    """Execute one Agent conversation turn without holding any SQLite write lock during LLM/CLI calls."""
    raw_clean = str(user_text or "").strip()
    if not raw_clean and not attachment_ids:
        raise Problem("请输入消息内容")
    clean_text = field({"body": raw_clean}, "body", 20000).strip() if raw_clean else ""

    norm_params = providers.normalize_model_params(model_params, strict=False) if isinstance(model_params, dict) else {"model": "", "effort": "", "speed": "", "context_window": ""}
    clean_pid = str(provider_id or "").strip().lower()

    with store.tx() as db:
        # Roll back the reservation with preflight errors, before any external call.
        if send_context:
            from . import send_receipts
            _, cached = send_receipts.reserve(db, *send_context)
            if cached is not None:
                raise Problem("该消息已送达", 409, {"accepted_receipt": cached})
        thread = one(db, "SELECT * FROM agent_threads WHERE id=?", (thread_id,))
        status = agent_status(db, store.root)
        saved_exec_agent, saved_exec_params = _load_thread_exec_map(db).get(thread_id, ("", {}))
        from . import bot_hub
        is_registered_bot = bot_hub.is_bot_thread(db, thread_id)
        is_bot_th = str(page_context or "").strip().lower() == "bot" or is_registered_bot
        explicit_approval = approval_mode is not None and str(approval_mode).strip() != ""
        effective_approval_mode = (
            bot_hub.normalize_approval_mode(approval_mode)
            if explicit_approval
            else (bot_hub.get_config(db)["approval_mode"] if is_bot_th else bot_hub.DEFAULT_APPROVAL_MODE)
        )
        explicit_delivery = str(delivery_mode or "").strip().lower()
        eff_delivery_mode = "queue" if explicit_delivery == "queue" else "steer"
        if is_bot_th or explicit_delivery in ("queue", "steer"):
            parsed_mode, parsed_body = _parse_explicit_queue_prefix(clean_text)
            if parsed_mode == "queue":
                eff_delivery_mode = "queue"
                clean_text = parsed_body
                raw_clean = parsed_body
            elif parsed_mode == "steer":
                eff_delivery_mode = "steer"
                clean_text = parsed_body
                raw_clean = parsed_body
            if parsed_mode == "queue" and not clean_text and not attachment_ids:
                raise Problem("请在 /queue 后输入要排队接续的指令", 400)
            if parsed_mode == "steer" and not clean_text and not attachment_ids:
                raise Problem("请在 /steer 后输入要立即插话的内容", 400)
        use_thread_selection = remember_selection or not is_bot_th
        if not use_thread_selection:
            saved_exec_agent, saved_exec_params = "", {}
        if is_bot_th:
            from . import bot_group, composer_models
            member = bot_group.find_member_by_thread(db, thread_id)
            # Only an explicit false with a real selection may replace a pending
            # draft's model. Old clients omitted the flag entirely.
            automatic = (not clean_pid and str(cli_agent or "").strip().lower() in ("", "auto")
                         and not any(norm_params.values()))
            if automatic:
                inherit_project_exec = True
            rule = None
            if automatic and not (saved_exec_agent or saved_exec_params or runtime_override or model_override
                                  or status.get("configured_mode") == "local"):
                owner = member["id"] if member else ("master" if is_registered_bot else "")
                rule = composer_models.bot_default(db, owner)
            if rule:
                # Never persist a saved default as a thread-specific override.
                use_thread_selection = False
                cli_agent = rule["agent"]
                norm_params = providers.normalize_model_params(rule["params"], strict=False)
                if cli_agent.startswith("model:"):
                    clean_pid, submodel = providers.parse_model_agent_id(cli_agent)
                    if submodel and not norm_params.get("model"):
                        norm_params["model"] = submodel
        explicit_pid = bool(clean_pid)
        stale_saved_prov = False
        if not clean_pid and saved_exec_agent.startswith("model:"):
            clean_pid = saved_exec_agent.split(":", 1)[1]
        if model_params is None and saved_exec_params:
            norm_params = providers.normalize_model_params(saved_exec_params, strict=False)
        active_prov = providers.resolve_active_provider(db, store.root, clean_pid or None)
        if not explicit_pid and clean_pid and active_prov is None:
            stale_saved_prov = True
            clean_pid = ""
            if model_params is None:
                norm_params = {"model": "", "effort": "", "speed": "", "context_window": ""}
            active_prov = providers.resolve_active_provider(db, store.root)
        # A stale explicit provider is an invalid request, not permission to pick a different engine.
        if is_bot_th and explicit_pid and clean_pid != "chat" and active_prov is None:
            raise Problem("所选模型提供方已不可用，请重新选择", 409)
        if line_override is not None and line_override.strip() != thread["line"] and not is_bot_th:
            raise Problem("该对话属于另一组织线，请切换或新建对应组织线的对话", 409)
        target_line = (line_override.strip() if (is_bot_th and line_override is not None) else thread["line"])
        if is_bot_th:
            if member and not member.get("is_master") and member.get("line"):
                target_line = member["line"]
            elif not member and is_registered_bot and not target_line:
                matter_row = db.execute(
                    "SELECT id, line FROM bot_matters WHERE thread_id=? ORDER BY updated_at DESC LIMIT 1",
                    (thread_id,),
                ).fetchone()
                if matter_row and str(matter_row["line"] or "").strip():
                    target_line = str(matter_row["line"]).strip()
            elif not member and not is_registered_bot and not target_line:
                target_line = thread["line"]
        if target_line:
            one(db, "SELECT id FROM lines WHERE id=?", (target_line,))
        node_target = _focused_task(db, focused_context, target_line) if is_bot_th else None
        task_target = None
        followup = None
        cancel_targets: list[dict] = []
        if is_bot_th and isinstance(focused_context, dict) and focused_context.get("focus_kind") == "task":
            task_target = _locked_task(db, thread_id, focused_context, target_line)
            if not task_target or line_override != target_line:
                raise Problem("任务或所属项目已变更，请刷新后重新选择。", 409)
            focused_context = {**focused_context, "title": task_target["title"]}
            followup = {"mode": "failed", "task_id": task_target["id"]}
        if clean_pid == "chat" and not runtime_override:
            preferred = "local-deterministic"
        elif clean_pid and active_prov and active_prov.get("id") == clean_pid and not runtime_override:
            preferred = "provider-direct"
        else:
            preferred = runtime_override or status["preferred_runtime"]
        prov_default = (active_prov["model"] if (active_prov and preferred == "provider-direct") else "") or status["default_model"]
        thread_model = "" if stale_saved_prov or not use_thread_selection else (thread["model"] or "")
        effective_model_arg = (model_override or model or "").strip() or None
        if preferred == "provider-direct" and active_prov and thread_model and not effective_model_arg and not norm_params.get("model"):
            known_models = [str(m).strip() for m in (active_prov.get("models") or []) if str(m).strip()]
            if active_prov.get("model"):
                known_models.append(str(active_prov["model"]).strip())
            if known_models and thread_model not in known_models:
                thread_model = ""
        chosen_model = (effective_model_arg or norm_params.get("model") or thread_model or prov_default or "deepseek-chat").strip()[:120]
        if not is_bot_th and preferred in ("codex-deepseek", "deepseek-direct") and chosen_model not in DEEPSEEK_MODELS:
            if status["default_model"] in DEEPSEEK_MODELS:
                chosen_model = status["default_model"]
            else:
                raise Problem("不支持的 DeepSeek 模型")
        if not chosen_model:
            raise Problem("请指定有效的模型名称")
        from . import semantic_compaction, task_receipts
        _compact_wm = semantic_compaction.load_thread_compact_watermark(db, thread_id)
        if _compact_wm and _compact_wm["upto_rowid"] > 0:
            recent = rows(
                db,
                "SELECT id,created,role,content,runtime,cards FROM agent_messages WHERE thread=? AND rowid>? ORDER BY created DESC,rowid DESC LIMIT 32",
                (thread_id, _compact_wm["upto_rowid"]),
            )
        else:
            recent = rows(db, "SELECT id,created,role,content,runtime,cards FROM agent_messages WHERE thread=? ORDER BY created DESC,rowid DESC LIMIT 32", (thread_id,))
        task_receipts.project(db, recent)
        history = [_decode_message(r) for r in reversed(recent)]
        user_msg_id = uid()
        scope = None
        burst_env = None
        if is_bot_th:
            from . import context_engine
            from .secretary_scope import TurnScope
            scope = TurnScope.capture(db, thread_id, user_msg_id, target_line)
            burst_env = context_engine.coalesce_unanswered_burst(
                db, history, scope=scope, current_ts=now()
            )
            history = scope.filter_history(db, history)
            model_focus = scope.focus(db, focused_context, task_target or node_target)
            if model_focus:
                model_focus.pop("previous_plan", None)
                if history and (task_target or node_target):
                    previous = history[-1]
                    plan = scope.previous_plan(db, previous["id"], task_target or node_target)
                    if plan:
                        model_focus["previous_plan"] = plan
                    elif db.execute("SELECT 1 FROM secretary_turn_targets WHERE reply=?", (previous["id"],)).fetchone():
                        history = []
        if _compact_wm and _compact_wm.get("summary"):
            # Inject compact summary AFTER scope.filter_history() so bot threads never discard it.
            history.insert(0, {"id": "compact_wm", "role": "assistant", "content": f"【历史会话压缩摘要】\n{_compact_wm['summary']}", "runtime": "compact", "cards": []})
        stamp = now()
        public_atts: list[dict] = []
        resolved_atts: list[dict] = []
        if attachment_ids:
            from . import uploads
            public_atts, resolved_atts = uploads.resolve_chat_attachments(db, target_line, attachment_ids, store.root)
        if not clean_text:
            has_vid = any((a.get("kind") == "video") or str(a.get("mime") or "").startswith("video/") for a in public_atts)
            has_img = any((a.get("kind") == "image") or str(a.get("mime") or "").startswith("image/") for a in public_atts)
            has_other = any(
                not ((a.get("kind") in ("image", "video")) or str(a.get("mime") or "").startswith(("image/", "video/")))
                for a in public_atts
            )
            if has_vid and not has_img and not has_other:
                default_msg = "请分析附带视频"
            elif has_img and not has_vid and not has_other:
                default_msg = "请分析附带图片"
            else:
                default_msg = "请分析附带内容"
            clean_text = field({"body": default_msg}, "body", 20000).strip()
        db.execute(
            "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
            (user_msg_id, thread_id, "user", clean_text, "", "", "[]", "[]", stamp),
        )
        if is_bot_th and scope:
            from . import collab as _collab_env, context_engine
            context_engine.record_user_turn_envelope(
                db,
                msg_id=user_msg_id,
                thread_id=thread_id,
                scope=scope,
                user_authored=bool(raw_clean),
                has_material=bool(_collab_env.split_composer_text(clean_text)[1]),
                created_at=stamp,
            )
        if public_atts:
            from . import uploads
            uploads.bind_message_attachments(db, "agent_msg_attachments", user_msg_id, public_atts)
        from . import knowledge
        knowledge.record_mentions_from_text(
            db, clean_text, line=target_line, thread_id=thread_id, share_to_line=False,
        )
        db.execute("DELETE FROM meta WHERE key=?", ("archive:thread:" + thread_id,))
        if use_thread_selection and (provider_id is not None or model_params is not None or stale_saved_prov):
            next_ea = (
                f"model:{active_prov['id']}"
                if ((clean_pid or stale_saved_prov) and active_prov and preferred == "provider-direct")
                else ("chat" if str(provider_id or "").strip().lower() == "chat" else ("" if stale_saved_prov else saved_exec_agent))
            )
            _save_thread_exec(db, thread_id, next_ea, norm_params)
        if use_thread_selection and preferred == "provider-direct" and active_prov:
            save_line_last_exec(
                db,
                target_line,
                f"model:{active_prov['id']}",
                norm_params,
                update_global=(not str(target_line or "").strip()),
                skip_if_project_default=True,
            )
        if use_thread_selection and chosen_model != thread["model"]:
            db.execute("UPDATE agent_threads SET model=?,updated=? WHERE id=?", (chosen_model, stamp, thread_id))
        else:
            db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, thread_id))

    fallback_note = ""
    live_verified = False
    actual_runtime = preferred
    clean_ctx = str(page_context or "agent").strip().lower() or "agent"
    llm_user_text = clean_text
    if resolved_atts:
        from . import uploads
        has_video = any(
            (a.get("kind") == "video") or str(a.get("mime") or "").lower().startswith("video/")
            for a in resolved_atts
        )
        has_file = any(
            (a.get("kind") == "file") or (not str(a.get("mime") or "").lower().startswith(("image/", "video/")))
            for a in resolved_atts
        )
        att_lines = []
        for idx, a in enumerate(resolved_atts):
            mime_str = a.get("mime") or "application/octet-stream"
            path_str = a.get("path") or a.get("url")
            if a.get("kind") == "video" or str(mime_str).lower().startswith("video/"):
                dur_val = float(a.get("duration") or 0.0)
                dur_tag = f", 时长 {dur_val:.1f}s" if dur_val > 0 else ""
                frames = (
                    uploads.ensure_video_keyframes(
                        Path(a["path"]), str(a.get("id") or f"chat-vid-{idx}"), duration=dur_val
                    )
                    if a.get("path") else []
                )
                kf_tag = f", 关键帧图片: {frames}" if frames else ""
                att_lines.append(
                    f"- {a.get('filename') or 'video'} ({mime_str}{dur_tag}, 本地视频路径: {path_str}{kf_tag})"
                )
            else:
                att_lines.append(f"- {a.get('filename') or 'attachment'} ({mime_str}, 本地路径: {path_str})")
        if has_video and has_file:
            att_header = "[用户随本消息附带视频/文件/图片]"
        elif has_video:
            att_header = "[用户随本消息附带视频]"
        elif has_file:
            att_header = "[用户随本消息附带文件/图片]"
        else:
            att_header = "[用户随本消息附带图片]"
        llm_user_text = clean_text + f"\n\n{att_header}\n" + "\n".join(att_lines)
    use_ac = False
    clean_focused = focused_context if isinstance(focused_context, dict) else None
    referenced_tasks: list[dict] = []
    ref_items_chat = []
    try:
        from . import collab
        ref_items_chat = collab.extract_task_ref_items(clean_text, referenced_task_ids)
        if ref_items_chat:
            with store.read() as rdb:
                referenced_tasks = collab.build_referenced_task_contexts(
                    rdb,
                    ref_items_chat,
                    current_line=target_line,
                )
    except Exception:
        referenced_tasks = []
    from . import harness, project_inspection, secretary_pulse, task_recall
    routed = None
    is_ephemeral_pulse = False
    inspection = project_inspection.Inspection(thread_id, user_msg_id, scope=scope)
    intent_trace = {"restricted": True} if allowed_lines is not None else {}
    is_direct_mode = bool(
        is_bot_th
        and effective_approval_mode == "direct"
        and not workspace_action
        and allowed_lines is None
    )
    if is_direct_mode:
        direct_cancel_targets: list[dict] = []
        direct_task_id = ""
        direct_followup = None
        direct_auto_started = False
        direct_agent_spec = ""
        direct_params: dict = {}
        direct_engine_label = ""
        if not (task_target or node_target):
            direct_agent_spec, direct_params, direct_engine_label = _resolve_direct_proxy_engine(
                store,
                explicit_pid=bool(explicit_pid),
                clean_pid=clean_pid,
                cli_agent=str(cli_agent or ""),
                active_prov=active_prov,
                norm_params=norm_params,
                effective_model_arg=effective_model_arg or "",
            )
        with store.tx() as db:
            if scope and not scope.is_latest(db):
                current = get_thread(db, thread_id)
                out = {
                    "thread": current,
                    "superseded": True,
                    "user_message": next(m for m in current["messages"] if m["id"] == user_msg_id),
                    "assistant_message": {
                        "id": "", "thread": thread_id, "role": "assistant",
                        "content": "已收到新消息，上一轮未写入任务。", "cards": [],
                        "created": now(), "runtime": "direct", "model": "",
                    },
                }
                if include_state:
                    from .server import snapshot
                    out["state"] = snapshot(db, store.root)
                return out
            asst_id = uid()
            done_stamp = now()
            if task_target or node_target:
                current = (
                    _locked_task(db, thread_id, clean_focused, target_line)
                    if task_target
                    else _focused_task(db, clean_focused, target_line)
                )
                if not current or current != (task_target or node_target) or (not raw_clean and not attachment_ids):
                    reply_txt = "任务或会话已变更，未写入指令。请重新选择任务。"
                    cards_out: list[dict] = []
                    direct_runtime = "direct"
                elif task_target:
                    reply_txt, cards_out, direct_followup, ct = _continue_locked_task(
                        db, current, clean_focused or {}, clean_text, attachment_ids, referenced_task_ids,
                        delivery_mode=eff_delivery_mode,
                    )
                    direct_cancel_targets.extend(ct)
                    direct_task_id = str(current["id"])
                    direct_runtime = f"direct:{current.get('agent') or ''}"
                else:
                    reply_txt, ct, pending_graph_event = _interject_node(
                        db, current, clean_text, attachment_ids=attachment_ids,
                        referenced_task_ids=referenced_task_ids, delivery_mode=eff_delivery_mode,
                    )
                    direct_cancel_targets.extend(ct)
                    direct_task_id = str(current["id"])
                    cards_out = [{"kind": "bot_task", "id": direct_task_id, "line": current["line"], "direct": True}]
                    direct_runtime = f"direct:{current.get('agent') or ''}"
                    if pending_graph_event is not None:
                        from . import secretary_graph as _sg_ni
                        from .store import after_commit as _ac_ni
                        _m_ni, _p_ni = pending_graph_event
                        _ac_ni(lambda m=_m_ni, p=_p_ni: _sg_ni.publish_graph_event(m, p))
                asst_model = ""
            else:
                from . import bot_group, secretary_prep, uploads
                from .store import confirm as _confirm_tasks, create_candidate, save_task_params
                direct_line = (
                    target_line
                    if (target_line and db.execute("SELECT 1 FROM lines WHERE id=?", (target_line,)).fetchone())
                    else "personal"
                )
                first_line = next((ln.strip() for ln in clean_text.splitlines() if ln.strip()), "")
                title = first_line[:80] or "直连会话"
                cid = create_candidate(
                    db,
                    {
                        "line": direct_line,
                        "title": title,
                        "body": clean_text,
                        "criteria": "",
                        "flow": "direct",
                        "agent": direct_agent_spec,
                        "reviewer": direct_agent_spec,
                    },
                    source="直连代理",
                    external="direct-" + user_msg_id,
                )
                bot_group.stamp_task_owner_from_thread(db, cid, thread_id)
                if attachment_ids:
                    pub_ids = [str(a.get("id") or "") for a in public_atts if a.get("id")]
                    if pub_ids:
                        uploads.bind_attachments(db, cid, direct_line, pub_ids)
                if direct_params:
                    save_task_params(db, cid, direct_params)
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?, '1')", ("task_direct_proxy:" + cid,))
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?, 'full')", ("task_mode:" + cid,))
                db.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES(?, ?)",
                    ("task_phases:" + cid, json.dumps(["直接回复"], ensure_ascii=False)),
                )
                db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + cid,))
                _confirm_tasks(db, [{"id": cid, "version": 1}])
                try:
                    secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                except Exception:
                    pass
                direct_task_id = cid
                direct_auto_started = True
                direct_runtime = f"direct:{direct_agent_spec}"
                asst_model = str(direct_params.get("model") or "")
                reply_txt = f"已直连 {direct_engine_label} 开始执行。"
                cards_out = [{"kind": "task", "id": cid, "direct": True}]
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (asst_id, thread_id, "assistant", reply_txt, direct_runtime, asst_model, "[]", json.dumps(cards_out, ensure_ascii=False), done_stamp),
            )
            db.execute(
                "UPDATE agent_threads SET runtime=?,updated=? WHERE id=?",
                (direct_runtime, done_stamp, thread_id),
            )
            updated_thread = get_thread(db, thread_id)
            state = None
            if include_state:
                from .server import snapshot
                state = snapshot(db, store.root)
        if direct_cancel_targets:
            try:
                from . import agents as _agents_cancel
                _agents_cancel.cancel_and_reset_interrupted(direct_cancel_targets)
            except Exception:
                pass
        if direct_auto_started or direct_task_id or direct_cancel_targets:
            try:
                from . import agents as _agents_wake
                _agents_wake.wake_workers()
            except Exception:
                pass
        out = {
            "thread": updated_thread,
            "user_message": next(m for m in updated_thread["messages"] if m["id"] == user_msg_id),
            "assistant_message": next(m for m in updated_thread["messages"] if m["id"] == asst_id),
            "auto_started": direct_auto_started,
        }
        if direct_task_id:
            out["direct_task_id"] = direct_task_id
        if direct_cancel_targets:
            out["interrupted"] = True
        if direct_followup:
            out["followup"] = direct_followup
        if include_state:
            out["state"] = state
        return out
    if is_bot_th:
        engine = str(cli_agent or "auto").strip() or "auto"
        executor = "model:" + clean_pid if explicit_pid and clean_pid != "chat" else engine
        if clean_pid == "chat" or status.get("configured_mode") == "local" or runtime_override == "local-deterministic":
            engine = "local"
        elif explicit_pid:
            engine = "model:" + clean_pid
        elif engine == "auto":
            if not (status.get("has_enabled_agent") or status.get("provider_ready")):
                engine = "local"
            elif active_prov and preferred == "provider-direct":
                engine = "model:" + active_prov["id"]
        if explicit_pid and engine.startswith("model:") and not norm_params.get("model"):
            # Both independent opinions must use this turn's provider model.
            resolved_model = effective_model_arg or (active_prov or {}).get("model")
            if resolved_model:
                norm_params = {**norm_params, "model": resolved_model}
        routed = harness.turn(
            store, text=clean_text, line=target_line, history=history, engine=engine,
            params=norm_params, attachments=resolved_atts, runner=cli_qa_runner_fn, focus=model_focus,
            references=referenced_tasks, executor=executor, reference_ids=ref_items_chat,
            inherit_project_exec=inherit_project_exec, inspection=inspection, user_authored=bool(raw_clean),
            audit=intent_trace, workspace_action=workspace_action, burst=burst_env,
            approval_mode=effective_approval_mode,
        )
        if routed is None:
            if engine in ("local", "none", "chat"):
                message = "请先选择可用的秘书模型。"
            elif intent_trace.get("result") == "timeout":
                message = "所选模型响应超时，本次未执行任何改动；请稍后重试。"
            else:
                message = "暂时无法连接所选模型，请稍后重试。"
            routed = (message, [], "local-deterministic", norm_params.get("model", ""))
        reply_text, cards, actual_runtime, routed_model = routed
        traces = []
        chosen_model = routed_model or chosen_model
        live_verified = actual_runtime != "local-deterministic"
    elif not attachment_ids and (_SCHEDULE_LIST_INTENT_RE.search(clean_text) or _SCHEDULE_INTENT_RE.search(clean_text)):
        actual_runtime = "local-deterministic"
        reply_text, traces, cards = run_local_deterministic_turn(
            store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
        )
    elif preferred == "provider-direct" and active_prov:
        use_ac = providers.is_model_agent_core_enabled(active_prov, norm_params)
        try:
            reply_text, traces, cards = run_provider_direct_turn(
                store, target_line, llm_user_text, history, chosen_model, active_prov,
                effort=norm_params.get("effort", ""),
                page_context=clean_ctx,
                thread_id=thread_id,
                use_agent_core=use_ac,
                focused_context=clean_focused,
                referenced_tasks=referenced_tasks,
                allowed_lines=allowed_lines,
            )
            live_verified = True
        except Problem as exc:
            fallback_note = f"{active_prov['label']} 调用未通过（{exc}），已自动降级本地确定性编排。\n\n"
            actual_runtime = "local-deterministic"
            reply_text, traces, cards = run_local_deterministic_turn(
                store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id,
                focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
            )
    elif preferred == "codex-deepseek":
        codex_text = llm_user_text
        if referenced_tasks:
            from . import collab as _collab_cx
            ref_cx = _collab_cx.format_referenced_tasks_prompt_block(referenced_tasks)
            if ref_cx:
                codex_text = ref_cx + "\n" + llm_user_text
        try:
            reply_text, traces, cards = run_codex_deepseek_turn(store, target_line, codex_text, history, chosen_model)
            live_verified = True
        except Problem as exc:
            if status["deepseek_key_configured"]:
                fallback_note = f"Codex CLI 调用未通过（{exc}），已自动切换 DeepSeek 直连工具引擎。\n\n"
                actual_runtime = "deepseek-direct"
                reply_text, traces, cards = run_deepseek_direct_turn(
                    store, target_line, llm_user_text, history, chosen_model, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, referenced_tasks=referenced_tasks, allowed_lines=allowed_lines,
                )
                live_verified = True
            else:
                raise
    elif preferred == "deepseek-direct":
        reply_text, traces, cards = run_deepseek_direct_turn(
            store, target_line, llm_user_text, history, chosen_model, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, referenced_tasks=referenced_tasks, allowed_lines=allowed_lines,
        )
        live_verified = True
    else:
        reply_text, traces, cards = run_local_deterministic_turn(
            store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
        )

    if fallback_note:
        reply_text = fallback_note + reply_text

    # Keep proposals and their message atomic. Never infer a Bot confirmation target from unrelated pending work.
    with store.tx() as db:
        decision_line = intent_trace.get("line", target_line)
        if scope:
            scope.verify(db, decision_line)
            if not scope.is_latest(db):
                if intent_trace.get("private"):
                    from . import context_engine
                    context_engine.mark_user_turn_private(db, user_msg_id)
                # A late HTTP response must not become the next visible answer,
                # move the conversation cursor or teach this Bot. Preserve the
                # response shape for clients with an outstanding send.
                current = get_thread(db, thread_id)
                out = {
                    "thread": current, "superseded": True,
                    "user_message": next(m for m in current["messages"] if m["id"] == user_msg_id),
                    "assistant_message": {"id": "", "thread": thread_id, "role": "assistant",
                                          "content": "已收到新消息，上一轮未写入任务。", "cards": [],
                                          "created": now(), "runtime": "local-deterministic", "model": ""},
                }
                if followup:
                    out["followup"] = followup
                if include_state:
                    from .server import snapshot
                    out["state"] = snapshot(db, store.root)
                return out
        if scope and intent_trace.get("result") == "unavailable_reference" and (node_target or task_target):
            current = (_locked_task(db, thread_id, clean_focused, target_line) if task_target else
                       _focused_task(db, clean_focused, target_line))
            if current != (task_target or node_target):
                intent_trace["result"] = "stale"
                reply_text = "任务已更新，未写入指令。请刷新后重新选择。"
        if scope and live_verified and intent_trace.get("stop"):
            from . import intent_memory
            reply_text = intent_memory.stop(db, thread_id, intent_trace)
        if task_target and live_verified and intent_trace.get("intent") in ("chat", "clarify", "inspect", "workspace", "status"):
            followup["mode"] = "chat"
        if task_target and isinstance(reply_text, (harness.Draft, harness.DraftBatch)):
            reply_text, cards = "请确认要继续当前任务还是另开一项任务。", []
        elif isinstance(reply_text, harness.GoalProposal):
            gp_obj = reply_text
            cards = [{
                "kind": "goal_blueprint",
                "line": gp_obj.line,
                "line_name": gp_obj.line_name,
                "title": gp_obj.title,
                "intent": gp_obj.intent,
                "summary": gp_obj.summary,
                "criteria": list(gp_obj.criteria or []),
            }]
            where_g = f"在「{gp_obj.line_name}」" if gp_obj.line_name else ""
            reply_text = f"已{where_g}为你准备目标工程立项卡「{gp_obj.title}」，点击下方按钮即可拆解并核对验收标准后启动。"
        elif isinstance(reply_text, harness.DraftRevision):
            from . import secretary_tools as _st_rev
            revision = reply_text
            if (
                not scope
                or not live_verified
                or task_target
                or node_target
                or not _st_rev.is_candidate_editable(db, scope, revision.cid, target_line)
            ):
                reply_text, cards = "当前会话无法补充这份草案。", []
            else:
                scope.verify(db, revision.line, latest=True)
                reply_text, cards = revision.persist(db)
            if not cards:
                intent_trace.update(result="stale", intent="clarify")
                intent_trace.pop("draft_meta", None)
        elif isinstance(reply_text, harness.Draft):
            draft_obj = reply_text
            draft_line = str(draft_obj.data.get("line") or decision_line or "").strip()
            allow_auto_start = bool(
                effective_approval_mode in ("turbo", "sandbox")
                and is_bot_th
                and allowed_lines is None
                and live_verified
                and raw_clean
                and not intent_trace.get("private")
                and draft_obj.auto_start_eligible
            )
            reply_text, cards = draft_obj.persist(
                db, thread_id, user_msg_id,
                auto_start=allow_auto_start,
                approval_mode=effective_approval_mode,
            )
            if not cards:
                intent_trace.update(result="draft_failed", intent="clarify")
            else:
                if scope and draft_line and cards[0].get("id"):
                    db.execute(
                        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                        ("draft_binding:" + str(cards[0]["id"]), scope.binding(draft_line)),
                    )
                if draft_obj.auto_started:
                    intent_trace["auto_started"] = True
                    intent_trace.setdefault("trace_detail", {})["auto_started"] = True
                    try:
                        from . import secretary_prep as _sp_as
                        _sp_as.sync_matters_from_sources(db, store_root=store.root)
                    except Exception:
                        pass
        elif isinstance(reply_text, harness.DraftBatch):
            batch_cards: list[dict] = []
            batch_texts: list[str] = []
            batch_lines: list[str] = []
            batch_metas: list[dict] = []
            any_auto_started = False
            for idx_b, d_obj in enumerate(reply_text.drafts):
                d_line = str(d_obj.data.get("line") or "").strip()
                if scope and d_line:
                    scope.verify(db, d_line, latest=True)
                has_foreign_b = bool(
                    intent_trace.get("private")
                    or intent_trace.get("reference_only")
                    or any(a.get("source_line") not in ("", "personal", d_line) for a in resolved_atts)
                    or any(r.get("line") not in ("", d_line) for r in referenced_tasks)
                    or (model_focus and model_focus.get("line") not in ("", "personal", d_line))
                )
                allow_as_b = bool(
                    effective_approval_mode in ("turbo", "sandbox")
                    and is_bot_th
                    and allowed_lines is None
                    and live_verified
                    and raw_clean
                    and not has_foreign_b
                    and d_obj.auto_start_eligible
                )
                ext_sfx = "" if idx_b == 0 else f":{idx_b + 1}"
                txt_b, cards_b = d_obj.persist(
                    db, thread_id, user_msg_id,
                    auto_start=allow_as_b,
                    external_suffix=ext_sfx,
                    approval_mode=effective_approval_mode,
                )
                if cards_b:
                    c0 = dict(cards_b[0])
                    if d_line:
                        c0["line"] = d_line
                        c0["line_name"] = str((d_obj.route or {}).get("line_name") or "")
                        if d_line not in batch_lines:
                            batch_lines.append(d_line)
                        if scope and c0.get("id"):
                            d_bind_val = scope.binding(d_line)
                            c0["binding"] = d_bind_val
                            db.execute(
                                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                                ("draft_binding:" + str(c0["id"]), d_bind_val),
                            )
                    batch_cards.append(c0)
                    batch_texts.append(txt_b)
                    batch_metas.append({
                        "line": d_line,
                        "summary": str(d_obj.data.get("body") or d_obj.data.get("title") or "")[:320],
                        "draft_only": not bool(d_obj.auto_start_eligible),
                        "bound_atts": list(d_obj.data.get("attachments") or ()),
                        "card": c0,
                    })
                    if d_obj.auto_started:
                        any_auto_started = True
            cards = batch_cards
            if not cards:
                reply_text = "草案未保存，请核对项目和执行设置。"
                intent_trace.update(result="draft_failed", intent="clarify")
            else:
                reply_text = "\n".join(batch_texts)
                intent_trace["_batch_lines"] = batch_lines
                intent_trace["batch_draft_metas"] = batch_metas
                if len(batch_lines) == 1:
                    decision_line = batch_lines[0]
                    intent_trace["line"] = decision_line
                else:
                    decision_line = ""
                    intent_trace["line"] = ""
                    non_pers_b = [ln for ln in batch_lines if ln and ln != "personal"]
                    if non_pers_b:
                        ph_u = ",".join("?" for _ in non_pers_b)
                        if db.execute(f"SELECT 1 FROM lines WHERE id IN ({ph_u}) AND COALESCE(share,0)=0 LIMIT 1", tuple(non_pers_b)).fetchone():
                            intent_trace["hydrated_unshared"] = True
                if any_auto_started:
                    intent_trace["auto_started"] = True
                    intent_trace.setdefault("trace_detail", {})["auto_started"] = True
                    try:
                        from . import secretary_prep as _sp_as_b
                        _sp_as_b.sync_matters_from_sources(db, store_root=store.root)
                    except Exception:
                        pass
        elif isinstance(reply_text, task_recall.Continuation):
            from . import bot_hub
            target = reply_text
            focus = {"line":target.line, "linked_task_id":target.task_id, "revision":target.revision}
            current = _locked_task(db, thread_id, focus, target.line)
            cont_approval = (
                effective_approval_mode
                if explicit_approval
                else bot_hub.get_config(db)["approval_mode"]
            )
            cont_mode_row = (
                db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + target.task_id,)).fetchone()
                if cont_approval == "sandbox" else None
            )
            cont_mode_blocked = (
                cont_approval == "sandbox"
                and str((cont_mode_row[0] if cont_mode_row else "full") or "full").strip().lower() != "sandbox"
            )
            if (not current or not scope or not live_verified or not raw_clean or attachment_ids
                    or referenced_task_ids or allowed_lines is not None or task_target or node_target
                    or cont_approval == "review"
                    or cont_mode_blocked
                    or not task_recall.current(db, scope, history, target)):
                intent_trace.update(intent="clarify", result="stale")
                reply_text = "任务或设置已变化，没有追加指令。请核对最新状态。"
            else:
                db.execute("SAVEPOINT recalled_followup")
                try:
                    cont_text = (
                        burst_env.combined_text(clean_text)
                        if (burst_env and getattr(burst_env, "prior_texts", None) and not getattr(burst_env, "prior_attachments", None))
                        else clean_text
                    )
                    _, cards, followup, ct = _continue_locked_task(
                        db, current, {}, cont_text, [], [], delivery_mode=eff_delivery_mode
                    )
                    cancel_targets.extend(ct)
                    cards[0].update(kind="task", passive=True)
                    project_name = scope.projects[target.line][0]
                    f_mode = str(followup.get("mode") or "")
                    if f_mode == "steered":
                        reply_text = f"已将指令立即插队注入「{project_name}」原任务「{current['title'][:48]}」，正在重新执行。"
                    elif f_mode == "material":
                        reply_text = f"已将指令直接追加到「{project_name}」原任务「{current['title'][:48]}」。"
                    else:
                        reply_text = f"已将指令加入「{project_name}」原任务「{current['title'][:48]}」的执行队列。"
                    intent_trace["continued"] = True
                except Problem as exc:
                    db.execute("ROLLBACK TO recalled_followup")
                    intent_trace.update(intent="clarify", result="followup_failed")
                    reply_text = f"未能继续任务。{exc}"
                finally:
                    db.execute("RELEASE recalled_followup")
        elif isinstance(reply_text, secretary_pulse.NodeInterjection):
            latest = db.execute("SELECT id FROM agent_messages WHERE thread=? AND role='user' ORDER BY rowid DESC LIMIT 1",
                                (thread_id,)).fetchone()
            current = (_locked_task(db, thread_id, clean_focused, target_line) if task_target else
                       _focused_task(db, clean_focused, target_line))
            if (not current or current != (task_target or node_target) or not raw_clean or not live_verified
                    or not latest or latest[0] != user_msg_id):
                intent_trace["result"] = "stale"
                reply_text = ("任务或会话已变更，未写入指令。请重新选择任务。" if task_target else
                              "节点或会话已变更，未写入指令。请重新选择节点。")
            else:
                db.execute("SAVEPOINT node_interjection")
                pending_graph_event = None
                try:
                    material = clean_text
                    if reply_text.use_previous:
                        previous_id = history[-1]["id"] if history else ""
                        verified = scope.previous_plan(db, previous_id, current)
                        if not verified or verified != model_focus.get("previous_plan"):
                            raise Problem("上次方案已变化，请重新确认。",409)
                        if not collab.split_composer_text(clean_text)[1]:
                            material += "\n\n[附带上下文]"
                        material += "\n- 上轮方案（仅供理解指代，未被本轮选中的内容不授权）" + pack(verified)
                    if task_target:
                        reply_text, cards, followup, ct = _continue_locked_task(
                            db, current, clean_focused, material, attachment_ids, referenced_task_ids,
                            delivery_mode=eff_delivery_mode)
                        cancel_targets.extend(ct)
                    else:
                        reply_text, ct, pending_graph_event = _interject_node(
                            db, current, material, attachment_ids=attachment_ids,
                            referenced_task_ids=referenced_task_ids, delivery_mode=eff_delivery_mode)
                        cancel_targets.extend(ct)
                except Problem as exc:
                    intent_trace["result"] = "followup_failed"
                    pending_graph_event = None
                    db.execute("ROLLBACK TO node_interjection")
                    reply_text = f"未能继续任务。{exc}" if task_target else f"未能写入节点。{exc}"
                finally:
                    db.execute("RELEASE node_interjection")
                if pending_graph_event is not None:
                    from . import secretary_graph as _sg_ni
                    from .store import after_commit as _ac_ni
                    _m_ni, _p_ni = pending_graph_event
                    _ac_ni(lambda m=_m_ni, p=_p_ni: _sg_ni.publish_graph_event(m, p))
        elif isinstance(reply_text, secretary_pulse.WorkspaceRequest):
            has_context = bool(attachment_ids or referenced_task_ids or referenced_tasks or
                               (clean_focused or {}).get("focus_kind") not in (None, "", "bot_member"))
            is_ephemeral_pulse = reply_text.slots != ("group",)
            reply_text, cards = _workspace_reply(
                db, store.root, reply_text, thread_id=thread_id, message_id=user_msg_id,
                line=target_line, text=clean_text, has_context=has_context,
                allowed_lines=allowed_lines,
            )
        if (not is_bot_th and (actual_runtime != "provider-direct" or use_ac)
                and _CONFIRM_INTENT_RE.search(clean_text) and not any(c.get("kind") == "candidate" for c in cards)):
            cands = rows(
                db,
                "SELECT id FROM candidates WHERE status='pending' AND (?='' OR line=?) ORDER BY created DESC,rowid DESC LIMIT 2",
                (target_line, target_line),
            )
            for row in cands:
                cards.append({"kind": "candidate", "id": row["id"], "note": "须由本人点击确认"})
        done_stamp = now()
        if live_verified:
            ver_key = f"agent_verified:provider:{active_prov['id']}" if actual_runtime == "provider-direct" and active_prov else ("agent_verified:" + actual_runtime)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (ver_key, str(done_stamp)))
        asst_id = uid()
        if routed and live_verified and not cards and not is_ephemeral_pulse:
            inspection.save(db, asst_id)
        db.execute(
            "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
            (asst_id, thread_id, "assistant", reply_text, actual_runtime, chosen_model, pack(traces), pack(cards), done_stamp),
        )
        outcome = intent_trace.get("result", "ok" if live_verified else "unavailable")
        foreign = False
        if scope:
            # Materials and referenced tasks shared for just this turn must not
            # become global history, a learned example or a group memory.
            batch_line_set = set(intent_trace.get("_batch_lines") or ())
            if batch_line_set:
                foreign = bool(
                    intent_trace.get("private")
                    or intent_trace.get("reference_only")
                    or any(a.get("source_line") not in ("personal", *batch_line_set) for a in resolved_atts)
                    or any(r.get("line") not in batch_line_set for r in referenced_tasks)
                    or (model_focus and model_focus.get("title") and model_focus.get("line") not in batch_line_set)
                )
            else:
                foreign = bool(
                    intent_trace.get("private")
                    or intent_trace.get("reference_only")
                    or any(a.get("source_line") not in ("personal", decision_line) for a in resolved_atts)
                    or any(r.get("line") != decision_line for r in referenced_tasks)
                    or (model_focus and model_focus.get("title") and model_focus.get("line") != decision_line)
                )
            record_line = decision_line
            if intent_trace.get("private"):
                outcome = "private"
            elif intent_trace.get("isolate_rejected_turn") and not any(
                card.get("kind") in ("draft_project", "inspect_project") for card in cards
            ):
                if outcome != "ok":
                    intent_trace.setdefault("trace_detail", {})["conflict_reason"] = outcome
                outcome = "private"
            elif foreign and outcome not in ("unavailable", "private"):
                offered = any(card.get("kind") in ("draft_project", "inspect_project") for card in cards)
                if offered and not intent_trace.get("private"):
                    outcome = "offer"
                elif (
                    outcome == "ok"
                    and not decision_line
                    and not scope.locked
                    and not intent_trace.get("private")
                    and not intent_trace.get("reference_only")
                    and not referenced_tasks
                    and all(a.get("source_line") in ("personal", decision_line) for a in resolved_atts)
                    and model_focus
                    and model_focus.get("focus_kind") == "matter"
                ):
                    fl = str(model_focus.get("line") or "").strip()
                    if fl in ("", "personal"):
                        record_line = ""
                    elif fl in scope.projects:
                        record_line = fl
                    else:
                        outcome = "private"
                else:
                    if outcome != "ok":
                        intent_trace.setdefault("trace_detail", {})["conflict_reason"] = outcome
                    outcome = "private"
            scope.record(db, asst_id, intent_trace, record_line, outcome)
            consumed_orig = str(intent_trace.get("consumed_offer_origin") or "").strip()
            offer_cancelled = bool(intent_trace.get("offer_cancelled"))
            is_tool_loop_turn = str(intent_trace.get("harness_engine") or "") == "hybrid_v2"
            if consumed_orig and live_verified and intent_trace.get("result") != "draft_failed":
                db.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    ("offer_resolved:" + consumed_orig, asst_id),
                )
            from . import context_engine
            if intent_trace.get("private") or foreign or outcome == "private":
                context_engine.mark_user_turn_private(db, user_msg_id)
                if live_verified and (cards or consumed_orig) and not intent_trace.get("private"):
                    draft_meta = intent_trace.get("draft_meta") or {}
                    context_engine.settle_foreign_draft_working_state(
                        db,
                        thread_id=thread_id,
                        scope=scope,
                        cards=cards,
                        resolved_line=str(decision_line or intent_trace.get("topic_line") or ""),
                        bound_attachment_ids=draft_meta.get("bound_atts") or (),
                        consumed_offer_origin=consumed_orig,
                        offer_cancelled=offer_cancelled,
                        is_tool_loop=is_tool_loop_turn,
                        now_ts=done_stamp,
                    )
            elif live_verified and outcome in ("ok", "offer"):
                batch_metas_rt = intent_trace.get("batch_draft_metas")
                if isinstance(batch_metas_rt, list) and len(batch_metas_rt) > 1:
                    for idx_m, bm in enumerate(batch_metas_rt):
                        context_engine.reduce_turn_state(
                            db,
                            thread_id=thread_id,
                            scope=scope,
                            user_msg_id=user_msg_id,
                            asst_msg_id=asst_id,
                            user_text=clean_text,
                            reply_text=reply_text if isinstance(reply_text, str) else "",
                            intent=str(intent_trace.get("intent") or ""),
                            resolved_line=str(bm.get("line") or ""),
                            cards=[bm["card"]] if bm.get("card") else [],
                            current_attachments=resolved_atts if idx_m == 0 else [],
                            bound_attachment_ids=bm.get("bound_atts") or (),
                            topic_delta={"op": "switch"} if idx_m > 0 else intent_trace.get("topic_delta"),
                            offer_options=None,
                            reply_lang=intent_trace.get("reply_lang") if idx_m == 0 else None,
                            draft_summary=str(bm.get("summary") or ""),
                            draft_constraints=(),
                            draft_only=bool(bm.get("draft_only")),
                            is_private=bool(intent_trace.get("private")),
                            consumed_offer_origin=consumed_orig if idx_m == 0 else "",
                            offer_cancelled=offer_cancelled if idx_m == 0 else False,
                            is_tool_loop=is_tool_loop_turn,
                            now_ts=done_stamp,
                        )
                else:
                    draft_meta = intent_trace.get("draft_meta") or {}
                    context_engine.reduce_turn_state(
                        db,
                        thread_id=thread_id,
                        scope=scope,
                        user_msg_id=user_msg_id,
                        asst_msg_id=asst_id,
                        user_text=clean_text,
                        reply_text=reply_text if isinstance(reply_text, str) else "",
                        intent=str(intent_trace.get("intent") or ""),
                        resolved_line=str(decision_line or intent_trace.get("topic_line") or ""),
                        cards=cards,
                        current_attachments=resolved_atts,
                        bound_attachment_ids=draft_meta.get("bound_atts") or (),
                        topic_delta=intent_trace.get("topic_delta"),
                        offer_options=intent_trace.get("offer_options"),
                        reply_lang=intent_trace.get("reply_lang"),
                        draft_summary=str(draft_meta.get("summary") or ""),
                        draft_constraints=draft_meta.get("constraints") or (),
                        draft_only=bool(draft_meta.get("draft_only")),
                        is_private=bool(intent_trace.get("private")),
                        consumed_offer_origin=consumed_orig,
                        offer_cancelled=offer_cancelled,
                        is_tool_loop=is_tool_loop_turn,
                        now_ts=done_stamp,
                    )
            selected = task_target or node_target
            if selected and outcome == "ok" and intent_trace.get("intent") in ("chat", "clarify"):
                db.execute("INSERT INTO secretary_turn_targets VALUES(?,?,?,?)",
                           (asst_id,selected["id"],selected["revision"],selected.get("node","")))
        if intent_trace and live_verified and raw_clean and outcome == "ok":
            from . import intent_feedback, intent_memory
            intent_memory.record(db, thread_id, user_msg_id, asst_id, target_line,
                                 clean_text, intent_trace.get("intent"), intent_trace.get("correction"), audit=intent_trace)
            if intent_trace.get("auto_started") and cards:
                for c_item in cards:
                    if isinstance(c_item, dict) and c_item.get("kind") == "task" and c_item.get("id"):
                        intent_feedback.on_candidate_confirmed(db, str(c_item["id"]))
        if (
            intent_trace
            and live_verified
            and raw_clean
            and intent_trace.get("learning")
            and not intent_trace.get("repaired")
            and not intent_trace.get("private")
            and not intent_trace.get("reference_only")
            and (
                outcome == "ok"
                or (not target_line and intent_trace.get("result") is None and not referenced_tasks)
            )
        ):
            from . import intent_memory
            saved_learning = intent_memory.record_learning(
                db, thread_id, target_line,
                intent_trace["learning"], audit=intent_trace,
            )
            if saved_learning:
                intent_trace["learned_lesson"] = saved_learning
                detail = {**(intent_trace.get("trace_detail") or {}), "learned_lesson": saved_learning}
                try:
                    db.execute("UPDATE secretary_turn_traces SET detail_json=? WHERE reply=?", (pack(detail), asst_id))
                except Exception:
                    pass
        new_title = thread["title"]
        if not is_bot_th and not is_manual_title(db, "thread", thread_id) and is_trivial_title(thread["title"]):
            snippet = derive_task_title(clean_text, limit=28)
            if snippet and not is_minor_followup_prompt(snippet):
                new_title = snippet
        db.execute(
            "UPDATE agent_threads SET title=?,runtime=?,updated=? WHERE id=?",
            (new_title, actual_runtime, done_stamp, thread_id),
        )
        if not is_bot_th:
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "thread", thread_id, store_root=store.root)
            except Exception:
                pass
        if (scope and not foreign and live_verified and not is_ephemeral_pulse and outcome == "ok" and intent_trace.get("may_sync")
                and not (not decision_line and intent_trace.get("hydrated_unshared"))
                and scope.can_sync(db, decision_line) and not referenced_tasks and not resolved_atts
                and not intent_trace.get("feedback_signal")
                and intent_trace.get("intent") not in ("status", "inspect")):
            try:
                from . import bot_group
                bot_group.record_turn_context_sync(
                    db,
                    thread_id=thread_id,
                    user_text=clean_text,
                    reply_text=reply_text,
                    turn_id=asst_id,
                    focused_context=clean_focused,
                )
            except Exception:
                pass
        updated_thread = get_thread(db, thread_id)
        state = None
        if include_state:
            from .server import snapshot
            state = snapshot(db, store.root)
    if cancel_targets:
        try:
            from . import agents as _agents_cancel
            _agents_cancel.cancel_and_reset_interrupted(cancel_targets)
        except Exception:
            pass
    if (intent_trace.get("auto_started") or intent_trace.get("continued") or cancel_targets
            or (isinstance(followup, dict) and followup.get("mode") in ("queued", "followup", "steered", "material"))):
        try:
            from . import agents as _agents_wake
            _agents_wake.wake_workers()
        except Exception:
            pass
    out = {
        "thread": updated_thread,
        "user_message": next(m for m in updated_thread["messages"] if m["id"] == user_msg_id),
        "assistant_message": next(m for m in updated_thread["messages"] if m["id"] == asst_id),
    }
    if cancel_targets:
        out["interrupted"] = True
    if followup:
        out["followup"] = followup
    if include_state:
        out["state"] = state
    return out
