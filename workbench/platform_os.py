"""Cross-platform OS abstraction for macOS and Linux (Chrome, Tailscale, service manager, screen capture)."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from pathlib import Path


def os_kind(sysname: str | None = None) -> str:
    raw = str(sysname or platform.system() or "").strip().lower()
    if raw == "darwin":
        return "macos"
    if raw == "linux":
        return "linux"
    return raw or "other"


def find_chrome_binary(env_override: str | None = None) -> str:
    override = str(env_override if env_override is not None else os.getenv("APLIOT_CHROME_BIN", "")).strip()
    if override:
        p = Path(override).expanduser()
        return str(p) if (p.is_file() and os.access(p, os.X_OK)) else (shutil.which(override) or "")

    kind = os_kind()
    if kind == "macos":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    else:
        candidates = [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/snap/bin/chromium",
        ]
    for cand in candidates:
        if cand and Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    for bin_name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(bin_name)
        if found:
            return found
    return ""


def find_tailscale_binaries() -> tuple[str, str]:
    """Return (tailscale_cli, tailscaled_daemon) for macOS or Linux."""
    kind = os_kind()
    if kind == "macos":
        cli_cands = [
            "/opt/homebrew/opt/tailscale/bin/tailscale",
            "/usr/local/opt/tailscale/bin/tailscale",
            shutil.which("tailscale") or "",
        ]
        daemon_cands = [
            "/opt/homebrew/opt/tailscale/bin/tailscaled",
            "/usr/local/opt/tailscale/bin/tailscaled",
            shutil.which("tailscaled") or "",
        ]
    else:
        cli_cands = ["/usr/bin/tailscale", "/usr/local/bin/tailscale", shutil.which("tailscale") or ""]
        daemon_cands = ["/usr/sbin/tailscaled", "/usr/bin/tailscaled", shutil.which("tailscaled") or ""]
    cli = next((c for c in cli_cands if c and Path(c).is_file()), "")
    daemon = next((c for c in daemon_cands if c and Path(c).is_file()), "")
    return cli, daemon


def reveal_in_file_manager(path: str | Path) -> bool:
    target = str(Path(path).expanduser().resolve())
    kind = os_kind()
    try:
        if kind == "macos":
            subprocess.Popen(["open", "-R", target])
            return True
        if kind == "linux":
            folder = target if Path(target).is_dir() else str(Path(target).parent)
            subprocess.Popen(["xdg-open", folder])
            return True
    except OSError:
        return False
    return False


def capture_screen_png(out_path: str | Path, *, window_title: str = "") -> bool:
    dst = str(out_path)
    kind = os_kind()
    try:
        if kind == "macos":
            cmd = ["screencapture", "-x", "-t", "png", dst]
            res = subprocess.run(cmd, capture_output=True, timeout=8)
            return res.returncode == 0 and Path(dst).is_file()
        if kind == "linux":
            for tool, args in (
                ("grim", ["grim", dst]),
                ("scrot", ["scrot", dst]),
                ("import", ["import", "-window", window_title or "root", dst]),
            ):
                if shutil.which(tool):
                    res = subprocess.run(args, capture_output=True, timeout=8)
                    if res.returncode == 0 and Path(dst).is_file():
                        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    return False


def render_systemd_unit(
    *,
    service_name: str = "veeco",
    python_bin: str = "/usr/bin/python3",
    workdir: str = "/opt/veeco",
    data_dir: str = "",
) -> str:
    clean_name = "".join(c for c in str(service_name or "veeco") if c.isalnum() or c in "-_") or "veeco"
    env_line = f'Environment="APLIOT_DATA_DIR={data_dir}"\n' if data_dir else ""
    return (
        "[Unit]\n"
        f"Description=Veeco Personal AI Workbench ({clean_name})\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={workdir}\n"
        f"{env_line}"
        f"ExecStart={python_bin} {workdir}/app.py serve\n"
        "Restart=on-failure\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def service_manager_info() -> dict:
    kind = os_kind()
    if kind == "macos":
        return {
            "os": "macos",
            "manager": "launchd",
            "native_shell": "Swift 6 ApliotApp (WKWebView + Notch Pet)",
            "unit_path": str(Path.home() / "Library/LaunchAgents/local.apliot.phone.plist"),
        }
    if kind == "linux":
        return {
            "os": "linux",
            "manager": "systemd --user",
            "native_shell": "Veeco Linux Thin Launcher (linux/veeco-desktop.py)",
            "unit_path": str(Path.home() / ".config/systemd/user/veeco.service"),
        }
    return {"os": kind, "manager": "manual", "native_shell": "web", "unit_path": ""}


def platform_capabilities() -> dict:
    chrome = find_chrome_binary()
    ts_cli, ts_daemon = find_tailscale_binaries()
    info = service_manager_info()
    return {
        **info,
        "chrome_available": bool(chrome),
        "chrome_bin": chrome,
        "tailscale_available": bool(ts_cli),
        "tailscale_daemon": bool(ts_daemon),
        "notch_pet_supported": info["os"] == "macos",
    }
