"""Per-turn Git code change capture, safe unified diff parsing, and read-only Review storage."""
from __future__ import annotations

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any

from .store import now, one, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_turn_changes(
  id TEXT PRIMARY KEY,
  task TEXT NOT NULL REFERENCES tasks ON DELETE CASCADE,
  line TEXT NOT NULL REFERENCES lines,
  round INTEGER NOT NULL DEFAULT 1,
  repo_root TEXT NOT NULL DEFAULT '',
  branch TEXT NOT NULL DEFAULT '',
  base_head TEXT NOT NULL DEFAULT '',
  after_head TEXT NOT NULL DEFAULT '',
  files_count INTEGER NOT NULL DEFAULT 0,
  added INTEGER NOT NULL DEFAULT 0,
  removed INTEGER NOT NULL DEFAULT 0,
  summary_json TEXT NOT NULL DEFAULT '[]',
  diff_json TEXT NOT NULL DEFAULT '{}',
  truncated INTEGER NOT NULL DEFAULT 0,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  UNIQUE(task, round)
);
CREATE INDEX IF NOT EXISTS idx_task_turn_changes_task ON task_turn_changes(task, round DESC);
"""

MAX_FILES_PER_TURN = 80
MAX_SNAPSHOT_FINGERPRINTS = 400
MAX_UNTRACKED_SCAN_FILES = 80
MAX_UNTRACKED_SNAPSHOT_FILES = 200
MAX_UNTRACKED_SCAN_DEPTH = 6
MAX_UNTRACKED_DIR_VISITS = 400
MAX_FILE_PATCH_CHARS = 70_000
MAX_TOTAL_PATCH_CHARS = 380_000
MAX_UNTRACKED_BYTES = 256 * 1024
MAX_FINGERPRINT_BYTES = 512 * 1024
GIT_TIMEOUT_SEC = 6.0

_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
_SENSITIVE_NAMES = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "credentials.json",
    "auth.json",
    "mcp_secrets.json",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
})
_SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".jks", ".keystore")
_IGNORED_PREFIXES = (
    ".runtime/",
    ".git/",
    "node_modules/",
    "__pycache__/",
    ".venv/",
    "venv/",
    ".pnpm-store/",
    ".pnpm/",
    ".npm/",
    ".yarn/",
    "worktrees/",
    ".worktrees/",
    ".code-review-graph/",
    ".next/",
    ".nuxt/",
    ".turbo/",
    ".cache/",
    ".pytest_cache/",
    ".mypy_cache/",
    ".ruff_cache/",
    "dist/",
    "build/",
)


def _norm_rel_path(raw: str) -> str:
    s = str(raw or "").replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s.lstrip("/")


def _is_ignored_path(rel_path: str) -> bool:
    norm = _norm_rel_path(rel_path)
    if not norm:
        return True
    low = norm.lower()
    for pref in _IGNORED_PREFIXES:
        if low.startswith(pref) or f"/{pref}" in low:
            return True
    return False


def _is_sensitive_or_ignored(rel_path: str) -> bool:
    if _is_ignored_path(rel_path):
        return True
    norm = _norm_rel_path(rel_path)
    if norm.endswith("/"):
        return False
    name = norm.rsplit("/", 1)[-1]
    name_low = name.lower()
    if name_low == ".env.example":
        return False
    if name_low in _SENSITIVE_NAMES or (name_low.startswith(".env.") and name_low != ".env.example"):
        return True
    if any(name_low.endswith(suf) for suf in _SENSITIVE_SUFFIXES):
        return True
    return False


def _run_git(cwd: Path, args: list[str], *, timeout: float = GIT_TIMEOUT_SEC) -> tuple[int, bytes]:
    cmd = ["git"]
    if not args or args[0] != "--no-optional-locks":
        cmd.append("--no-optional-locks")
    cmd.extend(args)
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            timeout=timeout,
            check=False,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"},
        )
        return proc.returncode, proc.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, b""


def _file_fingerprint(full_path: Path) -> str:
    try:
        st = full_path.lstat()
    except OSError:
        return "missing"
    if full_path.is_symlink():
        try:
            return f"link:{os.readlink(full_path)}"
        except OSError:
            return "link:err"
    if not full_path.is_file():
        return f"dir:{st.st_mtime_ns}"
    h = hashlib.sha256()
    try:
        with full_path.open("rb") as fp:
            chunk = fp.read(MAX_FINGERPRINT_BYTES)
            h.update(chunk)
    except OSError:
        return f"err:{st.st_size}:{st.st_mtime_ns}"
    return f"f:{st.st_size}:{h.hexdigest()[:20]}"


def _parse_porcelain_z(raw: bytes) -> dict[str, str]:
    """Return {rel_path: xy_status} from `git status --porcelain=v1 -z`."""
    if not raw:
        return {}
    entries = raw.split(b"\x00")
    out: dict[str, str] = {}
    i = 0
    while i < len(entries):
        item = entries[i]
        i += 1
        if len(item) < 4:
            continue
        xy = item[:2].decode("utf-8", errors="replace")
        path = item[3:].decode("utf-8", errors="replace")
        # For renames/copies in porcelain -z, next NUL-delimited token is orig_path.
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            if i < len(entries):
                i += 1
        norm = _norm_rel_path(path)
        if norm and not _is_sensitive_or_ignored(norm):
            out[norm] = xy
    return out


def _expand_untracked_dir(
    repo_root: Path,
    dir_rel: str,
    *,
    max_files: int,
    max_depth: int = MAX_UNTRACKED_SCAN_DEPTH,
    max_visits: int = MAX_UNTRACKED_DIR_VISITS,
) -> tuple[list[str], bool]:
    """Bounded BFS expansion of an untracked directory reported by `--untracked-files=normal`."""
    base_rel = _norm_rel_path(dir_rel).rstrip("/")
    if not base_rel or _is_ignored_path(base_rel + "/"):
        return [], False
    start = repo_root / base_rel
    try:
        if start.is_symlink() or not start.is_dir():
            return [], False
        if (start / ".git").exists():
            return [], False
    except OSError:
        return [], False

    files: list[str] = []
    truncated = False
    visits = 0
    queue: deque[tuple[Path, str, int]] = deque([(start, base_rel, 0)])
    while queue:
        cur_dir, cur_rel, depth = queue.popleft()
        try:
            with os.scandir(cur_dir) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            visits += 1
            if visits > max_visits:
                return files, True
            try:
                if entry.is_symlink():
                    continue
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = (not is_dir) and entry.is_file(follow_symlinks=False)
            except OSError:
                continue
            rel = f"{cur_rel}/{entry.name}"
            if is_dir:
                if _is_ignored_path(rel + "/"):
                    continue
                try:
                    if (Path(entry.path) / ".git").exists():
                        continue
                except OSError:
                    continue
                if depth + 1 > max_depth:
                    truncated = True
                    continue
                queue.append((Path(entry.path), rel, depth + 1))
            elif is_file:
                if _is_sensitive_or_ignored(rel):
                    continue
                if len(files) >= max_files:
                    return files, True
                files.append(rel)
    return files, truncated


def _scan_git_status_bounded(
    repo_root: Path,
    *,
    include_untracked: bool = True,
    max_untracked_files: int = MAX_UNTRACKED_SCAN_FILES,
    timeout: float = 4.0,
) -> tuple[dict[str, str], bool]:
    """Scan working tree via `--untracked-files=normal` with bounded untracked dir expansion."""
    mode_arg = "--untracked-files=normal" if include_untracked else "--untracked-files=no"
    rc_st, out_st = _run_git(repo_root, ["status", "--porcelain=v1", "-z", mode_arg], timeout=timeout)
    if rc_st != 0:
        return {}, False
    raw_map = _parse_porcelain_z(out_st)
    result: dict[str, str] = {}
    loose_untracked: list[str] = []
    untracked_dirs: list[str] = []
    for rel, xy in raw_map.items():
        if xy == "??":
            if rel.endswith("/"):
                untracked_dirs.append(rel)
            else:
                loose_untracked.append(rel)
        else:
            result[rel] = xy

    if not include_untracked or max_untracked_files <= 0:
        return result, False

    truncated = False
    untracked_collected: list[str] = []
    loose_sorted = sorted(loose_untracked)
    if len(loose_sorted) > max_untracked_files:
        untracked_collected.extend(loose_sorted[:max_untracked_files])
        truncated = True
    else:
        untracked_collected.extend(loose_sorted)

    if untracked_dirs:
        small_dir_files: list[str] = []
        oversized_dir_files: list[str] = []
        if len(untracked_collected) >= max_untracked_files:
            for d_rel in sorted(untracked_dirs):
                probe_files, probe_trunc = _expand_untracked_dir(repo_root, d_rel, max_files=1)
                if probe_files or probe_trunc:
                    truncated = True
                    break
        else:
            for d_rel in sorted(untracked_dirs):
                d_files, d_trunc = _expand_untracked_dir(repo_root, d_rel, max_files=max_untracked_files)
                if d_trunc:
                    truncated = True
                    oversized_dir_files.extend(d_files)
                else:
                    small_dir_files.extend(d_files)
            for rel in small_dir_files:
                if len(untracked_collected) >= max_untracked_files:
                    truncated = True
                    break
                untracked_collected.append(rel)
            for rel in oversized_dir_files:
                if len(untracked_collected) >= max_untracked_files:
                    truncated = True
                    break
                untracked_collected.append(rel)

    for rel in untracked_collected:
        result[rel] = "??"
    return result, truncated


def resolve_git_toplevel(directory: str | Path) -> Path | None:
    raw = str(directory or "").strip()
    if not raw:
        return None
    p = Path(raw).expanduser()
    if not p.exists() or not p.is_dir():
        return None
    rc, out = _run_git(p, ["rev-parse", "--show-toplevel"])
    if rc != 0:
        return None
    top = out.decode("utf-8", errors="replace").strip()
    if not top:
        return None
    try:
        resolved = Path(top).resolve()
        return resolved if resolved.is_dir() else None
    except OSError:
        return None


def capture_before_snapshot(directory: str | Path) -> dict[str, Any] | None:
    """Capture a lightweight Git baseline right before a turn executes (outside SQLite tx)."""
    repo_root = resolve_git_toplevel(directory)
    if not repo_root:
        return None
    rc_head, out_head = _run_git(repo_root, ["rev-parse", "HEAD"])
    head = out_head.decode("utf-8", errors="replace").strip() if rc_head == 0 else ""
    unborn = not bool(head)
    rc_br, out_br = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = out_br.decode("utf-8", errors="replace").strip() if rc_br == 0 else ""
    if branch == "HEAD" and head:
        branch = head[:7]
    if not branch and unborn:
        rc_sym, out_sym = _run_git(repo_root, ["symbolic-ref", "--short", "HEAD"])
        if rc_sym == 0:
            branch = out_sym.decode("utf-8", errors="replace").strip()
    status_map, untracked_truncated = _scan_git_status_bounded(
        repo_root,
        include_untracked=not unborn,
        max_untracked_files=MAX_UNTRACKED_SNAPSHOT_FILES,
    )
    tracked_keys = [rel for rel, xy in status_map.items() if xy != "??"]
    untracked_keys = [rel for rel, xy in status_map.items() if xy == "??"]
    fingerprints: dict[str, str] = {}
    for rel in (tracked_keys + untracked_keys)[:MAX_SNAPSHOT_FINGERPRINTS]:
        fingerprints[rel] = _file_fingerprint(repo_root / rel)
    return {
        "repo_root": str(repo_root),
        "branch": branch,
        "head": head,
        "unborn": unborn,
        "untracked_truncated": untracked_truncated,
        "status_map": status_map,
        "fingerprints": fingerprints,
        "captured_at": now(),
    }


def _split_git_diff_by_file(raw_diff: str) -> dict[str, str]:
    """Split a multi-file `git diff` output into {rel_path: single_file_patch}."""
    if not raw_diff:
        return {}
    out: dict[str, str] = {}
    cur_path = ""
    cur_lines: list[str] = []

    def _flush() -> None:
        if cur_path and cur_lines:
            out[cur_path] = "\n".join(cur_lines)

    for line in raw_diff.splitlines():
        if line.startswith("diff --git "):
            _flush()
            cur_lines = [line]
            # Parse `diff --git a/<old> b/<new>` (may be quoted)
            cur_path = ""
            parts = line.split(" b/", 1)
            if len(parts) == 2:
                cand = parts[1].strip()
                if cand.startswith('"') and cand.endswith('"'):
                    cand = cand[1:-1]
                cur_path = _norm_rel_path(cand)
        else:
            if cur_lines:
                if line.startswith("+++ b/"):
                    cand = line[6:].strip()
                    if cand.startswith('"') and cand.endswith('"'):
                        cand = cand[1:-1]
                    if cand and cand != "/dev/null":
                        cur_path = _norm_rel_path(cand)
                elif line.startswith("--- a/") and not cur_path:
                    cand = line[6:].strip()
                    if cand.startswith('"') and cand.endswith('"'):
                        cand = cand[1:-1]
                    if cand and cand != "/dev/null":
                        cur_path = _norm_rel_path(cand)
                cur_lines.append(line)
    _flush()
    return out


def _parse_numstat_z(raw: bytes) -> dict[str, dict[str, Any]]:
    """Parse `git diff --numstat -z` output into {path: {added, removed, binary, old_path}}."""
    if not raw:
        return {}
    tokens = raw.split(b"\x00")
    out: dict[str, dict[str, Any]] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if not tok:
            continue
        text = tok.decode("utf-8", errors="replace")
        parts = text.split("\t")
        if len(parts) < 3:
            continue
        a_str, r_str, path_part = parts[0], parts[1], parts[2]
        old_path = ""
        if path_part == "":
            # Rename entry in -z mode: next two tokens are old_path and new_path
            if i + 1 < len(tokens):
                old_path = _norm_rel_path(tokens[i].decode("utf-8", errors="replace"))
                path_part = _norm_rel_path(tokens[i + 1].decode("utf-8", errors="replace"))
                i += 2
            else:
                continue
        norm = _norm_rel_path(path_part)
        if not norm or _is_sensitive_or_ignored(norm):
            continue
        is_bin = (a_str == "-" or r_str == "-")
        added = 0 if is_bin else int(a_str or 0)
        removed = 0 if is_bin else int(r_str or 0)
        out[norm] = {"added": added, "removed": removed, "binary": is_bin, "old_path": old_path}
    return out


def _parse_name_status_z(raw: bytes) -> dict[str, str]:
    """Parse `git diff --name-status -z` output into {path: status_char}."""
    if not raw:
        return {}
    tokens = raw.split(b"\x00")
    out: dict[str, str] = {}
    i = 0
    while i < len(tokens):
        code_b = tokens[i]
        i += 1
        if not code_b:
            continue
        code = code_b.decode("utf-8", errors="replace").strip()
        if not code:
            continue
        st = code[0].upper()
        if st in ("R", "C"):
            if i + 1 < len(tokens):
                new_p = _norm_rel_path(tokens[i + 1].decode("utf-8", errors="replace"))
                i += 2
                if new_p and not _is_sensitive_or_ignored(new_p):
                    out[new_p] = st
        else:
            if i < len(tokens):
                p = _norm_rel_path(tokens[i].decode("utf-8", errors="replace"))
                i += 1
                if p and not _is_sensitive_or_ignored(p):
                    out[p] = st
    return out


def _build_untracked_patch(repo_root: Path, rel_path: str) -> tuple[int, bool, str]:
    """Build a synthetic unified diff for a newly created untracked file."""
    full = repo_root / rel_path
    try:
        if not full.is_file() or full.is_symlink():
            return 0, True, ""
        size = full.stat().st_size
        if size > MAX_UNTRACKED_BYTES:
            return 0, True, ""
        raw = full.read_bytes()
    except OSError:
        return 0, True, ""
    if b"\x00" in raw[:4096]:
        return 0, True, ""
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    if not lines:
        return 0, False, f"diff --git a/{rel_path} b/{rel_path}\nnew file mode 100644\n--- /dev/null\n+++ b/{rel_path}"
    header = [
        f"diff --git a/{rel_path} b/{rel_path}",
        "new file mode 100644",
        "--- /dev/null",
        f"+++ b/{rel_path}",
        f"@@ -0,0 +1,{len(lines)} @@",
    ]
    body = [f"+{ln}" for ln in lines]
    patch = "\n".join(header + body)
    return len(lines), False, patch


def _file_meta(rel_path: str, status: str, added: int, removed: int, *, binary: bool = False, old_path: str = "") -> dict[str, Any]:
    norm = _norm_rel_path(rel_path)
    if "/" in norm:
        parent, name = norm.rsplit("/", 1)
    else:
        parent, name = "", norm
    return {
        "path": norm,
        "name": name,
        "dir": parent,
        "status": status or "M",
        "added": max(0, int(added)),
        "removed": max(0, int(removed)),
        "binary": bool(binary),
        "old_path": str(old_path or ""),
    }


def compute_turn_changes(before_snap: dict[str, Any] | None) -> dict[str, Any] | None:
    """Compute per-turn code changes (committed + newly dirty/untracked) against before_snap."""
    if not before_snap or not before_snap.get("repo_root"):
        return None
    repo_root = Path(before_snap["repo_root"])
    if not repo_root.is_dir():
        return None

    before_head = str(before_snap.get("head") or "")
    before_status = before_snap.get("status_map") or {}
    before_fps = before_snap.get("fingerprints") or {}

    rc_head, out_head = _run_git(repo_root, ["rev-parse", "HEAD"])
    after_head = out_head.decode("utf-8", errors="replace").strip() if rc_head == 0 else ""
    rc_br, out_br = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    branch = out_br.decode("utf-8", errors="replace").strip() if rc_br == 0 else str(before_snap.get("branch") or "")
    if branch == "HEAD" and after_head:
        branch = after_head[:7]

    files_map: dict[str, dict[str, Any]] = {}
    patches_map: dict[str, str] = {}

    # 1) Committed changes produced during this turn (when HEAD moved forward)
    head_moved = False
    if before_head and after_head and before_head != after_head:
        rc_anc, _ = _run_git(repo_root, ["merge-base", "--is-ancestor", before_head, after_head])
        if rc_anc == 0:
            head_moved = True
            rc_ns, out_ns = _run_git(repo_root, ["diff", "--numstat", "-z", "-M", before_head, after_head])
            rc_st, out_st = _run_git(repo_root, ["diff", "--name-status", "-z", "-M", before_head, after_head])
            rc_p, out_p = _run_git(repo_root, ["diff", "-U3", "-M", "--no-color", before_head, after_head])
            ns_map = _parse_numstat_z(out_ns) if rc_ns == 0 else {}
            st_map = _parse_name_status_z(out_st) if rc_st == 0 else {}
            patch_by_file = _split_git_diff_by_file(out_p.decode("utf-8", errors="replace")) if rc_p == 0 else {}
            for rel, info in ns_map.items():
                files_map[rel] = _file_meta(
                    rel,
                    st_map.get(rel, "M"),
                    info["added"],
                    info["removed"],
                    binary=info["binary"],
                    old_path=info.get("old_path", ""),
                )
                if rel in patch_by_file:
                    patches_map[rel] = patch_by_file[rel]

    # 2) Uncommitted working-tree + untracked changes created or modified during this turn
    after_unborn = not bool(after_head)
    after_status, after_untracked_trunc = _scan_git_status_bounded(
        repo_root,
        include_untracked=not after_unborn,
        max_untracked_files=MAX_UNTRACKED_SNAPSHOT_FILES,
    )
    changed_wt_tracked: list[str] = []
    changed_wt_untracked: list[str] = []
    for rel, xy in after_status.items():
        if _is_sensitive_or_ignored(rel):
            continue
        existed_before = rel in before_status
        if existed_before:
            if rel not in before_fps:
                # Pre-existing dirty/untracked file beyond fingerprint cap; never falsely blame this turn
                if rel not in files_map:
                    continue
            else:
                cur_fp = _file_fingerprint(repo_root / rel)
                if before_fps[rel] == cur_fp and rel not in files_map:
                    continue
        if xy == "??":
            changed_wt_untracked.append(rel)
        else:
            changed_wt_tracked.append(rel)

    if changed_wt_tracked:
        # Diff tracked working-tree changes against base ref (before_head if moved, else HEAD)
        diff_base = before_head if (head_moved and before_head) else (after_head or "")
        limited_paths = changed_wt_tracked[:MAX_FILES_PER_TURN]
        if diff_base:
            rc_ns, out_ns = _run_git(repo_root, ["diff", "--numstat", "-z", diff_base, "--", *limited_paths])
            rc_st, out_st = _run_git(repo_root, ["diff", "--name-status", "-z", diff_base, "--", *limited_paths])
            rc_p, out_p = _run_git(repo_root, ["diff", "-U3", "--no-color", diff_base, "--", *limited_paths])
        else:
            rc_ns, out_ns = _run_git(repo_root, ["diff", "--cached", "--numstat", "-z", "--", *limited_paths])
            rc_st, out_st = _run_git(repo_root, ["diff", "--cached", "--name-status", "-z", "--", *limited_paths])
            rc_p, out_p = _run_git(repo_root, ["diff", "--cached", "-U3", "--no-color", "--", *limited_paths])
        ns_map = _parse_numstat_z(out_ns) if rc_ns == 0 else {}
        st_map = _parse_name_status_z(out_st) if rc_st == 0 else {}
        patch_by_file = _split_git_diff_by_file(out_p.decode("utf-8", errors="replace")) if rc_p == 0 else {}
        for rel, info in ns_map.items():
            files_map[rel] = _file_meta(
                rel,
                st_map.get(rel, "M"),
                info["added"],
                info["removed"],
                binary=info["binary"],
                old_path=info.get("old_path", ""),
            )
            if rel in patch_by_file:
                patches_map[rel] = patch_by_file[rel]

    for rel in changed_wt_untracked[:MAX_FILES_PER_TURN]:
        added, is_bin, patch = _build_untracked_patch(repo_root, rel)
        files_map[rel] = _file_meta(rel, "A", added, 0, binary=is_bin)
        if patch:
            patches_map[rel] = patch

    if not files_map:
        return None

    sorted_files = sorted(files_map.values(), key=lambda x: x["path"])
    truncated = len(sorted_files) > MAX_FILES_PER_TURN or bool(after_untracked_trunc and changed_wt_untracked)
    if len(sorted_files) > MAX_FILES_PER_TURN:
        sorted_files = sorted_files[:MAX_FILES_PER_TURN]

    kept_patches: dict[str, str] = {}
    total_chars = 0
    for f in sorted_files:
        p = patches_map.get(f["path"], "")
        if not p:
            continue
        if len(p) > MAX_FILE_PATCH_CHARS:
            p = p[:MAX_FILE_PATCH_CHARS] + "\n... [diff truncated]"
            truncated = True
        if total_chars + len(p) > MAX_TOTAL_PATCH_CHARS:
            truncated = True
            break
        kept_patches[f["path"]] = p
        total_chars += len(p)

    return {
        "repo_root": str(repo_root),
        "branch": branch,
        "base_head": before_head,
        "after_head": after_head,
        "files_count": len(sorted_files),
        "added": sum(int(f["added"]) for f in sorted_files),
        "removed": sum(int(f["removed"]) for f in sorted_files),
        "files": sorted_files,
        "patches": kept_patches,
        "truncated": truncated,
    }


def save_turn_changes(db, task_id: str, line_id: str, round_no: int, change_data: dict[str, Any] | None) -> dict[str, Any] | None:
    """Persist or merge per-round code changes into task_turn_changes."""
    if not change_data or not change_data.get("files"):
        return None
    rno = max(1, int(round_no or 1))
    ts = now()
    existing_row = db.execute(
        "SELECT * FROM task_turn_changes WHERE task=? AND round=?",
        (task_id, rno),
    ).fetchone()
    existing = dict(existing_row) if existing_row else None
    merged_files: dict[str, dict[str, Any]] = {}
    merged_patches: dict[str, str] = {}
    base_head = str(change_data.get("base_head") or "")
    truncated = bool(change_data.get("truncated"))
    if existing:
        try:
            old_files = json.loads(existing["summary_json"] or "[]")
            if isinstance(old_files, list):
                for f in old_files:
                    if isinstance(f, dict) and f.get("path"):
                        merged_files[str(f["path"])] = f
        except (ValueError, TypeError):
            pass
        try:
            old_patches = json.loads(existing["diff_json"] or "{}")
            if isinstance(old_patches, dict):
                for k, v in old_patches.items():
                    if isinstance(v, str):
                        merged_patches[str(k)] = v
        except (ValueError, TypeError):
            pass
        if existing.get("base_head"):
            base_head = str(existing["base_head"])
        truncated = truncated or bool(existing.get("truncated"))

    for f in change_data.get("files") or []:
        if isinstance(f, dict) and f.get("path"):
            merged_files[str(f["path"])] = f
    for k, v in (change_data.get("patches") or {}).items():
        if isinstance(v, str):
            merged_patches[str(k)] = v

    final_files = sorted(merged_files.values(), key=lambda x: str(x.get("path") or ""))[:MAX_FILES_PER_TURN]
    final_patches: dict[str, str] = {}
    total_chars = 0
    for f in final_files:
        pth = str(f["path"])
        p = merged_patches.get(pth, "")
        if not p:
            continue
        if len(p) > MAX_FILE_PATCH_CHARS:
            p = p[:MAX_FILE_PATCH_CHARS] + "\n... [diff truncated]"
            truncated = True
        if total_chars + len(p) > MAX_TOTAL_PATCH_CHARS:
            truncated = True
            break
        final_patches[pth] = p
        total_chars += len(p)

    files_count = len(final_files)
    added = sum(int(f.get("added") or 0) for f in final_files)
    removed = sum(int(f.get("removed") or 0) for f in final_files)
    row_id = existing["id"] if existing else uid()
    created_ts = int(existing["created"]) if existing else ts

    db.execute(
        """INSERT OR REPLACE INTO task_turn_changes(
             id, task, line, round, repo_root, branch, base_head, after_head,
             files_count, added, removed, summary_json, diff_json, truncated, created, updated
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            row_id,
            task_id,
            line_id,
            rno,
            str(change_data.get("repo_root") or ""),
            str(change_data.get("branch") or ""),
            base_head,
            str(change_data.get("after_head") or ""),
            files_count,
            added,
            removed,
            json.dumps(final_files, ensure_ascii=False),
            json.dumps(final_patches, ensure_ascii=False),
            1 if truncated else 0,
            created_ts,
            ts,
        ),
    )
    return {
        "id": row_id,
        "task": task_id,
        "line": line_id,
        "round": rno,
        "branch": str(change_data.get("branch") or ""),
        "files_count": files_count,
        "added": added,
        "removed": removed,
        "files": final_files,
        "truncated": truncated,
        "updated": ts,
    }


