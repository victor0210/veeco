"""Owner-only Tailscale Serve ingress for the phone UI. All state is local to the Mac."""
import argparse
import json
import os
import plistlib
import subprocess
import sys
import threading
import urllib.request
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from app import DEFAULT_DATA, make_pair
from workbench import gateway_proxy
from workbench.bot_avatar_assets import CLOSEUP_ASSET_PATHS
from workbench.server import handler
from workbench.store import Store

PORT = 8767
CORE_UPSTREAM_URL = "http://127.0.0.1:8765"
VPN_DIR = Path.home()/"Library/Application Support/Apliot/Tailscale"
SOCKET = VPN_DIR/"daemon.sock"
CLIENT = Path("/opt/homebrew/opt/tailscale/bin/tailscale")
DAEMON = CLIENT.with_name("tailscaled")
LABEL = "local.apliot.tailscaled"
PORTAL = "local.apliot.phone"
ROOT = Path(__file__).resolve().parent


def ts(*args, timeout=15):
    return subprocess.run([str(CLIENT),"--socket="+str(SOCKET),*args],
                          capture_output=True,text=True,timeout=timeout)


def status():
    result=ts("status","--json")
    if not result.stdout:
        raise RuntimeError("Veeco 私网节点尚未就绪")
    return json.loads(result.stdout)


def identity(info):
    if info.get("BackendState")!="Running":
        raise RuntimeError("请先完成 Veeco 私网节点的 Tailscale 登录")
    node=info["Self"]
    owner=info.get("User",{}).get(str(node["UserID"]),{}).get("LoginName","")
    name=node.get("DNSName","").rstrip(".")
    if not owner or not name.endswith(".ts.net"):
        raise RuntimeError("无法验证节点所有者或私网 DNS 名称")
    return owner,"https://"+name


def mobile_handler(store, owner, *, upstream_url=None):
    if not owner:
        raise ValueError("需要私网节点所有者")
    base=handler(store,secure=True)
    class MobileHandler(base):
        timeout=30
        def dispatch(self, post):
            if self.headers.get_all("Tailscale-User-Login",[]) != [owner]:
                self.reply(403,{"error":"仅限节点所有者已登录的私网设备"})
                return
            path=urlsplit(self.path).path
            if gateway_proxy.is_blocked_remote_path(path):
                self.reply(404,{"error":"手机入口无此资源"})
                return
            is_vendor_svg = path.startswith("/icons/vendors/") and path.endswith(".svg") and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in path[len("/icons/vendors/"):-4])
            if not (path in ("/","/health","/i18n.js","/app.js","/views.js","/a2ui.js","/agent.js","/sprites.js","/office_skins.js","/office.js","/browser_live.js","/native_bridge.js","/mobile_codex.js","/onboarding.js","/slash_plan.js","/skills.js","/schema_form.js","/my_workflows.js","/workflow_hub.js","/team.js","/bot_graph.js","/bot_goals.js","/goal_reporting.js","/goal_chat.js","/goal_journey.js","/goal_canvas.js","/bot.js","/debug_panel.js","/app_update.js","/app_update.css","/app.css","/manifest.json","/favicon.png","/icon-180.png","/icon-192.png","/icon-512.png") or path in CLOSEUP_ASSET_PATHS or is_vendor_svg or path.startswith("/api/")):
                self.reply(404,{"error":"手机入口无此资源"})
                return
            if post and self.headers.get("Sec-Fetch-Site")=="cross-site":
                self.reply(403,{"error":"需要同源操作"})
                return
            if upstream_url and path != "/health":
                proxied = gateway_proxy.proxy_request(
                    self,
                    upstream_url,
                    method="POST" if post else "GET",
                )
                if proxied is not None:
                    return
            super().dispatch(post)
        def do_HEAD(self):
            if self.headers.get_all("Tailscale-User-Login",[]) != [owner]:
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            path=urlsplit(self.path).path
            if gateway_proxy.is_blocked_remote_path(path):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            is_vendor_svg = path.startswith("/icons/vendors/") and path.endswith(".svg") and all(c in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in path[len("/icons/vendors/"):-4])
            if not (path in ("/","/health","/i18n.js","/app.js","/views.js","/a2ui.js","/agent.js","/sprites.js","/office_skins.js","/office.js","/browser_live.js","/native_bridge.js","/mobile_codex.js","/onboarding.js","/slash_plan.js","/skills.js","/schema_form.js","/my_workflows.js","/workflow_hub.js","/team.js","/bot_graph.js","/bot_goals.js","/goal_reporting.js","/goal_chat.js","/goal_journey.js","/goal_canvas.js","/bot.js","/debug_panel.js","/app_update.js","/app_update.css","/app.css","/manifest.json","/favicon.png","/icon-180.png","/icon-192.png","/icon-512.png") or path in CLOSEUP_ASSET_PATHS or is_vendor_svg or path.startswith("/api/")):
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if upstream_url and path != "/health":
                proxied = gateway_proxy.proxy_request(self, upstream_url, method="HEAD")
                if proxied is not None:
                    return
            super().do_HEAD()
        def end_headers(self):
            self.send_header("Strict-Transport-Security","max-age=31536000")
            super().end_headers()
    return MobileHandler


