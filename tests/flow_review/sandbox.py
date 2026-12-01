"""Process-isolated real Veeco sandbox environment factory.

Each branch runs in its own OS process with an independent temporary directory,
SQLite Store, skills directory, browser-pool directory, mock CLI stubs (or blank
CLI overrides), and random-port ThreadingHTTPServer. It never reads or mutates
the repository's live `.runtime/` directory.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from unittest.mock import patch

from workbench.server import handler
from workbench.store import Store, digest, now

_FAKE_CLI_SCRIPT = """#!/bin/sh
if [ "$1" = "--version" ] || [ "$1" = "-V" ] || [ "$1" = "version" ]; then
  echo "{name} 0.99.0-review-stub"
  exit 0
fi
echo "{name} review stub ok"
exit 0
"""


def _write_fake_cli_stubs(bin_dir: Path, names: tuple[str, ...] = ("codex", "claude", "agy", "gemini")) -> dict[str, str]:
    bin_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}
    for name in names:
        p = bin_dir / name
        p.write_text(_FAKE_CLI_SCRIPT.format(name=name), encoding="utf-8")
        p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        paths[name] = str(p)
    return paths


def _seed_synthetic_skills(skills_home: Path, count: int = 6) -> None:
    """Create multi-source synthetic skills matching Veeco's skill scanner."""
    specs = [
        (skills_home / ".agents" / "skills" / "demo-audit", "Demo Audit", "Review diffs and verify edge cases before delivery"),
        (skills_home / ".codex" / "skills" / "codex-helper", "Codex Helper", "Fast codebase exploration and verification checklist"),
        (
            skills_home / ".gemini" / "config" / "plugins" / "chrome-devtools-plugin" / "skills" / "a11y-debugging",
            "a11y-debugging",
            "Accessibility audit and semantic verification checklist",
        ),
    ]
    for path, name, desc in specs:
        path.mkdir(parents=True, exist_ok=True)
        (path / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n", encoding="utf-8")

    # Symlink mirror under .claude/skills to test deduplication
    claude_dir = skills_home / ".claude" / "skills"
    claude_dir.mkdir(parents=True, exist_ok=True)
    link_target = claude_dir / "demo-audit"
    if not link_target.exists():
        os.symlink(str(skills_home / ".agents" / "skills" / "demo-audit"), str(link_target))

    for idx in range(max(0, count - len(specs))):
        slug = f"review-skill-{idx + 1:02d}"
        sdir = skills_home / ".codex" / "skills" / slug
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "SKILL.md").write_text(
            f"---\nname: Review Skill {idx + 1:02d}\ndescription: Synthetic workflow capability {idx + 1:02d}\n---\n",
            encoding="utf-8",
        )


