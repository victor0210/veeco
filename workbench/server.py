import base64
import binascii
import gzip
import hashlib
import hmac
import json
import mimetypes
import os
import platform
import re
import shutil
import socket
import sqlite3
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from . import (agent_core, agent_quota, agy_core, app_update, artifacts, browser_pool, ceo_channels, code_changes, collab, custom_agents, desktop, ext_bridge,
               followup_hints, goals_plans, handoff, knowledge, line_context, mcp_hub, mcp_server, my_workflows, office, office_skins, platform_os, providers, relay_client, relay_push,
               remote_screen, schedules, skills, ssh_nodes, tab_bridge, task_queue, task_todolist, uploads, usage,
               workflow_hub, workflows, ws_proto)
from .application.im import weekly
from .agents import (available, cancel_task_process, computer_use_capabilities, get_live_activity, live_activity_brief,
                     validate_computer_use_assignment, wake_workers)
from .grok import routines
from .store import (AGENTS,CATALOG,FLOWS,Problem,ack_map,ack_tasks,archive_map,confirm,continue_task,create_candidate,delete_item,digest,event,field,fork_task,get_last_exec_global,infer_flow,ingest,
                    is_valid_agent_spec,line_last_exec_map,now,one,pack,pin_map,rename_item,resolve_task_titles,rows,run_started_map,save_line_last_exec,save_task_params,set_archived,set_pinned,stop_line_tasks,task_action,task_params_map,task_phases,task_turns,uid)

STATIC = Path(__file__).resolve().parent.parent/"static"
_STATIC_CACHE_LOCK = threading.Lock()
_STATIC_CACHE: dict[tuple[str, bool], tuple[int, int, str, bytes, bytes | None]] = {}


def _load_static_cached(file: Path, *, inject_local_desktop: bool = False) -> tuple[str, bytes, bytes | None]:
    """Return ``(etag, raw_bytes, gzip_bytes_or_none)`` cached by file mtime+size."""
    st = file.stat()
    mtime_ns = int(getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000)))
    fsize = int(st.st_size)
    cache_key = (str(file), bool(inject_local_desktop))
    with _STATIC_CACHE_LOCK:
        hit = _STATIC_CACHE.get(cache_key)
        if hit is not None and hit[0] == mtime_ns and hit[1] == fsize:
            return hit[2], hit[3], hit[4]
    raw = file.read_bytes()
    if inject_local_desktop:
        raw = raw.replace(b'data-local-desktop="off"', b'data-local-desktop="on"', 1)
    tag_suffix = "d" if inject_local_desktop else "r"
    etag = f'W/"{mtime_ns:x}-{fsize:x}-{tag_suffix}"'
    gz = gzip.compress(raw, compresslevel=5) if len(raw) >= 2048 else None
    with _STATIC_CACHE_LOCK:
        _STATIC_CACHE[cache_key] = (mtime_ns, fsize, etag, raw, gz)
    return etag, raw, gz


_LAN_IP_CACHE = {"ts": 0.0, "ip": ""}
_LAN_STATUS = {"listening": False, "url": "", "port": 8766, "error": "", "cert_sha256": ""}
_SUBSYSTEM_LOCK = threading.Lock()
_SUBSYSTEM_HEALTH: dict[str, dict] = {}


def set_subsystem_health(name: str, status: str, detail: str = ""):
    with _SUBSYSTEM_LOCK:
        _SUBSYSTEM_HEALTH[str(name)] = {
            "status": str(status or "ok"),
            "detail": str(detail or "")[:240],
            "updated": now(),
        }


def _safe_rmtree_under(base_dir: Path, target: Path) -> None:
    try:
        base_res = base_dir.resolve()
        tgt_res = target.resolve()
        if tgt_res != base_res and tgt_res.is_relative_to(base_res):
            shutil.rmtree(tgt_res, ignore_errors=True)
    except OSError:
        pass


def get_subsystem_health() -> dict[str, dict]:
    with _SUBSYSTEM_LOCK:
        return {k: dict(v) for k, v in _SUBSYSTEM_HEALTH.items()}


def set_lan_listener_status(
    listening: bool,
    url: str = "",
    port: int = 8766,
    error: str = "",
    cert_sha256: str = "",
):
    _LAN_STATUS["listening"] = bool(listening)
    _LAN_STATUS["url"] = str(url or "")
    _LAN_STATUS["port"] = int(port or 8766)
    _LAN_STATUS["error"] = str(error or "")
    if cert_sha256 or not listening:
        _LAN_STATUS["cert_sha256"] = str(cert_sha256 or "").strip().lower()


def _detect_lan_ip():
    import ipaddress
    import subprocess
    now_ts = now()
    if now_ts - _LAN_IP_CACHE["ts"] < 30 and _LAN_IP_CACHE["ts"] > 0:
        return _LAN_IP_CACHE["ip"]
    ip = ""

    def _is_good_lan(addr):
        try:
            obj = ipaddress.IPv4Address(addr)
        except ipaddress.AddressValueError:
            return False
        # Skip loopback, link-local, carrier-grade NAT (100.64/10 Tailscale/CGNAT), and fake-ip TUN (198.18/15)
        if obj.is_loopback or obj.is_link_local:
            return False
        if obj in ipaddress.IPv4Network("198.18.0.0/15"):
            return False
        if obj in ipaddress.IPv4Network("100.64.0.0/10"):
            return False
        return obj.is_private

    if sys.platform == "darwin":
        for iface in ("en0", "en1", "en2"):
            try:
                out = subprocess.check_output(["/usr/sbin/ipconfig", "getifaddr", iface], stderr=subprocess.DEVNULL, text=True, timeout=0.4).strip()
                if out and _is_good_lan(out):
                    ip = out
                    break
            except (OSError, subprocess.SubprocessError):
                continue

    if not ip:
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(0.2)
            sock.connect(("10.255.255.255", 1))
            cand = sock.getsockname()[0]
            if cand and _is_good_lan(cand):
                ip = cand
        except OSError:
            ip = ""
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    _LAN_IP_CACHE["ts"] = now_ts
    _LAN_IP_CACHE["ip"] = ip
    return ip


def _terminal_info(*, agents=None, cu_enabled=None, data_root=None):
    host = socket.gethostname().removesuffix(".local")
    lan_ip = _detect_lan_ip()
    default_lan_url = f"https://{lan_ip}:8766" if lan_ip else ""
    lan_url = _LAN_STATUS["url"] or default_lan_url
    runtime_root = Path(data_root) if data_root is not None else (Path(__file__).resolve().parent.parent / ".runtime")
    remote_url = str(os.getenv("APLIOT_REMOTE_URL") or "").strip()
    tailscale_url = str(os.getenv("APLIOT_TAILSCALE_URL") or "").strip()
    explicit_env_remote = remote_url or tailscale_url
    relay_status = relay_client.get_relay_tunnel_status(runtime_root)
    relay_pub = str(relay_status.get("public_url") or "").strip().rstrip("/")
    relay_live_url = relay_pub if (relay_status.get("enabled") and relay_status.get("connected") and relay_pub) else ""
    file_remote = ""
    if not explicit_env_remote:
        for fname in ("remote-url", "tailscale-url"):
            fpath = runtime_root / fname
            if fpath.is_file():
                try:
                    val = fpath.read_text(encoding="utf-8").strip().rstrip("/")
                    if val:
                        file_remote = val
                        break
                except OSError:
                    continue
    effective_remote = explicit_env_remote or relay_live_url or file_remote or (relay_pub if relay_status.get("enabled") else "")
    if effective_remote and relay_pub and effective_remote.rstrip("/") == relay_pub:
        remote_kind = "relay"
    elif ".ts.net" in effective_remote:
        remote_kind = "tailscale"
    elif effective_remote:
        remote_kind = "custom"
    else:
        remote_kind = ""
    cert_sha256 = str(_LAN_STATUS.get("cert_sha256") or "").strip().lower()
    if not cert_sha256:
        try:
            from .lan_tls import read_lan_cert_fingerprint
            cert_sha256 = read_lan_cert_fingerprint(runtime_root)
        except Exception:
            cert_sha256 = ""
    return {
        "hostname": host,
        "lan_ip": lan_ip,
        "display_addr": lan_ip or host or "127.0.0.1",
        "platform": sys.platform,
        "agents": list(agents) if agents is not None else sorted(available()),
        "computer_use_enabled": bool(cu_enabled) if cu_enabled is not None else bool(computer_use_capabilities().get("enabled")),
        "artifacts_ready": True,
        "lan_url": lan_url,
        "lan_listening": bool(_LAN_STATUS["listening"]),
        "lan_error": _LAN_STATUS["error"],
        "lan_cert_sha256": cert_sha256,
        "bonjour_service": "_veeco._tcp" if _LAN_STATUS["listening"] else "",
        "remote_url": effective_remote,
        "tailscale_url": effective_remote,
        "remote_kind": remote_kind,
        "relay_enabled": bool(relay_status.get("enabled")),
        "relay_connected": bool(relay_status.get("connected")),
        "relay_base_url": str(relay_status.get("custom_relay_url") or ""),
        "relay_url": relay_pub,
        "relay_error": str(relay_status.get("last_error") or ""),
        "local_url": "http://127.0.0.1:8765",
    }


def _build_app_pair_uri(code: str, terminal: dict) -> str:
    params: list[tuple[str, str]] = [("code", str(code or "").strip())]
    host = str(terminal.get("hostname") or "").strip()
    lan_url = str(terminal.get("lan_url") or "").strip().rstrip("/")
    ts_url = str(terminal.get("tailscale_url") or "").strip().rstrip("/")
    fp = str(terminal.get("lan_cert_sha256") or "").strip().lower()
    if host:
        params.append(("host", host[:64]))
    if lan_url:
        params.append(("lan", lan_url))
    if ts_url:
        params.append(("ts", ts_url))
    if fp:
        params.append(("fp", fp))
    return "veeco://pair?" + urlencode(params)


def cookie_values(headers, name):
    """Extract all values for *name* without choking on sibling non-RFC cookies (e.g. unquoted JSON)."""
    raw_headers = headers.get_all("Cookie") if hasattr(headers, "get_all") else None
    if not raw_headers:
        single = headers.get("Cookie", "")
        raw_headers = [single] if single else []
    values = []
    for header in raw_headers:
        for chunk in str(header or "").split(";"):
            if "=" not in chunk:
                continue
            k, v = chunk.split("=", 1)
            if k.strip() != name:
                continue
            val = v.strip()
            if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
                val = val[1:-1]
            if val:
                values.append(val)
    return values


def snapshot(db, store_root=None, *, local_desktop: bool = False, lite: bool = False):
    att_map = uploads.attachments_map(db)
    arch = archive_map(db)
    pins = pin_map(db)
    acks = ack_map(db)
    art_counts = artifacts.artifacts_count_map(db)
    col = collab.snapshot_collab(db)
    mode_map = {r["key"].split(":", 1)[1]: r["value"] for r in rows(db, "SELECT key, value FROM meta WHERE key LIKE 'task_mode:%'")}
    params_map = task_params_map(db)
    phases_map = {}
    for r in rows(db, "SELECT key, value FROM meta WHERE key LIKE 'task_phases:%'"):
        tid_k = r["key"].split(":", 1)[1]
        try:
            parsed_ph = json.loads(r["value"] or "[]")
            if isinstance(parsed_ph, list) and parsed_ph:
                phases_map[tid_k] = [str(x).strip() for x in parsed_ph if str(x).strip()]
        except (ValueError, TypeError):
            pass
    turn_counts = {r["task"]: int(r["cnt"] or 0) for r in rows(db, "SELECT task, count(*) AS cnt FROM events WHERE kind='turn_user' GROUP BY task")}
    plan_map = goals_plans.task_plans_map(db)
    todo_map = task_todolist.todolists_map(db)
    queues_map = task_queue.list_queues_map(db)
    questions_map = task_queue.pending_questions_map(db)
    cand_rows = rows(db,"SELECT c.*,COALESCE(s.name,w.name,sc.title,c.source) AS origin FROM candidates c LEFT JOIN sources s ON c.source=s.id LEFT JOIN workflows w ON c.source='workflow:'||w.id LEFT JOIN schedules sc ON c.source='schedule:'||sc.id WHERE c.status='pending' ORDER BY c.created DESC,c.rowid DESC")
    for c in cand_rows:
        c["attachments"] = att_map.get(c["id"], [])
        c["exec_mode"] = mode_map.get(c["id"], "full")
        c["model_params"] = params_map.get(c["id"], {})
        c["archived_at"] = arch.get(("candidate", c["id"]), 0)
        c["pinned_at"] = pins.get(("candidate", c["id"]), 0)
    task_rows = rows(db,"""SELECT t.rowid AS seq,t.id,t.status,t.stage,t.tries,t.revision,t.priority,t.created,t.updated,t.line,t.reason,t.wake,
                        (SELECT e.body FROM events e WHERE e.task=t.id AND e.kind='start' ORDER BY e.id DESC LIMIT 1) AS last_start,
                        COALESCE((SELECT s.agent FROM steps s WHERE s.task=t.id
                                  ORDER BY CASE WHEN s.stage = (SELECT MAX(s2.stage) FROM steps s2 WHERE s2.task=s.task)
                                                     AND (SELECT count(*) FROM steps s3 WHERE s3.task=s.task) > 1
                                                THEN 0 ELSE 1 END DESC, s.stage DESC LIMIT 1), '') AS delivery_agent,
                        (SELECT substr(d.body, 1, 500) FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivery_excerpt,
                        (SELECT d.created FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivered_at,
                        substr(c.body, 1, 400) AS body_excerpt,
                        c.title,c.criteria,c.flow,c.goal,c.agent,c.reviewer FROM tasks t JOIN candidates c ON c.id=t.id
                        ORDER BY t.priority DESC,t.created DESC,t.rowid DESC""")
    title_map = resolve_task_titles(db, task_rows)
    run_start_map = run_started_map(db, task_rows)
    for t in task_rows:
        tinfo = title_map.get(t["id"])
        if tinfo:
            t["title"] = tinfo["session_title"]
            t["current_title"] = tinfo["current_title"]
        else:
            t["current_title"] = t["title"]
        t["attachments"] = att_map.get(t["id"], [])
        t["exec_mode"] = mode_map.get(t["id"], "full")
        t["model_params"] = params_map.get(t["id"], {})
        t["phases"] = phases_map.get(t["id"]) or list(FLOWS.get(t["flow"], []))
        plan_info = plan_map.get(t["id"])
        t["plan_status"] = plan_info["status"] if plan_info else ""
        t["plan_revision"] = plan_info["revision"] if plan_info else 0
        if plan_info:
            t["plan"] = plan_info
        todo_info = todo_map.get(t["id"])
        t["todolist_version"] = int(todo_info.get("version") or 0) if todo_info else 0
        if todo_info:
            t["todolist"] = todo_info
        t["turns_count"] = max(1, turn_counts.get(t["id"], 1))
        t["artifacts_count"] = art_counts.get(t["id"], 0)
        t["collab_count"] = col["counts"].get(t["id"], 0)
        t["archived_at"] = arch.get(("task", t["id"]), 0)
        t["pinned_at"] = pins.get(("task", t["id"]), 0)
        t["acked_at"] = acks.get(t["id"], 0)
        t["queued_messages"] = queues_map.get(t["id"], [])
        t["pending_question"] = questions_map.get(t["id"])
        t["run_started_at"] = run_start_map.get(t["id"], 0)
        if t["status"] == "running":
            summary, seq = live_activity_brief(t["id"])
            t["live_summary"] = summary
            t["live_seq"] = seq
        else:
            t["live_summary"] = ""
            t["live_seq"] = 0
    ctx_map = line_context.all_line_contexts(db, store_root=store_root)
    last_exec_map = line_last_exec_map(db, params_map=params_map)
    line_rows = [
        {**l, "pinned_at": pins.get(("line", l["id"]), 0), "context": ctx_map.get(l["id"], line_context.empty_context(l["id"], store_root=store_root)), "last_exec": last_exec_map.get(l["id"])}
        for l in rows(db, "SELECT * FROM lines ORDER BY name")
    ]
    prov_state = providers.list_providers(db, store_root)
    avail_agents = sorted(available())
    cu_caps = computer_use_capabilities()
    bp_root = browser_pool.pool_root_for_store(store_root)
    bp_summary = browser_pool.fast_slots_summary(root=bp_root)
    if isinstance(cu_caps, dict):
        cu_caps = {**cu_caps, "browser_pool": bp_summary}
    out = {
        "weekly_packets":rows(db,"SELECT p.candidate,p.week,p.included,p.skipped,p.start,p.cutoff,b.workflow FROM weekly_packets p JOIN weekly_bindings b ON b.source=p.source WHERE p.candidate IS NOT NULL"),
        "workflows":workflows.listing(db),
        "schedules":schedules.listing(db),
        "knowledge_sources":knowledge.listing(db),
        "knowledge_bindings":knowledge.list_all_bindings(db),
        "lines":line_rows,
        "line_last_exec":last_exec_map,
        "tips":rows(db,"""SELECT p.*,count(t.first_pass) AS evaluated,coalesce(sum(t.first_pass),0) AS first_pass
                      FROM tips p LEFT JOIN trials t ON t.lesson=p.id GROUP BY p.id ORDER BY p.created DESC"""),
        "patterns":rows(db,"""SELECT t.line,c.flow,count(*) AS total,
               sum(EXISTS(SELECT 1 FROM events e WHERE e.task=t.id AND e.kind='rejected')) AS reworked
               FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.status='done' AND t.updated>=?
               GROUP BY t.line,c.flow""",(now()-30*86400,)),
        "engine_receipts":rows(db,"""SELECT t.line,s.agent,max(d.created) AS verified
                  FROM steps s JOIN deliveries d ON d.task=s.task JOIN tasks t ON t.id=s.task GROUP BY t.line,s.agent"""),
        "learning":rows(db,"""SELECT line,flow,stage,agent,count(*) AS samples,sum(ok) AS positive
                           FROM observations GROUP BY line,flow,stage,agent"""),
        "reviews":rows(db,"""SELECT t.id,t.line,c.title,f.prediction,f.signal,
                          CASE WHEN EXISTS(SELECT 1 FROM events e WHERE e.task=t.id AND e.kind='rejected') THEN '需要返工'
                          ELSE '一次通过' END AS actual FROM forecasts f JOIN tasks t ON t.id=f.task
                          JOIN candidates c ON c.id=t.id WHERE t.status='done' ORDER BY t.updated DESC LIMIT 100"""),
        "goals":goals_plans.list_enriched_goals(db),
        "candidates":cand_rows,
        "tasks":task_rows,
        "collab_links":col["links"],
        "context_cards":col["cards"],
        "sources":rows(db,"SELECT id,line,name,kind,scope,health,enabled FROM sources"),
        "notes":rows(db,"SELECT * FROM notes ORDER BY created DESC"),
        "shared":[CATALOG[k["key"].split(":")[-1]] for k in rows(db,"SELECT DISTINCT key FROM meta WHERE key LIKE 'shared:%'")],
        "grok_lines":list(routines()),
        "targets":rows(db,"SELECT id,line,name,kind FROM targets"),"agents":avail_agents,
        "computer_use":cu_caps,"flows":FLOWS,
        "browser_pool":bp_summary,
        "agent_core":agent_core.agent_status(db, store_root),
        "agent_threads":agent_core.list_threads(db),
        "agent_proposals":mcp_server.list_proposals(db),
        "mcp_hub":mcp_hub.list_servers(db, store_root, include_audit=True),
        "providers":prov_state,
        "workflow_hub":workflow_hub.get_workflow_hub(db, store_root, fast=True),
        "autopilot_digest":workflow_hub.get_autopilot_digest(db, store_root),
        "my_workflows":my_workflows.list_my_workflows(db),
        "pending_workflow_gates":my_workflows.list_pending_workflow_gates(db),
        "onboarding":providers.get_onboarding_state(db, store_root, local_desktop=local_desktop),
        "subsystem_health":get_subsystem_health(),
        "notch_pet":get_notch_config(db),
        "ui_prefs":get_ui_prefs(db),
        "office_layouts":office.listing(db),
        "usage_summary":usage.usage_summary(db, days=30),
        "agent_quotas":agent_quota.get_agent_quotas(db, store_root),
        "tab_grants":tab_bridge.list_grants(db),
        "ssh_nodes":ssh_nodes.list_nodes(db),
        "remote_relay":relay_push.get_relay_config(db),
        "remote_screen_sessions":remote_screen.MANAGER.list_sessions(),
        "platform_os":platform_os.platform_capabilities(),
        "terminal":_terminal_info(agents=avail_agents, cu_enabled=bool(cu_caps.get("enabled"))),
    }
    if lite:
        out["_lite"] = True
    else:
        out["my_workflow_registry"] = my_workflows.get_node_registry()
        out["my_workflow_templates"] = my_workflows.list_templates()
        out["office_skins"] = office_skins.list_skins(db)
    return out


_MOBILE_CAND_BODY_LIMIT = 2400


