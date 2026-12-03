"""Line-scoped document mirrors and opt-in, append-only experience sharing."""
import fcntl
import hashlib
import html as html_lib
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .store import Problem, field, now, one, rows, uid

CONNECTOR_FOR_PROVIDER = {
    "local": "local_fs",
    "web": "public_web",
    "feishu": "feishu_doc",
    "dingtalk": "dingtalk_doc",
    "browser": "browser_session",
    "mcp": "mcp_source",
}
TRIGGER_MODES = ("on_demand", "always_attach", "explicit_only")
SYNC_POLICIES = ("interval", "manual", "on_demand_fresh")
AUTH_STATES = ("ready", "needs_auth", "error", "unknown")
_META_PREFIX = "kb_meta:"
_REF_PREFIX = "kb_refs:"


def _ref_key(scope_kind: str, scope_id: str) -> str:
    sk = str(scope_kind or "").strip().lower()
    if sk not in ("thread", "task", "line"):
        raise Problem("无效的知识引用作用域")
    sid = str(scope_id or "").strip()
    if not sid:
        raise Problem("缺少知识引用作用域标识")
    return f"{_REF_PREFIX}{sk}:{sid}"


def get_bound_ids(db, scope_kind: str, scope_id: str) -> list[str]:
    if not scope_id:
        return []
    row = db.execute("SELECT value FROM meta WHERE key=?", (_ref_key(scope_kind, scope_id),)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except (ValueError, TypeError):
        pass
    return []


def bind_sources(db, scope_kind: str, scope_id: str, source_ids: list[str]) -> list[str]:
    cur = get_bound_ids(db, scope_kind, scope_id)
    seen = set(cur)
    for raw_id in source_ids:
        sid = str(raw_id or "").strip()
        if sid and sid not in seen:
            cur.append(sid)
            seen.add(sid)
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_ref_key(scope_kind, scope_id), json.dumps(cur, ensure_ascii=False)),
    )
    return cur


def unbind_source(db, scope_kind: str, scope_id: str, source_id: str) -> list[str]:
    target = str(source_id or "").strip()
    cur = [x for x in get_bound_ids(db, scope_kind, scope_id) if x != target]
    k = _ref_key(scope_kind, scope_id)
    if cur:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (k, json.dumps(cur, ensure_ascii=False)))
    else:
        db.execute("DELETE FROM meta WHERE key=?", (k,))
    return cur


def list_all_bindings(db) -> dict:
    out = {"threads": {}, "tasks": {}, "lines": {}}
    plural = {"thread": "threads", "task": "tasks", "line": "lines"}
    valid_ids = {r["id"] for r in rows(db, "SELECT id FROM knowledge_sources WHERE enabled=1")}
    for r in rows(db, "SELECT key,value FROM meta WHERE key LIKE ?", (_REF_PREFIX + "%",)):
        rest = r["key"][len(_REF_PREFIX):]
        if ":" not in rest:
            continue
        sk, sid = rest.split(":", 1)
        bucket = plural.get(sk)
        if not bucket or not sid:
            continue
        try:
            parsed = json.loads(r["value"] or "[]")
            if isinstance(parsed, list):
                cleaned = [str(x) for x in parsed if str(x) in valid_ids]
                if cleaned:
                    out[bucket][sid] = cleaned
        except (ValueError, TypeError):
            pass
    return out


def extract_mentions(db, text: str, *, line: str = "") -> list[dict]:
    """Match @<KnowledgeSourceName> mentions against enabled sources (org-line isolated when line is set)."""
    raw = str(text or "")
    if "@" not in raw:
        return []
    low = raw.lower()
    if line:
        cands = rows(db, "SELECT id,line,name,provider,locator FROM knowledge_sources WHERE enabled=1 AND line=?", (line,))
    else:
        cands = rows(db, "SELECT id,line,name,provider,locator FROM knowledge_sources WHERE enabled=1")
    # Match longest name first so names with spaces (e.g. @PixRipple Wiki) resolve accurately
    cands.sort(key=lambda s: len(str(s.get("name") or "")), reverse=True)
    matched: list[dict] = []
    seen: set[str] = set()
    for s in cands:
        nm = str(s.get("name") or "").strip()
        if not nm:
            continue
        nm_low = nm.lower()
        if (f"@{nm_low}" in low or f'@"{nm_low}"' in low or f"@「{nm_low}」" in low) and s["id"] not in seen:
            matched.append(s)
            seen.add(s["id"])
    return matched