def list_task_turn_changes(db, task_id: str) -> list[dict[str, Any]]:
    """Return lightweight per-round change summaries (no diff patch payload) for task detail."""
    recs = rows(
        db,
        """SELECT id, task, line, round, repo_root, branch, base_head, after_head,
                  files_count, added, removed, summary_json, truncated, created, updated
           FROM task_turn_changes WHERE task=? ORDER BY round ASC""",
        (task_id,),
    )
    out: list[dict[str, Any]] = []
    for r in recs:
        try:
            raw_files = json.loads(r["summary_json"] or "[]")
            if not isinstance(raw_files, list):
                raw_files = []
        except (ValueError, TypeError):
            raw_files = []
        files = [
            f for f in raw_files
            if isinstance(f, dict) and not _is_sensitive_or_ignored(str(f.get("path") or ""))
        ]
        if raw_files and not files:
            continue
        if len(files) != len(raw_files):
            f_cnt = len(files)
            f_add = sum(int(f.get("added") or 0) for f in files)
            f_rem = sum(int(f.get("removed") or 0) for f in files)
        else:
            f_cnt = int(r["files_count"] or len(files))
            f_add = int(r["added"] or 0)
            f_rem = int(r["removed"] or 0)
        out.append({
            "id": r["id"],
            "round": int(r["round"] or 1),
            "branch": str(r["branch"] or ""),
            "base_head": str(r["base_head"] or "")[:12],
            "after_head": str(r["after_head"] or "")[:12],
            "files_count": f_cnt,
            "added": f_add,
            "removed": f_rem,
            "files": files,
            "truncated": bool(r["truncated"]),
            "updated": int(r["updated"] or 0),
        })
    return out


