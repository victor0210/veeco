"""Tests for per-line project context container (Plan A)."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
import urllib.request

from workbench import agent_core, agents, collab, line_context
from workbench.server import handler, mutate, snapshot
from workbench.store import Problem, Store, claim, confirm, create_candidate, digest, infer_flow, now, rows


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


if __name__ == "__main__":
    unittest.main()
