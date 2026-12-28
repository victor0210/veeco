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
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from . import acceptance, send_receipts
from . import (agent_core, agent_quota, agy_core, app_update, artifacts, bot_hub, browser_auth, browser_pool, ceo_channels, chat_search, code_changes, collab, custom_agents, desktop, device_identity, ext_bridge,
               feishu_kb, feishu_proxy, followup_hints, goal_chat_progress, goals_plans, handoff, html_preview, knowledge, lan_tls, line_context, line_routing, mcp_hub, mcp_server, my_workflows, office, office_skins, p2p_tunnel, peers, platform_os, providers, relay_client, relay_push,
               remote_screen, schedules, secretary_autonomy, secretary_graph, secretary_prep, secretary_store, bot_group, session_scope, skills, ssh_nodes, tab_bridge, task_queue, task_todolist, team, team_client, uploads, usage,
               work_tracks, workflow_hub, workflows, ws_proto)
from .application.im import weekly
from .bot_avatar_assets import CLOSEUP_ASSET_PATHS
from .agents import (available, cancel_and_reset_interrupted, cancel_task_process, computer_use_capabilities, get_live_activity, live_activity_brief,
                     live_activity_version,
                     validate_computer_use_assignment, wake_workers)
from .grok import routines
from . import composer_models, daemons, task_background, task_titles
from .store import (AGENTS,CATALOG,FLOWS,Problem,ack_map,ack_tasks,archive_map,confirm,continue_task,create_candidate,delete_item,digest,event,field,fork_task,get_browser_slot_scope,get_last_exec_global,infer_flow,ingest,
                    is_valid_agent_spec,line_last_exec_map,meta_prefix_rows,now,one,pack,pin_map,rename_item,resolve_task_titles,rows,run_started_map,save_line_last_exec,save_task_params,set_archived,set_browser_slot_scope,set_pinned,stop_line_tasks,task_action,task_params_map,task_phases,task_turns,uid)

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
        out = {k: dict(v) for k, v in _SUBSYSTEM_HEALTH.items()}
    try:
        p2p_st = p2p_tunnel.MANAGER.get_health_status()
        out["p2p_tunnel"] = {
            "status": str(p2p_st.get("status") or "idle"),
            "detail": str(p2p_st.get("detail") or ""),
            "updated": int(time.time()),
        }
    except Exception:
        pass
    return out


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


_BUILTIN_RELAY_NODE_PATH_RE = re.compile(r"^/t/[A-Za-z0-9_-]{16,64}/?$")


def _is_invalid_builtin_relay_url(raw_url: str) -> bool:
    """Return True when *raw_url* targets the built-in relay origin without a valid /t/<node_id> path."""
    cleaned = str(raw_url or "").strip()
    if not cleaned:
        return False
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return False
    if not relay_client.relay_region(cleaned):
        return False
    if (parts.scheme or "").lower() != "https":
        return True
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        return True
    return _BUILTIN_RELAY_NODE_PATH_RE.match(parts.path or "") is None


def _terminal_info(*, agents=None, cu_enabled=None, data_root=None):
    host = socket.gethostname().removesuffix(".local")
    lan_ip = _detect_lan_ip()
    default_lan_url = f"https://{lan_ip}:8766" if lan_ip else ""
    lan_url = _LAN_STATUS["url"] or default_lan_url
    runtime_root = Path(data_root) if data_root is not None else (Path(__file__).resolve().parent.parent / ".runtime")
    ident = device_identity.get_device_identity(runtime_root)
    remote_url = str(os.getenv("APLIOT_REMOTE_URL") or "").strip().rstrip("/")
    tailscale_url = str(os.getenv("APLIOT_TAILSCALE_URL") or "").strip().rstrip("/")
    explicit_env_remote = ""
    for cand in (remote_url, tailscale_url):
        if cand and not _is_invalid_builtin_relay_url(cand):
            explicit_env_remote = cand
            break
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
                    if val and not _is_invalid_builtin_relay_url(val):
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
        "device_id": ident["device_id"],
        "device_name": ident["display_name"],
        "hostname": ident["display_name"] or host,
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
        "relay_region": relay_client.relay_region(relay_status.get("relay_base_url") or ""),
        "remote_region": relay_client.relay_region(effective_remote),
        "relay_enabled": bool(relay_status.get("enabled")),
        "relay_connected": bool(relay_status.get("connected")),
        "relay_base_url": str(relay_status.get("custom_relay_url") or ""),
        "relay_url": relay_pub,
        "relay_error": relay_client.format_relay_ui_status(relay_status)["last_error"],
        "local_url": "http://127.0.0.1:8765",
    }


def _build_app_pair_uri(code: str, terminal: dict) -> str:
    params: list[tuple[str, str]] = [("code", str(code or "").strip())]
    dev_id = str(terminal.get("device_id") or "").strip()
    host = str(terminal.get("device_name") or terminal.get("hostname") or "").strip()
    lan_url = str(terminal.get("lan_url") or "").strip().rstrip("/")
    ts_url = str(terminal.get("tailscale_url") or "").strip().rstrip("/")
    if _is_invalid_builtin_relay_url(ts_url):
        ts_url = ""
    fp = str(terminal.get("lan_cert_sha256") or "").strip().lower()
    if dev_id:
        params.append(("id", dev_id[:48]))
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


def snapshot(db, store_root=None, *, local_desktop: bool = False, lite: bool = False, background=None):
    att_map = uploads.attachments_map(db)
    arch = archive_map(db)
    pins = pin_map(db)
    acks = ack_map(db)
    art_counts = artifacts.artifacts_count_map(db)
    col = collab.snapshot_collab(db)
    mode_map = {r["key"].split(":", 1)[1]: r["value"] for r in meta_prefix_rows(db, "task_mode:")}
    routing_map = line_routing.routing_decisions_map(db)
    params_map = task_params_map(db)
    phases_map = {}
    for r in meta_prefix_rows(db, "task_phases:"):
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
    steer_map = task_queue.list_steer_map(db)
    questions_map = task_queue.pending_questions_map(db)
    tracks_map = work_tracks.tracks_summary_map(db)
    peer_inq_map = team.active_task_inquiries_map(db)
    takeover_map: dict[str, dict] = {}
    for tr in meta_prefix_rows(db, "takeover:"):
        tid_k = str(tr["key"] or "").split(":", 1)[-1]
        if not tid_k:
            continue
        try:
            parsed_to = json.loads(tr["value"] or "{}")
            if isinstance(parsed_to, dict) and parsed_to.get("slot"):
                takeover_map[tid_k] = {
                    "slot": str(parsed_to.get("slot") or "").strip().lower(),
                    "blocked_url": str(parsed_to.get("blocked_url") or ""),
                    "blocked_at": int(parsed_to.get("blocked_at") or 0),
                    "reason": str(parsed_to.get("reason") or "")[:300],
                    **({"local_browser_domain": str(parsed_to["local_browser_domain"])} if parsed_to.get("local_browser_domain") else {}),
                    **({"local_browser_name": str(parsed_to["local_browser_name"])} if parsed_to.get("local_browser_name") else {}),
                }
        except (ValueError, TypeError):
            continue
    cand_rows = rows(db,"SELECT c.*,COALESCE(s.name,w.name,sc.title,c.source) AS origin FROM candidates c LEFT JOIN sources s ON c.source=s.id LEFT JOIN workflows w ON c.source='workflow:'||w.id LEFT JOIN schedules sc ON c.source='schedule:'||sc.id WHERE c.status='pending' ORDER BY c.created DESC,c.rowid DESC")
    bot_ownership = bot_group.collect_bot_source_ownership(db)
    raw_task_owners = bot_ownership.get("raw_task_owners") or {}
    eff_task_owners = bot_ownership.get("effective_task_owners") or {}
    bot_member_names = bot_ownership.get("member_names") or {}
    for c in cand_rows:
        c["attachments"] = att_map.get(c["id"], [])
        c["exec_mode"] = mode_map.get(c["id"], "full")
        c["model_params"] = params_map.get(c["id"], {})
        c["archived_at"] = arch.get(("candidate", c["id"]), 0)
        c["pinned_at"] = pins.get(("candidate", c["id"]), 0)
        eff_cb = eff_task_owners.get(c["id"], "master")
        c["owner_bot_id"] = raw_task_owners.get(c["id"], "")
        c["effective_owner_bot_id"] = eff_cb
        c["owner_bot_name"] = bot_member_names.get(eff_cb, "")
        if c["id"] in routing_map:
            c["line_routing"] = routing_map[c["id"]]
    task_rows = rows(db,"""SELECT t.rowid AS seq,t.id,t.status,t.stage,t.tries,t.revision,t.priority,t.created,t.updated,t.line,t.reason,t.wake,
                        (SELECT e.body FROM events e WHERE e.task=t.id AND e.kind='start' ORDER BY e.id DESC LIMIT 1) AS last_start,
                        COALESCE((SELECT s.agent FROM steps s WHERE s.task=t.id
                                  ORDER BY CASE WHEN s.stage = (SELECT MAX(s2.stage) FROM steps s2 WHERE s2.task=s.task)
                                                     AND (SELECT count(*) FROM steps s3 WHERE s3.task=s.task) > 1
                                                THEN 0 ELSE 1 END DESC, s.stage DESC LIMIT 1), '') AS delivery_agent,
                        (SELECT substr(d.body, 1, 500) FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivery_excerpt,
                        (SELECT substr(d.body, 1, 1600) FROM deliveries d WHERE d.task=t.id LIMIT 1) AS _delivery_head,
                        (SELECT d.created FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivered_at,
                        substr(c.body, 1, 400) AS body_excerpt,
                        c.title,c.criteria,c.flow,c.goal,c.agent,c.reviewer,COALESCE(c.target, '') AS target FROM tasks t JOIN candidates c ON c.id=t.id
                        ORDER BY t.priority DESC,t.created DESC,t.rowid DESC""")
    changes_count_map = {
        str(r["task"]): int(r["fc"] or 0)
        for r in rows(db, "SELECT task, MAX(files_count) AS fc FROM task_turn_changes GROUP BY task")
    }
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
        t["changed_files_count"] = changes_count_map.get(t["id"], 0)
        t["has_target"] = bool(str(t.pop("target", "") or "").strip())
        deliv_head = str(t.pop("_delivery_head", "") or "")
        t["semantic_kind"] = bot_hub.classify_task_semantic_kind(
            str(t.get("flow") or ""),
            changed_files_count=t["changed_files_count"],
            artifacts_count=t["artifacts_count"],
            has_target=t["has_target"],
            title=str(t.get("title") or ""),
            body=str(t.get("body_excerpt") or ""),
        )
        if t["status"] == "done" and deliv_head:
            t["delivery_summary"] = bot_hub.extract_task_inline_summary(deliv_head)
        else:
            t["delivery_summary"] = None
        if t["id"] in routing_map:
            t["line_routing"] = routing_map[t["id"]]
        t["collab_count"] = col["counts"].get(t["id"], 0)
        eff_tb = eff_task_owners.get(t["id"], "master")
        t["owner_bot_id"] = raw_task_owners.get(t["id"], "")
        t["effective_owner_bot_id"] = eff_tb
        t["owner_bot_name"] = bot_member_names.get(eff_tb, "")
        t["archived_at"] = arch.get(("task", t["id"]), 0)
        t["pinned_at"] = pins.get(("task", t["id"]), 0)
        t["acked_at"] = acks.get(t["id"], 0)
        t["queued_messages"] = queues_map.get(t["id"], [])
        if t["id"] in steer_map:
            t["steer_feedback"] = steer_map[t["id"]]
        t["pending_question"] = questions_map.get(t["id"])
        t["track"] = tracks_map.get(("task", t["id"]))
        if t["id"] in peer_inq_map:
            t["peer_inquiry"] = peer_inq_map[t["id"]]
        t["takeover"] = takeover_map.get(t["id"]) if t["status"] == "blocked" else None
        t["run_started_at"] = run_start_map.get(t["id"], 0)
        if t["status"] == "running":
            summary, seq = live_activity_brief(t["id"])
            t["live_summary"] = summary
            t["live_seq"] = seq
        else:
            t["live_summary"] = ""
            t["live_seq"] = 0
    if background is None:
        background = task_background.activity_map(db, store_root)
    task_background.attach(task_rows, background)
    daemon_map = daemons.summary_by_task(db)
    daemons.attach(task_rows, daemon_map)
    task_titles.attach_display_titles(db, (*cand_rows, *task_rows))
    ctx_map = line_context.all_line_contexts(db, store_root=store_root)
    last_exec_map = line_last_exec_map(db, params_map=params_map)
    line_rows = [
        {**l, "pinned_at": pins.get(("line", l["id"]), 0), "context": ctx_map.get(l["id"], line_context.empty_context(l["id"], store_root=store_root)), "last_exec": last_exec_map.get(l["id"])}
        for l in rows(db, "SELECT * FROM lines ORDER BY name")
    ]
    prov_state = providers.list_providers(db, store_root)
    avail_agents = sorted(available())
    bp_root = browser_pool.pool_root_for_store(store_root)
    bp_summary = browser_pool.fast_slots_summary(root=bp_root)
    if isinstance(bp_summary, dict):
        bp_summary = {**bp_summary, "slot_scope": get_browser_slot_scope(db)}
    cu_caps = computer_use_capabilities(browser_pool_summary=bp_summary)
    out = {
        "weekly_packets":rows(db,"SELECT p.candidate,p.week,p.included,p.skipped,p.start,p.cutoff,b.workflow FROM weekly_packets p JOIN weekly_bindings b ON b.source=p.source WHERE p.candidate IS NOT NULL"),
        "workflows":workflows.listing(db),
        "schedules":schedules.listing(db),
        "knowledge_sources":knowledge.listing(db),
        "knowledge_bindings":knowledge.list_all_bindings(db),
        "lines":line_rows,
        "line_last_exec":last_exec_map,
        "project_model_rules": composer_models.all_project_rules(db),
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
        "notes":rows(db,"SELECT id,line,substr(body,1,200) AS body,created FROM notes ORDER BY created DESC LIMIT 120") if lite else rows(db,"SELECT * FROM notes ORDER BY created DESC"),
        "shared":[CATALOG[k["key"].split(":")[-1]] for k in meta_prefix_rows(db, "shared:", columns="key")],
        "grok_lines":list(routines()),
        "targets":rows(db,"SELECT id,line,name,kind FROM targets"),"agents":avail_agents,
        "computer_use":cu_caps,"flows":FLOWS,
        "browser_pool":bp_summary,
        "agent_core":agent_core.agent_status(db, store_root, prov_state=prov_state),
        "agent_threads":[{**th, "track": tracks_map.get(("thread", th["id"]))} for th in agent_core.list_threads(db)],
        "work_tracks_radar": work_tracks.get_radar_status(db),
        "agent_proposals":mcp_server.list_proposals(db),
        "mcp_hub":mcp_hub.list_servers(db, store_root, include_audit=not lite),
        "providers":prov_state,
        "workflow_hub":workflow_hub.get_workflow_hub(db, store_root, fast=True, prov_state=prov_state),
        "autopilot_digest":workflow_hub.get_autopilot_digest(db, store_root),
        "my_workflows":my_workflows.list_my_workflows(db),
        "pending_workflow_gates":my_workflows.list_pending_workflow_gates(db),
        "onboarding":providers.get_onboarding_state(db, store_root, local_desktop=local_desktop, prov_state=prov_state),
        "subsystem_health":get_subsystem_health(),
        "notch_pet":get_notch_config(db),
        "notch_seen":{k:str(v.get("sig") or "") for k,v in get_notch_seen_map(db).items()},
        "ui_prefs":get_ui_prefs(db),
        "office_layouts":office.listing(db),
        "usage_summary":usage.usage_summary(db, days=30),
        "agent_quotas":agent_quota.get_agent_quotas(db, store_root),
        "tab_grants":tab_bridge.list_grants(db),
        "ssh_nodes":ssh_nodes.list_nodes(db),
        "remote_relay":relay_push.get_relay_config(db),
        "team":team.snapshot_summary(db),
        "bot":bot_hub.snapshot_summary(db),
        "remote_screen_sessions":remote_screen.MANAGER.list_sessions(),
        "platform_os":platform_os.platform_capabilities(),
        "peers":peers.list_peers(db),
        "terminal":_terminal_info(agents=avail_agents, cu_enabled=bool(cu_caps.get("enabled")), data_root=store_root),
    }
    if lite:
        out["_lite"] = True
    else:
        out["my_workflow_registry"] = my_workflows.get_node_registry()
        out["my_workflow_templates"] = my_workflows.list_templates()
        out["office_skins"] = office_skins.list_skins(db)
    return out


_MOBILE_CAND_BODY_LIMIT = 2400


