"""Start a LAN-only TLS listener and a loopback listener against one authoritative store."""
import argparse
import hashlib
import ipaddress
import os
from pathlib import Path
import ssl
import subprocess
import threading
from http.server import ThreadingHTTPServer

from app import DEFAULT_DATA,make_pair
from workbench.agents import loop
from workbench.knowledge import sync_loop
from workbench.grok import grok_loop
from workbench.application.im.feishu import notify_loop
from workbench.application.im.weekly import poll_loop as weekly_loop
from workbench.lan_tls import ensure_lan_cert
from workbench.server import _detect_lan_ip, handler, set_lan_listener_status
from workbench.sources import poll_loop
from workbench.store import Store
from workbench.triage import triage_loop


def lan_ip():
    detected = _detect_lan_ip()
    if detected:
        return detected
    for name in ("en0","en1","en2"):
        try:
            output=subprocess.check_output(["/sbin/ifconfig",name],stderr=subprocess.DEVNULL,text=True)
        except (OSError,subprocess.SubprocessError):
            continue
        for line in output.splitlines():
            pieces=line.split()
            if len(pieces)>1 and pieces[0]=="inet":
                ip=ipaddress.IPv4Address(pieces[1])
                if ip.is_private and not ip.is_loopback and not ip.is_link_local:
                    return str(ip)
    raise RuntimeError("没有可用局域网地址，可用 app.py serve 启动本机服务")


def tls(root,ip):
    ctx, fp, _, _ = ensure_lan_cert(root, ip)
    return ctx, fp


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument("--pair-only",action="store_true")
    args=parser.parse_args()
    store=Store(DEFAULT_DATA)
    ip=lan_ip()
    ctx,fp=tls(store.root,ip)
    local="http://127.0.0.1:8765"
    mobile="https://"+ip+":8766"
    if args.pair_only:
        make_pair(store,mobile)
        return
    # Bind both before starting workers, so a duplicate launcher cannot execute jobs.
    lan=ThreadingHTTPServer((ip,8766),handler(store,True))
    lan.socket=ctx.wrap_socket(lan.socket,server_side=True)
    desktop=ThreadingHTTPServer(("127.0.0.1",8765),handler(store,local_desktop=True))
    stop=threading.Event()
    for func in (loop,poll_loop,triage_loop,grok_loop,notify_loop,sync_loop,weekly_loop):
        threading.Thread(target=func,args=(store,stop),daemon=True).start()
    threading.Thread(target=lan.serve_forever,daemon=True).start()
    set_lan_listener_status(True, mobile, 8766, "", cert_sha256=fp)
    make_pair(store,mobile)
    print("电脑 "+local+" · 手机 "+mobile+" · 证书 SHA-256 "+fp,flush=True)
    try:
        desktop.serve_forever()
    finally:
        stop.set()
        lan.shutdown()
        lan.server_close()
        desktop.server_close()


if __name__=="__main__":
    main()
