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
    "bot": "当前位于「Veeco Bot」第一层总代理对话视图：你负责帮用户管理全局上下文（站内任务、未竟雷达、飞书消息与 Team 协作），按用户配置的策略插槽降噪并优先给出简洁判断；即便当前正聚焦某条事项卡片，只要用户附带截图/文件、反馈缺陷异常或提出需要排查/分析的实质问题（而非「这条怎么处理/该怎么回」类卡片分诊），也应调用 draft_candidate 起草任务草案并由用户 1 键确认，确认后继续在本对话内跟进进度与交付结果。",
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
                bot_block = bot_hub.build_bot_prompt_summary(bdb, store.root, line=line, focused_context=focused_context, user_text=user_text, thread_id=thread_id)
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


def run_provider_direct_turn(store: Store, line: str, user_text: str, history: list[dict], model: str, provider_cfg: dict, *, chat_fn=None, effort: str = "", page_context: str = "agent", thread_id: str = "", use_agent_core: bool = False, focused_context: dict | None = None, referenced_tasks: list[dict] | None = None):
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
                    bot_ctx = bot_hub.build_bot_prompt_summary(bdb, store.root, line=line, focused_context=focused_context, user_text=user_text, thread_id=thread_id)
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
    messages = [{"role": "system", "content": _system_prompt(store, line, user_text=user_text, runtime_label=prov_label, model_name=model, page_context=page_context, thread_id=thread_id, focused_context=focused_context, referenced_tasks=referenced_tasks)}]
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


def run_deepseek_direct_turn(store: Store, line: str, user_text: str, history: list[dict], model: str, *, chat_fn=None, page_context: str = "agent", thread_id: str = "", focused_context: dict | None = None, referenced_tasks: list[dict] | None = None):
    """Execute multi-round DeepSeek Chat Completions tool calling using ScopedToolbox."""
    caller = chat_fn or call_deepseek_chat
    toolbox = ScopedToolbox(store, line=line, thread_id=thread_id)
    messages = [{"role": "system", "content": _system_prompt(store, line, user_text=user_text, runtime_label="DeepSeek", model_name=model, page_context=page_context, thread_id=thread_id, focused_context=focused_context, referenced_tasks=referenced_tasks)}]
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


