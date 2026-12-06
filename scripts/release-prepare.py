#!/usr/bin/env python3
"""Unified release preparation & changelog extraction helper for local and CI use."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?$")
ALLOWED_RELEASE_BRANCH_RE = re.compile(r"^(master|main|release/[A-Za-z0-9._/-]+|hotfix/[A-Za-z0-9._/-]+)$")


def normalize_tag(raw: str) -> tuple[str, str, bool]:
    """Validate tag or version string and return (tag, version, is_prerelease)."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Tag/version cannot be empty")
    ver = cleaned[1:] if cleaned.startswith("v") else cleaned
    m = SEMVER_RE.match(ver)
    if not m:
        raise ValueError(f"Invalid SemVer tag/version: {raw!r} (expected e.g. v0.1.2 or v0.2.0-rc.1)")
    tag = f"v{ver}"
    is_prerelease = bool(m.group(4))
    return tag, ver, is_prerelease


def classify_tag(raw: str) -> dict[str, object]:
    tag, ver, is_prerelease = normalize_tag(raw)
    return {
        "tag": tag,
        "version": ver,
        "is_prerelease": is_prerelease,
        "channel": "prerelease" if is_prerelease else "stable",
        "manifest_name": "prerelease.json" if is_prerelease else "latest.json",
    }


def extract_changelog_section(changelog_text: str, raw_tag: str) -> str | None:
    """Extract only the single version section from CHANGELOG.md."""
    _, ver, _ = normalize_tag(raw_tag)
    heading_re = re.compile(rf"^##\s+\[v?{re.escape(ver)}\](?:\s*-.*)?\s*$")
    next_heading_re = re.compile(r"^##\s+\[")

    lines = changelog_text.splitlines()
    start_idx = None
    for idx, line in enumerate(lines):
        if heading_re.match(line.strip()):
            start_idx = idx
            break
    if start_idx is None:
        return None

    end_idx = len(lines)
    for idx in range(start_idx + 1, len(lines)):
        if next_heading_re.match(lines[idx].strip()):
            end_idx = idx
            break

    section = lines[start_idx:end_idx]
    # Trim trailing blank lines and standalone horizontal rules
    while section and section[-1].strip() in ("", "---", "***"):
        section.pop()
    return "\n".join(section).strip() + "\n"