def install_job(label,settings):
    VPN_DIR.mkdir(mode=0o700,parents=True,exist_ok=True)
    folder=Path.home()/"Library/LaunchAgents"
    folder.mkdir(exist_ok=True)
    file=folder/(label+".plist")
    content=plistlib.dumps(settings)
    if file.exists() and file.read_bytes()!=content:
        raise RuntimeError("同名 LaunchAgent 已存在，请核对配置")
    file.write_bytes(content)
    svc=f"gui/{os.getuid()}"
    if subprocess.run(["launchctl","print",svc+"/"+label],capture_output=True).returncode:
        subprocess.run(["launchctl","bootstrap",svc,str(file)],check=True)


def install_daemon():
    if not DAEMON.is_file():
        raise RuntimeError("未找到 ARM Homebrew 安装的 tailscaled")
    settings={"Label":LABEL,"ProgramArguments":[str(DAEMON),"--tun=userspace-networking",
              "--no-logs-no-support","--statedir="+str(VPN_DIR),"--socket="+str(SOCKET)],
              "RunAtLoad":True,"KeepAlive":True,"ThrottleInterval":15,"Umask":0o077}
    install_job(LABEL,settings)
    for _ in range(40):
        if SOCKET.is_socket():
            return
        time.sleep(.25)
    raise RuntimeError("私网后台服务未生成本地控制套接字")


def core_watch(stop):
    # The existing workstation process normally owns the scheduler. Recover it
    # on login/network change when the local desktop listener is unavailable.
    health=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    child=None
    try:
        while not stop.is_set():
            try:
                with health.open("http://127.0.0.1:8765/health",timeout=2) as response:
                    healthy=json.load(response).get("ok") is True
            except (OSError,ValueError):
                healthy=False
            if not healthy and (child is None or child.poll() is not None):
                child=subprocess.Popen([sys.executable,str(ROOT/"app.py"),"serve"])
            stop.wait(10)
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            child.wait(timeout=8)


def install_portal():
    settings={"Label":PORTAL,"ProgramArguments":[sys.executable,str(ROOT/"remote_access.py"),"serve"],
              "WorkingDirectory":str(ROOT),"RunAtLoad":True,"KeepAlive":True,"ThrottleInterval":20,
              "Umask":0o077,"EnvironmentVariables":{"PATH":os.environ["PATH"],"PYTHONUNBUFFERED":"1"},
              "StandardOutPath":str(VPN_DIR/"phone.log"),"StandardErrorPath":str(VPN_DIR/"phone.log")}
    install_job(PORTAL,settings)


def serve():
    while True:
        try:
            info=status()
            if info.get("BackendState")=="Running":
                break
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):
            pass
        time.sleep(3)
    owner,url=identity(info)
    try:
        DEFAULT_DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
        ts_url_file = DEFAULT_DATA / "tailscale-url"
        tmp_file = DEFAULT_DATA / ".tailscale-url.tmp"
        tmp_file.write_text(url + "\n", encoding="utf-8")
        tmp_file.chmod(0o600)
        tmp_file.replace(ts_url_file)
    except OSError:
        pass
    with ThreadingHTTPServer(("127.0.0.1",PORT),mobile_handler(Store(DEFAULT_DATA),owner,upstream_url=CORE_UPSTREAM_URL)) as http:
        active=ts("serve","status","--json")
        if active.returncode:
            raise RuntimeError("无法读取私网 Serve 配置")
        if any(json.loads(active.stdout or "{}").get("AllowFunnel",{}).values()):
            raise RuntimeError("节点已配置公开入口，停止启动手机服务")
        subprocess.run([str(CLIENT),"--socket="+str(SOCKET),"serve","--bg","--https=443",
                        "http://127.0.0.1:"+str(PORT)],check=True)
        print("Veeco 私网手机入口 "+url,flush=True)
        stop=threading.Event()
        threading.Thread(target=core_watch,args=(stop,),daemon=True).start()
        try:
            http.serve_forever()
        finally:
            stop.set()


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument("command",choices=("install-vpn","install-portal","login","serve","pair","status"))
    cmd=parser.parse_args().command
    if cmd=="install-vpn":
        install_daemon()
    elif cmd=="install-portal":
        install_portal()
    elif cmd=="login":
        subprocess.run([str(CLIENT),"--socket="+str(SOCKET),"up","--accept-dns=false",
                        "--accept-routes=false","--hostname=apliot-workbench"],check=True)
    elif cmd=="serve":
        serve()
    elif cmd=="pair":
        _,url=identity(status())
        make_pair(Store(DEFAULT_DATA),url)
    else:
        print(status().get("BackendState","unknown"))


if __name__=="__main__":
    main()
