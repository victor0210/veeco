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


if __name__ == "__main__":
    unittest.main()
