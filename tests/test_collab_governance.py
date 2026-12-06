"""Tests for Veeco multi-person collaboration governance: git hooks, verify.sh guards, wt.sh & release-prepare."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run(cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(cwd),
        env=merged_env,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )


def _create_mini_repo(tmp: Path, *, branch: str = "master") -> Path:
    """Create a minimal git repo with the real hooks and verify.sh scaffold."""
    repo = tmp / "repo"
    repo.mkdir()
    _run(["git", "init", "-b", branch], cwd=repo)
    _run(["git", "config", "user.name", "Demo Contributor"], cwd=repo)
    _run(["git", "config", "user.email", "demo@example.com"], cwd=repo)
    _run(["git", "config", "core.hooksPath", ".githooks"], cwd=repo)

    # Copy hooks & scripts
    shutil.copytree(REPO_ROOT / ".githooks", repo / ".githooks")
    (repo / "scripts").mkdir()
    for name in ("verify.sh", "setup-dev.sh"):
        shutil.copy2(REPO_ROOT / "scripts" / name, repo / "scripts" / name)
        (repo / "scripts" / name).chmod(0o755)
    for hook in ("pre-commit", "commit-msg", "pre-push"):
        (repo / ".githooks" / hook).chmod(0o755)

    # Minimal files required by verify.sh
    (repo / "static").mkdir()
    (repo / "static" / "index.html").write_text('<!doctype html><script src="/app.js"></script>\n', encoding="utf-8")
    (repo / "static" / "app.js").write_text(
        "'use strict';\n// Strict CSP compliant (zero inline style=\"\", zero data:/blob: URLs).\nconst btn = (a, style='') => a + style;\n",
        encoding="utf-8",
    )
    (repo / "workbench").mkdir()
    (repo / "workbench" / "server.py").write_text('STATIC_ALLOW = {"/app.js"}\n', encoding="utf-8")
    (repo / "remote_access.py").write_text('STATIC_ALLOW = {"/app.js"}\n', encoding="utf-8")
    (repo / "cf_tunnel.py").write_text('STATIC_ALLOW = {"/app.js"}\n', encoding="utf-8")
    (repo / "app.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "mobile.py").write_text("print('ok')\n", encoding="utf-8")
    (repo / "VERSION").write_text("0.1.2\n", encoding="utf-8")
    (repo / "desktop" / "electron").mkdir(parents=True)
    (repo / "desktop" / "electron" / "package.json").write_text('{"name":"veeco","version":"0.1.2"}\n', encoding="utf-8")
    (repo / "desktop" / "electron" / "main.js").write_text("'use strict';\n", encoding="utf-8")
    (repo / "macos" / "ApliotApp").mkdir(parents=True)
    (repo / "macos" / "ApliotApp" / "Info.plist").write_text(
        "<plist><dict><key>CFBundleShortVersionString</key><string>0.1.2</string></dict></plist>\n",
        encoding="utf-8",
    )
    (repo / "extensions" / "veeco-tab-bridge").mkdir(parents=True)
    (repo / "extensions" / "veeco-tab-bridge" / "bridge.js").write_text("'use strict';\n", encoding="utf-8")
    (repo / "relay").mkdir()
    (repo / "relay" / "relay.mjs").write_text("export const ok = true;\n", encoding="utf-8")
    (repo / "relay" / "relay.test.mjs").write_text(
        "import test from 'node:test';\nimport assert from 'node:assert/strict';\ntest('ok', () => assert.equal(1, 1));\n",
        encoding="utf-8",
    )
    (repo / "tests").mkdir()
    (repo / "tests" / "weekly_preview.test.cjs").write_text(
        "const test = require('node:test');\nconst assert = require('node:assert/strict');\ntest('ok', () => assert.equal(1, 1));\n",
        encoding="utf-8",
    )
    (repo / "tests" / "test_ok.py").write_text(
        "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): self.assertTrue(True)\n",
        encoding="utf-8",
    )

    skill_dir = repo / ".agents" / "skills" / "veeco-dev-skill"
    (skill_dir / "references").mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text("---\nname: veeco-dev-skill\n---\n# Veeco\n", encoding="utf-8")
    for tool in (".claude", ".codex", ".gemini"):
        td = repo / tool / "skills"
        td.mkdir(parents=True)
        os.symlink("../../.agents/skills/veeco-dev-skill", td / "veeco-dev-skill")

    _run(["git", "add", "."], cwd=repo)
    res = _run(
        ["git", "commit", "-m", "chore(init): seed repo"],
        cwd=repo,
        env={"VEECO_ALLOW_MASTER_COMMIT": "1"},
    )
    assert res.returncode == 0, f"Seed commit failed: {res.stdout}\n{res.stderr}"
    return repo


class CollabHooksAndVerifyTests(unittest.TestCase):
    def test_pre_commit_blocks_master_unless_override_or_feature_branch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _create_mini_repo(Path(tmp), branch="master")
            (repo / "app.py").write_text("print('v2')\n", encoding="utf-8")
            _run(["git", "add", "app.py"], cwd=repo)

            blocked = _run(["git", "commit", "-m", "chore(app): direct master commit"], cwd=repo)
            self.assertNotEqual(blocked.returncode, 0)
            self.assertIn("Direct commits to 'master'/'main' are blocked", blocked.stderr)

            allowed_override = _run(
                ["git", "commit", "-m", "chore(app): emergency override"],
                cwd=repo,
                env={"VEECO_ALLOW_MASTER_COMMIT": "1"},
            )
            self.assertEqual(allowed_override.returncode, 0, allowed_override.stderr)

            _run(["git", "switch", "-c", "feat/demo-feature"], cwd=repo)
            (repo / "app.py").write_text("print('v3')\n", encoding="utf-8")
            _run(["git", "add", "app.py"], cwd=repo)
            allowed_branch = _run(["git", "commit", "-m", "feat(app): feature branch commit"], cwd=repo)
            self.assertEqual(allowed_branch.returncode, 0, allowed_branch.stderr)

    def test_pre_push_blocks_master_and_bad_branch_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _create_mini_repo(Path(tmp), branch="master")
            head_sha = _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
            hook = str(repo / ".githooks" / "pre-push")

            # Direct push to master blocked
            res_master = _run(
                ["bash", hook, "origin", "https://example.com/repo.git"],
                cwd=repo,
                input_text=f"refs/heads/master {head_sha} refs/heads/master 0000000000000000000000000000000000000000\n",
            )
            self.assertNotEqual(res_master.returncode, 0)
            self.assertIn("Direct push to 'master'/'main' is blocked", res_master.stderr)

            # Invalid branch name blocked
            res_bad = _run(
                ["bash", hook, "origin", "https://example.com/repo.git"],
                cwd=repo,
                input_text=f"refs/heads/my-random-branch {head_sha} refs/heads/my-random-branch 0000000000000000000000000000000000000000\n",
            )
            self.assertNotEqual(res_bad.returncode, 0)
            self.assertIn("does not follow Veeco branch naming rules", res_bad.stderr)

            # Valid feature branch allowed
            res_ok = _run(
                ["bash", hook, "origin", "https://example.com/repo.git"],
                cwd=repo,
                input_text=f"refs/heads/feat/collab-guards {head_sha} refs/heads/feat/collab-guards 0000000000000000000000000000000000000000\n",
            )
            self.assertEqual(res_ok.returncode, 0, f"{res_ok.stdout}\n{res_ok.stderr}")

            # Tag push allowed
            res_tag = _run(
                ["bash", hook, "origin", "https://example.com/repo.git"],
                cwd=repo,
                input_text=f"refs/tags/v0.1.2 {head_sha} refs/tags/v0.1.2 0000000000000000000000000000000000000000\n",
            )
            self.assertEqual(res_tag.returncode, 0, f"{res_tag.stdout}\n{res_tag.stderr}")

    def test_verify_csp_and_bare_select_guards_in_staged_and_ci(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _create_mini_repo(Path(tmp), branch="master")
            base_sha = _run(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()
            _run(["git", "switch", "-c", "feat/ui-csp-test"], cwd=repo)

            # Safe additions: comment, default parameter style='', richPicker anchor
            (repo / "static" / "app.js").write_text(
                "'use strict';\n"
                "// zero inline style=\"\" or data:/blob: URLs\n"
                "const mk = (x, style='') => `<span class=\"${style}\">${x}</span>`;\n"
                "const sel = '<select class=\"sr-only\"></select>';\n"
                "const sel2 = '<select id=\"p\"></select>'; /* select: richPicker */\n",
                encoding="utf-8",
            )
            _run(["git", "add", "static/app.js"], cwd=repo)
            ok_staged = _run(["bash", "scripts/verify.sh", "--staged"], cwd=repo)
            self.assertEqual(ok_staged.returncode, 0, f"{ok_staged.stdout}\n{ok_staged.stderr}")

            # Inline style caught in --staged and --ci
            (repo / "static" / "app.js").write_text(
                "'use strict';\nconst bad = '<div style=\"color:red\">hi</div>';\n",
                encoding="utf-8",
            )
            _run(["git", "add", "static/app.js"], cwd=repo)
            bad_style = _run(["bash", "scripts/verify.sh", "--staged"], cwd=repo)
            self.assertNotEqual(bad_style.returncode, 0)
            self.assertIn("[csp] Inline style attribute", bad_style.stderr)

            bad_style_ci = _run(
                ["bash", "scripts/verify.sh", "--ci"],
                cwd=repo,
                env={"VEECO_DIFF_BASE": base_sha},
            )
            self.assertNotEqual(bad_style_ci.returncode, 0)
            self.assertIn("[csp] Inline style attribute", bad_style_ci.stderr)

            # data: URL caught in --ci
            (repo / "static" / "app.js").write_text(
                "'use strict';\nconst img = 'data:image/png;base64,AAAA';\n",
                encoding="utf-8",
            )
            _run(["git", "add", "static/app.js"], cwd=repo)
            bad_data = _run(
                ["bash", "scripts/verify.sh", "--ci"],
                cwd=repo,
                env={"VEECO_DIFF_BASE": base_sha},
            )
            self.assertNotEqual(bad_data.returncode, 0)
            self.assertIn("[csp] Disallowed data:/blob: URL", bad_data.stderr)

            # Bare <select> caught in --ci
            (repo / "static" / "app.js").write_text(
                "'use strict';\nconst el = '<select name=\"x\"><option>1</option></select>';\n",
                encoding="utf-8",
            )
            _run(["git", "add", "static/app.js"], cwd=repo)
            bad_sel = _run(
                ["bash", "scripts/verify.sh", "--ci"],
                cwd=repo,
                env={"VEECO_DIFF_BASE": base_sha},
            )
            self.assertNotEqual(bad_sel.returncode, 0)
            self.assertIn("[ui] Bare <select>", bad_sel.stderr)

    def test_verify_catches_nested_python_and_extension_js_syntax(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = _create_mini_repo(Path(tmp), branch="master")
            nested = repo / "workbench" / "application" / "im"
            nested.mkdir(parents=True)
            (nested / "broken.py").write_text("def oops(:\n    pass\n", encoding="utf-8")
            _run(["git", "add", "."], cwd=repo)

            res_py = _run(["bash", "scripts/verify.sh", "--quick"], cwd=repo)
            self.assertNotEqual(res_py.returncode, 0)
            (nested / "broken.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

            (repo / "extensions" / "veeco-tab-bridge" / "bridge.js").write_text("function ( {\n", encoding="utf-8")
            res_js = _run(["bash", "scripts/verify.sh", "--quick"], cwd=repo)
            self.assertNotEqual(res_js.returncode, 0)

    def test_setup_dev_warns_on_missing_git_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "empty-id-repo"
            repo.mkdir()
            _run(["git", "init", "-b", "master"], cwd=repo)
            (repo / "scripts").mkdir()
            shutil.copy2(REPO_ROOT / "scripts" / "setup-dev.sh", repo / "scripts" / "setup-dev.sh")
            shutil.copytree(REPO_ROOT / ".githooks", repo / ".githooks")
            # Run with isolated HOME / XDG_CONFIG_HOME so global gitconfig doesn't supply user.name
            res = _run(
                ["bash", "scripts/setup-dev.sh"],
                cwd=repo,
                env={"HOME": tmp, "XDG_CONFIG_HOME": tmp, "GIT_CONFIG_NOSYSTEM": "1"},
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Git author identity is not configured", res.stdout)

    def test_wt_script_lifecycle_new_list_env_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = _create_mini_repo(tmp_path, branch="master")
            shutil.copy2(REPO_ROOT / "scripts" / "wt.sh", repo / "scripts" / "wt.sh")
            (repo / "scripts" / "wt.sh").chmod(0o755)
            wt_root = tmp_path / "worktrees"
            wt_env = {"VEECO_WT_ROOT": str(wt_root)}

            # Reject master & bad branch names
            bad1 = _run(["bash", "scripts/wt.sh", "new", "master", "--no-fetch"], cwd=repo, env=wt_env)
            self.assertNotEqual(bad1.returncode, 0)
            bad2 = _run(["bash", "scripts/wt.sh", "new", "invalid-branch", "--no-fetch"], cwd=repo, env=wt_env)
            self.assertNotEqual(bad2.returncode, 0)

            # Create valid worktree
            created = _run(["bash", "scripts/wt.sh", "new", "feat/demo-wt", "--no-fetch"], cwd=repo, env=wt_env)
            self.assertEqual(created.returncode, 0, f"{created.stdout}\n{created.stderr}")
            wt_dir = wt_root / "feat-demo-wt"
            self.assertTrue(wt_dir.is_dir())
            self.assertIn("APLIOT_BROWSER_PORT_OFFSET=", created.stdout)

            # List & env commands work
            listed = _run(["bash", "scripts/wt.sh", "list"], cwd=repo, env=wt_env)
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertIn("feat/demo-wt", listed.stdout)
            self.assertIn("merged", listed.stdout)

            env_out = _run(["bash", "scripts/wt.sh", "env", "feat/demo-wt"], cwd=repo, env=wt_env)
            self.assertEqual(env_out.returncode, 0, env_out.stderr)
            self.assertIn("python3 app.py serve --port 87", env_out.stdout)

            # Dry-run clean lists candidate without deleting
            dry = _run(["bash", "scripts/wt.sh", "clean"], cwd=repo, env=wt_env)
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn("would remove worktree", dry.stdout)
            self.assertTrue(wt_dir.exists())

            # Dirty worktree is skipped even with --apply
            (wt_dir / "dirty.txt").write_text("wip\n", encoding="utf-8")
            skip_dirty = _run(["bash", "scripts/wt.sh", "clean", "--apply"], cwd=repo, env=wt_env)
            self.assertEqual(skip_dirty.returncode, 0, skip_dirty.stderr)
            self.assertIn("dirty", skip_dirty.stdout)
            self.assertTrue(wt_dir.exists())
            (wt_dir / "dirty.txt").unlink()

            # Clean + merged worktree is removed with --apply
            applied = _run(["bash", "scripts/wt.sh", "clean", "--apply"], cwd=repo, env=wt_env)
            self.assertEqual(applied.returncode, 0, applied.stderr)
            self.assertIn("removed worktree", applied.stdout)
            self.assertFalse(wt_dir.exists())


if __name__ == "__main__":
    unittest.main()
