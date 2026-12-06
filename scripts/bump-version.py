#!/usr/bin/env python3
"""Synchronize Veeco version across VERSION, Electron package.json, and macOS Info.plist.

By default, follows the layered versioning policy (VEECO-REL-001):
  - Core desktop/backend group (VERSION, Electron, macOS Info.plist) stays tightly synchronized.
  - Mobile apps (iOS/Android) and Chrome extension evolve independently with a 2-minor API compatibility window.

Pass --sync-all during major cross-platform milestones to also align marketing/display versions
of iOS (MARKETING_VERSION), Android (versionName), and Chrome extension (manifest.json version),
without ever overwriting monotonic store build numbers (CURRENT_PROJECT_VERSION / versionCode).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$")


def bump_all(raw_version: str, *, sync_all: bool = False, repo_root: Path = ROOT) -> str:
    ver = raw_version.strip().lstrip("v")
    m = SEMVER_RE.match(ver)
    if not m:
        raise SystemExit(f"Invalid SemVer version: {raw_version!r} (expected e.g. 0.1.0 or 0.2.0-beta.1)")
    base_xyz = f"{m.group(1)}.{m.group(2)}.{m.group(3)}"

    # 1. VERSION
    (repo_root / "VERSION").write_text(ver + "\n", encoding="utf-8")

    # 2. desktop/electron/package.json & package-lock.json
    pkg_path = repo_root / "desktop" / "electron" / "package.json"
    if pkg_path.is_file():
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        pkg["version"] = ver
        pkg_path.write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lock_path = repo_root / "desktop" / "electron" / "package-lock.json"
    if lock_path.is_file():
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
        lock["version"] = ver
        if isinstance(lock.get("packages"), dict) and isinstance(lock["packages"].get(""), dict):
            lock["packages"][""]["version"] = ver
        lock_path.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 3. macos/ApliotApp/Info.plist
    plist_path = repo_root / "macos" / "ApliotApp" / "Info.plist"
    if plist_path.is_file():
        plist_txt = plist_path.read_text(encoding="utf-8")
        updated = re.sub(
            r"(<key>CFBundleShortVersionString</key>\s*<string>)([^<]+)(</string>)",
            rf"\g<1>{ver}\g<3>",
            plist_txt,
            count=1,
        )
        plist_path.write_text(updated, encoding="utf-8")

    synced = ["VERSION", "desktop/electron/package.json", "macos/ApliotApp/Info.plist"]

    if sync_all:
        # 4. iOS MARKETING_VERSION (never touch CURRENT_PROJECT_VERSION)
        pbx = repo_root / "ios" / "VeecoMobile" / "VeecoMobile.xcodeproj" / "project.pbxproj"
        if pbx.is_file():
            txt = pbx.read_text(encoding="utf-8")
            updated_pbx = re.sub(r"(MARKETING_VERSION\s*=\s*)[^;]+(;)", rf"\g<1>{base_xyz}\g<2>", txt)
            pbx.write_text(updated_pbx, encoding="utf-8")
            synced.append(f"iOS MARKETING_VERSION={base_xyz}")

        # 5. Android versionName (never touch versionCode)
        gradle = repo_root / "android" / "VeecoMobile" / "app" / "build.gradle.kts"
        if gradle.is_file():
            txt = gradle.read_text(encoding="utf-8")
            updated_gr = re.sub(r'(versionName\s*=\s*")[^"]+(")', rf"\g<1>{ver}\g<2>", txt, count=1)
            gradle.write_text(updated_gr, encoding="utf-8")
            synced.append(f"Android versionName={ver}")

        # 6. Chrome extension manifest.json (Chrome MV3 requires numeric dot-separated version)
        ext_manifest = repo_root / "extensions" / "veeco-tab-bridge" / "manifest.json"
        if ext_manifest.is_file():
            mf = json.loads(ext_manifest.read_text(encoding="utf-8"))
            mf["version"] = base_xyz
            ext_manifest.write_text(json.dumps(mf, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            synced.append(f"Extension manifest={base_xyz}")

    print(f"[bump-version] Synchronized version -> {ver} ({', '.join(synced)})")
    return ver


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Synchronize Veeco version numbers")
    parser.add_argument("version", help="SemVer version (e.g. 0.1.3 or 0.2.0-rc.1)")
    parser.add_argument(
        "--sync-all",
        action="store_true",
        help="Also sync iOS MARKETING_VERSION, Android versionName, and Chrome extension manifest version",
    )
    args = parser.parse_args(argv)
    bump_all(args.version, sync_all=args.sync_all)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
