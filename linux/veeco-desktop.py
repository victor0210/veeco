#!/usr/bin/env python3
"""Lightweight Linux desktop launcher for Veeco (starts local daemon if offline and opens app window)."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workbench import platform_os  # noqa: E402

URL = os.getenv("VEECO_URL", "http://127.0.0.1:8765")


def _is_healthy() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/health", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def ensure_server() -> None:
    if _is_healthy():
        return
    subprocess.Popen(
        [sys.executable, str(ROOT / "app.py"), "serve"],
        cwd=str(ROOT),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(30):
        if _is_healthy():
            return
        time.sleep(0.25)


def launch_window() -> None:
    chrome = platform_os.find_chrome_binary()
    if chrome:
        subprocess.Popen(
            [chrome, f"--app={URL}", "--class=Veeco", "--window-size=1360,860"],
            start_new_session=True,
        )
        return
    webbrowser.open(URL)


def main() -> int:
    ensure_server()
    launch_window()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