def record_mentions_from_text(
    db,
    text: str,
    *,
    line: str = "",
    thread_id: str = "",
    task_id: str = "",
    share_to_line: bool = True,
) -> list[dict]:
    """Persist @mentions to session (thread/task) and optionally share across the same project/line."""
    mentioned = extract_mentions(db, text, line=line)
    if not mentioned:
        return []
    ids = [m["id"] for m in mentioned]
    if thread_id:
        bind_sources(db, "thread", thread_id, ids)
    if task_id:
        bind_sources(db, "task", task_id, ids)
    if share_to_line:
        for m in mentioned:
            target_l = line or m["line"]
            if target_l and m["line"] == target_l:
                bind_sources(db, "line", target_l, [m["id"]])
    return mentioned


def effective_source_ids(
    db,
    *,
    line: str = "",
    thread_id: str = "",
    task_id: str = "",
    text: str = "",
) -> set[str]:
    ids: set[str] = set()
    if thread_id:
        ids.update(get_bound_ids(db, "thread", thread_id))
    if task_id:
        ids.update(get_bound_ids(db, "task", task_id))
    if line:
        ids.update(get_bound_ids(db, "line", line))
    if text:
        ids.update(m["id"] for m in extract_mentions(db, text, line=line))
    return ids


def _default_meta(provider: str, *, trigger_mode: str = "always_attach") -> dict:
    prov = str(provider or "local").strip().lower()
    tmode = trigger_mode if trigger_mode in TRIGGER_MODES else "always_attach"
    return {
        "connector": CONNECTOR_FOR_PROVIDER.get(prov, "public_web"),
        "trigger_mode": tmode,
        "applicable_flows": [],
        "auth_state": "ready" if prov in ("local", "web") else "unknown",
        "auth_hint": "",
        "summary": "",
        "sync_policy": "interval",
    }


def _read_meta_map(db) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for r in rows(db, "SELECT key,value FROM meta WHERE key LIKE ?", (_META_PREFIX + "%",)):
        sid = r["key"][len(_META_PREFIX):]
        try:
            parsed = json.loads(r["value"] or "{}")
            if isinstance(parsed, dict):
                out[sid] = parsed
        except (ValueError, TypeError):
            pass
    return out


def _write_meta(db, source_id: str, meta_obj: dict) -> None:
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (_META_PREFIX + source_id, json.dumps(meta_obj, ensure_ascii=False)),
    )


def _delete_meta(db, source_id: str) -> None:
    db.execute("DELETE FROM meta WHERE key=?", (_META_PREFIX + source_id,))


def _merge_meta(src: dict, raw_meta: dict | None) -> dict:
    base = _default_meta(src.get("provider") or "local")
    if isinstance(raw_meta, dict):
        for k in ("connector", "trigger_mode", "applicable_flows", "auth_state", "auth_hint", "summary", "sync_policy"):
            if k in raw_meta and raw_meta[k] is not None:
                base[k] = raw_meta[k]
    if base["trigger_mode"] not in TRIGGER_MODES:
        base["trigger_mode"] = "on_demand"
    if not isinstance(base["applicable_flows"], list):
        base["applicable_flows"] = []
    return {**src, **base}

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_sources (
 id TEXT PRIMARY KEY, line TEXT NOT NULL REFERENCES lines, name TEXT NOT NULL,
 provider TEXT NOT NULL, locator TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
 writable INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
 content TEXT NOT NULL DEFAULT '', fingerprint TEXT NOT NULL DEFAULT '',
 health TEXT NOT NULL DEFAULT '待同步', synced INTEGER NOT NULL DEFAULT 0,
 due INTEGER NOT NULL DEFAULT 0, lease TEXT NOT NULL DEFAULT '',
 UNIQUE(line,provider,locator));
CREATE TABLE IF NOT EXISTS knowledge_exports (
 source TEXT REFERENCES knowledge_sources ON DELETE CASCADE,
 note TEXT REFERENCES notes, state TEXT NOT NULL DEFAULT 'pending',
 PRIMARY KEY(source,note));
