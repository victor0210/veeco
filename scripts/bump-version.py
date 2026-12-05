#!/usr/bin/env python3
"""Synchronize Veeco version across VERSION, Electron package.json, and macOS Info.plist."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")


def bump_all(raw_version: str) -> str:
    ver = raw_version.strip().lstrip("v")
    if not SEMVER_RE.match(ver):
        raise SystemExit(f"Invalid SemVer version: {raw_version!r} (expected e.g. 0.1.0 or 0.2.0-beta.1)")

    # 1. VERSION
    (ROOT / "VERSION").write_text(ver + "\n", encoding="utf-8")

    # 2. desktop/electron/package.json & package-lock.json
    pkg_path = ROOT / "desktop" / "electron" / "package.json"
    if pkg_path.is_file():
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        pkg["version"] = ver
        pkg_path.write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lock_path = ROOT / "desktop" / "electron" / "package-lock.json"
    if lock_path.is_file():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        lock["version"] = ver
        if isinstance(lock.get("packages"), dict) and isinstance(lock["packages"].get(""), dict):
            lock["packages"][""]["version"] = ver
        lock_path.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 3. macos/ApliotApp/Info.plist
    plist_path = ROOT / "macos" / "ApliotApp" / "Info.plist"
    if plist_path.is_file():
        plist_txt = plist_path.read_text(encoding="utf-8")
        updated = re.sub(
            r"(<key>CFBundleShortVersionString</key>\s*<string>)([^<]+)(</string>)",
            rf"\g<1>{ver}\g<3>",
            plist_txt,
            count=1,
        )
        plist_path.write_text(updated, encoding="utf-8")

    print(f"[bump-version] Synchronized version -> {ver}")
    return ver


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] in ("-h", "--help"):
        print("Usage: python3 scripts/bump-version.py <X.Y.Z>")
        return 1 if len(argv) != 2 else 0
    bump_all(argv[1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