def mobile_snapshot(db, store_root=None, *, lite: bool = False, background=None) -> dict:
    """Compact state payload tailored for native mobile clients (10x smaller & faster)."""
    arch = archive_map(db)
    pins = pin_map(db)
    acks = ack_map(db)
    art_counts = artifacts.artifacts_count_map(db)
    mode_map = {
        r["key"].split(":", 1)[1]: r["value"]
        for r in meta_prefix_rows(db, "task_mode:")
    }
    turn_counts = {
        r["task"]: int(r["cnt"] or 0)
        for r in rows(db, "SELECT task, count(*) AS cnt FROM events WHERE kind='turn_user' GROUP BY task")
    }
    plan_map = goals_plans.task_plans_map(db)
    queues_map = task_queue.list_queues_map(db)
    steer_map = task_queue.list_steer_map(db)
    questions_map = task_queue.pending_questions_map(db)
    tracks_map = work_tracks.tracks_summary_map(db)
    peer_inq_map = team.active_task_inquiries_map(db)
    takeover_map: dict[str, dict] = {}
    for tr in meta_prefix_rows(db, "takeover:"):
        tid_k = str(tr["key"] or "").split(":", 1)[-1]
        if not tid_k:
            continue
        try:
            parsed_to = json.loads(tr["value"] or "{}")
            if isinstance(parsed_to, dict) and parsed_to.get("slot"):
                takeover_map[tid_k] = {
                    "slot": str(parsed_to.get("slot") or "").strip().lower(),
                    "blocked_url": str(parsed_to.get("blocked_url") or ""),
                    "blocked_at": int(parsed_to.get("blocked_at") or 0),
                    "reason": str(parsed_to.get("reason") or "")[:300],
                    **({"local_browser_domain": str(parsed_to["local_browser_domain"])} if parsed_to.get("local_browser_domain") else {}),
                    **({"local_browser_name": str(parsed_to["local_browser_name"])} if parsed_to.get("local_browser_name") else {}),
                }
        except (ValueError, TypeError):
            continue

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
    mob_ownership = bot_group.collect_bot_source_ownership(db)
    mob_raw_owners = mob_ownership.get("raw_task_owners") or {}
    mob_eff_owners = mob_ownership.get("effective_task_owners") or {}
    mob_member_names = mob_ownership.get("member_names") or {}
    for c in cand_rows:
        raw_body = str(c.get("body") or "")
        body_truncated = len(raw_body) > _MOBILE_CAND_BODY_LIMIT
        eff_cb = mob_eff_owners.get(c["id"], "master")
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
            "owner_bot_id": mob_raw_owners.get(c["id"], ""),
            "effective_owner_bot_id": eff_cb,
            "owner_bot_name": mob_member_names.get(eff_cb, ""),
        })

    delivery_excerpt_len = 220 if lite else 280
    task_rows = rows(
        db,
        """SELECT t.id, t.status, t.revision, t.priority, t.created, t.updated, t.line, t.reason,
                  substr(c.body, 1, 200) AS body_excerpt,
                  c.title, c.flow, c.agent, COALESCE(c.target, '') AS target
           FROM tasks t JOIN candidates c ON c.id=t.id
           ORDER BY t.priority DESC, t.created DESC, t.rowid DESC""",
    )
    # Batch-fetch delivery excerpts & delivery agents in O(N) instead of correlated subqueries per task.
    delivery_map: dict[str, tuple[str, str, int]] = {}
    if lite:
        for dr in rows(
            db,
            f"SELECT task, substr(body, 1, {delivery_excerpt_len}) AS excerpt, created FROM deliveries",
        ):
            tid_k = str(dr["task"] or "")
            if tid_k and tid_k not in delivery_map:
                delivery_map[tid_k] = (str(dr["excerpt"] or ""), "", int(dr["created"] or 0))
    else:
        for dr in rows(
            db,
            f"SELECT task, substr(body, 1, {delivery_excerpt_len}) AS excerpt, substr(body, 1, 1600) AS head, created FROM deliveries",
        ):
            tid_k = str(dr["task"] or "")
            if tid_k and tid_k not in delivery_map:
                delivery_map[tid_k] = (str(dr["excerpt"] or ""), str(dr["head"] or ""), int(dr["created"] or 0))
    steps_by_task: dict[str, list[tuple[int, str]]] = {}
    for sr in rows(db, "SELECT task, stage, agent FROM steps ORDER BY task, stage DESC"):
        tid_k = str(sr["task"] or "")
        if tid_k:
            steps_by_task.setdefault(tid_k, []).append((int(sr["stage"] or 0), str(sr["agent"] or "")))
    delivery_agent_map: dict[str, str] = {}
    for tid_k, st_list in steps_by_task.items():
        if len(st_list) == 1:
            delivery_agent_map[tid_k] = st_list[0][1]
        elif len(st_list) > 1:
            max_stage = st_list[0][0]
            chosen = ""
            for stg, ag in st_list:
                if stg < max_stage:
                    chosen = ag
                    break
            delivery_agent_map[tid_k] = chosen or st_list[0][1]
    changes_count_map = (
        {}
        if lite
        else {
            str(r["task"]): int(r["fc"] or 0)
            for r in rows(db, "SELECT task, MAX(files_count) AS fc FROM task_turn_changes GROUP BY task")
        }
    )
    title_map = resolve_task_titles(db, task_rows)
    run_start_map = run_started_map(db, task_rows)
    params_map = task_params_map(db)
    if background is None:
        background = task_background.activity_map(db, store_root)
    compact_tasks: list[dict] = []
    acked_done_seen = 0
    archived_seen = 0
    tasks_truncated = 0
    _LITE_ACKED_CAP = 80
    _LITE_ARCHIVED_CAP = 40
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
        art_cnt = art_counts.get(tid, 0)
        archived_at = arch.get(("task", tid), 0)
        acked_at = acks.get(tid, 0)
        pinned_at_val = pins.get(("task", tid), 0)
        track_val = tracks_map.get(("task", tid))
        deliv_info = delivery_map.get(tid)
        deliv_excerpt_raw = deliv_info[0] if deliv_info else ""
        deliv_head_raw = deliv_info[1] if deliv_info else ""
        delivered_at_val = deliv_info[2] if deliv_info else 0
        delivery_agent_val = delivery_agent_map.get(tid, "")
        if lite:
            has_active_track = isinstance(track_val, dict) and track_val.get("state") not in ("done", "cancelled")
            is_acked_done = (archived_at == 0 and t["status"] == "done" and acked_at > 0)
            if archived_at > 0:
                archived_seen += 1
                if archived_seen > _LITE_ARCHIVED_CAP and pinned_at_val == 0 and tid not in background:
                    tasks_truncated += 1
                    continue
            elif is_acked_done:
                acked_done_seen += 1
                if acked_done_seen > _LITE_ACKED_CAP and pinned_at_val == 0 and not has_active_track and tid not in background:
                    tasks_truncated += 1
                    continue
            is_old_acked = is_acked_done and acked_done_seen > 40
            if archived_at > 0 or is_old_acked:
                delivery_excerpt = ""
                body_excerpt = ""
                if archived_at > 0:
                    track_val = None
            else:
                delivery_excerpt = deliv_excerpt_raw[:150]
                if t["status"] == "done" and delivery_excerpt:
                    body_excerpt = ""
                else:
                    body_excerpt = str(t["body_excerpt"] or "")[:140]
            if is_acked_done and not has_active_track:
                track_val = None
            entry = {
                "id": tid,
                "title": title,
                "line": t["line"],
                "status": t["status"],
                "created": t["created"],
                "updated": t["updated"],
                "flow": t["flow"],
                "agent": t["agent"],
            }
            if t["priority"] != 1:
                entry["priority"] = t["priority"]
            if t["revision"] != 1:
                entry["revision"] = t["revision"]
            if delivery_excerpt:
                entry["delivery_excerpt"] = delivery_excerpt
            if body_excerpt:
                entry["body_excerpt"] = body_excerpt
            if track_val is not None:
                entry["track"] = track_val
            if current_title and current_title != title:
                entry["current_title"] = current_title
            if t["reason"]:
                entry["reason"] = t["reason"]
            run_started_val = run_start_map.get(tid, 0)
            if run_started_val > 0:
                entry["run_started_at"] = run_started_val
            if delivered_at_val > 0:
                entry["delivered_at"] = delivered_at_val
            if acked_at > 0:
                entry["acked_at"] = acked_at
            if archived_at > 0:
                entry["archived_at"] = archived_at
            if pinned_at_val > 0:
                entry["pinned_at"] = pinned_at_val
            if delivery_agent_val:
                entry["delivery_agent"] = delivery_agent_val
            exec_mode_val = mode_map.get(tid, "full")
            if exec_mode_val != "full":
                entry["exec_mode"] = exec_mode_val
            if art_cnt > 0:
                entry["artifacts_count"] = art_cnt
            turns_cnt = max(1, turn_counts.get(tid, 1))
            if turns_cnt > 1:
                entry["turns_count"] = turns_cnt
            if summary:
                entry["live_summary"] = summary
            if plan_info:
                if plan_info.get("status"):
                    entry["plan_status"] = plan_info["status"]
                if (plan_info.get("revision") or 0) > 0:
                    entry["plan_revision"] = plan_info["revision"]
            q_msgs = queues_map.get(tid)
            if q_msgs:
                entry["queued_messages"] = q_msgs
            s_fb = steer_map.get(tid)
            if s_fb:
                entry["steer_feedback"] = s_fb
        else:
            changed_fc = changes_count_map.get(tid, 0)
            has_tgt = bool(str(t.get("target") or "").strip())
            sem_kind = bot_hub.classify_task_semantic_kind(
                str(t.get("flow") or ""),
                changed_files_count=changed_fc,
                artifacts_count=art_cnt,
                has_target=has_tgt,
                title=str(title or ""),
                body=str(t.get("body_excerpt") or ""),
            )
            deliv_head = deliv_head_raw
            deliv_sum = bot_hub.extract_task_inline_summary(deliv_head) if (t["status"] == "done" and deliv_head) else None
            entry = {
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
                "delivered_at": delivered_at_val,
                "acked_at": acked_at,
                "archived_at": archived_at,
                "pinned_at": pinned_at_val,
                "flow": t["flow"],
                "agent": t["agent"],
                "delivery_agent": delivery_agent_val,
                "delivery_excerpt": deliv_excerpt_raw,
                "delivery_summary": deliv_sum,
                "body_excerpt": str(t["body_excerpt"] or ""),
                "exec_mode": mode_map.get(tid, "full"),
                "artifacts_count": art_cnt,
                "changed_files_count": changed_fc,
                "has_target": has_tgt,
                "semantic_kind": sem_kind,
                "turns_count": max(1, turn_counts.get(tid, 1)),
                "live_summary": summary,
                "live_seq": seq,
                "plan_status": plan_info["status"] if plan_info else "",
                "plan_revision": plan_info["revision"] if plan_info else 0,
                "queued_messages": queues_map.get(tid, []),
                **({"steer_feedback": steer_map[tid]} if tid in steer_map else {}),
                "track": track_val,
            }
        if not lite:
            t_params = params_map.get(tid)
            if t_params:
                entry["model_params"] = t_params
        if plan_info and t["status"] == "waiting" and t["reason"] == "plan_confirm":
            entry["plan"] = plan_info
        q_item = questions_map.get(tid)
        if q_item:
            entry["pending_question"] = q_item
        if tid in peer_inq_map:
            entry["peer_inquiry"] = peer_inq_map[tid]
        eff_tb = mob_eff_owners.get(tid, "master")
        entry["owner_bot_id"] = mob_raw_owners.get(tid, "")
        entry["effective_owner_bot_id"] = eff_tb
        entry["owner_bot_name"] = mob_member_names.get(eff_tb, "")
        compact_tasks.append(entry)
    task_background.attach(compact_tasks, background)
    daemons.attach(compact_tasks, daemons.summary_by_task(db))
    task_titles.attach_display_titles(db, (*compact_cands, *compact_tasks))

    ctx_map = line_context.all_line_contexts(db, store_root=store_root)
    last_exec_map = line_last_exec_map(db, params_map=params_map)
    line_rows = [
        {
            "id": l["id"],
            "name": l["name"],
            "pinned_at": pins.get(("line", l["id"]), 0),
            "default_agent": str((ctx_map.get(l["id"]) or {}).get("default_agent") or ""),
            "default_model_params": dict((ctx_map.get(l["id"]) or {}).get("default_model_params") or {}),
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
            "agent_core": bool(p_item.get("agent_core", False)),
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
    bot_group_members: list[dict] = []
    try:
        if bot_group.has_ready_master_member(db):
            raw_members = bot_group.list_members(
                db,
                include_archived=False,
                store_root=store_root,
                ensure_master=False,
            )
            if lite:
                _lite_member_keys = (
                    "id", "name", "role", "shape", "color", "line", "line_name",
                    "is_master", "status", "status_label", "progress_text",
                    "focus_title", "thread_id", "sort_order",
                )
                bot_group_members = [
                    {k: m[k] for k in _lite_member_keys if k in m}
                    for m in raw_members
                    if isinstance(m, dict)
                ]
            else:
                bot_group_members = raw_members
    except Exception:
        bot_group_members = []
    tips_sql = (
        "SELECT id, line, advice AS body, 1 AS enabled, created FROM tips WHERE state IN ('active', 'trial') ORDER BY created DESC LIMIT 120"
        if lite
        else "SELECT id, line, advice AS body, advice, state, CASE WHEN state IN ('active', 'trial') THEN 1 ELSE 0 END AS enabled, created FROM tips ORDER BY created DESC LIMIT 120"
    )
    out: dict = {
        "_scope": "mobile",
        "lines": line_rows,
        "line_last_exec": compact_last_exec,
        "candidates": compact_cands,
        "tasks": compact_tasks,
        "pending_workflow_gates": my_workflows.list_pending_workflow_gates(db),
        "my_workflows": compact_wfs,
        "agent_threads": [{**th, "track": tracks_map.get(("thread", th["id"]))} for th in agent_core.list_threads(db)],
        "agent_proposals": mcp_server.list_proposals(db),
        "goals": goals_plans.list_enriched_goals(db),
        "schedules": schedules.listing(db),
        "knowledge_sources": knowledge.listing(db),
        "tips": rows(db, tips_sql),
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
        "bot_group": {"members": bot_group_members},
        "peers": peers.list_peers(db),
        "terminal": _terminal_info(agents=avail_agents, cu_enabled=False, data_root=store_root),
    }
    if lite:
        out["tasks_total"] = len(task_rows)
        if tasks_truncated > 0:
            out["tasks_truncated"] = tasks_truncated
    else:
        out["project_model_rules"] = composer_models.all_project_rules(db)
        out["work_tracks_radar"] = work_tracks.get_radar_status(db)
        out["team"] = team.snapshot_summary(db)
        out["bot"] = bot_hub.snapshot_summary(db)
    return out


_STATE_SNAPSHOT_CACHE_LOCK = threading.Lock()
_STATE_SNAPSHOT_CACHE: dict[tuple, tuple[float, bytes, bytes | None, str]] = {}
_STATE_SNAPSHOT_CACHE_TTL = 15.0
_STATE_SNAPSHOT_CACHE_MAX = 12

_BOT_WORKSPACE_CACHE_LOCK = threading.Lock()
_BOT_WORKSPACE_CACHE: dict[tuple, tuple[float, bytes, str]] = {}
_BOT_WORKSPACE_CACHE_TTL = 2.5
_BOT_WORKSPACE_CACHE_MAX = 16


def _store_cache_version(store):
    fp_fn = getattr(store, "db_fingerprint", None)
    if callable(fp_fn):
        return fp_fn()
    return getattr(store, "write_version", 0)


def clear_state_snapshot_cache() -> None:
    """Clear in-memory /api/state and /api/bot/v4/workspace response caches."""
    with _STATE_SNAPSHOT_CACHE_LOCK:
        _STATE_SNAPSHOT_CACHE.clear()
    with _BOT_WORKSPACE_CACHE_LOCK:
        _BOT_WORKSPACE_CACHE.clear()


_ORIG_SNAPSHOT_FN = snapshot
_ORIG_MOBILE_SNAPSHOT_FN = mobile_snapshot
_ORIG_BUILD_WORKSPACE_FN = secretary_prep.build_workspace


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
        "browser_slot_scope": get_browser_slot_scope(db),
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
    if "browser_slot_scope" in data:
        set_browser_slot_scope(db, str(data.get("browser_slot_scope") or ""))
    if "line_exec_agent" in data:
        raw_line_agent = str(data.get("line_exec_agent") or "").strip()
        target_line = str(data.get("line") or "").strip()
        if target_line and raw_line_agent:
            norm_line_agent = providers.normalize_agent_spec(raw_line_agent)
            if norm_line_agent not in ("local", "chat"):
                if not is_valid_agent_spec(norm_line_agent):
                    raise Problem("无效的默认执行引擎", 400)
                save_line_last_exec(
                    db,
                    target_line,
                    norm_line_agent,
                    data.get("line_exec_params") if isinstance(data.get("line_exec_params"), dict) else None,
                    update_global=False,
                    skip_if_project_default=True,
                )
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
                save_line_last_exec(
                    db,
                    str(data.get("line") or ""),
                    norm_agent,
                    data.get("model_params") if isinstance(data.get("model_params"), dict) else None,
                    update_global=(not str(data.get("line") or "").strip()),
                )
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
    locale = get_ui_prefs(db)["locale"]
    english = locale == "en"

    def pending_activity(plan):
        if english:
            return "Plan ready · Review" if plan else "Question · Reply"
        return "执行方案待批准 · 点击审批" if plan else "等待你的答复 · 点击回复"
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
    goal_titles = {str(r["id"]): str(r["title"] or "").strip() for r in rows(db, "SELECT id, title FROM goals")}

    pending_cands = [
        c for c in rows(
            db,
            "SELECT id, goal, title, line, agent, status, version, created FROM candidates WHERE status='pending' ORDER BY created DESC, rowid DESC",
        )
        if ("candidate", c["id"]) not in arch
        and not _is_notch_attention_seen(seen_map, "candidate", str(c["id"]), c)
    ]

    task_rows = rows(
        db,
        """SELECT t.id, t.status, t.revision, t.stage, t.created, t.updated, t.line, t.reason,
                  c.goal, c.title, substr(c.body, 1, 400) AS body_excerpt, c.flow, c.agent, COALESCE(c.target, '') AS target,
                  COALESCE((SELECT MAX(tc.files_count) FROM task_turn_changes tc WHERE tc.task=t.id), 0) AS changed_files_count,
                  COALESCE((SELECT COUNT(*) FROM task_artifacts a WHERE a.task=t.id), 0) AS artifacts_count,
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
    team_pending_in = team.list_pending_inbound(db, limit=25)
    pending_count = len(pending_cands) + len(waiting_approval_tasks) + len(pending_gates) + len(team_pending_in)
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
            best_title = best.get("current_title") or best.get("title") or ""
            best_g = goal_titles.get(str(best.get("goal") or "").strip(), "")
            if best_g:
                best_title = goals_plans.strip_goal_title_prefix(best_title, best_g)
            title = _clip_notch_text(best_title, 26)
            base_ts = (
                notch_run_starts.get(task_id) or int(best.get("updated") or best.get("created") or cur_ts)
                if best.get("status") in ("running", "publishing")
                else int(best.get("updated") or best.get("created") or cur_ts)
            )
            elapsed_sec = max(0, cur_ts - base_ts)
            if best_state == "blocked":
                raw_act = best.get("reason") or best.get("last_event") or ("Waiting for input" if english else "等待你的确认或补充信息")
                human_act = _humanize_notch_activity(raw_act, status="blocked")
            elif best_state == "pending":
                human_act = pending_activity(best.get("reason") == "plan_confirm")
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
        g_title = goal_titles.get(str(row_obj.get("goal") or "").strip(), "")
        if g_title:
            display_title = goals_plans.strip_goal_title_prefix(display_title, g_title)
            sess_title = goals_plans.strip_goal_title_prefix(sess_title, g_title)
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
    # 1) Attention / Takeover & Approval items first (blocked takeover, plan confirmation, agent questions, pending candidates, workflow gates)
    for t in blocked_tasks:
        raw_act = t.get("reason") or t.get("last_event") or ("Waiting for input" if english else "等待你的确认或补充信息")
        act = _humanize_notch_activity(raw_act, status="blocked")
        tasks_out.append(_task_entry(t, kind="task", bucket="attention", status="blocked", activity_txt=act, default_ag="codex"))
    for t in waiting_approval_tasks:
        is_plan = str(t.get("reason") or "").strip() == "plan_confirm"
        act = pending_activity(is_plan)
        tasks_out.append(_task_entry(t, kind="task", bucket="attention", status="pending", activity_txt=act, default_ag="codex"))
    for c in pending_cands:
        tasks_out.append(_task_entry(c, kind="candidate", bucket="attention", status="pending", activity_txt="Approve task" if english else "待审批 · 点击拍板派工", default_ag="ceo"))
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
            "activity": _clip_notch_text(str(g.get("gate_prompt") or ("Waiting for approval" if english else "等待人工审核放行")), 36),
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

    # 2) Completed unread delivery notices before background work so new deliveries are never crowded out
    for t in unacked_done_tasks:
        n_sem = bot_hub.classify_task_semantic_kind(
            str(t.get("flow") or ""),
            changed_files_count=int(t.get("changed_files_count") or 0),
            artifacts_count=int(t.get("artifacts_count") or 0),
            has_target=bool(str(t.get("target") or "").strip()),
            title=str(t.get("title") or ""),
            body=str(t.get("body_excerpt") or ""),
        )
        n_done_lbl = bot_hub.semantic_done_label(n_sem)
        tasks_out.append(_task_entry(t, kind="task", bucket="review", status="review", activity_txt="Ready · View result" if english else f"{n_done_lbl} · 点击查看", default_ag="codex"))

    # 3) Running / Queued background tasks (active running first, queued after)
    ordered_running = sorted(running_tasks, key=lambda row: 1 if row.get("status") == "queued" else 0)
    for t in ordered_running:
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

    ceo_avatar = _resolve_notch_avatar("ceo", "all", layouts_map, default_agent="ceo", agent_labels=agent_labels)
    dm_sum_notch = daemons.summary_by_task(db)
    running_daemons_count = sum(int(v.get("running_count") or 0) for v in dm_sum_notch.values())

    return {
        "ok": True,
        "enabled": cfg["enabled"],
        "auto_expand": cfg["auto_expand"],
        "locale": locale,
        "requires_agent_setup": len(enabled_clis) == 0,
        "pending_count": pending_count,
        "blocked_count": blocked_count,
        "running_count": running_count,
        "running_daemons_count": running_daemons_count,
        "review_count": review_count,
        "attention_count": blocked_count + pending_count,
        "ceo_avatar": ceo_avatar,
        "tasks": tasks_out[:20],
        "agents": agents_out,
    }


def _normalize_ua_hash(agent: Any) -> str:
    norm = " ".join(str(agent or "").strip().split())[:512]
    return digest(norm) if norm else ""


def _extract_request_token_hashes(headers) -> list[str]:
    hashes: list[str] = []
    seen: set[str] = set()
    cand_tokens = list(cookie_values(headers, "apliot"))
    auth_hdr = str(headers.get("Authorization") or "").strip()
    if auth_hdr.lower().startswith("bearer "):
        b_tok = auth_hdr[7:].strip()
        if b_tok and b_tok not in cand_tokens:
            cand_tokens.append(b_tok)
    for raw_token in cand_tokens:
        th = digest(raw_token)
        if th not in seen:
            seen.add(th)
            hashes.append(th)
    return hashes


def _delete_sessions_by_tokens(db, tokens) -> int:
    clean = [str(t).strip() for t in tokens if str(t or "").strip()]
    if not clean:
        return 0
    uniq = list(dict.fromkeys(clean))
    ph = ",".join("?" for _ in uniq)
    db.execute(f"DELETE FROM session_meta WHERE token IN ({ph})", uniq)
    cur_del = db.execute(f"DELETE FROM sessions WHERE token IN ({ph})", uniq)
    return int(cur_del.rowcount or 0)


def _compute_duplicate_session_ids(device_rows: list[dict[str, Any]]) -> set[str]:
    """Identify redundant non-current sessions given rows ordered by (current DESC, last_active DESC, until DESC)."""
    seen_keys: set[tuple[Any, ...]] = set()
    dup_ids: set[str] = set()
    for r in device_rows:
        sid = str(r.get("id") or "")
        if not sid:
            continue
        peer_id = str(r.get("peer_device_id") or "").strip()
        client_kind = str(r.get("client_kind") or "web").strip().lower()
        ua_hash = str(r.get("_ua_hash") or "").strip()
        name = str(r.get("name") or "")
        scope = str(r.get("access_scope") or "full").strip().lower()
        allowed = tuple(sorted(str(x) for x in (r.get("allowed_lines") or []) if x))
        if peer_id:
            group_key: tuple[Any, ...] = ("id", client_kind, peer_id)
        elif ua_hash:
            group_key = ("ua", client_kind, name, scope, allowed, ua_hash)
        else:
            group_key = ("legacy", name, scope, allowed)
        if group_key in seen_keys:
            if not bool(r.get("current")):
                dup_ids.add(sid)
        else:
            seen_keys.add(group_key)
    return dup_ids


def devices(db, session, sinfo=None):
    cur_ts = now()
    if session_scope.is_line_scoped(sinfo):
        raw_rows = rows(
            db,
            """SELECT s.id, s.name, s.until, s.token=? AS current,
                      COALESCE(sm.peer_device_id, '') AS peer_device_id,
                      COALESCE(sm.client_kind, 'web') AS client_kind,
                      COALESCE(sm.platform, '') AS platform,
                      COALESCE(sm.access_scope, 'full') AS access_scope,
                      COALESCE(sm.allowed_lines_json, '[]') AS allowed_lines_json,
                      COALESCE(sm.allow_host_exec, 0) AS allow_host_exec,
                      COALESCE(sm.created_at, 0) AS created_at,
                      COALESCE(sm.last_seen_at, 0) AS last_seen_at,
                      COALESCE(sm.ua_hash, '') AS _ua_hash
               FROM sessions s LEFT JOIN session_meta sm ON sm.token=s.token
               WHERE s.token=? AND s.until>?""",
            (session, session, cur_ts),
        )
    else:
        raw_rows = rows(
            db,
            """SELECT s.id, s.name, s.until, s.token=? AS current,
                      COALESCE(sm.peer_device_id, '') AS peer_device_id,
                      COALESCE(sm.client_kind, 'web') AS client_kind,
                      COALESCE(sm.platform, '') AS platform,
                      COALESCE(sm.access_scope, 'full') AS access_scope,
                      COALESCE(sm.allowed_lines_json, '[]') AS allowed_lines_json,
                      COALESCE(sm.allow_host_exec, 1) AS allow_host_exec,
                      COALESCE(sm.created_at, 0) AS created_at,
                      COALESCE(sm.last_seen_at, 0) AS last_seen_at,
                      COALESCE(sm.ua_hash, '') AS _ua_hash
               FROM sessions s LEFT JOIN session_meta sm ON sm.token=s.token
               WHERE s.until>?
               ORDER BY (s.token=?) DESC, COALESCE(NULLIF(sm.last_seen_at, 0), NULLIF(sm.created_at, 0), s.until - 2592000) DESC, s.until DESC""",
            (session, cur_ts, session),
        )
    out = []
    for r in raw_rows:
        try:
            al = json.loads(r.pop("allowed_lines_json", "[]") or "[]")
            if not isinstance(al, list):
                al = []
        except (ValueError, TypeError):
            al = []
        r["allowed_lines"] = [str(x) for x in al if x]
        r["allow_host_exec"] = bool(r.get("allow_host_exec"))
        out.append(r)
    dup_ids = set() if session_scope.is_line_scoped(sinfo) else _compute_duplicate_session_ids(out)
    for r in out:
        r["is_duplicate"] = str(r.get("id") or "") in dup_ids
        r.pop("_ua_hash", None)
    return out


def mutate(db,path,data,store_root=None,sinfo=None,*,answer_approval=None):
    if path == "/api/send/receipt":
        return send_receipts.lookup(db, data, sinfo)
    key = None
    if send_receipts.tracked(path, data):
        key, cached = send_receipts.reserve(db, path, data, sinfo)
        if cached is not None:
            return {**cached, "replayed": True}
    result = _mutate(db, path, data, store_root, sinfo, answer_approval=answer_approval)
    if key:
        send_receipts.complete(db, key, result or {})
    return result


def _mutate(db,path,data,store_root=None,sinfo=None,*,answer_approval=None):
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
        res_kb = knowledge.configure(db,path.removeprefix("/api/knowledge/"),data)
        line_routing.invalidate_cache()
        return res_kb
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
        return set_archived(
            db,
            str(data.get("kind") or ""),
            str(data.get("id") or ""),
            bool(data.get("archived", True)),
            force=bool(data.get("force") or data.get("confirm_daemons")),
        )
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
            k in data for k in ("root_path", "git_mode", "instructions", "routing_brief", "auto_docs", "default_flow", "default_agent", "default_model_params")
        )
        existing = db.execute("SELECT id FROM lines WHERE name=?", (name,)).fetchone()
        if existing:
            lid = existing[0]
            if has_ctx_fields:
                ctx = line_context.save_line_context(db, {**data, "line": lid, "name": name})
                line_routing.invalidate_cache()
                return {"id": lid, "context": ctx}
            return {"id": lid}
        lid = uid()
        db.execute("INSERT INTO lines(id,name) VALUES(?,?)",(lid,name))
        line_routing.invalidate_cache()
        if has_ctx_fields:
            ctx = line_context.save_line_context(db, {**data, "line": lid, "name": name})
            return {"id": lid, "context": ctx}
        return {"id":lid}
    if path == "/api/line/context":
        if "model_scene" in data:
            one(db, "SELECT id FROM lines WHERE id=?", (line,))
            composer_models.save_project(db, line, data["model_scene"], data["scene_config"])
            return {"line": line, "scene_models": composer_models.project_rules(db, line)}
        ctx = line_context.save_line_context(db, data)
        line_routing.invalidate_cache()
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
        if db.execute("SELECT 1 FROM goal_specs WHERE goal=? AND weekly_target>0", (goal["id"],)).fetchone():
            raise Problem("此目标按本人打卡跟踪")
        existing=db.execute("SELECT id FROM candidates WHERE goal=? AND external='plan'",(goal["id"],)).fetchone()
        if existing:
            return {"id":existing[0]}
        cid=create_candidate(db,{"line":goal["line"],"goal":goal["id"],"title":goal["title"],
                              "body":goal["title"]+"\n成功标准："+goal["metric"],
                              **({"owner_bot_id": data.get("owner_bot_id")} if data.get("owner_bot_id") else {})},"目标:"+goal["id"],"plan")
        schedule(db,cid,"goal")
        return {"id":cid}
    if path == "/api/goal":
        gid = uid()
        g_line = field(data,"line",64)
        g_title = field(data,"title",180)
        g_metric = field(data,"metric",1000)
        g_due = data.get("due","")[:20]
        g_scope = str(data.get("scope") or "").strip().lower()
        db.execute("INSERT INTO goals VALUES(?,?,?,?,?)",(gid,g_line,g_title,g_metric,g_due))
        bot_group.stamp_goal_owner_bot(db, gid, data.get("owner_bot_id") or "")
        goals_plans.ensure_default_goal_spec(db, gid, g_title, g_metric, scope=g_scope)
        line_routing.invalidate_cache()
        return {"id":gid}
    if path == "/api/goal/launch":
        res_gl = goals_plans.launch_goal(db, data)
        line_routing.invalidate_cache()
        return res_gl
    if path == "/api/goal/update":
        res_gu = goals_plans.update_goal(db, data)
        line_routing.invalidate_cache()
        return res_gu
    if path == "/api/goal/action":
        res_ga = goals_plans.goal_action(db, data)
        line_routing.invalidate_cache()
        return res_ga
    if path == "/api/goal/approval":
        return goals_plans.handle_goal_approval(db, data)
    if path == "/api/goal/pm-chat":
        res_pm = goals_plans.goal_pm_chat(db, data)
        if res_pm.get("mutated"):
            line_routing.invalidate_cache()
        return res_pm
    if path == "/api/goal/node/create":
        res_nc = goals_plans.add_goal_node(db, data)
        line_routing.invalidate_cache()
        return res_nc
    if path == "/api/goal/node/update":
        res_nu = goals_plans.update_goal_node(db, data)
        line_routing.invalidate_cache()
        return res_nu
    if path == "/api/goal/node/delete":
        res_nd = goals_plans.delete_goal_node(db, data)
        line_routing.invalidate_cache()
        return res_nd
    if path == "/api/goal/criterion":
        from . import goal_evaluator
        return goal_evaluator.update_criterion_verdict(
            db,
            str(data.get("goal_id") or data.get("id") or ""),
            str(data.get("criterion_id") or ""),
            action=str(data.get("action") or ""),
            note=str(data.get("note") or ""),
            revision=data.get("revision"),
        )
    if path == "/api/task/plan/confirm":
        res = goals_plans.confirm_task_plan(db, data)
        tid_pc = str(data.get("id") or "").strip() if isinstance(data, dict) else ""
        if tid_pc:
            secretary_graph.notify_task_graph_change(db, tid_pc, reason="plan_confirm")
        return res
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
        from .store import validate_task_exec_mode
        exec_mode = validate_task_exec_mode(data.get("exec_mode"))
        # Pre-dispatch project (`line`) analysis BEFORE flow inference & silent collab routing
        orig_line = str(data.get("_orig_line") or line or "").strip()
        auto_line_req = bool(data.get("auto_line")) or not orig_line
        routing_decision = None
        if auto_line_req:
            provided_rt = data.get("routing_decision") if isinstance(data.get("routing_decision"), dict) else None
            if provided_rt and str(provided_rt.get("line") or "").strip() and str(provided_rt.get("line") or "").strip() == str(line or "").strip():
                if db.execute("SELECT 1 FROM lines WHERE id=?", (str(line),)).fetchone():
                    routing_decision = provided_rt
            if routing_decision is None:
                raw_ctx_paths = data.get("ctx_paths") if isinstance(data.get("ctx_paths"), list) else []
                raw_att_names = data.get("attachment_names") if isinstance(data.get("attachment_names"), list) else []
                raw_att_ids = data.get("attachments") if isinstance(data.get("attachments"), list) else []
                routing_decision = line_routing.analyze_line_routing(
                    db,
                    str(data.get("body") or ""),
                    title=str(data.get("title") or ""),
                    explicit_line=str(line or ""),
                    line_locked=False,
                    focused_line=str(data.get("focused_line") or ""),
                    thread_id=str(data.get("thread_id") or ""),
                    ctx_paths=[str(p) for p in raw_ctx_paths if str(p or "").strip()],
                    has_attachments=bool(raw_att_ids),
                    attachment_names=[str(n) for n in raw_att_names if str(n or "").strip()],
                    attachment_ids=[str(a) for a in raw_att_ids if str(a or "").strip()],
                    store_root=store_root,
                    allow_ocr=True,
                    allow_llm=False,
                )
            resolved_line = str(routing_decision.get("line") or "").strip()
            if resolved_line:
                line = resolved_line
                data = {**data, "line": resolved_line}
                # Realign fallback-scoped attachments BEFORE collab.merge_into_task / bind_attachments
                if isinstance(data.get("attachments"), list):
                    for raw_aid in data.get("attachments"):
                        aid = str(raw_aid or "").strip()
                        if not aid:
                            continue
                        up_r = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
                        if up_r and up_r["value"]:
                            try:
                                um = json.loads(up_r["value"])
                                if isinstance(um, dict) and um.get("line") != line and um.get("line") in (orig_line, "personal", ""):
                                    um["line"] = line
                                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"upload:{aid}", pack(um)))
                            except ValueError:
                                pass
        data = composer_models.resolve_execution(db, {**data, "line": line})
        collab_strategy = str(data.get("collab_strategy") or "").strip().lower()
        collab_raw = data.get("collab_target")
        collab_targets = ([str(x).strip() for x in collab_raw if str(x).strip()]
                          if isinstance(collab_raw, list)
                          else ([str(collab_raw).strip()] if collab_raw else []))
        merge_idem_key = f"auto_merge_req:{line}:{key}"
        if path.endswith("/run"):
            cached_merge_row = db.execute("SELECT value FROM meta WHERE key=?", (merge_idem_key,)).fetchone()
            if cached_merge_row and cached_merge_row["value"]:
                try:
                    cached_merge = json.loads(cached_merge_row["value"])
                    if isinstance(cached_merge, dict) and cached_merge.get("id"):
                        return cached_merge
                except ValueError:
                    pass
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
                source="manual_merge",
            )
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (merge_idem_key, pack(merged)))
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
            # Adopt multimodal/semantic router's flow judgment when present (respecting archive/target/attachment invariants)
            if (
                isinstance(routing_decision, dict)
                and (routing_decision.get("vision_used") or routing_decision.get("semantic_used"))
                and flow_val != "archive"
                and agent_val.strip().lower() != "local"
            ):
                rt_flow = str(routing_decision.get("suggested_flow") or "").strip().lower()
                if rt_flow == "ask":
                    flow_val = "brief"
                    data["_auto_flow_inferred"] = True
                    if not str(routing_decision.get("suggested_tier") or "").strip():
                        routing_decision["suggested_tier"] = "L1"
                elif rt_flow in ("quick", "brief", "build", "research"):
                    # Keep deterministic read-only/quick requests lightweight; never inflate them into brief/research.
                    if flow_val == "quick" and rt_flow in ("brief", "research"):
                        rt_flow = "quick"
                    if rt_flow == "quick" and (
                        bool(data.get("attachments"))
                        or exec_mode == "computer_use"
                        or bool(str(data.get("target") or "").strip())
                    ):
                        rt_flow = "brief"
                    flow_val = rt_flow
            if (
                agent_val.strip().lower().startswith("model:")
                and not bool(data.get("plan_mode"))
                and not str(data.get("target") or "").strip()
                and providers.is_direct_model_agent(
                    db,
                    agent_val,
                    data.get("model_params") if isinstance(data.get("model_params"), dict) else None,
                )
            ):
                flow_val = "quick"
        else:
            flow_val = raw_flow
        plan_mode_on = bool(data.get("plan_mode")) and path.endswith("/run")
        if plan_mode_on and flow_val in ("quick", "archive"):
            flow_val = "brief"
        silent_plan = None
        if (
            not old
            and path.endswith("/run")
            and collab_strategy == "auto"
            and not plan_mode_on
            and flow_val not in ("archive", "quick")
            and not str(data.get("target") or "").strip()
        ):
            silent_plan = collab.decide_silent_routing(
                db,
                line,
                str(data.get("title") or ""),
                str(data.get("body") or ""),
                goal=str(data.get("goal") or ""),
                flow=flow_val,
                agent=agent_val,
                target=str(data.get("target") or ""),
                available_agents=available(),
                owner_bot_id=str(data.get("owner_bot_id") or ""),
            )
            if silent_plan.get("action") == "merge_into" and silent_plan.get("target"):
                peer = silent_plan["target"]
                merge_body = collab.strip_context_footer(str(data.get("body") or data.get("title") or ""))
                try:
                    merged = collab.merge_into_task(
                        db,
                        peer["id"],
                        line,
                        merge_body or str(data.get("title") or ""),
                        title=str(data.get("title") or ""),
                        attachments=data.get("attachments"),
                        exec_mode=exec_mode,
                        agent=agent_val,
                        source="auto_merge",
                        integration_mode=str(silent_plan.get("integration_mode") or ""),
                        reason=str(silent_plan.get("reason") or ""),
                    )
                    merged["auto_merged"] = True
                    merged["merge_reason"] = str(silent_plan.get("reason") or "")
                    merged["relevance_score"] = float(silent_plan.get("relevance_score") or 0.0)
                    merged["conflict_score"] = float(silent_plan.get("conflict_score") or 0.0)
                    merged["shared_entities"] = list(peer.get("shared_entities") or [])[:4]
                    merged["conflicts"] = list(peer.get("conflicts") or [])[:4]
                    merged["line"] = line
                    if routing_decision:
                        merged["line_routing"] = routing_decision
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (merge_idem_key, pack(merged)))
                    return merged
                except Problem:
                    silent_plan = {
                        **silent_plan,
                        "action": "sequence_conflict",
                        "integration_mode": "sequence_wait",
                        "attach_to_parent": True,
                        "reason": f"任务「{peer.get('title') or peer['id']}」队列已满，已自动排在其完成后接续",
                    }
        if not old and exec_mode == "computer_use":
            validate_computer_use_assignment(agent_val, flow_val)
            rev_val = data.get("reviewer")
            if rev_val is not None and str(rev_val).strip():
                validate_computer_use_assignment(str(rev_val), flow_val)
        cand_data = {**data, "line": line, "flow": flow_val, "_auto_flow_inferred": raw_flow in ("", "auto")}
        source = task_titles.auto_source(str(data.get("title") or ""), str(data.get("body") or ""))
        if source and not old:
            cand_data["title"] = task_titles.compact_title(source, (routing_decision or {}).get("suggested_title"))
        cid=old[0] if old else create_candidate(db,cand_data,external=key)
        if not old:
            if routing_decision:
                line_routing.save_task_routing_decision(db, cid, routing_decision)
                sel_from = str(routing_decision.get("user_selected_from") or "").strip()
                if sel_from and sel_from != line:
                    learn_text = " ".join(
                        x for x in (
                            str(data.get("title") or "").strip(),
                            str(data.get("body") or "").strip(),
                            str(routing_decision.get("ocr_snippet") or "").strip(),
                        ) if x
                    )
                    if learn_text:
                        line_routing.record_routing_correction(db, learn_text, sel_from, line, item_id=cid)
            if data.get("attachments"):
                uploads.bind_attachments(db, cid, line, data.get("attachments"))
            if exec_mode in ("sandbox", "computer_use"):
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:"+cid, exec_mode))
            if data.get("model_params") is not None:
                save_task_params(db, cid, data.get("model_params"), strict=True)
            if data.get("remember_selection") is False:
                db.execute("INSERT INTO meta(key,value) VALUES(?,?)", ("candidate:skip_last_exec:" + cid, "1"))
            else:
                save_line_last_exec(
                    db,
                    line,
                    agent_val,
                    data.get("model_params") if isinstance(data.get("model_params"), dict) else None,
                    flow=flow_val,
                    update_global=False,
                    skip_if_project_default=True,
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
            run_extra: dict = {}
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
                elif collab_strategy == "auto" and silent_plan:
                    s_act = silent_plan.get("action")
                    s_peer = silent_plan.get("target")
                    if s_act == "sequence_conflict" and s_peer and s_peer["id"] != cid:
                        peer_id = s_peer["id"]
                        collab.create_link(
                            db,
                            line,
                            cid,
                            peer_id,
                            "depends_on",
                            score=float((silent_plan.get("preview") or {}).get("score") or 1.0),
                            reason=str(silent_plan.get("reason") or "存在文件或目录冲突，自动排在前置任务完成后接续"),
                            conflict_items=s_peer.get("conflicts") or [],
                        )
                        if silent_plan.get("attach_to_parent"):
                            collab.set_collab_parent(
                                db,
                                cid,
                                peer_id,
                                integration_mode="sequence_wait",
                                anchor_stage_idx=int(silent_plan.get("anchor_stage_idx") or 4),
                                reason=str(silent_plan.get("reason") or "存在文件冲突，等待前置任务完成后自动接续"),
                            )
                        peer_row = db.execute("SELECT status FROM tasks WHERE id=? AND line=?", (peer_id, line)).fetchone()
                        if peer_row and peer_row["status"] != "done":
                            db.execute("UPDATE tasks SET status='waiting',reason=?,updated=? WHERE id=?", ("dep:" + peer_id, now(), cid))
                            event(db, cid, "collab_wait", str(silent_plan.get("reason") or "存在文件或目录冲突，等待前置任务完成后自动开工"))
                            run_extra.update({
                                "sequenced": True,
                                "integration_mode": "sequence_wait",
                                "attached_parent_id": peer_id if silent_plan.get("attach_to_parent") else "",
                                "wait_for_id": peer_id,
                                "wait_for_title": str(s_peer.get("title") or ""),
                                "conflicts": list(s_peer.get("conflicts") or []),
                                "relevance_score": float(silent_plan.get("relevance_score") or 0.0),
                                "conflict_score": float(silent_plan.get("conflict_score") or 0.0),
                            })
                    elif s_act == "parallel_shared" and s_peer and s_peer["id"] != cid:
                        p_imode = str(silent_plan.get("integration_mode") or "context_ref")
                        collab.create_link(
                            db,
                            line,
                            cid,
                            s_peer["id"],
                            "context_ref",
                            score=float((silent_plan.get("preview") or {}).get("score") or 0.5),
                            reason=str(silent_plan.get("reason") or "自动关联同线相关上下文"),
                            shared_entities=s_peer.get("shared_entities") or [],
                        )
                        if silent_plan.get("attach_to_parent") and p_imode == "parallel_branch":
                            collab.set_collab_parent(
                                db,
                                cid,
                                s_peer["id"],
                                integration_mode="parallel_branch",
                                anchor_stage_idx=int(silent_plan.get("anchor_stage_idx") or 0),
                                reason=str(silent_plan.get("reason") or "同主题无文件冲突，已开并行分支独立推进与验收"),
                            )
                        run_extra.update({
                            "linked_peer_id": s_peer["id"],
                            "linked_peer_title": str(s_peer.get("title") or ""),
                            "integration_mode": p_imode,
                            "parallel_branch": bool(silent_plan.get("attach_to_parent") and p_imode == "parallel_branch"),
                            "attached_parent_id": s_peer["id"] if (silent_plan.get("attach_to_parent") and p_imode == "parallel_branch") else "",
                            "collab_reason": str(silent_plan.get("reason") or ""),
                            "relevance_score": float(silent_plan.get("relevance_score") or 0.0),
                            "conflict_score": float(silent_plan.get("conflict_score") or 0.0),
                        })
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
            if routing_decision:
                run_extra["line_routing"] = routing_decision
            return {"id": cid, "line": line, **run_extra}
        cand_out = {"id": cid, "line": line}
        if routing_decision:
            cand_out["line_routing"] = routing_decision
        return cand_out
    if path in ("/api/candidate/edit","/api/candidate/ignore"):
        c = one(db,"SELECT * FROM candidates WHERE id=?",(data["id"],))
        if path.endswith("edit") and db.execute("SELECT 1 FROM weekly_packets WHERE candidate=?",(c["id"],)).fetchone():
            raise Problem("群材料由采集器同步，可确认或忽略本周候选",409)
        if c["version"] != data["version"] or c["status"] != "pending":
            raise Problem("候选已更新，请刷新",409)
        db.execute("UPDATE triage SET state='cancelled',lease='' WHERE candidate=?",(c["id"],))
        if path.endswith("ignore"):
            db.execute("UPDATE candidates SET status='ignored',version=version+1 WHERE id=?", (c["id"],))
            db.execute(
                "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? "
                "WHERE bucket != 'archived' AND source_fingerprint=?",
                (now(), "cand:" + c["id"]),
            )
        else:
            flow = data.get("flow",c["flow"])
            agent = providers.normalize_agent_spec(data.get("agent", c["agent"]))
            reviewer = providers.normalize_agent_spec(data.get("reviewer", c["reviewer"]))
            for scene, changed in (("execute", agent != c["agent"] or "model_params" in data),
                                   ("review", reviewer != c["reviewer"])):
                if changed:
                    if scene == "execute":
                        db.execute("DELETE FROM meta WHERE key=?", ("candidate:inherit_exec:" + c["id"],))
                    db.execute("DELETE FROM composer_task_models WHERE candidate=? AND scene=?", (c["id"], scene))
            target = data.get("target") or None
            if target:
                one(db,"SELECT id FROM targets WHERE id=? AND line=?",(target,c["line"]))
            if flow not in FLOWS or not is_valid_agent_spec(agent) or not is_valid_agent_spec(reviewer):
                raise Problem("流程或执行者无效")
            mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + c["id"],)).fetchone()
            cur_mode = mode_row[0] if mode_row else "full"
            next_mode = str(data.get("exec_mode") or cur_mode).strip().lower()
            from .store import validate_task_exec_mode
            next_mode = validate_task_exec_mode(next_mode)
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
            new_title = field(data, "title", 180)
            new_body = field(data, "body", 40000)
            if new_title != c["title"]:
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("title_manual:task:" + c["id"], str(now())))
            db.execute("""UPDATE candidates SET title=?,body=?,criteria=?,flow=?,agent=?,reviewer=?,target=?,version=version+1
                       WHERE id=?""",(new_title,new_body,criteria,flow,agent,reviewer,target,c["id"]))
            if "flow" in data and flow != c["flow"]:
                db.execute("DELETE FROM meta WHERE key=?", ("auto_flow_inferred:" + c["id"],))
            if new_body != c["body"] or criteria != c["criteria"]:
                from . import line_routing as _lr_ed
                prev_rt_ed = _lr_ed.get_task_routing_decision(db, c["id"])
                if isinstance(prev_rt_ed, dict) and prev_rt_ed.get("suggested_tier"):
                    _lr_ed.save_task_routing_decision(db, c["id"], {**prev_rt_ed, "suggested_tier": "", "flow_reason": ""})
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + c["id"], next_mode))
            if "model_params" in data:
                save_task_params(db, c["id"], data.get("model_params"), strict=True)
        return {}
    if path == "/api/confirm":
        if session_scope.is_line_scoped(sinfo) and not (sinfo or {}).get("allow_host_exec"):
            for it in (data.get("items") or []):
                cid = str((it.get("id") if isinstance(it, dict) else it) or "").strip()
                if cid:
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_mode:" + cid, "sandbox"))
        confirm(db,data["items"])
        return {}
    if path == "/api/task/action":
        # Availability override is only an internal fixture input, never client authority.
        task_data = {k: v for k, v in data.items() if k != "_available_runners"}
        res = task_action(db,data["id"],data["action"],task_data)
        return res if isinstance(res, dict) else {}
    if path == "/api/task/acceptance":
        return acceptance.amend(db, data)
    if path == "/api/task/followup":
        tid = field(data, "id", 120)
        return continue_task(db, tid, data)
    if path == "/api/task/fork":
        tid = field(data, "id", 120)
        return fork_task(db, tid, int(data.get("round") or 0), title=str(data.get("title") or ""))
    if path == "/api/task/ack":
        ids = data.get("ids") if isinstance(data.get("ids"), list) else ([data.get("id")] if data.get("id") else [])
        acked_flag = bool(data.get("acked", True))
        explicit_verify = bool(data.get("verify"))
        res = ack_tasks(db, ids, acked_flag)
        if acked_flag and ids:
            try:
                stamp = now()
                if explicit_verify:
                    verify_src = secretary_prep.normalize_verify_source(str(data.get("verify_source") or ""))
                    for tid in ids:
                        stid = str(tid or "").strip()
                        if not stid:
                            continue
                        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{stid}", str(stamp)))
                        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{stid}", verify_src))
                        db.execute("DELETE FROM meta WHERE key=?", (f"verify:explicit:{stid}",))
                        linked_mids = [
                            str(r["id"])
                            for r in db.execute(
                                """SELECT DISTINCT m.id
                                   FROM bot_matters m
                                   LEFT JOIN bot_matter_links l ON l.matter_id = m.id
                                   WHERE m.source_fingerprint = ?
                                      OR (l.source_kind='task' AND l.source_id=?)""",
                                (f"task:{stid}", stid),
                            ).fetchall()
                        ]
                        for lmid in linked_mids:
                            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:matter:{lmid}", verify_src))
                            db.execute("DELETE FROM meta WHERE key=?", (f"verify:explicit:matter:{lmid}",))
                        db.execute(
                            """UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', updated_at=?
                               WHERE sub_bucket IN ('verify','recent_done') AND bucket!='archived'
                                 AND (source_fingerprint=? OR id IN (SELECT matter_id FROM bot_matter_links WHERE source_kind='task' AND source_id=?))""",
                            (stamp, f"task:{stid}", stid),
                        )
                        try:
                            goals_plans.on_goal_task_verified(db, stid, verify_source=verify_src)
                        except Exception:
                            pass
                else:
                    # Passive read consumes unread reminder (`ack:task:` via `ack_tasks` above) WITHOUT evicting
                    # `verify` or `recent_done` from the right rail; provenance defaults to `implicit_pass` unless already set (e.g. `direct_qa`).
                    imp_src = secretary_prep.VERIFY_SOURCE_IMPLICIT_PASS
                    for tid in ids:
                        stid = str(tid or "").strip()
                        if not stid:
                            continue
                        rd_mids = [
                            str(r["id"])
                            for r in db.execute(
                                """SELECT DISTINCT m.id
                                   FROM bot_matters m
                                   LEFT JOIN bot_matter_links l ON l.matter_id = m.id
                                   WHERE m.bucket='todo' AND m.sub_bucket='recent_done'
                                     AND (m.source_fingerprint = ? OR (l.source_kind='task' AND l.source_id=?))""",
                                (f"task:{stid}", stid),
                            ).fetchall()
                        ]
                        if rd_mids:
                            db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{stid}", imp_src))
                            cur_src_row = db.execute("SELECT value FROM meta WHERE key=?", (f"verify:source:{stid}",)).fetchone()
                            eff_src = str((cur_src_row["value"] if cur_src_row else "") or imp_src).strip() or imp_src
                            for rmid in rd_mids:
                                db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"verify:matter:{rmid}", eff_src))
            except Exception:
                pass
        return res
    if path == "/api/usage/pricing":
        return {"pricing": usage.save_pricing(db, data.get("overrides") or data)}
    if path == "/api/task/queue/add":
        tid = field(data, "id", 120)
        raw_atts = data.get("attachment_ids") if isinstance(data.get("attachment_ids"), list) else None
        items = task_queue.enqueue_message(db, tid, str(data.get("text") or ""), attachment_ids=raw_atts)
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
    if path == "/api/task/queue/steer":
        from .store import steer_task
        tid = field(data, "id", 120)
        msg_id = field(data, "msg_id", 120)
        q_items = task_queue.list_queue(db, tid)
        q_item = next((it for it in q_items if it.get("id") == msg_id), None)
        if q_item is None:
            raise Problem("该排队指令已不存在", 404)
        raw_rev = data.get("revision")
        req_rev = int(raw_rev) if isinstance(raw_rev, int) and type(raw_rev) is int else None
        steer_res = steer_task(
            db,
            tid,
            str(q_item.get("text") or ""),
            revision=req_rev,
            attachment_ids=q_item.get("attachment_ids") if isinstance(q_item.get("attachment_ids"), list) else None,
            source="queue_steer",
        )
        _, remaining = task_queue.remove_queued_message_only(db, tid, msg_id)
        task_queue.mark_merged_items_by_queue_ids(
            db, tid, [msg_id], "running", stage_idx=steer_res.get("stage")
        )
        return {
            "id": tid,
            "queued_messages": remaining,
            "interrupted": bool(steer_res.get("interrupted")),
            "appended": bool(steer_res.get("appended")),
            "finalized": bool(steer_res.get("finalized")),
            "revision": steer_res.get("revision"),
            "steer_feedback": steer_res.get("steer_feedback"),
            "cancel_ids": steer_res.get("cancel_ids") or [],
            "cancel_leases": steer_res.get("cancel_leases") or {},
        }
    if path == "/api/task/question/answer":
        tid = field(data, "id", 120)
        if answer_approval is not None:
            from . import answer_grant, stream_bus
            task_row = answer_grant.apply(db, data, sinfo, answer_approval)
            stream_bus.reset(tid)
            return {"id": tid, "task": task_row}
        opt_idx = data.get("option_index")
        rev = data.get("revision")
        task_row = task_queue.answer_pending_question(
            db,
            tid,
            str(data.get("answer") or ""),
            option_index=int(opt_idx) if opt_idx is not None and str(opt_idx).strip() != "" else None,
            option_id=str(data.get("option_id") or ""),
            revision=int(rev) if rev is not None and str(rev).strip() != "" else None,
            answers=data.get("answers") if isinstance(data.get("answers"), list) else None,
            dismissed=bool(data.get("dismissed")),
        )
        from . import stream_bus
        stream_bus.reset(tid)
        return {"id": tid, "task": task_row}
    if path == "/api/task/browser-grant":
        tid = field(data, "id", 120)
        t_row = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        rev = data.get("revision")
        if rev is not None and str(rev).strip() != "" and int(rev) != int(t_row["revision"]):
            raise Problem("任务状态已更新，请刷新后重试", 409)
        mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
        if mode_row and str(mode_row[0] or "").strip() == "sandbox":
            raise Problem("沙盒受限任务禁止授权访问本机个人浏览器", 403)
        raw_dom = str(data.get("domain") or data.get("url") or "").strip()
        if not raw_dom:
            q_cur = task_queue.get_pending_question(db, tid) or {}
            to_row = db.execute("SELECT value FROM meta WHERE key=?", ("takeover:" + tid,)).fetchone()
            to_obj = json.loads(to_row[0]) if (to_row and to_row[0]) else {}
            raw_dom = str(q_cur.get("domain") or q_cur.get("url") or to_obj.get("local_browser_domain") or to_obj.get("blocked_url") or "").strip()
        remember = bool(data.get("remember_in_line"))
        grant = browser_auth.grant_task_local_browser(
            db,
            task_id=tid,
            line=str(t_row["line"] or "personal"),
            domains=[raw_dom],
            remember_in_line=remember,
            granted_by="button",
        )
        dom_list = "、".join(sp["domain"] for sp in grant["domains"])
        db.execute("DELETE FROM meta WHERE key IN (?, ?)", ("task_question:" + tid, "takeover:" + tid))
        event(
            db,
            tid,
            "browser_grant",
            f"已授权使用本机浏览器访问 {dom_list}" + ("（已在当前工作线记住）" if remember else "（仅限本任务）"),
        )
        if t_row["status"] in ("waiting", "blocked", "paused"):
            event(
                db,
                tid,
                "material",
                f"用户已一键授权本任务通过受控本机浏览器标签组桥接（`apliot-browser ext-*` / `veeco_local_browser_*`）访问 `{dom_list}`。请直接复用已登录会话继续执行。",
            )
            db.execute(
                "UPDATE tasks SET status='queued', lease='', expires=0, tries=0, reason='', wake=0, revision=revision+1, updated=? WHERE id=?",
                (now(), tid),
            )
            work_tracks.auto_sync_entity(db, "task", tid)
            secretary_graph.notify_task_graph_change(db, tid, reason="browser_grant")
            from . import stream_bus
            stream_bus.reset(tid)
        return {"ok": True, "id": tid, "grant": grant, "task": one(db, "SELECT * FROM tasks WHERE id=?", (tid,))}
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
    live_turns = goal_chat_progress.LiveTurns()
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
            sinfo_reply = getattr(self, "_cached_session_info", None)
            if mime == "application/json" and isinstance(payload, dict) and session_scope.is_line_scoped(sinfo_reply):
                payload = session_scope.sanitize_reply_for_session(payload, sinfo_reply)
            hdrs = dict(headers or {})
            if status == 304:
                self.send_response(304)
                if "Cache-Control" not in hdrs:
                    self.send_header("Cache-Control","no-store")
                for k,v in hdrs.items():
                    self.send_header(k,v)
                self.end_headers()
                return
            pre = getattr(self, "_preencoded_payload", None)
            if pre is not None:
                self._preencoded_payload = None
            if isinstance(payload, bytes):
                raw = payload
            elif pre is not None and pre[0] == id(payload):
                raw = pre[1]
            else:
                raw = pack(payload).encode()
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
            if store.is_write_connection(db):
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

        def _maybe_touch_session(self, db, token_hash: str, last_seen_at: int) -> None:
            cur = now()
            if cur - int(last_seen_at or 0) < 300:
                return
            cutoff = cur - 300
            if store.is_write_connection(db):
                try:
                    db.execute(
                        "UPDATE session_meta SET last_seen_at=? WHERE token=? AND last_seen_at<=?",
                        (cur, token_hash, cutoff),
                    )
                except Exception:
                    pass
                return
            def _bg_touch():
                try:
                    with store.tx() as wdb:
                        wdb.execute(
                            "UPDATE session_meta SET last_seen_at=? WHERE token=? AND last_seen_at<=?",
                            (cur, token_hash, cutoff),
                        )
                except Exception:
                    pass
            threading.Thread(target=_bg_touch, daemon=True).start()

        def session(self, db):
            _, eff_local_desktop = self._req_flags()
            cand_tokens = list(cookie_values(self.headers, "apliot"))
            auth_hdr = str(self.headers.get("Authorization") or "").strip()
            if auth_hdr.lower().startswith("bearer "):
                b_tok = auth_hdr[7:].strip()
                if b_tok and b_tok not in cand_tokens:
                    cand_tokens.append(b_tok)
            for raw_token in cand_tokens:
                token_hash = digest(raw_token)
                row = db.execute(
                    """SELECT s.id, s.name, s.until,
                              sm.token AS sm_token,
                              COALESCE(sm.peer_device_id, '') AS peer_device_id,
                              COALESCE(sm.client_kind, 'web') AS client_kind,
                              COALESCE(sm.platform, '') AS platform,
                              COALESCE(sm.access_scope, 'full') AS access_scope,
                              COALESCE(sm.allowed_lines_json, '[]') AS allowed_lines_json,
                              sm.allow_host_exec AS allow_host_exec,
                              COALESCE(sm.last_seen_at, 0) AS last_seen_at
                       FROM sessions s LEFT JOIN session_meta sm ON sm.token=s.token
                       WHERE s.token=? AND s.until>?""",
                    (token_hash, now()),
                ).fetchone()
                if row and (row["name"] != "本机桌面" or eff_local_desktop):
                    if row["name"] != "本机桌面":
                        self._maybe_renew_session(db, token_hash, int(row["until"] or 0))
                    if row["sm_token"]:
                        self._maybe_touch_session(db, token_hash, int(row["last_seen_at"] or 0))
                    try:
                        allowed_lines = json.loads(row["allowed_lines_json"] or "[]")
                        if not isinstance(allowed_lines, list):
                            allowed_lines = []
                    except (ValueError, TypeError):
                        allowed_lines = []
                    sinfo = {
                        "token": token_hash,
                        "id": str(row["id"] or ""),
                        "name": str(row["name"] or ""),
                        "until": int(row["until"] or 0),
                        "peer_device_id": str(row["peer_device_id"] or ""),
                        "client_kind": str(row["client_kind"] or "web"),
                        "platform": str(row["platform"] or ""),
                        "access_scope": str(row["access_scope"] or "full"),
                        "allowed_lines": [str(x) for x in allowed_lines if x],
                        "allow_host_exec": bool(row["allow_host_exec"]) if row["sm_token"] else True,
                    }
                    self._cached_session_info = sinfo
                    req_path = str(getattr(self, "path", "") or "")
                    if req_path:
                        session_scope.enforce_scoped_endpoint_access(
                            db,
                            req_path,
                            str(getattr(self, "command", "GET") or "GET").upper(),
                            getattr(self, "_parsed_request_data", None),
                            sinfo,
                            headers=getattr(self, "headers", None),
                        )
                    return token_hash
            raise Problem("请用配对码登录", 401)

        def session_info(self, db) -> dict:
            cached = getattr(self, "_cached_session_info", None)
            if isinstance(cached, dict) and cached.get("token"):
                return dict(cached)
            self.session(db)
            return dict(getattr(self, "_cached_session_info", {}))

        def start_session(
            self,
            db,
            name,
            *,
            meta: dict | None = None,
            return_token: bool = False,
            replace_tokens: list[str] | set[str] | None = None,
            return_replaced: bool = False,
        ):
            eff_secure, _ = self._req_flags()
            session = uid()+uid()
            cur_ts = now()
            tok_hash = digest(session)
            db.execute("DELETE FROM session_meta WHERE token IN (SELECT token FROM sessions WHERE until<=?)", (cur_ts,))
            db.execute("DELETE FROM sessions WHERE until<=?", (cur_ts,))
            replaced_count = 0
            peer_dev_id = ""
            client_kind = "web"
            peer_plat = ""
            sc = "full"
            al_list: list[str] = []
            al_json = "[]"
            ua_hash = ""
            if isinstance(meta, dict):
                peer_dev_id = str(meta.get("peer_device_id") or "").strip()[:64]
                client_kind = str(meta.get("client_kind") or "web").strip().lower()[:24] or "web"
                peer_plat = str(meta.get("platform") or "").strip()[:24]
                al_list = [str(x) for x in (meta.get("allowed_lines") or []) if str(x or "").strip()]
                al_json = json.dumps(al_list, ensure_ascii=False)
                sc = str(meta.get("access_scope") or "full").strip().lower()
                if sc not in ("full", "lines"):
                    sc = "full"
                ua_hash = str(meta.get("ua_hash") or "").strip()[:64]
            if name == "本机桌面":
                # Keep at most one local desktop session so concurrent/restarted webviews never pile up.
                db.execute("DELETE FROM session_meta WHERE token IN (SELECT token FROM sessions WHERE name='本机桌面')")
                cur_del = db.execute("DELETE FROM sessions WHERE name='本机桌面'")
                replaced_count = int(cur_del.rowcount or 0)
            else:
                to_replace: set[str] = set()
                # L1: Replace any non-local-desktop session token already presented by the re-pairing caller.
                if replace_tokens:
                    cand_hashes = list(dict.fromkeys(str(t).strip() for t in replace_tokens if str(t or "").strip()))
                    if cand_hashes:
                        ph = ",".join("?" for _ in cand_hashes)
                        for r in db.execute(
                            f"SELECT token FROM sessions WHERE token IN ({ph}) AND name!='本机桌面'",
                            cand_hashes,
                        ).fetchall():
                            to_replace.add(str(r[0]))
                # L2: Exact device dedup by stable peer_device_id + client_kind (also revokes stale scope).
                if peer_dev_id:
                    for r in db.execute(
                        """SELECT s.token FROM sessions s JOIN session_meta sm ON sm.token=s.token
                           WHERE sm.peer_device_id=? AND sm.client_kind=? AND s.name!='本机桌面'""",
                        (peer_dev_id, client_kind),
                    ).fetchall():
                        to_replace.add(str(r[0]))
                # L3: Fallback UA dedup only when neither caller nor existing row has a peer_device_id.
                elif ua_hash:
                    want_lines = sorted(al_list) if sc == "lines" else []
                    for r in db.execute(
                        """SELECT s.token, COALESCE(sm.allowed_lines_json, '[]')
                           FROM sessions s JOIN session_meta sm ON sm.token=s.token
                           WHERE sm.peer_device_id='' AND sm.ua_hash=? AND sm.client_kind=?
                             AND s.name=? AND sm.access_scope=? AND s.name!='本机桌面'""",
                        (ua_hash, client_kind, name, sc),
                    ).fetchall():
                        if sc == "lines":
                            try:
                                r_lines = sorted(str(x) for x in json.loads(r[1] or "[]") if str(x or "").strip())
                            except (ValueError, TypeError):
                                r_lines = []
                            if r_lines != want_lines:
                                continue
                        to_replace.add(str(r[0]))
                if to_replace:
                    replaced_count = _delete_sessions_by_tokens(db, to_replace)
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)",(tok_hash,cur_ts+30*86400,uid(),name))
            if isinstance(meta, dict):
                db.execute(
                    """INSERT OR REPLACE INTO session_meta(
                         token, peer_device_id, client_kind, platform, access_scope,
                         allowed_lines_json, allow_host_exec, created_at, last_seen_at, ua_hash
                       ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (
                        tok_hash,
                        peer_dev_id,
                        client_kind,
                        peer_plat,
                        sc,
                        al_json,
                        1 if bool(meta.get("allow_host_exec", sc == "full")) else 0,
                        cur_ts,
                        cur_ts,
                        ua_hash,
                    ),
                )
            cookie_hdr = "apliot="+session+"; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000"+("; Secure" if eff_secure else "")
            if return_token and return_replaced:
                return cookie_hdr, session, replaced_count
            if return_token:
                return cookie_hdr, session
            return cookie_hdr

        def request_data(self, limit=300000):
            n = int(self.headers.get("Content-Length",0))
            if str(getattr(self, "command", "") or "").upper() == "DELETE" and n == 0:
                self._body_consumed = True
                return {}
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

        def _serve_upload_range(self, file_path: Path, mime: str, meta: dict, *, head_only: bool = False, is_poster: bool = False, artifact_audio: bool = False, artifact_media: bool = False, verified_payload=None) -> None:
            st_info = file_path.stat()
            total = len(verified_payload) if verified_payload is not None else int(st_info.st_size)
            etag = f'"{int(st_info.st_mtime_ns):x}-{total:x}"'
            out_headers: dict[str, str] = {
                "Accept-Ranges": "bytes",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "ETag": etag,
            }
            is_art_media = (artifact_media or artifact_audio) and artifacts.is_inline_media_mime(mime)
            if not is_poster and not uploads.is_inline_safe_upload(meta) and not is_art_media:
                fname_safe = quote(str(meta.get("filename") or "file"))
                out_headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{fname_safe}"
                out_headers["Content-Security-Policy"] = "sandbox"
                out_headers["Cache-Control"] = "no-store"
            else:
                out_headers["Content-Security-Policy"] = (
                    "default-src 'self'; script-src 'self'; style-src 'self'; "
                    "connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
                )
                if mime.startswith("image/"):
                    out_headers["Cache-Control"] = "private, max-age=86400, immutable"
                elif mime.startswith("video/"):
                    out_headers["Cache-Control"] = "private, max-age=300"
                else:
                    out_headers["Cache-Control"] = "no-store"

            inm = str(self.headers.get("If-None-Match") or "").strip()
            if inm and not self.headers.get("Range") and (inm == etag or inm == f"W/{etag}" or inm == "*"):
                self.reply(304, b"", mime, headers=out_headers)
                return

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
                elif verified_payload is not None:
                    chunk_bytes = verified_payload[start:start+length]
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
                if verified_payload is not None:
                    self.wfile.write(verified_payload[start:start+length])
                    return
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
            if not post and path in CLOSEUP_ASSET_PATHS:
                file = STATIC / path.lstrip("/")
                if not file.is_file():
                    self.reply(404, {"error": "未找到头像"})
                    return
                self._reply_static(file, "image/webp")
                return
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
            if not post and path in ("/","/i18n.js","/app.js","/views.js","/a2ui.js","/slash_plan.js","/skills.js","/agent.js","/sprites.js","/office_skins.js","/office.js","/browser_live.js","/native_bridge.js","/mobile_codex.js","/onboarding.js","/schema_form.js","/my_workflows.js","/workflow_hub.js","/team.js","/bot_graph.js","/bot_goals.js","/goal_reporting.js","/goal_chat.js","/goal_journey.js","/goal_canvas.js","/bot.js","/debug_panel.js","/app_update.js","/app_update.css","/app.css","/manifest.json","/favicon.png","/icon-180.png","/icon-192.png","/icon-512.png"):
                file = STATIC / (path[1:] or "index.html")
                inject_desktop = bool(path == "/" and eff_local_desktop and not eff_secure and sys.platform == "darwin")
                mime = "application/manifest+json" if path == "/manifest.json" else (mimetypes.guess_type(file)[0] or "application/octet-stream")
                self._reply_static(file, mime, inject_local_desktop=inject_desktop)
                return
            if not post and path=="/health":
                ident = device_identity.get_device_identity(store.root)
                base_health = {
                    "ok": True,
                    "version": app_update.current_version(),
                    "remote_gateway": True,
                    "device_id": ident["device_id"],
                    "device_name": ident["display_name"],
                }
                if eff_local_desktop and not eff_secure:
                    if app_update.PACKAGED_VERSION:
                        base_health["desktop_backend_pid"] = os.getpid()
                    base_health.update({
                        "python": platform.python_version(),
                        "subsystems": get_subsystem_health(),
                        "agent_core": agy_core.core_status(),
                    })
                self.reply(200, base_health)
                return
            if not post and path == "/api/lan-ca.pem":
                ca_pem = lan_tls.read_lan_ca_pem(store.root)
                if not ca_pem:
                    self.reply(404, {"error": "当前节点未启用局域网 TLS 根证书"})
                    return
                self.reply(200, ca_pem.encode("utf-8"), "application/x-pem-file")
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
                if action == "local_browser_action":
                    b_tid = str(body_obj.get("task_id") or "").strip()
                    b_act = str(body_obj.get("action_name") or body_obj.get("browser_action") or body_obj.get("sub_action") or "").strip()
                    if not b_act and body_obj.get("params") is not None:
                        # Fallback when payload used key 'action' overridden by outer RPC envelope
                        b_act = str(body_obj.get("rpc_action") or "").strip()
                    with store.read() as db:
                        t_row = one(db, "SELECT id, line, status FROM tasks WHERE id=?", (b_tid,))
                        if str(t_row["status"] or "") not in ("running", "remote"):
                            raise Problem("仅运行中任务可调用本地浏览器桥接", 403)
                        out = browser_auth.execute_authorized_local_browser_action(
                            db,
                            task_id=b_tid,
                            line=str(t_row["line"] or body_obj.get("line") or "personal"),
                            action=b_act,
                            params=body_obj.get("params") if isinstance(body_obj.get("params"), dict) else {},
                        )
                    self.reply(200, {"result": out})
                    return
                if action == "request_browser_auth":
                    b_tid = str(body_obj.get("task_id") or "").strip()
                    with store.tx() as db:
                        t_row = one(db, "SELECT id, line FROM tasks WHERE id=?", (b_tid,))
                        rec = browser_auth.record_task_auth_request(
                            db,
                            task_id=b_tid,
                            line=str(t_row["line"] or body_obj.get("line") or "personal"),
                            url=str(body_obj.get("url") or ""),
                            reason=str(body_obj.get("reason") or ""),
                        )
                    self.reply(200, {
                        "result": {
                            "ok": True,
                            "queued_auth_card": True,
                            "domain": rec["domain"],
                            "url": rec["url"],
                            "note": "已登记本地浏览器一键授权请求。请简明说明当前阻塞点并结束本轮，工作台将自动向用户弹出『一键授权本机已登录浏览器继续』卡片。",
                        }
                    })
                    return
                if action == "start_daemon":
                    dm = daemons.start_daemon(
                        store,
                        task_id=str(body_obj.get("task_id") or "").strip(),
                        line=str(body_obj.get("line") or "").strip(),
                        label=str(body_obj.get("label") or ""),
                        command=body_obj.get("command"),
                        cwd=str(body_obj.get("cwd") or ""),
                        health_url=str(body_obj.get("health_url") or ""),
                        restart_policy=str(body_obj.get("restart_policy") or "never"),
                        max_restarts=body_obj.get("max_restarts", 3),
                    )
                    self.reply(200, {"result": {"ok": True, "daemon": dm}})
                    return
                if action == "restart_daemon":
                    dm = daemons.restart_daemon(
                        store,
                        str(body_obj.get("daemon_id") or "").strip(),
                        line=str(body_obj.get("line") or "").strip(),
                        task_id=str(body_obj.get("task_id") or "").strip(),
                        reason=str(body_obj.get("reason") or "restarted_by_agent"),
                    )
                    self.reply(200, {"result": {"ok": True, "daemon": dm}})
                    return
                if action == "list_daemons":
                    d_tid = str(body_obj.get("task_id") or "").strip()
                    d_line = str(body_obj.get("line") or "").strip()
                    d_status = str(body_obj.get("status") or "all").strip().lower()
                    items = daemons.list_daemons(
                        store,
                        task_id=d_tid,
                        line=d_line,
                        status=d_status,
                        probe=True,
                        check_health=True,
                    )
                    self.reply(200, {
                        "result": {
                            "scope_line": d_line or "all",
                            "task_id": d_tid,
                            "count": len(items),
                            "running_count": sum(1 for d in items if d.get("status") == "running"),
                            "daemons": items,
                        }
                    })
                    return
                if action == "stop_daemon":
                    dm = daemons.stop_daemon(
                        store,
                        str(body_obj.get("daemon_id") or "").strip(),
                        line=str(body_obj.get("line") or "").strip(),
                        task_id=str(body_obj.get("task_id") or "").strip(),
                        reason=str(body_obj.get("reason") or "stopped_by_agent"),
                    )
                    self.reply(200, {"result": {"ok": True, "daemon": dm}})
                    return
                raise Problem("不支持的 MCP Hub 内部动作")
            if post and path in ("/api/internal/browser/local-action", "/api/internal/browser/request-auth"):
                peer_host = str((self.client_address or ("", 0))[0] or "")
                if not eff_local_desktop or eff_secure or peer_host not in ("127.0.0.1", "::1", "localhost"):
                    self.reply(403, {"error": "本地浏览器内部桥接仅限本机回环调用"})
                    return
                body_obj = self.request_data()
                b_tid = str(body_obj.get("task_id") or "").strip()
                got_cap = str(self.headers.get("X-Veeco-Task-Bridge-Token") or body_obj.get("token") or "").strip()
                if path == "/api/internal/browser/request-auth":
                    with store.tx() as db:
                        verified = browser_auth.verify_task_bridge_capability(db, store.root, task_id=b_tid, token=got_cap)
                        rec = browser_auth.record_task_auth_request(
                            db,
                            task_id=verified["task_id"],
                            line=verified["line"],
                            url=str(body_obj.get("url") or ""),
                            reason=str(body_obj.get("reason") or ""),
                        )
                    self.reply(200, {
                        "ok": True,
                        "queued_auth_card": True,
                        "domain": rec["domain"],
                        "url": rec["url"],
                        "note": "已登记本地浏览器一键授权请求。请简明说明当前阻塞点并结束本轮，工作台将自动向用户弹出『一键授权本机已登录浏览器继续』卡片。",
                    })
                    return
                with store.read() as db:
                    verified = browser_auth.verify_task_bridge_capability(db, store.root, task_id=b_tid, token=got_cap)
                    out = browser_auth.execute_authorized_local_browser_action(
                        db,
                        task_id=verified["task_id"],
                        line=verified["line"],
                        action=str(body_obj.get("action") or ""),
                        params=body_obj.get("params") if isinstance(body_obj.get("params"), dict) else {},
                    )
                self.reply(200, {"ok": True, **out} if isinstance(out, dict) else {"ok": True, "result": out})
                return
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
                with store.read() as db:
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
                with store.read() as db:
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
            if not post and path.startswith("/api/bot/matters/") and path.endswith("/graph-stream"):
                mid = path.removeprefix("/api/bot/matters/").removesuffix("/graph-stream").strip("/")
                with store.read() as db:
                    self.session(db)
                    init_graph = secretary_graph.get_graph(db, mid)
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

                def _write_gsse(ev_name: str, payload_obj: dict) -> None:
                    raw = f"event: {ev_name}\ndata: {json.dumps(payload_obj, ensure_ascii=False)}\n\n".encode("utf-8")
                    self.wfile.write(raw)
                    self.wfile.flush()

                try:
                    _write_gsse("snapshot", init_graph)
                    with secretary_graph.subscribe_graph(mid) as sub_q:
                        started_mono = time.monotonic()
                        while time.monotonic() - started_mono < 600.0:
                            try:
                                ev = sub_q.get(timeout=15.0)
                                _write_gsse(str(ev.get("type") or "update"), ev)
                            except _q_mod.Empty:
                                self.wfile.write(b": keepalive\n\n")
                                self.wfile.flush()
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

                _sse_terminal_statuses = ("done", "blocked", "paused", "waiting")
                try:
                    if t_row["status"] in _sse_terminal_statuses:
                        _write_sse("done", {"tid": tid, "status": t_row["status"], "revision": int(t_row["revision"] or 0)})
                        return
                    with stream_bus.subscribe(tid) as (snap, sub_q):
                        if snap is not None and snap.get("done"):
                            try:
                                with store.read() as db:
                                    chk_row = db.execute("SELECT status,revision FROM tasks WHERE id=?", (tid,)).fetchone()
                            except sqlite3.Error:
                                chk_row = None
                            if chk_row and chk_row["status"] not in _sse_terminal_statuses:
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
                                if not cur_row or cur_row["status"] in _sse_terminal_statuses:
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
            if path.startswith("/api/peers/"):
                is_peer_hop = str(self.headers.get("X-Veeco-Peer-Proxy") or "").strip() == "1"
                if is_peer_hop:
                    self.reply(403, {"error": "禁止多跳跨机代理（A -> B -> C）"})
                    return
                is_gw = str(self.headers.get("X-Veeco-Remote-Gateway") or "").strip() == "1"
                is_read_or_proxy = (
                    (path.startswith("/api/peers/") and "/proxy/" in path)
                    or (not post and path in ("/api/peers/list", "/api/peers/overview"))
                )
                if (is_gw or eff_secure) and not is_read_or_proxy:
                    self.reply(403, {"error": "多端互联配对与拓扑管理仅限本机桌面直接操作"})
                    return
                if path.startswith("/api/peers/") and "/proxy/" in path:
                    rem_p = path.removeprefix("/api/peers/")
                    peer_id, sub_p = rem_p.split("/proxy/", 1)
                    verb_p = str(getattr(self, "command", "POST" if post else "GET") or ("POST" if post else "GET")).upper()
                    sub_path_clean = "/" + sub_p.lstrip("/")
                    qs_p = parse_qs(parsed_url.query)
                    raw_match_p = re.fullmatch(r"/api/artifact/([0-9a-f]{24})/raw", sub_path_clean)
                    pmt_val = str((qs_p.get("pmt") or [""])[0] or "").strip()
                    mt_val = str((qs_p.get("mt") or [""])[0] or "").strip()
                    dl_p = str((qs_p.get("download") or [""])[0]).lower() in ("1", "true", "yes")
                    has_sess_hdr_p = bool(
                        cookie_values(self.headers, "apliot")
                        or str(self.headers.get("Authorization") or "").strip().lower().startswith("bearer ")
                    )
                    use_media_token_only = False
                    if raw_match_p and pmt_val and verb_p in ("GET", "HEAD"):
                        if dl_p or not mt_val:
                            raise Problem("媒体预览令牌参数无效", 403)
                        target_aid_p = raw_match_p.group(1)
                        if has_sess_hdr_p:
                            with store.read() as db:
                                sinfo_p = self.session_info(db)
                                if session_scope.is_line_scoped(sinfo_p) or str(sinfo_p.get("client_kind") or "") == "desktop_peer":
                                    raise Problem("受限协作会话或对端桌面会话无权发起跨机多跳代理", 403)
                        if not html_preview.verify_proxy_media_token(
                            store.root,
                            pmt_val,
                            expected_peer_id=peer_id,
                            expected_aid=target_aid_p,
                            expected_mini_mt=mt_val,
                        ):
                            raise Problem("媒体预览令牌无效或已过期", 403)
                        use_media_token_only = True
                        stripped_q = [(k, v) for k, vs in qs_p.items() if k != "pmt" for v in vs]
                        sub_with_q = sub_path_clean + ("?" + urlencode(stripped_q) if stripped_q else "")
                    else:
                        with store.read() as db:
                            sinfo_p = self.session_info(db)
                            if session_scope.is_line_scoped(sinfo_p) or str(sinfo_p.get("client_kind") or "") == "desktop_peer":
                                raise Problem("受限协作会话或对端桌面会话无权发起跨机多跳代理", 403)
                        sub_with_q = sub_path_clean + ("?" + parsed_url.query if parsed_url.query else "")
                    peers.proxy_peer_request(
                        store,
                        self,
                        peer_id,
                        sub_with_q,
                        method=verb_p,
                        media_token_only=use_media_token_only,
                    )
                    return
                if not post and path == "/api/peers/list":
                    with store.read() as db:
                        sinfo_l = self.session_info(db)
                        if session_scope.is_line_scoped(sinfo_l) or str(sinfo_l.get("client_kind") or "") == "desktop_peer":
                            raise Problem("受限协作会话或对端桌面会话无权读取宿主互联名册", 403)
                        plist = peers.list_peers(db)
                    self.reply(200, {
                        "self": device_identity.get_device_identity(store.root),
                        "peers": plist,
                        "terminal": _terminal_info(data_root=store.root),
                    })
                    return
                if not post and path == "/api/peers/discover":
                    with store.read() as db:
                        self.session(db)
                    self.reply(200, {"discovered": peers.discover_lan_peers(store)})
                    return
                if not post and path == "/api/peers/overview":
                    qs_ov = parse_qs(parsed_url.query)
                    force_ov = str((qs_ov.get("force") or [""])[0]).lower() in ("1", "true", "yes")
                    with store.read() as db:
                        sinfo_ov = self.session_info(db)
                        if session_scope.is_line_scoped(sinfo_ov) or str(sinfo_ov.get("client_kind") or "") == "desktop_peer":
                            raise Problem("受限协作会话或对端桌面会话无权读取宿主互联总览", 403)
                    self.reply(200, peers.get_peers_overview(store, force=force_ov))
                    return
                if post and path in ("/api/peers/pair", "/api/peers/remove", "/api/peers/update"):
                    p_data = self.request_data()
                    self._parsed_request_data = p_data
                    with store.read() as db:
                        self.session(db)
                    if path == "/api/peers/pair":
                        res_pair = peers.pair_with_remote_peer(
                            store,
                            p_data,
                            local_terminal_info=_terminal_info(data_root=store.root),
                        )
                        self.reply(200, res_pair)
                        return
                    if path == "/api/peers/remove":
                        res_rem = peers.remove_peer_host(
                            store,
                            field(p_data, "id", 120),
                            revoke_inbound_sessions=bool(p_data.get("revoke_inbound_sessions", True)),
                        )
                        self.reply(200, res_rem)
                        return
                    if path == "/api/peers/update":
                        pid_u = field(p_data, "id", 120)
                        with store.tx() as db:
                            cur_p = one(db, "SELECT * FROM peer_hosts WHERE id=?", (pid_u,))
                            upd_p = peers.upsert_peer_host(
                                db,
                                peer_id=pid_u,
                                name=str(p_data.get("name") or cur_p["name"]),
                                lan_url=peers.validate_peer_endpoint_url(str(p_data["lan_url"]), channel="lan") if p_data.get("lan_url") else "",
                                remote_url=peers.validate_peer_endpoint_url(str(p_data["remote_url"]), channel="remote") if p_data.get("remote_url") else "",
                                relay_url=peers.validate_peer_endpoint_url(str(p_data["relay_url"]), channel="relay") if p_data.get("relay_url") else "",
                            )
                        self.reply(200, {"ok": True, "peer": upd_p})
                        return
            if post and path == "/api/office/upload" and (self.headers.get_content_type() or "").lower() != "application/json":
                qs = parse_qs(parsed_url.query)
                up_line = str((qs.get("line") or [""])[0] or self.headers.get("X-Veeco-Line") or "").strip()
                up_name = unquote(str((qs.get("filename") or [""])[0] or self.headers.get("X-Veeco-Filename") or "").strip())
                up_kind = str((qs.get("kind") or [""])[0] or self.headers.get("X-Veeco-Kind") or "").strip().lower()
                with store.read() as db:
                    self.session(db)
                    if not up_line or len(up_line) > 64:
                        raise Problem("请选择所属组织线")
                    one(db, "SELECT id FROM lines WHERE id=?", (up_line,))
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
                staged_meta, staged_path = uploads.stage_upload_stream(
                    store.root,
                    up_line,
                    self.rfile,
                    content_len,
                    up_name,
                    allow_file=allow_file,
                    allow_video=allow_video,
                )
                self._body_consumed = True
                try:
                    with store.tx() as db:
                        result = uploads.commit_staged_upload(db, staged_meta)
                except Exception:
                    for rel_key in ("rel", "poster_rel"):
                        rv = staged_meta.get(rel_key)
                        if isinstance(rv, str) and rv:
                            try:
                                (Path(store.root) / rv).unlink(missing_ok=True)
                            except OSError:
                                pass
                    raise
                if result.get("kind") == "image" and result.get("id"):
                    try:
                        line_routing.prewarm_image_async(staged_path, store.root)
                    except Exception:
                        pass
                elif result.get("kind") == "video" and result.get("id"):
                    try:
                        uploads.prewarm_video_keyframes_async(
                            staged_path,
                            result["id"],
                            duration=float(result.get("duration") or 0.0),
                        )
                    except Exception:
                        pass
                self.reply(200, result, headers=headers)
                return
            if post:
                body_limit = (
                    35_000_000 if path in ("/api/office/upload", "/api/artifact/upload")
                    else 300000
                )
                data = self.request_data(limit=body_limit)
                self._parsed_request_data = data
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
            if not post and path == "/api/team/overview":
                with store.read() as db:
                    self.session(db)
                    ov = team.overview(db, store_root=store.root)
                    ov["feishu_proxy"] = feishu_proxy.overview(db, store.root, include_feishu=False)
                    ov["kb"] = feishu_kb.overview(db, store.root)
                feishu_st = ceo_channels.feishu_auth_status(store.root)
                ov["feishu_proxy"]["feishu"] = feishu_st
                ov["connections"] = team_client.get_connection_status()
                ov["feishu"] = feishu_st
                ov["hub_health"] = team_client._quick_hub_healthy(team_client.local_hub_default_url(), timeout=0.4) or {}
                self.reply(200, ov, headers=headers)
                return
            if not post and path == "/api/team/feishu/contacts":
                qs = parse_qs(parsed_url.query)
                q_str = str((qs.get("q") or [""])[0] or "").strip()
                org_id = str((qs.get("org_id") or [""])[0] or "").strip()
                existing_open_ids: set[str] = set()
                with store.read() as db:
                    self.session(db)
                    if org_id:
                        d = team.list_directory(db, org_id)
                        for m in d.get("members") or []:
                            oid = str((m.get("external_identity") or {}).get("feishu_open_id") or "").strip()
                            if oid:
                                existing_open_ids.add(oid)
                res = ceo_channels.search_feishu_contacts(store.root, query=q_str, limit=25)
                for c in res.get("contacts") or []:
                    c["already_added"] = c.get("open_id") in existing_open_ids
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/team/connect/feishu":
                with store.read() as db:
                    self.session(db)
                conn_res = team_client.connect_feishu_team(store, data)
                with store.read() as db:
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                ov["feishu"] = conn_res.get("feishu") or ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {**conn_res, "overview": ov}, headers=headers)
                return
            if post and path == "/api/team/hub/ensure":
                with store.read() as db:
                    self.session(db)
                hub_url = team_client.ensure_local_org_hub(store.root)
                self.reply(200, {"ok": True, "hub_url": hub_url}, headers=headers)
                return
            if post and path == "/api/team/hub/health":
                with store.read() as db:
                    self.session(db)
                res = team_client.hub_health_check(str(data.get("hub_url") or ""))
                self.reply(200, {"ok": True, "hub": res}, headers=headers)
                return
            if post and path == "/api/team/orgs/create":
                with store.read() as db:
                    self.session(db)
                created = team_client.hub_create_org(
                    store,
                    hub_url=str(data.get("hub_url") or ""),
                    name=str(data.get("name") or ""),
                    owner_handle=str(data.get("owner_handle") or ""),
                    owner_display_name=str(data.get("owner_display_name") or ""),
                    owner_feishu_open_id=str(data.get("owner_feishu_open_id") or ""),
                    default_shared_line_name=str(data.get("default_shared_line_name") or "团队协作线"),
                )
                with store.read() as db:
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                ov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {**created, "overview": ov}, headers=headers)
                return
            if post and path == "/api/team/orgs/join":
                with store.read() as db:
                    self.session(db)
                joined = team_client.hub_join_org(
                    store,
                    hub_url=str(data.get("hub_url") or ""),
                    invite_code=str(data.get("invite_code") or ""),
                    user_handle=str(data.get("user_handle") or ""),
                    display_name=str(data.get("display_name") or ""),
                    feishu_open_id=str(data.get("feishu_open_id") or ""),
                )
                with store.read() as db:
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                ov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {**joined, "overview": ov}, headers=headers)
                return
            if post and path == "/api/team/orgs/sync":
                with store.read() as db:
                    self.session(db)
                org_id = field(data, "org_id", 120)
                sync_res = team_client.sync_org_once(store, org_id, force_directory=True)
                with store.read() as db:
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                ov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"sync": sync_res, "overview": ov}, headers=headers)
                return
            if post and path == "/api/team/orgs/invite":
                with store.read() as db:
                    self.session(db)
                org_id = field(data, "org_id", 120)
                inv = team_client.hub_create_invite(
                    store,
                    org_id,
                    {
                        "preset_role": str(data.get("preset_role") or "member"),
                        "max_uses": int(data.get("max_uses") or 5),
                        "ttl_sec": int(data.get("ttl_sec") or 7 * 24 * 3600),
                    },
                )
                self.reply(200, inv, headers=headers)
                return
            if post and path == "/api/team/orgs/capabilities":
                with store.read() as db:
                    self.session(db)
                org_id = field(data, "org_id", 120)
                dir_res = team_client.hub_upsert_capabilities(
                    store,
                    org_id,
                    {
                        "capabilities": data.get("capabilities") or [],
                        "assignments": data.get("assignments") or [],
                        "availability": data.get("availability"),
                    },
                )
                with store.read() as db:
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                self.reply(200, {"directory": dir_res, "overview": ov}, headers=headers)
                return
            if post and path == "/api/team/orgs/shared-lines":
                with store.read() as db:
                    self.session(db)
                org_id = field(data, "org_id", 120)
                sl_res = team_client.hub_create_shared_line(
                    store,
                    org_id,
                    {
                        "name": str(data.get("name") or ""),
                        "description": str(data.get("description") or ""),
                        "visibility": str(data.get("visibility") or "org_all"),
                    },
                )
                with store.read() as db:
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                self.reply(200, {**sl_res, "overview": ov}, headers=headers)
                return
            if post and path == "/api/team/orgs/members/virtual":
                with store.read() as db:
                    self.session(db)
                org_id = field(data, "org_id", 120)
                vm_res = team_client.hub_add_virtual_member(
                    store,
                    org_id,
                    {
                        "display_name": str(data.get("display_name") or ""),
                        "user_handle": str(data.get("user_handle") or ""),
                        "feishu_open_id": str(data.get("feishu_open_id") or ""),
                        "capability_slugs": data.get("capability_slugs") or [],
                    },
                )
                with store.read() as db:
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                self.reply(200, {**vm_res, "overview": ov}, headers=headers)
                return
            if post and path in (
                "/api/team/orgs/prefs",
                "/api/team/lines/bind",
                "/api/team/inquiries/create",
                "/api/team/inquiries/send",
                "/api/team/inquiries/answer",
                "/api/team/inquiries/reject",
                "/api/team/inquiries/cancel",
                "/api/team/inquiries/demo",
                "/api/team/delegations/create",
                "/api/team/delegations/send",
                "/api/team/delegations/accept",
                "/api/team/delegations/reject",
                "/api/team/delegations/deliver",
                "/api/team/delegations/verify",
                "/api/team/delegations/cancel",
                "/api/team/delegations/nudge",
            ):
                should_wake_workers = False
                with store.tx() as db:
                    self.session(db)
                    if path == "/api/team/orgs/prefs":
                        org_rec = team.update_org_prefs(
                            db,
                            field(data, "org_id", 120),
                            auto_send_inquiry=(bool(data["auto_send_inquiry"]) if "auto_send_inquiry" in data else None),
                            status=(str(data["status"]) if "status" in data else None),
                        )
                        out_res = {"org": org_rec}
                    elif path == "/api/team/lines/bind":
                        line_rec = team.bind_line_to_shared_line(
                            db,
                            field(data, "line_id", 120),
                            org_id=str(data.get("org_id") or ""),
                            shared_line_id=str(data.get("shared_line_id") or ""),
                        )
                        out_res = {"line": line_rec}
                    elif path == "/api/team/inquiries/create":
                        src_tid = str(data.get("source_task_id") or data.get("task_id") or "").strip()
                        line_id = str(data.get("line_id") or "").strip()
                        title_str = str(data.get("source_task_title") or "").strip()
                        if src_tid and not line_id:
                            trow = one(db, "SELECT t.line, c.title FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.id=?", (src_tid,))
                            line_id = trow["line"]
                            if not title_str:
                                title_str = trow["title"]
                        inq = team.create_outbound_inquiry(
                            db,
                            line_id=line_id or "personal",
                            source_task_id=src_tid,
                            source_task_title=title_str,
                            target_capability=str(data.get("target_capability") or ""),
                            target_member_id=str(data.get("target_member_id") or ""),
                            question=str(data.get("question") or ""),
                            context_summary=str(data.get("context_summary") or ""),
                            suggested_options=data.get("suggested_options") if isinstance(data.get("suggested_options"), list) else [],
                            urgency=str(data.get("urgency") or "blocking"),
                            timeout_sec=int(data.get("timeout_sec") or 3600),
                            auto_send=(bool(data["auto_send"]) if "auto_send" in data else None),
                        )
                        if src_tid:
                            task_queue.clear_pending_question(db, src_tid)
                        out_res = {"inquiry": inq}
                    elif path == "/api/team/inquiries/send":
                        rev = data.get("revision")
                        inq = team.confirm_send_inquiry(
                            db,
                            field(data, "id", 120),
                            question=(str(data["question"]) if "question" in data else None),
                            context_summary=(str(data["context_summary"]) if "context_summary" in data else None),
                            target_capability=(str(data["target_capability"]) if "target_capability" in data else None),
                            target_member_id=(str(data["target_member_id"]) if "target_member_id" in data else None),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        out_res = {"inquiry": inq}
                    elif path == "/api/team/inquiries/answer":
                        opt_idx = data.get("option_index")
                        rev = data.get("revision")
                        inq = team.answer_inbound_inquiry(
                            db,
                            field(data, "id", 120),
                            option_index=(int(opt_idx) if opt_idx is not None and str(opt_idx).strip() != "" else None),
                            answer_text=str(data.get("answer_text") or data.get("answer") or ""),
                            rationale_summary=str(data.get("rationale_summary") or ""),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        out_res = {"inquiry": inq}
                    elif path == "/api/team/inquiries/reject":
                        rev = data.get("revision")
                        inq = team.reject_inbound_inquiry(
                            db,
                            field(data, "id", 120),
                            reject_code=str(data.get("reject_code") or "owner_declined"),
                            reason_text=str(data.get("reason_text") or ""),
                            suggested_capability=str(data.get("suggested_capability") or ""),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        out_res = {"inquiry": inq}
                    elif path == "/api/team/inquiries/demo":
                        inq = team.create_demo_inbound_inquiry(db, field(data, "org_id", 120))
                        out_res = {"inquiry": inq}
                    elif path == "/api/team/inquiries/cancel":
                        inq = team.cancel_outbound_inquiry(
                            db,
                            field(data, "id", 120),
                            reason=str(data.get("reason") or "owner_took_over"),
                        )
                        out_res = {"inquiry": inq}
                    elif path == "/api/team/delegations/create":
                        dl = team.create_outbound_delegation(
                            db,
                            line_id=str(data.get("line_id") or "personal"),
                            title=str(data.get("title") or ""),
                            brief=str(data.get("brief") or ""),
                            criteria=str(data.get("criteria") or ""),
                            due=str(data.get("due") or ""),
                            target_member_id=str(data.get("target_member_id") or ""),
                            target_capability_slug=str(data.get("target_capability_slug") or data.get("target_capability") or ""),
                            peer_label_hint=str(data.get("peer_label_hint") or ""),
                            goal_id=str(data.get("goal_id") or ""),
                            goal_node_id=str(data.get("goal_node_id") or ""),
                            source_task_id=str(data.get("source_task_id") or ""),
                            auto_send=bool(data.get("auto_send", False)),
                        )
                        out_res = {"delegation": dl}
                    elif path == "/api/team/delegations/send":
                        rev = data.get("revision")
                        dl = team.confirm_send_delegation(
                            db,
                            field(data, "id", 120),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        out_res = {"delegation": dl}
                    elif path == "/api/team/delegations/accept":
                        rev = data.get("revision")
                        dl = team.accept_inbound_delegation(
                            db,
                            field(data, "id", 120),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                            local_line_id=str(data.get("local_line_id") or ""),
                        )
                        should_wake_workers = True
                        out_res = {"delegation": dl}
                    elif path == "/api/team/delegations/reject":
                        rev = data.get("revision")
                        dl = team.reject_inbound_delegation(
                            db,
                            field(data, "id", 120),
                            reason=str(data.get("reason") or data.get("reject_reason") or ""),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        out_res = {"delegation": dl}
                    elif path == "/api/team/delegations/deliver":
                        rev = data.get("revision")
                        dl = team.deliver_inbound_delegation(
                            db,
                            field(data, "id", 120),
                            delivery_summary=str(data.get("delivery_summary") or data.get("summary") or ""),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        out_res = {"delegation": dl}
                    elif path == "/api/team/delegations/verify":
                        rev = data.get("revision")
                        dl = team.verify_outbound_delegation(
                            db,
                            field(data, "id", 120),
                            decision=str(data.get("decision") or "complete"),
                            note=str(data.get("note") or ""),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        should_wake_workers = True
                        out_res = {"delegation": dl}
                    elif path == "/api/team/delegations/nudge":
                        dl = team.nudge_outbound_delegation(
                            db,
                            field(data, "id", 120),
                            message=str(data.get("message") or ""),
                        )
                        out_res = {"delegation": dl}
                    else:
                        rev = data.get("revision")
                        dl = team.cancel_outbound_delegation(
                            db,
                            field(data, "id", 120),
                            reason=str(data.get("reason") or ""),
                            revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                        )
                        out_res = {"delegation": dl}
                    ov = team.overview(db, store_root=store.root)
                ov["connections"] = team_client.get_connection_status()
                team_client.wake_team_sync()
                if should_wake_workers:
                    wake_workers()
                self.reply(200, {**out_res, "overview": ov}, headers=headers)
                return
            if not post and path == "/api/im/feishu/status":
                with store.read() as db:
                    self.session(db)
                self.reply(200, ceo_channels.feishu_auth_status(store.root), headers=headers)
                return
            if post and path == "/api/im/feishu/auth":
                with store.read() as db:
                    self.session(db)
                self.reply(200, ceo_channels.configure_feishu_auth(store.root, data), headers=headers)
                return
            if not post and path == "/api/feishu/proxy/overview":
                since = parse_qs(parsed_url.query, keep_blank_values=True).get("since")
                with store.read() as db:
                    self.session(db)
                    if since is None:
                        pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                    else:
                        scan_at = feishu_proxy.get_config(db)["last_scan_at"]
                        revisions = db.execute("SELECT COALESCE(SUM(revision),0), COUNT(*) FROM feishu_proxy_items").fetchone()
                        version = f"{scan_at}.{revisions[0]}.{revisions[1]}"
                        pov = {} if since == [version] else feishu_proxy.overview(db, include_feishu=False)
                        pov["inbox_version"] = version
                if since is None:
                    pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, pov, headers=headers)
                return
            if path == "/api/feishu/proxy/image":
                with store.read() as db:
                    self.session(db)
                params = data if post else {k: v[0] for k, v in parse_qs(parsed_url.query).items()}
                mime, raw = feishu_proxy.issue_image(store, field(params, "item", 120), field(params, "message", 120),
                    field(params, "key", 200), save=post, revision=params.get("revision"))
                if post:
                    with store.read() as db:
                        pov = feishu_proxy.overview(db, include_feishu=False)
                    self.reply(200, {"proxy": pov}, headers=headers)
                else:
                    self.reply(200, raw, mime=mime, headers=headers)
                return
            if not post and path == "/api/feishu/proxy/thread":
                with store.read() as db:
                    self.session(db)
                item_id = parse_qs(parsed_url.query).get("item", [""])[0]
                self.reply(200, feishu_proxy.recent_chat_messages(store, item_id), headers=headers)
                return
            if post and path == "/api/feishu/proxy/config":
                with store.tx() as db:
                    self.session(db)
                    cfg = feishu_proxy.update_config(db, data if isinstance(data, dict) else {})
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                feishu_proxy.wake_proxy_poll()
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"config": cfg, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/chats/sync":
                with store.read() as db:
                    self.session(db)
                sync_res = feishu_proxy.sync_chats_from_feishu(
                    store,
                    import_shortcuts=bool(data.get("import_shortcuts")),
                )
                with store.read() as db:
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"sync": sync_res, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/chats/watch":
                with store.tx() as db:
                    self.session(db)
                    chat_rec = feishu_proxy.update_chat_watch(
                        db,
                        field(data, "chat_id", 120),
                        watch_mode=(str(data["watch_mode"]) if "watch_mode" in data else None),
                        bound_line_id=(str(data["bound_line_id"]) if "bound_line_id" in data else None),
                    )
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"chat": chat_rec, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/scan":
                with store.read() as db:
                    self.session(db)
                cids = data.get("chat_ids") if isinstance(data.get("chat_ids"), list) else None
                scan_res = feishu_proxy.scan_feishu_once(
                    store,
                    force=bool(data.get("force", True)),
                    sync_chats=bool(data.get("sync_chats", True)),
                    chat_ids=[str(x) for x in cids] if cids else None,
                )
                with store.read() as db:
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"scan": scan_res, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/demo":
                with store.tx() as db:
                    self.session(db)
                    items = feishu_proxy.create_demo_proxy_items(db)
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"items": items, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/policies":
                with store.tx() as db:
                    self.session(db)
                    pol = feishu_proxy.upsert_policy(
                        db,
                        scope_type=str(data.get("scope_type") or "global"),
                        scope_id=str(data.get("scope_id") or ""),
                        max_level=str(data.get("max_level") or "research_draft"),
                        auto_reply_intents=data.get("auto_reply_intents") if isinstance(data.get("auto_reply_intents"), list) else None,
                        budget=data.get("budget") if isinstance(data.get("budget"), dict) else None,
                        require_self_review=data.get("require_self_review") if isinstance(data.get("require_self_review"), dict) else None,
                        cooldown_seconds=int(data.get("cooldown_seconds") or 15),
                        enabled=bool(data.get("enabled", True)),
                    )
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"policy": pol, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/policies/delete":
                with store.tx() as db:
                    self.session(db)
                    res = feishu_proxy.delete_policy(db, field(data, "id", 120))
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {**res, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/items/reply":
                with store.read() as db:
                    self.session(db)
                rev = data.get("revision")
                item_rec = feishu_proxy.send_item_reply(
                    store,
                    field(data, "id", 120),
                    reply_text=(str(data["reply_text"]) if "reply_text" in data else None),
                    reply_in_thread=bool(data.get("reply_in_thread")),
                    revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                )
                with store.read() as db:
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"item": item_rec, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/items/to-task":
                with store.tx() as db:
                    self.session(db)
                    rev = data.get("revision")
                    res = feishu_proxy.promote_item_to_task(
                        db,
                        field(data, "id", 120),
                        line_id=(str(data["line_id"]) if "line_id" in data else None),
                        title=(str(data["title"]) if "title" in data else None),
                        body=(str(data["body"]) if "body" in data else None),
                        confirm_now=bool(data.get("confirm_now", True)),
                        revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                    )
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                if res.get("confirmed"):
                    wake_workers()
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {**res, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/items/to-kb":
                with store.read() as db:
                    self.session(db)
                rev = data.get("revision")
                res = feishu_proxy.save_item_to_kb(
                    store,
                    field(data, "id", 120),
                    tier=str(data.get("tier") or "local_private"),
                    line_id=(str(data["line_id"]) if "line_id" in data else None),
                    revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                )
                with store.read() as db:
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                    kb_ov = feishu_kb.overview(db, store.root)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {**res, "proxy": pov, "kb": kb_ov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/items/context":
                with store.read() as db:
                    self.session(db)
                item = feishu_proxy.supplement_issue(store, field(data, "id", 120),
                    data.get("context", ""), data.get("revision"), document=data.get("document"))
                with store.read() as db:
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                self.reply(200, {"item": item, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/items/dismiss":
                with store.tx() as db:
                    self.session(db)
                    rev = data.get("revision")
                    item_rec = feishu_proxy.dismiss_item(
                        db,
                        field(data, "id", 120),
                        revision=(int(rev) if rev is not None and str(rev).strip() != "" else None),
                    )
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"item": item_rec, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/items/dismiss-batch":
                with store.tx() as db:
                    self.session(db)
                    raw_ids = data.get("item_ids") if isinstance(data.get("item_ids"), list) else None
                    res = feishu_proxy.dismiss_items_batch(
                        db,
                        scope=str(data.get("scope") or "all_actionable"),
                        item_ids=[str(x) for x in raw_ids] if raw_ids else None,
                    )
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {**res, "proxy": pov}, headers=headers)
                return
            if post and path == "/api/feishu/proxy/items/restore":
                with store.tx() as db:
                    self.session(db)
                    item_rec = feishu_proxy.restore_item(db, field(data, "id", 120))
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                pov["feishu"] = ceo_channels.feishu_auth_status(store.root)
                self.reply(200, {"item": item_rec, "proxy": pov}, headers=headers)
                return
            if not post and path == "/api/team/kb/overview":
                qs = parse_qs(parsed_url.query)
                tier_q = str((qs.get("tier") or [""])[0] or "").strip()
                line_q = str((qs.get("line_id") or [""])[0] or "").strip()
                with store.read() as db:
                    self.session(db)
                    kb_ov = feishu_kb.overview(db, store.root, tier=tier_q, line_id=line_q)
                self.reply(200, kb_ov, headers=headers)
                return
            if not post and path == "/api/team/kb/wiki-spaces":
                with store.read() as db:
                    self.session(db)
                spaces = feishu_kb.list_feishu_wiki_spaces()
                self.reply(200, {"spaces": spaces}, headers=headers)
                return
            if post and path == "/api/team/kb/spaces/init":
                with store.read() as db:
                    self.session(db)
                sp = feishu_kb.bind_or_init_feishu_space(
                    store,
                    tier=str(data.get("tier") or "feishu_team"),
                    org_id=str(data.get("org_id") or ""),
                    line_id=str(data.get("line_id") or ""),
                    name=str(data.get("name") or ""),
                    root_kind=str(data.get("root_kind") or "wiki"),
                    wiki_space_id=str(data.get("wiki_space_id") or ""),
                    existing_token_or_url=str(data.get("existing_token_or_url") or ""),
                )
                with store.read() as db:
                    kb_ov = feishu_kb.overview(db, store.root)
                self.reply(200, {"space": sp, "kb": kb_ov}, headers=headers)
                return
            if post and path == "/api/team/kb/entries/create":
                with store.read() as db:
                    self.session(db)
                entry = feishu_kb.create_entry(
                    store,
                    title=str(data.get("title") or ""),
                    content_md=str(data.get("content_md") or ""),
                    tier=str(data.get("tier") or "local_private"),
                    kind=str(data.get("kind") or "pitfall"),
                    line_id=str(data.get("line_id") or "personal"),
                    org_id=str(data.get("org_id") or ""),
                    space_id=str(data.get("space_id") or ""),
                    source_ref=str(data.get("source_ref") or "manual"),
                    sync_remote=bool(data.get("sync_remote")),
                )
                with store.read() as db:
                    kb_ov = feishu_kb.overview(db, store.root)
                self.reply(200, {"entry": entry, "kb": kb_ov}, headers=headers)
                return
            if post and path == "/api/team/kb/entries/sync":
                with store.read() as db:
                    self.session(db)
                entry = feishu_kb.sync_entry_to_feishu(
                    store,
                    field(data, "id", 120),
                    target_token_override=str(data.get("target_token") or ""),
                )
                with store.read() as db:
                    kb_ov = feishu_kb.overview(db, store.root)
                self.reply(200, {"entry": entry, "kb": kb_ov}, headers=headers)
                return
            if post and path == "/api/team/kb/entries/promote-preview":
                with store.read() as db:
                    self.session(db)
                    prev = feishu_kb.preview_promote(
                        db,
                        field(data, "id", 120),
                        target_tier=str(data.get("target_tier") or "feishu_team"),
                    )
                self.reply(200, prev, headers=headers)
                return
            if post and path == "/api/team/kb/entries/promote":
                with store.read() as db:
                    self.session(db)
                res = feishu_kb.promote_entry(
                    store,
                    field(data, "id", 120),
                    target_tier=str(data.get("target_tier") or "feishu_team"),
                    target_space_id=str(data.get("target_space_id") or ""),
                    edited_title=(str(data["edited_title"]) if "edited_title" in data else None),
                    edited_content=(str(data["edited_content"]) if "edited_content" in data else None),
                    sync_remote=bool(data.get("sync_remote", True)),
                )
                with store.read() as db:
                    kb_ov = feishu_kb.overview(db, store.root)
                self.reply(200, {**res, "kb": kb_ov}, headers=headers)
                return
            if not post and path == "/api/bot/v4/workspace":
                qsp = parse_qs(parsed_url.query)
                b_line = (qsp.get("line") or [""])[0]
                b_tab = (qsp.get("tab") or ["todo"])[0]
                b_sub = (qsp.get("sub") or [""])[0]
                b_query = (qsp.get("q") or [""])[0]
                b_owner_bot = (qsp.get("owner_bot") or [""])[0].strip()
                b_sync = (qsp.get("sync") or ["1"])[0] != "0"
                b_rules = (qsp.get("rules") or [""])[0] == "1"
                with store.read() as db:
                    sinfo_ws = self.session_info(db)
                    master_ready = bot_group.has_ready_master_member(db)
                if not master_ready:
                    # Persist the thread before rendering or caching it. A read
                    # snapshot rolls back any lazy initialization on exit.
                    with store.tx() as db:
                        bot_group.ensure_master_member(db, store_root=store.root)
                if b_sync:
                    secretary_prep.sync_matters_if_needed(store, store_root=store.root)
                can_ws_cache = (
                    not b_query
                    and secretary_prep.build_workspace is _ORIG_BUILD_WORKSPACE_FN
                )
                ws_cache_key = None
                if can_ws_cache:
                    ws_wv = _store_cache_version(store)
                    ws_cache_key = (str(store.path), ws_wv, b_line, b_tab, b_sub, b_rules, b_owner_bot, session_scope.session_scope_cache_tag(sinfo_ws))
                    now_m = time.monotonic()
                    with _BOT_WORKSPACE_CACHE_LOCK:
                        ws_hit = _BOT_WORKSPACE_CACHE.get(ws_cache_key)
                    if ws_hit is not None and (now_m - ws_hit[0]) < _BOT_WORKSPACE_CACHE_TTL:
                        ws_bytes, ws_etag = ws_hit[1], ws_hit[2]
                        headers["ETag"] = ws_etag
                        if str(self.headers.get("If-None-Match") or "").strip() == ws_etag:
                            self.reply(304, b"", headers=headers)
                            return
                        self.reply(200, ws_bytes, headers=headers)
                        return
                with store.read() as db:
                    rules_options = {"include_all_rules": True} if b_rules else {}
                    owner_options = {"owner_bot": b_owner_bot} if b_owner_bot else {}
                    res = secretary_prep.build_workspace(
                        db, store_root=store.root, line=b_line, tab=b_tab, sub=b_sub, query=b_query, sync=False,
                        **rules_options,
                        **owner_options,
                    )
                res = session_scope.filter_bot_workspace_for_session(res, sinfo_ws)
                if can_ws_cache and ws_cache_key is not None:
                    ws_bytes = pack(res).encode("utf-8")
                    ws_etag = '"' + hashlib.sha256(ws_bytes).hexdigest()[:20] + '"'
                    with _BOT_WORKSPACE_CACHE_LOCK:
                        if len(_BOT_WORKSPACE_CACHE) >= _BOT_WORKSPACE_CACHE_MAX:
                            _BOT_WORKSPACE_CACHE.clear()
                        _BOT_WORKSPACE_CACHE[ws_cache_key] = (time.monotonic(), ws_bytes, ws_etag)
                    headers["ETag"] = ws_etag
                    if str(self.headers.get("If-None-Match") or "").strip() == ws_etag:
                        self.reply(304, b"", headers=headers)
                        return
                    self.reply(200, ws_bytes, headers=headers)
                    return
                self.reply(200, res, headers=headers)
                return
            if not post and path == "/api/bot/group":
                qsp = parse_qs(parsed_url.query)
                b_line = (qsp.get("line") or [""])[0]
                res = None
                with store.read() as db:
                    sinfo_bg = self.session_info(db)
                    if bot_group.has_ready_master_member(db):
                        res = bot_group.build_group_payload(
                            db, line=b_line, store_root=store.root, ensure_master=False
                        )
                if res is None:
                    with store.tx() as db:
                        res = bot_group.build_group_payload(db, line=b_line, store_root=store.root)
                res = session_scope.filter_bot_group_for_session(res, sinfo_bg)
                bg_bytes = pack(res).encode("utf-8")
                bg_etag = '"' + hashlib.sha256(bg_bytes).hexdigest()[:20] + '"'
                headers["ETag"] = bg_etag
                if str(self.headers.get("If-None-Match") or "").strip() == bg_etag:
                    self.reply(304, b"", headers=headers)
                    return
                self._preencoded_payload = (id(res), bg_bytes)
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/bot/group/members":
                with store.tx() as db:
                    self.session(db)
                    member = bot_group.create_member(db, data if isinstance(data, dict) else {}, store_root=store.root)
                    th = bot_group.ensure_member_thread(db, str(member.get("id") or ""), store_root=store.root)
                    grp = bot_group.build_group_payload(db, store_root=store.root)
                self.reply(200, {"member": member, "thread": th, "bot_group": grp}, headers=headers)
                return
            if post and path == "/api/bot/group/reorder":
                with store.tx() as db:
                    self.session(db)
                    bot_group.reorder_members(db, data, store_root=store.root)
                    grp = bot_group.build_group_payload(db, store_root=store.root, ensure_master=False)
                self.reply(200, {"ok": True, "bot_group": grp}, headers=headers)
                return
            if path.startswith("/api/bot/group/members/"):
                parts = [p for p in path.removeprefix("/api/bot/group/members/").split("/") if p]
                verb = str(getattr(self, "command", "POST") or "POST").upper()
                if len(parts) == 1:
                    mid = parts[0]
                    if verb == "PATCH":
                        with store.tx() as db:
                            self.session(db)
                            member = bot_group.update_member(db, mid, data if isinstance(data, dict) else {}, store_root=store.root)
                            grp = bot_group.build_group_payload(db, store_root=store.root)
                        self.reply(200, {"member": member, "bot_group": grp}, headers=headers)
                        return
                    if verb == "DELETE":
                        with store.tx() as db:
                            self.session(db)
                            res = bot_group.delete_member(db, mid)
                            grp = bot_group.build_group_payload(db, store_root=store.root)
                        self.reply(200, {**res, "bot_group": grp}, headers=headers)
                        return
                elif len(parts) == 2 and parts[1] == "thread" and not post:
                    mid = parts[0]
                    qs = parse_qs(parsed_url.query)
                    is_lite = str((qs.get("lite") or [""])[0]).lower() in ("1", "true", "yes")
                    pair = None
                    history_meta = {"has_more": False, "total_sessions": 0}
                    with store.read() as db:
                        self.session(db)
                        pair = bot_group.read_member_thread(
                            db,
                            mid,
                            store_root=store.root,
                            include_member=not is_lite,
                        )
                        if pair is not None:
                            history_meta = bot_hub.read_bot_thread_history_meta(
                                db, member_id=mid, active_thread_id=str(pair[1].get("id") or "")
                            )
                    if pair is not None:
                        member, th = pair
                    else:
                        with store.tx() as db:
                            th = bot_group.ensure_member_thread(db, mid, store_root=store.root)
                            member = (
                                None
                                if is_lite
                                else bot_group.get_member(db, mid, store_root=store.root)
                            )
                            history_meta = bot_hub.read_bot_thread_history_meta(
                                db, member_id=mid, active_thread_id=str(th.get("id") or "")
                            )
                    mt_res = {"thread": th, "history_meta": history_meta}
                    if not is_lite:
                        mt_res["member"] = member
                    mt_bytes = pack(mt_res).encode("utf-8")
                    mt_etag = '"' + hashlib.sha256(mt_bytes).hexdigest()[:20] + '"'
                    headers["ETag"] = mt_etag
                    if str(self.headers.get("If-None-Match") or "").strip() == mt_etag:
                        self.reply(304, b"", headers=headers)
                        return
                    self._preencoded_payload = (id(mt_res), mt_bytes)
                    self.reply(200, mt_res, headers=headers)
                    return
                elif len(parts) == 3 and parts[1] == "thread" and parts[2] == "history" and not post:
                    mid = parts[0]
                    qs = parse_qs(parsed_url.query, keep_blank_values=True)
                    before_tid = str((qs.get("before_thread_id") or [""])[0] or "").strip()
                    active_tid = str((qs.get("active_thread_id") or [""])[0] or "").strip()
                    try:
                        before_created = int((qs.get("before_msg_created") or ["0"])[0] or 0)
                    except ValueError:
                        before_created = 0
                    try:
                        before_rowid = int((qs.get("before_msg_rowid") or ["0"])[0] or 0)
                    except ValueError:
                        before_rowid = 0
                    try:
                        lim = int((qs.get("limit") or ["24"])[0] or 24)
                    except ValueError:
                        lim = 24
                    with store.read() as db:
                        self.session(db)
                        if not active_tid:
                            pair = bot_group.read_member_thread(db, mid, store_root=store.root)
                            if pair is not None:
                                active_tid = str(pair[1].get("id") or "")
                        hist = bot_hub.read_bot_thread_history(
                            db,
                            member_id=mid,
                            active_thread_id=active_tid,
                            before_thread_id=before_tid,
                            before_msg_created=before_created,
                            before_msg_rowid=before_rowid,
                            limit=lim,
                        )
                    self.reply(200, hist, headers=headers)
                    return
                elif len(parts) == 3 and parts[1] == "thread" and parts[2] == "new" and post:
                    mid = parts[0]
                    with store.tx() as db:
                        self.session(db)
                        th = bot_group.new_member_thread(db, mid, store_root=store.root)
                        member = bot_group.get_member(db, mid, store_root=store.root)
                        grp = bot_group.build_group_payload(db, store_root=store.root)
                        history_meta = bot_hub.read_bot_thread_history_meta(
                            db, member_id=mid, active_thread_id=str(th.get("id") or "")
                        )
                    self.reply(200, {"member": member, "thread": th, "bot_group": grp, "history_meta": history_meta}, headers=headers)
                    return
                elif len(parts) == 2 and parts[1] == "private-context" and post:
                    mid = parts[0]
                    payload = data if isinstance(data, dict) else {}
                    with store.tx() as db:
                        self.session(db)
                        member = bot_group.add_private_context(
                            db,
                            mid,
                            str(payload.get("text") or ""),
                            kind=str(payload.get("kind") or "manual"),
                            update_focus=bool(payload.get("update_focus")),
                        )
                        grp = bot_group.build_group_payload(db, store_root=store.root)
                    self.reply(200, {"member": member, "bot_group": grp}, headers=headers)
                    return
                elif len(parts) == 3 and parts[1] == "private-context" and verb == "DELETE":
                    mid, eid = parts[0], parts[2]
                    with store.tx() as db:
                        self.session(db)
                        member = bot_group.remove_private_context(db, mid, eid)
                        grp = bot_group.build_group_payload(db, store_root=store.root)
                    self.reply(200, {"member": member, "bot_group": grp}, headers=headers)
                    return
            if post and path == "/api/bot/group/shared-memory":
                payload = data if isinstance(data, dict) else {}
                with store.tx() as db:
                    self.session(db)
                    mem = bot_group.add_shared_memory(
                        db,
                        bot_id=str(payload.get("bot_id") or "master"),
                        line=str(payload.get("line") or ""),
                        summary=str(payload.get("summary") or payload.get("text") or ""),
                        kind=str(payload.get("kind") or "manual_pin"),
                        pinned=bool(payload.get("pinned", True)),
                        source_thread_id=str(payload.get("source_thread_id") or ""),
                    )
                    grp = bot_group.build_group_payload(db, store_root=store.root)
                self.reply(200, {"memory": mem, "bot_group": grp}, headers=headers)
                return
            if path.startswith("/api/bot/group/shared-memory/") and str(getattr(self, "command", "GET") or "GET").upper() == "DELETE":
                sm_id = path.removeprefix("/api/bot/group/shared-memory/").strip("/")
                with store.tx() as db:
                    self.session(db)
                    res = bot_group.delete_shared_memory(db, sm_id)
                    grp = bot_group.build_group_payload(db, store_root=store.root)
                self.reply(200, {**res, "bot_group": grp}, headers=headers)
                return
            if post and path == "/api/bot/v4/verify/ack-all":
                with store.tx() as db:
                    self.session(db)
                    if not isinstance(data, dict) or ("revisions" in data and data["revisions"] is None):
                        raise Problem("批量操作参数无效，请刷新后重试")
                    res = secretary_prep.ack_all_verify_matters(
                        db, line=data.get("line", ""), scope=data.get("scope", "verify"),
                        revisions=data.get("revisions"),
                    )
                self.reply(200, res, headers=headers)
                return
            if not post and path == "/api/bot/briefing":
                qsp = parse_qs(parsed_url.query)
                b_line = (qsp.get("line") or [""])[0]
                with store.read() as db:
                    self.session(db)
                secretary_prep.sync_matters_if_needed(store, store_root=store.root)
                with store.read() as db:
                    res = secretary_prep.build_on_demand_briefing(db, line=b_line)
                self.reply(200, res, headers=headers)
                return
            if not post and path == "/api/bot/cooldown":
                qsp = parse_qs(parsed_url.query)
                b_line = (qsp.get("line") or [""])[0]
                inc_hist = (qsp.get("all") or ["0"])[0] == "1"
                with store.read() as db:
                    self.session(db)
                    res = secretary_autonomy.list_cooldown(db, line=b_line, include_history=inc_hist)
                self.reply(200, res, headers=headers)
                return
            if post and path.startswith("/api/bot/cooldown/"):
                parts = [p for p in path.removeprefix("/api/bot/cooldown/").split("/") if p]
                if len(parts) == 2:
                    cd_id, cd_op = parts[0], parts[1]
                    with store.tx() as db:
                        self.session(db)
                        exp_rev = data.get("revision") if isinstance(data, dict) else None
                        reason = str(data.get("reason") or "") if isinstance(data, dict) else ""
                        item = secretary_autonomy.mutate_cooldown(db, cd_id, cd_op, expected_revision=exp_rev, reason=reason)
                        cd_list = secretary_autonomy.list_cooldown(db)
                    self.reply(200, {"item": item, "cooldown": cd_list}, headers=headers)
                    return
            if path == "/api/bot/habits":
                if not post:
                    qsp = parse_qs(parsed_url.query)
                    b_line = (qsp.get("line") or [""])[0]
                    b_bot_id = (qsp.get("bot_id") or [""])[0]
                    b_kind = (qsp.get("kind") or [""])[0]
                    with_revs = (qsp.get("with_revisions") or ["1"])[0] != "0"
                    with store.read() as db:
                        self.session(db)
                        items = secretary_store.list_habits(db, line=b_line, bot_id=b_bot_id, kind=b_kind, with_revisions=with_revs)
                        lessons = secretary_store.list_habit_lessons(db, line=b_line, bot_id=b_bot_id, limit=50)
                    self.reply(200, {"habits": items, "lessons": lessons}, headers=headers)
                    return
                else:
                    payload = data if isinstance(data, dict) else {}
                    with store.tx() as db:
                        self.session(db)
                        rec_rev = bool(payload.get("record_revision", True))
                        hab = secretary_store.create_habit(db, payload, record_revision=rec_rev)
                        line_routing.invalidate_cache()
                        if hab["kind"] == "filter":
                            secretary_prep.apply_filter_habits_to_existing_matters(db)
                        items = secretary_store.list_habits(db, with_revisions=True)
                        lessons = secretary_store.list_habit_lessons(db, limit=50)
                    self.reply(200, {"habit": hab, "habits": items, "lessons": lessons}, headers=headers)
                    return
            if post and path == "/api/bot/habits/parse":
                payload = data if isinstance(data, dict) else {}
                raw_text = str(payload.get("text") or "").strip()
                b_line = str(payload.get("line") or "").strip()
                b_bot_id = str(payload.get("bot_id") or "").strip()
                with store.read() as db:
                    self.session(db)
                    parsed = secretary_autonomy.parse_natural_habit_input(db, raw_text, line=b_line, bot_id=b_bot_id)
                self.reply(200, parsed, headers=headers)
                return
            if path.startswith("/api/bot/routing-corrections/"):
                parts = [p for p in path.removeprefix("/api/bot/routing-corrections/").split("/") if p]
                verb = str(getattr(self, "command", "POST") or "POST").upper()
                if len(parts) == 1 and verb == "PATCH":
                    payload = data if isinstance(data, dict) else {}
                    with store.tx() as db:
                        self.session(db)
                        line_routing.update_routing_correction(
                            db, parts[0], to_line=str(payload.get("to_line") or "").strip(),
                            terms=payload.get("terms"), revision=payload.get("revision"),
                        )
                        corrs = line_routing.list_routing_corrections(db, limit=20)
                    self.reply(200, {"routing_corrections": corrs}, headers=headers)
                    return
                if parts and (verb == "DELETE" or (len(parts) > 1 and parts[1] == "delete") or post):
                    cid = parts[0]
                    with store.tx() as db:
                        self.session(db)
                        res = line_routing.delete_routing_correction(db, cid)
                        corrs = line_routing.list_routing_corrections(db, limit=20)
                    self.reply(200, {**res, "routing_corrections": corrs}, headers=headers)
                    return
            if post and path.startswith("/api/bot/task-tips/"):
                parts = [p for p in path.removeprefix("/api/bot/task-tips/").split("/") if p]
                if len(parts) == 2 and parts[1] == "disable":
                    tid = parts[0]
                    with store.tx() as db:
                        self.session(db)
                        db.execute("UPDATE tips SET state='disabled' WHERE id=?", (tid,))
                    self.reply(200, {"ok": True, "id": tid}, headers=headers)
                    return
            if path.startswith("/api/bot/habits/"):
                parts = [p for p in path.removeprefix("/api/bot/habits/").split("/") if p]
                if parts:
                    hid = parts[0]
                    sub_op = parts[1] if len(parts) > 1 else ""
                    verb = str(getattr(self, "command", "POST") or "POST").upper()
                    if not post and sub_op == "revisions":
                        with store.read() as db:
                            self.session(db)
                            revs = secretary_store.list_habit_revisions(db, hid)
                        self.reply(200, {"revisions": revs}, headers=headers)
                        return
                    if verb == "DELETE" or sub_op == "delete":
                        payload = data if isinstance(data, dict) else {}
                        qsp = parse_qs(parsed_url.query)
                        reason = str(payload.get("reason") or (qsp.get("reason") or [""])[0] or "").strip()
                        if "prevent_recurrence" in payload:
                            prev_rec = bool(payload.get("prevent_recurrence"))
                        elif "prevent_recurrence" in qsp:
                            prev_rec = (qsp.get("prevent_recurrence") or ["1"])[0] != "0"
                        else:
                            prev_rec = True
                        with store.tx() as db:
                            self.session(db)
                            res = secretary_store.delete_habit(db, hid, reason=reason, prevent_recurrence=prev_rec)
                            line_routing.invalidate_cache()
                            items = secretary_store.list_habits(db, with_revisions=True)
                            lessons = secretary_store.list_habit_lessons(db, limit=50)
                        self.reply(200, {**res, "habits": items, "lessons": lessons}, headers=headers)
                        return
                    if verb in ("PATCH", "POST") and sub_op in ("", "update"):
                        payload = data if isinstance(data, dict) else {}
                        with store.tx() as db:
                            self.session(db)
                            prev_hab = secretary_store.get_habit(db, hid)
                            hab, rev = secretary_store.update_habit(db, hid, payload, return_revision=True)
                            line_routing.invalidate_cache()
                            if hab["kind"] == "filter" or (prev_hab and prev_hab.get("kind") == "filter"):
                                secretary_prep.apply_filter_habits_to_existing_matters(db)
                            items = secretary_store.list_habits(db, with_revisions=True)
                            lessons = secretary_store.list_habit_lessons(db, limit=50)
                        self.reply(200, {"habit": hab, "revision": rev, "habits": items, "lessons": lessons}, headers=headers)
                        return
            if path == "/api/bot/habit-lessons" and not post:
                qsp = parse_qs(parsed_url.query)
                b_line = (qsp.get("line") or [""])[0]
                enabled_only = (qsp.get("enabled_only") or ["0"])[0] == "1"
                with store.read() as db:
                    self.session(db)
                    lessons = secretary_store.list_habit_lessons(db, line=b_line, enabled_only=enabled_only, limit=60)
                self.reply(200, {"lessons": lessons}, headers=headers)
                return
            if path.startswith("/api/bot/habit-lessons/"):
                parts = [p for p in path.removeprefix("/api/bot/habit-lessons/").split("/") if p]
                if parts:
                    rid = parts[0]
                    sub_op = parts[1] if len(parts) > 1 else ""
                    verb = str(getattr(self, "command", "POST") or "POST").upper()
                    if post and sub_op == "restore":
                        with store.tx() as db:
                            self.session(db)
                            res = secretary_store.restore_revoked_habit(db, rid)
                            if res["habit"]["kind"] == "filter":
                                secretary_prep.apply_filter_habits_to_existing_matters(db)
                            items = secretary_store.list_habits(db, with_revisions=True)
                            lessons = secretary_store.list_habit_lessons(db, limit=50)
                        self.reply(200, {**res, "habits": items, "lessons": lessons}, headers=headers)
                        return
                    if verb == "DELETE" or sub_op == "delete":
                        with store.tx() as db:
                            self.session(db)
                            res = secretary_store.delete_habit_lesson(db, rid)
                            lessons = secretary_store.list_habit_lessons(db, limit=50)
                        self.reply(200, {**res, "lessons": lessons}, headers=headers)
                        return
                    if verb in ("PATCH", "POST") and sub_op in ("", "update"):
                        payload = data if isinstance(data, dict) else {}
                        with store.tx() as db:
                            self.session(db)
                            les = secretary_store.update_habit_lesson(db, rid, payload)
                            lessons = secretary_store.list_habit_lessons(db, limit=50)
                        self.reply(200, {"lesson": les, "lessons": lessons}, headers=headers)
                        return
            if not post and path == "/api/bot/proposals":
                qsp = parse_qs(parsed_url.query)
                b_line = (qsp.get("line") or [""])[0]
                with store.read() as db:
                    self.session(db)
                    props = secretary_store.list_proposals(db, line=b_line)
                self.reply(200, {"proposals": props}, headers=headers)
                return
            if post and path.startswith("/api/bot/proposals/"):
                parts = [p for p in path.removeprefix("/api/bot/proposals/").split("/") if p]
                if len(parts) == 2:
                    pid, p_op = parts[0], parts[1]
                    payload = data if isinstance(data, dict) else {}
                    with store.tx() as db:
                        self.session(db)
                        exp_rev = payload.get("revision")
                        reason = str(payload.get("reason") or "").strip()
                        prop = secretary_autonomy.mutate_proposal(db, pid, p_op, expected_revision=exp_rev, reason=reason)
                        props = secretary_store.list_proposals(db)
                        lessons = secretary_store.list_habit_lessons(db, limit=50)
                    self.reply(200, {"proposal": prop, "proposals": props, "lessons": lessons}, headers=headers)
                    return
            if path.startswith("/api/bot/matters/"):
                parts = [p for p in path.removeprefix("/api/bot/matters/").split("/") if p]
                if len(parts) == 1 and not post:
                    qsp = parse_qs(parsed_url.query)
                    fnode = (qsp.get("node") or [""])[0]
                    det = None
                    with store.read() as db:
                        self.session(db)
                        if not secretary_prep.matter_detail_needs_write(db, parts[0]):
                            det = secretary_prep.get_matter_detail(
                                db, parts[0], store_root=store.root, focus_node_id=fnode, read_only=True
                            )
                    if det is None:
                        with store.tx() as db:
                            det = secretary_prep.get_matter_detail(
                                db, parts[0], store_root=store.root, focus_node_id=fnode, read_only=False
                            )
                    self.reply(200, det, headers=headers)
                    return
                if len(parts) == 2 and parts[1] == "action" and post:
                    with store.tx() as db:
                        self.session(db)
                        res = secretary_prep.execute_matter_action(db, parts[0], data if isinstance(data, dict) else {}, store_root=store.root)
                    if res.get("task_id"):
                        wake_workers()
                    self.reply(200, res, headers=headers)
                    return
                if len(parts) == 2 and parts[1] == "graph":
                    if not post:
                        qsp = parse_qs(parsed_url.query)
                        fnode = (qsp.get("node") or [""])[0]
                        with store.tx() as db:
                            self.session(db)
                            g = secretary_graph.get_graph(db, parts[0], sync_external=True, focus_node_id=fnode)
                        self.reply(200, g, headers=headers)
                        return
                    else:
                        with store.tx() as db:
                            self.session(db)
                            g = secretary_graph.upsert_matter_graph(
                                db,
                                parts[0],
                                nodes=data.get("nodes") if isinstance(data, dict) and isinstance(data.get("nodes"), list) else [],
                                edges=data.get("edges") if isinstance(data, dict) and isinstance(data.get("edges"), list) else [],
                                replace=bool(data.get("replace")) if isinstance(data, dict) else False,
                            )
                        self.reply(200, g, headers=headers)
                        return
                if len(parts) == 4 and parts[1] == "nodes" and parts[3] == "live" and not post:
                    with store.read() as db:
                        self.session(db)
                        snap = secretary_graph.get_node_live_snapshot(db, parts[0], parts[2], store_root=store.root)
                    self.reply(200, snap, headers=headers)
                    return
                if len(parts) == 4 and parts[1] == "nodes" and parts[3] == "control" and post:
                    with store.tx() as db:
                        self.session(db)
                        op = str(data.get("op") or data.get("action") or "") if isinstance(data, dict) else ""
                        note = str(data.get("note") or "") if isinstance(data, dict) else ""
                        res = secretary_graph.control_node(db, parts[0], parts[2], op, note=note)
                    op_norm = op.strip().lower()
                    if op_norm in ("resume", "retry", "unblock"):
                        wake_workers()
                    elif op_norm == "pause":
                        cancel_tid = str((res.get("node") or {}).get("linked_task_id") or "").strip() if isinstance(res, dict) else ""
                        if cancel_tid:
                            cancel_task_process(cancel_tid)
                    self.reply(200, res, headers=headers)
                    return
            if not post and path == "/api/bot/overview":
                qsp = parse_qs(parsed_url.query)
                b_line = (qsp.get("line") or [""])[0]
                b_source = (qsp.get("source") or [""])[0]
                b_query = (qsp.get("q") or [""])[0]
                with store.read() as db:
                    self.session(db)
                    res = bot_hub.overview(db, store_root=store.root, line=b_line, source=b_source, query=b_query)
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/bot/config":
                with store.tx() as db:
                    self.session(db)
                    cfg = bot_hub.update_config(db, data if isinstance(data, dict) else {})
                    ov = bot_hub.overview(db, store_root=store.root)
                self.reply(200, {"config": cfg, "overview": ov}, headers=headers)
                return
            legacy_dispatch = post and path == "/api/bot/dispatch"
            if legacy_dispatch:
                # Keep old request/response shapes but route through the same
                # authenticated turn. No text or attachment shortcut to a draft.
                dispatch_mode = str(data.get("mode") or "auto").strip().lower()
                legacy_attachments = data.get("attachment_ids")
                if not isinstance(legacy_attachments, list):
                    legacy_attachments = data.get("attachments")
                data = {**data, "page_context":"bot", "message":data.get("text") or "",
                        "attachment_ids":legacy_attachments, "remember_selection":False,
                        "workspace_action":dispatch_mode if dispatch_mode in ("briefing","chat") else ""}
                self._parsed_request_data = data
                path = "/api/agent/chat"
            if post and path == "/api/bot/ack-all":
                with store.tx() as db:
                    self.session(db)
                    res = bot_hub.ack_all(db, str(data.get("scope") or "done"), line=str(data.get("line") or ""))
                    ov = bot_hub.overview(db, store_root=store.root)
                self.reply(200, {**res, "overview": ov}, headers=headers)
                return
            if post and path == "/api/bot/policy/rule":
                with store.tx() as db:
                    self.session(db)
                    cfg = bot_hub.mutate_policy_rule(db, data if isinstance(data, dict) else {})
                    ov = bot_hub.overview(db, store_root=store.root)
                self.reply(200, {"config": cfg, "overview": ov}, headers=headers)
                return
            if not post and path == "/api/bot/thread":
                qs = parse_qs(parsed_url.query)
                is_lite = str((qs.get("lite") or [""])[0]).lower() in ("1", "true", "yes")
                th = None
                ov = None
                history_meta = {"has_more": False, "total_sessions": 0}
                with store.read() as db:
                    self.session(db)
                    th = bot_hub.read_bot_thread(db)
                    if th is not None:
                        if not is_lite:
                            ov = bot_hub.overview(db, store_root=store.root)
                        history_meta = bot_hub.read_bot_thread_history_meta(
                            db, member_id="master", active_thread_id=str(th.get("id") or "")
                        )
                if th is None:
                    with store.tx() as db:
                        th = bot_hub.ensure_bot_thread(db, store_root=store.root)
                        if not is_lite:
                            ov = bot_hub.overview(db, store_root=store.root)
                        history_meta = bot_hub.read_bot_thread_history_meta(
                            db, member_id="master", active_thread_id=str(th.get("id") or "")
                        )
                bt_res = {"thread": th, "history_meta": history_meta}
                if not is_lite:
                    bt_res["overview"] = ov
                bt_bytes = pack(bt_res).encode("utf-8")
                bt_etag = '"' + hashlib.sha256(bt_bytes).hexdigest()[:20] + '"'
                headers["ETag"] = bt_etag
                if str(self.headers.get("If-None-Match") or "").strip() == bt_etag:
                    self.reply(304, b"", headers=headers)
                    return
                self._preencoded_payload = (id(bt_res), bt_bytes)
                self.reply(200, bt_res, headers=headers)
                return
            if not post and path == "/api/bot/thread/history":
                qs = parse_qs(parsed_url.query, keep_blank_values=True)
                mid = str((qs.get("member_id") or ["master"])[0] or "master").strip() or "master"
                before_tid = str((qs.get("before_thread_id") or [""])[0] or "").strip()
                active_tid = str((qs.get("active_thread_id") or [""])[0] or "").strip()
                try:
                    before_created = int((qs.get("before_msg_created") or ["0"])[0] or 0)
                except ValueError:
                    before_created = 0
                try:
                    before_rowid = int((qs.get("before_msg_rowid") or ["0"])[0] or 0)
                except ValueError:
                    before_rowid = 0
                try:
                    lim = int((qs.get("limit") or ["24"])[0] or 24)
                except ValueError:
                    lim = 24
                with store.read() as db:
                    self.session(db)
                    if not active_tid:
                        cur_th = bot_hub.read_bot_thread(db) if mid == "master" else None
                        if cur_th is not None:
                            active_tid = str(cur_th.get("id") or "")
                        elif mid != "master":
                            pair = bot_group.read_member_thread(db, mid, store_root=store.root)
                            if pair is not None:
                                active_tid = str(pair[1].get("id") or "")
                    hist = bot_hub.read_bot_thread_history(
                        db,
                        member_id=mid,
                        active_thread_id=active_tid,
                        before_thread_id=before_tid,
                        before_msg_created=before_created,
                        before_msg_rowid=before_rowid,
                        limit=lim,
                    )
                self.reply(200, hist, headers=headers)
                return
            if post and path == "/api/bot/thread/new":
                with store.tx() as db:
                    self.session(db)
                    th = bot_hub.new_bot_thread(db, store_root=store.root)
                    ov = bot_hub.overview(db, store_root=store.root)
                    history_meta = bot_hub.read_bot_thread_history_meta(
                        db, member_id="master", active_thread_id=str(th.get("id") or "")
                    )
                self.reply(200, {"thread": th, "overview": ov, "history_meta": history_meta}, headers=headers)
                return
            if post and path == "/api/line/route-preview":
                with store.read() as db:
                    self.session(db)
                raw_ctx_paths = data.get("ctx_paths") if isinstance(data.get("ctx_paths"), list) else []
                raw_att_names = data.get("attachment_names") if isinstance(data.get("attachment_names"), list) else []
                raw_att_ids = (
                    data.get("attachment_ids")
                    if isinstance(data.get("attachment_ids"), list)
                    else (data.get("attachments") if isinstance(data.get("attachments"), list) else [])
                )
                req_agent = str(data.get("agent") or "").strip()
                req_mp = data.get("model_params") if isinstance(data.get("model_params"), dict) else None
                decision = line_routing.analyze_line_routing_outside_tx(
                    store,
                    str(data.get("text") or data.get("body") or ""),
                    title=str(data.get("title") or ""),
                    explicit_line=str(data.get("line") or ""),
                    line_locked=bool(data.get("line_locked")),
                    focused_line=str(data.get("focused_line") or ""),
                    thread_id=str(data.get("thread_id") or ""),
                    ctx_paths=[str(p) for p in raw_ctx_paths if str(p or "").strip()],
                    has_attachments=bool(data.get("has_attachments") or raw_att_ids),
                    attachment_names=[str(n) for n in raw_att_names if str(n or "").strip()],
                    attachment_ids=[str(a) for a in raw_att_ids if str(a or "").strip()],
                    allow_ocr=True,
                    allow_llm=True,
                    agent=req_agent,
                    model_params=req_mp,
                )
                self.reply(200, decision, headers=headers)
                return
            if (
                post
                and path in ("/api/candidate", "/api/candidate/run")
                and (bool(data.get("auto_line")) or not str(data.get("line") or "").strip())
                and not (isinstance(data.get("routing_decision"), dict) and str(data["routing_decision"].get("line") or "").strip())
            ):
                with store.read() as db:
                    self.session(db)
                raw_ctx_paths = data.get("ctx_paths") if isinstance(data.get("ctx_paths"), list) else []
                raw_att_names = data.get("attachment_names") if isinstance(data.get("attachment_names"), list) else []
                raw_att_ids = data.get("attachments") if isinstance(data.get("attachments"), list) else []
                req_agent = str(data.get("agent") or "").strip()
                req_mp = data.get("model_params") if isinstance(data.get("model_params"), dict) else None
                preview_attempted = bool(data.get("route_preview_attempted"))
                pre_rt = line_routing.analyze_line_routing_outside_tx(
                    store,
                    str(data.get("body") or ""),
                    title=str(data.get("title") or ""),
                    explicit_line=str(data.get("line") or ""),
                    line_locked=False,
                    focused_line=str(data.get("focused_line") or ""),
                    thread_id=str(data.get("thread_id") or ""),
                    ctx_paths=[str(p) for p in raw_ctx_paths if str(p or "").strip()],
                    has_attachments=bool(raw_att_ids),
                    attachment_names=[str(n) for n in raw_att_names if str(n or "").strip()],
                    attachment_ids=[str(a) for a in raw_att_ids if str(a or "").strip()],
                    allow_ocr=True,
                    allow_llm=not preview_attempted,
                    agent=req_agent,
                    model_params=req_mp,
                )
                if pre_rt and str(pre_rt.get("line") or "").strip():
                    data = {**data, "_orig_line": str(data.get("line") or ""), "line": str(pre_rt["line"]), "routing_decision": pre_rt}
            if post and path == "/api/task/reassign-line":
                with store.tx() as db:
                    session = self.session(db)
                    item_id = field(data, "id", 120)
                    target_line = field(data, "line", 64)
                    res = line_routing.reassign_task_line(
                        db,
                        item_id,
                        target_line,
                        record_learning=bool(data.get("record_learning", True)),
                    )
                    secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                    ov = bot_hub.overview(db, store_root=store.root)
                    st_obj = snapshot(db, store.root, local_desktop=eff_local_desktop)
                    st_payload = {**st_obj, "devices": devices(db, session)}
                    req_tid = str(data.get("thread_id") or "").strip()
                    refreshed_thread = (
                        agent_core.get_thread(db, req_tid)
                        if req_tid and db.execute("SELECT 1 FROM agent_threads WHERE id=?", (req_tid,)).fetchone()
                        else None
                    )
                out_payload = {**res, "overview": ov, "state": st_payload}
                if refreshed_thread is not None:
                    out_payload["thread"] = refreshed_thread
                self.reply(200, out_payload, headers=headers)
                return
            if post and path == "/api/bot/thread/record-task":
                with store.tx() as db:
                    session = self.session(db)
                    raw_att_ids = data.get("attachment_ids") if isinstance(data.get("attachment_ids"), list) else []
                    cand_id = str(data.get("candidate_id") or "")
                    task_id = str(data.get("task_id") or "")
                    confirmed = bool(data.get("confirmed"))
                    th = bot_hub.record_task_in_bot_thread(
                        db,
                        thread_id=str(data.get("thread_id") or ""),
                        bot_id=str(data.get("bot_id") or data.get("owner_bot_id") or ""),
                        user_text=str(data.get("user_text") or ""),
                        target_line=str(data.get("line") or ""),
                        candidate_id=cand_id,
                        task_id=task_id,
                        confirmed=confirmed,
                        attachment_ids=raw_att_ids or None,
                        preserve_active_thread=bool(data.get("preserve_active_thread")),
                        merge_info=data.get("merge_info") if isinstance(data.get("merge_info"), dict) else None,
                        followup_info=data.get("followup_info") if isinstance(data.get("followup_info"), dict) else None,
                        sequence_info=data.get("sequence_info") if isinstance(data.get("sequence_info"), dict) else None,
                        parallel_info=data.get("parallel_info") if isinstance(data.get("parallel_info"), dict) else None,
                        routing_info=data.get("routing_info") if isinstance(data.get("routing_info"), dict) else None,
                        store_root=store.root,
                    )
                    secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                    item_id = task_id or cand_id
                    synced_matter = (
                        secretary_store.find_matter_by_link(db, "task" if confirmed else "candidate", item_id)
                        or secretary_store.find_matter_by_link(db, "candidate" if confirmed else "task", item_id)
                    ) if item_id else None
                    ov = bot_hub.overview(db, store_root=store.root)
                    grp = bot_group.build_group_payload(db, store_root=store.root)
                    st_obj = snapshot(db, store.root, local_desktop=eff_local_desktop)
                    st_payload = {**st_obj, "devices": devices(db, session)}
                self.reply(
                    200,
                    {"thread": th, "overview": ov, "matter": synced_matter, "bot_group": grp, "state": st_payload},
                    headers=headers,
                )
                return
            if post and path == "/api/team/kb/entries/validate":
                with store.tx() as db:
                    self.session(db)
                    entry = feishu_kb.record_validation(db, field(data, "id", 120))
                    kb_ov = feishu_kb.overview(db, store.root)
                self.reply(200, {"entry": entry, "kb": kb_ov}, headers=headers)
                return
            if post and path == "/api/team/kb/entries/compile-skill":
                with store.read() as db:
                    self.session(db)
                skill_entry = feishu_kb.compile_skill_draft(
                    store,
                    field(data, "id", 120),
                    sync_remote=bool(data.get("sync_remote")),
                )
                with store.read() as db:
                    kb_ov = feishu_kb.overview(db, store.root)
                self.reply(200, {"entry": skill_entry, "kb": kb_ov}, headers=headers)
                return
            if post and path == "/api/team/kb/entries/delete":
                with store.read() as db:
                    self.session(db)
                res = feishu_kb.delete_entry(store, field(data, "id", 120))
                with store.read() as db:
                    kb_ov = feishu_kb.overview(db, store.root)
                self.reply(200, {**res, "kb": kb_ov}, headers=headers)
                return
            if not post and path == "/api/browser/auth-policy":
                if not eff_local_desktop and eff_secure:
                    pass
                with store.read() as db:
                    self.session(db)
                    pol = browser_auth.list_all_policies(db)
                self.reply(200, {**pol, "probe": browser_auth.probe_local_browsers(), "ext_bridge": ext_bridge.status_snapshot()}, headers=headers)
                return
            if post and path == "/api/browser/auth-policy/save":
                saved_rule = None
                with store.tx() as db:
                    self.session(db)
                    if data.get("global_default_mode"):
                        browser_auth.set_global_default_mode(db, str(data.get("global_default_mode") or ""))
                    if data.get("domain"):
                        req_line = str(data.get("line") or "personal").strip() or "personal"
                        one(db, "SELECT id FROM lines WHERE id=?", (req_line,))
                        saved_rule = browser_auth.upsert_domain_rule(
                            db,
                            line=req_line,
                            domain=str(data.get("domain") or ""),
                            channel=str(data.get("channel") or "ext_bridge"),
                            match_subdomains=data.get("match_subdomains") if isinstance(data.get("match_subdomains"), bool) else None,
                            line_default_mode=str(data.get("line_default_mode") or ""),
                        )
                    pol = browser_auth.list_all_policies(db)
                self.reply(200, {"ok": True, "rule": saved_rule, **pol, "probe": browser_auth.probe_local_browsers()}, headers=headers)
                return
            if post and path == "/api/browser/auth-policy/delete":
                with store.tx() as db:
                    self.session(db)
                    req_line = str(data.get("line") or "personal").strip() or "personal"
                    removed = browser_auth.remove_domain_rule(
                        db,
                        line=req_line,
                        rule_id_or_domain=str(data.get("id") or data.get("domain") or ""),
                    )
                    pol = browser_auth.list_all_policies(db)
                self.reply(200, {"ok": True, "removed": removed, **pol}, headers=headers)
                return
            if not post and path == "/api/browser/ext/status":
                with store.read() as db:
                    self.session(db)
                self.reply(200, ext_bridge.status_snapshot(), headers=headers)
                return
            if post and path == "/api/browser/ext/reveal":
                import subprocess
                with store.read() as db:
                    sinfo = self.session(db)
                if (
                    session_scope.is_line_scoped(sinfo)
                    or str(sinfo.get("client_kind") or "") == "desktop_peer"
                    or self.headers.get("X-Veeco-Peer-Proxy") == "1"
                    or not eff_local_desktop
                ):
                    raise Problem("仅支持在本机桌面直接打开扩展目录", 403)
                ext_dir = Path(ext_bridge.extension_dir()).resolve()
                if not ext_dir.is_dir():
                    raise Problem("未找到扩展目录", 404)
                if sys.platform == "darwin":
                    subprocess.Popen(
                        ["open", "-R", str(ext_dir)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                elif sys.platform.startswith("linux"):
                    subprocess.Popen(
                        ["xdg-open", str(ext_dir)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                self.reply(200, {"ok": True, "extension_dir": str(ext_dir)}, headers=headers)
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
                with store.read() as db:
                    self.session(db)
                    line_rows = rows(db, "SELECT id, name FROM lines ORDER BY id")
                    slot_scope = get_browser_slot_scope(db)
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
                    "slot_scope": slot_scope,
                    "default_bg_mode": browser_pool.default_bg_mode(),
                    "ext_bridge": ext_bridge.status_snapshot(),
                }, headers=headers)
                return
            if not post and path.startswith("/api/browser/frame/"):
                with store.read() as db:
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
            if post and path == "/api/composer/import-local-files":
                with store.tx() as db:
                    self.session(db)
                peer_host = str((self.client_address or ("", 0))[0] or "")
                if not eff_local_desktop or eff_secure or peer_host not in ("127.0.0.1", "::1", "localhost"):
                    self.reply(200, {"ok": False, "local_only": True, "attachments": []}, headers=headers)
                    return
                target_line = field(data, "line", 64) if isinstance(data, dict) else ""
                raw_paths = data.get("paths") if isinstance(data, dict) and isinstance(data.get("paths"), list) else []
                payloads = uploads.read_local_files_for_upload(raw_paths)
                saved = []
                if payloads:
                    with store.tx() as db:
                        for item in payloads:
                            try:
                                saved.append(uploads.save_upload_bytes(
                                    db,
                                    store.root,
                                    target_line,
                                    item["raw"],
                                    item["filename"],
                                    allow_file=bool(item.get("allow_file")),
                                    allow_video=bool(item.get("allow_video")),
                                ))
                            except Problem:
                                continue
                self.reply(200, {"ok": True, "attachments": saved}, headers=headers)
                return
            if post and path == "/api/composer/clipboard-media":
                with store.tx() as db:
                    self.session(db)
                peer_host = str((self.client_address or ("", 0))[0] or "")
                if not eff_local_desktop or eff_secure or peer_host not in ("127.0.0.1", "::1", "localhost"):
                    self.reply(200, {"ok": False, "local_only": True, "attachments": [], "source": "none"}, headers=headers)
                    return
                target_line = field(data, "line", 64) if isinstance(data, dict) else ""
                clip_items = uploads.read_local_clipboard_paths()
                file_paths = [
                    str(it.get("path") or "")
                    for it in clip_items
                    if it.get("exists") and it.get("is_file") and not it.get("is_dir") and it.get("path")
                ]
                payloads = uploads.read_local_files_for_upload(file_paths) if file_paths else []
                source = "files" if payloads else "none"
                if not payloads:
                    clip_img = uploads.read_local_clipboard_image()
                    if clip_img:
                        raw_img, img_name = clip_img
                        if not uploads.detect_image_magic(raw_img):
                            converted = uploads._maybe_convert_image_bytes_to_png(raw_img, img_name)
                            if converted:
                                raw_img, img_name = converted
                        payloads = [{"raw": raw_img, "filename": img_name, "allow_file": False, "allow_video": False}]
                        source = "image"
                saved = []
                if payloads:
                    with store.tx() as db:
                        for item in payloads:
                            try:
                                saved.append(uploads.save_upload_bytes(
                                    db,
                                    store.root,
                                    target_line,
                                    item["raw"],
                                    item["filename"],
                                    allow_file=bool(item.get("allow_file")),
                                    allow_video=bool(item.get("allow_video")),
                                ))
                            except Problem:
                                continue
                self.reply(200, {"ok": True, "attachments": saved, "source": source if saved else "none"}, headers=headers)
                return
            if not post and path == "/api/remote-screen/status":
                with store.read() as db:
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
                with store.read() as db:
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
            if not post and path == "/api/p2p/info":
                with store.read() as db:
                    self.session(db)
                self.reply(200, {"ok": True, "p2p": p2p_tunnel.MANAGER.get_client_info()}, headers=headers)
                return
            if not post and path == "/api/live-stage/preflight":
                with store.read() as db:
                    self.session(db)
                relay_st = {}
                try:
                    st = relay_client.get_relay_tunnel_status(store.root)
                    if isinstance(st, dict):
                        relay_st = {"version": st.get("relay_version") or 1, "capabilities": st.get("capabilities") or {}}
                except Exception:
                    relay_st = {}
                pf = remote_screen.run_preflight(store.root, relay_health=relay_st, compile_if_missing=True)
                self.reply(
                    200,
                    {**pf, "p2p": p2p_tunnel.MANAGER.get_client_info(), "sessions": remote_screen.MANAGER.list_sessions()},
                    headers=headers,
                )
                return
            if post and path == "/api/live-stage/start":
                with store.read() as db:
                    self.session(db)
                sess = remote_screen.MANAGER.start_session(
                    task_id=str(data.get("task_id") or ""),
                    line_id=str(data.get("line_id") or data.get("line") or "personal"),
                    mode=str(data.get("mode") or "desktop"),
                    display_id=str(data.get("display_id") or ""),
                    window_id=str(data.get("window_id") or ""),
                    window_title=str(data.get("window_title") or ""),
                    slot=str(data.get("slot") or "shared"),
                    quality=str(data.get("quality") or "auto"),
                    fps=data.get("fps"),
                    codec=str(data.get("codec") or "jpeg"),
                    keep_awake=bool(data.get("keep_awake")),
                    ttl_seconds=float(data.get("ttl_seconds") or remote_screen.IDLE_TIMEOUT_SEC),
                    data_root=store.root,
                    replace_session_id=str(data.get("replace_session_id") or ""),
                )
                self.reply(200, {"session": sess, "sessions": remote_screen.MANAGER.list_sessions()}, headers=headers)
                return
            if post and path == "/api/live-stage/switch":
                with store.read() as db:
                    self.session(db)
                sess = remote_screen.MANAGER.switch_session(
                    field(data, "session_id", 120),
                    mode=data.get("mode"),
                    display_id=data.get("display_id"),
                    window_id=data.get("window_id"),
                    window_title=data.get("window_title"),
                    slot=data.get("slot"),
                    quality=data.get("quality"),
                    fps=data.get("fps"),
                    codec=data.get("codec"),
                )
                self.reply(200, {"session": sess, "sessions": remote_screen.MANAGER.list_sessions()}, headers=headers)
                return
            if post and path == "/api/live-stage/stop":
                with store.read() as db:
                    self.session(db)
                res = remote_screen.MANAGER.stop_session(field(data, "session_id", 120))
                self.reply(200, {**res, "sessions": remote_screen.MANAGER.list_sessions()}, headers=headers)
                return
            if not post and (path == "/api/live-stage/frame" or path.startswith("/api/live-stage/frame/")):
                with store.read() as db:
                    self.session(db)
                sid = path.removeprefix("/api/live-stage/frame").strip("/") or str((parse_qs(parsed_url.query).get("session_id") or [""])[0]).strip()
                raw = remote_screen.MANAGER.capture_frame(sid)
                mime = "image/jpeg" if raw[:2] == b"\xff\xd8" else "image/png"
                self.reply(200, raw, mime, headers={**headers, "Cache-Control": "no-store"})
                return
            if not post and (path == "/api/live-stage/stream" or path.startswith("/api/live-stage/stream/")):
                with store.read() as db:
                    self.session(db)
                qs = parse_qs(parsed_url.query)
                sid = path.removeprefix("/api/live-stage/stream").strip("/") or str((qs.get("session_id") or [""])[0]).strip()
                fmt = str((qs.get("format") or ["bin"])[0]).strip().lower()
                try:
                    self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    # Cap kernel send buffer so 4-5 KB H.264 P-frames cannot silently pile up for seconds.
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 32768)
                except OSError:
                    pass
                if fmt == "mjpeg":
                    self.send_response(200)
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=veecoframe")
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Cache-Control", "no-store, no-transform")
                self.send_header("X-Accel-Buffering", "no")
                self.send_header("Connection", "close")
                for hk, hv in headers.items():
                    self.send_header(hk, hv)
                self.end_headers()
                deadline = time.monotonic() + 1800.0
                last_seq = 0
                batch_count = 0
                last_emit_ts = time.monotonic()
                last_sent_frame = b""
                remote_screen.MANAGER.register_stream_client(sid)
                try:
                    try:
                        if fmt == "mjpeg":
                            first_frame = remote_screen.MANAGER.capture_frame(sid)
                            last_seq = remote_screen.MANAGER.current_frame_seq(sid)
                            mime = "image/jpeg" if first_frame[:2] == b"\xff\xd8" else "image/png"
                            hdr = f"--veecoframe\r\nContent-Type: {mime}\r\nContent-Length: {len(first_frame)}\r\n\r\n".encode("ascii")
                            self.wfile.write(hdr + first_frame + b"\r\n")
                            last_sent_frame = first_frame
                        else:
                            last_seq, first_frame, _mime = remote_screen.MANAGER.get_initial_stream_frame(sid)
                            self.wfile.write(struct.pack(">I", len(first_frame)) + first_frame)
                            last_sent_frame = first_frame
                        self.wfile.flush()
                        last_emit_ts = time.monotonic()
                    except (Problem, BrokenPipeError, ConnectionResetError, OSError):
                        return
                    while time.monotonic() < deadline:
                        if fmt == "mjpeg":
                            try:
                                seq, frame, _mime = remote_screen.MANAGER.wait_next_frame(sid, after_seq=last_seq, timeout=1.5)
                            except Problem:
                                break
                            if not frame:
                                if not remote_screen.MANAGER.touch_session(sid):
                                    break
                                if last_sent_frame and (time.monotonic() - last_emit_ts) >= 15.0:
                                    mime = "image/jpeg" if last_sent_frame[:2] == b"\xff\xd8" else "image/png"
                                    try:
                                        hdr = f"--veecoframe\r\nContent-Type: {mime}\r\nContent-Length: {len(last_sent_frame)}\r\n\r\n".encode("ascii")
                                        self.wfile.write(hdr + last_sent_frame + b"\r\n")
                                        self.wfile.flush()
                                        last_emit_ts = time.monotonic()
                                    except (BrokenPipeError, ConnectionResetError, OSError):
                                        break
                                continue
                            last_seq = seq
                            mime = "image/jpeg" if frame[:2] == b"\xff\xd8" else "image/png"
                            try:
                                hdr = f"--veecoframe\r\nContent-Type: {mime}\r\nContent-Length: {len(frame)}\r\n\r\n".encode("ascii")
                                self.wfile.write(hdr + frame + b"\r\n")
                                self.wfile.flush()
                                last_sent_frame = frame
                                last_emit_ts = time.monotonic()
                            except (BrokenPipeError, ConnectionResetError, OSError):
                                break
                        else:
                            try:
                                seq, frames, _mime = remote_screen.MANAGER.wait_next_stream_frames(sid, after_seq=last_seq, timeout=1.5)
                            except Problem:
                                break
                            if not frames:
                                if not remote_screen.MANAGER.touch_session(sid):
                                    break
                                idle_s = time.monotonic() - last_emit_ts
                                if idle_s >= 12.0:
                                    remote_screen.MANAGER.request_keyframe(sid, min_interval=8.0)
                                if last_sent_frame and idle_s >= 16.0:
                                    try:
                                        self.wfile.write(struct.pack(">I", len(last_sent_frame)) + last_sent_frame)
                                        self.wfile.flush()
                                        last_emit_ts = time.monotonic()
                                    except (BrokenPipeError, ConnectionResetError, OSError):
                                        break
                                continue
                            last_seq = seq
                            batch_count += 1
                            try:
                                # 4-byte BE uint32 length + raw frame bytes (V264 H.264 or JPEG, zero base64)
                                t_send = time.monotonic()
                                for frame in frames:
                                    self.wfile.write(struct.pack(">I", len(frame)) + frame)
                                self.wfile.flush()
                                last_sent_frame = frames[-1]
                                last_emit_ts = time.monotonic()
                                send_ms = (last_emit_ts - t_send) * 1000.0
                                if send_ms > 20.0 or (batch_count % 6 == 0):
                                    remote_screen.MANAGER.report_stream_delivery(sid, send_ms, overflow=False)
                            except (BrokenPipeError, ConnectionResetError, OSError):
                                break
                finally:
                    remote_screen.MANAGER.unregister_stream_client(sid)
                return
            if post and path == "/api/live-stage/keyframe":
                with store.read() as db:
                    self.session(db)
                sid = field(data, "session_id", 120)
                raw_br = data.get("bitrate_kbps")
                if raw_br is not None and str(raw_br).strip() != "":
                    try:
                        remote_screen.MANAGER.set_stream_bitrate(sid, int(raw_br))
                    except (TypeError, ValueError):
                        pass
                ok = remote_screen.MANAGER.request_keyframe(sid)
                self.reply(200, {"ok": True, "requested": ok}, headers=headers)
                return
            if not post and path == "/api/live-stage/status":
                with store.read() as db:
                    self.session(db)
                self.reply(200, remote_screen.MANAGER.get_active_summary(), headers=headers)
                return
            if post and path == "/api/live-stage/policy":
                with store.read() as db:
                    self.session(db)
                av = data.get("allow_view") if "allow_view" in data else None
                ac = data.get("allow_control") if "allow_control" in data else None
                ly = data.get("local_yield") if "local_yield" in data else None
                remote_screen.MANAGER.set_policy(
                    allow_view=bool(av) if av is not None else None,
                    allow_control=bool(ac) if ac is not None else None,
                    local_yield=bool(ly) if ly is not None else None,
                )
                self.reply(200, {"ok": True, **remote_screen.MANAGER.get_active_summary()}, headers=headers)
                return
            if not post and (path == "/api/live-stage/pilot" or path.startswith("/api/live-stage/pilot/")):
                with store.read() as db:
                    self.session(db)
                qs = parse_qs(parsed_url.query)
                sid = path.removeprefix("/api/live-stage/pilot").strip("/") or str((qs.get("session_id") or [""])[0]).strip()
                raw_rtt = (qs.get("rtt_ms") or [""])[0]
                raw_drop = (qs.get("dropped") or [""])[0]
                raw_cseq = (qs.get("client_v264_seq") or [""])[0]
                rtt_val = None
                drop_val = 0
                cseq_val = None
                if str(raw_rtt).strip() != "":
                    try:
                        rtt_val = int(float(raw_rtt))
                    except (TypeError, ValueError):
                        rtt_val = None
                if str(raw_drop).strip() != "":
                    try:
                        drop_val = max(0, int(float(raw_drop)))
                    except (TypeError, ValueError):
                        drop_val = 0
                if str(raw_cseq).strip() != "":
                    try:
                        cseq_val = max(0, int(float(raw_cseq)))
                    except (TypeError, ValueError):
                        cseq_val = None
                if rtt_val is not None or drop_val > 0 or (cseq_val is not None and cseq_val > 0):
                    remote_screen.MANAGER.report_client_telemetry(sid, rtt_ms=rtt_val, dropped=drop_val, client_v264_seq=cseq_val)
                self.reply(200, remote_screen.MANAGER.get_pilot_status(sid), headers=headers)
                return
            if post and path == "/api/live-stage/input":
                with store.read() as db:
                    self.session(db)
                sid = field(data, "session_id", 120)
                self.reply(200, remote_screen.MANAGER.forward_input(sid, data), headers=headers)
                return
            if post and path == "/api/live-stage/pilot":
                with store.read() as db:
                    self.session(db)
                sid = field(data, "session_id", 120)
                res = remote_screen.MANAGER.run_pilot_command(
                    sid,
                    str(data.get("instruction") or ""),
                    confirmed=bool(data.get("confirmed")),
                    barge_in=bool(data.get("barge_in")),
                    engine=str(data.get("engine") or ""),
                    async_execute=True,
                )
                self.reply(200, res, headers=headers)
                return
            if post and path == "/api/live-stage/pilot/stop":
                with store.read() as db:
                    self.session(db)
                sid = field(data, "session_id", 120)
                self.reply(200, remote_screen.MANAGER.stop_pilot(sid), headers=headers)
                return
            if post and path == "/api/live-stage/handback":
                task_id = str(data.get("task_id") or "").strip()
                sid = str(data.get("session_id") or "").strip()
                resumed = False
                with store.tx() as db:
                    self.session(db)
                    if task_id:
                        t_row = db.execute("SELECT status, stage FROM tasks WHERE id=?", (task_id,)).fetchone()
                        if t_row and t_row["status"] == "blocked":
                            db.execute("DELETE FROM meta WHERE key=?", (f"takeover:{task_id}",))
                            event(db, task_id, "material", "用户已通过 Live Stage 完成手动处理并交还 Agent 继续执行。")
                            db.execute(
                                "UPDATE tasks SET status='queued', lease='', expires=0, reason='', wake=0, updated=? WHERE id=?",
                                (now(), task_id),
                            )
                            resumed = True
                stopped = False
                if sid:
                    try:
                        remote_screen.MANAGER.stop_session(sid)
                        stopped = True
                    except Problem:
                        pass
                if resumed:
                    agents.wake_workers()
                self.reply(200, {"ok": True, "stopped": stopped, "resumed": resumed, "sessions": remote_screen.MANAGER.list_sessions()}, headers=headers)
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
                    sinfo_chat = self.session_info(db)
                    # Check completed replays before creating a new conversation.
                    if send_receipts.tracked(path, data) and send_receipts.read(db, send_receipts.key(data, sinfo_chat)):
                        _, cached = send_receipts.reserve(db, path, data, sinfo_chat)
                        raise Problem("该消息已处理", 409, {"accepted_receipt": cached})
                    if not clean_msg and not raw_att_ids:
                        raise Problem("请输入消息内容")
                    effective_msg = clean_msg or "请分析附带内容"
                    tid = str(data.get("thread_id") or "").strip()
                    req_page_ctx = str(data.get("page_context") or "agent").strip().lower()
                    member_id = str(data.get("bot_member_id") or "").strip()
                    if req_page_ctx == "bot" and member_id:
                        # Resolve the requested member before chat_turn loads history or attachments.
                        if not tid:
                            tid = bot_group.ensure_member_thread(db, member_id, store_root=store.root)["id"]
                        else:
                            if member_id == "master":
                                bot_group.ensure_master_member(db, store_root=store.root)
                            if not db.execute(
                                "SELECT 1 FROM bot_group_members WHERE id=? AND thread_id=? AND archived=0",
                                (member_id, tid),
                            ).fetchone():
                                raise Problem("Bot 与当前会话不匹配，请刷新后重试", 409)
                    elif not tid:
                        target_line = str(data.get("line") or "")
                        if req_page_ctx == "bot":
                            if session_scope.is_line_scoped(sinfo_chat):
                                sp_row = db.execute(
                                    "SELECT id FROM bot_group_members WHERE archived=0 AND is_master=0 AND id!='master' AND line=? ORDER BY sort_order ASC, created_at ASC LIMIT 1",
                                    (target_line,),
                                ).fetchone()
                                if sp_row and sp_row[0]:
                                    tid = bot_group.ensure_member_thread(db, str(sp_row[0]), store_root=store.root)["id"]
                                else:
                                    tid = agent_core.ensure_thread(db, line=target_line, store_root=store.root)["id"]
                            else:
                                tid = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]
                        elif data.get("create_new"):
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
                cli_agent = str(data.get("cli_agent") or "").strip()
                runtime = data.get("runtime")
                if req_page_ctx == "bot":
                    # Older mobile clients send exec_agent. Android also sent a generic
                    # chat runtime with an explicit model provider.
                    if data.get("provider_id"):
                        if runtime == "chat":
                            runtime = None
                    elif not cli_agent:
                        cli_agent = str(data.get("exec_agent") or data.get("agent") or "").strip()
                chat_allowed_lines = (
                    (sinfo_chat.get("allowed_lines") or [])
                    if session_scope.is_line_scoped(sinfo_chat) else None
                )
                raw_approval_mode = data.get("approval_mode")
                req_approval_mode = None
                if raw_approval_mode is not None and str(raw_approval_mode).strip() != "":
                    req_approval_mode = bot_hub.normalize_approval_mode(raw_approval_mode, strict=True)
                if not sinfo_chat.get("allow_host_exec"):
                    if req_approval_mode == "direct":
                        raise Problem("当前受限会话不支持宿主机直连代理，请切换至离线沙盒或每次审批", 403)
                    if req_approval_mode != "review":
                        req_approval_mode = "sandbox"
                result = agent_core.chat_turn(
                    store,
                    tid,
                    data.get("message", ""),
                    model=data.get("model"),
                    model_override=data.get("model_override"),
                    runtime_override=runtime,
                    line_override=line_override,
                    provider_id=data.get("provider_id"),
                    cli_agent=cli_agent or None,
                    inherit_project_exec=(data["inherit_project_exec"]
                                          if type(data.get("inherit_project_exec")) is bool else None),
                    workspace_action=str(data.get("workspace_action") or "") if req_page_ctx == "bot" else "",
                    model_params=data.get("model_params") if isinstance(data.get("model_params"), dict) else None,
                    page_context=str(data.get("page_context") or "agent"),
                    attachment_ids=raw_att_ids or None,
                    focused_context=data.get("focused_context") if isinstance(data.get("focused_context"), dict) else None,
                    referenced_task_ids=data.get("referenced_task_ids") if isinstance(data.get("referenced_task_ids"), list) else None,
                    approval_mode=req_approval_mode,
                    delivery_mode=str(data.get("delivery_mode") or "").strip().lower(),
                    remember_selection=data.get("remember_selection") is not False,
                    include_state=False,
                    allowed_lines=chat_allowed_lines,
                    send_context=(path, data, sinfo_chat) if send_receipts.tracked(path,data) else None,
                )
                if send_receipts.tracked(path,data):
                    receipt_key = send_receipts.key(data,sinfo_chat)
                    with store.tx() as db:
                        send_receipts.complete(db, receipt_key, result)
                if legacy_dispatch:
                    with store.read() as db:
                        response = bot_hub.legacy_dispatch_result(db, store.root, result, dispatch_mode)
                    self.reply(200, response, headers=headers)
                    return
                fc_payload = data.get("focused_context") if isinstance(data.get("focused_context"), dict) else None
                if ((fc_payload and str(fc_payload.get("focus_kind") or "").strip().lower() == "node")
                        or result.get("direct_task_id")
                        or result.get("auto_started")
                        or (result.get("followup") or {}).get("mode") in ("queued", "followup", "steered", "material")):
                    wake_workers()
                state_scope = str(data.get("state_scope") or "").strip().lower()
                state_lite = bool(data.get("state_lite"))
                with store.read() as db:
                    st_obj = (
                        mobile_snapshot(db, store.root, lite=state_lite)
                        if state_scope == "mobile"
                        else snapshot(db, store.root, local_desktop=eff_local_desktop, lite=state_lite)
                    )
                    result["state"] = {**st_obj, "devices": devices(db, session)}
                self.reply(200, result, headers=headers)
                return
            if post and path == "/api/agent/proposal/confirm":
                state_scope = str(data.get("state_scope") or "").strip().lower()
                state_lite = bool(data.get("state_lite"))
                with store.tx() as db:
                    session = self.session(db)
                    pid = str(data.get("id") or "").strip()
                    overrides = data.get("overrides") if isinstance(data.get("overrides"), dict) else {}
                    prop_rec = mcp_server.get_proposal(db, pid)
                    is_mcp_prop = prop_rec.get("kind") == "mcp_tool_proposal"
                    if not is_mcp_prop:
                        res = mcp_server.confirm_proposal(db, pid, overrides)
                        st_obj = (
                            mobile_snapshot(db, store.root, lite=state_lite)
                            if state_scope == "mobile"
                            else snapshot(db, store.root, local_desktop=eff_local_desktop)
                        )
                        res["state"] = {**st_obj, "devices": devices(db, session)}
                if is_mcp_prop:
                    res = mcp_server.confirm_mcp_tool_proposal(store, pid, overrides)
                    with store.read() as db:
                        st_obj = (
                            mobile_snapshot(db, store.root, lite=state_lite)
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
                state_lite = bool(data.get("state_lite"))
                with store.tx() as db:
                    session = self.session(db)
                    pid = str(data.get("id") or "").strip()
                    prop = mcp_server.dismiss_proposal(db, pid)
                    st_obj = (
                        mobile_snapshot(db, store.root, lite=state_lite)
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
                with store.read() as db:
                    self.session(db)
                    one(db, "SELECT id FROM tasks WHERE id=?", (tid,))
                qs = parse_qs(parsed_url.query)
                wait = str((qs.get("wait") or [""])[0] or "").strip().lower() in ("1", "true", "yes")
                res = followup_hints.resolve_task_followup_hint(store, tid, wait_llm=wait)
                self.reply(200, res, headers=headers)
                return
            if not post and path.startswith("/api/task/") and path.endswith("/subagents"):
                from . import subagent_inspector
                tid = path.removeprefix("/api/task/").removesuffix("/subagents").strip("/")
                qs = parse_qs(parsed_url.query)
                sub_id = str((qs.get("sub_id") or [""])[0] or "").strip()
                sess_meta: dict = {}
                saved_blocks: list = []
                with store.read() as db:
                    self.session(db)
                    t_row = one(db, "SELECT id, line, status, updated FROM tasks WHERE id=?", (tid,))
                    sm_row = db.execute("SELECT value FROM meta WHERE key=?", (f"task_session:{tid}",)).fetchone()
                    if sm_row and sm_row["value"]:
                        try:
                            parsed_sm = json.loads(sm_row["value"])
                            if isinstance(parsed_sm, dict):
                                sess_meta = parsed_sm
                        except (ValueError, TypeError):
                            sess_meta = {}
                    ev_row = db.execute(
                        "SELECT body FROM events WHERE task=? AND kind='turn_assistant' ORDER BY id DESC LIMIT 1",
                        (tid,),
                    ).fetchone()
                    if ev_row and ev_row["body"]:
                        try:
                            parsed_ev = json.loads(ev_row["body"])
                            if isinstance(parsed_ev, dict) and isinstance(parsed_ev.get("blocks"), list):
                                saved_blocks = parsed_ev["blocks"]
                        except (ValueError, TypeError):
                            saved_blocks = []
                res = subagent_inspector.inspect_task_subagents(
                    tid,
                    task_status=str(t_row["status"] or ""),
                    session_meta=sess_meta,
                    blocks=saved_blocks,
                    detail_sub_id=sub_id,
                )
                self.reply(200, res, headers=headers)
                return
            if not post and path == "/api/daemons/active":
                qs = parse_qs(parsed_url.query)
                q_line = str((qs.get("line") or [""])[0] or "").strip()
                if q_line == "all":
                    q_line = ""
                do_probe = str((qs.get("probe") or ["1"])[0] or "1").strip().lower() not in ("0", "false", "no")
                with store.read() as db:
                    self.session(db)
                    sinfo_dm = self.session_info(db)
                items = daemons.list_daemons(store, line=q_line, status="running", probe=do_probe, check_health=do_probe)
                if session_scope.is_line_scoped(sinfo_dm):
                    allowed_dm = {str(x).strip() for x in (sinfo_dm.get("allowed_lines") or []) if str(x).strip()}
                    items = [d for d in items if str(d.get("line") or "") in allowed_dm]
                self.reply(200, {"count": len(items), "daemons": items}, headers=headers)
                return
            if not post and path.startswith("/api/tasks/") and path.endswith("/daemons"):
                tid = unquote(path.removeprefix("/api/tasks/").removesuffix("/daemons").strip("/"))
                qs = parse_qs(parsed_url.query)
                q_line = str((qs.get("line") or [""])[0] or "").strip()
                do_probe = str((qs.get("probe") or ["1"])[0] or "1").strip().lower() not in ("0", "false", "no")
                with store.read() as db:
                    self.session(db)
                    t_row = one(db, "SELECT id, line FROM tasks WHERE id=?", (tid,))
                if q_line and str(t_row["line"] or "") != q_line:
                    raise Problem("跨组织线访问已拦截", 403)
                items = daemons.list_daemons(store, task_id=tid, line=str(t_row["line"] or ""), probe=do_probe, check_health=do_probe)
                self.reply(200, {
                    "task_id": tid,
                    "line": str(t_row["line"] or ""),
                    "running_count": sum(1 for d in items if d.get("status") == "running"),
                    "daemons": items,
                }, headers=headers)
                return
            if not post and path.startswith("/api/daemons/") and path.endswith("/logs"):
                did = unquote(path.removeprefix("/api/daemons/").removesuffix("/logs").strip("/"))
                qs = parse_qs(parsed_url.query)
                q_line = str((qs.get("line") or [""])[0] or "").strip()
                try:
                    tail_n = int((qs.get("lines") or ["200"])[0] or 200)
                except (TypeError, ValueError):
                    tail_n = 200
                with store.read() as db:
                    self.session(db)
                res = daemons.read_daemon_logs(store, did, line=q_line, lines=tail_n)
                self.reply(200, res, headers=headers)
                return
            if post and path.startswith("/api/daemons/") and path.endswith("/stop"):
                did = unquote(path.removeprefix("/api/daemons/").removesuffix("/stop").strip("/"))
                body_dm = data if isinstance(data, dict) else {}
                req_line = str(body_dm.get("line") or "").strip()
                req_reason = str(body_dm.get("reason") or "stopped_by_user").strip()
                with store.read() as db:
                    self.session(db)
                dm = daemons.stop_daemon(store, did, line=req_line, reason=req_reason)
                self.reply(200, {"ok": True, "daemon": dm}, headers=headers)
                return
            if post and path.startswith("/api/daemons/") and path.endswith("/restart"):
                did = unquote(path.removeprefix("/api/daemons/").removesuffix("/restart").strip("/"))
                body_dm = data if isinstance(data, dict) else {}
                req_line = str(body_dm.get("line") or "").strip()
                req_reason = str(body_dm.get("reason") or "restarted_by_user").strip()
                with store.read() as db:
                    self.session(db)
                dm = daemons.restart_daemon(store, did, line=req_line, reason=req_reason)
                self.reply(200, {"ok": True, "daemon": dm}, headers=headers)
                return
            if path == "/api/usage/quotas" and not post:
                qs = parse_qs(parsed_url.query)
                do_refresh = str((qs.get("refresh") or [""])[0] or "").strip().lower() in ("1", "true", "yes")
                aid = str((qs.get("agent") or [""])[0] or "").strip().lower() or None
                if do_refresh and not agent_quota._probe_disabled():
                    with store.read() as db:
                        self.session(db)
                        plan = agent_quota.prepare_quota_probe_plan(db, store.root, only_agent=aid)
                    fresh = agent_quota.run_quota_probe_unlocked(plan)
                    with store.tx() as db:
                        quotas_res = agent_quota.commit_quota_snapshot(db, store.root, plan, fresh)
                else:
                    with store.read() as db:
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
            if post and path == "/api/onboarding" and isinstance(data, dict) and data.get("auto_bootstrap") and data.get("probe_local_models"):
                with store.tx() as db:
                    session = self.session(db)
                    ob_pre = providers.get_onboarding_state(db, store.root, local_desktop=local_desktop)
                    prov_pre = providers.list_providers(db, store.root)
                probed_models: list[dict] = []
                if not ob_pre.get("cli_bootstrapped") and not ob_pre.get("completed") and not prov_pre.get("any_ai_ready") and not prov_pre.get("detected_cli_agents"):
                    probed_models = custom_agents.scan_local_model_runtimes_unlocked()
                with store.tx() as db:
                    session = self.session(db)
                    ob = providers.update_onboarding_state(
                        db,
                        store.root,
                        {**data, "probed_local_models": probed_models, "probe_local_models": False},
                        local_desktop=local_desktop,
                    )
                    result = {
                        "onboarding": ob,
                        "local_models": probed_models,
                        "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)},
                    }
                self.reply(200, result, headers=headers)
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
            if not post and path == "/api/line/git":
                qsp = parse_qs(parsed_url.query)
                lid = str((qsp.get("line") or [""])[0] or "").strip()
                inc_br = str((qsp.get("branches") or ["1"])[0]).lower() not in ("0", "false", "no")
                req_subrepo = str((qsp.get("subrepo") or [""])[0] or "").strip()
                with store.read() as db:
                    self.session(db)
                    lctx = line_context.get_line_context(db, lid, include_excerpts=False, store_root=store.root) if lid else line_context.empty_context("", store_root=store.root)
                root_path = str(lctx.get("root_path") or "")
                subrepo_fallback = False
                if root_path and lctx.get("path_exists"):
                    try:
                        git_info = line_context.inspect_git_repo(
                            root_path,
                            include_branches=inc_br,
                            subrepo=req_subrepo,
                        )
                    except Problem:
                        if req_subrepo:
                            subrepo_fallback = True
                            git_info = line_context.inspect_git_repo(root_path, include_branches=inc_br)
                        else:
                            raise
                else:
                    git_info = line_context._empty_git_info(is_git=False)
                self.reply(
                    200,
                    {
                        "ok": True,
                        "line": lid,
                        "path_exists": bool(lctx.get("path_exists")),
                        "has_root": bool(root_path),
                        "root_name": str(lctx.get("root_name") or ""),
                        "git_mode": str(lctx.get("git_mode") or "direct"),
                        "subrepo_fallback": subrepo_fallback,
                        **git_info,
                    },
                    headers=headers,
                )
                return
            if not post and path == "/api/line/git/diff":
                qsp = parse_qs(parsed_url.query)
                lid = str((qsp.get("line") or [""])[0] or "").strip()
                req_subrepo = str((qsp.get("subrepo") or [""])[0] or "").strip()
                if not lid:
                    raise Problem("请指定关联项目", 400)
                with store.read() as db:
                    self.session(db)
                    lctx = line_context.get_line_context(db, lid, include_excerpts=False, store_root=store.root)
                root_path = str(lctx.get("root_path") or "")
                if not root_path or not lctx.get("path_exists"):
                    raise Problem("项目目录不存在或未绑定本地目录", 404)
                target_path: Path | str = root_path
                clean_subrepo = ""
                subrepo_label = ""
                if req_subrepo:
                    target_path, clean_subrepo = line_context.resolve_nested_git_path(root_path, req_subrepo)
                    subrepo_label = line_context.nested_repo_label(clean_subrepo)
                review_payload = code_changes.get_working_tree_change_review(
                    target_path,
                    line_id=lid,
                    local_desktop=local_desktop,
                    subrepo=clean_subrepo,
                    subrepo_label=subrepo_label,
                )
                self.reply(200, review_payload, headers=headers)
                return
            if post and path == "/api/line/git/checkout":
                lid = str(data.get("line") or "").strip()
                target_branch = str(data.get("branch") or "").strip()
                create_branch = bool(data.get("create"))
                start_point = str(data.get("start_point") or "").strip()
                req_subrepo = str(data.get("subrepo") or "").strip()
                if not lid:
                    raise Problem("请指定关联项目", 400)
                with store.tx() as db:
                    session = self.session(db)
                    lctx = line_context.get_line_context(db, lid, include_excerpts=False, store_root=store.root)
                if not lctx.get("root_path"):
                    raise Problem("当前项目未绑定本地目录", 400)
                if not lctx.get("path_exists"):
                    raise Problem("项目目录不存在或不可达", 404)
                if str(lctx.get("git_mode") or "direct") == "readonly":
                    raise Problem("当前项目处于仅只读模式，禁止切换或新建分支", 403)
                target_path: Path | str = lctx["root_path"]
                clean_subrepo = ""
                if req_subrepo:
                    target_path, clean_subrepo = line_context.resolve_nested_git_path(lctx["root_path"], req_subrepo)
                line_context.checkout_git_branch(
                    target_path,
                    target_branch,
                    create=create_branch,
                    start_point=start_point,
                )
                git_info = line_context.inspect_git_repo(
                    lctx["root_path"],
                    include_branches=True,
                    subrepo=clean_subrepo,
                )
                with store.tx() as db:
                    refreshed_ctx = line_context.get_line_context(db, lid, include_excerpts=False, store_root=store.root)
                    state = {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)}
                self.reply(
                    200,
                    {
                        "ok": True,
                        "line": lid,
                        "subrepo": clean_subrepo,
                        "branch": git_info.get("branch") or "",
                        "git": {
                            "ok": True,
                            "line": lid,
                            "path_exists": bool(refreshed_ctx.get("path_exists")),
                            "has_root": bool(refreshed_ctx.get("root_path")),
                            "root_name": str(refreshed_ctx.get("root_name") or ""),
                            "git_mode": str(refreshed_ctx.get("git_mode") or "direct"),
                            **git_info,
                        },
                        "context": refreshed_ctx,
                        "state": state,
                    },
                    headers=headers,
                )
                return
            if post and path == "/api/goal/propose":
                with store.read() as db:
                    self.session(db)
                    ctx_bundle = goals_plans.read_goal_propose_context(db, store.root, data)
                proposal = goals_plans.build_goal_proposal(ctx_bundle)
                self.reply(200, proposal, headers=headers)
                return
            if post and path == "/api/goal/trial":
                from . import goal_journey
                with store.read() as db:
                    session = self.session(db)
                    trial = goal_journey.prepare(db, store.root, data)
                if data.get("suggest_columns") is True:
                    self.reply(200, goal_journey.propose_columns(trial,data.get("approved_columns")), headers=headers)
                    return
                trial_ctx = {
                    **trial,
                    "goal_detail": {"line": trial["line"]},
                    "goal_id": trial["gid"],
                    "request_id": trial.get("request"),
                }
                with live_turns.track(session, trial_ctx, data.get("watch_id")):
                    report = goal_journey.exercise(trial_ctx)
                    goal_chat_progress.report(trial_ctx, "save")
                    with store.tx() as db:
                        self.session(db)
                        goal_journey.record(db, trial_ctx, report)
                        result = goal_journey.detail(db, trial_ctx["gid"])
                self.reply(200, result, headers=headers)
                return
            if post and path == "/api/goal/pm-chat/progress":
                with store.read() as db:
                    session = self.session(db)
                    row = db.execute("SELECT line FROM goals WHERE id=?", (str(data.get("goal_id") or ""),)).fetchone()
                    progress = live_turns.read(session, row["line"], data) if row else {}
                self.reply(200, progress, headers=headers)
                return
            if post and path == "/api/goal/pm-chat":
                with store.read() as db:
                    session = self.session(db)
                    pm_ctx = goals_plans.read_goal_pm_chat_context(db, store.root, data)
                if pm_ctx.get("goal_detail", {}).get("canvas") and pm_ctx.get("goal_detail", {}).get("status") == "planning":
                    pm_ctx = dict(pm_ctx, async_post_jobs=True)
                with live_turns.track(session, pm_ctx, data.get("watch_id")):
                    pm_turn = goals_plans.compute_goal_pm_chat_turn(pm_ctx)
                    if pm_ctx["goal_detail"].get("canvas"):
                        data = dict(data, revision=pm_ctx["read_revision"])
                    goal_chat_progress.report(pm_ctx, "save")
                    with store.tx() as db:
                        self.session(db)
                        pm_res = goals_plans.apply_goal_pm_chat_turn(db, data, pm_turn)
                bg_job = pm_res.pop("_bg_enrichment_job", None)
                if isinstance(bg_job, dict):
                    from . import goal_jobs
                    goal_jobs.schedule_enrichment(store, bg_job["goal_id"], bg_job["plan_hash"], pm_ctx, bg_job)
                if pm_res.get("mutated"):
                    line_routing.invalidate_cache()
                if pm_res.get("dispatched_task_id"):
                    wake_workers()
                self.reply(200, pm_res, headers=headers)
                return
            if post and path == "/api/goal/evaluate":
                from . import goal_evaluator
                gid = str(data.get("goal_id") or data.get("id") or "").strip()
                if not gid:
                    raise Problem("缺少目标 ID")
                with store.read() as db:
                    session = self.session(db)
                eval_out = goal_evaluator.evaluate_goal(store, gid)
                if eval_out.get("dispatched_task_id"):
                    wake_workers()
                state_scope = str(data.get("state_scope") or "").strip().lower()
                state_lite = bool(data.get("state_lite"))
                with store.read() as db:
                    st_obj = (
                        mobile_snapshot(db, store.root, lite=state_lite)
                        if state_scope == "mobile"
                        else snapshot(db, store.root, local_desktop=eff_local_desktop, lite=state_lite)
                    )
                    eval_out["state"] = {**st_obj, "devices": devices(db, session)}
                self.reply(200, {"ok": True, **eval_out}, headers=headers)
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
                req_w = uploads.normalize_thumb_width((qs.get("w") or [""])[0])
                with store.read() as db:
                    self.session(db)
                    file_path, mime, meta = uploads.load_upload_path(db, store.root, aid, poster=want_poster)
                if req_w > 0 and mime.startswith("image/") and uploads.is_inline_safe_upload(meta):
                    file_path, mime = uploads.get_or_create_image_thumbnail(
                        file_path,
                        mime,
                        Path(store.root) / "uploads" / ".thumbs",
                        f"{aid}_p" if want_poster else aid,
                        req_w,
                    )
                self._serve_upload_range(file_path, mime, meta, head_only=False, is_poster=want_poster)
                return
            if not post and path.startswith("/api/artifact/") and path.endswith("/html-preview"):
                aid = path.removeprefix("/api/artifact/").removesuffix("/html-preview").strip("/")
                with store.read() as db:
                    self.session(db)
                    safe_html, _ = html_preview.render_safe_html_preview(db, store.root, aid)
                hp_csp = html_preview.build_html_preview_csp(self, store.root, secure=eff_secure)
                self.reply(
                    200,
                    safe_html,
                    "text/html; charset=utf-8",
                    headers={
                        **headers,
                        "Content-Security-Policy": hp_csp,
                        "Cache-Control": "no-store",
                        "X-Veeco-Html-Preview": "1",
                        "X-Content-Type-Options": "nosniff",
                        "Referrer-Policy": "no-referrer",
                    },
                )
                return
            if not post and path.startswith("/api/artifact/") and path.endswith("/raw"):
                aid = path.removeprefix("/api/artifact/").removesuffix("/raw").strip("/")
                qs = parse_qs(parsed_url.query)
                req_w = uploads.normalize_thumb_width((qs.get("w") or [""])[0])
                dl_req = str((qs.get("download") or [""])[0]).lower() in ("1", "true", "yes")
                mt_tok = str((qs.get("mt") or [""])[0] or "").strip()
                media_token_only = str(self.headers.get("X-Veeco-Media-Token-Only") or "").strip() == "1"
                has_auth_hdr = bool(
                    cookie_values(self.headers, "apliot")
                    or str(self.headers.get("Authorization") or "").strip().lower().startswith("bearer ")
                )
                with store.read() as db:
                    if media_token_only or not has_auth_hdr:
                        if has_auth_hdr:
                            self.session(db)
                        art_meta_row = db.execute(
                            "SELECT line FROM task_artifacts WHERE id=?", (aid,)
                        ).fetchone() if artifacts.ALLOWED_ID_RE.match(aid) else None
                        if dl_req or not mt_tok or not art_meta_row:
                            raise Problem("媒体预览令牌无效或已过期", 403)
                        if not html_preview.verify_media_token(
                            store.root,
                            mt_tok,
                            expected_aid=aid,
                            expected_line=str(art_meta_row["line"] or ""),
                        ):
                            raise Problem("媒体预览令牌无效或已过期", 403)
                        file_path, mime, fname, force_att, integrity = artifacts.load_artifact_file_info(db, store.root, aid, include_integrity=True)
                        if not artifacts.is_inline_media_or_image_mime(mime) or force_att:
                            raise Problem("媒体预览令牌仅限读取图片或音视频产物", 403)
                    else:
                        self.session(db)
                        file_path, mime, fname, force_att, integrity = artifacts.load_artifact_file_info(db, store.root, aid, include_integrity=True)
                dl = force_att or dl_req
                if not dl and artifacts.is_inline_media_mime(mime):
                    payload = artifacts.read_artifact_response(file_path, integrity) if integrity is not None else None
                    self._serve_upload_range(
                        file_path,
                        mime,
                        {"filename": fname, "mime": mime, "kind": "video" if artifacts.is_inline_video_mime(mime) else "audio"},
                        artifact_media=True,
                        verified_payload=payload,
                    )
                    return
                if integrity is None and not dl and req_w > 0 and mime.startswith("image/"):
                    file_path, mime = uploads.get_or_create_image_thumbnail(
                        file_path,
                        mime,
                        Path(store.root) / "artifacts" / ".thumbs",
                        aid,
                        req_w,
                    )
                st_info = file_path.stat()
                etag = f'"{int(st_info.st_mtime_ns):x}-{int(st_info.st_size):x}"'
                raw_hdrs = {**headers, "ETag": etag}
                if dl:
                    raw_hdrs["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(fname)}"
                    raw_hdrs["Content-Security-Policy"] = "sandbox"
                elif mime.startswith("image/"):
                    raw_hdrs["Cache-Control"] = "private, max-age=86400, immutable"
                inm = str(self.headers.get("If-None-Match") or "").strip()
                if not dl and inm and (inm == etag or inm == f"W/{etag}" or inm == "*"):
                    self.reply(304, b"", mime, headers=raw_hdrs)
                    return
                self.reply(200, artifacts.read_artifact_response(file_path, integrity), mime, headers=raw_hdrs)
                return
            if post and path == "/api/pair":
                code = field(data, "code", 128)
                agent = self.headers.get("User-Agent", "")
                client_kind = str(data.get("client_kind") or "").strip().lower()[:24]
                peer_dev_id = str(data.get("device_id") or "").strip()[:64]
                peer_dev_name = str(data.get("device_name") or data.get("device") or "").strip()[:64]
                peer_plat = str(data.get("platform") or "").strip()[:24]
                ua_hash = _normalize_ua_hash(agent)
                prior_tok_hashes = _extract_request_token_hashes(self.headers)
                if not client_kind:
                    client_kind = "mobile_web" if any(x in agent for x in ("iPhone", "Android", "Mobile")) else "web"
                if peer_dev_name:
                    sess_name = peer_dev_name
                elif client_kind == "desktop_peer":
                    sess_name = "对等电脑"
                else:
                    sess_name = "手机浏览器" if any(x in agent for x in ("iPhone", "Android", "Mobile")) else "桌面浏览器"
                with store.tx() as db:
                    grant = device_identity.consume_scoped_pair_code(db, code)
                    cookie_hdr, raw_tok, replaced_sessions = self.start_session(
                        db,
                        sess_name,
                        meta={
                            "peer_device_id": peer_dev_id,
                            "client_kind": client_kind,
                            "platform": peer_plat,
                            "access_scope": grant["access_scope"],
                            "allowed_lines": grant["allowed_lines"],
                            "allow_host_exec": grant["allow_host_exec"],
                            "ua_hash": ua_hash,
                        },
                        return_token=True,
                        replace_tokens=prior_tok_hashes,
                        return_replaced=True,
                    )
                    if client_kind == "desktop_peer" and peer_dev_id:
                        peers.upsert_peer_host(
                            db,
                            peer_id=peer_dev_id,
                            name=sess_name,
                            platform=peer_plat,
                            access_scope=grant["access_scope"],
                            allowed_lines=grant["allowed_lines"],
                            paired_direction="inbound",
                            status="online",
                        )
                headers["Set-Cookie"] = cookie_hdr
                local_ident = device_identity.get_device_identity(store.root)
                term_info = _terminal_info(data_root=store.root)
                rec_offer = data.get("reciprocal_offer")
                reciprocal_ok = False
                if (
                    isinstance(rec_offer, dict)
                    and grant["access_scope"] == "full"
                    and grant["allow_reciprocal"]
                ):
                    reciprocal_ok = peers.accept_reciprocal_offer(store, rec_offer)
                self.reply(200, {
                    "ok": True,
                    "token": raw_tok,
                    "device_id": local_ident["device_id"],
                    "device_name": local_ident["display_name"],
                    "access_scope": grant["access_scope"],
                    "allowed_lines": grant["allowed_lines"],
                    "reciprocal_paired": reciprocal_ok,
                    "replaced_sessions": replaced_sessions,
                    "terminal": term_info,
                }, headers=headers)
                return
            cancel_ids: list[str] = []
            answer_approval = None
            if post and path == "/api/task/question/answer":
                from . import answer_grant
                with store.tx() as db:
                    self.session(db)
                    tid = field(data, "id", 120)
                    q = task_queue.get_effective_pending_question(db,tid)
                    request = (answer_grant.prepare(db,data,self.session_info(db))
                               if q and q.get("kind") == "question" else None)
                # No SQLite writer is held while the tool-free reviewer runs.
                if request:
                    answer_approval = answer_grant.review(store, request)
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
                    sinfo_cur = self.session_info(db)
                    if not post and path == "/api/state":
                        qs = parse_qs(parsed_url.query)
                        scope = str((qs.get("scope") or [""])[0]).strip().lower()
                        is_lite = str((qs.get("lite") or [""])[0]).lower() in ("1", "true", "yes")
                        background = task_background.activity_map(db, store.root)
                        daemon_sig_map = daemons.summary_by_task(db)
                        can_state_cache = (
                            snapshot is _ORIG_SNAPSHOT_FN
                            and mobile_snapshot is _ORIG_MOBILE_SNAPSHOT_FN
                        )
                        state_cache_key = None
                        if can_state_cache:
                            st_wv = _store_cache_version(store)
                            sess_key = str(session.get("id") or "") if isinstance(session, dict) else str(session or "")
                            state_cache_key = (
                                str(store.path),
                                st_wv,
                                live_activity_version(),
                                pack(background),
                                pack(daemon_sig_map),
                                scope,
                                is_lite,
                                bool(eff_local_desktop),
                                sess_key,
                                session_scope.session_scope_cache_tag(sinfo_cur),
                            )
                            now_m = time.monotonic()
                            with _STATE_SNAPSHOT_CACHE_LOCK:
                                st_hit = _STATE_SNAPSHOT_CACHE.get(state_cache_key)
                            if st_hit is not None and (now_m - st_hit[0]) < _STATE_SNAPSHOT_CACHE_TTL:
                                state_bytes, gz_bytes, etag = st_hit[1], st_hit[2], st_hit[3]
                                headers["ETag"] = etag
                                if str(self.headers.get("If-None-Match") or "").strip() == etag:
                                    self.reply(304, b"", headers=headers)
                                    return
                                accept_enc = str(self.headers.get("Accept-Encoding") or "").lower()
                                if gz_bytes is not None and "gzip" in accept_enc:
                                    headers["Content-Encoding"] = "gzip"
                                    prev_vary = headers.get("Vary", "")
                                    headers["Vary"] = (prev_vary + ", Accept-Encoding") if prev_vary else "Accept-Encoding"
                                    self.reply(200, gz_bytes, headers=headers)
                                    return
                                self.reply(200, state_bytes, headers=headers)
                                return
                        if scope == "mobile":
                            result = mobile_snapshot(db, store.root, lite=is_lite, background=background)
                        else:
                            result = snapshot(db, store.root, local_desktop=eff_local_desktop, lite=is_lite, background=background)
                        result = session_scope.filter_snapshot_for_session(result, sinfo_cur)
                        result["devices"]=devices(db,session,sinfo_cur)
                        state_bytes = pack(result).encode("utf-8")
                        etag = '"' + hashlib.sha256(state_bytes).hexdigest()[:20] + '"'
                        gz_bytes = gzip.compress(state_bytes, compresslevel=5) if len(state_bytes) >= 2048 else None
                        if can_state_cache and state_cache_key is not None:
                            with _STATE_SNAPSHOT_CACHE_LOCK:
                                if len(_STATE_SNAPSHOT_CACHE) >= _STATE_SNAPSHOT_CACHE_MAX:
                                    _STATE_SNAPSHOT_CACHE.clear()
                                _STATE_SNAPSHOT_CACHE[state_cache_key] = (time.monotonic(), state_bytes, gz_bytes, etag)
                        headers["ETag"] = etag
                        if str(self.headers.get("If-None-Match") or "").strip() == etag:
                            self.reply(304, b"", headers=headers)
                            return
                        if gz_bytes is not None and "gzip" in str(self.headers.get("Accept-Encoding") or "").lower():
                            headers["Content-Encoding"] = "gzip"
                            prev_vary = headers.get("Vary", "")
                            headers["Vary"] = (prev_vary + ", Accept-Encoding") if prev_vary else "Accept-Encoding"
                            self.reply(200, gz_bytes, headers=headers)
                            return
                        self._preencoded_payload = (id(result), state_bytes)
                        self.reply(200, result, headers=headers)
                        return
                    elif not post and path == "/api/search/chats":
                        qs = parse_qs(parsed_url.query)
                        q = str((qs.get("q") or [""])[0])
                        q_line = str((qs.get("line") or [""])[0]).strip()
                        raw_limit = str((qs.get("limit") or ["20"])[0]).strip()
                        raw_arch = str((qs.get("include_archived") or ["1"])[0]).strip().lower()
                        try:
                            lim = int(raw_limit)
                        except ValueError:
                            lim = 20
                        inc_arch = raw_arch not in ("0", "false", "no")
                        result = chat_search.search_chats(
                            db,
                            q,
                            line=q_line,
                            limit=lim,
                            include_archived=inc_arch,
                        )
                        if session_scope.is_line_scoped(sinfo_cur) and isinstance(result, dict) and isinstance(result.get("items"), list):
                            al_set = set(sinfo_cur.get("allowed_lines") or [])
                            result["items"] = [it for it in result["items"] if isinstance(it, dict) and str(it.get("line") or "") in al_set]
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
                        cancel_ids.extend(rem.get("stopped_task_ids") or [])
                        cleanup_artifacts = list(rem.get("cleanup_artifacts") or [])
                        if data.get("light"):
                            result = {**rem, "ok": True, "_cleanup_artifacts": cleanup_artifacts}
                        else:
                            result = {
                                **rem,
                                "state": {**snapshot(db, store.root, local_desktop=local_desktop), "devices": devices(db, session)},
                                "_cleanup_artifacts": cleanup_artifacts,
                            }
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
                        if data.get("light"):
                            result = {**pin_res, "ok": True}
                        else:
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
                    elif not post and path == "/api/skills/migration":
                        result = skills.inspect_skill_migration(db)
                    elif post and path == "/api/skills/migrate":
                        result = skills.migrate_ecosystem_skills(db, data)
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
                            "root_dir": str(artifacts.artifacts_root(store.root)) if (local_desktop and not session_scope.is_line_scoped(sinfo_cur)) else "",
                            "items": [
                                it for it in artifacts.list_workspace_artifacts(
                                    db, store.root, line=q_line, query=q_str, include_abs=(local_desktop and not session_scope.is_line_scoped(sinfo_cur))
                                )
                                if (not session_scope.is_line_scoped(sinfo_cur) or str(it.get("line") or "") in set(sinfo_cur.get("allowed_lines") or []))
                            ],
                        }
                    elif not post and path.startswith("/api/task/") and path.endswith("/artifact-resolve"):
                        tid = path.removeprefix("/api/task/").removesuffix("/artifact-resolve").strip("/")
                        qsp = parse_qs(parsed_url.query)
                        raw_p = str((qsp.get("path") or [""])[0] or "")
                        base_r = str((qsp.get("base_rel") or [""])[0] or "")
                        src_art = str((qsp.get("source_artifact") or [""])[0] or "")
                        try:
                            r_no = max(0, int((qsp.get("round") or ["0"])[0] or 0))
                        except ValueError:
                            r_no = 0
                        result = artifacts.resolve_task_artifact_link(
                            db,
                            store.root,
                            task_id=tid,
                            raw_path=raw_p,
                            base_rel=base_r,
                            round_no=r_no,
                            source_artifact=src_art,
                            include_abs=(local_desktop and not session_scope.is_line_scoped(sinfo_cur)),
                        )
                    elif not post and path.startswith("/api/artifact/") and path.endswith("/preview"):
                        aid = path.removeprefix("/api/artifact/").removesuffix("/preview").strip("/")
                        result = artifacts.preview_artifact(db, store.root, aid, include_abs=local_desktop)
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
                    elif not post and path == "/api/tracks":
                        qs = parse_qs(parsed_url.query)
                        q_line = str((qs.get("line") or [""])[0] or "")
                        q_state = str((qs.get("state") or [""])[0] or "")
                        q_done = str((qs.get("include_done") or ["0"])[0] or "0").lower() in ("1", "true", "yes")
                        result = work_tracks.list_tracks(db, line=q_line, state=q_state, include_done=q_done)
                        if session_scope.is_line_scoped(sinfo_cur) and isinstance(result, dict) and isinstance(result.get("tracks"), list):
                            al_set = set(sinfo_cur.get("allowed_lines") or [])
                            result["tracks"] = [tr for tr in result["tracks"] if isinstance(tr, dict) and str(tr.get("line") or "") in al_set]
                    elif post and path == "/api/tracks/enable":
                        result = work_tracks.enable_track(db, data, store_root=store.root)
                    elif post and path == "/api/tracks/update":
                        result = work_tracks.update_track(db, data)
                    elif post and path == "/api/tracks/disable":
                        result = work_tracks.disable_track(db, data)
                    elif post and path == "/api/tracks/suggest":
                        result = {"draft": work_tracks.suggest_track_draft(
                            db,
                            str(data.get("entity_kind") or ""),
                            str(data.get("entity_id") or ""),
                            store_root=store.root,
                        )}
                    elif post and path == "/api/tracks/item/upsert":
                        result = work_tracks.upsert_track_item(db, data)
                    elif post and path == "/api/tracks/item/delete":
                        result = work_tracks.delete_track_item(db, data)
                    elif post and path == "/api/tracks/item/link":
                        result = work_tracks.link_track_item(db, data)
                    elif post and path == "/api/tracks/item/split":
                        result = work_tracks.split_track_item(db, data)
                    elif post and path == "/api/tracks/review":
                        result = work_tracks.trigger_track_self_review(
                            db,
                            str(data.get("track_id") or ""),
                            store_root=store.root,
                        )
                    elif not post and path == "/api/tracks/radar/status":
                        result = work_tracks.get_radar_status(db)
                    elif post and path == "/api/tracks/radar/sweep":
                        result = work_tracks.sweep_new_sessions_in_db(db, store_root=store.root)
                    elif not post and path == "/api/agent/status":
                        result = agent_core.agent_status(db, store.root)
                    elif not post and path == "/api/agent/threads":
                        result = {"threads": agent_core.list_threads(db), "status": agent_core.agent_status(db, store.root)}
                    elif not post and path.startswith("/api/agent/thread/"):
                        th_id = path.split("/")[-1]
                        result = agent_core.get_thread(db, th_id)
                        if isinstance(result, dict):
                            result["track_detail"] = work_tracks.get_track_detail_for_entity(db, "thread", th_id)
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
                        issued = device_identity.issue_scoped_pair_code(
                            db,
                            lifetime=int(data.get("lifetime") or 900),
                            access_scope=str(data.get("access_scope") or "full"),
                            allowed_lines=data.get("allowed_lines") if isinstance(data.get("allowed_lines"), list) else None,
                            allow_reciprocal=bool(data.get("allow_reciprocal", True)),
                            allow_host_exec=data.get("allow_host_exec") if isinstance(data.get("allow_host_exec"), bool) else None,
                            label=str(data.get("label") or ""),
                        )
                        term = _terminal_info(data_root=store.root)
                        result={
                            "code":issued["code"],
                            "expires_at":issued["expires_at"],
                            "access_scope":issued["access_scope"],
                            "allowed_lines":issued["allowed_lines"],
                            "terminal":term,
                            "app_pair_uri":_build_app_pair_uri(issued["code"], term),
                        }
                    elif post and path == "/api/device/identity":
                        ident_upd = device_identity.set_device_display_name(store.root, str(data.get("display_name") or data.get("name") or ""))
                        result = {"ok": True, "identity": ident_upd, "terminal": _terminal_info(data_root=store.root)}
                    elif post and path == "/api/device/revoke":
                        raw_ids = data.get("ids") if isinstance(data.get("ids"), list) else None
                        if raw_ids is not None:
                            clean_ids = list(dict.fromkeys(str(x).strip()[:120] for x in raw_ids if str(x or "").strip()))
                            if not clean_ids:
                                raise Problem("请指定要断开的设备")
                            ph = ",".join("?" for _ in clean_ids)
                            toks = [r[0] for r in db.execute(f"SELECT token FROM sessions WHERE id IN ({ph}) AND token!=?", (*clean_ids, session)).fetchall()]
                            removed_cnt = _delete_sessions_by_tokens(db, toks)
                        else:
                            dev_id = field(data, "id", 120)
                            toks = [r[0] for r in db.execute("SELECT token FROM sessions WHERE id=? AND token!=?", (dev_id, session)).fetchall()]
                            removed_cnt = _delete_sessions_by_tokens(db, toks)
                        result = {"removed": removed_cnt, "devices": devices(db, session, sinfo_cur)}
                    elif post and path == "/api/device/cleanup":
                        cur_ts = now()
                        raw_mode = str(data.get("mode") or "stale_desktop").strip().lower()
                        if raw_mode not in ("stale_desktop", "expired", "duplicates", "inactive", "all_other"):
                            raise Problem("不支持的清理模式")
                        drop_tokens: set[str] = {
                            str(r[0]) for r in db.execute("SELECT token FROM sessions WHERE until<=?", (cur_ts,)).fetchall()
                        }
                        if raw_mode == "stale_desktop":
                            for r in db.execute(
                                "SELECT token FROM sessions WHERE token!=? AND name IN ('本机桌面', '桌面浏览器')",
                                (session,),
                            ).fetchall():
                                drop_tokens.add(str(r[0]))
                        elif raw_mode == "duplicates":
                            all_rows = rows(
                                db,
                                """SELECT s.id, s.token, s.name, s.until, s.token=? AS current,
                                          COALESCE(sm.peer_device_id, '') AS peer_device_id,
                                          COALESCE(sm.client_kind, 'web') AS client_kind,
                                          COALESCE(sm.access_scope, 'full') AS access_scope,
                                          COALESCE(sm.allowed_lines_json, '[]') AS allowed_lines_json,
                                          COALESCE(sm.ua_hash, '') AS _ua_hash
                                   FROM sessions s LEFT JOIN session_meta sm ON sm.token=s.token
                                   WHERE s.until>?
                                   ORDER BY (s.token=?) DESC, COALESCE(NULLIF(sm.last_seen_at, 0), NULLIF(sm.created_at, 0), s.until - 2592000) DESC, s.until DESC""",
                                (session, cur_ts, session),
                            )
                            for r in all_rows:
                                try:
                                    al = json.loads(r.pop("allowed_lines_json", "[]") or "[]")
                                    r["allowed_lines"] = [str(x) for x in al if x] if isinstance(al, list) else []
                                except (ValueError, TypeError):
                                    r["allowed_lines"] = []
                            dup_ids = _compute_duplicate_session_ids(all_rows)
                            for r in all_rows:
                                if str(r.get("id") or "") in dup_ids and str(r.get("token") or "") != session:
                                    drop_tokens.add(str(r["token"]))
                        elif raw_mode == "inactive":
                            try:
                                days = int(data.get("inactive_days", 30))
                            except (TypeError, ValueError):
                                raise Problem("inactive_days 须为整数")
                            days = max(1, min(days, 365))
                            cutoff = cur_ts - days * 86400
                            for r in db.execute(
                                """SELECT s.token FROM sessions s LEFT JOIN session_meta sm ON sm.token=s.token
                                   WHERE s.token!=? AND COALESCE(NULLIF(sm.last_seen_at, 0), NULLIF(sm.created_at, 0), s.until - 2592000) <= ?""",
                                (session, cutoff),
                            ).fetchall():
                                drop_tokens.add(str(r[0]))
                        elif raw_mode == "all_other":
                            for r in db.execute("SELECT token FROM sessions WHERE token!=?", (session,)).fetchall():
                                drop_tokens.add(str(r[0]))
                        drop_tokens.discard(session)
                        removed_cnt = _delete_sessions_by_tokens(db, drop_tokens)
                        result = {"mode": raw_mode, "removed": removed_cnt, "devices": devices(db, session, sinfo_cur)}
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
                        result = goals_plans.get_goal_detail(db, gid, store_root=store.root)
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
                        result = one(db,"SELECT t.*,c.title,c.body,c.criteria,c.flow,c.goal,c.agent,c.reviewer FROM tasks t JOIN candidates c ON t.id=c.id WHERE t.id=?",(tid,))
                        from .learning import compare
                        result["acceptance"] = acceptance.read(db,tid)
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
                        result["attachments"] = uploads.task_attachments(db, tid)
                        result["artifacts"] = artifacts.list_task_artifacts(db, store.root, tid, include_abs=local_desktop)
                        result["turn_changes"] = code_changes.list_task_turn_changes(db, tid)
                        result["workspace_dir"] = str(artifacts.task_workspace(store.root, result["line"], tid, create=False)) if local_desktop else ""
                        result["context_card"] = collab.get_context_card(db, tid)
                        result["collab_links"] = collab.task_links_for(db, tid)
                        mode_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()
                        result["exec_mode"] = mode_row["value"] if mode_row else "full"
                        tp_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_params:" + tid,)).fetchone()
                        tp_val = {}
                        if tp_row and tp_row["value"]:
                            try:
                                parsed_tp = json.loads(tp_row["value"])
                                if isinstance(parsed_tp, dict):
                                    tp_val = parsed_tp
                            except (ValueError, TypeError):
                                tp_val = {}
                        result["model_params"] = tp_val
                        result["phases"] = task_phases(db, tid, result["flow"])
                        result["composer_models"] = composer_models.task_rules(db, tid)
                        from .store import task_stage_specs
                        result["stage_specs"] = task_stage_specs(db, tid)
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
                        task_background.attach([result], task_background.activity_map(db, store.root))
                        daemons.attach([result], daemons.summary_by_task(db, line=str(result.get("line") or "")))
                        result["plan"] = goals_plans.get_task_plan(db, tid)
                        result["todolist"] = task_todolist.get_todolist(db, tid)
                        result["queued_messages"] = task_queue.list_queue(db, tid)
                        steer_fb_one = task_queue.get_steer_feedback(db, tid)
                        if steer_fb_one:
                            result["steer_feedback"] = steer_fb_one
                        result["pending_question"] = task_queue.get_effective_pending_question(db, tid, task_row=result)
                        from .store import get_stage_recovery_info
                        recovery = get_stage_recovery_info(db, tid, task_row=result)
                        if recovery:
                            result["stage_recovery"] = recovery
                            if recovery["can_retry_review"]:
                                result["review_recovery"] = recovery
                        result["track_detail"] = work_tracks.get_track_detail_for_entity(db, "task", tid)
                        if result.get("status") == "done" and result.get("delivery") and result.get("flow") != "archive":
                            from . import turn_distill
                            latest_asst_turn = next(
                                (tr for tr in reversed(result.get("turns") or []) if isinstance(tr, dict) and tr.get("role") == "assistant"),
                                None,
                            )
                            stored_distill = latest_asst_turn.get("distill") if isinstance(latest_asst_turn, dict) else None
                            result["delivery_distill"] = turn_distill.ensure_fresh_distill(
                                stored_distill,
                                str((result.get("delivery") or {}).get("body") or ""),
                                flow=str(result.get("flow") or "brief"),
                                has_changes=bool(result.get("turn_changes")),
                                artifacts_count=len(result.get("artifacts") or []),
                            )
                        else:
                            result["delivery_distill"] = None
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
                        td_bytes = pack(result).encode("utf-8")
                        td_etag = '"' + hashlib.sha256(td_bytes).hexdigest()[:20] + '"'
                        headers["ETag"] = td_etag
                        if str(self.headers.get("If-None-Match") or "").strip() == td_etag:
                            self.reply(304, b"", headers=headers)
                            return
                        self._preencoded_payload = (id(result), td_bytes)
                        self.reply(200, result, headers=headers)
                        return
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
                        result = app_update.download_status(db)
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
                            target_version=upd_cur["latest_version"],
                            mirror_id=mirror_id,
                            custom_mirror=custom_m,
                        )
                        result = {"ok": True, "download": dl_state}
                    elif post and path == "/api/update/download/cancel":
                        result = {"ok": True, "download": app_update.DOWNLOAD_MANAGER.cancel()}
                    elif post and path == "/api/update/open-installer":
                        if not eff_local_desktop:
                            raise Problem("仅限本机桌面端打开已下载安装包", 403)
                        cur_dl = app_update.download_status(db)
                        target_path = str(data.get("path") or cur_dl.get("file_path") or "")
                        if cur_dl["status"] != "ready" or target_path != cur_dl.get("file_path"):
                            raise Problem("安装包已失效，请重新检查更新", 409)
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
                                region=str(data["region"]) if "region" in data else None,
                            )
                        except ValueError as exc:
                            raise Problem(str(exc), 400)
                        result = {"relay": relay_client.format_relay_ui_status(rel_stat), "terminal": _terminal_info(data_root=store.root)}
                    elif post and path == "/api/logout":
                        db.execute("DELETE FROM session_meta WHERE token=?", (session,))
                        db.execute("DELETE FROM sessions WHERE token=?", (session,))
                        headers["Set-Cookie"]="apliot=; Path=/; Max-Age=0; SameSite=Strict; HttpOnly"
                        result = {}
                    elif post:
                        result = mutate(db,path,data,store_root=store.root,sinfo=sinfo_cur,answer_approval=answer_approval)
                        if isinstance(result, dict) and result.get("cancel_ids"):
                            cancel_ids.extend(result.pop("cancel_ids") or [])
                        if path == "/api/task/action" and data.get("action") in ("pause", "stop"):
                            tid = str(data.get("id") or "").strip()
                            if tid:
                                cancel_ids.append(tid)
                    else:
                        raise Problem("页面不存在",404)
            cancel_leases_map: dict[str, str] = {}
            if isinstance(result, dict) and result.get("cancel_leases"):
                cl_raw = result.pop("cancel_leases", None)
                if isinstance(cl_raw, dict):
                    cancel_leases_map.update({str(k): str(v or "") for k, v in cl_raw.items()})
            elif isinstance(result, dict) and "cancel_leases" in result:
                result.pop("cancel_leases", None)
            if cancel_ids:
                is_int = bool(isinstance(result, dict) and result.get("interrupted"))
                for tid in cancel_ids:
                    if not tid:
                        continue
                    exp_lease = cancel_leases_map.get(tid, "")
                    if exp_lease:
                        cancel_and_reset_interrupted(
                            [{"tid": tid, "lease": exp_lease}],
                            reset_stream=is_int,
                            phase="已插队 · 重新执行" if is_int else "重新执行",
                        )
                    else:
                        cancel_task_process(tid)
                        if is_int:
                            from . import stream_bus
                            stream_bus.start_stage(tid, phase="已插队 · 重新执行")
            if isinstance(result, dict):
                pending_cleanup = result.pop("_cleanup_artifacts", None)
                if isinstance(pending_cleanup, list) and pending_cleanup:
                    for art_line, art_tid in pending_cleanup:
                        _safe_rmtree_under(store.root / "artifacts", store.root / "artifacts" / str(art_line) / str(art_tid))
                if result.pop("wake_team_sync", False):
                    team_client.wake_team_sync()
                direct_nudge = result.pop("direct_feishu_nudge", None)
                if isinstance(direct_nudge, dict) and direct_nudge.get("open_id"):
                    result["feishu_delivery"] = team_client.send_feishu_direct_text(
                        store.root,
                        open_id=str(direct_nudge.get("open_id") or ""),
                        text=str(direct_nudge.get("text") or ""),
                        idempotency_key=str(direct_nudge.get("idempotency_key") or ""),
                    )
            if post and (
                path in (
                    "/api/candidate/run", "/api/confirm", "/api/task/followup",
                    "/api/task/acceptance", "/api/task/action", "/api/task/queue/steer", "/api/task/plan/confirm", "/api/task/question/answer", "/api/task/browser-grant",
                    "/api/goal/launch", "/api/goal/action", "/api/goal/approval", "/api/goal/criterion", "/api/goal/node/create", "/api/goal/node/update", "/api/goal/node/delete", "/api/my-workflows/run",
                    "/api/my-workflows/run/decide", "/api/collab/synthesize", "/api/tracks/item/split", "/api/tracks/review",
                )
                or path.startswith("/in/")
                or bool(cancel_ids)
            ):
                wake_workers()
            self.reply(200,result,headers=headers)

        def safe(self,post):
            try:
                self.dispatch(post)
            except Problem as exc:
                payload = {"error": str(exc)}
                if isinstance(getattr(exc, "extra", None), dict):
                    payload.update(exc.extra)
                self.reply(exc.status, payload)
            except (ValueError,KeyError,TypeError) as exc:
                self.reply(400,{"error":"请求参数不完整或格式错误"})
            except Exception as exc:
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
                if path.startswith("/api/peers/") and "/proxy/" in path:
                    if str(self.headers.get("X-Veeco-Peer-Proxy") or "").strip() == "1":
                        self.send_response(403)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    rem_p = path.removeprefix("/api/peers/")
                    peer_id, sub_p = rem_p.split("/proxy/", 1)
                    sub_path_clean = "/" + sub_p.lstrip("/")
                    qs_p = parse_qs(parsed_url.query)
                    raw_match_p = re.fullmatch(r"/api/artifact/([0-9a-f]{24})/raw", sub_path_clean)
                    pmt_val = str((qs_p.get("pmt") or [""])[0] or "").strip()
                    mt_val = str((qs_p.get("mt") or [""])[0] or "").strip()
                    dl_p = str((qs_p.get("download") or [""])[0]).lower() in ("1", "true", "yes")
                    has_sess_hdr_p = bool(
                        cookie_values(self.headers, "apliot")
                        or str(self.headers.get("Authorization") or "").strip().lower().startswith("bearer ")
                    )
                    use_media_token_only = False
                    if raw_match_p and pmt_val:
                        if dl_p or not mt_val:
                            raise Problem("媒体预览令牌参数无效", 403)
                        if has_sess_hdr_p:
                            with store.read() as db:
                                sinfo_p = self.session_info(db)
                                if session_scope.is_line_scoped(sinfo_p) or str(sinfo_p.get("client_kind") or "") == "desktop_peer":
                                    raise Problem("受限协作会话或对端桌面会话无权调用跨端代理", 403)
                        if not html_preview.verify_proxy_media_token(
                            store.root,
                            pmt_val,
                            expected_peer_id=peer_id,
                            expected_aid=raw_match_p.group(1),
                            expected_mini_mt=mt_val,
                        ):
                            raise Problem("媒体预览令牌无效或已过期", 403)
                        use_media_token_only = True
                        stripped_q = [(k, v) for k, vs in qs_p.items() if k != "pmt" for v in vs]
                        sub_with_q = sub_path_clean + ("?" + urlencode(stripped_q) if stripped_q else "")
                    else:
                        with store.read() as db:
                            sinfo_p = self.session_info(db)
                            if session_scope.is_line_scoped(sinfo_p) or str(sinfo_p.get("client_kind") or "") == "desktop_peer":
                                raise Problem("受限协作会话或对端桌面会话无权调用跨端代理", 403)
                        sub_with_q = sub_path_clean + ("?" + parsed_url.query if parsed_url.query else "")
                    peers.proxy_peer_request(
                        store,
                        self,
                        peer_id,
                        sub_with_q,
                        method="HEAD",
                        media_token_only=use_media_token_only,
                    )
                    return
                if path.startswith("/api/artifact/") and path.endswith("/raw"):
                    aid = path.removeprefix("/api/artifact/").removesuffix("/raw").strip("/")
                    qs = parse_qs(parsed_url.query)
                    download = str((qs.get("download") or [""])[0]).lower() in ("1", "true", "yes")
                    mt_tok = str((qs.get("mt") or [""])[0] or "").strip()
                    media_token_only = str(self.headers.get("X-Veeco-Media-Token-Only") or "").strip() == "1"
                    has_auth_hdr = bool(
                        cookie_values(self.headers, "apliot")
                        or str(self.headers.get("Authorization") or "").strip().lower().startswith("bearer ")
                    )
                    with store.read() as db:
                        if media_token_only or not has_auth_hdr:
                            if has_auth_hdr:
                                self.session(db)
                            art_meta_row = db.execute(
                                "SELECT line FROM task_artifacts WHERE id=?", (aid,)
                            ).fetchone() if artifacts.ALLOWED_ID_RE.match(aid) else None
                            if download or not mt_tok or not art_meta_row:
                                raise Problem("媒体预览令牌无效或已过期", 403)
                            if not html_preview.verify_media_token(
                                store.root,
                                mt_tok,
                                expected_aid=aid,
                                expected_line=str(art_meta_row["line"] or ""),
                            ):
                                raise Problem("媒体预览令牌无效或已过期", 403)
                            file_path, mime, fname, force_att, integrity = artifacts.load_artifact_file_info(db, store.root, aid, include_integrity=True)
                            if not artifacts.is_inline_media_or_image_mime(mime) or force_att:
                                raise Problem("媒体预览令牌仅限读取图片或音视频产物", 403)
                        else:
                            self.session(db)
                            file_path, mime, fname, force_att, integrity = artifacts.load_artifact_file_info(db, store.root, aid, include_integrity=True)
                    if artifacts.is_inline_media_mime(mime) and not download and not force_att:
                        payload = artifacts.read_artifact_response(file_path, integrity) if integrity is not None else None
                        self._serve_upload_range(
                            file_path,
                            mime,
                            {"filename": fname, "mime": mime, "kind": "video" if artifacts.is_inline_video_mime(mime) else "audio"},
                            head_only=True,
                            artifact_media=True,
                            verified_payload=payload,
                        )
                        return
                    if not download and not force_att and mime.startswith("image/"):
                        st_info = file_path.stat()
                        total_sz = len(artifacts.read_artifact_response(file_path, integrity)) if integrity is not None else int(st_info.st_size)
                        self.send_response(200)
                        self.send_header("Content-Type", mime)
                        self.send_header("Content-Length", str(total_sz))
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.end_headers()
                        return
                if path.startswith("/api/office/upload/"):
                    aid = path.removeprefix("/api/office/upload/")
                    qs = parse_qs(parsed_url.query)
                    want_poster = (qs.get("poster") or [""])[0] == "1"
                    req_w = uploads.normalize_thumb_width((qs.get("w") or [""])[0])
                    with store.read() as db:
                        self.session(db)
                        file_path, mime, meta = uploads.load_upload_path(db, store.root, aid, poster=want_poster)
                    if req_w > 0 and mime.startswith("image/") and uploads.is_inline_safe_upload(meta):
                        file_path, mime = uploads.get_or_create_image_thumbnail(
                            file_path,
                            mime,
                            Path(store.root) / "uploads" / ".thumbs",
                            f"{aid}_p" if want_poster else aid,
                            req_w,
                        )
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

        def do_PATCH(self):
            self.safe(True)

        def do_DELETE(self):
            self.safe(True)
    return Handler