"""
MAX_BYTES = 256 * 1024
INTERVAL = 120


def _assert_public_https_url(locator):
    url = urlsplit(str(locator or "").strip())
    host = (url.hostname or "").strip().lower()
    if (
        url.scheme != "https"
        or not host
        or url.username
        or url.password
        or host in ("localhost", "localhost.localdomain")
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise Problem("请输入可访问的公网 HTTPS 文档或网页地址")
    try:
        ip_obj = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip_obj = None
    if ip_obj is not None and not ip_obj.is_global:
        raise Problem("不允许访问私网或本机内网地址")
    return url


def _verify_public_dns(url):
    host = (url.hostname or "").strip()
    port = url.port or 443
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise Problem("网页域名解析失败：" + str(exc))
    if not infos:
        raise Problem("无法解析该网址 IP")
    for info in infos:
        addr = info[4][0].split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(addr)
        except ValueError:
            raise Problem("网页地址 IP 无效")
        if not ip_obj.is_global:
            raise Problem("不允许访问私网或本机内网地址")


class _PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        nxt = _assert_public_https_url(newurl)
        _verify_public_dns(nxt)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def validate_locator(provider, locator):
    if provider == "local":
        if Path(locator).name != locator or Path(locator).suffix.lower() not in (".txt", ".md"):
            raise Problem("请使用组织线知识目录下的 .md 或 .txt 文件名")
    elif provider in ("feishu", "dingtalk"):
        if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,180}", locator):
            return
        url = urlsplit(locator)
        hosts = ("feishu.cn", "larksuite.com") if provider == "feishu" else ("alidocs.dingtalk.com",)
        if (url.scheme != "https" or url.username or url.password or url.port
                or not any(url.hostname == h or (url.hostname or "").endswith("."+h) for h in hosts)):
            raise Problem("请输入该平台的文档 ID 或 HTTPS 文档链接")
    elif provider in ("web", "browser"):
        _assert_public_https_url(locator)
    elif provider == "mcp":
        clean = str(locator or "").strip()
        if not clean or len(clean) > 240 or any(ch in clean for ch in ("\n", "\r", "\x00")):
            raise Problem("请输入有效的 MCP 知识源标识（如 server:resource）")
    else:
        raise Problem("未知知识源类型")


def configure(db, action, data):
    if action == "add":
        line = field(data, "line", 64)
        one(db, "SELECT id FROM lines WHERE id=?", (line,))
        provider = field(data, "provider", 16)
        locator = field(data, "locator", 1000)
        validate_locator(provider, locator)
        writable = data.get("writable") is True
        if provider in ("web", "browser", "mcp") and writable:
            raise Problem("外部网页、登录态网页与 MCP 知识源仅支持只读上下文；如需写回共享汇报请选择本地文档或飞书文档")
        source = uid()
        db.execute("""INSERT INTO knowledge_sources(id,line,name,provider,locator,writable)
                      VALUES(?,?,?,?,?,?)""", (source,line,field(data,"name",80),provider,locator,
                                               int(writable)))
        # Preserve legacy default 'always_attach' when trigger_mode omitted; Agentic flows pass 'on_demand'
        raw_tmode = str(data.get("trigger_mode") or "").strip()
        tmode = raw_tmode if raw_tmode in TRIGGER_MODES else "always_attach"
        meta_obj = _default_meta(provider, trigger_mode=tmode)
        if data.get("connector"):
            meta_obj["connector"] = str(data["connector"]).strip()[:40]
        if isinstance(data.get("applicable_flows"), list):
            meta_obj["applicable_flows"] = [str(x).strip() for x in data["applicable_flows"] if str(x).strip()][:8]
        if data.get("auth_state") in AUTH_STATES:
            meta_obj["auth_state"] = str(data["auth_state"])
        if data.get("auth_hint"):
            meta_obj["auth_hint"] = str(data["auth_hint"]).strip()[:240]
        if data.get("summary"):
            meta_obj["summary"] = str(data["summary"]).strip()[:240]
        if data.get("sync_policy") in SYNC_POLICIES:
            meta_obj["sync_policy"] = str(data["sync_policy"])
        _write_meta(db, source, meta_obj)
        return {"id":source}
    src = one(db,"SELECT * FROM knowledge_sources WHERE id=?", (data["id"],))
    if src["version"] != data.get("version"):
        raise Problem("知识源配置已更新，请刷新",409)
    if action == "remove":
        db.execute("DELETE FROM knowledge_sources WHERE id=?", (src["id"],))
        _delete_meta(db, src["id"])
    elif action == "policy":
        meta_map = _read_meta_map(db)
        cur_meta = _merge_meta(src, meta_map.get(src["id"]))
        next_meta = {
            "connector": str(data.get("connector") or cur_meta["connector"])[:40],
            "trigger_mode": str(data.get("trigger_mode") or cur_meta["trigger_mode"]),
            "applicable_flows": data.get("applicable_flows") if isinstance(data.get("applicable_flows"), list) else cur_meta["applicable_flows"],
            "auth_state": str(data.get("auth_state") or cur_meta["auth_state"]),
            "auth_hint": str(data.get("auth_hint") if data.get("auth_hint") is not None else cur_meta["auth_hint"])[:240],
            "summary": str(data.get("summary") if data.get("summary") is not None else cur_meta["summary"])[:240],
            "sync_policy": str(data.get("sync_policy") or cur_meta["sync_policy"]),
        }
        if next_meta["trigger_mode"] not in TRIGGER_MODES:
            raise Problem("无效的知识触发策略")
        if next_meta["sync_policy"] not in SYNC_POLICIES:
            next_meta["sync_policy"] = "interval"
        _write_meta(db, src["id"], next_meta)
        db.execute("UPDATE knowledge_sources SET version=version+1 WHERE id=?", (src["id"],))
    elif action in ("enabled","writable","refresh"):
        enabled = int(data["value"] is True) if action == "enabled" else src["enabled"]
        writable = int(data["value"] is True) if action == "writable" else src["writable"]
        if src["provider"] in ("web", "browser", "mcp") and writable:
            raise Problem("该类型知识源不支持回写")
        # Invalidate in-flight fetches. A write already sent can still arrive.
        db.execute("""UPDATE knowledge_sources SET enabled=?,writable=?,version=version+1,
                     lease='',due=0,content='',fingerprint='',health=? WHERE id=?""",
                   (enabled,writable,"待同步" if enabled else "已停用",src["id"]))
        if not enabled or not writable:
            db.execute("DELETE FROM knowledge_exports WHERE source=? AND state='pending'", (src["id"],))
    else:
        raise Problem("未知知识源操作")
    return {}


def listing(db):
    meta_map = _read_meta_map(db)
    items = rows(db,"""SELECT id,line,name,provider,locator,enabled,writable,version,health,synced,fingerprint,
               (SELECT count(*) FROM knowledge_exports WHERE source=k.id AND state!='done') AS pending
               FROM knowledge_sources k ORDER BY rowid""")
    return [_merge_meta(item, meta_map.get(item["id"])) for item in items]


def _extract_relevant_snippet(content: str, query_tokens: set[str], max_chars: int) -> str:
    text = str(content or "").strip()
    if len(text) <= max_chars:
        return text
    if not query_tokens:
        half = max(0, (max_chars - 5) // 2)
        return text[:half] + "\n…\n" + (text[-half:] if half else "")
    from .learning import relevance_score, tokenize_memory_text

    paras = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    scored = []
    for idx, p in enumerate(paras):
        sc = relevance_score(query_tokens, tokenize_memory_text(p))
        scored.append((sc, idx, p))
    scored.sort(key=lambda x: (x[0], -x[1]), reverse=True)
    picked: list[tuple[int, str]] = []
    used = 0
    for sc, idx, p in scored:
        if used >= max_chars:
            break
        chunk = p[: max_chars - used]
        picked.append((idx, chunk))
        used += len(chunk) + 2
        if len(picked) >= 4:
            break
    picked.sort(key=lambda x: x[0])
    return "\n\n".join(p for _, p in picked)[:max_chars]


def search_sources(db, line: str, query: str = "", *, max_chars: int = 2400) -> list[dict]:
    """Normalized Agent-side search across enabled knowledge sources in one org line."""
    from .learning import relevance_score, tokenize_memory_text

    meta_map = _read_meta_map(db)
    cond = "WHERE enabled=1 AND fingerprint!='' AND content!=''"
    params: list = []
    if line:
        cond += " AND line=?"
        params.append(line)
    sources = rows(
        db,
        f"SELECT id,line,name,provider,locator,fingerprint,content FROM knowledge_sources {cond} ORDER BY rowid",
        tuple(params),
    )
    q_tokens = tokenize_memory_text(query)
    hits = []
    for raw in sources:
        s = _merge_meta(raw, meta_map.get(raw["id"]))
        doc_text = f"{s['name']} {s.get('summary','')} {s['content'][:2000]}"
        sc = relevance_score(q_tokens, tokenize_memory_text(doc_text)) if q_tokens else 1.0
        if q_tokens and sc < 0.12:
            continue
        hits.append((sc, s))
    hits.sort(key=lambda x: x[0], reverse=True)
    out = []
    used = 0
    for sc, s in hits[:4]:
        rem = max_chars - used
        if rem < 120:
            break
        snippet = _extract_relevant_snippet(s["content"], q_tokens, min(rem, 1200))
        out.append({
            "id": s["id"],
            "line": s["line"],
            "name": s["name"],
            "provider": s["provider"],
            "connector": s["connector"],
            "trigger_mode": s["trigger_mode"],
            "revision": s["fingerprint"],
            "score": round(sc, 3),
            "body": snippet,
        })
        used += len(snippet)
    return out


def _name_match_hit(name: str, q_low: str) -> bool:
    nm = str(name or "").strip().lower()
    if not nm or not q_low:
        return False
    if nm in q_low:
        return True
    stop_words = {"wiki", "doc", "docs", "note", "notes", "kb", "文档", "知识", "知识库", "资料", "手册", "规范"}
    parts = [p for p in re.findall(r"[a-z0-9]{3,}|[\u4e00-\u9fff]{2,}", nm) if p not in stop_words]
    return any(p in q_low for p in parts)


def context_with_trace(db, line, *, query: str = "", flow: str = "", explicit_ids: set[str] | None = None, task_id: str = "", thread_id: str = "") -> tuple[list[dict], dict]:
    from .learning import relevance_score, tokenize_memory_text

    meta_map = _read_meta_map(db)
    if line:
        sources = rows(db,"""SELECT id,line,name,provider,fingerprint,content FROM knowledge_sources
                          WHERE line=? AND enabled=1 AND fingerprint!='' AND content!='' ORDER BY rowid""",(line,))
    else:
        sources = rows(db,"""SELECT id,line,name,provider,fingerprint,content FROM knowledge_sources
                          WHERE enabled=1 AND fingerprint!='' AND content!='' ORDER BY rowid""")
    trace = {"query_len": len(str(query or "")), "matched": [], "skipped": []}
    if not sources:
        return [], trace
    q_tokens = tokenize_memory_text(query)
    q_low = str(query or "").lower()
    direct_ids = set(explicit_ids or ()) | ({m["id"] for m in extract_mentions(db, query, line=line)} if query else set())
    session_ids = set(get_bound_ids(db, "thread", thread_id) if thread_id else []) | set(get_bound_ids(db, "task", task_id) if task_id else [])
    line_ids = set(get_bound_ids(db, "line", line) if line else [])
    matched: list[dict] = []
    for raw in sources:
        s = _merge_meta(raw, meta_map.get(raw["id"]))
        app_flows = s.get("applicable_flows") or []
        tmode = s.get("trigger_mode") or "always_attach"
        if flow and app_flows and flow not in app_flows:
            trace["skipped"].append({"id": s["id"], "name": s["name"], "trigger_mode": tmode, "score": 0.0, "reason": "flow_mismatch"})
            continue
        is_direct = (s["id"] in direct_ids) or (bool(s["name"]) and f"@{s['name'].lower()}" in q_low)
        in_session = s["id"] in session_ids
        in_line = s["id"] in line_ids
        any_bound = is_direct or in_session or in_line
        if tmode == "explicit_only" and not any_bound:
            trace["skipped"].append({"id": s["id"], "name": s["name"], "trigger_mode": tmode, "score": 0.0, "reason": "explicit_only_unbound"})
            continue
        if not line and not any_bound:
            continue
        sc = 0.0
        name_hit = False
        if q_tokens:
            sc = relevance_score(q_tokens, tokenize_memory_text(f"{s['name']} {s.get('summary','')} {s['content'][:4000]}"))
            name_hit = _name_match_hit(s["name"], q_low)
            if name_hit and sc < 0.35:
                sc = 0.35
        if is_direct:
            reason = "direct_mention"
        elif tmode == "always_attach":
            reason = "always_attach"
        elif any_bound:
            if q_tokens and sc < 0.08 and not name_hit:
                trace["skipped"].append({
                    "id": s["id"],
                    "name": s["name"],
                    "trigger_mode": tmode,
                    "scope": "session" if in_session else "line",
                    "score": round(sc, 3),
                    "reason": "low_relevance",
                })
                continue
            reason = "session_bound_relevant" if in_session else "line_bound_relevant"
        else:
            if q_tokens and sc < 0.14 and not name_hit:
                trace["skipped"].append({
                    "id": s["id"],
                    "name": s["name"],
                    "trigger_mode": tmode,
                    "scope": "on_demand",
                    "score": round(sc, 3),
                    "reason": "low_relevance",
                })
                continue
            reason = "on_demand_relevant"
        matched.append({**s, "_match_reason": reason, "_match_score": round(sc, 3)})
    if not matched:
        return [], trace
    budget = min(4000, 16000 // len(matched))
    result = []
    for s in matched:
        tmode = s.get("trigger_mode") or "always_attach"
        cap = min(budget, 1800) if (tmode in ("on_demand", "explicit_only") and q_tokens) else budget
        body = _extract_relevant_snippet(s["content"], q_tokens, cap) if (tmode in ("on_demand", "explicit_only") and q_tokens) else s["content"]
        if len(body) > cap:
            half = max(0, (cap - 5) // 2)
            body = body[:half] + "\n…\n" + (body[-half:] if half else "")
        result.append({"id":s["id"],"name":s["name"],"provider":s["provider"],
                       "connector":s["connector"],"trigger_mode":tmode,
                       "revision":s["fingerprint"],"body":body})
        trace["matched"].append({
            "id": s["id"],
            "name": s["name"],
            "trigger_mode": tmode,
            "score": s.get("_match_score", 0.0),
            "reason": s.get("_match_reason", ""),
            "chars": len(body),
        })
    return result, trace


def context(db, line, *, query: str = "", flow: str = "", explicit_ids: set[str] | None = None, task_id: str = "", thread_id: str = ""):
    docs, _ = context_with_trace(db, line, query=query, flow=flow, explicit_ids=explicit_ids, task_id=task_id, thread_id=thread_id)
    return docs


def probe_and_plan(
    db,
    store_root: Path | str | None,
    *,
    text: str,
    line: str = "",
    locator: str = "",
    provider: str = "",
    name: str = "",
    trigger_mode: str = "",
    writable: bool | None = None,
) -> dict:
    """Analyze natural-language knowledge integration intent and probe source readiness honestly."""
    raw = str(text or "").strip()
    low = raw.lower()
    target_line = str(line or "").strip() or "personal"
    if not db.execute("SELECT 1 FROM lines WHERE id=?", (target_line,)).fetchone():
        first_line = db.execute("SELECT id FROM lines ORDER BY rowid LIMIT 1").fetchone()
        target_line = first_line["id"] if first_line else "personal"

    # Extract locator (URL or local .md/.txt filename)
    det_loc = str(locator or "").strip()
    if not det_loc:
        m_url = re.search(r"https?://[^\s<>\"'，。；）】]+", raw, re.I)
        if m_url:
            det_loc = m_url.group(0).rstrip(".,;。，）)]")
    if not det_loc:
        m_file = re.search(r"([^\s/\\<>:\"'|?*]+\.(?:md|txt))\b", raw, re.I)
        if m_file:
            det_loc = m_file.group(1)

    # Infer provider & connector
    det_prov = str(provider or "").strip().lower()
    if not det_prov:
        if det_loc and re.search(r"(?:feishu\.cn|larksuite\.com)", det_loc, re.I):
            det_prov = "feishu"
        elif det_loc and re.search(r"alidocs\.dingtalk\.com", det_loc, re.I):
            det_prov = "dingtalk"
        elif det_loc and det_loc.lower().startswith("https://"):
            det_prov = "browser" if re.search(r"登录|鉴权|私有|内网|cookie|session|notion|confluence|语雀|yuque", low) else "web"
        elif det_loc and det_loc.lower().endswith((".md", ".txt")):
            det_prov = "local"
        elif re.search(r"飞书|feishu|lark", low):
            det_prov = "feishu"
        elif re.search(r"钉钉|dingtalk", low):
            det_prov = "dingtalk"
        elif re.search(r"mcp", low):
            det_prov = "mcp"
        elif re.search(r"本地|markdown|\.md|目录|文件|obsidian|vault", low):
            det_prov = "local"
        elif re.search(r"登录|鉴权|私有|后台|语雀|notion|confluence", low):
            det_prov = "browser"
        else:
            det_prov = "web"

    if not det_loc:
        if det_prov == "local":
            det_loc = "知识手册.md"
        elif det_prov == "mcp":
            det_loc = "local:knowledge"

    # Default to @-reference (explicit_only) — never globally inject unless @mentioned or shared in session/project
    det_tmode = str(trigger_mode or "").strip()
    if det_tmode not in TRIGGER_MODES:
        if re.search(r"每次都|常驻|始终|全局注入|always", low):
            det_tmode = "always_attach"
        elif re.search(r"自动检索|按需检索|on_demand", low):
            det_tmode = "on_demand"
        else:
            det_tmode = "explicit_only"
    share_in_line = bool(re.search(r"项目共享|同项目共享|本线共享|默认共享", low))

    det_writable = writable if isinstance(writable, bool) else bool(re.search(r"回写|写入|追加|同步回去|writable|append", low))
    if det_prov in ("web", "browser", "mcp"):
        det_writable = False

    app_flows: list[str] = []
    if re.search(r"调研|竞品|分析|research", low):
        app_flows.append("research")
    if re.search(r"写方案|文稿|文案|汇报|周报|brief", low):
        app_flows.append("brief")
    if re.search(r"研发|代码|开发|评审|build", low):
        app_flows.append("build")

    # Infer human-friendly name
    det_name = str(name or "").strip()[:80]
    if not det_name:
        m_named = re.search(r"(?:叫做?|名为|名称为?|《|「)([^》」\s，。；]{2,28})(?:》|」)?", raw)
        if m_named:
            det_name = m_named.group(1).strip()
    if not det_name:
        if det_prov == "feishu":
            det_name = "飞书知识库"
        elif det_prov == "dingtalk":
            det_name = "钉钉文档库"
        elif det_prov == "local" and det_loc:
            det_name = Path(det_loc).stem[:40] or "本地知识文档"
        elif det_prov in ("web", "browser") and det_loc:
            host = (urlsplit(det_loc).hostname or "").replace("www.", "")
            det_name = f"{host} 文档" if host else "线上知识源"
        else:
            det_name = "外部知识源"

    connector = CONNECTOR_FOR_PROVIDER.get(det_prov, "public_web")
    auth_state = "ready"
    auth_hint = ""
    preview = ""
    needs_locator = not bool(det_loc)

    # Honest environment & reachability probe
    if det_prov == "feishu":
        has_cli = bool(shutil.which("lark-cli"))
        if not has_cli:
            auth_state = "needs_auth"
            auth_hint = "未检测到 lark-cli；建议先配置飞书凭证，或改用「隔离浏览器登录态」读取该链接"
        else:
            auth_state = "ready"
            auth_hint = "已检测到 lark-cli，确认接入后将通过平台 CLI 只读同步"
    elif det_prov == "dingtalk":
        has_cli = bool(shutil.which("dws"))
        if not has_cli:
            auth_state = "needs_auth"
            auth_hint = "未检测到钉钉 CLI (dws)；建议先配置钉钉凭证，或改用「隔离浏览器登录态」同步"
        else:
            auth_state = "ready"
    elif det_prov == "browser":
        auth_state = "needs_auth"
        auth_hint = "该源需登录态访问；将通过 Veeco 隔离浏览器池（不碰个人日常浏览器）完成登录后同步"
    elif det_prov == "local" and det_loc and store_root:
        base = Path(os.environ.get("APLIOT_KNOWLEDGE_ROOT") or Path(store_root) / "knowledge") / target_line
        fpath = base / Path(det_loc).name
        if fpath.is_file():
            try:
                preview = fpath.read_text(encoding="utf-8-sig", errors="replace").strip()[:220]
                auth_state = "ready"
                auth_hint = "已命中本地文档，可直接接入并同步"
            except OSError:
                auth_state = "error"
                auth_hint = "文件存在但当前不可读，请检查权限"
        else:
            auth_state = "ready"
            auth_hint = f"确认接入后将绑定组织线知识目录文件：{Path(det_loc).name}"
    elif det_prov == "web" and det_loc:
        try:
            _assert_public_https_url(det_loc)
            auth_state = "ready"
            auth_hint = "公网 HTTPS 地址格式合法，确认后自动拉取正文并生成内容哈希"
        except Problem as exc:
            auth_state = "error"
            auth_hint = str(exc)

    return {
        "name": det_name,
        "line": target_line,
        "provider": det_prov,
        "connector": connector,
        "locator": det_loc,
        "needs_locator": needs_locator,
        "writable": det_writable,
        "access_mode": "append_only" if det_writable else "read_only",
        "trigger_mode": det_tmode,
        "share_in_line": share_in_line,
        "applicable_flows": app_flows,
        "sync_policy": "interval",
        "auth_state": auth_state,
        "auth_hint": auth_hint,
        "preview": preview,
        "summary": f"{det_name}（{connector} · {'可回写' if det_writable else '只读'}）",
    }


def local_document(store, src, append=None):
    base = Path(os.environ.get("APLIOT_KNOWLEDGE_ROOT") or store.root/"knowledge")
    directory = base/src["line"]
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    if directory.is_symlink():
        raise Problem("知识目录不能是符号链接")
    path = directory/src["locator"]
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    flags |= (os.O_RDWR|os.O_APPEND|os.O_CREAT) if src["writable"] else os.O_RDONLY
    with os.fdopen(os.open(path,flags,0o600), "r+b" if src["writable"] else "rb") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX if append else fcntl.LOCK_SH)
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Problem("知识源必须是普通文件")
        raw = stream.read(MAX_BYTES+1)
        extra = append.encode() if append else b""
        if len(raw)+len(extra)>MAX_BYTES:
            raise Problem("文档超过 256 KiB，请按主题拆分")
        if append:
            stream.write(extra)
            stream.flush()
            os.fsync(stream.fileno())
        return raw.decode("utf-8-sig")


def cli_document(src, append=None):
    if src["provider"] == "feishu":
        args = ["lark-cli","docs","+update" if append else "+fetch","--as","user",
                "--doc",src["locator"],"--doc-format","markdown","--format","json"]
    else:
        args = ["dws","doc","update" if append else "read","--node",src["locator"],"--format","json"]
    with tempfile.TemporaryDirectory() as cwd:
        if append:
            Path(cwd,"note.md").write_text(append,encoding="utf-8")
            args += (["--command","append","--content","@note.md"] if src["provider"]=="feishu"
                     else ["--mode","append","--content-file","note.md"])
        result = subprocess.run(args,cwd=cwd,capture_output=True,timeout=30)
    if result.returncode:
        raise Problem("文档调用失败，请核对 CLI 登录、文档标识和权限")
    value = json.loads(result.stdout)
    if value.get("ok") is False or value.get("success") is False:
        raise Problem("平台未确认文档操作")
    if append:
        return
    body = value.get("data",value)
    doc = body.get("document",body)
    content = doc.get("content") if src["provider"]=="feishu" else doc.get("markdown",doc.get("content"))
    if not isinstance(content,str):
        raise Problem("未识别文档正文格式")
    if len(content.encode())>MAX_BYTES:
        raise Problem("文档超过 256 KiB，请按主题拆分")
    return content


def _extract_readable_web_text(raw_text, content_type):
    if "html" not in (content_type or "").lower():
        return raw_text.strip()
    cleaned = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw_text)
    cleaned = re.sub(r"(?i)</?(?:p|div|li|br|h[1-6]|tr|section|article|blockquote)[^>]*>", "\n", cleaned)
    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
    cleaned = html_lib.unescape(cleaned)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def web_document(src, append=None):
    if append:
        raise Problem("外部网页/腾讯文档链接不支持回写")
    url = _assert_public_https_url(src["locator"])
    _verify_public_dns(url)
    opener = urllib.request.build_opener(_PublicRedirectHandler())
    req = urllib.request.Request(
        src["locator"],
        headers={"User-Agent": "Apliot/1.0 (+local-workbench)", "Accept": "text/markdown,text/plain,text/html;q=0.9,*/*;q=0.5"},
    )
    try:
        with opener.open(req, timeout=15) as resp:
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise Problem("该链接需要登录或未开启公开只读权限")
        raise Problem(f"网页读取失败（HTTP {exc.code}）")
    except (urllib.error.URLError, TimeoutError, OSError):
        raise Problem("无法访问该网页地址，请检查网络或链接有效性")
    if len(raw) > MAX_BYTES:
        raw = raw[:MAX_BYTES]
    text = _extract_readable_web_text(raw.decode("utf-8", "replace"), ctype)
    if not text.strip():
        raise Problem("网页未返回可提取的正文内容，可能需先登录")
    return text


def document(store, src, append=None):
    if src["provider"]=="local":
        return local_document(store,src,append)
    if src["provider"]=="web":
        return web_document(src,append)
    if src["provider"]=="browser":
        raise Problem("该知识源需通过隔离浏览器池登录授权后抓取正文")
    if src["provider"]=="mcp":
        raise Problem("MCP 知识源按需通过工具实时检索，无需本地镜像同步")
    return cli_document(src,append)


def sync_once(store):
    stamp = now()
    lease = uid()
    with store.tx() as db:
        row = db.execute("""SELECT * FROM knowledge_sources WHERE enabled=1 AND due<=?
                         ORDER BY due,rowid LIMIT 1""",(stamp,)).fetchone()
        if row is None:
            return False
        src = dict(row)
        db.execute("UPDATE knowledge_sources SET lease=?,due=? WHERE id=?",(lease,stamp+180,src["id"]))
    name = src["id"]
    content = None
    message = "已同步"
    more = False
    try:
        content = document(store,src)
        with store.tx() as db:
            if not db.execute("SELECT 1 FROM knowledge_sources WHERE id=? AND lease=?",(name,lease)).fetchone():
                return True
            exports = rows(db,"""SELECT x.note,x.state,n.body FROM knowledge_exports x JOIN notes n ON x.note=n.id
                            WHERE x.source=? AND x.state!='done' ORDER BY n.rowid""",(name,))
            pending = None
            for item in exports:
                marker = "Apliot-"+item["note"]
                if marker in content:
                    db.execute("UPDATE knowledge_exports SET state='done' WHERE source=? AND note=?",(name,item["note"]))
                elif item["state"]=="sent":
                    message="存在待核实的写入，未重复追加"
                elif src["writable"] and pending is None:
                    pending = item
            if pending:
                db.execute("UPDATE knowledge_exports SET state='sent' WHERE source=? AND note=?",(name,pending["note"]))
        if pending:
            marker = "Apliot-"+pending["note"]
            document(store,src,"\n\n"+pending["body"]+"\n\n"+marker+"\n")
            content = document(store,src)
            if marker not in content:
                raise Problem("追加结果待核实，将继续回读")
            with store.tx() as db:
                db.execute("UPDATE knowledge_exports SET state='done' WHERE source=? AND note=?",(name,pending["note"]))
            more = len(exports)>1 and any(x["state"]=="pending" and x!=pending for x in exports)
    except FileNotFoundError:
        message = "缺少本地文件或平台 CLI"
    except (OSError,ValueError,TypeError,AttributeError,Problem,subprocess.TimeoutExpired) as exc:
        message = str(exc) if isinstance(exc,Problem) else "同步失败："+type(exc).__name__
    with store.tx() as db:
        body = content or ""
        db.execute("""UPDATE knowledge_sources SET lease='',due=?,content=?,fingerprint=?,health=?,synced=?
                   WHERE id=? AND lease=?""",(now() if more else now()+INTERVAL,body,
                   hashlib.sha256(body.encode()).hexdigest() if content is not None else "",
                   message,now() if content is not None else src["synced"],name,lease))
    return True


def sync_loop(store,stop):
    while not stop.is_set():
        try:
            if sync_once(store):
                continue
        except Exception:
            logging.exception("知识源同步异常")
        stop.wait(3)