def mobile_snapshot(db, store_root=None) -> dict:
    """Compact state payload tailored for native mobile clients (10x smaller & faster)."""
    arch = archive_map(db)
    pins = pin_map(db)
    acks = ack_map(db)
    art_counts = artifacts.artifacts_count_map(db)
    mode_map = {
        r["key"].split(":", 1)[1]: r["value"]
        for r in rows(db, "SELECT key, value FROM meta WHERE key LIKE 'task_mode:%'")
    }
    turn_counts = {
        r["task"]: int(r["cnt"] or 0)
        for r in rows(db, "SELECT task, count(*) AS cnt FROM events WHERE kind='turn_user' GROUP BY task")
    }
    plan_map = goals_plans.task_plans_map(db)
    queues_map = task_queue.list_queues_map(db)
    questions_map = task_queue.pending_questions_map(db)

    cand_rows = rows(
        db,
        """SELECT c.id, c.line, c.title, c.body, c.criteria, c.flow, c.agent, c.reviewer,
                  c.version, c.created,
                  COALESCE(s.name,w.name,sc.title,c.source) AS origin
           FROM candidates c
           LEFT JOIN sources s ON c.source=s.id
           LEFT JOIN workflows w ON c.source='workflow:'||w.id
           LEFT JOIN schedules sc ON c.source='schedule:'||sc.id
           WHERE c.status='pending'
           ORDER BY c.created DESC, c.rowid DESC""",
    )
    compact_cands: list[dict] = []
    for c in cand_rows:
        raw_body = str(c.get("body") or "")
        body_truncated = len(raw_body) > _MOBILE_CAND_BODY_LIMIT
        compact_cands.append({
            "id": c["id"],
            "line": c["line"],
            "title": c["title"],
            "body": raw_body[:_MOBILE_CAND_BODY_LIMIT] if body_truncated else raw_body,
            "body_truncated": body_truncated,
            "criteria": str(c.get("criteria") or "")[:600],
            "flow": c["flow"],
            "agent": c["agent"],
            "reviewer": c["reviewer"],
            "origin": c["origin"],
            "version": c["version"],
            "created": c["created"],
            "exec_mode": mode_map.get(c["id"], "full"),
            "archived_at": arch.get(("candidate", c["id"]), 0),
            "pinned_at": pins.get(("candidate", c["id"]), 0),
        })

    task_rows = rows(
        db,
        """SELECT t.id, t.status, t.revision, t.priority, t.created, t.updated, t.line, t.reason,
                  COALESCE((SELECT s.agent FROM steps s WHERE s.task=t.id
                            ORDER BY CASE WHEN s.stage = (SELECT MAX(s2.stage) FROM steps s2 WHERE s2.task=s.task)
                                               AND (SELECT count(*) FROM steps s3 WHERE s3.task=s.task) > 1
                                          THEN 0 ELSE 1 END DESC, s.stage DESC LIMIT 1), '') AS delivery_agent,
                  (SELECT substr(d.body, 1, 280) FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivery_excerpt,
                  (SELECT d.created FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivered_at,
                  substr(c.body, 1, 200) AS body_excerpt,
                  c.title, c.flow, c.agent
           FROM tasks t JOIN candidates c ON c.id=t.id
           ORDER BY t.priority DESC, t.created DESC, t.rowid DESC""",
    )
    title_map = resolve_task_titles(db, task_rows)
    run_start_map = run_started_map(db, task_rows)
    params_map = task_params_map(db)
    compact_tasks: list[dict] = []
    for t in task_rows:
        tid = t["id"]
        tinfo = title_map.get(tid)
        title = tinfo["session_title"] if tinfo else t["title"]
        current_title = tinfo["current_title"] if tinfo else t["title"]
        plan_info = plan_map.get(tid)
        if t["status"] == "running":
            summary, seq = live_activity_brief(tid)
        else:
            summary, seq = "", 0
        entry: dict = {
            "id": tid,
            "title": title,
            "current_title": current_title,
            "line": t["line"],
            "status": t["status"],
            "reason": t["reason"],
            "priority": t["priority"],
            "revision": t["revision"],
            "created": t["created"],
            "updated": t["updated"],
            "run_started_at": run_start_map.get(tid, 0),
            "delivered_at": t["delivered_at"] or 0,
            "acked_at": acks.get(tid, 0),
            "archived_at": arch.get(("task", tid), 0),
            "pinned_at": pins.get(("task", tid), 0),
            "flow": t["flow"],
            "agent": t["agent"],
            "delivery_agent": t["delivery_agent"] or "",
            "delivery_excerpt": t["delivery_excerpt"] or "",
            "body_excerpt": t["body_excerpt"] or "",
            "exec_mode": mode_map.get(tid, "full"),
            "artifacts_count": art_counts.get(tid, 0),
            "turns_count": max(1, turn_counts.get(tid, 1)),
            "live_summary": summary,
            "live_seq": seq,
            "plan_status": plan_info["status"] if plan_info else "",
            "plan_revision": plan_info["revision"] if plan_info else 0,
            "queued_messages": queues_map.get(tid, []),
        }
        t_params = params_map.get(tid)
        if t_params:
            entry["model_params"] = t_params
        if plan_info and t["status"] == "waiting" and t["reason"] == "plan_confirm":
            entry["plan"] = plan_info
        q_item = questions_map.get(tid)
        if q_item:
            entry["pending_question"] = q_item
        compact_tasks.append(entry)

    ctx_map = line_context.all_line_contexts(db, store_root=store_root)
    last_exec_map = line_last_exec_map(db, params_map=params_map)
    line_rows = [
        {
            "id": l["id"],
            "name": l["name"],
            "pinned_at": pins.get(("line", l["id"]), 0),
            "default_agent": str((ctx_map.get(l["id"]) or {}).get("default_agent") or ""),
        }
        for l in rows(db, "SELECT id, name FROM lines ORDER BY name")
    ]
    compact_wfs = [
        {
            "id": w.get("id", ""),
            "line": w.get("line", "personal"),
            "name": w.get("name", ""),
            "description": w.get("description", ""),
            "enabled": bool(w.get("enabled", True)),
            "trigger_type": w.get("trigger_type", "manual"),
            "node_count": int(w.get("node_count") or len(w.get("nodes") or [])),
            "updated": int(w.get("updated") or 0),
            "last_run": w.get("last_run"),
        }
        for w in my_workflows.list_my_workflows(db)
    ]
    avail_agents = sorted(available())
    prov_state = providers.list_providers(db, store_root)
    default_eng = prov_state.get("default_engine") if isinstance(prov_state.get("default_engine"), dict) else {}
    routing_cfg = prov_state.get("routing") if isinstance(prov_state.get("routing"), dict) else {}
    ui_prefs = get_ui_prefs(db)
    global_last = get_last_exec_global(db, last_exec_map=last_exec_map)
    preferred_exec_agent = str(ui_prefs.get("preferred_exec_agent") or (global_last or {}).get("agent") or "").strip()
    compact_last_exec = {
        k: {
            "agent": str(v.get("agent") or ""),
            "updated": int(v.get("updated") or 0),
            **({"model_params": dict(v["model_params"])} if isinstance(v.get("model_params"), dict) and v["model_params"] else {}),
        }
        for k, v in last_exec_map.items()
        if isinstance(v, dict) and v.get("agent")
    }
    agent_models: list[dict] = []
    seen_agent_models: set[str] = set()
    for c in (prov_state.get("cli_agents") or []):
        if not isinstance(c, dict):
            continue
        aid = str(c.get("id") or "").strip()
        if not aid or aid in seen_agent_models or not (c.get("installed") or c.get("enabled")):
            continue
        seen_agent_models.add(aid)
        caps = c.get("capabilities") if isinstance(c.get("capabilities"), dict) else {}
        models_out = [
            {"id": str(m.get("id") or ""), "label": str(m.get("label") or m.get("id") or "")}
            for m in (c.get("models") or [])
            if isinstance(m, dict) and str(m.get("id") or "").strip()
        ][:60]
        agent_models.append({
            "id": aid,
            "label": str(c.get("label") or aid),
            "kind": "cli",
            "enabled": bool(c.get("enabled")),
            "model": str(c.get("model") or ""),
            "local_default_model": str(c.get("local_default_model") or ""),
            "effort": str(c.get("effort") or ""),
            "local_default_effort": str(c.get("local_default_effort") or ""),
            "speed": str(c.get("speed") or ""),
            "local_default_speed": str(c.get("local_default_speed") or ""),
            "context_window": str(c.get("context_window") or ""),
            "supports_model_select": bool(c.get("supports_model_select")),
            "capabilities": {
                "model": bool(caps.get("model")),
                "efforts": list(caps.get("efforts") or []),
                "speeds": list(caps.get("speeds") or []),
                "context_windows": list(caps.get("context_windows") or []),
            },
            "models": models_out,
        })
    for c in (prov_state.get("custom_agents") or []):
        if not isinstance(c, dict):
            continue
        aid = str(c.get("id") or "").strip()
        if not aid or aid in seen_agent_models or not (c.get("enabled") or c.get("installed")):
            continue
        seen_agent_models.add(aid)
        caps = c.get("capabilities") if isinstance(c.get("capabilities"), dict) else {}
        models_out = [
            {"id": str(m.get("id") or ""), "label": str(m.get("label") or m.get("id") or "")}
            for m in (c.get("models") or [])
            if isinstance(m, dict) and str(m.get("id") or "").strip()
        ][:60]
        agent_models.append({
            "id": aid,
            "label": str(c.get("name") or c.get("label") or aid),
            "kind": "custom_cli",
            "enabled": bool(c.get("enabled")),
            "model": str(c.get("model") or ""),
            "local_default_model": str(c.get("local_default_model") or ""),
            "effort": str(c.get("effort") or ""),
            "local_default_effort": str(c.get("local_default_effort") or ""),
            "speed": str(c.get("speed") or ""),
            "local_default_speed": str(c.get("local_default_speed") or ""),
            "context_window": str(c.get("context_window") or ""),
            "supports_model_select": bool(c.get("supports_model_select")),
            "capabilities": {
                "model": bool(caps.get("model")),
                "efforts": list(caps.get("efforts") or []),
                "speeds": list(caps.get("speeds") or []),
                "context_windows": list(caps.get("context_windows") or []),
            },
            "models": models_out,
        })
    prov_items_by_id = {
        str(p.get("id") or ""): p
        for p in (prov_state.get("items") or [])
        if isinstance(p, dict) and p.get("id")
    }
    for ma in (prov_state.get("model_agents") or []):
        if not isinstance(ma, dict):
            continue
        aid = str(ma.get("agent_id") or "").strip()
        if not aid or aid in seen_agent_models:
            continue
        seen_agent_models.add(aid)
        pid = str(ma.get("provider_id") or "")
        p_item = prov_items_by_id.get(pid) or {}
        p_caps = p_item.get("capabilities") if isinstance(p_item.get("capabilities"), dict) else {}
        ma_model = str(ma.get("model") or p_item.get("model") or "")
        is_pinned = bool(ma.get("is_pinned"))
        if not is_pinned:
            raw_models = p_item.get("models") if isinstance(p_item.get("models"), list) else []
            models_out = []
            seen_m: set[str] = set()
            for raw_m in ([ma_model] if ma_model else []) + list(raw_models):
                ms = str(raw_m or "").strip()
                if ms and ms not in seen_m:
                    seen_m.add(ms)
                    models_out.append({"id": ms, "label": ms})
            models_out = models_out[:60]
        else:
            models_out = [{"id": ma_model, "label": ma_model}] if ma_model else []
        can_select = bool(not is_pinned and len(models_out) > 1)
        agent_models.append({
            "id": aid,
            "label": str(ma.get("label") or aid),
            "kind": "model",
            "enabled": True,
            "model": ma_model,
            "local_default_model": ma_model,
            "effort": str(p_item.get("effort") or ""),
            "local_default_effort": "",
            "speed": str(p_item.get("speed") or ""),
            "local_default_speed": "",
            "context_window": str(p_item.get("context_window") or ""),
            "supports_model_select": can_select,
            "capabilities": {
                "model": can_select,
                "efforts": list(p_caps.get("efforts") or []),
                "speeds": list(p_caps.get("speeds") or []),
                "context_windows": list(p_caps.get("context_windows") or []),
            },
            "models": models_out,
        })
    return {
        "_scope": "mobile",
        "lines": line_rows,
        "line_last_exec": compact_last_exec,
        "candidates": compact_cands,
        "tasks": compact_tasks,
        "pending_workflow_gates": my_workflows.list_pending_workflow_gates(db),
        "my_workflows": compact_wfs,
        "agent_threads": agent_core.list_threads(db),
        "agent_proposals": mcp_server.list_proposals(db),
        "goals": goals_plans.list_enriched_goals(db),
        "schedules": schedules.listing(db),
        "knowledge_sources": knowledge.listing(db),
        "tips": rows(
            db,
            "SELECT id, line, advice AS body, advice, state, CASE WHEN state IN ('active', 'trial') THEN 1 ELSE 0 END AS enabled, created FROM tips ORDER BY created DESC LIMIT 120",
        ),
        "agents": avail_agents,
        "providers": {
            "default_engine": str(default_eng.get("agent") or "auto"),
            "default_engine_label": str(default_eng.get("label") or ""),
            "enabled_cli_agents": list(prov_state.get("enabled_cli_agents") or []),
            "enabled_custom_agents": list(prov_state.get("enabled_custom_agents") or []),
            "enabled_model_agents": list(prov_state.get("enabled_model_agents") or []),
            "agent_order": list(prov_state.get("agent_order") or []),
            "routing_role_active": bool(routing_cfg.get("mode") == "role" and routing_cfg.get("effective")),
            "preferred_exec_agent": preferred_exec_agent,
            "agent_models": agent_models,
        },
        "ui_prefs": ui_prefs,
        "terminal": _terminal_info(agents=avail_agents, cu_enabled=False),
    }


UI_PREFS_KEY = "ui:prefs"
SUPPORTED_LOCALES = ("zh-CN", "en", "auto")


def get_ui_prefs(db) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (UI_PREFS_KEY,)).fetchone()
    locale = "zh-CN"
    preferred_exec_agent = ""
    if row and row["value"]:
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict):
                cand = str(parsed.get("locale") or "").strip()
                if cand in SUPPORTED_LOCALES:
                    locale = cand
                raw_agent = str(parsed.get("preferred_exec_agent") or "").strip()
                if raw_agent:
                    norm_agent = providers.normalize_agent_spec(raw_agent)
                    if norm_agent and norm_agent not in ("local", "chat") and is_valid_agent_spec(norm_agent):
                        preferred_exec_agent = norm_agent
        except (ValueError, TypeError):
            pass
    if not preferred_exec_agent:
        last_global = get_last_exec_global(db)
        if last_global and last_global.get("agent"):
            preferred_exec_agent = str(last_global["agent"])
    return {
        "locale": locale,
        "supported_locales": ["zh-CN", "en"],
        "preferred_exec_agent": preferred_exec_agent,
    }


def set_ui_prefs(db, data: dict) -> dict:
    if not isinstance(data, dict):
        raise Problem("参数格式无效", 400)
    cur = get_ui_prefs(db)
    locale = cur["locale"]
    preferred_exec_agent = cur.get("preferred_exec_agent") or ""
    if "locale" in data:
        cand = str(data.get("locale") or "").strip()
        if cand not in SUPPORTED_LOCALES:
            raise Problem("不支持的语言设置", 400)
        locale = cand
    if "preferred_exec_agent" in data:
        raw_agent = str(data.get("preferred_exec_agent") or "").strip()
        if not raw_agent:
            preferred_exec_agent = ""
        else:
            norm_agent = providers.normalize_agent_spec(raw_agent)
            if norm_agent in ("local", "chat"):
                pass
            elif not is_valid_agent_spec(norm_agent):
                raise Problem("无效的默认执行引擎", 400)
            else:
                preferred_exec_agent = norm_agent
                save_line_last_exec(db, str(data.get("line") or ""), norm_agent)
    payload = {"locale": locale}
    if preferred_exec_agent:
        payload["preferred_exec_agent"] = preferred_exec_agent
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (UI_PREFS_KEY, json.dumps(payload, ensure_ascii=False)),
    )
    return get_ui_prefs(db)


NOTCH_CONFIG_KEY = "desktop:notch_pet"
NOTCH_SEEN_KEY = "desktop:notch_seen"
_NOTCH_SHORT_LABELS = {
    "codex": "Codex",
    "claude": "Claude",
    "antigravity": "Antigravity",
    "gemini": "Gemini",
    "gemini_cli": "Gemini",
}
_NOTCH_FILE_CMD_RE = re.compile(r"(?:^|[\s;|&(/])(?:which|rg|grep|find|ls|cat|head|tail|wc|sed)\s")


def _clip_notch_text(raw: str, limit: int) -> str:
    txt = " ".join(str(raw or "").split()).strip()
    if len(txt) <= limit:
        return txt
    return txt[: max(1, limit - 1)].rstrip() + "…"


def _humanize_notch_activity(raw: str, stage_label: str = "", status: str = "") -> str:
    if status == "done":
        return "已完成 · 点击查看交付"
    txt = " ".join(str(raw or "").split()).strip()
    if not txt:
        if status == "blocked":
            return "等待你的确认或补充信息"
        if status == "pending":
            return "等待你审批确认"
        return f"正在推进 · {stage_label}" if stage_label else "正在思考与执行任务…"

    for prefix in ("正在执行命令：", "正在执行命令:", "执行命令：", "执行命令:"):
        if txt.startswith(prefix):
            txt = txt[len(prefix):].strip()

    low = txt.lower()
    if status not in ("blocked", "pending"):
        if any(k in low for k in ("apliot-browser", "playwright", "chrome", "chromium", "selenium", "web_search", "duckduckgo")):
            return "正在打开专属浏览器查看网页…"
        if any(k in low for k in ("unittest", "pytest", "node --test", "ui_smoke", "vitest", "jest", "npm test")):
            return "正在运行测试核对结果…"
        if any(k in low for k in ("swiftc", "build.sh", "vite build", "npm run build", "cargo build")):
            return "正在编译打包并验证…"
        if any(k in low for k in ("git status", "git diff", "git log", "git show")):
            return "正在检查代码变更记录…"
        if _NOTCH_FILE_CMD_RE.search(low):
            return "正在翻看项目文件与线索…"
        if any(k in low for k in ("curl ", "http://", "https://")):
            return "正在请求并核对接口数据…"

    looks_like_shell = (
        low.startswith(("/bin/zsh", "/bin/bash", "sh -c", "zsh -c", "bash -c", "$ ", "python3 ", "python ", "node ", "npx "))
        or (" -lc " in low)
        or ("/users/" in low)
        or ("--" in txt and any(ch in txt for ch in ("'", "\"", "|", "&&", ";")))
    )
    # Strip leaked DSML / XML tool-call tags and inline code backticks so Notch stays clean.
    txt = re.sub(r"</?(?:\s*[|｜]+\s*DSML\s*[|｜]+[^>]*|(?:antml:)?(?:function_calls|tool_call|invoke|parameter|thinking|thought)\b[^>]*)>", "", txt, flags=re.IGNORECASE).strip()
    txt = txt.replace("`", "").strip()
    if not txt or re.fullmatch(r"[\W_]+", txt):
        if status == "blocked":
            return "等待你的确认或补充信息"
        if status == "pending":
            return "等待你审批确认"
        return f"正在推进 · {stage_label}" if stage_label else "正在处理任务…"
    if looks_like_shell:
        if status == "blocked":
            has_err_hint = any(k in low for k in ("失败", "错误", "超时", "拒绝", "权限", "登录", "error", "failed", "timeout", "denied", "credentials"))
            return txt if has_err_hint else "执行已停靠 · 点击查看详情"
        if status == "pending":
            return "等待你审批确认"
        return f"正在推进 · {stage_label}" if stage_label else "正在处理终端与文件步骤…"
    return txt


def get_notch_config(db) -> dict:
    row = db.execute("SELECT value FROM meta WHERE key=?", (NOTCH_CONFIG_KEY,)).fetchone()
    if row and row["value"]:
        try:
            parsed = json.loads(row["value"])
            if isinstance(parsed, dict):
                return {
                    "enabled": bool(parsed.get("enabled", True)),
                    "auto_expand": bool(parsed.get("auto_expand", True)),
                }
        except (ValueError, TypeError):
            pass
    return {"enabled": True, "auto_expand": True}


def set_notch_config(db, enabled: bool | None = None, *, auto_expand: bool | None = None) -> dict:
    cur = get_notch_config(db)
    payload = {
        "enabled": cur["enabled"] if enabled is None else bool(enabled),
        "auto_expand": cur["auto_expand"] if auto_expand is None else bool(auto_expand),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (NOTCH_CONFIG_KEY, json.dumps(payload, ensure_ascii=False)),
    )
    return payload


def _notch_attention_sig(kind: str, row_obj: dict) -> str:
    if kind == "candidate":
        return f"{str(row_obj.get('status') or 'pending').strip()}:{int(row_obj.get('version') or 1)}:{int(row_obj.get('created') or 0)}"
    if kind == "workflow_gate":
        node_key = str(row_obj.get("node_id") or row_obj.get("node_title") or "").strip()
        return f"pending:{node_key}:{int(row_obj.get('started_at') or 0)}"
    return (
        f"{str(row_obj.get('status') or '').strip()}:"
        f"{int(row_obj.get('revision') or 0)}:"
        f"{int(row_obj.get('updated') or 0)}:"
        f"{str(row_obj.get('reason') or '').strip()[:80]}"
    )


def get_notch_seen_map(db) -> dict[str, dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", (NOTCH_SEEN_KEY,)).fetchone()
    if not row or not row["value"]:
        return {}
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, dict):
            return {
                str(k): v
                for k, v in parsed.items()
                if isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("sig"), str)
            }
    except (ValueError, TypeError):
        pass
    return {}


def _is_notch_attention_seen(seen_map: dict[str, dict], kind: str, item_id: str, row_obj: dict) -> bool:
    rec = seen_map.get(f"{kind}:{item_id}")
    if not isinstance(rec, dict):
        return False
    return rec.get("sig") == _notch_attention_sig(kind, row_obj)


def mark_notch_seen(db, raw_items) -> list[str]:
    items: list[dict] = []
    if isinstance(raw_items, list):
        items = [x for x in raw_items if isinstance(x, dict)]
    elif isinstance(raw_items, dict):
        if isinstance(raw_items.get("items"), list):
            items = [x for x in raw_items["items"] if isinstance(x, dict)]
        elif raw_items.get("id") or raw_items.get("taskId"):
            items = [raw_items]
    if not items:
        return []

    cur_ts = now()
    seen_map = get_notch_seen_map(db)
    pending_gates_cache: list[dict] | None = None
    marked: list[str] = []

    for it in items[:50]:
        kind = str(it.get("kind") or "task").strip().lower()
        if kind in ("done", "tasks"):
            kind = "task"
        elif kind == "candidates":
            kind = "candidate"
        raw_id = str(it.get("id") or it.get("taskId") or "").strip()
        if not raw_id or len(raw_id) > 180:
            continue

        if kind == "task":
            t_row = db.execute(
                "SELECT id, status, revision, updated, reason FROM tasks WHERE id=?",
                (raw_id,),
            ).fetchone()
            if not t_row:
                continue
            t_dict = dict(t_row)
            st = str(t_dict.get("status") or "")
            rsn = str(t_dict.get("reason") or "").strip()
            if st == "done":
                try:
                    ack_tasks(db, [raw_id], True)
                    marked.append(f"task:{raw_id}")
                except Problem:
                    pass
            elif st == "blocked" or (st == "waiting" and rsn in ("plan_confirm", "agent_question")):
                key = f"task:{raw_id}"
                seen_map[key] = {"sig": _notch_attention_sig("task", t_dict), "at": cur_ts}
                marked.append(key)
        elif kind == "candidate":
            c_row = db.execute(
                "SELECT id, status, version, created FROM candidates WHERE id=?",
                (raw_id,),
            ).fetchone()
            if not c_row:
                continue
            c_dict = dict(c_row)
            if str(c_dict.get("status") or "") == "pending":
                key = f"candidate:{raw_id}"
                seen_map[key] = {"sig": _notch_attention_sig("candidate", c_dict), "at": cur_ts}
                marked.append(key)
        elif kind == "workflow_gate":
            if pending_gates_cache is None:
                pending_gates_cache = my_workflows.list_pending_workflow_gates(db, limit=50)
            for g in pending_gates_cache:
                wf_id = str(g.get("workflow_id") or "")
                gid = f"{wf_id}:{g.get('run_id') or ''}"
                if raw_id == gid or (raw_id == wf_id and wf_id):
                    key = f"workflow_gate:{gid}"
                    seen_map[key] = {"sig": _notch_attention_sig("workflow_gate", g), "at": cur_ts}
                    marked.append(key)

    cutoff = cur_ts - 30 * 86400
    pruned_items = sorted(
        ((k, v) for k, v in seen_map.items() if int(v.get("at") or 0) >= cutoff),
        key=lambda kv: int(kv[1].get("at") or 0),
        reverse=True,
    )[:240]
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (NOTCH_SEEN_KEY, json.dumps(dict(pruned_items), ensure_ascii=False)),
    )
    return marked