def check_release(
    *,
    repo_root: Path = ROOT,
    raw_tag: str | None = None,
    skip_git_checks: bool = False,
) -> list[str]:
    errors: list[str] = []
    ver_path = repo_root / "VERSION"
    if not ver_path.is_file():
        return ["Missing VERSION file"]
    file_ver = ver_path.read_text(encoding="utf-8").strip()
    try:
        file_tag, normalized_file_ver, _ = normalize_tag(file_ver)
    except ValueError as exc:
        return [f"VERSION file error: {exc}"]

    if raw_tag:
        try:
            tag, tag_ver, _ = normalize_tag(raw_tag)
        except ValueError as exc:
            return [str(exc)]
        if tag_ver != normalized_file_ver:
            errors.append(f"Tag {tag} ({tag_ver}) does not match VERSION ({normalized_file_ver})")
    else:
        tag = file_tag
        tag_ver = normalized_file_ver

    # Check Electron package.json parity
    pkg_path = repo_root / "desktop" / "electron" / "package.json"
    if pkg_path.is_file():
        pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
        if pkg.get("version") != normalized_file_ver:
            errors.append(f"VERSION ({normalized_file_ver}) != desktop/electron/package.json ({pkg.get('version')})")

    # Check macOS Info.plist parity
    plist_path = repo_root / "macos" / "ApliotApp" / "Info.plist"
    if plist_path.is_file():
        plist_txt = plist_path.read_text(encoding="utf-8")
        pm = re.search(r"<key>CFBundleShortVersionString</key>\s*<string>([^<]+)</string>", plist_txt)
        if not pm or pm.group(1).strip() != normalized_file_ver:
            errors.append(
                f"VERSION ({normalized_file_ver}) != macos/ApliotApp/Info.plist ({pm.group(1) if pm else 'missing'})"
            )

    # Check CHANGELOG.md has current version section
    cl_path = repo_root / "CHANGELOG.md"
    if not cl_path.is_file():
        errors.append("Missing CHANGELOG.md")
    else:
        sec = extract_changelog_section(cl_path.read_text(encoding="utf-8"), tag)
        if not sec:
            errors.append(f"CHANGELOG.md is missing a section heading '## [{tag}]'")

    if not skip_git_checks and (repo_root / ".git").exists():
        st = subprocess.run(
            ["git", "-C", str(repo_root), "status", "--porcelain"],
            text=True,
            capture_output=True,
            check=False,
        )
        if st.returncode == 0 and st.stdout.strip():
            errors.append("Working tree is dirty; commit or stash changes before tagging a release")
        br = subprocess.run(
            ["git", "-C", str(repo_root), "symbolic-ref", "--short", "HEAD"],
            text=True,
            capture_output=True,
            check=False,
        )
        branch = br.stdout.strip() if br.returncode == 0 else ""
        if branch and not ALLOWED_RELEASE_BRANCH_RE.match(branch):
            errors.append(
                f"Current branch '{branch}' is not a release branch (expected master, release/*, or hotfix/*)"
            )

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Veeco release preparation & changelog utility")
    sub = parser.add_subparsers(dest="command", required=True)

    p_cls = sub.add_parser("classify-tag", help="Classify a SemVer release tag as stable or prerelease")
    p_cls.add_argument("--tag", required=True)

    p_ext = sub.add_parser("extract-notes", help="Extract single-version section from CHANGELOG.md")
    p_ext.add_argument("--tag", required=True)
    p_ext.add_argument("--changelog", default=str(ROOT / "CHANGELOG.md"))
    p_ext.add_argument("--output", default="")
    p_ext.add_argument("--strict", action="store_true")

    p_chk = sub.add_parser("check", help="Validate release readiness (VERSION, manifests, CHANGELOG, git state)")
    p_chk.add_argument("--tag", default="")
    p_chk.add_argument("--repo", default=str(ROOT))
    p_chk.add_argument("--skip-git-checks", action="store_true")

    args = parser.parse_args(argv)

    if args.command == "classify-tag":
        try:
            meta = classify_tag(args.tag)
        except ValueError as exc:
            print(f"[release-prepare] ERROR: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(meta, ensure_ascii=False))
        return 0

    if args.command == "extract-notes":
        cl_path = Path(args.changelog)
        if not cl_path.is_file():
            if args.strict:
                print(f"[release-prepare] ERROR: Changelog file not found: {cl_path}", file=sys.stderr)
                return 1
            text = f"## [{args.tag}]\n\nRelease {args.tag}.\n"
        else:
            try:
                sec = extract_changelog_section(cl_path.read_text(encoding="utf-8"), args.tag)
            except ValueError as exc:
                print(f"[release-prepare] ERROR: {exc}", file=sys.stderr)
                return 1
            if not sec:
                if args.strict:
                    print(
                        f"[release-prepare] ERROR: Section '## [{args.tag}]' not found in {cl_path}",
                        file=sys.stderr,
                    )
                    return 1
                text = f"## [{args.tag}]\n\n(No matching changelog section found in {cl_path.name}.)\n"
            else:
                text = sec
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0

    if args.command == "check":
        repo_root = Path(args.repo).resolve()
        errs = check_release(
            repo_root=repo_root,
            raw_tag=args.tag or None,
            skip_git_checks=args.skip_git_checks,
        )
        if errs:
            for e in errs:
                print(f"[release-prepare] ERROR: {e}", file=sys.stderr)
            return 1
        ver = (repo_root / "VERSION").read_text(encoding="utf-8").strip()
        meta = classify_tag(args.tag or ver)
        print(
            f"[release-prepare] OK: {meta['tag']} ({meta['channel']}, manifest={meta['manifest_name']})"
        )
        print(f"  Next step: git tag -a {meta['tag']} -m \"Release {meta['tag']}\" && git push origin {meta['tag']}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