def parse_unified_diff_hunks(patch_text: str) -> tuple[list[dict[str, Any]], bool]:
    """Parse a single-file unified diff string into structured hunks for safe read-only rendering."""
    if not patch_text:
        return [], False
    hunks: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    old_no = 0
    new_no = 0
    truncated = False
    for line in patch_text.splitlines():
        if line == "... [diff truncated]":
            truncated = True
            continue
        m = _HUNK_RE.match(line)
        if m:
            old_start = int(m.group(1))
            old_count = int(m.group(2)) if m.group(2) is not None else 1
            new_start = int(m.group(3))
            new_count = int(m.group(4)) if m.group(4) is not None else 1
            ctx_heading = (m.group(5) or "").strip()
            gap_lines = 0
            if cur is not None:
                prev_end = int(cur.get("_new_end", 0))
                if new_start > prev_end:
                    gap_lines = new_start - prev_end
            elif new_start > 1:
                gap_lines = new_start - 1
            cur = {
                "header": line,
                "heading": ctx_heading,
                "old_start": old_start,
                "old_count": old_count,
                "new_start": new_start,
                "new_count": new_count,
                "gap_lines": gap_lines,
                "lines": [],
                "_new_end": new_start + max(0, new_count),
            }
            hunks.append(cur)
            old_no = old_start
            new_no = new_start
            continue
        if cur is None:
            continue
        if line.startswith("+"):
            cur["lines"].append({"type": "add", "old_no": None, "new_no": new_no, "text": line[1:]})
            new_no += 1
        elif line.startswith("-"):
            cur["lines"].append({"type": "del", "old_no": old_no, "new_no": None, "text": line[1:]})
            old_no += 1
        elif line.startswith("\\"):
            # "\ No newline at end of file"
            continue
        else:
            txt = line[1:] if line.startswith(" ") else line
            cur["lines"].append({"type": "ctx", "old_no": old_no, "new_no": new_no, "text": txt})
            old_no += 1
            new_no += 1
    for h in hunks:
        h.pop("_new_end", None)
    return hunks, truncated


