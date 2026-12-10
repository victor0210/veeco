"""Unit tests for per-turn Git code change capture, diff parsing, and read-only Review API."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from workbench import code_changes, line_context
from workbench.store import Store, confirm, create_candidate


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {proc.stderr or proc.stdout}")


class CodeChangesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "store")
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-b", "main")
        _git(self.repo, "config", "user.name", "Test User")
        _git(self.repo, "config", "user.email", "test@example.com")
        (self.repo / "app.py").write_text(
            "def greet(name):\n"
            "    return f'hi {name}'\n\n"
            "def add(a, b):\n"
            "    return a + b\n",
            encoding="utf-8",
        )
        (self.repo / "untouched_dirty.txt").write_text("base\n", encoding="utf-8")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "init")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_uncommitted_edits_untracked_and_sensitive_filter(self) -> None:
        # Pre-existing dirty file must NOT be attributed to this turn if untouched
        (self.repo / "untouched_dirty.txt").write_text("base\npreexisting-user-edit\n", encoding="utf-8")
        before = code_changes.capture_before_snapshot(self.repo)
        self.assertIsNotNone(before)

        # Turn modifies tracked file, creates a new untracked file, and writes a sensitive .env file
        (self.repo / "app.py").write_text(
            "def greet(name):\n"
            "    return f'hello, {name}!'\n\n"
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def sub(a, b):\n"
            "    return a - b\n",
            encoding="utf-8",
        )
        sub_dir = self.repo / "src"
        sub_dir.mkdir()
        (sub_dir / "helper.js").write_text("export const ok = true;\nexport const n = 2;\n", encoding="utf-8")
        (self.repo / ".env").write_text("SECRET_KEY=topsecret\n", encoding="utf-8")
        (self.repo / "credentials.json").write_text('{"token":"abc"}\n', encoding="utf-8")

        chg = code_changes.compute_turn_changes(before)
        self.assertIsNotNone(chg)
        paths = [f["path"] for f in chg["files"]]
        self.assertEqual(paths, ["app.py", "src/helper.js"])
        self.assertNotIn("untouched_dirty.txt", paths)
        self.assertNotIn(".env", paths)
        self.assertNotIn("credentials.json", paths)

        app_entry = next(f for f in chg["files"] if f["path"] == "app.py")
        self.assertEqual(app_entry["status"], "M")
        self.assertEqual(app_entry["added"], 4)
        self.assertEqual(app_entry["removed"], 1)

        js_entry = next(f for f in chg["files"] if f["path"] == "src/helper.js")
        self.assertEqual(js_entry["status"], "A")
        self.assertEqual(js_entry["added"], 2)
        self.assertEqual(js_entry["dir"], "src")
        self.assertEqual(js_entry["name"], "helper.js")

    def test_committed_changes_and_db_review_parsing(self) -> None:
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "personal", "root_path": str(self.repo)})
            tid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="优化 greet 与新增工具函数",
                    body="修改 app.py 并提交",
                    flow="build",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=tid, version=1)])

        # Round 1: Agent edits and commits
        b1 = code_changes.capture_before_snapshot(self.repo)
        (self.repo / "app.py").write_text(
            "def greet(name):\n"
            "    return f'welcome {name}'\n\n"
            "def add(a, b):\n"
            "    return a + b\n",
            encoding="utf-8",
        )
        _git(self.repo, "add", "app.py")
        _git(self.repo, "commit", "-m", "feat: update greet")
        c1 = code_changes.compute_turn_changes(b1)
        self.assertIsNotNone(c1)
        self.assertNotEqual(c1["base_head"], c1["after_head"])

        with self.store.tx() as db:
            code_changes.save_turn_changes(db, tid, "personal", 1, c1)
            # Saving None on a review-only stage must preserve Round 1 changes
            code_changes.save_turn_changes(db, tid, "personal", 1, None)

        # Round 2: Agent adds a new file without committing
        b2 = code_changes.capture_before_snapshot(self.repo)
        (self.repo / "notes.md").write_text("# Notes\nline 2\n", encoding="utf-8")
        c2 = code_changes.compute_turn_changes(b2)
        self.assertIsNotNone(c2)
        with self.store.tx() as db:
            code_changes.save_turn_changes(db, tid, "personal", 2, c2)

            summaries = code_changes.list_task_turn_changes(db, tid)
            self.assertEqual(len(summaries), 2)
            self.assertEqual([s["round"] for s in summaries], [1, 2])
            self.assertEqual(summaries[0]["files_count"], 1)
            self.assertEqual(summaries[1]["files_count"], 1)
            # Lightweight summary must NOT include raw patch text
            self.assertNotIn("patches", summaries[0])

            rev1 = code_changes.get_task_change_review(db, tid, round_param="1", local_desktop=True)
            self.assertEqual(rev1["selected_round"], 1)
            self.assertEqual(len(rev1["files"]), 1)
            f0 = rev1["files"][0]
            self.assertEqual(f0["path"], "app.py")
            self.assertTrue(f0["abs_path"].endswith("app.py"))
            self.assertTrue(any(ln["type"] == "add" and "welcome" in ln["text"] for h in f0["hunks"] for ln in h["lines"]))
            self.assertTrue(any(ln["type"] == "del" and "hi" in ln["text"] for h in f0["hunks"] for ln in h["lines"]))

            rev_all = code_changes.get_task_change_review(db, tid, round_param="all", local_desktop=False)
            self.assertEqual(rev_all["selected_round"], "all")
            self.assertEqual([f["path"] for f in rev_all["files"]], ["app.py", "notes.md"])
            self.assertEqual(rev_all["files"][0]["abs_path"], "")

    def test_unborn_repo_ignores_untracked_and_tracks_only_staged(self) -> None:
        empty_repo = self.root / "unborn-container"
        empty_repo.mkdir()
        _git(empty_repo, "init", "-b", "master")
        _git(empty_repo, "config", "user.name", "Test User")
        _git(empty_repo, "config", "user.email", "test@example.com")

        # Populate bulk untracked cache/output directories like a container workspace
        for d_name, count in ((".pnpm-store", 20), ("worktrees", 10), ("outputs", 120)):
            d = empty_repo / d_name
            d.mkdir()
            for i in range(count):
                (d / f"f_{i:03d}.txt").write_text("line1\nline2\n", encoding="utf-8")
        (empty_repo / "README.md").write_text("# Unborn\n", encoding="utf-8")

        info = line_context.inspect_git_repo(empty_repo, include_branches=True)
        self.assertTrue(info["is_git"])
        self.assertTrue(info["unborn"])
        self.assertEqual(info["branch"], "master")
        self.assertFalse(info["dirty"])
        self.assertEqual(info["dirty_count"], 0)
        self.assertEqual(info["diff_files"], 0)
        self.assertEqual(info["diff_added"], 0)
        self.assertEqual(info["diff_removed"], 0)
        self.assertFalse(info["diff_truncated"])
        # .pnpm-store/ and worktrees/ are ignored; outputs/ and README.md remain counted as untracked info
        self.assertEqual(info["untracked_count"], 2)

        rev = code_changes.get_working_tree_change_review(empty_repo)
        self.assertTrue(rev["unborn"])
        self.assertEqual(rev["files_count"], 0)
        self.assertEqual(rev["files"], [])

        # Turn snapshot on unborn repo must not sweep untracked container files
        snap = code_changes.capture_before_snapshot(empty_repo)
        self.assertIsNotNone(snap)
        self.assertTrue(snap["unborn"])
        self.assertIsNone(code_changes.compute_turn_changes(snap))

        # Explicitly staging a file (`git add`) IS reported cleanly
        (empty_repo / "staged_init.py").write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
        _git(empty_repo, "add", "staged_init.py")
        info_staged = line_context.inspect_git_repo(empty_repo, include_branches=False)
        self.assertTrue(info_staged["unborn"])
        self.assertTrue(info_staged["dirty"])
        self.assertEqual(info_staged["staged_count"], 1)
        self.assertEqual(info_staged["diff_files"], 1)
        self.assertEqual(info_staged["diff_added"], 3)
        self.assertEqual(info_staged["diff_removed"], 0)

        rev_staged = code_changes.get_working_tree_change_review(empty_repo)
        self.assertEqual(rev_staged["files_count"], 1)
        self.assertEqual(rev_staged["added"], 3)
        self.assertEqual(rev_staged["files"][0]["path"], "staged_init.py")

    def test_bounded_untracked_scan_consistency_and_no_starvation(self) -> None:
        # Ignored cache/build/worktree directories must be excluded
        for d_name in (".pnpm-store", "worktrees", "dist", "build"):
            d = self.repo / d_name
            d.mkdir()
            for i in range(15):
                (d / f"ign_{i}.txt").write_text("ignore\n", encoding="utf-8")

        # Oversized untracked directory sorting alphabetically BEFORE a real new source directory
        bulk = self.repo / "aaa_bulk"
        bulk.mkdir()
        for i in range(120):
            (bulk / f"item_{i:03d}.txt").write_text("bulk1\nbulk2\n", encoding="utf-8")

        real_src = self.repo / "zzz_src"
        real_src.mkdir()
        (real_src / "feature.py").write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")

        # Modify a tracked file (+2 / -1)
        (self.repo / "app.py").write_text(
            "def greet(name):\n"
            "    return f'hello {name}'\n\n"
            "def add(a, b):\n"
            "    return a + b\n"
            "# tail\n",
            encoding="utf-8",
        )

        # 1) Diff summary must stay bounded, keep file & line counts 1:1 consistent, and never starve zzz_src
        dsum = code_changes.inspect_working_tree_diff_summary(self.repo, unborn=False)
        self.assertTrue(dsum["diff_truncated"])
        # 1 tracked (app.py) + 80 bounded untracked (1 from zzz_src + 79 from aaa_bulk)
        self.assertEqual(dsum["diff_files"], 81)
        self.assertEqual(dsum["diff_added"], 2 + 3 + 79 * 2)
        self.assertEqual(dsum["diff_removed"], 1)

        # 2) Working-tree Review prioritizes tracked & small dirs over oversized bulk dir
        rev = code_changes.get_working_tree_change_review(self.repo)
        self.assertTrue(rev["truncated"])
        self.assertEqual(rev["files_count"], code_changes.MAX_FILES_PER_TURN)
        rev_paths = {f["path"] for f in rev["files"]}
        self.assertIn("app.py", rev_paths)
        self.assertIn("zzz_src/feature.py", rev_paths)
        self.assertFalse(any(p.startswith((".pnpm-store/", "worktrees/", "dist/", "build/")) for p in rev_paths))

        # 3) Turn capture with >80 pre-existing untracked files must NOT falsely blame untouched files
        before = code_changes.capture_before_snapshot(self.repo)
        self.assertIsNotNone(before)
        self.assertIsNone(code_changes.compute_turn_changes(before))

        # Editing only app.py attributes strictly app.py
        (self.repo / "app.py").write_text(
            "def greet(name):\n"
            "    return f'hey {name}'\n\n"
            "def add(a, b):\n"
            "    return a + b\n"
            "# tail\n",
            encoding="utf-8",
        )
        chg = code_changes.compute_turn_changes(before)
        self.assertIsNotNone(chg)
        self.assertEqual([f["path"] for f in chg["files"]], ["app.py"])

    def test_stored_turn_review_filters_legacy_ignored_paths_consistently(self) -> None:
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "personal", "root_path": str(self.repo)})
            tid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="历史脏数据过滤一致性测试",
                    body="验证 list_task_turn_changes 与 get_task_change_review 过滤一致",
                    flow="build",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=tid, version=1)])
            # Round 1: legacy row containing ONLY newly-ignored cache files
            code_changes.save_turn_changes(
                db,
                tid,
                "personal",
                1,
                {
                    "repo_root": str(self.repo),
                    "branch": "master",
                    "base_head": "",
                    "after_head": "",
                    "files": [
                        code_changes._file_meta(".pnpm-store/v10/files/a", "A", 100, 0),
                        code_changes._file_meta("worktrees/tmp/b.py", "A", 50, 0),
                    ],
                    "patches": {},
                    "truncated": True,
                },
            )
            # Round 2: mixed ignored + real file
            code_changes.save_turn_changes(
                db,
                tid,
                "personal",
                2,
                {
                    "repo_root": str(self.repo),
                    "branch": "master",
                    "base_head": "",
                    "after_head": "",
                    "files": [
                        code_changes._file_meta(".pnpm-store/v10/files/a", "A", 100, 0),
                        code_changes._file_meta("app.py", "M", 4, 1),
                    ],
                    "patches": {"app.py": "@@ -1,1 +1,4 @@\n-a\n+b\n+c\n+d\n+e"},
                    "truncated": False,
                },
            )

            listed = code_changes.list_task_turn_changes(db, tid)
            self.assertEqual([s["round"] for s in listed], [2])
            self.assertEqual(listed[0]["files_count"], 1)
            self.assertEqual(listed[0]["added"], 4)
            self.assertEqual(listed[0]["removed"], 1)

            rev = code_changes.get_task_change_review(db, tid)
            self.assertEqual([r["round"] for r in rev["rounds"]], [2])
            self.assertEqual(rev["rounds"][0]["files_count"], 1)
            self.assertEqual(rev["rounds"][0]["added"], 4)
            self.assertEqual(rev["rounds"][0]["removed"], 1)
            self.assertEqual(rev["files_count"], 1)
            self.assertEqual([f["path"] for f in rev["files"]], ["app.py"])


if __name__ == "__main__":
    unittest.main()