def build_env_overrides(folder: Path, profile: str) -> dict[str, str]:
    """Build deterministic environment variables for a sandbox profile."""
    base: dict[str, str] = {
        "APLIOT_AGENT_MODE": "local",
        "APLIOT_GROKBOT_ADAPTER": "",
        "APLIOT_CUA_DRIVER": "",
        "APLIOT_GROK_ROUTINES": "",
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_CEO_LLM_PLAN": "0",
        "APLIOT_BROWSER_POOL_DIR": str(folder / "browser-pool"),
        "APLIOT_SKILLS_HOME": str(folder / "skills-home"),
        # Clear real host provider keys so sandboxes stay 100% deterministic & private.
        "DEEPSEEK_API_KEY": "",
        "OPENAI_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "GEMINI_API_KEY": "",
        "OPENROUTER_API_KEY": "",
        "APLIOT_CUSTOM_API_KEY": "",
        "APLIOT_ENABLED_AGENTS": "",
    }
    if profile == "blank":
        # Simulate a brand-new machine with no CLI agents and no API keys.
        missing = folder / "no-such-bin"
        base.update(
            {
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "APLIOT_CODEX_BIN": str(missing / "codex"),
                "APLIOT_CLAUDE_BIN": str(missing / "claude"),
                "APLIOT_AGY_BIN": str(missing / "agy"),
                "APLIOT_GEMINI_BIN": str(missing / "gemini"),
            }
        )
    elif profile == "cli_ready":
        stubs = _write_fake_cli_stubs(folder / "fake-bin")
        base.update(
            {
                "APLIOT_CODEX_BIN": stubs["codex"],
                "APLIOT_CLAUDE_BIN": stubs["claude"],
                "APLIOT_AGY_BIN": stubs["agy"],
                "APLIOT_GEMINI_BIN": stubs["gemini"],
                "DEEPSEEK_API_KEY": "sk-flow-review-dummy",
            }
        )
    else:
        # Standard ready workbench (completed onboarding + synthetic local model key + stubs)
        stubs = _write_fake_cli_stubs(folder / "fake-bin")
        base.update(
            {
                "APLIOT_CODEX_BIN": stubs["codex"],
                "APLIOT_CLAUDE_BIN": stubs["claude"],
                "APLIOT_AGY_BIN": stubs["agy"],
                "APLIOT_GEMINI_BIN": stubs["gemini"],
                "DEEPSEEK_API_KEY": "sk-flow-review-dummy",
            }
        )
    return base


class IsolatedVeecoSandbox:
    """Context manager launching a completely isolated real Veeco HTTP server."""

    def __init__(
        self,
        branch_id: str,
        *,
        env_profile: str = "standard",
        seed_fn: Callable[[Store, Path], dict[str, Any] | None] | None = None,
        skills_count: int = 6,
        local_desktop: bool = True,
    ) -> None:
        self.branch_id = branch_id
        self.env_profile = env_profile
        self.seed_fn = seed_fn
        self.skills_count = skills_count
        self.local_desktop = local_desktop

        self._tmp: tempfile.TemporaryDirectory[str] | None = None
        self._env_patch: Any = None
        self.folder: Path | None = None
        self.store: Store | None = None
        self.server: ThreadingHTTPServer | None = None
        self.url: str = ""
        self.desk_pair_code: str = f"desk-{branch_id}"
        self.mob_pair_code: str = f"mob-{branch_id}"
        self.seed_meta: dict[str, Any] = {}

    def __enter__(self) -> "IsolatedVeecoSandbox":
        self._tmp = tempfile.TemporaryDirectory(prefix=f"veeco-review-{self.branch_id}-")
        self.folder = Path(self._tmp.name)
        if self.skills_count > 0:
            _seed_synthetic_skills(self.folder / "skills-home", count=self.skills_count)

        env_map = build_env_overrides(self.folder, self.env_profile)
        self._env_patch = patch.dict(os.environ, env_map)
        self._env_patch.start()

        self.store = Store(str(self.folder))
        if self.env_profile == "standard":
            with self.store.tx() as db:
                db.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                    ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
                )
                db.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                    ("providers:cli", json.dumps({"codex": {"enabled": True}, "claude": {"enabled": True}})),
                )

        if self.seed_fn is not None:
            meta = self.seed_fn(self.store, self.folder)
            if isinstance(meta, dict):
                self.seed_meta.update(meta)

        self.issue_pair_code(self.desk_pair_code)
        self.issue_pair_code(self.mob_pair_code)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=self.local_desktop))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        return self

    def issue_pair_code(self, code: str, ttl_seconds: int = 3600) -> str:
        assert self.store is not None
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + ttl_seconds))
        return code

    @property
    def desktop_pair_url(self) -> str:
        return f"{self.url}/#pair={self.desk_pair_code}"

    @property
    def mobile_pair_url(self) -> str:
        return f"{self.url}/#pair={self.mob_pair_code}"

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None
        if self._env_patch is not None:
            try:
                self._env_patch.stop()
            except Exception:
                pass
            self._env_patch = None
        if self._tmp is not None:
            try:
                self._tmp.cleanup()
            except Exception:
                pass
            self._tmp = None