def _clean_notch_agent_label(raw_label: str, fallback: str = "") -> str:
    lbl = str(raw_label or "").strip()
    for suffix in (" Agent CLI", " CLI", " (agy)", " Agent"):
        if lbl.endswith(suffix) and len(lbl) > len(suffix):
            lbl = lbl[: -len(suffix)].strip()
    return lbl or fallback


def _resolve_notch_avatar(
    agent_id: str,
    line_id: str,
    layouts_map: dict,
    default_agent: str = "codex",
    agent_labels: dict[str, str] | None = None,
) -> dict:
    raw = str(agent_id or "").strip().lower()
    is_explicit_external = False
    if raw == "ceo":
        sprite = "ceo"
    elif raw in ("codex", "claude", "antigravity", "deepseek", "grokbot", "local"):
        sprite = raw
    elif raw.startswith("grok"):
        sprite = "grokbot"
        is_explicit_external = True
    elif raw in ("gemini", "gemini_cli") or raw.startswith("model:"):
        sprite = "deepseek"
        is_explicit_external = True
    elif not raw or raw == "auto":
        sprite = default_agent
    else:
        sprite = default_agent
        is_explicit_external = True

    line_layout = layouts_map.get(line_id)
    if isinstance(line_layout, dict) and (line_id == "all" or int(line_layout.get("version") or 0) > 0):
        layout = line_layout
    else:
        layout = layouts_map.get("all") or line_layout or office.DEFAULT_LAYOUT
    if sprite == "ceo":
        prof = (layout.get("ceo") if isinstance(layout, dict) else None) or office.DEFAULT_CEO
    else:
        profiles = (layout.get("profiles") if isinstance(layout, dict) else None) or {}
        prof = profiles.get(sprite) or office.DEFAULT_PROFILES.get(sprite) or office.DEFAULT_PROFILES["codex"]
    explicit_label = (agent_labels or {}).get(raw, "")
    if is_explicit_external and explicit_label:
        resolved_label = explicit_label
    elif is_explicit_external and raw.startswith("cli:"):
        resolved_label = raw.removeprefix("cli:").replace("_", " ").strip().title() or sprite
    else:
        resolved_label = str(prof.get("alias") or explicit_label or _NOTCH_SHORT_LABELS.get(sprite, sprite)).strip() or sprite
    return {
        "agent": sprite,
        "label": resolved_label,
        "style_idx": int(prof.get("style_idx") or 0),
        "shirt": str(prof.get("shirt") or ("#1E293B" if sprite == "ceo" else "#2563EB")),
        "accessory": str(prof.get("accessory") or ("crown" if sprite == "ceo" else "none")),
    }


def build_notch_status(db, store_root) -> dict:
    cur_ts = now()
    cfg = get_notch_config(db)
    seen_map = get_notch_seen_map(db)
    prov = providers.list_providers(db, store_root)
    all_clis = list(prov.get("cli_agents") or [])
    enabled_clis = [c for c in all_clis if c.get("installed") and c.get("enabled")]
    agent_labels: dict[str, str] = dict(_NOTCH_SHORT_LABELS)
    for c in all_clis:
        cid = str(c.get("id") or "").strip().lower()
        if cid:
            agent_labels[cid] = _clean_notch_agent_label(c.get("name") or c.get("label") or cid, cid)
    for m in (prov.get("models") or []):
        mid = str(m.get("id") or "").strip().lower()
        if mid:
            mlbl = str(m.get("label") or mid).strip()
            agent_labels[f"model:{mid}"] = mlbl
            for pm in (m.get("pinned_models") or []):
                agent_labels[f"model:{mid}:{str(pm).strip().lower()}"] = str(pm).strip()[:16] or mlbl

    arch = archive_map(db)
    acks = ack_map(db)
    layouts_map = office.listing(db)
    line_names = {r["id"]: str(r["name"] or r["id"]) for r in rows(db, "SELECT id, name FROM lines")}

    pending_cands = [
        c for c in rows(
            db,
            "SELECT id, title, line, agent, status, version, created FROM candidates WHERE status='pending' ORDER BY created DESC, rowid DESC",
        )
        if ("candidate", c["id"]) not in arch
        and not _is_notch_attention_seen(seen_map, "candidate", str(c["id"]), c)
    ]

    task_rows = rows(
        db,
        """SELECT t.id, t.status, t.revision, t.stage, t.created, t.updated, t.line, t.reason,
                  c.title, substr(c.body, 1, 400) AS body_excerpt, c.flow, c.agent,
                  (SELECT s.agent FROM steps s WHERE s.task=t.id ORDER BY s.stage DESC LIMIT 1) AS step_agent,
                  (SELECT e.body FROM events e WHERE e.task=t.id AND e.kind NOT IN ('turn_user','turn_assistant') ORDER BY e.id DESC LIMIT 1) AS last_event
           FROM tasks t JOIN candidates c ON c.id=t.id
           WHERE t.status IN ('queued','running','blocked','waiting','done')
           ORDER BY t.updated DESC, t.rowid DESC""",
    )
    notch_titles = resolve_task_titles(db, task_rows, limit=48)
    for t in task_rows:
        tinfo = notch_titles.get(t["id"])
        if tinfo:
            t["session_title"] = tinfo["session_title"]
            t["current_title"] = tinfo["current_title"]
        else:
            t["session_title"] = t.get("title") or "未命名任务"
            t["current_title"] = t.get("title") or "未命名任务"

    def _is_waiting_approval(t_row: dict) -> bool:
        return t_row.get("status") == "waiting" and str(t_row.get("reason") or "").strip() in ("plan_confirm", "agent_question")

    def _is_task_attention_seen(t_row: dict) -> bool:
        if t_row.get("status") == "blocked" or _is_waiting_approval(t_row):
            return _is_notch_attention_seen(seen_map, "task", str(t_row["id"]), t_row)
        return False

    active_tasks = [
        t for t in task_rows
        if ("task", t["id"]) not in arch
        and not _is_task_attention_seen(t)
        and (t["status"] != "done" or acks.get(t["id"], 0) == 0 or int(t.get("updated") or 0) >= cur_ts - 20)
    ]
    unacked_done_tasks = [
        t for t in task_rows
        if ("task", t["id"]) not in arch and t["status"] == "done" and acks.get(t["id"], 0) == 0
    ]

    blocked_tasks = [t for t in active_tasks if t["status"] == "blocked"]
    waiting_approval_tasks = [t for t in active_tasks if _is_waiting_approval(t)]
    pending_gates = [
        g for g in my_workflows.list_pending_workflow_gates(db, limit=12)
        if not _is_notch_attention_seen(
            seen_map,
            "workflow_gate",
            f"{g.get('workflow_id') or ''}:{g.get('run_id') or ''}",
            g,
        )
    ]
    running_tasks = [
        t for t in active_tasks
        if t["status"] in ("running", "queued") or (t["status"] == "waiting" and not _is_waiting_approval(t))
    ]
    notch_run_starts = run_started_map(db, active_tasks)
    pending_count = len(pending_cands) + len(waiting_approval_tasks) + len(pending_gates)
    blocked_count = len(blocked_tasks)
    running_count = len(running_tasks)
    review_count = len(unacked_done_tasks)

    def effective_agent(t):
        ag = str(t.get("agent") or "").strip().lower()
        if ag and ag != "auto":
            return ag
        sa = str(t.get("step_agent") or "").strip().lower()
        if sa and sa != "auto":
            return sa
        return enabled_clis[0]["id"] if len(enabled_clis) == 1 else ""

    def status_rank(t_row):
        st = t_row.get("status")
        if st == "blocked":
            return (4, "blocked")
        if _is_waiting_approval(t_row):
            return (4, "pending")
        if st in ("running", "queued", "waiting"):
            return (3, "running")
        if st == "done":
            return (2, "done")
        return (1, "idle")

    agents_out = []
    for cli in enabled_clis:
        cid = str(cli["id"])
        matched = [t for t in active_tasks if effective_agent(t) == cid]
        best = None
        best_rank = 0
        best_state = "idle"
        for t in matched:
            rk, st_name = status_rank(t)
            if rk > best_rank:
                best = t
                best_rank = rk
                best_state = st_name
        active_for_agent = [t for t in matched if t["status"] in ("queued", "running", "blocked") or (t["status"] == "waiting" and not _is_waiting_approval(t))]
        title = ""
        activity = ""
        task_id = ""
        elapsed_sec = 0
        if best:
            task_id = str(best["id"])
            title = _clip_notch_text(best.get("current_title") or best.get("title") or "", 26)
            base_ts = (
                notch_run_starts.get(task_id) or int(best.get("updated") or best.get("created") or cur_ts)
                if best.get("status") in ("running", "publishing")
                else int(best.get("updated") or best.get("created") or cur_ts)
            )
            elapsed_sec = max(0, cur_ts - base_ts)
            if best_state == "blocked":
                raw_act = best.get("reason") or best.get("last_event") or "等待你的确认或补充信息"
                human_act = _humanize_notch_activity(raw_act, status="blocked")
            elif best_state == "pending":
                human_act = "执行方案待批准 · 点击审批" if str(best.get("reason") or "") == "plan_confirm" else "等待你的答复 · 点击回复"
            elif best_state == "running":
                live_brief, _ = live_activity_brief(task_id)
                stage_names = task_phases(db, task_id, best.get("flow") or "")
                st_label = stage_names[best["stage"]] if isinstance(best.get("stage"), int) and 0 <= best["stage"] < len(stage_names) else ""
                raw_act = live_brief or best.get("last_event") or (f"正在推进 · {st_label}" if st_label else "正在执行任务")
                human_act = _humanize_notch_activity(raw_act, stage_label=st_label, status="running")
            else:
                human_act = _humanize_notch_activity("", status="done")
            activity = _clip_notch_text(human_act, 32)
        else:
            activity = "待命 · 准备接单"
        agents_out.append({
            "id": cid,
            "label": agent_labels.get(cid.lower(), _clean_notch_agent_label(cli.get("label") or cid, cid)),
            "status": best_state,
            "task_id": task_id,
            "title": title,
            "activity": activity,
            "elapsed_sec": elapsed_sec,
            "helpers": max(0, len(active_for_agent) - 1),
        })

    def _task_entry(row_obj: dict, *, kind: str, bucket: str, status: str, activity_txt: str, default_ag: str) -> dict:
        lid = str(row_obj.get("line") or "")
        ag_raw = effective_agent(row_obj) if kind == "task" else str(row_obj.get("agent") or "").strip().lower()
        av = _resolve_notch_avatar(ag_raw, lid, layouts_map, default_agent=default_ag, agent_labels=agent_labels)
        stamp = (
            notch_run_starts.get(str(row_obj["id"])) or int(row_obj.get("updated") or row_obj.get("created") or cur_ts)
            if kind == "task" and row_obj.get("status") in ("running", "publishing")
            else int(row_obj.get("updated") or row_obj.get("created") or cur_ts)
        )
        display_title = row_obj.get("current_title") or row_obj.get("title") or "未命名任务"
        sess_title = row_obj.get("session_title") or row_obj.get("title") or display_title
        entry = {
            "id": str(row_obj["id"]),
            "kind": kind,
            "bucket": bucket,
            "status": status,
            "title": _clip_notch_text(display_title, 28),
            "session_title": _clip_notch_text(sess_title, 28),
            "activity": _clip_notch_text(activity_txt, 36),
            "line": lid,
            "line_label": _clip_notch_text(line_names.get(lid, lid or "个人工作"), 12),
            "agent": av["agent"],
            "agent_label": av["label"],
            "style_idx": av["style_idx"],
            "shirt": av["shirt"],
            "accessory": av["accessory"],
            "updated_at": stamp,
            "elapsed_sec": max(0, cur_ts - stamp),
        }
        if bucket == "attention":
            entry["attention_sig"] = _notch_attention_sig(kind, row_obj)
        return entry

    tasks_out: list[dict] = []
    # 1) Attention / Approval items first (plan confirmation, agent questions, blocked tasks, pending candidates, workflow gates)
    for t in waiting_approval_tasks:
        is_plan = str(t.get("reason") or "").strip() == "plan_confirm"
        act = "执行方案待批准 · 点击审批" if is_plan else "等待你的答复 · 点击回复"
        tasks_out.append(_task_entry(t, kind="task", bucket="attention", status="pending", activity_txt=act, default_ag="codex"))
    for t in blocked_tasks:
        raw_act = t.get("reason") or t.get("last_event") or "等待你的确认或补充信息"
        act = _humanize_notch_activity(raw_act, status="blocked")
        tasks_out.append(_task_entry(t, kind="task", bucket="attention", status="blocked", activity_txt=act, default_ag="codex"))
    for c in pending_cands:
        tasks_out.append(_task_entry(c, kind="candidate", bucket="attention", status="pending", activity_txt="待审批 · 点击拍板派工", default_ag="ceo"))
    for g in pending_gates:
        glid = str(g.get("line") or "")
        av = _resolve_notch_avatar("ceo", glid, layouts_map, default_agent="ceo", agent_labels=agent_labels)
        gstamp = int(g.get("started_at") or cur_ts)
        wf_name = str(g.get("workflow_name") or "自定义流程")
        node_title = str(g.get("node_title") or "人工审核")
        tasks_out.append({
            "id": f"{g.get('workflow_id') or ''}:{g.get('run_id') or ''}",
            "kind": "workflow_gate",
            "bucket": "attention",
            "status": "pending",
            "title": _clip_notch_text(f"{wf_name} · {node_title}", 28),
            "session_title": _clip_notch_text(wf_name, 28),
            "activity": _clip_notch_text(str(g.get("gate_prompt") or "等待人工审核放行"), 36),
            "line": glid,
            "line_label": _clip_notch_text(line_names.get(glid, glid or "个人工作"), 12),
            "agent": av["agent"],
            "agent_label": av["label"],
            "style_idx": av["style_idx"],
            "shirt": av["shirt"],
            "accessory": av["accessory"],
            "updated_at": gstamp,
            "elapsed_sec": max(0, cur_ts - gstamp),
            "attention_sig": _notch_attention_sig("workflow_gate", g),
        })

    # 2) Running / Queued tasks
    for t in running_tasks:
        tid = str(t["id"])
        live_brief, _ = live_activity_brief(tid)
        stage_names = task_phases(db, tid, t.get("flow") or "")
        st_label = stage_names[t["stage"]] if isinstance(t.get("stage"), int) and 0 <= t["stage"] < len(stage_names) else ""
        if t["status"] == "queued":
            act = f"排队等待执行 · {st_label}" if st_label else "排队等待执行"
            st_code = "queued"
        else:
            raw_act = live_brief or t.get("last_event") or (f"正在推进 · {st_label}" if st_label else "正在执行任务")
            act = _humanize_notch_activity(raw_act, stage_label=st_label, status="running")
            st_code = "running"
        tasks_out.append(_task_entry(t, kind="task", bucket="running", status=st_code, activity_txt=act, default_ag="codex"))

    # 3) Completed unread delivery notices
    for t in unacked_done_tasks:
        tasks_out.append(_task_entry(t, kind="task", bucket="review", status="review", activity_txt="已交付 · 点击查看", default_ag="codex"))

    ceo_avatar = _resolve_notch_avatar("ceo", "all", layouts_map, default_agent="ceo", agent_labels=agent_labels)

    return {
        "ok": True,
        "enabled": cfg["enabled"],
        "auto_expand": cfg["auto_expand"],
        "requires_agent_setup": len(enabled_clis) == 0,
        "pending_count": pending_count,
        "blocked_count": blocked_count,
        "running_count": running_count,
        "review_count": review_count,
        "attention_count": blocked_count + pending_count,
        "ceo_avatar": ceo_avatar,
        "tasks": tasks_out[:12],
        "agents": agents_out,
    }


def devices(db, session):
    return rows(db,"SELECT id,name,until,token=? AS current FROM sessions WHERE until>? ORDER BY (token=?) DESC, until DESC",(session,now(),session))


