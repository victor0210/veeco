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
_PAGE_CONTEXT_HINTS = {
    "knowledge": "当前位于「知识库」视图：优先引导用户以对话方式集成、探测、调整或检索各类异构知识源（调用 propose_knowledge_source / search_knowledge），同时完全支持跨页面直接创建任务、设定目标或安排定时任务。",
    "projects": "当前位于「长期目标」视图：优先引导立项与里程碑拆解（调用 propose_goal），同时完全支持直接接入知识源、创建定时任务或起草待确认任务。",
    "schedules": "当前位于「定时任务」视图：优先引导解析周期并生成定时任务提案（调用 propose_schedule），同时完全支持直接设定目标、接入知识源或起草待确认任务。",
    "skills": "当前位于「Skills」视图：可协助讨论技能组合，同时完全支持直接起草任务、接入知识源、设定目标或创建定时任务。",
    "workflow": "当前位于「流程编排」视图：可协助编排流程或跨页面起草任务、设定目标、接入知识源与定时任务。",
    "agent": "当前位于「Agent 工作台」主对话视图：用户可直接在一个会话内完成任务交办、目标立项、定时任务创建与知识库集成，全部走统一结构化确认卡。",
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


def agent_status(db, store_root: Path | str | None = None) -> dict:
    """Report honest readiness state separately from runtime execution and live verification."""
    codex_bin = codex_executable()
    prov_summary = providers.list_providers(db, store_root)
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
    verified_rows = rows(db, "SELECT key,value FROM meta WHERE key LIKE 'agent_verified:%'")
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
    out: dict[str, tuple[str, dict]] = {}
    for row in rows(db, "SELECT key,value FROM meta WHERE key LIKE 'thread_exec:%'"):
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
    order = "ORDER BY CASE WHEN m.value IS NOT NULL THEN 1 ELSE 0 END ASC, agent_threads.updated DESC, agent_threads.rowid DESC LIMIT 80"
    if line is None:
        items = rows(db, f"SELECT {cols} FROM agent_threads {join} {order}")
    else:
        items = rows(db, f"SELECT {cols} FROM agent_threads {join} WHERE agent_threads.line=? {order}", (line,))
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
    row = db.execute(
        "SELECT id FROM agent_threads WHERE line=? AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key='archive:thread:' || agent_threads.id) ORDER BY updated DESC,rowid DESC LIMIT 1",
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
) -> str:
    brief = ScopedToolbox(store, line=line).call("get_workspace_briefing", {})
    counts = brief["counts"]
    cu = brief.get("computer_use") or {}
    cu_supported = "、".join(cu.get("supported") or []) or "无"
    cu_unsupported = "、".join(k for k, v in (cu.get("engines") or {}).items() if not v.get("supported")) or "deepseek、grokbot、local"
    scope_desc = f"单一组织线 `{line}`（严格隔离，禁止读取或操作其他组织线）" if line else "全部组织线只读总览（起草新任务未指定时默认归入 `personal`）"
    proj_block = _format_project_prompt_block(store, line, user_text=user_text)
    kb_block = _format_bound_knowledge_block(store, line, user_text=user_text, thread_id=thread_id)
    ctx_hint = _PAGE_CONTEXT_HINTS.get(str(page_context or "agent").strip().lower(), _PAGE_CONTEXT_HINTS["agent"])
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
        + kb_block +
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


def run_provider_direct_turn(store: Store, line: str, user_text: str, history: list[dict], model: str, provider_cfg: dict, *, chat_fn=None, effort: str = "", page_context: str = "agent", thread_id: str = ""):
    """Execute multi-round pluggable AI provider tool calling using ScopedToolbox."""
    caller = chat_fn or (lambda p: providers.call_provider_chat(provider_cfg, p))
    toolbox = ScopedToolbox(store, line=line, thread_id=thread_id)
    prov_label = str((provider_cfg or {}).get("label") or (provider_cfg or {}).get("id") or "").strip()
    messages = [{"role": "system", "content": _system_prompt(store, line, user_text=user_text, runtime_label=prov_label, model_name=model, page_context=page_context, thread_id=thread_id)}]
    for m in history[-8:]:
        messages.append({"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]})
    messages.append({"role": "user", "content": user_text})
    tools = toolbox.schemas()
    traces = []
    final_text = ""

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
            t0 = time.monotonic()
            try:
                result = toolbox.call(name, args)
                ok = True
            except Problem as exc:
                result = {"error": str(exc)}
                ok = False
            ms = int((time.monotonic() - t0) * 1000)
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


def run_deepseek_direct_turn(store: Store, line: str, user_text: str, history: list[dict], model: str, *, chat_fn=None, page_context: str = "agent", thread_id: str = ""):
    """Execute multi-round DeepSeek Chat Completions tool calling using ScopedToolbox."""
    caller = chat_fn or call_deepseek_chat
    toolbox = ScopedToolbox(store, line=line, thread_id=thread_id)
    messages = [{"role": "system", "content": _system_prompt(store, line, user_text=user_text, runtime_label="DeepSeek", model_name=model, page_context=page_context, thread_id=thread_id)}]
    for m in history[-8:]:
        messages.append({"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]})
    messages.append({"role": "user", "content": user_text})
    tools = toolbox.schemas()
    traces = []
    final_text = ""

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
            t0 = time.monotonic()
            try:
                result = toolbox.call(name, args)
                ok = True
            except Problem as exc:
                result = {"error": str(exc)}
                ok = False
            ms = int((time.monotonic() - t0) * 1000)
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


def _infer_draft_fields(user_text: str):
    text = user_text.strip()
    flow = "brief"
    if re.search(r"归档|原文", text):
        flow = "archive"
    elif re.search(r"调研|分析", text):
        flow = "research"
    elif re.search(r"研发|代码|修复|开发", text):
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
    first_line = body.splitlines()[0].strip()
    title = re.sub(r"[。！？!?]+$", "", first_line)[:36] or "新建待确认交办"
    return title, body, flow


def run_local_deterministic_turn(store: Store, line: str, user_text: str, history: list[dict], *, page_context: str = "agent", thread_id: str = ""):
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


def chat_turn(
    store: Store,
    thread_id: str,
    user_text: str,
    *,
    model: str | None = None,
    runtime_override: str | None = None,
    line_override: str | None = None,
    provider_id: str | None = None,
    model_params: dict | None = None,
    page_context: str = "agent",
    attachment_ids: list | None = None,
    include_state: bool = True,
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
        if line_override is not None and line_override.strip() != thread["line"]:
            raise Problem("该对话属于另一组织线，请切换或新建对应组织线的对话", 409)
        target_line = thread["line"]
        if target_line:
            one(db, "SELECT id FROM lines WHERE id=?", (target_line,))
        if clean_pid == "chat" and not runtime_override:
            preferred = "local-deterministic"
        elif clean_pid and active_prov and active_prov.get("id") == clean_pid and not runtime_override:
            preferred = "provider-direct"
        else:
            preferred = runtime_override or status["preferred_runtime"]
        prov_default = (active_prov["model"] if (active_prov and preferred == "provider-direct") else "") or status["default_model"]
        thread_model = "" if stale_saved_prov else (thread["model"] or "")
        if preferred == "provider-direct" and active_prov and thread_model and not model and not norm_params.get("model"):
            known_models = [str(m).strip() for m in (active_prov.get("models") or []) if str(m).strip()]
            if active_prov.get("model"):
                known_models.append(str(active_prov["model"]).strip())
            if known_models and thread_model not in known_models:
                thread_model = ""
        chosen_model = (model or norm_params.get("model") or thread_model or prov_default or "deepseek-chat").strip()[:120]
        if preferred in ("codex-deepseek", "deepseek-direct") and chosen_model not in DEEPSEEK_MODELS:
            if status["default_model"] in DEEPSEEK_MODELS:
                chosen_model = status["default_model"]
            else:
                raise Problem("不支持的 DeepSeek 模型")
        if not chosen_model:
            raise Problem("请指定有效的模型名称")
        history = [
            _decode_message(r)
            for r in rows(db, "SELECT role,content FROM agent_messages WHERE thread=? ORDER BY created DESC,rowid DESC LIMIT 12", (thread_id,))
        ][::-1]
        user_msg_id = uid()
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
        if public_atts:
            from . import uploads
            uploads.bind_message_attachments(db, "agent_msg_attachments", user_msg_id, public_atts)
        from . import knowledge
        knowledge.record_mentions_from_text(
            db, clean_text, line=target_line, thread_id=thread_id, share_to_line=False,
        )
        db.execute("DELETE FROM meta WHERE key=?", ("archive:thread:" + thread_id,))
        if provider_id is not None or model_params is not None or stale_saved_prov:
            next_ea = (
                f"model:{active_prov['id']}"
                if ((clean_pid or stale_saved_prov) and active_prov and preferred == "provider-direct")
                else ("chat" if str(provider_id or "").strip().lower() == "chat" else ("" if stale_saved_prov else saved_exec_agent))
            )
            _save_thread_exec(db, thread_id, next_ea, norm_params)
        if preferred == "provider-direct" and active_prov:
            save_line_last_exec(db, target_line, f"model:{active_prov['id']}", norm_params)
        if chosen_model != thread["model"]:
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
    if preferred == "provider-direct" and active_prov:
        try:
            reply_text, traces, cards = run_provider_direct_turn(
                store, target_line, llm_user_text, history, chosen_model, active_prov,
                effort=norm_params.get("effort", ""),
                page_context=clean_ctx,
                thread_id=thread_id,
            )
            live_verified = True
        except Problem as exc:
            fallback_note = f"{active_prov['label']} 调用未通过（{exc}），已自动降级本地确定性编排。\n\n"
            actual_runtime = "local-deterministic"
            reply_text, traces, cards = run_local_deterministic_turn(
                store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id,
            )
    elif preferred == "codex-deepseek":
        try:
            reply_text, traces, cards = run_codex_deepseek_turn(store, target_line, llm_user_text, history, chosen_model)
            live_verified = True
        except Problem as exc:
            if status["deepseek_key_configured"]:
                fallback_note = f"Codex CLI 调用未通过（{exc}），已自动切换 DeepSeek 直连工具引擎。\n\n"
                actual_runtime = "deepseek-direct"
                reply_text, traces, cards = run_deepseek_direct_turn(
                    store, target_line, llm_user_text, history, chosen_model, page_context=clean_ctx, thread_id=thread_id,
                )
                live_verified = True
            else:
                raise
    elif preferred == "deepseek-direct":
        reply_text, traces, cards = run_deepseek_direct_turn(
            store, target_line, llm_user_text, history, chosen_model, page_context=clean_ctx, thread_id=thread_id,
        )
        live_verified = True
    else:
        reply_text, traces, cards = run_local_deterministic_turn(
            store, target_line, llm_user_text, history, page_context=clean_ctx, thread_id=thread_id,
        )

    if fallback_note:
        reply_text = fallback_note + reply_text

    # Ensure confirmation phrases always surface a live pending candidate card when available.
    with store.tx() as db:
        if _CONFIRM_INTENT_RE.search(clean_text) and not any(c.get("kind") == "candidate" for c in cards):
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
        if not is_manual_title(db, "thread", thread_id) and is_trivial_title(thread["title"]):
            snippet = derive_task_title(clean_text, limit=28)
            if snippet and not is_minor_followup_prompt(snippet):
                new_title = snippet
        db.execute(
            "UPDATE agent_threads SET title=?,runtime=?,updated=? WHERE id=?",
            (new_title, actual_runtime, done_stamp, thread_id),
        )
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
