"""Isolated sibling Git worktree helpers for parallel Goal DAG write milestones.

All filesystem and Git subprocess operations run strictly outside SQLite transactions
under a per-repository threading lock so concurrently finishing milestones never race
`git merge` or corrupt the primary working tree.
"""
from __future__ import annotations

import fcntl
import hashlib
import re
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_LOCK_MAP_GUARD = threading.Lock()
_REPO_LOCKS: dict[str, threading.Lock] = {}


def _safe_slug(raw: str, max_len: int = 36) -> str:
    clean = _SAFE_SLUG_RE.sub("-", str(raw or "").strip()).strip("-.")
    return (clean or "node")[:max_len]


def _is_git_repo(repo_root: Path) -> bool:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _git_toplevel(repo_root: Path) -> Path | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return Path(res.stdout.strip()).resolve()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def _git_common_dir(repo_root: Path) -> Path | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_root), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            p = Path(res.stdout.strip())
            return (p if p.is_absolute() else (repo_root / p)).resolve()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


@contextmanager
def _repo_merge_lock(repo_root: Path):
    key = str((_git_common_dir(repo_root) or repo_root).resolve())
    with _LOCK_MAP_GUARD:
        tlock = _REPO_LOCKS.setdefault(key, threading.Lock())
    common = _git_common_dir(repo_root)
    lock_file = (common / "veeco-goal-merge.lock") if (common and common.is_dir()) else (repo_root / ".git" / "veeco-goal-merge.lock")
    with tlock:
        fh = None
        try:
            if lock_file.parent.is_dir():
                fh = open(lock_file, "a+", encoding="utf-8")
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        except OSError:
            fh = None
        try:
            yield
        finally:
            if fh is not None:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    fh.close()
                except OSError:
                    pass


def worktree_location(repo_root: Path, goal_id: str, node_id: str) -> tuple[Path, str]:
    top = _git_toplevel(repo_root) or repo_root.resolve()
    gid_s = _safe_slug(goal_id, 20)
    nid_s = _safe_slug(node_id, 24)
    digest = hashlib.sha256(f"{top}:{goal_id}:{node_id}".encode("utf-8")).hexdigest()[:6]
    branch = f"chore/goal-{gid_s}-{nid_s}-{digest}"
    wt_base = top.parent / "veeco-goal-worktrees"
    wt_path = wt_base / f"{gid_s}-{nid_s}-{digest}"
    return wt_path, branch