def mutate(db,path,data,store_root=None):
    line = data.get("line")
    if path == "/api/im/weekly":
        return weekly.bind(db,data)
    if path.startswith("/api/workflow/"):
        return workflows.mutate(db,path.removeprefix("/api/workflow/"),data)
    if path.startswith("/api/schedule/"):
        return schedules.mutate(db,path.removeprefix("/api/schedule/"),data,store_root=store_root)
    if path == "/api/knowledge/bind":
        sk = str(data.get("scope_kind") or "").strip().lower()
        sid = str(data.get("scope_id") or "").strip()
        src_id = str(data.get("source_id") or "").strip()
        act = str(data.get("action") or "bind").strip().lower()
        if act == "unbind":
            ids = knowledge.unbind_source(db, sk, sid, src_id)
        else:
            one(db, "SELECT id FROM knowledge_sources WHERE id=?", (src_id,))
            ids = knowledge.bind_sources(db, sk, sid, [src_id])
        return {"scope_kind": sk, "scope_id": sid, "source_ids": ids}
    if path.startswith("/api/knowledge/"):
        return knowledge.configure(db,path.removeprefix("/api/knowledge/"),data)
    if path == "/api/office/layout":
        return office.save_layout(db,data)
    if path == "/api/office/skins/publish":
        return office_skins.publish_skin(db,data)
    if path == "/api/office/skins/import":
        return office_skins.import_skin(db,data)
    if path == "/api/office/skins/delete":
        return office_skins.delete_skin(db,data)
    if path == "/api/office/skins/apply":
        return office_skins.apply_skin(db,data)
    if path == "/api/archive":
        return set_archived(db, str(data.get("kind") or ""), str(data.get("id") or ""), bool(data.get("archived", True)))
    if path == "/api/tip/disable":
        db.execute("UPDATE tips SET state='disabled' WHERE id=?",(data["id"],))
        return {}
    if path == "/api/feedback":
        from .learning import feedback
        feedback(db,data)
        return {}
    if path == "/api/learn":
        if not db.execute("UPDATE lines SET learn=? WHERE id=? AND learn=?",(int(bool(data["enabled"])),line,int(data["previous"]))).rowcount:
            raise Problem("学习设置已更新",409)
        return {}
    if path == "/api/line":
        raw_name = str(data.get("name") or "").strip()
        raw_root = str(data.get("root_path") or "").strip()
        if not raw_name and raw_root:
            canonical_root = line_context.validate_root_path(raw_root)
            raw_name = Path(canonical_root).name[:60]
        name = field({"name": raw_name}, "name", 60)
        has_ctx_fields = any(
            k in data for k in ("root_path", "git_mode", "instructions", "auto_docs", "default_flow", "default_agent")
        )
        existing = db.execute("SELECT id FROM lines WHERE name=?", (name,)).fetchone()
        if existing:
            lid = existing[0]
            if has_ctx_fields:
                ctx = line_context.save_line_context(db, {**data, "line": lid, "name": name})
                return {"id": lid, "context": ctx}
            return {"id": lid}
        lid = uid()
        db.execute("INSERT INTO lines(id,name) VALUES(?,?)",(lid,name))
        if has_ctx_fields:
            ctx = line_context.save_line_context(db, {**data, "line": lid, "name": name})
            return {"id": lid, "context": ctx}
        return {"id":lid}
    if path == "/api/line/context":
        ctx = line_context.save_line_context(db, data)
        return {"ok": True, "line": ctx["line"], "context": ctx}
    if path == "/api/share":
        old = int(data["previous"])
        new = int(bool(data.get("enabled")))
        if not db.execute("UPDATE lines SET share=? WHERE id=? AND share=?", (new,line,old)).rowcount:
            raise Problem("设置已更新，请刷新",409)
        if not new:
            db.execute("DELETE FROM meta WHERE key=?",("shared:"+line+":verify",))
        return {}
    if path == "/api/goal/plan":
        from .triage import schedule
        goal=one(db,"SELECT * FROM goals WHERE id=?",(data["id"],))
        existing=db.execute("SELECT id FROM candidates WHERE goal=? AND external='plan'",(goal["id"],)).fetchone()
        if existing:
            return {"id":existing[0]}
        cid=create_candidate(db,{"line":goal["line"],"goal":goal["id"],"title":goal["title"],
                              "body":goal["title"]+"\n成功标准："+goal["metric"]},"目标:"+goal["id"],"plan")
        schedule(db,cid,"goal")
        return {"id":cid}
    if path == "/api/goal":
        gid = uid()
        g_line = field(data,"line",64)
        g_title = field(data,"title",180)
        g_metric = field(data,"metric",1000)
        g_due = data.get("due","")[:20]
        db.execute("INSERT INTO goals VALUES(?,?,?,?,?)",(gid,g_line,g_title,g_metric,g_due))
        goals_plans.ensure_default_goal_spec(db, gid, g_title, g_metric)
        return {"id":gid}
    if path == "/api/goal/launch":
        return goals_plans.launch_goal(db, data)
    if path == "/api/goal/update":
        return goals_plans.update_goal(db, data)
    if path == "/api/goal/action":
        return goals_plans.goal_action(db, data)
    if path == "/api/task/plan/confirm":
        return goals_plans.confirm_task_plan(db, data)
    if path == "/api/session/compact":
        return goals_plans.compact_session(db, str(data.get("kind") or ""), str(data.get("id") or ""))
    if path == "/api/collab/route-preview":
        target_line = str(line or "personal").strip() or "personal"
        raw_flow = str(data.get("flow") or "").strip().lower()
        agent_val = str(data.get("agent") or "auto")
        if raw_flow in ("", "auto"):
            lctx = line_context.get_line_context(db, target_line)
            resolved_flow = infer_flow(
                str(data.get("title") or ""),
                str(data.get("body") or ""),
                agent=agent_val,
                line_ctx=lctx,
                has_attachments=bool(data.get("attachments")),
                exec_mode=str(data.get("exec_mode") or "full"),
                target=str(data.get("target") or ""),
            )
        else:
            resolved_flow = raw_flow
        return collab.analyze_routing(
            db,
            target_line,
            str(data.get("title") or ""),
            str(data.get("body") or ""),
            goal=str(data.get("goal") or ""),
            flow=resolved_flow,
            agent=agent_val,
            target=str(data.get("target") or ""),
            available_agents=available(),
        )
    if path == "/api/collab/synthesize":
        target_line = field(data, "line", 64)
        ids = data.get("task_ids") if isinstance(data.get("task_ids"), list) else []
        return collab.synthesize_tasks(
            db,
            target_line,
            ids,
            title=str(data.get("title") or ""),
            prompt=str(data.get("prompt") or ""),
            agent=str(data.get("agent") or "auto"),
        )
    if path == "/api/collab/link":
        target_line = field(data, "line", 64)
        src_t = field(data, "src_task", 120)
        dst_t = field(data, "dst_task", 120)
        if data.get("delete"):
            return collab.delete_link(db, target_line, src_t, dst_t)
        return collab.create_link(
            db,
            target_line,
            src_t,
            dst_t,
            str(data.get("kind") or "context_ref"),
            reason=str(data.get("reason") or "手动关联协作上下文"),
        )
    if path in ("/api/candidate","/api/candidate/run"):
        key = field(data,"request_id",120)
        exec_mode = str(data.get("exec_mode") or "full").strip().lower()
        if exec_mode not in ("full", "sandbox", "computer_use"):
            raise Problem("无效的执行审批模式")
        collab_strategy = str(data.get("collab_strategy") or "").strip().lower()
        collab_raw = data.get("collab_target")
        collab_targets = ([str(x).strip() for x in collab_raw if str(x).strip()]
                          if isinstance(collab_raw, list)
                          else ([str(collab_raw).strip()] if collab_raw else []))
        old = db.execute("SELECT id FROM candidates WHERE line=? AND source='手动' AND external=?", (line,key)).fetchone()
        if not old and path.endswith("/run") and collab_strategy == "merge_into" and collab_targets:
            merged = collab.merge_into_task(
                db,
                collab_targets[0],
                line,
                str(data.get("body") or data.get("title") or ""),
                attachments=data.get("attachments"),
                exec_mode=exec_mode,
                agent=str(data.get("agent") or ""),
            )
            return merged
        raw_flow = str(data.get("flow") or "").strip().lower()
        agent_val = str(data.get("agent") or "auto")
        if raw_flow in ("", "auto"):
            lctx = line_context.get_line_context(db, line)
            flow_val = infer_flow(
                str(data.get("title") or ""),
                str(data.get("body") or ""),
                agent=agent_val,
                line_ctx=lctx,
                has_attachments=bool(data.get("attachments")),
                exec_mode=exec_mode,
                target=str(data.get("target") or ""),
            )
        else:
            flow_val = raw_flow
        plan_mode_on = bool(data.get("plan_mode")) and path.endswith("/run")
        if plan_mode_on and flow_val in ("quick", "archive"):
            flow_val = "brief"
        if not old and exec_mode == "computer_use":
            validate_computer_use_assignment(agent_val, flow_val)
            rev_val = data.get("reviewer")
            if rev_val is not None and str(rev_val).strip():
                validate_computer_use_assignment(str(rev_val), flow_val)
        cand_data = {**data, "flow": flow_val, "_auto_flow_inferred": raw_flow in ("", "auto")}
        cid=old[0] if old else create_candidate(db,cand_data,external=key)
        if not old:
            if data.get("attachments"):
                uploads.bind_attachments(db, cid, line, data.get("attachments"))
            if exec_mode in ("sandbox", "computer_use"):
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:"+cid, exec_mode))
            if data.get("model_params") is not None:
                save_task_params(db, cid, data.get("model_params"), strict=True)
            save_line_last_exec(
                db,
                line,
                agent_val,
                data.get("model_params") if isinstance(data.get("model_params"), dict) else None,
                flow=flow_val,
            )
        if path.endswith("/run"):
            if old and one(db,"SELECT status FROM candidates WHERE id=?",(cid,))["status"]!="confirmed":
                raise Problem("该请求已存为候选，请从待确认中核对",409)
            confirm(db,[{"id":cid,"version":1,"prediction":data.get("prediction"),"signal":data.get("signal","")}])
            if not old and data.get("priority") is not None:
                try:
                    prio_val = int(data.get("priority"))
                except (TypeError, ValueError):
                    raise Problem("无效优先级")
                if prio_val not in (0, 1, 2):
                    raise Problem("无效优先级")
                if prio_val != 1:
                    db.execute("UPDATE tasks SET priority=? WHERE id=?", (prio_val, cid))
            if not old and plan_mode_on:
                goals_plans.init_task_plan(db, cid, flow_val, autonomy=str(data.get("plan_autonomy") or "auto"))
            if not old and flow_val not in ("archive", "quick"):
                if collab_strategy == "sequence_conflict" and collab_targets:
                    peer_id = collab_targets[0]
                    collab.create_link(db, line, cid, peer_id, "depends_on", score=1.0, reason="串行等待前置任务释放同一文件或目标")
                    peer_row = db.execute("SELECT status FROM tasks WHERE id=? AND line=?", (peer_id, line)).fetchone()
                    if peer_row and peer_row["status"] != "done":
                        db.execute("UPDATE tasks SET status='waiting',reason=?,updated=? WHERE id=?", ("dep:" + peer_id, now(), cid))
                        event(db, cid, "collab_wait", "存在文件或目标冲突，等待前置任务完成后自动开工")
                elif collab_strategy == "parallel_shared" and collab_targets:
                    for peer_id in collab_targets[:3]:
                        collab.create_link(db, line, cid, peer_id, "context_ref", score=0.75, reason="并行共享关联任务工作上下文")
                elif not collab_strategy:
                    preview = collab.analyze_routing(
                        db,
                        line,
                        str(data.get("title") or ""),
                        str(data.get("body") or ""),
                        goal=str(data.get("goal") or ""),
                        flow=flow_val,
                        agent=str(data.get("agent") or "auto"),
                        target=str(data.get("target") or ""),
                        exclude_task=cid,
                        available_agents=available(),
                    )
                    top = preview.get("top_match")
                    if top and top["id"] != cid and preview.get("score", 0) >= 0.30 and preview.get("decision") in ("parallel_shared", "merge_into"):
                        collab.create_link(
                            db,
                            line,
                            cid,
                            top["id"],
                            "context_ref",
                            score=preview["score"],
                            reason="自动关联同线相关上下文",
                            shared_entities=top.get("shared_entities") or [],
                        )
        return {"id":cid}
    if path in ("/api/candidate/edit","/api/candidate/ignore"):
        c = one(db,"SELECT * FROM candidates WHERE id=?",(data["id"],))
        if path.endswith("edit") and db.execute("SELECT 1 FROM weekly_packets WHERE candidate=?",(c["id"],)).fetchone():
            raise Problem("群材料由采集器同步，可确认或忽略本周候选",409)
        if c["version"] != data["version"] or c["status"] != "pending":
            raise Problem("候选已更新，请刷新",409)
        db.execute("UPDATE triage SET state='cancelled',lease='' WHERE candidate=?",(c["id"],))
        if path.endswith("ignore"):
            db.execute("UPDATE candidates SET status='ignored',version=version+1 WHERE id=?", (c["id"],))
        else:
            flow = data.get("flow",c["flow"])
            agent = providers.normalize_agent_spec(data.get("agent", c["agent"]))
            reviewer = providers.normalize_agent_spec(data.get("reviewer", c["reviewer"]))
            target = data.get("target") or None
            if target:
                one(db,"SELECT id FROM targets WHERE id=? AND line=?",(target,c["line"]))
            if flow not in FLOWS or not is_valid_agent_spec(agent) or not is_valid_agent_spec(reviewer):
                raise Problem("流程或执行者无效")
            mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + c["id"],)).fetchone()
            cur_mode = mode_row[0] if mode_row else "full"
            next_mode = str(data.get("exec_mode") or cur_mode).strip().lower()
            if next_mode not in ("full", "sandbox", "computer_use"):
                raise Problem("无效的执行审批模式")
            if next_mode == "computer_use":
                validate_computer_use_assignment(agent, flow)
                validate_computer_use_assignment(reviewer, flow)
            if flow == "archive":
                criteria = "逐字保留原文并校验内容摘要"
            elif flow == "quick":
                raw_cr = data.get("criteria")
                criteria = field(data, "criteria", 3000) if isinstance(raw_cr, str) and raw_cr.strip() else ""
            else:
                criteria = field(data, "criteria", 3000)
            db.execute("""UPDATE candidates SET title=?,body=?,criteria=?,flow=?,agent=?,reviewer=?,target=?,version=version+1
                       WHERE id=?""",(field(data,"title",180),field(data,"body",40000),criteria,flow,agent,reviewer,target,c["id"]))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + c["id"], next_mode))
            if "model_params" in data:
                save_task_params(db, c["id"], data.get("model_params"), strict=True)
        return {}
    if path == "/api/confirm":
        confirm(db,data["items"])
        return {}
    if path == "/api/task/action":
        res = task_action(db,data["id"],data["action"],data)
        return res if isinstance(res, dict) else {}
    if path == "/api/task/followup":
        tid = field(data, "id", 120)
        return continue_task(db, tid, data)
    if path == "/api/task/fork":
        tid = field(data, "id", 120)
        return fork_task(db, tid, int(data.get("round") or 0), title=str(data.get("title") or ""))
    if path == "/api/task/ack":
        ids = data.get("ids") if isinstance(data.get("ids"), list) else ([data.get("id")] if data.get("id") else [])
        return ack_tasks(db, ids, bool(data.get("acked", True)))
    if path == "/api/usage/pricing":
        return {"pricing": usage.save_pricing(db, data.get("overrides") or data)}
    if path == "/api/task/queue/add":
        tid = field(data, "id", 120)
        items = task_queue.enqueue_message(db, tid, str(data.get("text") or ""))
        return {"id": tid, "queued_messages": items}
    if path == "/api/task/queue/edit":
        tid = field(data, "id", 120)
        msg_id = field(data, "msg_id", 120)
        items = task_queue.edit_queued_message(db, tid, msg_id, str(data.get("text") or ""))
        return {"id": tid, "queued_messages": items}
    if path == "/api/task/queue/delete":
        tid = field(data, "id", 120)
        msg_id = field(data, "msg_id", 120)
        items = task_queue.delete_queued_message(db, tid, msg_id)
        return {"id": tid, "queued_messages": items}
    if path == "/api/task/question/answer":
        tid = field(data, "id", 120)
        opt_idx = data.get("option_index")
        rev = data.get("revision")
        task_row = task_queue.answer_pending_question(
            db,
            tid,
            str(data.get("answer") or ""),
            option_index=int(opt_idx) if opt_idx is not None and str(opt_idx).strip() != "" else None,
            revision=int(rev) if rev is not None and str(rev).strip() != "" else None,
        )
        from . import stream_bus
        stream_bus.reset(tid)
        return {"id": tid, "task": task_row}
    if path == "/api/tab-bridge/grant":
        grant = tab_bridge.create_grant(
            db,
            line_id=str(data.get("line_id") or data.get("line") or "personal"),
            task_id=str(data.get("task_id") or ""),
            tab_id=str(data.get("tab_id") or ""),
            url=str(data.get("url") or ""),
            title=str(data.get("title") or ""),
            ttl_seconds=int(data.get("ttl_seconds") or tab_bridge.DEFAULT_GRANT_TTL),
        )
        return grant
    if path == "/api/tab-bridge/revoke":
        return tab_bridge.revoke_grant(db, field(data, "grant_id", 120))
    if path == "/api/tab-bridge/snapshot":
        return tab_bridge.push_tab_snapshot(
            db,
            field(data, "grant_id", 120),
            field(data, "token", 240),
            data,
        )
    if path == "/api/ssh/nodes/save":
        node = ssh_nodes.save_node(db, data)
        return {"node": node, "ssh_nodes": ssh_nodes.list_nodes(db)}
    if path == "/api/ssh/nodes/delete":
        res = ssh_nodes.delete_node(db, field(data, "id", 120))
        return {**res, "ssh_nodes": ssh_nodes.list_nodes(db)}
    if path == "/api/remote/relay":
        return {"remote_relay": relay_push.save_relay_config(db, data)}
    if path == "/api/source":
        sid,secret = uid(),uid()+uid()
        kind = data.get("kind","webhook")
        if kind not in ("webhook","wechat","email","feishu","dingtalk","okr","lark-poll","imap"):
            raise Problem("未知来源类型")
        scope = field(data,"scope",300)
        if kind == "lark-poll" and not scope.startswith("oc_"):
            raise Problem("飞书轮询需要 oc_ 开头的会话 ID")
        db.execute("INSERT INTO sources(id,line,name,kind,scope,token) VALUES(?,?,?,?,?,?)",
                   (sid,line,field(data,"name",80),kind,scope,digest(secret)))
        return {"id":sid,"token":secret}
    if path == "/api/source/toggle":
        if not db.execute("UPDATE sources SET enabled=? WHERE id=? AND enabled=?",(int(bool(data["enabled"])),
                       data["id"],int(data["previous"]))).rowcount:
            raise Problem("来源状态已更新",409)
        db.execute("UPDATE weekly_bindings SET lease='',due=0 WHERE source=?",(data["id"],))
        return {}
    raise Problem("未知操作",404)