def get_task_change_review(
    db,
    task_id: str,
    *,
    round_param: str = "",
    local_desktop: bool = False,
) -> dict[str, Any]:
    """Return structured diff review payload for a task's selected round (or latest / all)."""
    recs = rows(
        db,
        """SELECT * FROM task_turn_changes WHERE task=? ORDER BY round ASC""",
        (task_id,),
    )
    summaries = []
    by_round: dict[int, dict[str, Any]] = {}
    for r in recs:
        rno = int(r["round"] or 1)
        try:
            raw_files = json.loads(r["summary_json"] or "[]")
            if not isinstance(raw_files, list):
                raw_files = []
        except (ValueError, TypeError):
            raw_files = []
        f_list = [
            f for f in raw_files
            if isinstance(f, dict) and not _is_sensitive_or_ignored(str(f.get("path") or ""))
        ]
        if raw_files and not f_list:
            continue
        if len(f_list) != len(raw_files):
            f_cnt = len(f_list)
            f_add = sum(int(f.get("added") or 0) for f in f_list)
            f_rem = sum(int(f.get("removed") or 0) for f in f_list)
        else:
            f_cnt = int(r["files_count"] or len(f_list))
            f_add = int(r["added"] or 0)
            f_rem = int(r["removed"] or 0)
        try:
            d_map = json.loads(r["diff_json"] or "{}")
            if not isinstance(d_map, dict):
                d_map = {}
        except (ValueError, TypeError):
            d_map = {}
        entry = {
            "id": r["id"],
            "round": rno,
            "line": str(r["line"] or ""),
            "repo_root": str(r["repo_root"] or ""),
            "branch": str(r["branch"] or ""),
            "base_head": str(r["base_head"] or "")[:12],
            "after_head": str(r["after_head"] or "")[:12],
            "files_count": f_cnt,
            "added": f_add,
            "removed": f_rem,
            "truncated": bool(r["truncated"]),
            "updated": int(r["updated"] or 0),
        }
        summaries.append(entry)
        by_round[rno] = {**entry, "_files": f_list, "_diffs": d_map}

    if not summaries:
        return {
            "ok": True,
            "task_id": task_id,
            "selected_round": None,
            "rounds": [],
            "files_count": 0,
            "added": 0,
            "removed": 0,
            "branch": "",
            "files": [],
        }

    rp = str(round_param or "").strip().lower()
    if rp == "all":
        selected_round: int | str = "all"
        # Combine across rounds (latest round wins per file path)
        merged_f: dict[str, dict[str, Any]] = {}
        merged_d: dict[str, str] = {}
        latest_entry = summaries[-1]
        for s in summaries:
            rec = by_round[s["round"]]
            for f in rec["_files"]:
                if isinstance(f, dict) and f.get("path"):
                    merged_f[str(f["path"])] = f
            for k, v in rec["_diffs"].items():
                if isinstance(v, str):
                    merged_d[str(k)] = v
        target_files = sorted(merged_f.values(), key=lambda x: str(x.get("path") or ""))
        target_diffs = merged_d
        repo_root = latest_entry["repo_root"]
        branch = latest_entry["branch"]
        line_id = latest_entry["line"]
        truncated_any = any(s["truncated"] for s in summaries)
    else:
        req_r = int(rp) if rp.isdigit() else summaries[-1]["round"]
        chosen = by_round.get(req_r) or by_round[summaries[-1]["round"]]
        selected_round = chosen["round"]
        target_files = chosen["_files"]
        target_diffs = chosen["_diffs"]
        repo_root = chosen["repo_root"]
        branch = chosen["branch"]
        line_id = chosen["line"]
        truncated_any = chosen["truncated"]

    root_path_obj = Path(repo_root).resolve() if repo_root else None
    rendered_files: list[dict[str, Any]] = []
    for f in target_files:
        rel = str(f.get("path") or "")
        if not rel or _is_sensitive_or_ignored(rel):
            continue
        patch = str(target_diffs.get(rel) or "")
        hunks, patch_trunc = parse_unified_diff_hunks(patch)
        abs_path = ""
        if local_desktop and root_path_obj:
            try:
                cand = (root_path_obj / rel).resolve()
                if cand == root_path_obj or cand.is_relative_to(root_path_obj):
                    abs_path = str(cand)
            except OSError:
                abs_path = ""
        rendered_files.append({
            "path": rel,
            "name": str(f.get("name") or rel.rsplit("/", 1)[-1]),
            "dir": str(f.get("dir") or (rel.rsplit("/", 1)[0] if "/" in rel else "")),
            "status": str(f.get("status") or "M"),
            "added": int(f.get("added") or 0),
            "removed": int(f.get("removed") or 0),
            "binary": bool(f.get("binary")),
            "old_path": str(f.get("old_path") or ""),
            "truncated": bool(patch_trunc),
            "hunks": hunks,
            "abs_path": abs_path,
        })

    return {
        "ok": True,
        "task_id": task_id,
        "line": line_id,
        "branch": branch,
        "selected_round": selected_round,
        "rounds": [
            {
                "round": s["round"],
                "files_count": s["files_count"],
                "added": s["added"],
                "removed": s["removed"],
                "branch": s["branch"],
                "base_head": s["base_head"],
                "after_head": s["after_head"],
                "updated": s["updated"],
            }
            for s in summaries
        ],
        "files_count": len(rendered_files),
        "added": sum(int(f["added"]) for f in rendered_files),
        "removed": sum(int(f["removed"]) for f in rendered_files),
        "truncated": truncated_any,
        "files": rendered_files,
    }


