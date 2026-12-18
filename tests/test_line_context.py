"""Tests for per-line project context container (Plan A)."""
import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
import urllib.request

from workbench import agent_core, agents, collab, line_context, uploads
from workbench.server import handler, mutate, snapshot
from workbench.store import Problem, Store, claim, confirm, create_candidate, digest, finish, infer_flow, now, rows


class LineContextTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(self.folder.name)
        self.proj_dir = Path(self.folder.name) / "demo-repo"
        self.proj_dir.mkdir(parents=True)

    def test_validate_root_path_guards_and_canonicalizes(self):
        self.assertEqual(line_context.validate_root_path(""), "")
        self.assertEqual(line_context.validate_root_path(str(self.proj_dir)), str(self.proj_dir.resolve()))
        with self.assertRaises(Problem):
            line_context.validate_root_path(str(self.proj_dir / "missing"))
        for bad in ("/", "/System", "/etc"):
            if Path(bad).exists():
                with self.assertRaises(Problem):
                    line_context.validate_root_path(bad)
        ssh_dir = Path(self.folder.name) / ".ssh"
        ssh_dir.mkdir()
        with self.assertRaises(Problem):
            line_context.validate_root_path(str(ssh_dir))

    def test_detect_git_branch_regular_detached_and_worktree(self):
        self.assertEqual(line_context.detect_git_branch(self.proj_dir), "")
        git_dir = self.proj_dir / ".git"
        git_dir.mkdir()
        (git_dir / "HEAD").write_text("ref: refs/heads/feat/project-ctx\n", encoding="utf-8")
        self.assertEqual(line_context.detect_git_branch(self.proj_dir), "feat/project-ctx")

        (git_dir / "HEAD").write_text("deadbeef1234567890abcdef\n", encoding="utf-8")
        self.assertEqual(line_context.detect_git_branch(self.proj_dir), "deadbee")

        wt_dir = Path(self.folder.name) / "wt-repo"
        wt_dir.mkdir()
        wt_git = Path(self.folder.name) / "wt-gitdir"
        wt_git.mkdir()
        (wt_git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (wt_dir / ".git").write_text(f"gitdir: {wt_git}\n", encoding="utf-8")
        self.assertEqual(line_context.detect_git_branch(wt_dir), "main")

    def test_discover_project_docs_and_budget_truncation(self):
        (self.proj_dir / "AGENTS.md").write_text("A" * 4000, encoding="utf-8")
        (self.proj_dir / "CLAUDE.md").write_text("C" * 3500, encoding="utf-8")
        (self.proj_dir / "README.md").write_text("R" * 2000, encoding="utf-8")

        doc_files, excerpts = line_context.discover_project_docs(self.proj_dir, include_excerpts=True)
        self.assertEqual([d["name"] for d in doc_files], ["AGENTS.md", "CLAUDE.md", "README.md"])
        self.assertTrue(all(len(d["hash"]) == 12 for d in doc_files))
        # AGENTS (3000) + CLAUDE (3000) hits 6000 char budget, README omitted from excerpts
        self.assertEqual([e["name"] for e in excerpts], ["AGENTS.md", "CLAUDE.md"])
        self.assertIn("已按上下文预算截断", excerpts[0]["content"])

    def test_line_apis_and_snapshot_roundtrip(self):
        (self.proj_dir / ".git").mkdir()
        (self.proj_dir / ".git" / "HEAD").write_text("ref: refs/heads/master\n", encoding="utf-8")
        (self.proj_dir / "AGENTS.md").write_text("# 规则\n始终先跑单测。", encoding="utf-8")

        with self.store.tx() as db:
            created = mutate(
                db,
                "/api/line",
                {
                    "root_path": str(self.proj_dir),
                    "git_mode": "serial",
                    "instructions": "改动后运行 unittest",
                    "default_flow": "build",
                    "default_agent": "codex",
                },
            )
            lid = created["id"]
            self.assertEqual(created["context"]["root_name"], "demo-repo")
            self.assertEqual(created["context"]["git_branch"], "master")

            snap = snapshot(db, self.store.root, local_desktop=True)
            matched = next(x for x in snap["lines"] if x["id"] == lid)
            self.assertEqual(matched["name"], "demo-repo")
            self.assertEqual(matched["context"]["default_flow"], "build")
            self.assertEqual(matched["context"]["doc_files"][0]["name"], "AGENTS.md")

            updated = mutate(
                db,
                "/api/line/context",
                {
                    "line": lid,
                    "name": "Demo Repo",
                    "git_mode": "readonly",
                    "auto_docs": False,
                },
            )
            self.assertEqual(updated["context"]["git_mode"], "readonly")
            self.assertFalse(updated["context"]["auto_docs"])
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("tok-ctx"), now() + 3600, "s-ctx", "桌面"))

        # Verify GET /api/line/context/<id> over HTTP with paired session
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        get_req = urllib.request.Request(
            f"{base}/api/line/context/{lid}",
            headers={"Cookie": "apliot=tok-ctx"},
            method="GET",
        )
        with urllib.request.urlopen(get_req) as resp:
            detail = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(detail["line"]["name"], "Demo Repo")
        self.assertEqual(detail["context"]["git_mode"], "readonly")
        self.assertIn("counts", detail)

    def test_claim_and_runner_cwd_for_serial_vs_readonly_and_sandbox(self):
        (self.proj_dir / ".git").mkdir()
        (self.proj_dir / ".git" / "HEAD").write_text("ref: refs/heads/develop\n", encoding="utf-8")
        (self.proj_dir / "AGENTS.md").write_text("项目规范内容", encoding="utf-8")

        with self.store.tx() as db:
            lid = mutate(
                db,
                "/api/line",
                {
                    "name": "CodeProj",
                    "root_path": str(self.proj_dir),
                    "git_mode": "serial",
                    "instructions": "严禁提交密钥",
                },
            )["id"]
            cid = create_candidate(
                db,
                {
                    "line": lid,
                    "title": "检查代码目录",
                    "body": "核对仓库结构并输出结论",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                },
            )
            confirm(db, [{"id": cid, "version": 1}])

        bin_dir = Path(self.folder.name) / "bin"
        bin_dir.mkdir()
        codex_mock = bin_dir / "codex-mock"
        codex_mock.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "args = sys.argv[1:]\n"
            "out_path = Path(args[args.index('-o') + 1])\n"
            "prompt = sys.stdin.read()\n"
            "ctx = json.loads(prompt.splitlines()[-1])\n"
            "info = {\n"
            "  'cwd': os.getcwd(),\n"
            "  'proj_root_env': os.environ.get('APLIOT_PROJECT_ROOT', ''),\n"
            "  'ws_env': os.environ.get('APLIOT_TASK_WORKSPACE', ''),\n"
            "  'branch': (ctx.get('project') or {}).get('git_branch', ''),\n"
            "  'docs': [d['name'] for d in (ctx.get('project') or {}).get('doc_excerpts', [])],\n"
            "}\n"
            "if ctx['phase'] == '验收':\n"
            "  out_path.write_text(json.dumps({'pass': True, 'need_input': False, 'output': json.dumps(info)}))\n"
            "else:\n"
            "  out_path.write_text(json.dumps(info))\n",
            encoding="utf-8",
        )
        codex_mock.chmod(0o755)

        prev_bin = os.environ.get("APLIOT_CODEX_BIN")
        prev_key = os.environ.get("DEEPSEEK_API_KEY")
        os.environ["APLIOT_CODEX_BIN"] = str(codex_mock)
        os.environ.pop("DEEPSEEK_API_KEY", None)
        try:
            self.assertTrue(agents.work_once(self.store, {"codex"}))
            with self.store.tx() as db:
                step0 = rows(db, "SELECT output FROM steps WHERE task=? AND stage=0", (cid,))[0]["output"]
                ev = rows(db, "SELECT body FROM events WHERE task=? AND kind='project_context'", (cid,))
            self.assertEqual(len(ev), 1)
            info = json.loads(step0)
            self.assertEqual(Path(info["cwd"]).resolve(), self.proj_dir.resolve())
            self.assertEqual(Path(info["proj_root_env"]).resolve(), self.proj_dir.resolve())
            self.assertTrue(info["ws_env"])
            self.assertNotEqual(Path(info["ws_env"]).resolve(), self.proj_dir.resolve())
            self.assertEqual(info["branch"], "develop")
            self.assertEqual(info["docs"], ["AGENTS.md"])

            # Verify readonly / sandbox prompts keep cwd isolated
            with self.store.tx() as db:
                mutate(db, "/api/line/context", {"line": lid, "git_mode": "readonly"})
                cid2 = create_candidate(
                    db,
                    {"line": lid, "title": "只读分析", "body": "只读分析", "flow": "brief", "agent": "codex", "reviewer": "codex"},
                )
                confirm(db, [{"id": cid2, "version": 1}])
                job2 = claim(db, {"codex"})
            prompt_ro = agents._build_prompt({**job2, "workspace_dir": str(Path(self.folder.name) / "ws2")}, True, False, [])
            self.assertIn("只读参考", prompt_ro)
            prompt_sb = agents._build_prompt({**job2, "workspace_dir": str(Path(self.folder.name) / "ws2")}, False, False, [])
            self.assertIn("沙盒隔离", prompt_sb)
        finally:
            if prev_bin is None:
                os.environ.pop("APLIOT_CODEX_BIN", None)
            else:
                os.environ["APLIOT_CODEX_BIN"] = prev_bin
            if prev_key is not None:
                os.environ["DEEPSEEK_API_KEY"] = prev_key

    def test_serial_mode_triggers_collab_sequence_conflict_and_agent_prompt_includes_context(self):
        (self.proj_dir / ".git").mkdir()
        (self.proj_dir / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (self.proj_dir / "AGENTS.md").write_text("代码规范：使用 Python 类型标注。", encoding="utf-8")

        with self.store.tx() as db:
            lid = mutate(
                db,
                "/api/line",
                {
                    "name": "SerialRepo",
                    "root_path": str(self.proj_dir),
                    "git_mode": "serial",
                    "instructions": "发布前核对测试",
                },
            )["id"]
            c1 = create_candidate(
                db,
                {"line": lid, "title": "重构模块 A", "body": "更新支付接口", "flow": "build", "agent": "codex", "reviewer": "codex"},
            )
            confirm(db, [{"id": c1, "version": 1}])
            route_serial = collab.analyze_routing(db, lid, "新增模块 B", "补充新接口", flow="build")
            self.assertEqual(route_serial["decision"], "sequence_conflict")
            self.assertIn("同项目目录串行保护", route_serial["conflicts"])

            mutate(db, "/api/line/context", {"line": lid, "git_mode": "direct"})
            route_direct = collab.analyze_routing(db, lid, "新增模块 B", "补充新接口", flow="build")
            self.assertNotIn("同项目目录串行保护", route_direct.get("conflicts") or [])

        sys_prompt = agent_core._system_prompt(self.store, lid)
        self.assertIn("SerialRepo", sys_prompt)
        self.assertIn(str(self.proj_dir.resolve()), sys_prompt)
        self.assertIn("分支 main", sys_prompt)
        self.assertIn("发布前核对测试", sys_prompt)
        self.assertIn("使用 Python 类型标注", sys_prompt)

    def test_auto_flow_inference_across_candidate_and_route_preview(self):
        self.assertEqual(infer_flow("修 bug", "修复 static/app.js 的事件绑定"), "build")
        self.assertEqual(infer_flow("竞品调研", "分析三款同类产品优缺点"), "research")
        self.assertEqual(infer_flow("留存原文", "请原文归档这段会议纪要"), "archive")
        self.assertEqual(infer_flow("周会纪要", "整理今天同步结论"), "brief")
        self.assertEqual(infer_flow("周会纪要", "整理今天同步结论", agent="local"), "archive")
        # Lightweight pings / greetings / simple Q&A infer 'quick' unless upgraded by cues/attachments/CU
        self.assertEqual(infer_flow("test1", "test1"), "quick")
        self.assertEqual(infer_flow("你好", "你好"), "quick")
        self.assertEqual(infer_flow("123", "123"), "quick")
        self.assertEqual(infer_flow("ping", "ping"), "quick")
        self.assertEqual(infer_flow("你是谁", "你是谁？"), "quick")
        self.assertEqual(infer_flow("看看网站", "看看 https://example.com 是干嘛的"), "brief")
        self.assertEqual(infer_flow("test1", "test1", has_attachments=True), "brief")
        self.assertEqual(infer_flow("test1", "test1", exec_mode="computer_use"), "brief")
        # Read-only Wiki/docs/inventory queries & appended system context footers must NOT trigger 4-stage 'build'
        self.assertEqual(
            infer_flow(
                "@PixRipple Wiki 看看今年做了哪些需求",
                "@PixRipple Wiki 看看今年做了哪些需求\n\n---\n延续参考对话：接入知识库\n前序上下文：已检测到 lark-cli，只读",
            ),
            "brief",
        )
        self.assertEqual(infer_flow("盘点前端需求", "@产品规范库 梳理一下今年前端和 API 做了哪些需求"), "brief")
        self.assertEqual(infer_flow("竞品 API 调研", "调研对比几家竞品的 API 文档与定价"), "research")
        self.assertEqual(infer_flow("修样式", "把按钮样式改一下，对齐顶部栏"), "build")
        self.assertEqual(infer_flow("看看报错并修复", "看看 static/app.js 为什么报错，帮我修复"), "build")

        with self.store.tx() as db:
            lid = mutate(
                db,
                "/api/line",
                {"name": "AutoProj", "root_path": str(self.proj_dir), "git_mode": "serial"},
            )["id"]
            # Code filename + bound project root infers 'build' even with flow='auto'
            res = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": lid,
                    "title": "排查 main.py 报错",
                    "body": "检查 main.py 报错原因",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "req-auto-build-1",
                },
            )
            row = rows(db, "SELECT flow, criteria FROM candidates WHERE id=?", (res["id"],))[0]
            self.assertEqual(row["flow"], "build")
            self.assertIn("构建验证", row["criteria"])

            # Route preview with flow='auto' infers 'build' and triggers serial conflict
            preview = mutate(
                db,
                "/api/collab/route-preview",
                {"line": lid, "title": "修改 server.py 接口", "body": "实现新 API 接口", "flow": "auto"},
            )
            self.assertEqual(preview["decision"], "sequence_conflict")
            self.assertIn("同项目目录串行保护", preview["conflicts"])

    def test_annotated_ui_feedback_requires_implementation_and_review(self):
        message = "这个有点多余，不需要吧"
        self.assertEqual(infer_flow(message, message), "brief")
        for feedback in ("顶栏的下一件按钮有点多余", "鼠标放这里的时候老闪呢？"):
            self.assertEqual(infer_flow(feedback, feedback), "build")
        self.assertEqual(
            infer_flow(message, message + "\n\n---\n当前聚焦上下文：上一个事项", has_attachments=True), "build",
        )
        advice = "先只评估怎么修复顶栏按钮多余的问题"
        self.assertNotEqual(infer_flow(advice, advice, has_attachments=True), "build")

        with self.store.tx() as db:
            image = uploads.save_upload_bytes(
                db, self.store.root, "personal",
                base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="),
                "feedback.png",
            )
            task_id = mutate(db, "/api/candidate/run", {
                "line": "personal", "title": message, "body": message, "flow": "auto",
                "agent": "codex", "reviewer": "claude", "attachments": [image["id"]],
                "request_id": "annotated-ui-feedback",
            })["id"]
            self.assertEqual(db.execute("SELECT flow FROM candidates WHERE id=?", (task_id,)).fetchone()[0], "build")
            job = claim(db, {"codex", "claude"})
            self.assertEqual((job["id"], job["phase"], job["runner"]), (task_id, "研发与实现", "codex"))
            self.assertIn("实际修改并执行相关检查", agents._build_prompt(job, True, False, []))
            finish(db, job, {"output": "可以去掉顶部的下一件"})
            review = claim(db, {"codex", "claude"})
            self.assertEqual((review["phase"], review["runner"]), ("独立验收", "claude"))
            self.assertIn("只返回建议", agents._build_prompt(review, True, True, []))
            finish(db, review, {"pass": False, "output": "未发现实际修改"})
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (task_id,)).fetchone()[0], "queued")
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE task=? AND kind='delivered'", (task_id,)).fetchone()[0], 0)

    def test_zero_config_defaults_path_detection_and_external_import_delete(self):
        # Default context uses 'direct' concurrency and managed dir under store.root.
        with self.store.tx() as db:
            lid = mutate(db, "/api/line", {"name": "ZeroCfg"})["id"]
            ctx = line_context.get_line_context(db, lid, store_root=self.store.root)
            self.assertEqual(ctx["git_mode"], "direct")
            self.assertTrue(ctx["is_managed_root"])
            self.assertTrue(ctx["managed_root_path"].endswith(f"/projects/{lid}"))
            mdir = line_context.managed_project_dir(self.store.root, lid, create=True)
            self.assertTrue(mdir.is_dir())

        # Ad-hoc path detection from session/task text.
        mention = line_context.detect_mentioned_project_path(f"请帮我检查 `{self.proj_dir}` 里的配置文件")
        self.assertEqual(mention, str(self.proj_dir.resolve()))
        self.assertEqual(line_context.detect_mentioned_project_path("去看看 /System 吧"), "")

        # Discover projects across synthetic Claude, Codex, and Antigravity metadata.
        fake_home_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(fake_home_tmp.cleanup)
        fake_home = Path(fake_home_tmp.name) / "fake_home"
        fake_home.mkdir()
        (fake_home / "Downloads").mkdir()
        proj_a = fake_home / "code" / "alpha-app"
        proj_b = fake_home / "code" / "beta-tool"
        proj_a.mkdir(parents=True)
        proj_b.mkdir(parents=True)
        (proj_a / ".git").mkdir()
        (proj_a / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        (proj_a / "AGENTS.md").write_text("# Alpha\n", encoding="utf-8")

        (fake_home / ".claude.json").write_text(
            json.dumps({"projects": {str(fake_home): {}, str(proj_a): {}, str(proj_b): {}}}),
            encoding="utf-8",
        )
        (fake_home / ".codex").mkdir()
        (fake_home / ".codex" / ".codex-global-state.json").write_text(
            json.dumps({
                "local-projects": {
                    "id1": {"name": "Alpha Custom", "rootPaths": [str(proj_a)], "updatedAt": 1787023485706},
                    "id2": {"name": "Dl", "rootPaths": [str(fake_home / "Downloads")]},
                },
            }),
            encoding="utf-8",
        )
        agy_dir = fake_home / ".gemini" / "antigravity"
        agy_dir.mkdir(parents=True)
        import sqlite3
        con = sqlite3.connect(agy_dir / "conversation_summaries.db")
        con.execute("CREATE TABLE conversation_summaries(conversation_id text, workspace_uris text, last_modified_time text)")
        con.execute(
            "INSERT INTO conversation_summaries VALUES(?,?,?)",
            ("c1", json.dumps([f"file://{proj_a}"]), "2026-11-29 10:00:00"),
        )
        con.commit()
        con.close()

        with self.store.tx() as db:
            found = line_context.discover_external_projects(db, store_root=self.store.root, home_dir=fake_home)
            by_path = {it["root_path"]: it for it in found}
            self.assertNotIn(str(fake_home.resolve()), by_path)
            self.assertNotIn(str((fake_home / "Downloads").resolve()), by_path)
            self.assertIn(str(proj_a.resolve()), by_path)
            self.assertIn(str(proj_b.resolve()), by_path)
            pa = by_path[str(proj_a.resolve())]
            self.assertEqual(pa["name"], "Alpha Custom")
            self.assertEqual(pa["sources"], ["antigravity", "codex", "claude"])
            self.assertEqual(pa["git_branch"], "main")
            self.assertEqual(pa["doc_count"], 1)

            imp = line_context.import_external_projects(db, [{"root_path": str(proj_a), "name": "Alpha Custom"}])
            self.assertEqual(len(imp["imported"]), 1)
            imp_id = imp["imported"][0]["id"]
            # Re-importing the same directory is idempotent (skipped).
            imp2 = line_context.import_external_projects(db, [{"root_path": str(proj_a), "name": "Alpha Custom"}])
            self.assertEqual(len(imp2["imported"]), 0)
            self.assertEqual(len(imp2["skipped"]), 1)

            # Delete custom project cleanly; reject deleting personal.
            with self.assertRaises(Problem):
                line_context.delete_line(db, "personal")
            del_res = line_context.delete_line(db, imp_id)
            self.assertTrue(del_res["ok"])
            self.assertIsNone(db.execute("SELECT id FROM lines WHERE id=?", (imp_id,)).fetchone())

    def test_discover_external_projects_antigravity_recency_and_limit(self):
        import sqlite3
        from workbench import line_context

        fake_home_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(fake_home_tmp.cleanup)
        fake_home = Path(fake_home_tmp.name) / "fake_home"
        fake_home.mkdir()

        agy_newest = fake_home / "code" / "agy-newest"
        agy_bad_ts = fake_home / "code" / "agy-bad-ts"
        codex_older = fake_home / "code" / "codex-older"
        multi_nots = fake_home / "code" / "multi-nots"
        imported_proj = fake_home / "code" / "already-imported"
        cfg_projects = [fake_home / "code" / f"codex-cfg-{i:02d}" for i in range(35)]
        for p in [agy_newest, agy_bad_ts, codex_older, multi_nots, imported_proj, *cfg_projects]:
            p.mkdir(parents=True)

        agy_dir = fake_home / ".gemini" / "antigravity"
        agy_dir.mkdir(parents=True)
        con = sqlite3.connect(agy_dir / "conversation_summaries.db")
        con.execute("CREATE TABLE conversation_summaries(conversation_id text, workspace_uris text, last_modified_time text)")
        con.execute(
            "INSERT INTO conversation_summaries VALUES(?,?,?)",
            ("c_new", json.dumps([f"file://{agy_newest}"]), "2026-12-18 06:48:45.60244+00:00"),
        )
        con.execute(
            "INSERT INTO conversation_summaries VALUES(?,?,?)",
            ("c_bad", json.dumps([f"file://{agy_bad_ts}"]), "not-a-timestamp"),
        )
        con.execute(
            "INSERT INTO conversation_summaries VALUES(?,?,?)",
            ("c_imp", json.dumps([f"file://{imported_proj}"]), "2026-12-19 00:00:00+00:00"),
        )
        con.commit()
        con.close()

        (fake_home / ".codex").mkdir()
        (fake_home / ".codex" / ".codex-global-state.json").write_text(
            json.dumps({
                "local-projects": {
                    "id_old": {"name": "codex-older", "rootPaths": [str(codex_older)], "updatedAt": 1760000000000},
                },
            }),
            encoding="utf-8",
        )
        toml_lines = ["[projects]"]
        for p in [multi_nots, *cfg_projects]:
            toml_lines.append(f'"{p}" = {{ trust_level = "trusted" }}')
        (fake_home / ".codex" / "config.toml").write_text("\n".join(toml_lines) + "\n", encoding="utf-8")

        (fake_home / ".claude.json").write_text(
            json.dumps({"projects": {str(multi_nots): {}, str(imported_proj): {}}}),
            encoding="utf-8",
        )

        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id, name) VALUES('imp_line', 'ImportedProj')")
            db.execute(
                "INSERT INTO line_contexts(line, root_path, git_mode, instructions, auto_docs, updated) "
                "VALUES('imp_line', ?, 'direct', '', 1, 1)",
                (str(imported_proj.resolve()),),
            )
            found = line_context.discover_external_projects(db, store_root=self.store.root, home_dir=fake_home)

        self.assertGreater(len(found), 30)
        paths = [it["root_path"] for it in found]
        self.assertEqual(paths[0], str(agy_newest.resolve()))
        self.assertLess(paths.index(str(codex_older.resolve())), paths.index(str(multi_nots.resolve())))
        self.assertLess(paths.index(str(multi_nots.resolve())), paths.index(str(cfg_projects[0].resolve())))
        self.assertIn(str(agy_bad_ts.resolve()), paths)
        self.assertLess(paths.index(str(codex_older.resolve())), paths.index(str(agy_bad_ts.resolve())))
        self.assertEqual(paths[-1], str(imported_proj.resolve()))
        self.assertTrue(found[-1]["already_imported"])

    def test_delete_item_and_force_delete_line_with_active_and_fk_rows(self):
        from workbench import store, agent_core
        with self.store.tx() as db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("INSERT INTO lines(id, name) VALUES('proj1', 'ProjOne')")
            db.execute("INSERT INTO workflows(id, line, name, instructions, criteria, flow, agent, reviewer, request_key) VALUES('wf1', 'proj1', 'WF', 'do', 'ok', 'brief', 'auto', 'auto', 'rk1')")
            c1 = store.create_candidate(db, {
                "line": "proj1", "title": "Running Task", "body": "Run now",
                "flow": "brief", "criteria": "ok", "agent": "codex", "reviewer": "codex",
            })
            store.confirm(db, [{"id": c1, "version": 1}])
            tid1 = c1
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid1,))
            db.execute("UPDATE workflows SET origin=? WHERE id='wf1'", (tid1,))
            db.execute("INSERT INTO steps VALUES(?, 0, 'step0', 'codex', 1)", (tid1,))
            db.execute("INSERT INTO events(task, kind, body, created) VALUES(?, 'note', 'ev', 1)", (tid1,))
            db.execute("INSERT INTO notes VALUES('n1', 'proj1', ?, 'note body', 1)", (tid1,))
            db.execute("INSERT INTO refs VALUES(?, 'n1')", (tid1,))
            db.execute("INSERT INTO tips VALUES('tip1', 'proj1', 'brief', ?, 'adv', 'trial', 1)", (tid1,))
            db.execute("INSERT INTO trials VALUES(?, 'tip1', 1)", (tid1,))
            db.execute("INSERT INTO meta VALUES(?, 'full')", (f"task_mode:{tid1}",))
            db.execute("INSERT INTO meta VALUES(?, '1')", (f"archive:task:{tid1}",))
            db.execute(
                "INSERT INTO task_artifacts(id,task,line,rel_path,name,mime,kind,size,sha256,stage,round,created,updated) "
                "VALUES('art1',?,'proj1','out.txt','out.txt','text/plain','text',4,?,0,1,1,1)",
                (tid1, "ab" * 32),
            )

            # Delete running task -> cascades FK rows, keeps workflow intact with origin=NULL.
            del_t = store.delete_item(db, "task", tid1)
            self.assertTrue(del_t["ok"])
            self.assertTrue(del_t["was_active"])
            self.assertEqual(del_t["stopped_task_ids"], [tid1])
            self.assertIsNone(db.execute("SELECT id FROM tasks WHERE id=?", (tid1,)).fetchone())
            self.assertIsNone(db.execute("SELECT id FROM candidates WHERE id=?", (tid1,)).fetchone())
            self.assertIsNone(db.execute("SELECT origin FROM workflows WHERE id='wf1'").fetchone()[0])

            # Delete candidate & chat thread.
            c2 = store.create_candidate(db, {
                "line": "proj1", "title": "Pending Cand", "body": "Pend",
                "flow": "brief", "criteria": "ok", "agent": "codex", "reviewer": "codex",
            })
            del_c = store.delete_item(db, "candidate", c2)
            self.assertTrue(del_c["ok"])
            self.assertIsNone(db.execute("SELECT id FROM candidates WHERE id=?", (c2,)).fetchone())

            th = agent_core.create_thread(db, line="proj1", title="Chat 1", include_briefing=False)
            db.execute("INSERT INTO agent_messages VALUES('m1', ?, 'user', 'hi', '', '', '[]', '[]', 1)", (th["id"],))
            del_th = store.delete_item(db, "thread", th["id"])
            self.assertTrue(del_th["ok"])
            self.assertIsNone(db.execute("SELECT id FROM agent_threads WHERE id=?", (th["id"],)).fetchone())

            # Create another running task + thread in proj1 and force-delete the whole project.
            c3 = store.create_candidate(db, {
                "line": "proj1", "title": "Active Proj Task", "body": "Run",
                "flow": "brief", "criteria": "ok", "agent": "codex", "reviewer": "codex",
            })
            store.confirm(db, [{"id": c3, "version": 1}])
            tid3 = c3
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid3,))
            db.execute("INSERT INTO meta VALUES(?, 'full')", (f"task_mode:{tid3}",))
            db.execute("INSERT INTO meta VALUES(?, '1')", (f"ack:task:{tid3}",))
            db.execute("INSERT INTO meta VALUES(?, '1')", (f"archive:task:{tid3}",))
            agent_core.create_thread(db, line="proj1", title="Chat 2", include_briefing=False)
            with self.assertRaises(Problem):
                line_context.delete_line(db, "proj1", force=False)
            del_proj = line_context.delete_line(db, "proj1", force=True)
            self.assertTrue(del_proj["ok"])
            self.assertEqual(del_proj["stopped_task_ids"], [tid3])
            self.assertIsNone(db.execute("SELECT id FROM lines WHERE id='proj1'").fetchone())
            self.assertIsNone(db.execute("SELECT id FROM tasks WHERE id=?", (tid3,)).fetchone())

    def test_workspace_tree_and_safe_file_preview(self):
        with tempfile.TemporaryDirectory() as proj_dir:
            root = Path(proj_dir)
            (root / "docs").mkdir()
            (root / "docs" / "工程记录.md").write_text("# 标题\n\n- 条目 1\n", encoding="utf-8")
            (root / "static").mkdir()
            (root / "static" / "app.js").write_text("console.log('ok');\n", encoding="utf-8")
            (root / "__pycache__").mkdir()
            (root / "__pycache__" / "x.pyc").write_bytes(b"123")
            (root / ".env").write_text("SECRET=123\n", encoding="utf-8")
            (root / "README.md").write_text("# Root\n", encoding="utf-8")

            with self.store.tx() as db:
                line_context.save_line_context(db, {"line": "personal", "root_path": str(root)})

                root_tree = line_context.list_line_tree(db, "personal", "")
                names = [e["name"] for e in root_tree["entries"]]
                # Directories sorted first, __pycache__ ignored
                self.assertEqual(names[:2], ["docs", "static"])
                self.assertIn("README.md", names)
                self.assertNotIn("__pycache__", names)

                docs_tree = line_context.list_line_tree(db, "personal", "docs")
                self.assertEqual([e["path"] for e in docs_tree["entries"]], ["docs/工程记录.md"])

                # Path traversal blocked
                with self.assertRaises(Problem):
                    line_context.list_line_tree(db, "personal", "../etc")
                with self.assertRaises(Problem):
                    line_context.preview_line_file(db, "personal", "../secret.txt")

                # Secret file preview & raw download blocked
                with self.assertRaises(Problem):
                    line_context.preview_line_file(db, "personal", ".env")
                with self.assertRaises(Problem):
                    line_context.load_line_file_raw(db, "personal", ".env")

                # Markdown preview works cleanly
                md_prev = line_context.preview_line_file(db, "personal", "docs/工程记录.md")
                self.assertEqual(md_prev["kind"], "markdown")
                self.assertIn("# 标题", md_prev["content"])
                self.assertTrue(md_prev["meta"]["is_workspace_file"])
                self.assertEqual(md_prev["start_line"], 1)

                # Absolute path and file:// URL inside root resolve safely; outside root blocked
                abs_prev = line_context.preview_line_file(
                    db, "personal", f"file://{(root / 'static' / 'app.js').resolve()}"
                )
                self.assertEqual(abs_prev["meta"]["rel_path"], "static/app.js")
                self.assertIn("console.log", abs_prev["content"])
                with self.assertRaises(Problem):
                    line_context.preview_line_file(db, "personal", "file:///etc/hosts")

                # Large file (> 128 KB) line-range windowing lands directly on target lines
                big_lines = [f"line_{i:04d} = {i}  # {'x' * 50}\n" for i in range(1, 3201)]
                (root / "static" / "big_server.py").write_text("".join(big_lines), encoding="utf-8")
                win = line_context.preview_line_file(
                    db, "personal", "static/big_server.py", line_start=2922, line_end=2929
                )
                self.assertTrue(win["windowed"])
                self.assertTrue(win["truncated"])
                self.assertLessEqual(win["start_line"], 2922)
                self.assertGreaterEqual(win["end_line"], 2929)
                self.assertEqual(win["focus_start"], 2922)
                self.assertEqual(win["focus_end"], 2929)
                self.assertEqual(win["total_lines"], 3200)
                self.assertIn("line_2922 = 2922", win["content"])
                self.assertIn("line_2929 = 2929", win["content"])

    def test_open_line_local_entry_validates_whitelist_and_boundaries(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            xcode_dir = root / "ios" / "VeecoMobile" / "VeecoMobile.xcodeproj"
            xcode_dir.mkdir(parents=True)
            (xcode_dir / "project.pbxproj").write_text("// !$*UTF8*$!\n", encoding="utf-8")
            cmd_file = root / "打开iOS工程.command"
            cmd_file.write_text("#!/bin/zsh\nopen ios/VeecoMobile/VeecoMobile.xcodeproj\n", encoding="utf-8")
            (root / ".env").write_text("SECRET=1\n", encoding="utf-8")
            (root / "notes.txt").write_text("hello\n", encoding="utf-8")

            with self.store.tx() as db:
                line_context.save_line_context(db, {"line": "personal", "root_path": str(root)})

                launched = []

                def fake_popen(cmd, **kwargs):
                    launched.append(cmd)
                    return object()

                with patch("subprocess.Popen", side_effect=fake_popen), \
                     patch("shutil.which", return_value="/usr/bin/xdg-open"):
                    res1 = line_context.open_line_local_entry(
                        db, "personal", "ios/VeecoMobile/VeecoMobile.xcodeproj"
                    )
                    self.assertTrue(res1["ok"])
                    self.assertEqual(res1["name"], "VeecoMobile.xcodeproj")
                    self.assertEqual(res1["mode"], "open")

                    # Inferred line via file:// URL without explicit line id
                    res2 = line_context.open_line_local_entry(
                        db, "", f"file://{cmd_file.resolve()}"
                    )
                    self.assertTrue(res2["ok"])
                    self.assertEqual(res2["line"], "personal")
                    self.assertEqual(res2["name"], "打开iOS工程.command")

                    # Reveal directory allowed when reveal=True
                    res3 = line_context.open_line_local_entry(
                        db, "personal", "ios/VeecoMobile", reveal=True
                    )
                    self.assertTrue(res3["ok"])
                    self.assertEqual(res3["mode"], "reveal")

                    # Non-whitelisted file rejected for direct open
                    with self.assertRaises(Problem):
                        line_context.open_line_local_entry(db, "personal", "notes.txt")

                    # Secret file rejected even for reveal
                    with self.assertRaises(Problem):
                        line_context.open_line_local_entry(db, "personal", ".env", reveal=True)

                    # Path traversal & outside root rejected
                    with self.assertRaises(Problem):
                        line_context.open_line_local_entry(db, "personal", "../etc/hosts")
                    with self.assertRaises(Problem):
                        line_context.open_line_local_entry(db, "personal", "file:///Applications/Safari.app")

                self.assertEqual(len(launched), 3)

    def test_project_default_model_params_and_isolation(self):
        from workbench.server import get_ui_prefs, mobile_snapshot, set_ui_prefs
        from workbench.store import get_last_exec_global, line_last_exec_map, save_line_last_exec

        with self.store.tx() as db:
            proj_a = mutate(
                db,
                "/api/line",
                {
                    "name": "ProjAlpha",
                    "default_agent": "codex",
                    "default_model_params": {"model": "gpt-5.4", "effort": "high", "speed": "fast"},
                },
            )
            proj_b = mutate(db, "/api/line", {"name": "ProjBeta"})
            lid_a = proj_a["id"]
            lid_b = proj_b["id"]

            self.assertEqual(proj_a["context"]["default_agent"], "codex")
            self.assertEqual(
                proj_a["context"]["default_model_params"],
                {"model": "gpt-5.4", "effort": "high", "speed": "fast"},
            )
            self.assertEqual(line_context.get_line_context(db, lid_b)["default_agent"], "")
            self.assertEqual(line_context.get_line_context(db, lid_b)["default_model_params"], {})

            # Desktop & mobile snapshots expose both default_agent and default_model_params
            snap = snapshot(db, self.store.root, local_desktop=True)
            row_a = next(x for x in snap["lines"] if x["id"] == lid_a)
            self.assertEqual(row_a["context"]["default_agent"], "codex")
            self.assertEqual(row_a["context"]["default_model_params"]["model"], "gpt-5.4")

            mob = mobile_snapshot(db, self.store.root)
            mob_a = next(x for x in mob["lines"] if x["id"] == lid_a)
            self.assertEqual(mob_a["default_agent"], "codex")
            self.assertEqual(mob_a["default_model_params"]["effort"], "high")

            # Seed global preference explicitly
            set_ui_prefs(db, {"preferred_exec_agent": "antigravity", "line": ""})
            self.assertEqual(get_ui_prefs(db)["preferred_exec_agent"], "antigravity")
            self.assertEqual((get_last_exec_global(db) or {}).get("agent"), "antigravity")

            # Project-scoped switch in unconfigured ProjBeta writes ONLY line_last_exec[lid_b], NOT global
            set_ui_prefs(
                db,
                {
                    "line": lid_b,
                    "line_exec_agent": "claude",
                    "line_exec_params": {"model": "claude-opus-4-6", "effort": "max"},
                },
            )
            self.assertEqual(get_ui_prefs(db)["preferred_exec_agent"], "antigravity")
            self.assertEqual((get_last_exec_global(db) or {}).get("agent"), "antigravity")
            lmap = line_last_exec_map(db)
            self.assertEqual(lmap[lid_b]["agent"], "claude")
            self.assertEqual(lmap[lid_b]["model_params"], {"model": "claude-opus-4-6", "effort": "max"})

            # Temporary switch / run in pinned ProjAlpha is skipped when skip_if_project_default=True
            res_skip = save_line_last_exec(
                db,
                lid_a,
                "claude",
                {"model": "claude-sonnet-4-6"},
                skip_if_project_default=True,
            )
            self.assertIsNone(res_skip)
            self.assertNotIn(lid_a, line_last_exec_map(db))
            self.assertEqual((get_last_exec_global(db) or {}).get("agent"), "antigravity")

            # Changing default_agent to another engine without params clears stale params
            upd = mutate(db, "/api/line/context", {"line": lid_a, "default_agent": "claude"})
            self.assertEqual(upd["context"]["default_agent"], "claude")
            self.assertEqual(upd["context"]["default_model_params"], {})

            # Clearing default_agent via 'none' resets both fields
            cleared = mutate(db, "/api/line/context", {"line": lid_a, "default_agent": "none"})
            self.assertEqual(cleared["context"]["default_agent"], "")
            self.assertEqual(cleared["context"]["default_model_params"], {})

    def test_inspect_and_checkout_git_repo_and_http_api(self):
        import subprocess
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from workbench.server import handler

        def git(*args, cwd=None):
            res = subprocess.run(
                ["git", *args],
                cwd=str(cwd or self.proj_dir),
                capture_output=True,
                text=True,
                check=True,
            )
            return res.stdout.strip()

        # Non-git directory returns is_git=False safely
        non_git = line_context.inspect_git_repo(self.proj_dir)
        self.assertFalse(non_git["is_git"])
        self.assertEqual(non_git["branch"], "")

        # Initialize real git repo with multiple branches and a linked worktree
        git("init", "-b", "main")
        git("config", "user.name", "Test User")
        git("config", "user.email", "test@example.com")
        (self.proj_dir / "README.md").write_text("# Demo\n", encoding="utf-8")
        git("add", "README.md")
        git("commit", "-m", "initial")
        git("checkout", "-b", "dev/pc")
        (self.proj_dir / "app.txt").write_text("v1\n", encoding="utf-8")
        git("add", "app.txt")
        git("commit", "-m", "add app")

        wt_dir = self.proj_dir.parent / "wt-other"
        git("worktree", "add", "-b", "feat/wt-locked", str(wt_dir))

        # Clean inspect
        clean_info = line_context.inspect_git_repo(self.proj_dir, include_branches=True)
        self.assertTrue(clean_info["is_git"])
        self.assertEqual(clean_info["branch"], "dev/pc")
        self.assertFalse(clean_info["dirty"])
        self.assertEqual(clean_info["dirty_count"], 0)
        by_name = {b["name"]: b for b in clean_info["branches"]}
        self.assertIn("dev/pc", by_name)
        self.assertIn("main", by_name)
        self.assertIn("feat/wt-locked", by_name)
        self.assertTrue(by_name["dev/pc"]["current"])
        self.assertEqual(by_name["dev/pc"]["other_worktree"], "")
        self.assertEqual(by_name["feat/wt-locked"]["other_worktree"], "wt-other")

        # Dirty working tree (unstaged + untracked + staged)
        (self.proj_dir / "app.txt").write_text("v2\nline2\n", encoding="utf-8")
        (self.proj_dir / "new.txt").write_text("untracked\nline2\n", encoding="utf-8")
        (self.proj_dir / "staged.txt").write_text("staged\n", encoding="utf-8")
        git("add", "staged.txt")
        dirty_info = line_context.inspect_git_repo(self.proj_dir, include_branches=False)
        self.assertTrue(dirty_info["dirty"])
        self.assertEqual(dirty_info["dirty_count"], 3)
        self.assertEqual(dirty_info["staged_count"], 1)
        self.assertEqual(dirty_info["unstaged_count"], 1)
        self.assertEqual(dirty_info["untracked_count"], 1)
        self.assertEqual(dirty_info["diff_files"], 3)
        self.assertEqual(dirty_info["diff_added"], 5)
        self.assertEqual(dirty_info["diff_removed"], 1)

        # Clean back up before checkout tests
        git("reset", "HEAD", "staged.txt")
        (self.proj_dir / "staged.txt").unlink()
        (self.proj_dir / "new.txt").unlink()
        git("checkout", "--", "app.txt")

        # Validation rejects dangerous / invalid branch names
        for bad in ("", "--help", "a..b", "bad name", "foo.lock", "a@{b}"):
            with self.assertRaises(Problem):
                line_context.checkout_git_branch(self.proj_dir, bad, create=True)

        # Bind project and verify HTTP API endpoints (/api/line/git & /api/line/git/checkout)
        from workbench.store import digest, now
        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-git"), now() + 300))
            created = mutate(db, "/api/line", {
                "name": "GitDemo",
                "root_path": str(self.proj_dir),
                "git_mode": "direct",
            })
            lid = created["id"]

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, "desk-git"))
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            # Pair cookie via /api/pair
            pair_req = urllib.request.Request(
                base + "/api/pair",
                data=json.dumps({"code": "desk-git", "name": "test"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with urllib.request.urlopen(pair_req) as r:
                cookie = r.headers.get("Set-Cookie", "").split(";", 1)[0]

            def req_json(path_str, body=None):
                hdrs = {"Cookie": cookie, "Origin": base}
                payload = None
                method = "GET"
                if body is not None:
                    method = "POST"
                    payload = json.dumps(body).encode("utf-8")
                    hdrs["Content-Type"] = "application/json"
                r = urllib.request.Request(base + path_str, data=payload, headers=hdrs, method=method)
                with urllib.request.urlopen(r) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            g1 = req_json(f"/api/line/git?line={lid}&branches=1")
            self.assertTrue(g1["ok"])
            self.assertTrue(g1["is_git"])
            self.assertEqual(g1["branch"], "dev/pc")
            self.assertFalse(g1["dirty"])
            self.assertEqual(g1["diff_files"], 0)

            # Working-tree diff endpoint on dirty repo returns structured review files
            (self.proj_dir / "app.txt").write_text("v2\nextra\n", encoding="utf-8")
            (self.proj_dir / "added_note.txt").write_text("hello\nworld\n", encoding="utf-8")
            g_dirty = req_json(f"/api/line/git?line={lid}&branches=0")
            self.assertTrue(g_dirty["dirty"])
            self.assertEqual(g_dirty["diff_files"], 2)
            self.assertEqual(g_dirty["diff_added"], 4)
            self.assertEqual(g_dirty["diff_removed"], 1)

            diff_rev = req_json(f"/api/line/git/diff?line={lid}")
            self.assertTrue(diff_rev["ok"])
            self.assertEqual(diff_rev["scope"], "working_tree")
            self.assertEqual(diff_rev["branch"], "dev/pc")
            self.assertEqual(diff_rev["files_count"], 2)
            self.assertEqual(diff_rev["added"], 4)
            self.assertEqual(diff_rev["removed"], 1)
            self.assertEqual({f["path"] for f in diff_rev["files"]}, {"app.txt", "added_note.txt"})
            # Clean before checkout assertions
            (self.proj_dir / "added_note.txt").unlink()
            git("checkout", "--", "app.txt")

            # Create & switch branch via API
            sw1 = req_json("/api/line/git/checkout", {"line": lid, "branch": "feat/new-ui", "create": True})
            self.assertTrue(sw1["ok"])
            self.assertEqual(sw1["branch"], "feat/new-ui")
            self.assertEqual(sw1["context"]["git_branch"], "feat/new-ui")

            # Switch back to dev/pc via API
            sw2 = req_json("/api/line/git/checkout", {"line": lid, "branch": "dev/pc", "create": False})
            self.assertTrue(sw2["ok"])
            self.assertEqual(sw2["branch"], "dev/pc")

            # Readonly project blocks checkout with HTTP 403
            with self.store.tx() as db:
                mutate(db, "/api/line/context", {"line": lid, "root_path": str(self.proj_dir), "git_mode": "readonly"})
            with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                req_json("/api/line/git/checkout", {"line": lid, "branch": "main", "create": False})
            self.assertEqual(ctx_err.exception.code, 403)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_nested_worktrees_discovery_inspect_diff_and_checkout(self):
        import subprocess
        import time

        ws_dir = Path(self.folder.name) / "multi-ws"
        ws_dir.mkdir(parents=True)

        def git_at(cwd: Path, *args: str):
            subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True)

        # Unborn container root (0 commits, like multi-repo worktree workspaces)
        git_at(ws_dir, "init", "-b", "master")

        # Create a real base repo outside and attach worktrees inside ws_dir/worktrees/
        base_repo = Path(self.folder.name) / "origin-web"
        base_repo.mkdir()
        git_at(base_repo, "init", "-b", "main")
        git_at(base_repo, "config", "user.name", "Test User")
        git_at(base_repo, "config", "user.email", "test@example.com")
        (base_repo / "index.ts").write_text("export const v = 1;\n", encoding="utf-8")
        git_at(base_repo, "add", "index.ts")
        git_at(base_repo, "commit", "-m", "init web")
        git_at(base_repo, "branch", "release/v2")

        wt_depth1 = ws_dir / "worktrees" / "quick-fix"
        wt_depth2 = ws_dir / "worktrees" / "pricing-release" / "web-mono"
        wt_depth2.parent.mkdir(parents=True)
        git_at(base_repo, "worktree", "add", "-b", "fix/quick", str(wt_depth1))
        git_at(base_repo, "worktree", "add", "-b", "feat/pricing", str(wt_depth2))
        # Ensure wt_depth2 has newer mtime than wt_depth1
        now_ts = time.time()
        os.utime(wt_depth1, (now_ts - 60, now_ts - 60))
        os.utime(wt_depth2, (now_ts, now_ts))

        # Ignored nested .git inside node_modules must NOT be discovered
        nm_git = ws_dir / "node_modules" / "fake-pkg" / ".git"
        nm_git.mkdir(parents=True)
        (nm_git / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

        # Dangling worktree `.git` pointer pointing to a deleted gitdir must NOT be discovered
        dangling_wt = ws_dir / "worktrees" / "stale-task" / "dead-repo"
        dangling_wt.mkdir(parents=True)
        (dangling_wt / ".git").write_text("gitdir: /nonexistent/path/to/gitdir\n", encoding="utf-8")

        # Direct child repo when root is unborn
        direct_child = ws_dir / "standalone-cli"
        direct_child.mkdir()
        git_at(direct_child, "init", "-b", "develop")
        git_at(direct_child, "config", "user.name", "Test User")
        git_at(direct_child, "config", "user.email", "test@example.com")
        (direct_child / "cli.py").write_text("print('hi')\n", encoding="utf-8")
        git_at(direct_child, "add", "cli.py")
        git_at(direct_child, "commit", "-m", "init cli")
        os.utime(direct_child, (now_ts - 120, now_ts - 120))

        # 1. Pure-IO probe & discovery
        self.assertTrue(line_context.has_nested_git_repos(ws_dir, include_direct_children=True))
        discovered = line_context.discover_nested_git_repos(ws_dir, include_direct_children=True)
        paths = [x["path"] for x in discovered]
        self.assertEqual(paths[0], "worktrees/pricing-release/web-mono")
        self.assertIn("worktrees/quick-fix", paths)
        self.assertIn("standalone-cli", paths)
        self.assertFalse(any("node_modules" in p for p in paths))
        self.assertFalse(any("dead-repo" in p for p in paths))
        top_item = discovered[0]
        self.assertEqual(top_item["group"], "pricing-release")
        self.assertEqual(top_item["name"], "web-mono")
        self.assertEqual(top_item["branch"], "feat/pricing")
        self.assertTrue(top_item["is_worktree"])

        # 2. Path safety guards
        for bad in ("../origin-web", "/etc", "worktrees/../../etc", "worktrees/nonexistent", "worktrees/stale-task/dead-repo"):
            with self.assertRaises(Problem):
                line_context.resolve_nested_git_path(ws_dir, bad)

        # 3. Root inspect reports unborn + nested repos; subrepo inspect reports real branch & dirty diff
        root_info = line_context.inspect_git_repo(ws_dir, include_branches=True)
        self.assertTrue(root_info["is_git"])
        self.assertTrue(root_info["unborn"])
        self.assertTrue(root_info["root_unborn"])
        self.assertEqual(root_info["active_subrepo"], "")
        self.assertEqual(root_info["nested_count"], 3)

        (wt_depth2 / "index.ts").write_text("export const v = 2;\nexport const ok = true;\n", encoding="utf-8")
        sub_rel = "worktrees/pricing-release/web-mono"
        sub_info = line_context.inspect_git_repo(ws_dir, include_branches=True, subrepo=sub_rel)
        self.assertTrue(sub_info["is_git"])
        self.assertFalse(sub_info["unborn"])
        self.assertTrue(sub_info["root_unborn"])
        self.assertEqual(sub_info["active_subrepo"], sub_rel)
        self.assertEqual(sub_info["active_subrepo_group"], "pricing-release")
        self.assertEqual(sub_info["active_subrepo_name"], "web-mono")
        self.assertEqual(sub_info["branch"], "feat/pricing")
        self.assertTrue(sub_info["dirty"])
        self.assertEqual(sub_info["diff_files"], 1)
        self.assertEqual(sub_info["diff_added"], 2)
        self.assertEqual(sub_info["diff_removed"], 1)
        self.assertEqual(sub_info["nested_count"], 3)

        # 4. Non-git parent container also discovers nested worktrees
        nongit_ws = Path(self.folder.name) / "nongit-ws"
        (nongit_ws / "worktrees").mkdir(parents=True)
        wt_ng = nongit_ws / "worktrees" / "sub-a"
        git_at(base_repo, "worktree", "add", "-b", "feat/ng", str(wt_ng))
        ng_info = line_context.inspect_git_repo(nongit_ws, include_branches=True)
        self.assertFalse(ng_info["is_git"])
        self.assertFalse(ng_info["root_is_git"])
        self.assertEqual(ng_info["nested_count"], 1)
        self.assertEqual(ng_info["nested_repos"][0]["path"], "worktrees/sub-a")

        # 5. HTTP API roundtrip: /api/line/git, /api/line/git/diff, /api/line/git/checkout with subrepo & fallback
        from workbench.store import digest, now
        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-wt"), now() + 300))
            created = mutate(db, "/api/line", {
                "name": "MultiWS",
                "root_path": str(ws_dir),
                "git_mode": "direct",
            })
            lid = created["id"]
            self.assertTrue(created["context"]["has_nested_git"])

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, "desk-wt"))
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            pair_req = urllib.request.Request(
                base + "/api/pair",
                data=json.dumps({"code": "desk-wt", "name": "test"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with urllib.request.urlopen(pair_req) as r:
                cookie = r.headers.get("Set-Cookie", "").split(";", 1)[0]

            def req_json(path_str, body=None):
                hdrs = {"Cookie": cookie, "Origin": base}
                payload = None
                method = "GET"
                if body is not None:
                    method = "POST"
                    payload = json.dumps(body).encode("utf-8")
                    hdrs["Content-Type"] = "application/json"
                r = urllib.request.Request(base + path_str, data=payload, headers=hdrs, method=method)
                with urllib.request.urlopen(r) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            enc_sub = urllib.parse.quote(sub_rel, safe="")
            g_sub = req_json(f"/api/line/git?line={lid}&branches=1&subrepo={enc_sub}")
            self.assertTrue(g_sub["ok"])
            self.assertFalse(g_sub["subrepo_fallback"])
            self.assertEqual(g_sub["active_subrepo"], sub_rel)
            self.assertEqual(g_sub["branch"], "feat/pricing")
            self.assertEqual(g_sub["diff_files"], 1)

            d_sub = req_json(f"/api/line/git/diff?line={lid}&subrepo={enc_sub}")
            self.assertTrue(d_sub["ok"])
            self.assertEqual(d_sub["subrepo"], sub_rel)
            self.assertEqual(d_sub["subrepo_label"], "pricing-release/web-mono")
            self.assertEqual(d_sub["branch"], "feat/pricing")
            self.assertEqual(d_sub["files_count"], 1)
            self.assertEqual(d_sub["files"][0]["path"], "index.ts")

            # Stale/missing subrepo gracefully falls back to root with subrepo_fallback=True
            g_fb = req_json(f"/api/line/git?line={lid}&branches=1&subrepo=worktrees%2Fdeleted-wt")
            self.assertTrue(g_fb["ok"])
            self.assertTrue(g_fb["subrepo_fallback"])
            self.assertEqual(g_fb["active_subrepo"], "")
            self.assertTrue(g_fb["unborn"])

            # Clean change then create/switch branch inside nested worktree
            git_at(wt_depth2, "checkout", "--", "index.ts")
            sw = req_json("/api/line/git/checkout", {
                "line": lid,
                "branch": "feat/pricing-v2",
                "create": True,
                "subrepo": sub_rel,
            })
            self.assertTrue(sw["ok"])
            self.assertEqual(sw["subrepo"], sub_rel)
            self.assertEqual(sw["branch"], "feat/pricing-v2")
            self.assertEqual(sw["git"]["active_subrepo"], sub_rel)
            self.assertEqual(line_context.detect_git_branch(wt_depth2), "feat/pricing-v2")
            # Root remains untouched on master
            self.assertEqual(line_context.detect_git_branch(ws_dir), "master")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
