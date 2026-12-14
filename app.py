#!/usr/bin/env python3
import argparse
import html
import importlib
import ipaddress
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import threading
from http.server import ThreadingHTTPServer

from workbench.server import _detect_lan_ip, handler, set_lan_listener_status, set_subsystem_health
from workbench.store import Store,digest,now,one,uid

ROOT = Path(__file__).resolve().parent
DEFAULT_DATA = ROOT/".runtime"


def issue_pair(store, lifetime):
    from workbench import device_identity
    code = secrets.token_urlsafe(18)
    with store.tx() as db:
        device_identity.issue_scoped_pair_code(db, lifetime=lifetime, code=code)
    return code


def make_pair(store, url):
    code = issue_pair(store, 900)
    link = url.rstrip("/")+"/#pair="+code
    page = store.root/"配对.html"
    page.write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Veeco 配对</title><h1>连接工作台</h1><p>每个设备使用独立的一次性配对码，15 分钟有效。</p><p><a href="'+html.escape(link)+'">连接此设备</a></p><p>手机打开 '+html.escape(url)+' 后输入：</p><code>'+code+'</code>')
    page.chmod(0o600)
    print("一次性配对入口已写入",page,flush=True)


def _auto_enable_dev_hooks():
    """Auto-bind repo .githooks on first dev serve so contributors follow veeco-dev-skill defaults."""
    if os.getenv("VEECO_DESKTOP_PACKAGED") == "1" or os.getenv("CI") == "true" or os.getenv("APLIOT_DISABLE_AUTO_HOOKS") == "1":
        return
    if not (ROOT / ".git").exists() or not (ROOT / ".githooks" / "pre-commit").is_file():
        return
    try:
        cur = subprocess.run(
            ["git", "-C", str(ROOT), "config", "--local", "--get", "core.hooksPath"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        if cur.returncode == 0 and cur.stdout.strip():
            return
        res = subprocess.run(
            ["git", "-C", str(ROOT), "config", "core.hooksPath", ".githooks"],
            capture_output=True,
            timeout=2,
        )
        if res.returncode == 0:
            print("[veeco-dev] Activated repo .githooks (veeco-dev-skill)", flush=True)
    except Exception:
        pass


def desktop_page(store):
    # Private Finder entry. The fragment is consumed by the browser, not sent in the HTTP URL.
    link = "http://127.0.0.1:8765/#desktop="+issue_pair(store,90)
    page = store.root/"电脑入口.html"
    page.write_text('<!doctype html><meta charset="utf-8"><meta name="referrer" content="no-referrer">'
                    '<title>打开 Veeco</title><meta http-equiv="refresh" content="0;url='+link+'">'
                    '<a href="'+link+'">进入电脑工作台</a>', encoding="utf-8")
    page.chmod(0o600)
    return page


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("command",choices=("serve","worker","pair","revoke","target","desktop"))
    p.add_argument("--data",type=Path,default=DEFAULT_DATA)
    p.add_argument("--host",default="127.0.0.1")
    p.add_argument("--port",type=int,default=8765)
    p.add_argument("--cert",type=Path)
    p.add_argument("--key",type=Path)
    p.add_argument("--url",default="http://127.0.0.1:8765")
    p.add_argument("--no-worker",action="store_true")
    p.add_argument("--line",default="personal")
    p.add_argument("--name")
    p.add_argument("--path",type=Path)
    p.add_argument("--kind",choices=("folder","hook","project"),default="folder")
    args=p.parse_args()
    store=Store(args.data)
    if args.command=="target":
        if not args.path or not args.name:
            p.error("请指定已授权目标的 --path 与 --name")
        path=args.path.resolve(strict=True)
        if (args.kind=="folder" and not path.is_dir()) or (args.kind in ("hook","project") and not (path.is_file() and os.access(path,os.X_OK))):
            p.error("目标目录或可执行适配器无效")
        with store.tx() as db:
            one(db,"SELECT id FROM lines WHERE id=?",(args.line,))
            db.execute("INSERT INTO targets VALUES(?,?,?,?,?)",(uid(),args.line,args.name,str(path),args.kind))
        return
    if args.command=="desktop":
        desktop_page(store)
        return
    if args.command=="pair":
        make_pair(store,args.url)
        return
    if args.command=="revoke":
        with store.tx() as db:
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM meta WHERE key LIKE 'pair:%'")
        return
    stop = threading.Event()
    if args.command=="worker":
        from workbench.agents import loop
        from workbench.knowledge import sync_loop
        threading.Thread(target=sync_loop,args=(store,stop),daemon=True).start()
        loop(store,stop)
        return
    def _start_daemon(name, module_name, attr, *, args_tuple=None, kwargs_dict=None):
        try:
            mod = importlib.import_module(module_name)
            fn = getattr(mod, attr)
            t = threading.Thread(target=fn, args=(args_tuple if args_tuple is not None else (store, stop)), kwargs=(kwargs_dict or {}), daemon=True)
            t.start()
            set_subsystem_health(name, "ok")
        except Exception as exc:
            set_subsystem_health(name, "degraded", f"{type(exc).__name__}: {exc}")
            print(f"可选通道 {name} 已跳过（不阻塞启动）：{type(exc).__name__}: {exc}", flush=True)

    _auto_enable_dev_hooks()
    secure = bool(args.cert and args.key)
    if not secure and not ipaddress.ip_address(args.host).is_loopback:
        p.error("非回环地址必须指定 --cert 和 --key")
    from workbench import browser_auth, ext_bridge, mcp_hub, providers
    from workbench.store import recover_orphaned_leases
    ext_bridge.configure_store_root(store.root)
    with store.tx() as db:
        providers.sync_runtime_overrides(db)
        if not args.no_worker:
            recovered = recover_orphaned_leases(db)
            if recovered:
                print(f"已立即恢复 {recovered} 个重启前中断的运行中任务", flush=True)
    server = ThreadingHTTPServer((args.host,args.port),handler(store,secure,local_desktop=(args.host=="127.0.0.1" and not secure)))
    if not secure and ipaddress.ip_address(args.host).is_loopback:
        hub_tok = mcp_hub.ensure_runtime_hub_token()
        mcp_hub.set_runtime_hub_endpoint(f"http://127.0.0.1:{server.server_port}/api/internal/mcp-hub", hub_tok)
        local_api_url = f"http://127.0.0.1:{server.server_port}"
        browser_auth.set_runtime_local_api_url(local_api_url)
        shim_bin = str(browser_auth.ensure_local_browser_cli_shim(store.root))
        cur_path = os.environ.get("PATH", "")
        if shim_bin and shim_bin not in cur_path.split(os.pathsep):
            os.environ["PATH"] = f"{shim_bin}{os.pathsep}{cur_path}" if cur_path else shim_bin
        os.environ["VEECO_RUNTIME_ROOT"] = str(store.root.resolve())
        os.environ["VEECO_LOCAL_API_URL"] = local_api_url
    if secure:
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(args.cert,args.key)
        server.socket=ctx.wrap_socket(server.socket,server_side=True)
    if not args.no_worker:
        providers.warmup_cli_models_async(store)
        try:
            from workbench import acp_client, agents as agents_mod, codex_client
            avail_agents = agents_mod.available()
            router_cwd = store.root / ".veeco_router_cwd"
            if "antigravity" in avail_agents and acp_client.is_agy_acp_enabled():
                agy_raw = (os.getenv("APLIOT_AGY_BIN") or providers.cli_override_bin("antigravity") or "agy").strip() or "agy"
                agy_bin = agents_mod._resolve_binary(agy_raw)
                if agy_bin:
                    is_full = agents_mod.exec_mode() != "sandbox"
                    acp_client.warmup_pool_async(
                        agy_bin,
                        full_local=is_full,
                        work_dir=str(store.root),
                    )
                    router_cwd.mkdir(mode=0o700, parents=True, exist_ok=True)
                    acp_client.warmup_pool_async(
                        agy_bin,
                        full_local=False,
                        work_dir=str(router_cwd),
                        lanes=("quick",),
                    )
            if "codex" in avail_agents and codex_client.is_enabled():
                cdx_raw = (os.getenv("APLIOT_CODEX_BIN") or providers.cli_override_bin("codex") or "codex").strip() or "codex"
                cdx_bin = agents_mod._resolve_binary(cdx_raw)
                if cdx_bin:
                    cdx_model = ""
                    try:
                        with store.read() as _db_wm:
                            cdx_model = providers.cli_agent_model("codex", db=_db_wm) or providers._codex_local_defaults().get("model", "")
                    except Exception:
                        cdx_model = ""
                    codex_client.warmup_router_async(
                        cdx_bin,
                        base_dir=store.root,
                        work_dir=str(router_cwd),
                        explicit_model=cdx_model,
                    )
        except Exception:
            pass
        _start_daemon("knowledge_sync", "workbench.knowledge", "sync_loop")
        _start_daemon("worker_dispatcher", "workbench.agents", "loop", kwargs_dict={"handle_release": True})
        _start_daemon("weekly_im", "workbench.application.im.weekly", "poll_loop")
        _start_daemon("schedules", "workbench.schedules", "poll_loop")
        _start_daemon("work_tracks_radar", "workbench.work_tracks", "poll_loop")
        _start_daemon("feishu_notify", "workbench.application.im.feishu", "notify_loop")
        _start_daemon("grok", "workbench.grok", "grok_loop")
        _start_daemon("triage", "workbench.triage", "triage_loop")
        _start_daemon("source_poll", "workbench.sources", "poll_loop")
        _start_daemon("app_update", "workbench.app_update", "update_loop")
        _start_daemon("browser_idle_reap", "workbench.browser_pool", "idle_reap_loop")
        _start_daemon("secretary_autonomy", "workbench.secretary_autonomy", "autonomy_loop")
        if os.getenv("APLIOT_DISABLE_TEAM_SYNC", "").strip() != "1":
            _start_daemon("team_sync", "workbench.team_client", "team_sync_loop")
            _start_daemon("feishu_proxy", "workbench.feishu_proxy", "proxy_poll_loop")
    lan_state = {"server": None, "bonjour": None, "ip": ""}

    def _stop_lan_listener():
        bonjour_proc = lan_state.get("bonjour")
        lan_state["bonjour"] = None
        if bonjour_proc is not None and bonjour_proc.poll() is None:
            try:
                bonjour_proc.terminate()
                bonjour_proc.wait(timeout=3)
            except Exception:
                pass
        lan_server = lan_state.get("server")
        lan_state["server"] = None
        if lan_server is not None:
            try:
                lan_server.shutdown()
                lan_server.server_close()
            except Exception:
                pass

    def _lan_listener_loop():
        from workbench.lan_tls import ensure_lan_cert, start_bonjour_advertiser, start_lan_https_thread
        import socket as _sock
        while not stop.is_set():
            try:
                lan_ip = _detect_lan_ip()
                if not lan_ip:
                    if lan_state.get("server") is not None:
                        _stop_lan_listener()
                        lan_state["ip"] = ""
                    set_lan_listener_status(False, "", 8766, "未检测到局域网 IP")
                    set_subsystem_health("lan_https", "skipped", "未检测到局域网 IP")
                elif lan_ip != lan_state.get("ip") or lan_state.get("server") is None:
                    prev_ip = lan_state.get("ip") or ""
                    if lan_state.get("server") is not None:
                        _stop_lan_listener()
                    lan_ctx, _fp, _, _ = ensure_lan_cert(store.root, lan_ip)
                    lan_srv, lan_url, lan_err = start_lan_https_thread(
                        lan_ip, 8766, lan_ctx, handler(store, True, local_desktop=False)
                    )
                    lan_state["server"] = lan_srv
                    lan_state["ip"] = lan_ip if lan_srv else ""
                    set_lan_listener_status(bool(lan_srv), lan_url, 8766, lan_err, cert_sha256=_fp if lan_srv else "")
                    if lan_srv:
                        from workbench import device_identity
                        ident = device_identity.get_device_identity(store.root)
                        lan_state["bonjour"] = start_bonjour_advertiser(
                            ident["display_name"] or _sock.gethostname().removesuffix(".local"),
                            8766,
                            fp=_fp,
                            device_id=ident["device_id"],
                        )
                        set_subsystem_health("lan_https", "ok", lan_url)
                        verb = f"reloaded ({prev_ip} -> {lan_ip})" if prev_ip else "listening"
                        print(f"Veeco LAN HTTPS {verb} on {lan_url}", flush=True)
                    elif lan_err:
                        set_subsystem_health("lan_https", "degraded", lan_err)
                        print(f"Veeco LAN HTTPS skipped: {lan_err}", flush=True)
            except Exception as exc:
                set_lan_listener_status(False, "", 8766, str(exc))
                set_subsystem_health("lan_https", "degraded", f"{type(exc).__name__}: {exc}")
                print(f"Veeco LAN HTTPS skipped: {exc}", flush=True)
            stop.wait(15.0)

    is_primary_local = (
        not secure
        and args.host in ("127.0.0.1", "localhost")
        and int(args.port) == 8765
    )
    if is_primary_local and os.getenv("APLIOT_DISABLE_LAN", "").strip() != "1":
        threading.Thread(target=_lan_listener_loop, name="apliot-lan-watch", daemon=True).start()
    if is_primary_local and os.getenv("APLIOT_DISABLE_RELAY", "").strip() != "1":
        _start_daemon(
            "relay_tunnel",
            "workbench.relay_client",
            "relay_loop",
            kwargs_dict={"local_host": "127.0.0.1", "local_port": int(args.port)},
        )
    print(f"Veeco listening on {args.host}:{args.port}",flush=True)
    try:
        server.serve_forever()
    finally:
        stop.set()
        try:
            mcp_hub.HUB_POOL.close_all()
        except Exception:
            pass
        set_lan_listener_status(False, "", 8766, "")
        _stop_lan_listener()
        server.server_close()


if __name__ == "__main__":
    main()