def _count_untracked_lines(repo_root: Path, rel_path: str) -> tuple[int, bool]:
    full = repo_root / rel_path
    try:
        if not full.is_file() or full.is_symlink():
            return 0, True
        if full.stat().st_size > MAX_UNTRACKED_BYTES:
            return 0, True
        raw = full.read_bytes()
    except OSError:
        return 0, True
    if b"\x00" in raw[:4096]:
        return 0, True
    if not raw:
        return 0, False
    return len(raw.splitlines()), False


def inspect_working_tree_diff_summary(repo_root: Path, *, unborn: bool = False) -> dict[str, Any]:
    """Compute lightweight, consistent uncommitted diff totals outside SQLite tx.

    Uses `--untracked-files=normal` with bounded directory expansion (never `-uall`),
    and for 0-commit (`unborn`) repos counts only staged changes (`git add`).
    """
    status_map, untracked_truncated = _scan_git_status_bounded(
        repo_root,
        include_untracked=not unborn,
        max_untracked_files=MAX_UNTRACKED_SCAN_FILES,
        timeout=4.0,
    )
    if not status_map:
        return {"diff_files": 0, "diff_added": 0, "diff_removed": 0, "diff_truncated": False}

    added = 0
    removed = 0
    tracked_paths: set[str] = set()
    if not unborn:
        rc_ns, out_ns = _run_git(repo_root, ["diff", "--numstat", "-z", "-M", "HEAD"], timeout=4.0)
        if rc_ns == 0:
            for rel, info in _parse_numstat_z(out_ns).items():
                tracked_paths.add(rel)
                added += int(info.get("added") or 0)
                removed += int(info.get("removed") or 0)
    else:
        rc_ns, out_ns = _run_git(repo_root, ["diff", "--cached", "--numstat", "-z", "-M"], timeout=4.0)
        if rc_ns == 0:
            for rel, info in _parse_numstat_z(out_ns).items():
                tracked_paths.add(rel)
                added += int(info.get("added") or 0)
                removed += int(info.get("removed") or 0)

    # Every counted untracked file (<= MAX_UNTRACKED_SCAN_FILES) is also line-counted for 1:1 consistency
    untracked = [rel for rel, xy in status_map.items() if xy == "??"]
    for rel in untracked:
        cnt, is_bin = _count_untracked_lines(repo_root, rel)
        if not is_bin:
            added += cnt

    all_paths = set(status_map.keys()) | tracked_paths
    return {
        "diff_files": len(all_paths),
        "diff_added": added,
        "diff_removed": removed,
        "diff_truncated": bool(untracked_truncated),
    }


