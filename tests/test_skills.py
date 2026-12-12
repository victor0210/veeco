import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from workbench import skills
from workbench.server import handler
from workbench.store import Problem, Store, digest, now


class SkillsUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir(parents=True)
        self.store = Store(self.root / "data")
        self.env_patch = patch.dict(os.environ, {"APLIOT_SKILLS_HOME": str(self.home)})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def _write_skill(self, base_dir: Path, slug: str, md_text: str) -> Path:
        sdir = base_dir / slug
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "SKILL.md").write_text(md_text, encoding="utf-8")
        return sdir

    def test_frontmatter_parsing_variants(self):
        single = skills.parse_frontmatter(
            '---\nname: "demo-skill"\ndescription: \'Single line desc\'\n---\n\n# Body\nHello',
            fallback_slug="demo-skill",
        )
        self.assertEqual(single["name"], "demo-skill")
        self.assertEqual(single["description"], "Single line desc")
        self.assertIn("# Body", single["body"])

        folded = skills.parse_frontmatter(
            "---\nname: caveman\ndescription: >\n  Ultra-compressed communication\n  mode for coding.\n---\nBody line",
            fallback_slug="caveman",
        )
        self.assertEqual(folded["name"], "caveman")
        self.assertEqual(folded["description"], "Ultra-compressed communication mode for coding.")

        literal = skills.parse_frontmatter(
            "---\nname: pipe-skill\ndescription: |\n  Line one\n  Line two\n---\n",
            fallback_slug="pipe-skill",
        )
        self.assertEqual(literal["description"], "Line one\nLine two")

        fallback = skills.parse_frontmatter("# Title\n\nFallback summary line.\nMore text.", fallback_slug="plain")
        self.assertEqual(fallback["name"], "plain")
        self.assertEqual(fallback["description"], "Fallback summary line.")

    def test_discovery_dedup_hidden_skip_and_project_scope(self):
        agents_dir = self.home / ".agents" / "skills"
        codex_dir = self.home / ".codex" / "skills"
        claude_dir = self.home / ".claude" / "skills"
        gemini_dir = self.home / ".gemini" / "config" / "skills"
        for d in (agents_dir, codex_dir, claude_dir, gemini_dir):
            d.mkdir(parents=True, exist_ok=True)

        # Hidden dir like .system must be ignored
        self._write_skill(codex_dir, ".system", "---\nname: sys\ndescription: hidden\n---\n")

        # Shared canonical skill in .agents symlinked to claude & codex
        canon = self._write_skill(agents_dir, "shared-skill", "---\nname: Shared Skill\ndescription: Synced everywhere\n---\n# Hi")
        os.symlink(str(canon), str(claude_dir / "shared-skill"))
        os.symlink(str(canon), str(codex_dir / "shared-skill"))

        # Broken symlink should not crash discovery
        os.symlink(str(self.home / "nonexistent-skill"), str(gemini_dir / "broken-skill"))

        # Project line with local skills
        proj = self.root / "my-project"
        self._write_skill(proj / ".codex" / "skills", "repo-helper", "---\nname: Repo Helper\ndescription: Project specific\n---\n")
        self._write_skill(proj / "skills", "docs-only", "---\nname: Docs Only\ndescription: In project skills/\n---\n")

        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('proj1','Demo Project')")
            db.execute(
                "INSERT INTO line_contexts(line,root_path,git_mode,instructions,auto_docs,default_flow,default_agent,updated) VALUES(?,?,?,?,?,?,?,?)",
                ("proj1", str(proj), "direct", "", 1, "", "", now()),
            )
            res = skills.list_skills(db)

        ids = {it["id"]: it for it in res["items"]}
        self.assertNotIn("global:.system", ids)
        self.assertIn("global:shared-skill", ids)
        self.assertIn("global:broken-skill", ids)
        self.assertIn("line:proj1:repo-helper", ids)
        self.assertIn("line:proj1:docs-only", ids)

        shared = ids["global:shared-skill"]
        self.assertEqual(shared["synced_count"], 2)
        self.assertTrue(shared["agents"]["agents"]["is_canonical"])
        self.assertTrue(shared["agents"]["claude"]["is_symlink"])
        self.assertTrue(shared["agents"]["claude"]["same_target"])
        self.assertFalse(shared["agents"]["antigravity"]["present"])
        self.assertTrue(ids["global:broken-skill"]["broken"])

    def test_create_update_toggle_sync_unsync_conflict_and_delete(self):
        with self.store.tx() as db:
            created = skills.create_skill(
                db,
                {
                    "scope": "global",
                    "slug": "api-audit",
                    "name": "API Audit",
                    "description": "Audit API endpoints cleanly",
                    "body": "# Steps\n1. Check auth",
                    "targets": ["agents", "codex", "claude"],
                },
            )
            self.assertEqual(created["id"], "global:api-audit")
            self.assertTrue((self.home / ".agents" / "skills" / "api-audit" / "SKILL.md").is_file())
            self.assertTrue((self.home / ".codex" / "skills" / "api-audit").is_symlink())
            self.assertTrue((self.home / ".claude" / "skills" / "api-audit").is_symlink())
            self.assertFalse((self.home / ".gemini" / "config" / "skills" / "api-audit").exists())

            # Duplicate slug -> 409
            with self.assertRaises(Problem) as dup_ctx:
                skills.create_skill(
                    db,
                    {"scope": "global", "slug": "api-audit", "description": "dup", "targets": ["agents"]},
                )
            self.assertEqual(dup_ctx.exception.status, 409)

            # Bad slug -> 400
            with self.assertRaises(Problem) as bad_ctx:
                skills.create_skill(
                    db,
                    {"scope": "global", "slug": "../Bad Slug", "description": "bad", "targets": ["agents"]},
                )
            self.assertEqual(bad_ctx.exception.status, 400)

            # Update canonical file -> visible via symlink
            updated = skills.update_skill(
                db,
                {"id": "global:api-audit", "content": "---\nname: API Audit v2\ndescription: Updated desc\n---\n\n# V2\n"},
            )
            self.assertEqual(updated["name"], "API Audit v2")
            self.assertIn("# V2", (self.home / ".claude" / "skills" / "api-audit" / "SKILL.md").read_text(encoding="utf-8"))

            # Toggle disable/enable preserves files and persists in meta
            skills.toggle_skill(db, {"id": "global:api-audit", "enabled": False})
            listed_disabled = skills.list_skills(db, query="api-audit")["items"][0]
            self.assertFalse(listed_disabled["enabled"])
            self.assertTrue((self.home / ".agents" / "skills" / "api-audit" / "SKILL.md").is_file())

            skills.toggle_skill(db, {"id": "global:api-audit", "enabled": True})
            self.assertTrue(skills.list_skills(db, query="api-audit")["items"][0]["enabled"])

            # Conflict protection: create real dir at antigravity root -> sync reports conflict without overwriting
            antigravity_real = self._write_skill(
                self.home / ".gemini" / "config" / "skills",
                "api-audit",
                "---\nname: Local Copy\ndescription: Independent copy\n---\nKeep me",
            )
            sync_res = skills.sync_skill(db, {"id": "global:api-audit", "targets": ["antigravity", "codex"], "action": "sync"})
            self.assertEqual(len(sync_res["conflicts"]), 1)
            self.assertEqual(sync_res["already_synced"], ["codex"])
            self.assertIn("Keep me", (antigravity_real / "SKILL.md").read_text(encoding="utf-8"))

            # Unsync symlink succeeds; unsync real canonical dir is blocked
            unsync_res = skills.sync_skill(db, {"id": "global:api-audit", "targets": ["claude"], "action": "unsync"})
            self.assertEqual(unsync_res["removed"], ["claude"])
            self.assertFalse((self.home / ".claude" / "skills" / "api-audit").exists())

            with self.assertRaises(Problem):
                skills.sync_skill(db, {"id": "global:api-audit", "targets": ["agents"], "action": "unsync"})

            # Delete removes canonical + remaining symlinks (leaves conflict dir in antigravity untouched!)
            del_res = skills.delete_skill(db, {"id": "global:api-audit"})
            self.assertTrue(del_res["deleted"])
            self.assertFalse((self.home / ".agents" / "skills" / "api-audit").exists())
            self.assertFalse((self.home / ".codex" / "skills" / "api-audit").exists())
            self.assertTrue((antigravity_real / "SKILL.md").is_file())

    def test_sync_all_and_prompt_context(self):
        self._write_skill(self.home / ".codex" / "skills", "batch-one", "---\nname: Batch One\ndescription: One\n---\n")
        self._write_skill(self.home / ".codex" / "skills", "batch-disabled", "---\nname: Batch Disabled\ndescription: Off\n---\n")
        proj = self.root / "proj-a"
        self._write_skill(proj / ".agents" / "skills", "proj-rule", "---\nname: Proj Rule\ndescription: Use carefully\n---\n")
        self._write_skill(proj / ".agents" / "skills", "proj-off", "---\nname: Proj Off\ndescription: Disabled one\n---\n")

        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('pa','Proj A')")
            db.execute(
                "INSERT INTO line_contexts(line,root_path,git_mode,instructions,auto_docs,default_flow,default_agent,updated) VALUES(?,?,?,?,?,?,?,?)",
                ("pa", str(proj), "direct", "", 1, "", "", now()),
            )
            skills.toggle_skill(db, {"id": "global:batch-disabled", "enabled": False})
            skills.toggle_skill(db, {"id": "line:pa:proj-off", "enabled": False})

            res = skills.sync_all_skills(db, {"scope": "global", "targets": ["claude", "agents"], "only_enabled": True})
            self.assertEqual(res["total"], 1)
            self.assertEqual(res["created"], 2)
            self.assertTrue((self.home / ".claude" / "skills" / "batch-one").is_symlink())
            self.assertFalse((self.home / ".claude" / "skills" / "batch-disabled").exists())

            pctx = skills.prompt_skill_context(db, "pa")
            self.assertEqual([s["slug"] for s in pctx["project_skills"]], ["proj-rule"])
            self.assertIn("proj-off", pctx["disabled_skills"])
            self.assertIn("batch-disabled", pctx["disabled_skills"])

    def test_extract_slash_skill_slugs_and_prompt_injection(self):
        from workbench import agents as agent_mod

        extracted = skills.extract_slash_skill_slugs(
            "/plan 帮我用 /caveman 检查 https://example.com/docs/foo 和 /Users/demo/file 再用 /api-audit"
        )
        self.assertEqual(extracted, ["caveman", "api-audit"])

        agents_dir = self.home / ".agents" / "skills"
        proj_dir = self.root / "proj-slash"
        self._write_skill(
            agents_dir,
            "shared-skill",
            "---\nname: Global Shared\ndescription: Global desc\n---\nGlobal instructions.",
        )
        self._write_skill(
            proj_dir / ".codex" / "skills",
            "shared-skill",
            "---\nname: Project Shared\ndescription: Project override desc\n---\nProject override instructions.",
        )
        self._write_skill(
            agents_dir,
            "off-skill",
            "---\nname: Off Skill\ndescription: Disabled\n---\nShould not inject.",
        )

        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('l1','Proj One')")
            db.execute(
                "INSERT INTO line_contexts(line,root_path,git_mode,instructions,auto_docs,default_flow,default_agent,updated) VALUES(?,?,?,?,?,?,?,?)",
                ("l1", str(proj_dir), "direct", "", 1, "", "", now()),
            )
            skills.toggle_skill(db, {"id": "global:off-skill", "enabled": False})
            ctx = skills.prompt_skill_context(
                db,
                "l1",
                prompt_text="请使用 /shared-skill 和 /off-skill 处理本次任务",
            )
            self.assertEqual(len(ctx.get("selected_skills") or []), 1)
            sel = ctx["selected_skills"][0]
            self.assertEqual(sel["slug"], "shared-skill")
            self.assertEqual(sel["scope"], "project")
            self.assertIn("Project override instructions", sel["excerpt"])

            # Also works without a project root_path (global-only line)
            global_ctx = skills.prompt_skill_context(
                db,
                "personal",
                prompt_text="/shared-skill 帮我精简回答",
            )
            self.assertEqual([s["slug"] for s in global_ctx.get("selected_skills") or []], ["shared-skill"])
            self.assertEqual(global_ctx["selected_skills"][0]["scope"], "global")

            prompt_text = agent_mod._build_prompt(
                {
                    "id": "t1",
                    "line": "l1",
                    "title": "Test",
                    "body": "/shared-skill run",
                    "criteria": "",
                    "phase": "执行",
                    "previous": [],
                    "materials": [],
                    "notes": [],
                    "shared": [],
                    "runner": "codex",
                    "project_context": ctx,
                },
                True,
                True,
                [],
            )
            self.assertIn("用户本次手动指定了以下 Skill：shared-skill", prompt_text)


class SkillsServerApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir(parents=True)
        self.env_patch = patch.dict(os.environ, {"APLIOT_SKILLS_HOME": str(self.home)})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

        self.store = Store(self.root / "data")
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok"), now() + 3600, "s1", "Test"))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def _req(self, path, payload=None):
        headers = {"Cookie": "apliot=tok"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        req = Request(self.base + path, data=data, headers=headers, method="POST" if payload is not None else "GET")
        try:
            with urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_skills_js_served_and_api_crud_roundtrip(self):
        with urlopen(self.base + "/skills.js") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("skillsView", resp.read().decode("utf-8"))

        st, created = self._req(
            "/api/skills/create",
            {
                "scope": "global",
                "slug": "http-skill",
                "name": "HTTP Skill",
                "description": "Created over HTTP API",
                "body": "# HTTP\nReady",
                "targets": ["agents", "codex"],
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(created["id"], "global:http-skill")

        st, listed = self._req("/api/skills?q=http-skill")
        self.assertEqual(st, 200)
        self.assertEqual(len(listed["items"]), 1)

        st, detail = self._req("/api/skills/detail?id=global%3Ahttp-skill")
        self.assertEqual(st, 200)
        self.assertIn("Created over HTTP API", detail["content"])

        st, toggled = self._req("/api/skills/toggle", {"id": "global:http-skill", "enabled": False})
        self.assertEqual(st, 200)
        self.assertFalse(toggled["enabled"])

        st, synced = self._req("/api/skills/sync", {"id": "global:http-skill", "targets": ["claude"], "action": "sync"})
        self.assertEqual(st, 200)
        self.assertEqual(synced["created"], ["claude"])

        st, updated = self._req("/api/skills/update", {"id": "global:http-skill", "content": "---\nname: HTTP v2\ndescription: New\n---\nBody"})
        self.assertEqual(st, 200)
        self.assertEqual(updated["name"], "HTTP v2")

        st, deleted = self._req("/api/skills/delete", {"id": "global:http-skill"})
        self.assertEqual(st, 200)
        self.assertTrue(deleted["deleted"])

    def test_recent_skills_mru_dedup_prune_and_http_endpoint(self):
        with self.store.tx() as db:
            skills.create_skill(
                db,
                {
                    "scope": "global",
                    "slug": "alpha-skill",
                    "name": "Alpha",
                    "description": "First skill",
                    "targets": ["agents"],
                },
            )
            skills.create_skill(
                db,
                {
                    "scope": "global",
                    "slug": "beta-skill",
                    "name": "Beta",
                    "description": "Second skill",
                    "targets": ["agents"],
                },
            )

        st, rec1 = self._req("/api/skills/recent", {"id": "global:alpha-skill", "slug": "alpha-skill"})
        self.assertEqual(st, 200)
        self.assertEqual([x["slug"] for x in rec1["recent"]], ["alpha-skill"])

        # Built-in commands and invalid slugs must be ignored; beta moves ahead of alpha
        st, rec2 = self._req(
            "/api/skills/recent",
            {"items": [{"slug": "plan"}, {"slug": "../bad"}, {"id": "global:beta-skill", "slug": "beta-skill"}]},
        )
        self.assertEqual(st, 200)
        self.assertEqual([x["slug"] for x in rec2["recent"]], ["beta-skill", "alpha-skill"])

        # Re-selecting alpha moves alpha to index 0 without duplicating
        st, rec3 = self._req("/api/skills/recent", {"id": "global:alpha-skill", "slug": "alpha-skill"})
        self.assertEqual(st, 200)
        self.assertEqual([x["slug"] for x in rec3["recent"]], ["alpha-skill", "beta-skill"])

        st, listed = self._req("/api/skills")
        self.assertEqual(st, 200)
        self.assertEqual([x["slug"] for x in listed["recent"]], ["alpha-skill", "beta-skill"])

        # Deleting alpha prunes it from recent
        st, deleted = self._req("/api/skills/delete", {"id": "global:alpha-skill"})
        self.assertEqual(st, 200)
        self.assertTrue(deleted["deleted"])
        st, listed_after = self._req("/api/skills")
        self.assertEqual([x["slug"] for x in listed_after["recent"]], ["beta-skill"])

    def test_skill_migration_inspect_and_nondestructive_symlink_share(self):
        # External Cursor skill + external Hermes skill + unsynced Claude-only skill + conflicting Codex real dir
        cursor_dir = self.home / ".cursor" / "skills" / "cursor-review"
        cursor_dir.mkdir(parents=True)
        (cursor_dir / "SKILL.md").write_text("---\nname: Cursor Review\ndescription: Review from Cursor\n---\nBody", encoding="utf-8")

        hermes_dir = self.home / ".hermes" / "skills" / "hermes-research"
        hermes_dir.mkdir(parents=True)
        (hermes_dir / "SKILL.md").write_text("---\nname: Hermes Research\ndescription: Research helper\n---\nBody", encoding="utf-8")

        claude_only = self.home / ".claude" / "skills" / "claude-only-tip"
        claude_only.mkdir(parents=True)
        (claude_only / "SKILL.md").write_text("---\nname: Claude Tip\ndescription: Unsynced skill\n---\nBody", encoding="utf-8")

        # Pre-existing real directory in ~/.codex/skills/cursor-review must NOT be overwritten
        codex_conflict = self.home / ".codex" / "skills" / "cursor-review"
        codex_conflict.mkdir(parents=True)
        (codex_conflict / "SKILL.md").write_text("---\nname: Local Codex Copy\ndescription: Keep intact\n---\nCustom", encoding="utf-8")

        st, mig0 = self._req("/api/skills/migration")
        self.assertEqual(st, 200)
        self.assertEqual(mig0["migratable_count"], 3)
        self.assertEqual(mig0["external_only_count"], 1)
        src_map = {s["source"]: s for s in mig0["sources"]}
        self.assertIn("cursor", src_map)
        self.assertIn("hermes", src_map)
        self.assertIn("claude", src_map)

        st_m, res = self._req("/api/skills/migrate", {"targets": ["agents", "codex", "claude"]})
        self.assertEqual(st_m, 200)
        self.assertEqual(res["imported_count"], 2)
        self.assertGreaterEqual(res["linked_count"], 4)

        # Original external files remain intact and ~/.agents/skills holds symlinks to them
        agents_cursor = self.home / ".agents" / "skills" / "cursor-review"
        self.assertTrue(agents_cursor.is_symlink())
        self.assertEqual(agents_cursor.resolve(), cursor_dir.resolve())
        self.assertTrue((cursor_dir / "SKILL.md").is_file())

        # Conflicting real directory in ~/.codex/skills/cursor-review was preserved untouched
        self.assertFalse(codex_conflict.is_symlink())
        self.assertIn("Keep intact", (codex_conflict / "SKILL.md").read_text(encoding="utf-8"))

        # Running migration again is idempotent (0 new imports)
        st_m2, res2 = self._req("/api/skills/migrate", {"targets": ["agents", "codex", "claude"]})
        self.assertEqual(st_m2, 200)
        self.assertEqual(res2["imported_count"], 0)


if __name__ == "__main__":
    unittest.main()
