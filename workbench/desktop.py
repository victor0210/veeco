"""Recognize a browser connection owned by the Mac account running this workspace."""
import os
import subprocess
import sys


def same_desktop_origin(headers, local, peer):
    host = headers.get_all("Host", [])
    port = local[1]
    if local[0] != "127.0.0.1" or peer[0] != "127.0.0.1":
        return False
    if host not in ([f"127.0.0.1:{port}"], [f"localhost:{port}"]):
        return False
    if any(k.lower() == "forwarded" or k.lower().startswith(("x-forwarded-", "tailscale-")) for k in headers):
        return False
    return (headers.get_all("Origin", []) == ["http://" + host[0]]
            and headers.get("Sec-Fetch-Site", "same-origin") == "same-origin")


def owner_browser(local, peer):
    if sys.platform.startswith("linux"):
        return local[0] == "127.0.0.1" and peer[0] == "127.0.0.1"
    if sys.platform != "darwin":
        return False
    uid = str(os.getuid())
    # Inspect the client end, not the server end of the established TCP connection.
    endpoint = f"{peer[0]}:{peer[1]}->{local[0]}:{local[1]}"
    try:
        proc = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "+c", "0", "-a", "-u", uid, "-iTCP:"+str(peer[1]),
             "-sTCP:ESTABLISHED", "-Fpcun"],
            capture_output=True, text=True, timeout=8,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    command = owner = ""
    for entry in proc.stdout.splitlines():
        if entry.startswith("p"):
            command = owner = ""
        elif entry.startswith("c"):
            command = entry[1:]
        elif entry.startswith("u"):
            owner = entry[1:]
        elif entry == "n" + endpoint and owner == uid:
            return command.startswith(("Veeco", "Apliot", "Electron", "com.apple.WebKit.Network", "Google Chrome", "Safari",
                                       "Firefox", "firefox", "Microsoft Edge", "Brave Browser",
                                       "Arc Helper", "Codex Helper", "Antigravity Helper"))
    return False