def get_working_tree_change_review(
    root_path: str | Path,
    *,
    line_id: str = "",
    local_desktop: bool = False,
    subrepo: str = "",
    subrepo_label: str = "",
) -> dict[str, Any]:
    """Build live uncommitted working-tree diff Review payload compatible with Turn Review UI."""
    repo_root = resolve_git_toplevel(root_path)
    if not repo_root:
        return {
            "ok": True,
            "scope": "working_tree",
            "task_id": "",
            "line": line_id,
            "subrepo": subrepo,
            "subrepo_label": subrepo_label,
            "branch": "",
            "head": "",
            "unborn": False,
            "selected_round": "working_tree",
            "rounds": [],
            "files_count": 0,
            "added": 0,
            "removed": 0,
            "staged_count": 0,
            "unstaged_count": 0,
            "untracked_count": 0,
            "truncated": False,
            "files": [],
        }

    rc_head, out_head = _run_git(repo_root, ["rev-parse", "HEAD"], timeout=4.0)
    head = out_head.decode("utf-8", errors="replace").strip() if rc_head == 0 else ""
    unborn = not bool(head)
    rc_br, out_br = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=4.0)
    branch = out_br.decode("utf-8", errors="replace").strip() if rc_br == 0 else ""
    if branch == "HEAD" and head:
        branch = head[:7]
    if not branch:
        rc_sym, out_sym = _run_git(repo_root, ["symbolic-ref", "--short", "HEAD"], timeout=4.0)
        if rc_sym == 0:
            branch = out_sym.decode("utf-8", errors="replace").strip()

    status_map, untracked_truncated = _scan_git_status_bounded(
        repo_root,
        include_untracked=not unborn,
        max_untracked_files=MAX_FILES_PER_TURN,
        timeout=4.0,
    )
    staged_count = 0
    unstaged_count = 0
    untracked_count = 0
    untracked_paths: list[str] = []
    for rel, xy in status_map.items():
        if xy == "??":
            untracked_count += 1
            untracked_paths.append(rel)
        else:
            if len(xy) >= 1 and xy[0] not in (" ", "?"):
                staged_count += 1
            if len(xy) >= 2 and xy[1] not in (" ", "?"):
                unstaged_count += 1

    files_map: dict[str, dict[str, Any]] = {}
    patches_map: dict[str, str] = {}
    truncated_any = bool(untracked_truncated)

    if status_map:
        if head:
            rc_ns, out_ns = _run_git(repo_root, ["diff", "--numstat", "-z", "-M", "HEAD"])
            rc_nm, out_nm = _run_git(repo_root, ["diff", "--name-status", "-z", "-M", "HEAD"])
            rc_p, out_p = _run_git(repo_root, ["diff", "-U3", "-M", "--no-color", "HEAD"])
            ns_map = _parse_numstat_z(out_ns) if rc_ns == 0 else {}
            nm_map = _parse_name_status_z(out_nm) if rc_nm == 0 else {}
            patch_by_file = _split_git_diff_by_file(out_p.decode("utf-8", errors="replace")) if rc_p == 0 else {}
            for rel, info in ns_map.items():
                files_map[rel] = _file_meta(
                    rel,
                    nm_map.get(rel, "M"),
                    info["added"],
                    info["removed"],
                    binary=info["binary"],
                    old_path=info.get("old_path", ""),
                )
                if rel in patch_by_file:
                    patches_map[rel] = patch_by_file[rel]
        else:
            # Unborn repo (0 commits): only include staged (`git add`) changes
            rc_ns, out_ns = _run_git(repo_root, ["diff", "--cached", "--numstat", "-z", "-M"])
            rc_nm, out_nm = _run_git(repo_root, ["diff", "--cached", "--name-status", "-z", "-M"])
            rc_p, out_p = _run_git(repo_root, ["diff", "--cached", "-U3", "-M", "--no-color"])
            ns_map = _parse_numstat_z(out_ns) if rc_ns == 0 else {}
            nm_map = _parse_name_status_z(out_nm) if rc_nm == 0 else {}
            patch_by_file = _split_git_diff_by_file(out_p.decode("utf-8", errors="replace")) if rc_p == 0 else {}
            for rel, info in ns_map.items():
                if rel not in files_map:
                    files_map[rel] = _file_meta(
                        rel,
                        nm_map.get(rel, "A"),
                        info["added"],
                        info["removed"],
                        binary=info["binary"],
                        old_path=info.get("old_path", ""),
                    )
                if rel in patch_by_file and rel not in patches_map:
                    patches_map[rel] = patch_by_file[rel]

        tracked_count = len(files_map)
        untracked_budget = max(0, MAX_FILES_PER_TURN - tracked_count)
        if len(untracked_paths) > untracked_budget:
            truncated_any = True
        for rel in untracked_paths[:untracked_budget]:
            if rel in files_map:
                continue
            added_lines, is_bin, patch_txt = _build_untracked_patch(repo_root, rel)
            files_map[rel] = _file_meta(rel, "A", added_lines, 0, binary=is_bin)
            if patch_txt:
                patches_map[rel] = patch_txt

    sorted_files = sorted(files_map.values(), key=lambda x: str(x.get("path") or ""))
    if len(sorted_files) > MAX_FILES_PER_TURN:
        sorted_files = sorted_files[:MAX_FILES_PER_TURN]
        truncated_any = True

    rendered_files: list[dict[str, Any]] = []
    used_patch_chars = 0
    for f in sorted_files:
        rel = str(f.get("path") or "")
        if not rel or _is_sensitive_or_ignored(rel):
            continue
        raw_patch = str(patches_map.get(rel) or "")
        patch_trunc = False
        if len(raw_patch) > MAX_FILE_PATCH_CHARS:
            raw_patch = raw_patch[:MAX_FILE_PATCH_CHARS]
            patch_trunc = True
            truncated_any = True
        if used_patch_chars + len(raw_patch) > MAX_TOTAL_PATCH_CHARS:
            remain = max(0, MAX_TOTAL_PATCH_CHARS - used_patch_chars)
            raw_patch = raw_patch[:remain]
            patch_trunc = True
            truncated_any = True
        used_patch_chars += len(raw_patch)
        hunks, h_trunc = parse_unified_diff_hunks(raw_patch)
        abs_path = ""
        if local_desktop:
            try:
                cand = (repo_root / rel).resolve()
                if cand == repo_root or cand.is_relative_to(repo_root):
                    abs_path = str(cand)
            except OSError:
                abs_path = ""
        rendered_files.append({
            "path": rel,
            "name": str(f.get("name") or rel.rsplit("/", 1)[-1]),
            "dir": str(f.get("dir") or (rel.rsplit("/", 1)[0] if "/" in rel else "")),
            "status": str(f.get("status") or "M"),
            "added": int(f.get("added") or 0),
            "removed": int(f.get("removed") or 0),
            "binary": bool(f.get("binary")),
            "old_path": str(f.get("old_path") or ""),
            "truncated": bool(patch_trunc or h_trunc),
            "hunks": hunks,
            "abs_path": abs_path,
        })

    return {
        "ok": True,
        "scope": "working_tree",
        "task_id": "",
        "line": line_id,
        "subrepo": subrepo,
        "subrepo_label": subrepo_label,
        "branch": branch,
        "head": head[:12],
        "unborn": unborn,
        "selected_round": "working_tree",
        "rounds": [],
        "files_count": len(rendered_files),
        "added": sum(int(f["added"]) for f in rendered_files),
        "removed": sum(int(f["removed"]) for f in rendered_files),
        "staged_count": staged_count,
        "unstaged_count": unstaged_count,
        "untracked_count": untracked_count,
        "truncated": truncated_any,
        "files": rendered_files,
    }