def prepare_milestone_worktree(repo_root: Path, goal_id: str, node_id: str) -> dict[str, Any] | None:
    """Create or reuse an isolated sibling Git worktree for a milestone task (outside SQLite tx)."""
    top = _git_toplevel(repo_root)
    if top is None:
        return None
    wt_path, branch = worktree_location(top, goal_id, node_id)
    with _repo_merge_lock(top):
        if wt_path.is_dir() and (wt_path / ".git").exists():
            return {"ok": True, "repo_root": str(top), "worktree": str(wt_path), "branch": branch, "reused": True}
        wt_path.parent.mkdir(parents=True, exist_ok=True)
        head_res = subprocess.run(
            ["git", "-C", str(top), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if head_res.returncode != 0:
            return None
        base_sha = head_res.stdout.strip()
        add_cmd = ["git", "-C", str(top), "worktree", "add"]
        br_exists = subprocess.run(
            ["git", "-C", str(top), "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"],
            check=False,
        ).returncode == 0
        if br_exists:
            add_cmd += [str(wt_path), branch]
        else:
            add_cmd += ["-b", branch, str(wt_path), base_sha]
        res = subprocess.run(add_cmd, capture_output=True, text=True, timeout=20, check=False)
        if res.returncode != 0:
            return {"ok": False, "error": (res.stderr or res.stdout or "git worktree add failed").strip()[:300]}
        return {"ok": True, "repo_root": str(top), "worktree": str(wt_path), "branch": branch, "base_sha": base_sha}


def reconcile_milestone_worktree(
    repo_root: Path,
    wt_path: Path,
    branch: str,
    *,
    remove_on_clean: bool = True,
) -> dict[str, Any]:
    """Commit agent edits in wt_path and merge cleanly into repo_root, or export patch on conflict."""
    top = _git_toplevel(repo_root)
    if top is None or not wt_path.is_dir():
        return {"ok": False, "reason": "missing_repo_or_worktree"}
    with _repo_merge_lock(top):
        # 1) Auto-commit any dirty tracked/untracked changes inside the isolated milestone worktree.
        st = subprocess.run(
            ["git", "-C", str(wt_path), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if st.returncode == 0 and st.stdout.strip():
            add_res = subprocess.run(
                [
                    "git", "-C", str(wt_path), "add", "-A", "--", ".",
                    ":(exclude).runtime", ":(exclude).env", ":(exclude).env.*",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if add_res.returncode != 0:
                return {
                    "ok": False,
                    "merged": False,
                    "conflict": True,
                    "reason": f"git add failed: {(add_res.stderr or add_res.stdout or '').strip()[:220]}",
                    "branch": branch,
                }
            commit_res = subprocess.run(
                [
                    "git", "-C", str(wt_path),
                    "-c", "user.name=Veeco",
                    "-c", "user.email=veeco@local",
                    "commit", "--no-verify",
                    "-m", f"chore(goal): auto-snapshot milestone branch {branch}",
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            still_dirty = subprocess.run(
                ["git", "-C", str(wt_path), "status", "--porcelain"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            if commit_res.returncode != 0 and (still_dirty.returncode != 0 or still_dirty.stdout.strip()):
                return {
                    "ok": False,
                    "merged": False,
                    "conflict": True,
                    "reason": f"auto-snapshot commit failed: {(commit_res.stderr or commit_res.stdout or '').strip()[:220]}",
                    "branch": branch,
                }

        # 2) Check whether the branch has commits beyond repo_root HEAD.
        diff_cnt = subprocess.run(
            ["git", "-C", str(top), "rev-list", "--count", f"HEAD..{branch}"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        ahead = int((diff_cnt.stdout or "0").strip() or 0) if diff_cnt.returncode == 0 else 0
        if ahead == 0:
            if remove_on_clean:
                _cleanup_worktree_locked(top, wt_path, branch)
            return {"ok": True, "merged": False, "ahead": 0, "conflict": False}

        # 3) If main repo_root has uncommitted tracked edits, export patch instead of risking clobber.
        main_dirty = subprocess.run(
            ["git", "-C", str(top), "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if main_dirty.returncode == 0 and main_dirty.stdout.strip():
            patch_path = _export_branch_patch(top, branch)
            return {
                "ok": False,
                "merged": False,
                "conflict": True,
                "reason": "main_repo_dirty",
                "branch": branch,
                "patch_path": str(patch_path) if patch_path else "",
            }

        # 4) Try clean merge into repo_root HEAD.
        merge_res = subprocess.run(
            ["git", "-C", str(top), "merge", "--no-ff", "--no-edit", branch],
            capture_output=True,
            text=True,
            timeout=25,
            check=False,
        )
        if merge_res.returncode != 0:
            subprocess.run(["git", "-C", str(top), "merge", "--abort"], capture_output=True, timeout=10, check=False)
            patch_path = _export_branch_patch(top, branch)
            return {
                "ok": False,
                "merged": False,
                "conflict": True,
                "reason": (merge_res.stderr or merge_res.stdout or "merge conflict").strip()[:300],
                "branch": branch,
                "patch_path": str(patch_path) if patch_path else "",
            }

        if remove_on_clean:
            _cleanup_worktree_locked(top, wt_path, branch)
        return {"ok": True, "merged": True, "ahead": ahead, "conflict": False, "branch": branch}


def _export_branch_patch(top: Path, branch: str) -> Path | None:
    try:
        res = subprocess.run(
            ["git", "-C", str(top), "diff", f"HEAD...{branch}"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if res.returncode == 0 and res.stdout:
            out_dir = top.parent / "veeco-goal-worktrees" / "patches"
            out_dir.mkdir(parents=True, exist_ok=True)
            patch_path = out_dir / f"{_safe_slug(branch, 60)}-{int(time.time())}.patch"
            patch_path.write_text(res.stdout, encoding="utf-8")
            return patch_path
    except OSError:
        pass
    return None


def _cleanup_worktree_locked(top: Path, wt_path: Path, branch: str) -> None:
    subprocess.run(
        ["git", "-C", str(top), "worktree", "remove", "--force", str(wt_path)],
        capture_output=True,
        timeout=15,
        check=False,
    )
    subprocess.run(["git", "-C", str(top), "worktree", "prune"], capture_output=True, timeout=10, check=False)
    subprocess.run(["git", "-C", str(top), "branch", "-d", branch], capture_output=True, timeout=10, check=False)