_BOT_CONCRETE_FIX_RE = re.compile(
    r"(?:(?:新建|创建|建个|起草|交办|派工|拆成|分发|派发).{0,8}任务|\bcreate\s+task\b"
    r"|(?:开发|实现|修复|修掉|修一下|修好|修个|重构|排查|调试|写一个|改一下|改成|改为|换成|替换成?|调整|调大|调小|优化|完善|补齐|补上|补充|新增|添加|加一个|加上|去掉|删掉|删除|移除|隐藏|挪到|移到|对齐|统一|拆分|合并|接入|升级|适配|\bfix\b|\bimplement\b|\brefactor\b|\breplace\b)"
    r"|(?:可以|能否|能不能|麻烦|帮我|请).{0,14}(?:换|改|修|调|加|删|去|排查|优化|分发|派发))",
    re.I,
)
_BOT_ACTION_TASK_RE = re.compile(
    r"(?:(?:新建|创建|建个|起草|交办|派工|拆成|分发|派发).{0,8}任务|\bcreate\s+task\b"
    r"|(?:帮我|请|麻烦)?(?:开发|实现|修复|修掉|修一下|修好|修个|重构|排查|调试|写一个|改一下|改成|改为|换成|替换成?|调整|调大|调小|优化|完善|补齐|补上|补充|新增|添加|加一个|加上|去掉|删掉|删除|移除|隐藏|挪到|移到|对齐|统一|拆分|合并|接入|升级|适配|支持|做个|处理一下|解决|\bfix\b|\bimplement\b|\brefactor\b|\breplace\b)"
    r"|(?:可以|能否|能不能|麻烦|帮我|请).{0,14}(?:换|改|修|调|加|删|去|做|写|查|排查|优化|处理|分发|派发))",
    re.I,
)
_BOT_DEFECT_REPORT_RE = re.compile(
    r"(?:有问题|出问题|异常|报错|错误|崩溃|卡住|卡死|闪退|失效|不生效|没反应|点不动|打不开|加载不出|空白|看不清|看不见|太暗|太亮|对比度|黑底|白底|样式|错位|重叠|遮挡|截断|丢失|漏了|重复了|不对|不正常|不太一样|不一致|怎么回事|咋回事|什么原因|\bbug\b|\berror\b|\bissue\b|\bbroken\b)",
    re.I,
)
_BOT_QUESTION_INTENT_RE = re.compile(
    r"(?:[?？]|为什么|为啥|为何|怎么|如何|是不是|会不会|有没有|能不能|可不可以|哪里|哪儿|哪个|哪边|查一下|看一下|帮看|帮查|分析|评估|核对|对比|确认一下)",
    re.I,
)
_BOT_FOCUSED_CARD_TRIAGE_RE = re.compile(
    r"^(?:这(?:条|个|件|项|张卡片?)|当前(?:这条|这个|事项|卡片))?(?:怎么处理|如何处理|该怎么回|怎么回|要回复什么|建议怎么处理|帮我看看这条)(?:比较合适|比较好|合适|好|呢)?[?？!！。\s]*$",
    re.I,
)
_BOT_GREETING_RE = re.compile(
    r"^(?:你好|您好|嗨|哈喽|在吗|早安|晚上好|谢谢|多谢|辛苦了|好的|收到|明白|ok|hi|hello|hey|thanks?)[!！。？?~\s]*$",
    re.I,
)
_BOT_DAILY_BRIEFING_RE = re.compile(
    r"(?:请|麻烦)?\s*(?:给我|帮我|发我|来)?\s*(?:看看|看一下|整理|生成)?\s*"
    r"(?:一份)?\s*(?:今日|今天的?)(?:工作)?简报[吧呢？?！!。\s]*"
)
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
    title = re.sub(r"[。！？!?]+$", "", first_line)[:36] or "新建待确认交办"
    final_body = (body + att_suffix) if (body and att_suffix) else (raw_full or title)
    return title, final_body, flow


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
        from . import bot_hub
        fc_bot_id = str((focused_context or {}).get("bot_id") or "").strip() if isinstance(focused_context, dict) else ""
        with store.tx() as bdb:
            nl_res = bot_hub.try_apply_nl_policy_command(
                bdb, text, line=line, thread_id=thread_id, bot_id=fc_bot_id
            )
        if nl_res:
            return nl_res["reply"], traces, []
        fc = focused_context if isinstance(focused_context, dict) and str(focused_context.get("title") or focused_context.get("node_slug") or "").strip() else None
        if fc and str(fc.get("focus_kind") or "").strip().lower() == "node":
            node_slug = str(fc.get("node_slug") or fc.get("title") or "").strip()
            linked_tid = str(fc.get("linked_task_id") or "").strip()
            matter_id = str(fc.get("matter_id") or "").strip()
            node_id = str(fc.get("node_id") or "").strip()
            task_action = "noted"
            escalated_info = None
            if linked_tid:
                try:
                    from . import collab as _collab_ij
                    from .store import continue_task, maybe_escalate_task_to_build, task_phases as _task_phases_ac
                    stamp = now()
                    with store.tx() as ndb:
                        trow = one(ndb, "SELECT id, line, status, stage FROM tasks WHERE id=?", (linked_tid,))
                        if trow:
                            t_status = str(trow["status"] or "").strip().lower()
                            ij_ref_items = _collab_ij.extract_task_ref_items(
                                text,
                                referenced_task_ids,
                                exclude_task_id=linked_tid,
                            )
                            ij_ref_ids = [r["id"] for r in ij_ref_items]
                            if t_status == "done":
                                before_c = one(ndb, "SELECT flow FROM candidates WHERE id=?", (linked_tid,))
                                cont_payload = {"prompt": f"[节点追问 · {node_slug}] {text[:4000]}"}
                                if ij_ref_ids:
                                    cont_payload["referenced_task_ids"] = ij_ref_ids
                                continue_task(ndb, linked_tid, cont_payload)
                                after_c = one(ndb, "SELECT flow FROM candidates WHERE id=?", (linked_tid,))
                                if before_c and after_c and before_c["flow"] != after_c["flow"] and after_c["flow"] == "build":
                                    escalated_info = {
                                        "upgraded": True,
                                        "old_flow": str(before_c["flow"] or ""),
                                        "new_flow": "build",
                                        "phases": _task_phases_ac(ndb, linked_tid, "build"),
                                    }
                                task_action = "continued"
                            else:
                                if ij_ref_items:
                                    _collab_ij.bind_task_references(ndb, linked_tid, trow["line"], ij_ref_items)
                                ndb.execute(
                                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                                    (linked_tid, "material", f"[节点插话 · {node_slug}] {text[:1200]}", stamp),
                                )
                                escalated_info = maybe_escalate_task_to_build(ndb, linked_tid, text, source="interject")
                                if t_status in ("blocked", "waiting", "failed", "paused"):
                                    ndb.execute(
                                        "DELETE FROM meta WHERE key IN (?, ?)",
                                        ("task_question:" + linked_tid, "takeover:" + linked_tid),
                                    )
                                    ndb.execute(
                                        "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                                        (linked_tid, "resume", f"节点插话触发解阻续跑（{node_slug}）", stamp),
                                    )
                                    ndb.execute(
                                        "UPDATE tasks SET status='queued', lease='', tries=0, wake=0, reason='', updated=? WHERE id=?",
                                        (stamp, linked_tid),
                                    )
                                    task_action = "unblocked"
                                else:
                                    task_action = "queued_material"
                except Exception:
                    pass
            if matter_id and node_id:
                try:
                    from . import secretary_graph
                    stamp = now()
                    with store.tx() as ndb:
                        if escalated_info:
                            m_row = one(ndb, "SELECT * FROM bot_matters WHERE id=?", (matter_id,))
                            if m_row:
                                secretary_graph.ensure_auto_projected_graphs(ndb, [m_row])
                        if task_action in ("unblocked", "continued"):
                            ndb.execute(
                                "UPDATE bot_task_nodes SET status='running', error_summary='', progress_text=?, updated_at=? WHERE matter_id=? AND id=?",
                                (f"已解阻并注入指令：{text[:80]}", stamp, matter_id, node_id),
                            )
                            blocked_cnt_row = one(
                                ndb,
                                "SELECT COUNT(*) AS c FROM bot_task_nodes WHERE matter_id=? AND status='blocked'",
                                (matter_id,),
                            )
                            blocked_cnt = int(blocked_cnt_row["c"] or 0) if blocked_cnt_row else 0
                            done_cnt_row = one(
                                ndb,
                                "SELECT COUNT(*) AS c FROM bot_task_nodes WHERE matter_id=? AND status='done'",
                                (matter_id,),
                            )
                            total_cnt_row = one(ndb, "SELECT COUNT(*) AS c FROM bot_task_nodes WHERE matter_id=?", (matter_id,))
                            done_cnt = int(done_cnt_row["c"] or 0) if done_cnt_row else 0
                            total_cnt = int(total_cnt_row["c"] or 0) if total_cnt_row else 0
                            if total_cnt >= 2:
                                new_sub = "blocked" if blocked_cnt > 0 else "running"
                                ndb.execute(
                                    "UPDATE bot_matters SET sub_bucket=?, one_line_meta=?, updated_at=? WHERE id=? AND bucket='tracking'",
                                    (new_sub, f"{done_cnt}/{total_cnt}", stamp, matter_id),
                                )
                        else:
                            ndb.execute(
                                "UPDATE bot_task_nodes SET progress_text=?, updated_at=? WHERE matter_id=? AND id=?",
                                (f"已注入插话：{text[:80]}", stamp, matter_id, node_id),
                            )
                    ev_payload = {"type": "node_interject", "node_id": node_id, "text": text[:160], "action": task_action, "ts": stamp}
                    if escalated_info:
                        ev_payload["escalated_flow"] = "build"
                        ev_payload["phases"] = list(escalated_info.get("phases") or [])
                    secretary_graph.publish_graph_event(matter_id, ev_payload)
                except Exception:
                    pass
            esc_suffix = ""
            if escalated_info and escalated_info.get("phases"):
                esc_suffix = f"\n\n已检测到实现意图，自动将流程升级为研发实现（`{' → '.join(escalated_info['phases'])}`）。"
            if task_action == "unblocked":
                reply_msg = (
                    f"已将指令直接注入节点 **{node_slug}** 并解除阻塞重新唤醒执行：「{text[:160]}」。\n\n"
                    f"该任务已重新入队并带入你的补充指令，实时输出将在上方流式刷新。{esc_suffix}"
                )
            elif task_action == "continued":
                reply_msg = (
                    f"已将指令直接注入节点 **{node_slug}** 并发起续做回合：「{text[:160]}」。\n\n"
                    f"新回合已入队执行，实时输出将在上方流式刷新。{esc_suffix}"
                )
            else:
                reply_msg = (
                    f"已将指令直接注入节点 **{node_slug}**：「{text[:160]}」。\n\n"
                    f"该补充指令已写入本轮任务材料，将在当前步骤推进或下一阶段流转时自动带入生效。{esc_suffix}"
                )
            return reply_msg, traces, toolbox.emitted_cards
        has_att_marker = bool(_ATTACHMENT_BLOCK_RE.search(text))
        clean_bot_text = _ATTACHMENT_BLOCK_RE.sub("", text).strip()
        if not fc and re.search(r"(?:@全组进度|全组(?:进度|状态|记忆)|其他\s*bot|大家(?:各自)?的?进度)", clean_bot_text, re.I):
            try:
                from . import bot_group
                with store.read() as gdb:
                    cur_mem = bot_group.find_member_by_thread(gdb, thread_id)
                    eff_line = (cur_mem or {}).get("line") or line
                    gp = bot_group.build_group_payload(gdb, line=eff_line, store_root=store.root)
                members = gp.get("members") or []
                mems = gp.get("shared_memories") or []
                lines_reply = ["基于全组共享上下文，当前 Bot Group 成员实时进度如下："]
                for bm in members:
                    tag = "（主 Bot）" if bm.get("is_master") else f"（{bm.get('line_name') or '全部工作线'} · {bm.get('status_label') or '就绪'}）"
                    lines_reply.append(f"- **{bm.get('name')}**{tag}：{bm.get('focus_title') or bm.get('role') or '待命'}")
                if mems:
                    lines_reply.append("\n近期全组共享记忆：")
                    for sm in mems[:5]:
                        lines_reply.append(f"- [{sm.get('bot_name')}] {sm.get('summary')}")
                return "\n".join(lines_reply), traces, toolbox.emitted_cards
            except Exception:
                pass
        wants_create_task = bool(re.search(r"(?:新建|创建|起草|交办|拆成|分发|派发).{0,8}任务|\bcreate\s+task\b", clean_bot_text, re.I))
        has_defect_report = bool(_BOT_DEFECT_REPORT_RE.search(clean_bot_text))
        has_concrete_fix = wants_create_task or has_defect_report or bool(_BOT_CONCRETE_FIX_RE.search(clean_bot_text))
        is_briefing_query = (
            bool(re.search(r"(?:帮我判断|先处理|待拍板|汇总|总结|简报|有什么消息|收到什么|飞书|策略|概览|进度如何|status|briefing)", clean_bot_text, re.I))
            and not has_concrete_fix
            and not has_att_marker
        )
        is_focused_card_triage = (
            bool(fc)
            and not has_att_marker
            and not has_concrete_fix
            and bool(_BOT_FOCUSED_CARD_TRIAGE_RE.match(clean_bot_text))
        )
        has_focused_question = (
            bool(fc)
            and not is_focused_card_triage
            and not is_briefing_query
            and len(clean_bot_text) >= 4
            and bool(_BOT_QUESTION_INTENT_RE.search(clean_bot_text))
        )
        is_bot_action_task = (
            has_att_marker
            or has_concrete_fix
            or has_focused_question
            or bool(_BOT_ACTION_TASK_RE.search(clean_bot_text))
        ) and not (
            bool(_CONFIRM_INTENT_RE.search(clean_bot_text))
            or bool(_GOAL_INTENT_RE.search(clean_bot_text))
            or bool(_SCHEDULE_INTENT_RE.search(clean_bot_text))
            or bool(_SCHEDULE_LIST_INTENT_RE.search(clean_bot_text))
            or bool(_KB_CONNECT_INTENT_RE.search(clean_bot_text))
        )
        if (
            fc
            and not is_bot_action_task
            and not is_briefing_query
            and not (not has_att_marker and _BOT_GREETING_RE.match(clean_bot_text))
            and not re.search(r"(?:全局|全部|所有待拍板|全部消息|工作台概览)", clean_bot_text, re.I)
        ):
            src_lbl = {"local": "站内", "feishu": "飞书", "team": "Team"}.get(str(fc.get("source") or ""), str(fc.get("source") or "站内"))
            bkt_lbl = {"action_required": "待拍板", "in_progress": "进行中", "inbox_digest": "信息摘要", "completed": "已完成"}.get(str(fc.get("bucket") or ""), "")
            fc_title = str(fc.get("title") or "").strip()
            fc_summary = str(fc.get("summary") or "").strip()
            fc_why = str(fc.get("why_care") or "").strip()
            fc_draft = str(fc.get("draft") or "").strip()
            out_lines = [
                f"已关联当前聚焦卡片：**[{src_lbl}] {fc_title}**" + (f"（{bkt_lbl}）" if bkt_lbl else ""),
            ]
            if fc_why:
                out_lines.append(f"- **关键判断**：{fc_why}")
            if fc_summary and fc_summary != fc_title:
                out_lines.append(f"- **当前内容**：{fc_summary[:260]}")
            if fc_draft:
                out_lines.append(f"- **现有拟稿**：{fc_draft[:260]}")
            out_lines.append("")
            if str(fc.get("source") or "") == "feishu":
                out_lines.append("建议动作：可在右侧抽屉直接微调回复后 **1 键发送飞书**，或点击 **转为任务** 纳入项目跟进；若此类通知无需打扰，直接点抽屉底部 **此类折叠摘要 / 静默此类**。")
            elif str(fc.get("bucket") or "") == "action_required":
                out_lines.append("建议动作：可在右侧抽屉顶部直接点击主按钮完成拍板，或继续告诉我你想补充的要求，我会按当前卡片上下文继续推进。")
            else:
                out_lines.append("你可以直接追问细节、让我在当前项目拆解后续任务，或点击右侧抽屉操作按钮推进。")
            return "\n".join(out_lines), traces, toolbox.emitted_cards
        if is_briefing_query:
            with store.read() as bdb:
                ov = bot_hub.overview(bdb, store_root=store.root, line=line)
            c = ov["counts"]
            b = ov["buckets"]
            ps = ov["config"]["policy_slot"]
            out_lines = [
                f"按当前策略「**{ps['preset_meta']['short']}**」过滤后：待拍板 **{c['action_required']}** 项 · 进行中 **{c['in_progress']}** 项 · 信息摘要 **{c['inbox_digest']}** 组 · 已完成 **{c['completed']}** 项"
                + (f"（已静默降噪 {c['filtered_by_policy']} 条）。" if c.get("filtered_by_policy") else "。")
            ]
            if b["action_required"]:
                out_lines.append("")
                out_lines.append("**建议优先判断：**")
                for idx_i, it in enumerate(b["action_required"][:4], 1):
                    src_lbl = {"local": "站内", "feishu": "飞书", "team": "Team"}.get(it["source"], it["source"])
                    out_lines.append(f"{idx_i}. **[{src_lbl}] {it['title']}** — {it['why_care']}")
                    m = it.get("meta") or {}
                    if it.get("kind") == "task_candidate" and m.get("candidate_id"):
                        invoke("propose_card", {"kind": "candidate", "item_id": m["candidate_id"], "note": "确认后留在本对话内跟进"})
                    elif it.get("kind") in ("task_blocked", "task_question", "task_plan_confirm") and m.get("task_id"):
                        invoke("propose_card", {"kind": "exception", "item_id": m["task_id"], "note": it["why_care"]})
            else:
                out_lines.append("当前没有必须立即拍板的事项，噪音通知已按策略归入摘要或静默。")
            if b["in_progress"]:
                out_lines.append("")
                out_lines.append("**后台进行中：** " + "；".join(it["title"] for it in b["in_progress"][:3]))
            if b["inbox_digest"]:
                out_lines.append("")
                out_lines.append(f"**信息摘要：** 共 {len(b['inbox_digest'])} 组已归并折叠，可在看板「信息摘要」列点击任意卡片展开抽屉查看，或对我说「把 XXX 通知静默 / 折叠摘要 / 升格待拍板」。")
            return "\n".join(out_lines), traces, toolbox.emitted_cards
        if not has_att_marker and _BOT_GREETING_RE.match(clean_bot_text):
            return (
                "我在呀～ 直接发截图或者跟我说说要排查、修改什么，我帮你安排下去；想看今天有哪些待处理、进行中的事或飞书消息，也可以随时问我。",
                traces,
                toolbox.emitted_cards,
            )
        if is_bot_action_task:
            title, body, flow = _infer_draft_fields(text)
            if fc and str(fc.get("title") or "").strip() and "当前聚焦上下文：" not in body:
                fc_t = str(fc.get("title") or "").strip()
                fc_s = str(fc.get("summary") or "").strip()
                fc_note = f"\n\n---\n当前聚焦上下文：{fc_t}" + (f"\n摘要：{fc_s[:260]}" if fc_s and fc_s != fc_t else "")
                body = f"{body}{fc_note}"
            inferred_line = line
            inferred_line_name = ""
            routing_decision = None
            if not inferred_line:
                from . import line_routing
                fc_line = str((fc or {}).get("line") or "").strip()
                routing_decision = line_routing.analyze_line_routing_outside_tx(
                    store,
                    clean_bot_text,
                    title=title,
                    focused_line=fc_line,
                    thread_id=thread_id,
                    has_attachments=bool(has_att_marker or attachment_ids),
                    attachment_ids=[str(a) for a in (attachment_ids or []) if str(a or "").strip()],
                    allow_ocr=True,
                    allow_llm=False,
                )
                inferred_line = str(routing_decision.get("line") or "")
                inferred_line_name = str(routing_decision.get("line_name") or "")
            draft_args = {"title": title, "body": body, "flow": flow}
            if inferred_line and not line:
                draft_args["line"] = inferred_line
            drafted = invoke("draft_candidate", draft_args)
            if routing_decision and drafted.get("id"):
                try:
                    from . import line_routing
                    with store.tx() as rdb:
                        line_routing.save_task_routing_decision(rdb, str(drafted["id"]), routing_decision)
                except Exception:
                    pass
            try:
                from . import secretary_prep
                with store.tx() as sdb:
                    secretary_prep.sync_matters_from_sources(sdb, store_root=store.root)
            except Exception:
                pass
            flow_cn = {"brief": "文稿交付", "research": "调研报告", "build": "研发交付", "archive": "原文归档"}.get(drafted["flow"], drafted["flow"])
            rt_cue = ""
            if isinstance(routing_decision, dict):
                from . import line_routing
                rt_cue = line_routing.format_colloquial_routing_cue(routing_decision, inferred_line_name)
            if rt_cue:
                lead = f"收到啦，{rt_cue}，我已经先帮你把任务草案「**{drafted['title']}**」理好啦（{flow_cn}）～"
            elif inferred_line_name:
                lead = f"收到啦，我已经先帮你在 **{inferred_line_name}** 理好任务草案「**{drafted['title']}**」啦（{flow_cn}）～"
            else:
                lead = f"收到啦，我已经先帮你把任务草案「**{drafted['title']}**」理好啦（{flow_cn}）～"
            return (
                f"{lead}\n\n"
                "核对没问题的话，点下面卡片 **「去确认启动」** 我就马上帮你安排开跑。",
                traces,
                toolbox.emitted_cards,
            )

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
        from . import schedules as _sched_mod
        with store.read() as sdb:
            all_scheds = _sched_mod.listing(sdb)
        scoped_scheds = [s for s in all_scheds if not line or str(s.get("line") or "") == line]
        active_scheds = [s for s in scoped_scheds if s.get("status") == "active"]
        paused_scheds = [s for s in scoped_scheds if s.get("status") == "paused"]
        if not scoped_scheds:
            return (
                "当前还没有配置定时任务。\n\n"
                "你可以直接对我说：**「每天早上 9 点帮我汇总日报」** 来快速创建，也可以点击左侧栏底部的 **「定时任务」** 图标打开可视化面板。",
                traces,
                toolbox.emitted_cards,
            )
        lines_out = [
            f"当前共有 **{len(scoped_scheds)}** 项定时任务（运行中 **{len(active_scheds)}** · 已暂停 **{len(paused_scheds)}**）："
        ]
        for s in (active_scheds + paused_scheds)[:6]:
            st_lbl = "运行中" if s.get("status") == "active" else "已暂停"
            lines_out.append(f"- **{s.get('title') or '定时任务'}**（{st_lbl} · {s.get('summary') or '周期触发'}）")
        lines_out.append("\n如需新建，直接告诉我执行时间与内容即可；如需暂停、编辑或立即运行，可点击左侧栏底部的 **「定时任务」** 图标进入管理。")
        return "\n".join(lines_out), traces, toolbox.emitted_cards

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

    if ctx == "bot":
        with store.read() as bdb:
            ov = bot_hub.overview(bdb, store_root=store.root, line=line)
        c = ov["counts"]
        return (
            f"当前 Veeco Bot 处于本地规则编排模式（未启用直连对话模型），暂无法直接进行开放式问答。\n\n"
            f"- 如需**分发 Agent 排查或修改**，请直接描述具体改动/问题或附截图发送；\n"
            f"- 如需**查状态**，当前待拍板 **{c['action_required']}** 项 · 推进中 **{c['in_progress']}** 项 · 信息摘要 **{c['inbox_digest']}** 组。",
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
    model_params: dict | None = None,
    page_context: str = "agent",
    attachment_ids: list | None = None,
    focused_context: dict | None = None,
    referenced_task_ids: list | None = None,
    include_state: bool = True,
    remember_selection: bool = True,
) -> dict:
    """Execute one Agent conversation turn without holding any SQLite write lock during LLM/CLI calls."""
    raw_clean = str(user_text or "").strip()
    if not raw_clean and not attachment_ids:
        raise Problem("请输入消息内容")
    clean_text = field({"body": raw_clean}, "body", 20000).strip() if raw_clean else ""

    norm_params = providers.normalize_model_params(model_params, strict=False) if isinstance(model_params, dict) else {"model": "", "effort": "", "speed": "", "context_window": ""}
    clean_pid = str(provider_id or "").strip().lower()

    with store.tx() as db:
        thread = one(db, "SELECT * FROM agent_threads WHERE id=?", (thread_id,))
        status = agent_status(db, store.root)
        saved_exec_agent, saved_exec_params = _load_thread_exec_map(db).get(thread_id, ("", {}))
        from . import bot_hub
        is_registered_bot = bot_hub.is_bot_thread(db, thread_id)
        is_bot_th = str(page_context or "").strip().lower() == "bot" or is_registered_bot
        use_thread_selection = remember_selection or not is_bot_th
        if not use_thread_selection:
            saved_exec_agent, saved_exec_params = "", {}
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
        if not use_thread_selection and explicit_pid and clean_pid != "chat" and active_prov is None:
            raise Problem("所选模型提供方已不可用，请重新选择", 409)
        if line_override is not None and line_override.strip() != thread["line"] and not is_bot_th:
            raise Problem("该对话属于另一组织线，请切换或新建对应组织线的对话", 409)
        target_line = (line_override.strip() if (is_bot_th and line_override is not None) else thread["line"])
        if target_line:
            one(db, "SELECT id FROM lines WHERE id=?", (target_line,))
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
        if preferred in ("codex-deepseek", "deepseek-direct") and chosen_model not in DEEPSEEK_MODELS:
            if status["default_model"] in DEEPSEEK_MODELS:
                chosen_model = status["default_model"]
            else:
                raise Problem("不支持的 DeepSeek 模型")
        if not chosen_model:
            raise Problem("请指定有效的模型名称")
        history = [
            _decode_message(r)
            for r in rows(db, "SELECT role,content,runtime FROM agent_messages WHERE thread=? ORDER BY created DESC,rowid DESC LIMIT 12", (thread_id,))
        ][::-1]
        user_msg_id = uid()
        stamp = now()
        public_atts: list[dict] = []
        resolved_atts: list[dict] = []
        if attachment_ids:
            from . import uploads
            public_atts, resolved_atts = uploads.resolve_chat_attachments(db, "" if is_bot_th else target_line, attachment_ids, store.root)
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
    is_bot_node_interject = bool(
        clean_ctx == "bot"
        and clean_focused
        and str(clean_focused.get("focus_kind") or "").strip().lower() == "node"
        and str(clean_focused.get("linked_task_id") or "").strip()
    )
    is_daily_briefing = bool(
        is_registered_bot and not attachment_ids and _BOT_DAILY_BRIEFING_RE.fullmatch(clean_text)
        and (use_thread_selection or not explicit_pid or active_prov is None)
    )
    sched_list_re = globals().get("_SCHEDULE_LIST_INTENT_RE")
    is_schedule_fastpath = bool(
        not attachment_ids
        and ((sched_list_re.search(clean_text) if sched_list_re is not None else False) or _SCHEDULE_INTENT_RE.search(clean_text))
    )
    has_non_member_focus = bool(
        clean_focused
        and str(clean_focused.get("focus_kind") or "").strip().lower() not in ("", "bot_member")
    )
    from . import secretary_pulse
    pulse_intent = (
        secretary_pulse.classify_workspace_pulse_intent(
            clean_text,
            has_attachments=bool(attachment_ids),
            has_focused_card=has_non_member_focus,
        )
        if (is_bot_th and not is_bot_node_interject and not is_daily_briefing and not is_schedule_fastpath)
        else {"is_pulse": False, "slots": []}
    )
    is_legacy_policy_only = bool(
        pulse_intent.get("is_pulse")
        and pulse_intent.get("include_policy_lead")
        and pulse_intent.get("slots") == ["today"]
        and preferred == "local-deterministic"
    )
    is_workspace_pulse = bool(pulse_intent.get("is_pulse") and not is_legacy_policy_only)
    is_ephemeral_pulse = False
    pulse_result: dict | None = None
    if is_workspace_pulse:
        from . import bot_group
        with store.tx() as db:
            member = bot_group.find_member_by_thread(db, thread_id)
            is_master_member = bool(not member or member.get("is_master"))
            pulse_line = ("" if is_master_member else str((member or {}).get("line") or "")) or target_line
            pulse_result = secretary_pulse.execute_workspace_pulse(
                db,
                text=clean_text,
                line=pulse_line,
                is_master_bot=is_master_member,
                store_root=store.root,
            )

    is_light_qa_turn = False
    cli_light_result: tuple[str, str, str] | None = None
    if (
        is_bot_th
        and not is_bot_node_interject
        and pulse_result is None
        and not is_daily_briefing
        and not is_schedule_fastpath
        and not attachment_ids
        and clean_pid != "chat"
    ):
        with store.read() as ldb:
            all_lines_for_qa = rows(ldb, "SELECT id, name FROM lines")
        lqa_chk = secretary_pulse.classify_light_qa_intent(
            clean_text,
            line_rows=all_lines_for_qa,
            has_attachments=bool(attachment_ids),
            has_focused_card=has_non_member_focus,
        )
        is_light_qa_turn = bool(lqa_chk.get("is_light_qa"))
        norm_cli = str(cli_agent or "").strip().lower()
        has_explicit_cli = bool(norm_cli and norm_cli not in ("auto", "chat") and not norm_cli.startswith("model:"))
        has_direct_api_model = bool(
            not has_explicit_cli
            and (
                (preferred == "provider-direct" and active_prov)
                or (preferred in ("deepseek-direct", "codex-deepseek") and status.get("deepseek_key_configured"))
            )
        )
        force_cli_stub = bool(cli_qa_runner_fn is not None or (os.getenv("VEECO_LIGHT_QA_STUB_REPLY") or "").strip())
        if is_light_qa_turn and (force_cli_stub or not has_direct_api_model):
            cli_light_result = secretary_pulse.run_cli_light_qa_turn(
                store,
                user_text=clean_text,
                history=history,
                cli_agent=str(cli_agent or "").strip(),
                model_params=norm_params,
                cli_runner_fn=cli_qa_runner_fn,
            )

    if is_bot_node_interject:
        actual_runtime = "local-deterministic"
        reply_text, traces, cards = run_local_deterministic_turn(
            store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
        )
    elif pulse_result is not None:
        reply_text = pulse_result["summary_md"]
        traces = []
        cards = pulse_result["cards"]
        actual_runtime = "local-deterministic"
        is_ephemeral_pulse = bool(pulse_result.get("ephemeral_pulse", True))
    elif cli_light_result is not None:
        reply_text, actual_runtime, eff_lqa_model = cli_light_result
        if eff_lqa_model:
            chosen_model = eff_lqa_model[:120]
        traces, cards = [], [{"kind": "light_qa_escalate", "prompt": clean_text, "label": "转为项目任务深入执行"}]
        live_verified = True
    elif is_daily_briefing:
        from . import bot_group, secretary_prep
        with store.tx() as db:
            member = bot_group.find_member_by_thread(db, thread_id)
            briefing_line = (member or {}).get("line") or target_line
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            briefing = secretary_prep.build_on_demand_briefing(db, line=briefing_line)
        reply_text, traces, cards = briefing["summary_md"], [], []
        actual_runtime = "local-deterministic"
    elif is_schedule_fastpath:
        actual_runtime = "local-deterministic"
        reply_text, traces, cards = run_local_deterministic_turn(
            store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
        )
    elif preferred == "provider-direct" and active_prov:
        use_ac = False if is_light_qa_turn else providers.is_model_agent_core_enabled(active_prov, norm_params)
        try:
            reply_text, traces, cards = run_provider_direct_turn(
                store, target_line, llm_user_text, history, chosen_model, active_prov,
                effort=("low" if is_light_qa_turn else norm_params.get("effort", "")),
                page_context=clean_ctx,
                thread_id=thread_id,
                use_agent_core=use_ac,
                focused_context=clean_focused,
                referenced_tasks=referenced_tasks,
            )
            if is_light_qa_turn:
                cards = list(cards or []) + [{"kind": "light_qa_escalate", "prompt": clean_text, "label": "转为项目任务深入执行"}]
            live_verified = True
        except Problem as exc:
            if is_light_qa_turn and str(cli_agent or "").strip():
                cli_fb = secretary_pulse.run_cli_light_qa_turn(
                    store,
                    user_text=clean_text,
                    history=history,
                    cli_agent=str(cli_agent or "").strip(),
                    model_params=norm_params,
                    cli_runner_fn=cli_qa_runner_fn,
                )
                if cli_fb is not None:
                    reply_text, actual_runtime, eff_lqa_model = cli_fb
                    if eff_lqa_model:
                        chosen_model = eff_lqa_model[:120]
                    traces, cards = [], [{"kind": "light_qa_escalate", "prompt": clean_text, "label": "转为项目任务深入执行"}]
                    live_verified = True
                else:
                    fallback_note = f"{active_prov['label']} 调用未通过（{exc}），已自动降级本地确定性编排。\n\n"
                    actual_runtime = "local-deterministic"
                    reply_text, traces, cards = run_local_deterministic_turn(
                        store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
                    )
            else:
                fallback_note = f"{active_prov['label']} 调用未通过（{exc}），已自动降级本地确定性编排。\n\n"
                actual_runtime = "local-deterministic"
                reply_text, traces, cards = run_local_deterministic_turn(
                    store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
                )
    elif preferred == "codex-deepseek":
        codex_text = llm_user_text
        if clean_ctx == "bot":
            from . import bot_group, bot_hub
            prefixes = []
            try:
                with store.read() as gdb:
                    gp = bot_group.build_group_prompt_block(
                        gdb, thread_id=thread_id, line=target_line, focused_context=clean_focused
                    )
                if gp:
                    prefixes.append(gp)
            except Exception:
                pass
            if clean_focused:
                fc_prefix = bot_hub.format_focused_context_block(clean_focused)
                if fc_prefix:
                    prefixes.append(fc_prefix)
            if referenced_tasks:
                from . import collab as _collab_cx
                ref_cx = _collab_cx.format_referenced_tasks_prompt_block(referenced_tasks)
                if ref_cx:
                    prefixes.append(ref_cx + "\n")
            if prefixes:
                codex_text = "".join(prefixes) + llm_user_text
        elif referenced_tasks:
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
                    store, target_line, llm_user_text, history, chosen_model, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, referenced_tasks=referenced_tasks,
                )
                live_verified = True
            else:
                raise
    elif preferred == "deepseek-direct":
        reply_text, traces, cards = run_deepseek_direct_turn(
            store, target_line, llm_user_text, history, chosen_model, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, referenced_tasks=referenced_tasks,
        )
        live_verified = True
    else:
        reply_text, traces, cards = run_local_deterministic_turn(
            store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id, focused_context=clean_focused, attachment_ids=attachment_ids, referenced_task_ids=referenced_task_ids,
        )

    if fallback_note:
        reply_text = fallback_note + reply_text

    # Ensure confirmation phrases always surface a live pending candidate card when available (skip pure direct model chat).
    with store.tx() as db:
        if (actual_runtime != "provider-direct" or use_ac) and _CONFIRM_INTENT_RE.search(clean_text) and not any(c.get("kind") == "candidate" for c in cards):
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
        db.execute(
            "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
            (asst_id, thread_id, "assistant", reply_text, actual_runtime, chosen_model, pack(traces), pack(cards), done_stamp),
        )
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
        if is_bot_th and not is_daily_briefing and not is_ephemeral_pulse:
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
    out = {
        "thread": updated_thread,
        "user_message": next(m for m in updated_thread["messages"] if m["id"] == user_msg_id),
        "assistant_message": next(m for m in updated_thread["messages"] if m["id"] == asst_id),
    }
    if include_state:
        out["state"] = state
    return out