def handler(store, secure=False, *, local_desktop=False):
    _base_secure = bool(secure)
    _base_local_desktop = bool(local_desktop)
    bp_root = browser_pool.pool_root_for_store(store.root)
    try:
        with store.tx() as db:
            providers.sync_runtime_overrides(db, store.root)
            live_line_ids = [r["id"] for r in rows(db, "SELECT id FROM lines")]
        browser_pool.prune_orphan_line_slots(live_line_ids, root=bp_root)
    except Exception:
        pass

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "Veeco"
        timeout = 30

        def setup(self):
            super().setup()
            try:
                self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass

        def _req_flags(self) -> tuple[bool, bool]:
            is_gw = str(self.headers.get("X-Veeco-Remote-Gateway") or "").strip() == "1"
            return (bool(_base_secure or is_gw), bool(_base_local_desktop and not is_gw))

        def log_message(self,*args):
            pass

        def reply(self,status,payload,mime="application/json",headers=None):
            hdrs = dict(headers or {})
            if status == 304:
                self.send_response(304)
                if "Cache-Control" not in hdrs:
                    self.send_header("Cache-Control","no-store")
                for k,v in hdrs.items():
                    self.send_header(k,v)
                self.end_headers()
                return
            raw = payload if isinstance(payload,bytes) else pack(payload).encode()
            can_gzip = (
                len(raw) >= 2048
                and "Content-Encoding" not in hdrs
                and "gzip" in str(self.headers.get("Accept-Encoding") or "").lower()
                and (mime == "application/json" or mime.startswith("text/") or "javascript" in mime or "svg" in mime)
            )
            if can_gzip:
                raw = gzip.compress(raw, compresslevel=5)
                hdrs["Content-Encoding"] = "gzip"
                prev_vary = hdrs.get("Vary", "")
                hdrs["Vary"] = (prev_vary + ", Accept-Encoding") if prev_vary else "Accept-Encoding"
            self.send_response(status)
            self.send_header("Content-Type",mime+("; charset=utf-8" if mime.startswith("text/") or mime=="application/json" else ""))
            self.send_header("Content-Length",str(len(raw)))
            try:
                req_clen = int(self.headers.get("Content-Length") or 0)
            except (TypeError, ValueError):
                req_clen = 0
            if req_clen > 0 and not getattr(self, "_body_consumed", False):
                hdrs["Connection"] = "close"
                self.close_connection = True
            if "Cache-Control" not in hdrs:
                self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            if "Content-Security-Policy" not in hdrs:
                self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            for k,v in hdrs.items():
                self.send_header(k,v)
            self.end_headers()
            self.wfile.write(raw)

        def _maybe_renew_session(self, db, token_hash: str, until_ts: int) -> None:
            cur = now()
            if (until_ts - cur) >= 25 * 86400:
                return
            next_until = cur + 30 * 86400
            if getattr(db, "in_transaction", False):
                try:
                    db.execute(
                        "UPDATE sessions SET until=? WHERE token=? AND until<?",
                        (next_until, token_hash, cur + 25 * 86400),
                    )
                except Exception:
                    pass
                return
            def _bg_renew():
                try:
                    with store.tx() as wdb:
                        wdb.execute(
                            "UPDATE sessions SET until=? WHERE token=? AND until<?",
                            (next_until, token_hash, cur + 25 * 86400),
                        )
                except Exception:
                    pass
            threading.Thread(target=_bg_renew, daemon=True).start()

        def session(self, db):
            _, eff_local_desktop = self._req_flags()
            for raw_token in cookie_values(self.headers, "apliot"):
                token_hash = digest(raw_token)
                row = db.execute(
                    "SELECT name, until FROM sessions WHERE token=? AND until>?",
                    (token_hash, now()),
                ).fetchone()
                if row and (row["name"] != "本机桌面" or eff_local_desktop):
                    if row["name"] != "本机桌面":
                        self._maybe_renew_session(db, token_hash, int(row["until"] or 0))
                    return token_hash
            raise Problem("请用配对码登录", 401)

        def start_session(self, db, name):
            eff_secure, _ = self._req_flags()
            session = uid()+uid()
            db.execute("DELETE FROM sessions WHERE until<=?", (now(),))
            if name == "本机桌面":
                # Keep at most one local desktop session so concurrent/restarted webviews never pile up.
                db.execute("DELETE FROM sessions WHERE name='本机桌面'")
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)",(digest(session),now()+30*86400,uid(),name))
            return "apliot="+session+"; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000"+("; Secure" if eff_secure else "")

        def request_data(self, limit=300000):
            n = int(self.headers.get("Content-Length",0))
            if not 0 < n <= limit or self.headers.get_content_type() != "application/json":
                raise Problem("需要 JSON 请求",415)
            data = json.loads(self.rfile.read(n))
            self._body_consumed = True
            if not isinstance(data,dict):
                raise Problem("需要 JSON 对象")
            return data

        def _reply_static(self, file: Path, mime: str, *, inject_local_desktop: bool = False) -> None:
            etag, raw, gz = _load_static_cached(file, inject_local_desktop=inject_local_desktop)
            inm = str(self.headers.get("If-None-Match") or "").strip()
            static_hdrs = {"ETag": etag, "Cache-Control": "no-cache"}
            if inm and (inm == etag or etag in [p.strip() for p in inm.split(",")]):
                self.reply(304, b"", headers=static_hdrs)
                return
            accept_enc = str(self.headers.get("Accept-Encoding") or "").lower()
            compressible = mime.startswith("text/") or "javascript" in mime or "json" in mime or "svg" in mime
            if gz is not None and compressible and "gzip" in accept_enc:
                static_hdrs["Content-Encoding"] = "gzip"
                static_hdrs["Vary"] = "Accept-Encoding"
                self.reply(200, gz, mime, static_hdrs)
                return
            self.reply(200, raw, mime, static_hdrs)

        def _serve_upload_range(self, file_path: Path, mime: str, meta: dict, *, head_only: bool = False, is_poster: bool = False) -> None:
            total = int(file_path.stat().st_size)
            out_headers: dict[str, str] = {
                "Accept-Ranges": "bytes",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            }
            if not is_poster and not uploads.is_inline_safe_upload(meta):
                fname_safe = quote(str(meta.get("filename") or "file"))
                out_headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{fname_safe}"
                out_headers["Content-Security-Policy"] = "sandbox"
                out_headers["Cache-Control"] = "no-store"
            else:
                out_headers["Content-Security-Policy"] = (
                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                    "connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
                )
                if mime.startswith("image/") or mime.startswith("video/"):
                    out_headers["Cache-Control"] = "private, max-age=600" if is_poster else "private, max-age=300"
                else:
                    out_headers["Cache-Control"] = "no-store"

            status = 200
            start = 0
            end = max(0, total - 1)
            range_hdr = str(self.headers.get("Range") or "").strip()
            if range_hdr and range_hdr.lower().startswith("bytes="):
                spec = range_hdr[6:].split(",", 1)[0].strip()
                if "-" in spec:
                    s_part, e_part = (p.strip() for p in spec.split("-", 1))
                    bad_range = False
                    try:
                        if s_part == "" and e_part:
                            suffix = int(e_part)
                            if suffix <= 0 or total == 0:
                                bad_range = True
                            else:
                                start = max(0, total - suffix)
                                end = total - 1
                        elif s_part:
                            start = int(s_part)
                            end = int(e_part) if e_part else (total - 1)
                        else:
                            bad_range = True
                    except ValueError:
                        bad_range = True
                    if bad_range or total == 0 or start < 0 or start >= total or end < start:
                        if getattr(self, "wfile", None) is None:
                            self.reply(416, b"", mime, headers={**out_headers, "Content-Range": f"bytes */{total}"})
                            return
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{total}")
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Content-Length", "0")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        return
                    end = min(end, total - 1)
                    status = 206
                    out_headers["Content-Range"] = f"bytes {start}-{end}/{total}"

            length = max(0, end - start + 1) if total > 0 else 0
            if getattr(self, "wfile", None) is None or (not head_only and status == 200 and total <= 2 * 1024 * 1024):
                if head_only or length <= 0:
                    chunk_bytes = b""
                else:
                    with file_path.open("rb") as fp:
                        if start > 0:
                            fp.seek(start)
                        chunk_bytes = fp.read(length)
                self.reply(status, chunk_bytes, mime, headers=out_headers)
                return
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(length))
            for k, v in out_headers.items():
                self.send_header(k, v)
            self.end_headers()
            if head_only or length <= 0:
                return
            try:
                with file_path.open("rb") as fp:
                    if start > 0:
                        fp.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = fp.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, OSError):
                self.close_connection = True

        def dispatch(self, post):
            self._body_consumed = False
            eff_secure, eff_local_desktop = self._req_flags()
            secure = eff_secure
            local_desktop = eff_local_desktop
            parsed_url = urlsplit(self.path)
            path = parsed_url.path
            if not post and path.startswith("/icons/vendors/") and path.endswith(".svg"):
                slug = path[len("/icons/vendors/"):-4]
                if not slug or not all(c in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in slug):
                    self.reply(404, {"error": "未找到图标"})
                    return
                svg_file = STATIC / "icons" / "vendors" / f"{slug}.svg"
                if not svg_file.is_file():
                    self.reply(404, {"error": "未找到图标"})
                    return
                self._reply_static(svg_file, "image/svg+xml; charset=utf-8")
                return
            if not post and path in ("/","/i18n.js","/app.js","/views.js","/a2ui.js","/slash_plan.js","/skills.js","/agent.js","/sprites.js","/office_skins.js","/office.js","/browser_live.js","/native_bridge.js","/mobile_codex.js","/onboarding.js","/schema_form.js","/my_workflows.js","/workflow_hub.js","/debug_panel.js","/app_update.js","/app_update.css","/app.css","/manifest.json","/favicon.png","/icon-180.png","/icon-192.png","/icon-512.png"):
                file = STATIC / (path[1:] or "index.html")
                inject_desktop = bool(path == "/" and eff_local_desktop and not eff_secure and sys.platform == "darwin")
                mime = "application/manifest+json" if path == "/manifest.json" else (mimetypes.guess_type(file)[0] or "application/octet-stream")
                self._reply_static(file, mime, inject_local_desktop=inject_desktop)
                return
            if not post and path=="/health":
                self.reply(200,{"ok":True,"version":app_update.current_version(),"remote_gateway":True,"python":platform.python_version(),"subsystems":get_subsystem_health(),"agent_core":agy_core.core_status()})
                return
            if post and path == "/api/internal/mcp-hub":
                peer_host = str((self.client_address or ("", 0))[0] or "")
                _, expected_tok = mcp_hub.get_runtime_hub_endpoint()
                got_tok = str(self.headers.get("X-Veeco-Hub-Token") or "")
                if not eff_local_desktop or peer_host not in ("127.0.0.1", "::1", "localhost") or not expected_tok or not hmac.compare_digest(got_tok, expected_tok):
                    self.reply(403, {"error": "禁止访问内部 MCP Hub 接口"})
                    return
                body_obj = self.request_data()
                action = str(body_obj.get("action") or "").strip()
                if action == "list_tools":
                    tools = mcp_hub.list_hub_tools(
                        store,
                        line=str(body_obj.get("line") or ""),
                        exec_mode=str(body_obj.get("exec_mode") or "full"),
                        runner=str(body_obj.get("runner") or ""),
                        prompt_text=str(body_obj.get("prompt_text") or ""),
                    )
                    self.reply(200, {"tools": tools})
                    return
                if action == "call_tool":
                    out = mcp_hub.call_hub_tool(
                        store,
                        line=str(body_obj.get("line") or ""),
                        exec_mode=str(body_obj.get("exec_mode") or "full"),
                        runner=str(body_obj.get("runner") or ""),
                        task_id=str(body_obj.get("task_id") or ""),
                        full_tool_name=str(body_obj.get("tool_name") or ""),
                        arguments=body_obj.get("arguments") if isinstance(body_obj.get("arguments"), dict) else {},
                        confirmed=bool(body_obj.get("confirmed")),
                    )
                    self.reply(200, {"result": out})
                    return
                raise Problem("不支持的 MCP Hub 内部动作")
            if not post and path == "/api/browser/ext/ws":
                if not eff_local_desktop or eff_secure:
                    self.reply(403, {"error": "扩展桥接仅支持本机桌面回环访问"})
                    return
                if not ws_proto.is_ws_upgrade(self.headers):
                    self.reply(426, {"error": "需要 WebSocket Upgrade 协议"}, headers={"Upgrade": "websocket"})
                    return
                qs = parse_qs(parsed_url.query)
                tok = str((qs.get("token") or [""])[0] or "")
                rec = ext_bridge.verify_pair_token(tok)
                if not rec:
                    self.reply(401, {"error": "无效的扩展配对凭证"})
                    return
                cid = str((qs.get("client") or [rec.get("client_id") or ""])[0] or "")
                browser_name = str((qs.get("browser") or [rec.get("browser") or "Chrome"])[0] or "Chrome")
                ws = ws_proto.WebSocketConn.accept(self)
                reg_cid = ext_bridge.register_client(cid, ws, browser=browser_name)
                try:
                    while not ws.closed:
                        frm = ws.recv_frame()
                        if frm is None:
                            break
                        op, payload_bytes = frm
                        if op != ws_proto.OP_TEXT or not payload_bytes:
                            continue
                        resp_obj = ext_bridge.handle_client_message(reg_cid, payload_bytes.decode("utf-8", "replace"))
                        if resp_obj is not None:
                            try:
                                ws.send_text(pack(resp_obj))
                            except OSError:
                                break
                except Exception:
                    pass
                finally:
                    ext_bridge.unregister_client(reg_cid, ws)
                    ws.send_close()
                return
            if not post and path.startswith("/api/browser/ws/"):
                with store.tx() as db:
                    self.session(db)
                if not ws_proto.is_ws_upgrade(self.headers):
                    self.reply(426, {"error": "需要 WebSocket Upgrade 协议"}, headers={"Upgrade": "websocket"})
                    return
                slot = path.removeprefix("/api/browser/ws/")
                qs = parse_qs(parsed_url.query)
                try:
                    qs_w = int((qs.get("w") or [0])[0] or 0)
                    qs_h = int((qs.get("h") or [0])[0] or 0)
                    qs_dpr = float((qs.get("dpr") or [1.0])[0] or 1.0)
                except (TypeError, ValueError):
                    qs_w, qs_h, qs_dpr = 0, 0, 1.0
                qs_q = str((qs.get("q") or ["smooth"])[0] or "smooth").strip().lower()
                ws = ws_proto.WebSocketConn.accept(self)
                stop_ev = threading.Event()

                def _pack_frame(seq_num: int, frame_bytes: bytes, fw: int, fh: int) -> bytes:
                    return struct.pack(
                        "!IHH",
                        int(seq_num) & 0xFFFFFFFF,
                        max(1, min(65535, int(fw or browser_pool.VIEWPORT_W))),
                        max(1, min(65535, int(fh or browser_pool.VIEWPORT_H))),
                    ) + frame_bytes

                try:
                    with browser_pool.live_viewer(slot) as relay:
                        if qs_q in ("smooth", "hd"):
                            try:
                                relay.set_quality_mode(qs_q)
                            except Exception:
                                pass
                        if qs_w >= 360 and qs_h >= 320:
                            try:
                                relay.ensure_viewport(qs_w, qs_h, qs_dpr)
                            except Exception:
                                pass
                        try:
                            init_jpg, init_w, init_h = relay.capture_frame()
                        except Exception:
                            init_jpg, init_w, init_h = b"", browser_pool.VIEWPORT_W, browser_pool.VIEWPORT_H
                        init_seq = relay.current_seq()
                        if init_jpg:
                            ws.send_binary(_pack_frame(init_seq, init_jpg, init_w, init_h))
                        try:
                            ws.send_text(pack({"type": "slot", "slot": browser_pool.get_slot_status(slot), "quality": getattr(relay, "_quality_mode", "smooth")}))
                        except Exception:
                            pass

                        def _push_frames():
                            seq = init_seq
                            while not stop_ev.is_set() and not ws.closed:
                                try:
                                    nxt_seq, frame, fw, fh = relay.wait_frame(seq, timeout=0.5)
                                except Exception:
                                    break
                                if stop_ev.is_set() or ws.closed:
                                    break
                                if nxt_seq > seq and frame:
                                    try:
                                        ws.send_binary(_pack_frame(nxt_seq, frame, fw, fh))
                                        seq = nxt_seq
                                    except OSError:
                                        stop_ev.set()
                                        break

                        pusher = threading.Thread(target=_push_frames, daemon=True)
                        pusher.start()

                        tab_sync_lock = threading.Lock()
                        tab_sync_state = {"timer": None, "before_ids": None}

                        def _run_tab_sync():
                            with tab_sync_lock:
                                before_ids = tab_sync_state["before_ids"]
                                tab_sync_state["timer"] = None
                                tab_sync_state["before_ids"] = None
                            if stop_ev.is_set() or ws.closed:
                                return
                            try:
                                after_tabs = browser_pool._cdp_tabs(relay.port, timeout=0.5)
                                if before_ids is not None:
                                    new_tabs = [t for t in after_tabs if t["id"] not in before_ids]
                                    if new_tabs:
                                        st_upd = browser_pool.activate_tab(slot, new_tabs[-1]["id"])
                                        ws.send_text(pack({"type": "slot", "slot": st_upd}))
                                        return
                                ws.send_text(pack({"type": "slot", "slot": browser_pool.get_slot_status(slot)}))
                            except Exception:
                                pass

                        def _schedule_tab_sync():
                            try:
                                cur_ids = {t["id"] for t in browser_pool._cdp_tabs(relay.port, timeout=0.25)}
                            except Exception:
                                cur_ids = None
                            with tab_sync_lock:
                                old_t = tab_sync_state["timer"]
                                if old_t is not None:
                                    old_t.cancel()
                                if tab_sync_state["before_ids"] is None:
                                    tab_sync_state["before_ids"] = cur_ids
                                tmr = threading.Timer(0.18, _run_tab_sync)
                                tmr.daemon = True
                                tab_sync_state["timer"] = tmr
                                tmr.start()

                        while not stop_ev.is_set() and not ws.closed:
                            frm = ws.recv_frame()
                            if frm is None:
                                break
                            op, payload_bytes = frm
                            if op != ws_proto.OP_TEXT or not payload_bytes:
                                continue
                            try:
                                msg = json.loads(payload_bytes.decode("utf-8"))
                            except (ValueError, UnicodeDecodeError):
                                continue
                            if not isinstance(msg, dict):
                                continue
                            mtype = str(msg.get("type") or "").strip().lower()
                            if mtype == "input":
                                try:
                                    inp_res = browser_pool.dispatch_input_fast(slot, msg.get("payload") if isinstance(msg.get("payload"), dict) else msg)
                                    if inp_res.get("track_tabs"):
                                        _schedule_tab_sync()
                                except Exception:
                                    pass
                            elif mtype == "resize":
                                try:
                                    rw = int(msg.get("width") or 0)
                                    rh = int(msg.get("height") or 0)
                                    rdpr = float(msg.get("dpr") or 1.0)
                                    if rw >= 360 and rh >= 320:
                                        relay.set_viewport(rw, rh, rdpr)
                                except Exception:
                                    pass
                            elif mtype == "quality":
                                try:
                                    q_applied = relay.set_quality_mode(str(msg.get("mode") or "smooth"))
                                    ws.send_text(pack({"type": "quality", "mode": q_applied}))
                                except Exception:
                                    pass
                            elif mtype == "refresh":
                                try:
                                    png_bytes, pw, ph = relay.capture_png_frame()
                                    if png_bytes:
                                        ws.send_binary(_pack_frame(relay.current_seq(), png_bytes, pw, ph))
                                except Exception:
                                    pass
                            elif mtype == "ping":
                                try:
                                    ws.send_text(pack({"type": "pong", "t": msg.get("t")}))
                                except OSError:
                                    break
                        stop_ev.set()
                        with tab_sync_lock:
                            if tab_sync_state["timer"] is not None:
                                tab_sync_state["timer"].cancel()
                        pusher.join(timeout=0.8)
                except Exception:
                    stop_ev.set()
                finally:
                    ws.send_close()
                return
            if not post and path.startswith("/api/browser/stream/"):
                with store.tx() as db:
                    self.session(db)
                slot = path.removeprefix("/api/browser/stream/")
                qs = parse_qs(parsed_url.query)
                try:
                    qs_w = int((qs.get("w") or [0])[0] or 0)
                    qs_h = int((qs.get("h") or [0])[0] or 0)
                    qs_dpr = float((qs.get("dpr") or [1.0])[0] or 1.0)
                except (TypeError, ValueError):
                    qs_w, qs_h, qs_dpr = 0, 0, 1.0
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Connection", "close")
                self.close_connection = True
                self.end_headers()

                def _write_part(frame_bytes: bytes) -> None:
                    ctype = b"image/png" if frame_bytes[:4] == b"\x89PNG" else b"image/jpeg"
                    hdr = (
                        b"--frame\r\nContent-Type: "
                        + ctype
                        + b"\r\nContent-Length: "
                        + str(len(frame_bytes)).encode()
                        + b"\r\n\r\n"
                    )
                    self.wfile.write(hdr + frame_bytes + b"\r\n")
                    self.wfile.flush()

                with browser_pool.live_viewer(slot) as relay:
                    if qs_w >= 360 and qs_h >= 320:
                        try:
                            relay.ensure_viewport(qs_w, qs_h, qs_dpr)
                        except Exception:
                            pass
                    try:
                        jpg, _, _ = relay.capture_frame()
                    except Exception:
                        jpg = b""
                    seq = relay.current_seq()
                    last_frame = jpg
                    flushed_seq = -1
                    try:
                        if jpg:
                            _write_part(jpg)
                        while True:
                            pending_flush = bool(last_frame and flushed_seq != seq)
                            nxt_seq, frame, _, _ = relay.wait_frame(seq, timeout=0.07 if pending_flush else 1.0)
                            if nxt_seq > seq and frame:
                                _write_part(frame)
                                seq = nxt_seq
                                last_frame = frame
                            elif pending_flush:
                                _write_part(last_frame)
                                flushed_seq = seq
                    except (BrokenPipeError, ConnectionResetError, OSError):
                        pass
                return
            if not post and path.startswith("/api/task/") and path.endswith("/stream"):
                tid = path.removeprefix("/api/task/").removesuffix("/stream").strip("/")
                with store.read() as db:
                    self.session(db)
                    t_row = one(db, "SELECT id,status,stage,revision FROM tasks WHERE id=?", (tid,))
                from . import stream_bus
                import queue as _q_mod
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache, no-store")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Connection", "close")
                self.close_connection = True
                self.end_headers()

                def _write_sse(ev_name: str, payload_obj: dict) -> None:
                    raw = f"event: {ev_name}\ndata: {json.dumps(payload_obj, ensure_ascii=False)}\n\n".encode("utf-8")
                    self.wfile.write(raw)
                    self.wfile.flush()

                try:
                    if t_row["status"] in ("done", "blocked", "paused"):
                        _write_sse("done", {"tid": tid, "status": t_row["status"], "revision": int(t_row["revision"] or 0)})
                        return
                    with stream_bus.subscribe(tid) as (snap, sub_q):
                        if snap is not None and snap.get("done"):
                            try:
                                with store.read() as db:
                                    chk_row = db.execute("SELECT status,revision FROM tasks WHERE id=?", (tid,)).fetchone()
                            except sqlite3.Error:
                                chk_row = None
                            if chk_row and chk_row["status"] not in ("done", "blocked", "paused"):
                                stream_bus.reset(tid)
                                snap = None
                        if snap is not None:
                            _write_sse("snapshot", snap)
                            if snap.get("done"):
                                _write_sse("done", {"tid": tid, "status": "done"})
                                return
                        started_mono = time.monotonic()
                        while time.monotonic() - started_mono < 900.0:
                            try:
                                item = sub_q.get(timeout=8.0)
                            except _q_mod.Empty:
                                try:
                                    if not store.path.exists():
                                        return
                                    with store.read() as db:
                                        cur_row = db.execute("SELECT status,revision FROM tasks WHERE id=?", (tid,)).fetchone()
                                except sqlite3.Error:
                                    return
                                if not cur_row or cur_row["status"] in ("done", "blocked", "paused"):
                                    _write_sse("done", {
                                        "tid": tid,
                                        "status": cur_row["status"] if cur_row else "deleted",
                                        "revision": int(cur_row["revision"] or 0) if cur_row else 0,
                                    })
                                    return
                                self.wfile.write(b": ping\n\n")
                                self.wfile.flush()
                                continue
                            ev_name = str(item.get("event") or "status")
                            ev_data = item.get("data") if isinstance(item.get("data"), dict) else {}
                            _write_sse(ev_name, {**ev_data, "seq": item.get("seq", 0)})
                            if ev_name in ("done", "error"):
                                return
                except (BrokenPipeError, ConnectionResetError, OSError, sqlite3.Error):
                    pass
                return
            headers = {}
            if post and path == "/api/office/upload" and (self.headers.get_content_type() or "").lower() != "application/json":
                with store.tx() as db:
                    self.session(db)
                qs = parse_qs(parsed_url.query)
                up_line = str((qs.get("line") or [""])[0] or self.headers.get("X-Veeco-Line") or "").strip()
                up_name = unquote(str((qs.get("filename") or [""])[0] or self.headers.get("X-Veeco-Filename") or "").strip())
                up_kind = str((qs.get("kind") or [""])[0] or self.headers.get("X-Veeco-Kind") or "").strip().lower()
                ctype = (self.headers.get_content_type() or "").lower()
                allow_file = up_kind == "file"
                allow_video = (
                    up_kind == "video"
                    or ctype.startswith("video/")
                    or Path(up_name).suffix.lower() in uploads.ALLOWED_VIDEO_EXTS
                )
                max_bytes = (
                    uploads.MAX_VIDEO_BYTES if allow_video
                    else (uploads.MAX_FILE_BYTES if allow_file else uploads.MAX_IMAGE_BYTES)
                )
                try:
                    content_len = int(self.headers.get("Content-Length", 0))
                except (TypeError, ValueError):
                    content_len = 0
                if not (0 < content_len <= max_bytes):
                    limit_mb = max_bytes // (1024 * 1024)
                    label = "视频" if allow_video else ("文件" if allow_file else "图片")
                    raise Problem(f"{label}大小须在 1B 到 {limit_mb}MB 之间", 400)
                raw_bytes = self.rfile.read(content_len)
                self._body_consumed = True
                with store.tx() as db:
                    result = uploads.save_upload_bytes(
                        db,
                        store.root,
                        up_line,
                        raw_bytes,
                        up_name,
                        allow_file=allow_file,
                        allow_video=allow_video,
                    )
                self.reply(200, result, headers=headers)
                return
            if post:
                body_limit = (
                    35_000_000 if path in ("/api/office/upload", "/api/artifact/upload")
                    else 300000
                )
                data = self.request_data(limit=body_limit)
            if post and path == "/api/browser/ext/pair":
                if not eff_local_desktop or eff_secure:
                    raise Problem("扩展配对仅支持本机桌面回环访问", 403)
                peer_host = str((self.client_address or ("", 0))[0] or "")
                if peer_host not in ("127.0.0.1", "::1", "localhost"):
                    raise Problem("仅允许本机回环地址配对扩展", 403)
                origin = str(self.headers.get("Origin") or "").strip()
                if origin.startswith("chrome-extension://"):
                    headers["Access-Control-Allow-Origin"] = origin
                    headers["Vary"] = "Origin"
                rec = ext_bridge.issue_pair_token(
                    client_id=str(data.get("client_id") or ""),
                    browser=str(data.get("browser") or "Chrome"),
                )
                self.reply(200, rec, headers=headers)
                return
            if not post and path == "/api/browser/ext/status":
                with store.tx() as db:
                    self.session(db)
                self.reply(200, ext_bridge.status_snapshot(), headers=headers)
                return
            if post and path == "/api/browser/ext/action":
                with store.tx() as db:
                    self.session(db)
                act = str(data.get("action") or "").strip().lower()
                params = data.get("params") if isinstance(data.get("params"), dict) else {
                    k: v for k, v in data.items() if k not in ("action", "client_id")
                }
                cid = str(data.get("client_id") or "")
                try:
                    res = ext_bridge.call_rpc(act, params, client_id=cid, timeout=float(data.get("timeout") or 8.0))
                except (RuntimeError, TimeoutError, ValueError) as exc:
                    raise Problem(str(exc), 409 if isinstance(exc, RuntimeError) else 400) from exc
                self.reply(200, {"ok": True, "result": res, "ext_bridge": ext_bridge.status_snapshot()}, headers=headers)
                return
            if post and path in ("/api/browser/action", "/api/browser/input"):
                with store.tx() as db:
                    self.session(db)
                slot = str(data.get("slot") or browser_pool.SHARED_PRIMARY_SLOT)
                if path == "/api/browser/input":
                    self.reply(200, browser_pool.dispatch_input(slot, data), headers=headers)
                    return
                act = str(data.get("action") or "").strip().lower()
                tid = str(data.get("target_id") or "") or None
                vp_w = int(data.get("width") or 0)
                vp_h = int(data.get("height") or 0)
                vp_dpr = float(data.get("dpr") or 1.0)
                extra_out: dict = {}
                try:
                    if act == "start":
                        init_url = browser_pool._normalize_url(str(data.get("url") or "")) or "about:blank"
                        req_mode = str(data.get("mode") or "headless").strip().lower()
                        res = browser_pool.ensure_slot(slot, mode=req_mode, initial_url=init_url)
                        if vp_w >= 360 and vp_h >= 320:
                            try:
                                res = browser_pool.resize_viewport(slot, vp_w, vp_h, vp_dpr)
                            except Exception:
                                pass
                    elif act == "stop":
                        res = browser_pool.stop_slot(slot)
                    elif act in ("visible", "headless", "headed_bg"):
                        res = browser_pool.switch_mode(slot, act)
                    elif act == "front":
                        res = browser_pool.bring_to_front(slot, target_id=tid)
                    elif act == "park":
                        res = browser_pool.park_background(slot)
                    elif act == "navigate":
                        res = browser_pool.navigate(slot, str(data.get("url") or ""), target_id=tid)
                        if vp_w >= 360 and vp_h >= 320:
                            try:
                                res = browser_pool.resize_viewport(slot, vp_w, vp_h, vp_dpr)
                            except Exception:
                                pass
                    elif act == "resize":
                        res = browser_pool.resize_viewport(
                            slot,
                            vp_w or browser_pool.VIEWPORT_W,
                            vp_h or browser_pool.VIEWPORT_H,
                            vp_dpr,
                        )
                    elif act == "back":
                        res = browser_pool.history_go(slot, -1, target_id=tid)
                    elif act == "forward":
                        res = browser_pool.history_go(slot, 1, target_id=tid)
                    elif act == "reload":
                        res = browser_pool.reload_tab(slot, target_id=tid)
                    elif act == "new_tab":
                        res = browser_pool.new_tab(
                            slot,
                            str(data.get("url") or "about:blank"),
                            group_name=str(data.get("group_name") or ""),
                            color=str(data.get("color") or ""),
                            agent=str(data.get("agent") or ""),
                            line=str(data.get("line") or ""),
                            owner=str(data.get("owner") or ""),
                            activate=bool(data.get("activate", True)),
                        )
                    elif act == "group_open":
                        opened = browser_pool.open_group_tab(
                            slot,
                            str(data.get("group_name") or data.get("agent") or "共享"),
                            str(data.get("url") or "about:blank"),
                            color=str(data.get("color") or ""),
                            agent=str(data.get("agent") or ""),
                            line=str(data.get("line") or ""),
                            owner=str(data.get("owner") or ""),
                            ttl=float(data.get("ttl") or 90.0),
                            activate=bool(data.get("activate", True)),
                        )
                        res = opened["slot"]
                        extra_out = {"target_id": opened.get("target_id"), "group": opened.get("group"), "lease": opened.get("lease")}
                    elif act == "group_assign":
                        grec = browser_pool.assign_tab_group(
                            slot,
                            str(data.get("target_id") or ""),
                            str(data.get("group_name") or "共享"),
                            color=str(data.get("color") or ""),
                            agent=str(data.get("agent") or ""),
                            line=str(data.get("line") or ""),
                        )
                        res = browser_pool.get_slot_status(slot)
                        extra_out = {"group": grec}
                    elif act == "group_close":
                        res = browser_pool.close_group_tabs(slot, str(data.get("group_id") or ""))
                    elif act == "lease_acquire":
                        lrec = browser_pool.acquire_tab_lease(
                            slot,
                            str(data.get("target_id") or ""),
                            str(data.get("owner") or ""),
                            ttl=float(data.get("ttl") or 90.0),
                            group_id=str(data.get("group_id") or ""),
                            force=bool(data.get("force")),
                        )
                        res = browser_pool.get_slot_status(slot)
                        extra_out = {"lease": lrec}
                    elif act == "lease_heartbeat":
                        lrec = browser_pool.heartbeat_tab_lease(
                            slot,
                            str(data.get("target_id") or ""),
                            str(data.get("owner") or ""),
                            int(data.get("generation") or 0),
                            ttl=float(data.get("ttl") or 90.0),
                        )
                        res = browser_pool.get_slot_status(slot)
                        extra_out = {"lease": lrec}
                    elif act == "lease_release":
                        lrec = browser_pool.release_tab_lease(
                            slot,
                            str(data.get("target_id") or ""),
                            owner=data.get("owner"),
                            generation=int(data["generation"]) if data.get("generation") is not None else None,
                        )
                        res = browser_pool.get_slot_status(slot)
                        extra_out = {"lease": lrec}
                    elif act == "challenge_pause":
                        lrec = browser_pool.mark_tab_challenge(
                            slot,
                            str(data.get("target_id") or ""),
                            reason=str(data.get("reason") or "captcha"),
                            url=str(data.get("url") or ""),
                        )
                        res = browser_pool.get_slot_status(slot)
                        extra_out = {"lease": lrec}
                    elif act == "challenge_resume":
                        lrec = browser_pool.resume_tab_after_takeover(slot, str(data.get("target_id") or ""))
                        res = browser_pool.get_slot_status(slot)
                        extra_out = {"lease": lrec}
                    elif act == "png_refresh":
                        relay = browser_pool._get_relay(slot, target_id=tid, auto_start=False)
                        relay.capture_png_frame(target_id=tid)
                        res = browser_pool.get_slot_status(slot)
                    elif act == "inspect_point":
                        insp = browser_pool.inspect_point(
                            slot,
                            rx=float(data["rx"]) if data.get("rx") is not None else None,
                            ry=float(data["ry"]) if data.get("ry") is not None else None,
                            x=float(data["x"]) if data.get("x") is not None else None,
                            y=float(data["y"]) if data.get("y") is not None else None,
                            with_styles=bool(data.get("with_styles", True)),
                            target_id=tid,
                        )
                        self.reply(200, {"ok": bool(insp.get("ok")), "inspect": insp}, headers=headers)
                        return
                    elif act == "inspect_rect":
                        insp = browser_pool.inspect_rect(
                            slot,
                            rx=float(data.get("rx") or 0.0),
                            ry=float(data.get("ry") or 0.0),
                            rw=float(data.get("rw") or 0.0),
                            rh=float(data.get("rh") or 0.0),
                            target_id=tid,
                        )
                        self.reply(200, {"ok": bool(insp.get("ok")), "inspect": insp}, headers=headers)
                        return
                    elif act == "activate_tab":
                        res = browser_pool.activate_tab(slot, str(data.get("target_id") or ""))
                    elif act == "close_tab":
                        res = browser_pool.close_tab(slot, str(data.get("target_id") or ""))
                    elif act == "reset":
                        res = browser_pool.reset_profile(slot)
                    else:
                        raise Problem("未知浏览器操作", 400)
                except browser_pool.LeaseConflictError as exc:
                    raise Problem(str(exc), 409) from exc
                self.reply(200, {"slot": res, "slots": browser_pool.list_slots(), **extra_out}, headers=headers)
                return
            if not post and path == "/api/browser/slots":
                with store.tx() as db:
                    self.session(db)
                    line_rows = rows(db, "SELECT id, name FROM lines ORDER BY id")
                browser_pool.prune_orphan_line_slots([lr["id"] for lr in line_rows], root=bp_root)
                line_slots = {}
                for lr in line_rows:
                    try:
                        sp = browser_pool.slot_for_line(lr["id"], lr["name"], create=True, root=bp_root)
                        line_slots[lr["id"]] = sp["slot"]
                    except Exception:
                        pass
                self.reply(200, {
                    "available": browser_pool.chrome_available(),
                    "slots": browser_pool.list_slots(root=bp_root),
                    "line_slots": line_slots,
                    "shared_slot": browser_pool.SHARED_PRIMARY_SLOT,
                    "default_bg_mode": browser_pool.default_bg_mode(),
                    "ext_bridge": ext_bridge.status_snapshot(),
                }, headers=headers)
                return
            if not post and path.startswith("/api/browser/frame/"):
                with store.tx() as db:
                    self.session(db)
                slot = path.removeprefix("/api/browser/frame/")
                passive = parse_qs(parsed_url.query).get("passive") == ["1"]
                if passive:
                    preview = browser_pool.capture_preview_frame(slot, max_age=2.0)
                    if preview is None:
                        self.reply(204, b"", "text/plain", headers={"Cache-Control": "no-store"})
                    else:
                        jpg, w, h = preview
                        self.reply(200, jpg, "image/jpeg", headers={
                            "X-Viewport-Width": str(w),
                            "X-Viewport-Height": str(h),
                            "Cache-Control": "no-store",
                        })
                    return
                jpg, w, h = browser_pool.capture_frame(slot)
                self.reply(200, jpg, "image/jpeg", headers={"X-Viewport-Width": str(w), "X-Viewport-Height": str(h)})
                return
            if post and path == "/api/desktop/session":
                if not eff_local_desktop or eff_secure:
                    raise Problem("此入口仅供本机桌面使用",403)
                local, peer = self.connection.getsockname(), self.client_address
                if not desktop.same_desktop_origin(self.headers,local,peer) or not desktop.owner_browser(local,peer):
                    raise Problem("请在这台 Mac 双击「打开电脑工作台」",403)
                with store.tx() as db:
                    try:
                        self.session(db)
                    except Problem:
                        headers["Set-Cookie"] = self.start_session(db,"本机桌面")
                self.reply(200,{"ok":True},headers=headers)
                return
            if post and path == "/api/composer/inspect-paths":
                with store.tx() as db:
                    self.session(db)
                peer_host = str((self.client_address or ("", 0))[0] or "")
                if peer_host not in ("127.0.0.1", "::1", "localhost"):
                    self.reply(200, {"ok": False, "local_only": True, "items": []}, headers=headers)
                    return
                raw_paths = data.get("paths") if isinstance(data, dict) else []
                items = uploads.inspect_local_paths(raw_paths if isinstance(raw_paths, list) else [])
                self.reply(200, {"ok": True, "items": items}, headers=headers)
                return
            if post and path == "/api/composer/clipboard-paths":
                with store.tx() as db:
                    self.session(db)
                peer_host = str((self.client_address or ("", 0))[0] or "")
                if not eff_local_desktop or eff_secure or peer_host not in ("127.0.0.1", "::1", "localhost"):
                    self.reply(200, {"ok": False, "local_only": True, "items": []}, headers=headers)
                    return
                items = uploads.read_local_clipboard_paths()
                self.reply(200, {"ok": True, "items": items}, headers=headers)
                return
            if not post and path == "/api/remote-screen/status":
                with store.tx() as db:
                    self.session(db)
                self.reply(200, {"sessions": remote_screen.MANAGER.list_sessions(), "platform": platform_os.platform_capabilities()}, headers=headers)
                return
            if post and path == "/api/remote-screen/start":
                with store.tx() as db:
                    self.session(db)
                sess = remote_screen.MANAGER.start_session(
                    task_id=str(data.get("task_id") or ""),
                    line_id=str(data.get("line_id") or data.get("line") or "personal"),
                    mode=str(data.get("mode") or "window"),
                    window_title=str(data.get("window_title") or ""),
                    ttl_seconds=float(data.get("ttl_seconds") or remote_screen.IDLE_TIMEOUT_SEC),
                )
                self.reply(200, {"session": sess, "sessions": remote_screen.MANAGER.list_sessions()}, headers=headers)
                return
            if post and path == "/api/remote-screen/stop":
                with store.tx() as db:
                    self.session(db)
                res = remote_screen.MANAGER.stop_session(field(data, "session_id", 120))
                self.reply(200, {**res, "sessions": remote_screen.MANAGER.list_sessions()}, headers=headers)
                return
            if not post and path.startswith("/api/remote-screen/frame/"):
                with store.tx() as db:
                    self.session(db)
                sid = path.removeprefix("/api/remote-screen/frame/").strip("/")
                png = remote_screen.MANAGER.capture_frame(sid)
                self.reply(200, png, "image/png", headers=headers)
                return
            if post and path == "/api/remote-screen/input":
                with store.tx() as db:
                    self.session(db)
                sid = field(data, "session_id", 120)
                self.reply(200, remote_screen.MANAGER.forward_input(sid, data), headers=headers)
                return
            if post and path == "/api/ssh/nodes/test":
                nid = field(data, "id", 120)
                with store.tx() as db:
                    self.session(db)
                    target_node = next((n for n in ssh_nodes.list_nodes(db) if n.get("id") == nid), None)
                    if not target_node:
                        raise Problem("SSH 节点不存在", 404)
                st_str, plat_str, err_str = ssh_nodes.probe_node_live(target_node)
                with store.tx() as db:
                    node = ssh_nodes.apply_node_probe_result(db, nid, st_str, plat_str, err_str)
                    all_nodes = ssh_nodes.list_nodes(db)
                self.reply(200, {"node": node, "ssh_nodes": all_nodes}, headers=headers)
                return
            if post and path == "/api/ssh/nodes/sync-skills":
                nid = field(data, "id", 120)
                with store.tx() as db:
                    self.session(db)
                    node, files = ssh_nodes.collect_node_skill_files(db, nid, store.root)
                res = ssh_nodes.push_skill_files(node, files)
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/remote/relay/test":
                with store.tx() as db:
                    self.session(db)
                    relay_cfg = relay_push.get_relay_config(db)
                res = relay_push.dispatch_push_with_config(
                    relay_cfg,
                    event_kind="blocked",
                    title=str(data.get("title") or "Veeco 测试推送"),
                    task_id="test",
                    line_id="personal",
                )
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/agent/chat":
                clean_msg = str(data.get("message") or "").strip()
                raw_att_ids = data.get("attachment_ids") if isinstance(data.get("attachment_ids"), list) else []
                with store.tx() as db:
                    session = self.session(db)
                    if not clean_msg and not raw_att_ids:
                        raise Problem("请输入消息内容")
                    effective_msg = clean_msg or "请分析附带内容"
                    tid = str(data.get("thread_id") or "").strip()
                    if not tid:
                        target_line = str(data.get("line") or "")
                        if data.get("create_new"):
                            snippet = effective_msg.splitlines()[0][:24].strip() or "新会话"
                            tid = agent_core.create_thread(
                                db,
                                line=target_line,
                                title=snippet,
                                model=data.get("model"),
                                store_root=store.root,
                                include_briefing=False,
                            )["id"]
                        else:
                            tid = agent_core.ensure_thread(db, line=target_line, store_root=store.root)["id"]
                line_override = data["line"] if "line" in data else None
                result = agent_core.chat_turn(
                    store,
                    tid,
                    data.get("message", ""),
                    model=data.get("model"),
                    runtime_override=data.get("runtime"),
                    line_override=line_override,
                    provider_id=data.get("provider_id"),
                    model_params=data.get("model_params") if isinstance(data.get("model_params"), dict) else None,
                    page_context=str(data.get("page_context") or "agent"),
                    attachment_ids=raw_att_ids or None,
                    include_state=False,
                )
                state_scope = str(data.get("state_scope") or "").strip().lower()
                with store.read() as db:
                    st_obj = (
                        mobile_snapshot(db, store.root)
                        if state_scope == "mobile"
                        else snapshot(db, store.root, local_desktop=eff_local_desktop)
                    )
                    result["state"] = {**st_obj, "devices": devices(db, session)}
                self.reply(200, result, headers=headers)
                return
            if post and path == "/api/agent/proposal/confirm":
                state_scope = str(data.get("state_scope") or "").strip().lower()
                with store.tx() as db:
                    session = self.session(db)
                    pid = str(data.get("id") or "").strip()
                    overrides = data.get("overrides") if isinstance(data.get("overrides"), dict) else {}
                    prop_rec = mcp_server.get_proposal(db, pid)
                    is_mcp_prop = prop_rec.get("kind") == "mcp_tool_proposal"
                    if not is_mcp_prop:
                        res = mcp_server.confirm_proposal(db, pid, overrides)
                        st_obj = (
                            mobile_snapshot(db, store.root)
                            if state_scope == "mobile"
                            else snapshot(db, store.root, local_desktop=eff_local_desktop)
                        )
                        res["state"] = {**st_obj, "devices": devices(db, session)}
                if is_mcp_prop:
                    res = mcp_server.confirm_mcp_tool_proposal(store, pid, overrides)
                    with store.read() as db:
                        st_obj = (
                            mobile_snapshot(db, store.root)
                            if state_scope == "mobile"
                            else snapshot(db, store.root, local_desktop=eff_local_desktop)
                        )
                        res["state"] = {**st_obj, "devices": devices(db, session)}
                wake_workers()
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/mcp/probe":
                with store.tx() as db:
                    session = self.session(db)
                sid = str(data.get("id") or "").strip()
                if sid:
                    res = mcp_hub.probe_server(store, sid)
                else:
                    res = mcp_hub.probe_all_servers(store, enabled_only=bool(data.get("enabled_only", False)))
                with store.tx() as db:
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(200, {**res, "state": state}, headers=headers)
                return
            if post and path == "/api/mcp/call":
                with store.tx() as db:
                    session = self.session(db)
                out = mcp_hub.call_hub_tool(
                    store,
                    line=str(data.get("line") or "personal"),
                    exec_mode=str(data.get("exec_mode") or "full"),
                    runner="manual",
                    full_tool_name=str(data.get("tool") or "veeco_mcp_call"),
                    arguments=data.get("arguments") if isinstance(data.get("arguments"), dict) else {},
                    confirmed=bool(data.get("confirmed")),
                )
                with store.tx() as db:
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(200, {"result": out, "state": state}, headers=headers)
                return
            if post and path == "/api/agent/proposal/dismiss":
                state_scope = str(data.get("state_scope") or "").strip().lower()
                with store.tx() as db:
                    session = self.session(db)
                    pid = str(data.get("id") or "").strip()
                    prop = mcp_server.dismiss_proposal(db, pid)
                    st_obj = (
                        mobile_snapshot(db, store.root)
                        if state_scope == "mobile"
                        else snapshot(db, store.root, local_desktop=eff_local_desktop)
                    )
                    res = {"proposal": prop, "state": {**st_obj, "devices": devices(db, session)}}
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/agent/verify":
                with store.tx() as db:
                    session = self.session(db)
                    active_prov = providers.resolve_active_provider(db, store.root)
                target_pid = str(data.get("id") or "").strip().lower()
                if target_pid and target_pid != "deepseek":
                    res = providers.test_provider(store, target_pid)
                elif not target_pid and active_prov and active_prov["id"] != "deepseek":
                    res = providers.test_provider(store, active_prov["id"])
                else:
                    agent_core.verify_deepseek(store)
                    res = None
                with store.tx() as db:
                    status = agent_core.agent_status(db, store.root)
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(200, {"status": status, "state": state, "test": res}, headers=headers)
                return
            if post and path == "/api/providers/test":
                with store.tx() as db:
                    session = self.session(db)
                res = providers.test_provider(store, str(data.get("id") or ""))
                with store.tx() as db:
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(200, {**res, "state": state}, headers=headers)
                return
            if post and path == "/api/providers/models/fetch":
                with store.tx() as db:
                    session = self.session(db)
                    plan = providers.prepare_fetch_provider_models(db, store.root, data)
                models = providers.execute_fetch_provider_models(plan)
                with store.tx() as db:
                    res = providers.commit_fetch_provider_models(db, store.root, plan["pid"], models)
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(200, {**res, "state": state}, headers=headers)
                return
            if path == "/api/usage/quotas/refresh" and post:
                aid = str(data.get("agent") or "").strip().lower() or None
                with store.tx() as db:
                    self.session(db)
                    plan = agent_quota.prepare_quota_probe_plan(db, store.root, only_agent=aid)
                fresh = agent_quota.run_quota_probe_unlocked(plan) if not agent_quota._probe_disabled() else {}
                with store.tx() as db:
                    if fresh:
                        quotas_res = agent_quota.commit_quota_snapshot(db, store.root, plan, fresh)
                    else:
                        quotas_res = agent_quota.get_agent_quotas(db, store.root, trigger_bg_refresh=False)
                self.reply(200, quotas_res, headers=headers)
                return
            if not post and path.startswith("/api/task/") and path.endswith("/followup-hint"):
                tid = path.removeprefix("/api/task/").removesuffix("/followup-hint").strip("/")
                with store.tx() as db:
                    self.session(db)
                    one(db, "SELECT id FROM tasks WHERE id=?", (tid,))
                qs = parse_qs(parsed_url.query)
                wait = str((qs.get("wait") or [""])[0] or "").strip().lower() in ("1", "true", "yes")
                res = followup_hints.resolve_task_followup_hint(store, tid, wait_llm=wait)
                self.reply(200, res, headers=headers)
                return
            if path == "/api/usage/quotas" and not post:
                qs = parse_qs(parsed_url.query)
                do_refresh = str((qs.get("refresh") or [""])[0] or "").strip().lower() in ("1", "true", "yes")
                aid = str((qs.get("agent") or [""])[0] or "").strip().lower() or None
                if do_refresh and not agent_quota._probe_disabled():
                    with store.tx() as db:
                        self.session(db)
                        plan = agent_quota.prepare_quota_probe_plan(db, store.root, only_agent=aid)
                    fresh = agent_quota.run_quota_probe_unlocked(plan)
                    with store.tx() as db:
                        quotas_res = agent_quota.commit_quota_snapshot(db, store.root, plan, fresh)
                else:
                    with store.tx() as db:
                        self.session(db)
                        quotas_res = agent_quota.get_agent_quotas(db, store.root)
                self.reply(200, quotas_res, headers=headers)
                return
            if path == "/api/providers/cli-models":
                qs = parse_qs(parsed_url.query) if not post else {}
                aid = str((data.get("agent") if post else (qs.get("agent") or ["antigravity"])[0]) or "antigravity")
                with store.tx() as db:
                    session = self.session(db)
                    plan = providers.prepare_refresh_cli_models(db, aid)
                models = providers.run_refresh_cli_models_unlocked(plan)
                with store.tx() as db:
                    ref = providers.commit_refresh_cli_models(db, store.root, plan, models)
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(200, {**ref, "state": state}, headers=headers)
                return
            if post and path == "/api/workflow/hub/discover":
                with store.tx() as db:
                    self.session(db)
                    existing = {a["id"]: a for a in custom_agents.list_custom_agents(db)}
                scan_res = custom_agents.scan_local_agent_candidates_unlocked(existing)
                with store.tx() as db:
                    res = workflow_hub.discover_local_ecosystem(db, store.root, scan_result=scan_res)
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/providers/agents/custom":
                act = str(data.get("action") or "save").strip().lower()
                if act == "scan":
                    with store.tx() as db:
                        self.session(db)
                        existing = {a["id"]: a for a in custom_agents.list_custom_agents(db)}
                    scan_res = custom_agents.scan_local_agent_candidates_unlocked(existing)
                    self.reply(200, scan_res, headers=headers)
                    return
                if act == "scan_local_models":
                    with store.tx() as db:
                        self.session(db)
                    local_models = custom_agents.scan_local_model_runtimes_unlocked()
                    self.reply(200, {"local_models": local_models}, headers=headers)
                    return
                if act == "infer":
                    with store.tx() as db:
                        self.session(db)
                        existing = {a["id"]: a for a in custom_agents.list_custom_agents(db)}
                    infer_res = custom_agents.infer_custom_cli_unlocked(str(data.get("keyword") or data.get("command") or ""), existing)
                    self.reply(200, infer_res, headers=headers)
                    return
                if act == "test":
                    with store.tx() as db:
                        session = self.session(db)
                        plan = custom_agents.prepare_test_custom_agent(db, str(data.get("id") or ""))
                    probe_res = custom_agents.run_test_custom_agent_probe(plan)
                    with store.tx() as db:
                        test_res = custom_agents.commit_test_custom_agent_result(db, plan, probe_res)
                        state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                    self.reply(200, {**test_res, "state": state}, headers=headers)
                    return
                if act == "check_all":
                    with store.tx() as db:
                        session = self.session(db)
                        plan = custom_agents.prepare_check_all_custom_agents(db, include_builtin=bool(data.get("include_builtin")))
                    probe_map = custom_agents.run_check_all_custom_agents_probes(plan)
                    with store.tx() as db:
                        check_res = custom_agents.commit_check_all_custom_agents_results(db, plan, probe_map)
                        state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                    self.reply(200, {**check_res, "state": state}, headers=headers)
                    return
                if act == "repair":
                    with store.tx() as db:
                        session = self.session(db)
                        plan = custom_agents.prepare_repair_custom_agent(db, str(data.get("id") or ""))
                    run_out = custom_agents.run_repair_custom_agent_command(plan)
                    with store.tx() as db:
                        rep_res = custom_agents.commit_repair_custom_agent_result(db, plan, run_out)
                        state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                    self.reply(200, {**rep_res, "state": state}, headers=headers)
                    return
                if act == "open_login":
                    with store.tx() as db:
                        self.session(db)
                        cmd_str = custom_agents.prepare_terminal_login(db, str(data.get("id") or ""))
                    login_res = custom_agents.launch_terminal_login(cmd_str)
                    self.reply(200, login_res, headers=headers)
                    return
                with store.tx() as db:
                    session = self.session(db)
                    if act == "disable_unhealthy":
                        dis_res = custom_agents.disable_unhealthy_custom_agents(db)
                        state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                        self.reply(200, {**dis_res, "state": state}, headers=headers)
                        return
                    if act == "save":
                        item = custom_agents.save_custom_agent(db, data, force_pending=bool(data.get("pending")))
                    elif act == "approve":
                        item = custom_agents.approve_custom_agent(db, str(data.get("id") or ""))
                    elif act == "toggle":
                        item = custom_agents.toggle_custom_agent(db, str(data.get("id") or ""), bool(data.get("enabled", True)))
                    elif act == "delete":
                        custom_agents.delete_custom_agent(db, str(data.get("id") or ""))
                        item = None
                    elif act == "dispatch_scan":
                        enabled_cli = [c["id"] for c in providers.list_cli_agents(db) if c.get("enabled") and c["id"] in ("antigravity", "codex", "claude")]
                        if not enabled_cli:
                            raise Problem("请先开启至少 1 个本机 Agent（如 Antigravity / Codex / Claude）再派发深度扫描", 400)
                        host_hdr = str(self.headers.get("Host") or "127.0.0.1:8765").strip()
                        scheme_hdr = "https" if secure else "http"
                        kit = custom_agents.issue_onboarding_kit(db, base_url=f"{scheme_hdr}://{host_hdr}")
                        runner_ag = str(data.get("agent") or enabled_cli[0]).strip().lower()
                        if runner_ag not in enabled_cli:
                            runner_ag = enabled_cli[0]
                        scan_body = (
                            "请帮我自动发现本机可接入的外部 AI CLI Agent 与本地模型服务，并提交待确认注册草稿：\n"
                            + kit["prompt_text"]
                            + "\n另外顺带检查 `127.0.0.1:11434/api/tags` (Ollama) 与 `127.0.0.1:1234/v1/models` (LM Studio)，汇总可用模型名与接入建议。"
                        )
                        cid = create_candidate(db, {
                            "line": "personal",
                            "title": "自动扫描并接入本机新 Agent / 模型",
                            "body": scan_body,
                            "flow": "brief",
                            "agent": runner_ag,
                            "reviewer": runner_ag,
                        })
                        confirm(db, [{"id": cid, "version": 1}])
                        item = {"dispatched_task_id": cid, "agent": runner_ag}
                    elif act == "install_skill":
                        host_hdr = str(self.headers.get("Host") or "127.0.0.1:8765").strip()
                        scheme_hdr = "https" if secure else "http"
                        kit = custom_agents.issue_onboarding_kit(db, base_url=f"{scheme_hdr}://{host_hdr}")
                        try:
                            sk = skills.create_skill(db, {
                                "slug": "veeco-connect",
                                "name": "Veeco Agent Connect",
                                "description": "Connect local CLI agents or models into Veeco Workbench via local registration API.",
                                "body": kit["skill_markdown"].split("---", 2)[-1].strip(),
                                "scope": "global",
                            })
                        except Problem as exc:
                            if exc.status == 409:
                                sk = {"slug": "veeco-connect", "already_exists": True}
                            else:
                                raise
                        item = {"skill": sk}
                    else:
                        raise Problem("无效的自定义 Agent 操作", 400)
                    providers.sync_runtime_overrides(db, store.root)
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(200, {"ok": True, "item": item, "state": state}, headers=headers)
                return
            if post and path == "/api/goal/propose":
                with store.tx() as db:
                    self.session(db)
                    ctx_bundle = goals_plans.read_goal_propose_context(db, store.root, data)
                proposal = goals_plans.build_goal_proposal(ctx_bundle)
                self.reply(200, proposal, headers=headers)
                return
            if post and path == "/api/update/check":
                with store.read() as db:
                    self.session(db)
                upd = app_update.check_for_update(store, force=bool(data.get("force", True)))
                self.reply(200, {"ok": True, **upd}, headers=headers)
                return
            if post and path == "/api/update/probe":
                with store.read() as db:
                    self.session(db)
                    upd_cur = app_update.get_update_status(db)
                raw_url = str(data.get("url") or (upd_cur.get("recommended_asset") or {}).get("url") or "").strip()
                raw_custom = str(data.get("custom_mirror") if "custom_mirror" in data else (upd_cur.get("prefs") or {}).get("custom_mirror") or "").strip()
                if raw_custom:
                    raw_custom = app_update._validate_mirror_prefix(raw_custom)
                probed = app_update.probe_mirrors(raw_url, raw_custom)
                self.reply(200, {"ok": True, "channels": probed}, headers=headers)
                return
            if not post and path.startswith("/api/office/upload/"):
                aid = path.removeprefix("/api/office/upload/")
                qs = parse_qs(parsed_url.query)
                want_poster = (qs.get("poster") or [""])[0] == "1"
                with store.read() as db:
                    self.session(db)
                    file_path, mime, meta = uploads.load_upload_path(db, store.root, aid, poster=want_poster)
                self._serve_upload_range(file_path, mime, meta, head_only=False, is_poster=want_poster)
                return
            cancel_ids: list[str] = []
            use_write_tx = bool(post or path == "/api/providers/agents/onboarding-kit")
            with (store.tx() if use_write_tx else store.read()) as db:
                if post and path == "/callback/grok":
                    from .grok import receive
                    receive(db,self.headers.get("Authorization","").removeprefix("Bearer "),data)
                    result={"ok":True}
                elif post and path == "/api/providers/agents/register":
                    tok = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
                    peer_ip = str(self.client_address[0] or "")
                    if tok:
                        if peer_ip not in ("127.0.0.1", "::1") or not custom_agents.verify_register_token(db, tok):
                            raise Problem("注册令牌无效或非本机来源", 403)
                    else:
                        self.session(db)
                    item = custom_agents.save_custom_agent(
                        db,
                        {**data, "source": data.get("source") or "external_register"},
                        force_pending=True,
                    )
                    result = {"ok": True, "status": "pending", "item": item}
                elif post and path.startswith("/in/"):
                    sid = path.removeprefix("/in/")
                    src = one(db,"SELECT * FROM sources WHERE id=? AND enabled=1",(sid,))
                    token = self.headers.get("Authorization","").removeprefix("Bearer ")
                    if not hmac.compare_digest(src["token"],digest(token)):
                        raise Problem("来源令牌无效",403)
                    if data.get("scope") != src["scope"]:
                        raise Problem("来源范围不匹配",403)
                    result = ingest(db,src,data)
                elif post and path == "/api/pair":
                    code = field(data,"code",128)
                    key = "pair:"+digest(code)
                    if not db.execute("DELETE FROM meta WHERE key=? AND CAST(value AS INTEGER)>?",(key,now())).rowcount:
                        raise Problem("配对码已失效",403)
                    agent=self.headers.get("User-Agent","")
                    name="手机浏览器" if any(x in agent for x in ("iPhone","Android","Mobile")) else "桌面浏览器"
                    headers["Set-Cookie"] = self.start_session(db,name)
                    result = {"ok":True}
                elif (not post and path in ("/api/notch/status", "/api/update/status")) or (post and path in ("/api/notch/config", "/api/notch/seen")):
                    authorized = False
                    try:
                        self.session(db)
                        authorized = True
                    except Problem:
                        if eff_local_desktop and not eff_secure:
                            local_addr, peer_addr = self.connection.getsockname(), self.client_address
                            if local_addr[0] == "127.0.0.1" and peer_addr[0] == "127.0.0.1" and desktop.owner_browser(local_addr, peer_addr):
                                authorized = True
                    if not authorized:
                        raise Problem("需要登录后访问", 401)
                    if not post and path == "/api/update/status":
                        result = app_update.get_update_status(db)
                    elif not post:
                        result = build_notch_status(db, store.root)
                    elif path == "/api/notch/seen":
                        marked = mark_notch_seen(db, data)
                        result = {
                            "ok": True,
                            "marked": marked,
                            "notch": build_notch_status(db, store.root),
                        }
                    else:
                        has_en = isinstance(data, dict) and "enabled" in data
                        has_ae = isinstance(data, dict) and "auto_expand" in data
                        cfg = set_notch_config(
                            db,
                            bool(data.get("enabled", True)) if (has_en or not has_ae) else None,
                            auto_expand=bool(data.get("auto_expand", True)) if has_ae else None,
                        )
                        result = {
                            "ok": True,
                            "enabled": cfg["enabled"],
                            "auto_expand": cfg["auto_expand"],
                            "notch": build_notch_status(db, store.root),
                        }
                elif post and path == "/api/tab-bridge/snapshot" and not eff_secure:
                    result = tab_bridge.push_tab_snapshot(
                        db,
                        field(data, "grant_id", 120),
                        field(data, "token", 240),
                        data,
                    )
                else:
                    session = self.session(db)
                    if not post and path == "/api/state":
                        qs = parse_qs(parsed_url.query)
                        scope = str((qs.get("scope") or [""])[0]).strip().lower()
                        is_lite = str((qs.get("lite") or [""])[0]).lower() in ("1", "true", "yes")
                        if scope == "mobile":
                            result = mobile_snapshot(db, store.root)
                        else:
                            result = snapshot(db, store.root, local_desktop=eff_local_desktop, lite=is_lite)
                        result["devices"]=devices(db,session)
                        etag = '"' + hashlib.sha256(pack(result).encode("utf-8")).hexdigest()[:20] + '"'
                        headers["ETag"] = etag
                        if str(self.headers.get("If-None-Match") or "").strip() == etag:
                            self.reply(304, b"", headers=headers)
                            return
                    elif not post and path.startswith("/api/candidate/"):
                        cid = path.removeprefix("/api/candidate/").strip("/")
                        row_c = one(
                            db,
                            """SELECT c.*, COALESCE(s.name,w.name,sc.title,c.source) AS origin
                               FROM candidates c
                               LEFT JOIN sources s ON c.source=s.id
                               LEFT JOIN workflows w ON c.source='workflow:'||w.id
                               LEFT JOIN schedules sc ON c.source='schedule:'||sc.id
                               WHERE c.id=?""",
                            (cid,),
                        )
                        mode_r = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + cid,)).fetchone()
                        arch_r = db.execute("SELECT value FROM meta WHERE key=?", ("archive:candidate:" + cid,)).fetchone()
                        pin_r = db.execute("SELECT value FROM meta WHERE key=?", ("pin:candidate:" + cid,)).fetchone()
                        row_c["exec_mode"] = mode_r["value"] if mode_r else "full"
                        row_c["archived_at"] = int(arch_r["value"]) if arch_r and str(arch_r["value"]).isdigit() else 0
                        row_c["pinned_at"] = int(pin_r["value"]) if pin_r and str(pin_r["value"]).isdigit() else 0
                        result = row_c
                    elif not post and path == "/api/line/discover":
                        result = {"items": line_context.discover_external_projects(db, store_root=store.root)}
                    elif post and path == "/api/line/import":
                        imp = line_context.import_external_projects(db, data.get("items") or [])
                        result = {**imp, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/line/stop":
                        res = stop_line_tasks(db, str(data.get("line") or ""))
                        cancel_ids.extend(res.get("stopped_task_ids") or [])
                        result = {**res, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/line/delete":
                        rem = line_context.delete_line(db, str(data.get("line") or ""), force=bool(data.get("force", True)))
                        for tid in rem.get("stopped_task_ids") or []:
                            cancel_task_process(tid)
                        _safe_rmtree_under(store.root / "artifacts", store.root / "artifacts" / str(rem["deleted"]))
                        result = {**rem, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/item/delete":
                        rem = delete_item(db, str(data.get("kind") or ""), str(data.get("id") or ""))
                        for tid in rem.get("stopped_task_ids") or []:
                            cancel_task_process(tid)
                        for art_line, art_tid in rem.get("cleanup_artifacts") or []:
                            _safe_rmtree_under(store.root / "artifacts", store.root / "artifacts" / str(art_line) / str(art_tid))
                        result = {**rem, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/item/rename":
                        ren = rename_item(
                            db,
                            str(data.get("kind") or ""),
                            str(data.get("id") or ""),
                            str(data.get("title") if data.get("title") is not None else (data.get("name") or "")),
                        )
                        result = {**ren, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/pin":
                        pin_res = set_pinned(
                            db,
                            str(data.get("kind") or ""),
                            str(data.get("id") or ""),
                            bool(data.get("pinned", True)),
                        )
                        result = {**pin_res, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif not post and path == "/api/line/files":
                        qsp = parse_qs(parsed_url.query)
                        lid = (qsp.get("line") or [""])[0]
                        q_str = (qsp.get("q") or [""])[0]
                        try:
                            lim = int((qsp.get("limit") or ["24"])[0])
                        except ValueError:
                            lim = 24
                        result = line_context.list_line_files(db, lid, query=q_str, limit=lim, store_root=store.root)
                    elif not post and path == "/api/line/tree":
                        qsp = parse_qs(parsed_url.query)
                        lid = (qsp.get("line") or [""])[0]
                        rel_dir = (qsp.get("path") or [""])[0]
                        result = line_context.list_line_tree(
                            db, lid, rel_dir=rel_dir, store_root=store.root, include_abs=local_desktop
                        )
                    elif not post and path == "/api/line/file-preview":
                        qsp = parse_qs(parsed_url.query)
                        lid = (qsp.get("line") or [""])[0]
                        rel_path = (qsp.get("path") or [""])[0]
                        try:
                            ls_val = max(0, int((qsp.get("line_start") or ["0"])[0] or 0))
                        except ValueError:
                            ls_val = 0
                        try:
                            le_val = max(0, int((qsp.get("line_end") or ["0"])[0] or 0))
                        except ValueError:
                            le_val = 0
                        result = line_context.preview_line_file(
                            db,
                            lid,
                            rel_path=rel_path,
                            store_root=store.root,
                            include_abs=local_desktop,
                            line_start=ls_val,
                            line_end=le_val,
                        )
                    elif not post and path == "/api/line/file-raw":
                        qsp = parse_qs(parsed_url.query)
                        lid = (qsp.get("line") or [""])[0]
                        rel_path = (qsp.get("path") or [""])[0]
                        raw_bytes, mime, fname, force_att = line_context.load_line_file_raw(
                            db, lid, rel_path=rel_path, store_root=store.root
                        )
                        dl = force_att or str((qsp.get("download") or [""])[0]).lower() in ("1", "true", "yes")
                        raw_hdrs = {**headers}
                        if dl:
                            raw_hdrs["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(fname)}"
                            raw_hdrs["Content-Security-Policy"] = "sandbox"
                        elif mime.startswith("image/"):
                            raw_hdrs["Cache-Control"] = "private, max-age=300"
                        self.reply(200, raw_bytes, mime, headers=raw_hdrs)
                        return
                    elif post and path == "/api/line/open-local":
                        if not local_desktop:
                            raise Problem("仅本机桌面端支持直接调用系统应用打开", 403)
                        lid = str(data.get("line") or "").strip()
                        rel_path = str(data.get("path") or "").strip()
                        reveal = bool(data.get("reveal"))
                        result = line_context.open_line_local_entry(
                            db,
                            lid,
                            rel_path,
                            reveal=reveal,
                            store_root=store.root,
                        )
                    elif not post and path.startswith("/api/line/context/"):
                        lid = path.removeprefix("/api/line/context/").strip("/")
                        result = line_context.line_context_detail(db, lid, store_root=store.root)
                    elif not post and path == "/api/mcp/servers":
                        result = mcp_hub.list_servers(db, store.root, include_audit=True)
                    elif post and path == "/api/mcp/discover":
                        res = mcp_hub.discover_local_mcps(db, store.root)
                        result = {**res, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/mcp/save":
                        res = mcp_hub.save_server(db, store.root, data)
                        result = {**res, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/mcp/toggle":
                        res = mcp_hub.toggle_server(db, store.root, str(data.get("id") or ""), bool(data.get("enabled")))
                        result = {**res, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/mcp/delete":
                        res = mcp_hub.delete_server(db, store.root, str(data.get("id") or ""))
                        result = {**res, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/mcp/policy":
                        pol = mcp_hub.save_policy(db, data)
                        result = {"policy": pol, "mcp_hub": mcp_hub.list_servers(db, store.root, include_audit=True), "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif not post and path == "/api/skills":
                        qs = parse_qs(parsed_url.query)
                        result = skills.list_skills(
                            db,
                            scope=str((qs.get("scope") or [""])[0] or ""),
                            agent=str((qs.get("agent") or [""])[0] or ""),
                            query=str((qs.get("q") or [""])[0] or ""),
                        )
                    elif not post and path == "/api/skills/detail":
                        qs = parse_qs(parsed_url.query)
                        result = skills.get_skill_detail(db, str((qs.get("id") or [""])[0] or ""))
                    elif post and path == "/api/skills/create":
                        result = skills.create_skill(db, data)
                    elif post and path == "/api/skills/update":
                        result = skills.update_skill(db, data)
                    elif post and path == "/api/skills/toggle":
                        result = skills.toggle_skill(db, data)
                    elif post and path == "/api/skills/sync":
                        result = skills.sync_skill(db, data)
                    elif post and path == "/api/skills/sync-all":
                        result = skills.sync_all_skills(db, data)
                    elif post and path == "/api/skills/delete":
                        result = skills.delete_skill(db, data)
                    elif post and path == "/api/skills/recent":
                        result = {"recent": skills.record_recent_skills(db, data)}
                    elif not post and path == "/api/providers":
                        result = providers.list_providers(db, store.root)
                    elif not post and path == "/api/ui/prefs":
                        result = get_ui_prefs(db)
                    elif post and path == "/api/ui/prefs":
                        prefs = set_ui_prefs(db, data)
                        if data.get("light"):
                            result = {"ok": True, "ui_prefs": prefs}
                        else:
                            result = {"ui_prefs": prefs, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/providers/save":
                        prov = providers.save_provider(db, store.root, data)
                        result = {"providers": prov, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/providers/delete":
                        prov = providers.delete_provider_secret(db, store.root, str(data.get("id") or ""))
                        result = {"providers": prov, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/providers/cli":
                        prov = providers.save_cli_settings(db, store.root, data)
                        result = {"providers": prov, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/providers/routing":
                        prov = providers.save_routing_policy(db, store.root, data)
                        result = {"providers": prov, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/providers/routing/simulate":
                        from . import smart_routing
                        result = smart_routing.simulate_routing(
                            db,
                            store.root,
                            text=str(data.get("text") or ""),
                            policy_override=data.get("policy") if isinstance(data.get("policy"), dict) else None,
                            profile_id=str(data.get("profile_id") or ""),
                            line=str(data.get("line") or "personal"),
                            has_attachments=bool(data.get("has_attachments")),
                            task_mode=str(data.get("task_mode") or "full"),
                        )
                    elif not post and path == "/api/providers/agents/onboarding-kit":
                        qs = parse_qs(parsed_url.query)
                        host_hdr = str(self.headers.get("Host") or "127.0.0.1:8765").strip()
                        scheme_hdr = "https" if secure else "http"
                        rotate = (qs.get("rotate") or ["0"])[0] in ("1", "true")
                        result = custom_agents.issue_onboarding_kit(db, base_url=f"{scheme_hdr}://{host_hdr}", rotate=rotate)
                    elif post and path == "/api/onboarding":
                        ob = providers.update_onboarding_state(db, store.root, data, local_desktop=local_desktop)
                        result = {"onboarding": ob, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif not post and path == "/api/workflow/hub":
                        result = workflow_hub.get_workflow_hub(db, store.root, fast=False)
                    elif post and path == "/api/workflow/hub":
                        hub = workflow_hub.save_workflow_hub(db, store.root, data)
                        result = {
                            "ok": True,
                            "workflow_hub": hub,
                            "autopilot_digest": workflow_hub.get_autopilot_digest(db, store.root),
                            "providers": providers.list_providers(db, store.root),
                            "onboarding": providers.get_onboarding_state(db, store.root, local_desktop=local_desktop),
                        }
                    elif post and path == "/api/workflow/hub/autopilot":
                        mode = str(data.get("autopilot_mode") or data.get("mode") or "").strip().lower()
                        hub = workflow_hub.save_workflow_hub(db, store.root, {"autopilot_mode": mode})
                        result = {
                            "ok": True,
                            "workflow_hub": hub,
                            "autopilot_digest": workflow_hub.get_autopilot_digest(db, store.root),
                        }
                    elif post and path == "/api/workflow/hub/plan":
                        result = workflow_hub.plan_workflow_from_prompt(db, store.root, data)
                    elif post and path == "/api/workflow/hub/simulate":
                        result = workflow_hub.simulate_workflow_hub(db, store.root, data)
                    elif post and path == "/api/workflow/hub/discover/apply":
                        applied = workflow_hub.apply_discovered_ecosystem(db, store.root, data)
                        ob = providers.get_onboarding_state(db, store.root, local_desktop=local_desktop)
                        result = {
                            **applied,
                            "onboarding": ob,
                            "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)},
                        }
                    elif post and path == "/api/schedule/upgrade-workflow":
                        sid = str(data.get("id") or data.get("schedule_id") or "").strip()
                        wf = my_workflows.upgrade_schedule_to_workflow(db, sid)
                        result = {
                            "ok": True,
                            "workflow": wf,
                            "items": my_workflows.list_my_workflows(db),
                            "schedules": schedules.listing(db),
                        }
                    elif not post and path == "/api/my-workflows/registry":
                        result = {
                            "registry": my_workflows.get_node_registry(),
                            "templates": my_workflows.list_templates(),
                        }
                    elif not post and path == "/api/my-workflows":
                        qs = parse_qs(parsed_url.query)
                        q_line = str((qs.get("line") or [""])[0] or "")
                        result = {
                            "items": my_workflows.list_my_workflows(db, line=q_line or None),
                            "registry": my_workflows.get_node_registry(),
                            "templates": my_workflows.list_templates(),
                        }
                    elif post and path == "/api/my-workflows/save":
                        wf = my_workflows.save_my_workflow(db, data)
                        result = {"ok": True, "workflow": wf, "items": my_workflows.list_my_workflows(db), "schedules": schedules.listing(db)}
                    elif post and path == "/api/my-workflows/delete":
                        wid = str(data.get("id") or "").strip()
                        my_workflows.delete_my_workflow(db, wid)
                        result = {"ok": True, "id": wid, "items": my_workflows.list_my_workflows(db), "schedules": schedules.listing(db), "pending_workflow_gates": my_workflows.list_pending_workflow_gates(db)}
                    elif post and path == "/api/my-workflows/duplicate":
                        wid = str(data.get("id") or "").strip()
                        wf = my_workflows.duplicate_my_workflow(db, wid)
                        result = {"ok": True, "workflow": wf, "items": my_workflows.list_my_workflows(db), "schedules": schedules.listing(db)}
                    elif post and path == "/api/my-workflows/from-task":
                        tid = str(data.get("task_id") or data.get("id") or "").strip()
                        wf = my_workflows.create_workflow_from_task(db, tid)
                        result = {"ok": True, "workflow": wf, "items": my_workflows.list_my_workflows(db)}
                    elif post and path == "/api/my-workflows/plan":
                        result = my_workflows.plan_my_workflow(db, store.root, data)
                    elif post and path == "/api/my-workflows/run":
                        wid = str(data.get("id") or data.get("workflow_id") or "").strip()
                        run = my_workflows.start_workflow_run(db, store.root, wid, data)
                        result = {
                            "ok": True,
                            "run": run,
                            "workflow": my_workflows.get_my_workflow(db, wid),
                            "items": my_workflows.list_my_workflows(db),
                            "pending_workflow_gates": my_workflows.list_pending_workflow_gates(db),
                            "autopilot_digest": workflow_hub.get_autopilot_digest(db, store.root),
                        }
                    elif post and path == "/api/my-workflows/run/decide":
                        rid = str(data.get("run_id") or data.get("id") or "").strip()
                        run = my_workflows.decide_workflow_gate(db, store.root, rid, data)
                        result = {
                            "ok": True,
                            "run": run,
                            "workflow": my_workflows.get_my_workflow(db, run["workflow_id"]),
                            "items": my_workflows.list_my_workflows(db),
                            "pending_workflow_gates": my_workflows.list_pending_workflow_gates(db),
                            "autopilot_digest": workflow_hub.get_autopilot_digest(db, store.root),
                        }
                    elif not post and path == "/api/my-workflows/runs":
                        qs = parse_qs(parsed_url.query)
                        wid = str((qs.get("workflow_id") or [""])[0] or "")
                        result = {"runs": my_workflows.list_workflow_runs(db, workflow_id=wid, limit=20)}
                    elif not post and path.startswith("/api/my-workflows/"):
                        wid = path.removeprefix("/api/my-workflows/").strip("/")
                        result = {"workflow": my_workflows.get_my_workflow(db, wid)}
                    elif not post and path == "/api/terminal/info":
                        result = _terminal_info()
                    elif not post and path == "/api/office/skins":
                        result = {"office_skins": office_skins.list_skins(db)}
                    elif not post and path == "/api/artifacts":
                        qs = parse_qs(parsed_url.query)
                        q_line = str((qs.get("line") or [""])[0] or "")
                        q_str = str((qs.get("q") or [""])[0] or "")
                        result = {
                            "root_dir": str(artifacts.artifacts_root(store.root)) if local_desktop else "",
                            "items": artifacts.list_workspace_artifacts(
                                db, store.root, line=q_line, query=q_str, include_abs=local_desktop
                            ),
                        }
                    elif not post and path.startswith("/api/artifact/") and path.endswith("/preview"):
                        aid = path.removeprefix("/api/artifact/").removesuffix("/preview").strip("/")
                        result = artifacts.preview_artifact(db, store.root, aid, include_abs=local_desktop)
                    elif not post and path.startswith("/api/artifact/") and path.endswith("/raw"):
                        aid = path.removeprefix("/api/artifact/").removesuffix("/raw").strip("/")
                        raw_bytes, mime, fname, force_att = artifacts.load_raw_artifact(db, store.root, aid)
                        qs = parse_qs(parsed_url.query)
                        dl = force_att or str((qs.get("download") or [""])[0]).lower() in ("1", "true", "yes")
                        raw_hdrs = {**headers}
                        if dl:
                            raw_hdrs["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(fname)}"
                            raw_hdrs["Content-Security-Policy"] = "sandbox"
                        elif mime.startswith("image/"):
                            raw_hdrs["Cache-Control"] = "private, max-age=300"
                        self.reply(200, raw_bytes, mime, headers=raw_hdrs)
                        return
                    elif not post and path == "/api/im/feishu/status":
                        result = ceo_channels.feishu_auth_status(store.root)
                    elif post and path == "/api/im/feishu/auth":
                        result = ceo_channels.configure_feishu_auth(store.root, data)
                    elif post and path == "/api/ceo/channel-plan":
                        result = ceo_channels.plan_ceo_channels(
                            db,
                            store.root,
                            str(data.get("message") or ""),
                            default_line=str(data.get("line") or "personal"),
                        )
                    elif post and path == "/api/ceo/channel-apply":
                        result = ceo_channels.apply_ceo_channels(
                            db,
                            data.get("actions") or [],
                            default_line=str(data.get("line") or "personal"),
                        )
                    elif not post and path == "/api/agent/status":
                        result = agent_core.agent_status(db, store.root)
                    elif not post and path == "/api/agent/threads":
                        result = {"threads": agent_core.list_threads(db), "status": agent_core.agent_status(db, store.root)}
                    elif not post and path.startswith("/api/agent/thread/"):
                        result = agent_core.get_thread(db, path.split("/")[-1])
                    elif post and path == "/api/agent/thread":
                        if data.get("ensure"):
                            thread = agent_core.ensure_thread(db, line=str(data.get("line") or ""), store_root=store.root)
                        else:
                            thread = agent_core.create_thread(
                                db,
                                line=str(data.get("line") or ""),
                                title=str(data.get("title") or "新会话"),
                                model=data.get("model"),
                                store_root=store.root,
                            )
                        result = {"thread": thread, "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}}
                    elif post and path == "/api/agent/thread/exec":
                        thread = agent_core.save_thread_exec(
                            db,
                            str(data.get("thread_id") or ""),
                            str(data.get("agent") or ""),
                            data.get("model_params") if isinstance(data.get("model_params"), dict) else {},
                            model=str(data.get("model") or "").strip() or None,
                        )
                        result = {"thread": thread}
                    elif post and path == "/api/device/pair":
                        code=uid()
                        db.execute("INSERT INTO meta VALUES(?,?)",("pair:"+digest(code),now()+900))
                        term = _terminal_info(data_root=store.root)
                        result={"code":code,"terminal":term,"app_pair_uri":_build_app_pair_uri(code, term)}
                    elif post and path == "/api/device/revoke":
                        db.execute("DELETE FROM sessions WHERE id=? AND token!=?",(data["id"],session))
                        result={}
                    elif post and path == "/api/device/cleanup":
                        cur_ts = now()
                        cur_del = db.execute(
                            "DELETE FROM sessions WHERE until<=? OR (token!=? AND name IN ('本机桌面', '桌面浏览器'))",
                            (cur_ts, session),
                        )
                        result = {"removed": int(cur_del.rowcount or 0), "devices": devices(db, session)}
                    elif post and path == "/api/office/upload":
                        result = uploads.save_upload(db, store.root, data)
                    elif post and path == "/api/artifact/upload":
                        tid = field(data, "task", 120)
                        fname = field(data, "filename", 200)
                        raw_b64 = str(data.get("data_base64") or "").strip()
                        if raw_b64.lower().startswith("data:") and "," in raw_b64:
                            raw_b64 = raw_b64.split(",", 1)[1].strip()
                        if not raw_b64:
                            raise Problem("请提供文件内容")
                        try:
                            raw_bytes = base64.b64decode(raw_b64, validate=True)
                        except (ValueError, binascii.Error):
                            raise Problem("文件编码无效")
                        result = artifacts.save_user_artifact(db, store.root, tid, fname, raw_bytes, include_abs=local_desktop)
                    elif post and path == "/api/artifact/delete":
                        result = artifacts.delete_artifact(db, store.root, str(data.get("id") or ""))
                    elif not post and path.startswith("/api/goal/"):
                        gid = path.removeprefix("/api/goal/").strip("/")
                        result = goals_plans.get_goal_detail(db, gid)
                    elif not post and path.startswith("/api/task/") and path.endswith("/artifacts"):
                        tid = path.removeprefix("/api/task/").removesuffix("/artifacts").strip("/")
                        t_row = one(db, "SELECT id,line FROM tasks WHERE id=?", (tid,))
                        result = {
                            "workspace_dir": str(artifacts.task_workspace(store.root, t_row["line"], tid, create=False)) if local_desktop else "",
                            "items": artifacts.list_task_artifacts(db, store.root, tid, include_abs=local_desktop),
                        }
                    elif not post and path.startswith("/api/task/") and path.endswith("/changes"):
                        tid = path.removeprefix("/api/task/").removesuffix("/changes").strip("/")
                        one(db, "SELECT id FROM tasks WHERE id=?", (tid,))
                        qs = parse_qs(parsed_url.query)
                        round_q = str((qs.get("round") or [""])[0] or "").strip()
                        result = code_changes.get_task_change_review(
                            db,
                            tid,
                            round_param=round_q,
                            local_desktop=local_desktop,
                        )
                    elif not post and path.startswith("/api/task/"):
                        tid = path.split("/")[-1]
                        result = one(db,"SELECT t.*,c.title,c.body,c.criteria,c.flow,c.agent,c.reviewer FROM tasks t JOIN candidates c ON t.id=c.id WHERE t.id=?",(tid,))
                        from .learning import compare
                        result["comparison"] = compare(db,tid)
                        result["feedback"] = next(iter(rows(db,"SELECT * FROM feedback WHERE task=?",(tid,))),None)
                        result["steps"] = rows(db,"SELECT * FROM steps WHERE task=? ORDER BY stage",(tid,))
                        ev_rows = rows(db,"SELECT id,kind,body,created FROM events WHERE task=? AND kind NOT IN ('turn_user','turn_assistant') ORDER BY id DESC",(tid,))
                        ev_att_map = uploads.message_attachments_map(db, "event_attachments", [r["id"] for r in ev_rows if r.get("kind") == "material"])
                        for ev_r in ev_rows:
                            atts_for_ev = ev_att_map.get(str(ev_r["id"]))
                            if atts_for_ev:
                                ev_r["attachments"] = atts_for_ev
                        result["events"] = ev_rows
                        result["release"] = next(iter(rows(db,"SELECT r.state,r.receipt,g.name AS destination FROM releases r JOIN targets g ON r.target=g.id WHERE r.task=?",(tid,))),None)
                        result["delivery"] = next(iter(rows(db,"SELECT * FROM deliveries WHERE task=?",(tid,))),None)
                        result["attachments"] = uploads.attachments_map(db).get(tid, [])
                        result["artifacts"] = artifacts.list_task_artifacts(db, store.root, tid, include_abs=local_desktop)
                        result["turn_changes"] = code_changes.list_task_turn_changes(db, tid)
                        result["workspace_dir"] = str(artifacts.task_workspace(store.root, result["line"], tid, create=False)) if local_desktop else ""
                        result["context_card"] = collab.get_context_card(db, tid)
                        result["collab_links"] = collab.task_links_for(db, tid)
                        mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
                        result["exec_mode"] = mode_row["value"] if mode_row else "full"
                        result["model_params"] = task_params_map(db).get(tid, {})
                        result["phases"] = task_phases(db, tid, result["flow"])
                        result["turns"] = task_turns(db, tid, task_row=result, candidate_row=result)
                        fork_row = db.execute("SELECT value FROM meta WHERE key=?", ("fork_origin:" + tid,)).fetchone()
                        if fork_row and fork_row["value"]:
                            try:
                                fo = json.loads(fork_row["value"])
                                result["fork_origin"] = fo if isinstance(fo, dict) else None
                            except (ValueError, TypeError):
                                result["fork_origin"] = None
                        else:
                            result["fork_origin"] = None
                        tinfo = resolve_task_titles(db, [result]).get(tid)
                        if tinfo:
                            result["title"] = tinfo["session_title"]
                            result["current_title"] = tinfo["current_title"]
                        else:
                            result["current_title"] = result.get("title") or ""
                        arch_row = db.execute("SELECT value FROM meta WHERE key=?", ("archive:task:" + tid,)).fetchone()
                        result["archived_at"] = int(arch_row["value"]) if arch_row and str(arch_row["value"]).isdigit() else 0
                        pin_row = db.execute("SELECT value FROM meta WHERE key=?", ("pin:task:" + tid,)).fetchone()
                        result["pinned_at"] = int(pin_row["value"]) if pin_row and str(pin_row["value"]).isdigit() else 0
                        ack_row = db.execute("SELECT value FROM meta WHERE key=?", ("ack:task:" + tid,)).fetchone()
                        meta_ack = int(ack_row["value"]) if ack_row and str(ack_row["value"]).isdigit() else 0
                        fb_ack = int(result["feedback"]["updated"]) if result.get("feedback") and result["feedback"].get("updated") else 0
                        result["acked_at"] = max(meta_ack, fb_ack)
                        run_started_ts = run_started_map(db, [result]).get(tid, 0)
                        result["run_started_at"] = run_started_ts
                        live_act = get_live_activity(tid) if result.get("status") == "running" else None
                        if live_act and run_started_ts > 0:
                            live_act = {
                                **live_act,
                                "started_at": run_started_ts,
                                "elapsed_seconds": max(0, now() - run_started_ts),
                            }
                        result["live_activity"] = live_act
                        result["schedules"] = schedules.for_session(db, "task", tid)
                        result["plan"] = goals_plans.get_task_plan(db, tid)
                        result["todolist"] = task_todolist.get_todolist(db, tid)
                        result["queued_messages"] = task_queue.list_queue(db, tid)
                        result["pending_question"] = task_queue.get_pending_question(db, tid)
                        result["context_meter"] = handoff.estimate_context_meter(
                            db,
                            tid,
                            candidate_row=result,
                            turns=result.get("turns"),
                            agent=result.get("agent"),
                            model_params=result.get("model_params"),
                        )
                        result["followup_hint"] = (
                            followup_hints.get_task_followup_hint(
                                db,
                                store.root,
                                tid,
                                task_row=result,
                                turns=result.get("turns"),
                                delivery=result.get("delivery"),
                                turn_changes=result.get("turn_changes"),
                                artifacts=result.get("artifacts"),
                            )
                            if result.get("status") == "done"
                            else None
                        )
                    elif not post and path == "/api/usage/summary":
                        qs = parse_qs(parsed_url.query)
                        days = int((qs.get("days") or ["30"])[0] or 30)
                        q_line = str((qs.get("line") or [""])[0] or "") or None
                        result = usage.usage_summary(db, days=days, line=q_line)
                    elif not post and path == "/api/debug/pipeline":
                        from . import perf_trace
                        qs = parse_qs(parsed_url.query)
                        lim = int((qs.get("limit") or ["30"])[0] or 30)
                        q_line = str((qs.get("line") or [""])[0] or "") or None
                        q_flow = str((qs.get("flow") or [""])[0] or "") or None
                        q_status = str((qs.get("status") or [""])[0] or "") or None
                        result = perf_trace.get_pipeline_overview(db, limit=lim, line=q_line, flow=q_flow, status=q_status)
                    elif not post and path.startswith("/api/debug/task/"):
                        from . import perf_trace
                        tid = path.removeprefix("/api/debug/task/").strip("/")
                        result = perf_trace.get_task_debug_report(db, tid)
                    elif not post and path == "/api/tab-bridge/grants":
                        qs = parse_qs(parsed_url.query)
                        q_line = str((qs.get("line") or [""])[0] or "") or None
                        result = {"grants": tab_bridge.list_grants(db, line=q_line, include_revoked=True)}
                    elif not post and path == "/api/ssh/nodes":
                        qs = parse_qs(parsed_url.query)
                        q_line = str((qs.get("line") or [""])[0] or "") or None
                        result = {"ssh_nodes": ssh_nodes.list_nodes(db, line=q_line)}
                    elif not post and path == "/api/remote/relay":
                        result = {"remote_relay": relay_push.get_relay_config(db)}
                    elif not post and path == "/api/update/download/status":
                        result = app_update.DOWNLOAD_MANAGER.status()
                    elif post and path == "/api/update/prefs":
                        app_update.save_update_prefs(db, data)
                        result = {"ok": True, **app_update.get_update_status(db)}
                    elif post and path == "/api/update/dismiss":
                        app_update.dismiss_update(db, str(data.get("version") or ""))
                        result = {"ok": True, **app_update.get_update_status(db)}
                    elif post and path == "/api/update/download":
                        if not eff_local_desktop:
                            raise Problem("远端设备请使用高速镜像链接直接下载安装包", 403)
                        upd_cur = app_update.get_update_status(db)
                        assets_list = upd_cur.get("assets") or []
                        req_name = str(data.get("asset_name") or "").strip()
                        picked = (next((a for a in assets_list if a.get("name") == req_name), None) if req_name else None) or upd_cur.get("recommended_asset")
                        target_url = str(data.get("url") or (picked or {}).get("url") or "").strip()
                        target_name = str(data.get("filename") or (picked or {}).get("name") or "").strip()
                        target_sha = str(data.get("sha256") or (picked or {}).get("sha256") or "").strip()
                        mirror_id = str(data.get("mirror_id") or (upd_cur.get("prefs") or {}).get("preferred_mirror") or "auto").strip()
                        custom_m = str(data.get("custom_mirror") if "custom_mirror" in data else (upd_cur.get("prefs") or {}).get("custom_mirror") or "").strip()
                        if custom_m:
                            custom_m = app_update._validate_mirror_prefix(custom_m)
                        dl_state = app_update.DOWNLOAD_MANAGER.start_download(
                            target_url,
                            target_name,
                            expected_sha256=target_sha,
                            mirror_id=mirror_id,
                            custom_mirror=custom_m,
                        )
                        result = {"ok": True, "download": dl_state}
                    elif post and path == "/api/update/download/cancel":
                        result = {"ok": True, "download": app_update.DOWNLOAD_MANAGER.cancel()}
                    elif post and path == "/api/update/open-installer":
                        if not eff_local_desktop:
                            raise Problem("仅限本机桌面端打开已下载安装包", 403)
                        cur_dl = app_update.DOWNLOAD_MANAGER.status()
                        target_path = str(data.get("path") or cur_dl.get("file_path") or "")
                        result = app_update.open_downloaded_installer(target_path, reveal=bool(data.get("reveal")))
                    elif not post and path == "/api/mobile/relay":
                        result = {"relay": relay_client.format_relay_ui_status(relay_client.get_relay_tunnel_status(store.root))}
                    elif post and path == "/api/mobile/relay":
                        try:
                            en = data.get("enabled") if "enabled" in data else None
                            r_url = data.get("relay_base_url") if "relay_base_url" in data else None
                            rel_stat = relay_client.update_relay_tunnel_config(
                                store.root,
                                enabled=bool(en) if en is not None else None,
                                relay_base_url=str(r_url) if r_url is not None else None,
                            )
                        except ValueError as exc:
                            raise Problem(str(exc), 400)
                        result = {"relay": relay_client.format_relay_ui_status(rel_stat), "terminal": _terminal_info(data_root=store.root)}
                    elif post and path == "/api/logout":
                        db.execute("DELETE FROM sessions WHERE token=?", (session,))
                        headers["Set-Cookie"]="apliot=; Path=/; Max-Age=0; SameSite=Strict; HttpOnly"
                        result = {}
                    elif post:
                        result = mutate(db,path,data,store_root=store.root)
                        if isinstance(result, dict) and result.get("cancel_ids"):
                            cancel_ids.extend(result.pop("cancel_ids") or [])
                        if path == "/api/task/action" and data.get("action") in ("pause", "stop"):
                            tid = str(data.get("id") or "").strip()
                            if tid:
                                cancel_ids.append(tid)
                    else:
                        raise Problem("页面不存在",404)
            for tid in cancel_ids:
                if tid:
                    cancel_task_process(tid)
                    if isinstance(result, dict) and result.get("interrupted"):
                        from . import stream_bus
                        stream_bus.start_stage(tid, phase="重新执行")
            if post and (
                path in (
                    "/api/candidate/run", "/api/confirm", "/api/task/followup",
                    "/api/task/action", "/api/task/plan/confirm", "/api/task/question/answer",
                    "/api/goal/launch", "/api/goal/action", "/api/my-workflows/run",
                    "/api/my-workflows/run/decide", "/api/collab/synthesize",
                )
                or path.startswith("/in/")
            ):
                wake_workers()
            self.reply(200,result,headers=headers)

        def safe(self,post):
            try:
                self.dispatch(post)
            except Problem as exc:
                self.reply(exc.status,{"error":str(exc)})
            except (ValueError,KeyError,TypeError) as exc:
                self.reply(400,{"error":"请求参数不完整或格式错误"})
            except Exception as exc:
                import sqlite3
                if isinstance(exc,sqlite3.IntegrityError):
                    self.reply(409,{"error":"关联对象不存在或名称重复"})
                elif not isinstance(exc,(BrokenPipeError,ConnectionResetError)):
                    print("请求失败",type(exc).__name__,flush=True)
                    self.reply(500,{"error":"服务暂时无法完成请求"})

        def do_OPTIONS(self):
            eff_secure, eff_local_desktop = self._req_flags()
            origin = str(self.headers.get("Origin") or "").strip()
            path = urlsplit(self.path).path
            peer_host = str((self.client_address or ("", 0))[0] or "")
            if eff_local_desktop and not eff_secure and peer_host in ("127.0.0.1", "::1", "localhost") and path == "/api/browser/ext/pair" and origin.startswith("chrome-extension://"):
                self.send_response(204)
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Vary", "Origin")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_HEAD(self):
            try:
                parsed_url = urlsplit(self.path)
                path = parsed_url.path
                if path.startswith("/api/office/upload/"):
                    aid = path.removeprefix("/api/office/upload/")
                    qs = parse_qs(parsed_url.query)
                    want_poster = (qs.get("poster") or [""])[0] == "1"
                    with store.read() as db:
                        self.session(db)
                        file_path, mime, meta = uploads.load_upload_path(db, store.root, aid, poster=want_poster)
                    self._serve_upload_range(file_path, mime, meta, head_only=True, is_poster=want_poster)
                    return
                self.send_response(405)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except Problem as exc:
                self.send_response(exc.status)
                self.send_header("Content-Length", "0")
                self.end_headers()
            except Exception:
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()

        def do_GET(self):
            self.safe(False)

        def do_POST(self):
            self.safe(True)
    return Handler
