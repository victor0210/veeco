"""Tests for Persistent Task Artifact Workspace and Multi-Agent Collaboration & Working Context."""
import base64
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
import urllib.request

from workbench import agents, artifacts, collab
from workbench.agents import work_once
from workbench.server import handler, mutate, snapshot
from workbench.store import Problem, Store, claim, confirm, create_candidate, digest, finish, now, one, rows
import remote_access


class ArtifactsAndCollabTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.store = Store(self.folder.name)
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('ops','客户运营')")

    def test_persistent_csv_survives_stage0_into_stage1_reviewer_and_preview_apis(self):
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "导出 transcription_google_top5.csv",
                    "body": "帮我把 transcription 前 5 页推荐导出为 transcription_google_top5.csv",
                    "flow": "brief",
                    "agent": "grokbot",
                    "reviewer": "grokbot",
                },
            )
            confirm(db, [{"id": cid, "version": 1}])

        bin_dir = Path(self.folder.name) / "bin"
        bin_dir.mkdir()
        adapter = bin_dir / "mock-grokbot"
        adapter.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "from pathlib import Path\n"
            "payload = json.loads(sys.stdin.read())\n"
            "raw = payload.split('\\n')[-1]\n"
            "ctx = json.loads(raw)\n"
            "csv_path = Path('transcription_google_top5.csv')\n"
            "if ctx['phase'] == '验收':\n"
            "    exists = csv_path.is_file() and 'rev.com' in csv_path.read_text(encoding='utf-8')\n"
            "    print(json.dumps({'pass': exists, 'need_input': False, 'output': '实测持久化 CSV 存在且内容完整' if exists else 'CSV 缺失'}))\n"
            "else:\n"
            "    csv_path.write_text('排行,域名\\n1,rev.com\\n2,genome.gov\\n3,transcribe.com\\n', encoding='utf-8')\n"
            "    print('**核心结论**：已写入持久化文件 transcription_google_top5.csv（3 条样例）。')\n",
            encoding="utf-8",
        )
        adapter.chmod(0o755)

        prev_env = os.environ.get("APLIOT_GROKBOT_ADAPTER")
        os.environ["APLIOT_GROKBOT_ADAPTER"] = str(adapter)
        try:
            # Stage 0: draft generation writes CSV into persistent task workspace.
            # Notice: work_once runs in full_local only for antigravity/codex; test explicit persistent workspace with codex/antigravity path
            # First test direct run_agent/work_once with full_local via APLIOT_CODEX_BIN mock!
            codex_mock = bin_dir / "codex-mock"
            codex_mock.write_text(
                "#!/usr/bin/env python3\n"
                "import json, sys\n"
                "from pathlib import Path\n"
                "args = sys.argv[1:]\n"
                "out_path = Path(args[args.index('-o') + 1])\n"
                "prompt = sys.stdin.read()\n"
                "ctx = json.loads(prompt.splitlines()[-1])\n"
                "csv_path = Path('transcription_google_top5.csv')\n"
                "if ctx['phase'] == '验收':\n"
                "    ok = csv_path.is_file() and 'rev.com' in csv_path.read_text(encoding='utf-8')\n"
                "    has_meta = any(a['rel_path'] == 'transcription_google_top5.csv' for a in ctx.get('artifacts', []))\n"
                "    out_path.write_text(json.dumps({'pass': bool(ok and has_meta), 'need_input': False, 'output': '已实地核验持久化 CSV 与索引一致'}))\n"
                "else:\n"
                "    csv_path.write_text('排行,域名\\n1,rev.com\\n2,genome.gov\\n3,transcribe.com\\n', encoding='utf-8')\n"
                "    (Path('.hidden_tmp')).write_text('should-not-index', encoding='utf-8')\n"
                "    out_path.write_text('**核心结论**：已保存 transcription_google_top5.csv 至持久化工作目录。', encoding='utf-8')\n",
                encoding="utf-8",
            )
            codex_mock.chmod(0o755)
            prev_cdx = os.environ.get("APLIOT_CODEX_BIN")
            prev_prov = os.environ.get("APLIOT_CODEX_PROVIDER")
            os.environ["APLIOT_CODEX_BIN"] = str(codex_mock)
            os.environ["APLIOT_CODEX_PROVIDER"] = "openai"
            try:
                with self.store.tx() as db:
                    db.execute("UPDATE candidates SET agent='codex',reviewer='codex' WHERE id=?", (cid,))
                self.assertTrue(work_once(self.store, {"codex"}))
                with self.store.tx() as db:
                    items = artifacts.list_task_artifacts(db, self.store.root, cid, include_abs=True)
                    self.assertEqual([it["rel_path"] for it in items], ["transcription_google_top5.csv"])
                # Stage 1: reviewer verifies persistent CSV still exists!
                self.assertTrue(work_once(self.store, {"codex"}))
                with self.store.tx() as db:
                    t = one(db, "SELECT * FROM tasks WHERE id=?", (cid,))
                    self.assertEqual(t["status"], "done")
                    items = artifacts.list_task_artifacts(db, self.store.root, cid, include_abs=True)
                    self.assertEqual(len(items), 1)
                    aid = items[0]["id"]
                    prev = artifacts.preview_artifact(db, self.store.root, aid)
                    self.assertEqual(prev["kind"], "table")
                    self.assertEqual(prev["headers"], ["排行", "域名"])
                    self.assertEqual(prev["total_rows"], 3)
                    self.assertEqual(prev["rows"][0], ["1", "rev.com"])

                    # Test symlink escape protection & XSS raw header enforcement.
                    ws = artifacts.task_workspace(self.store.root, "personal", cid)
                    (ws / "escape.csv").symlink_to("/etc/passwd")
                    synced = artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", cid)
                    self.assertEqual([x["rel_path"] for x in synced], ["transcription_google_top5.csv"])

                    html_item = artifacts.save_user_artifact(db, self.store.root, cid, "report.html", b"<script>alert(1)</script>")
                    raw_b, mime, fname, force_att = artifacts.load_raw_artifact(db, self.store.root, html_item["id"])
                    self.assertEqual(mime, "text/html")
                    self.assertTrue(force_att)

                    svg_item = artifacts.save_user_artifact(db, self.store.root, cid, "chart.svg", b"<svg></svg>")
                    _, svg_mime, _, svg_att = artifacts.load_raw_artifact(db, self.store.root, svg_item["id"])
                    self.assertEqual(svg_mime, "image/svg+xml")
                    self.assertEqual(svg_item["kind"], "code")
                    self.assertTrue(svg_att)

                    artifacts.delete_artifact(db, self.store.root, html_item["id"])
                    artifacts.delete_artifact(db, self.store.root, svg_item["id"])
                    self.assertEqual(len(artifacts.list_task_artifacts(db, self.store.root, cid)), 1)
            finally:
                if prev_cdx is None:
                    os.environ.pop("APLIOT_CODEX_BIN", None)
                else:
                    os.environ["APLIOT_CODEX_BIN"] = prev_cdx
                if prev_prov is None:
                    os.environ.pop("APLIOT_CODEX_PROVIDER", None)
                else:
                    os.environ["APLIOT_CODEX_PROVIDER"] = prev_prov
        finally:
            if prev_env is None:
                os.environ.pop("APLIOT_GROKBOT_ADAPTER", None)
            else:
                os.environ["APLIOT_GROKBOT_ADAPTER"] = prev_env

    def test_artifact_http_endpoints_and_terminal_info(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("tok-art"), now() + 3600, "s-art", "桌面"))
            cid = create_candidate(db, {"line": "personal", "title": "HTTP 产物测试", "body": "生成结果", "flow": "brief"})
            confirm(db, [{"id": cid, "version": 1}])
            saved = artifacts.save_user_artifact(db, self.store.root, cid, "data.csv", b"col1,col2\nalpha,10\nbeta,20\n")

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            def call(path, body=None):
                data_b = None if body is None else json.dumps(body).encode("utf-8")
                hdrs = {"Cookie": "apliot=tok-art"}
                if data_b is not None:
                    hdrs["Content-Type"] = "application/json"
                req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data_b, headers=hdrs)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.status, dict(resp.headers), resp.read()

            st, _, raw = call("/api/terminal/info")
            self.assertEqual(st, 200)
            info = json.loads(raw)
            self.assertTrue(info["artifacts_ready"])

            st, _, raw = call(f"/api/task/{cid}/artifacts")
            self.assertEqual(st, 200)
            t_arts = json.loads(raw)
            self.assertEqual(len(t_arts["items"]), 1)
            self.assertTrue(t_arts["workspace_dir"])

            st, _, raw = call("/api/artifacts?q=data.csv")
            self.assertEqual(st, 200)
            self.assertEqual(len(json.loads(raw)["items"]), 1)

            st, _, raw = call(f"/api/artifact/{saved['id']}/preview")
            self.assertEqual(st, 200)
            prev = json.loads(raw)
            self.assertEqual(prev["kind"], "table")
            self.assertEqual(prev["rows"], [["alpha", "10"], ["beta", "20"]])

            b64_html = base64.b64encode(b"<html>bad</html>").decode()
            st, _, raw = call("/api/artifact/upload", {"task": cid, "filename": "x.html", "data_base64": b64_html})
            self.assertEqual(st, 200)
            hid = json.loads(raw)["id"]

            st, hdrs, _ = call(f"/api/artifact/{hid}/raw")
            self.assertEqual(st, 200)
            self.assertIn("attachment", hdrs.get("Content-Disposition", ""))
            self.assertEqual(hdrs.get("Content-Security-Policy"), "sandbox")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_collab_routing_isolation_merge_wakeup_balancing_and_synthesis(self):
        with self.store.tx() as db:
            # Create Task A in 'personal' running on antigravity touching transcription & pricing_report.md
            task_a = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "帮我分析 transcription_google_top5.csv 并更新 market_report.md",
                    "body": "调研 google.com/search transcription 前 5 页自然排名并整理 market_report.md",
                    "flow": "brief",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                },
            )
            confirm(db, [{"id": task_a, "version": 1}])
            db.execute("UPDATE tasks SET status='running',lease='LA',expires=? WHERE id=?", (now() + 90, task_a))
            db.execute(
                "UPDATE task_context_cards SET findings='核心结论：前5页以语音转写 SaaS 为主（rev.com/transcribe.com）。',touched_files_json=? WHERE task=?",
                ('["transcription_google_top5.csv","market_report.md"]', task_a),
            )

            # 1) Conflict file detection -> sequence_conflict
            r_conf = collab.analyze_routing(
                db,
                "personal",
                "重新排版 market_report.md",
                "帮我把 market_report.md 增加定价表格章节",
                available_agents={"antigravity", "codex"},
            )
            self.assertEqual(r_conf["decision"], "sequence_conflict")
            self.assertEqual(r_conf["top_match"]["id"], task_a)
            self.assertIn("market_report.md", r_conf["conflicts"])

            # 2) Tight refinement cue -> merge_into
            r_merge = collab.analyze_routing(
                db,
                "personal",
                "导出 transcription 前5页表格",
                "基于刚才的 transcription_google_top5.csv 补充一列域名类型",
                available_agents={"antigravity", "codex"},
            )
            self.assertEqual(r_merge["decision"], "merge_into")
            self.assertEqual(r_merge["top_match"]["id"], task_a)

            # 3) Parallel related work (diff file, shared topic) -> parallel_shared recommending codex != antigravity!
            r_par = collab.analyze_routing(
                db,
                "personal",
                "分析 transcription 相关竞品的定价策略",
                "调研 transcription 工具行业（rev.com 等）月订阅与按分钟计费模式并写定价对比",
                available_agents={"antigravity", "codex"},
            )
            self.assertEqual(r_par["decision"], "parallel_shared")
            self.assertEqual(r_par["recommended_agent"], "codex")

            # 4) Independent unrelated task -> independent
            r_ind = collab.analyze_routing(
                db,
                "personal",
                "查询东京周末天气",
                "帮我查下本周六东京天气与降雨概率",
                available_agents={"antigravity", "codex"},
            )
            self.assertEqual(r_ind["decision"], "independent")

            # 5) Org-line isolation: same prompt under 'ops' must NOT see 'personal' Task A!
            r_other_line = collab.analyze_routing(
                db,
                "ops",
                "重新排版 market_report.md",
                "帮我把 market_report.md 增加定价表格章节",
                available_agents={"antigravity", "codex"},
            )
            self.assertEqual(r_other_line["decision"], "independent")
            with self.assertRaises(Problem):
                collab.create_link(db, "ops", task_a, task_a, "context_ref")

            # 6) Test sequence_conflict creation via /api/candidate/run + auto-wakeup on finish + balanced engine claim!
            dep_res = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "扩展 market_report.md 的定价章节",
                    "body": "在 market_report.md 追加定价对比",
                    "flow": "brief",
                    "agent": "auto",
                    "reviewer": "auto",
                    "request_id": "seq-1",
                    "collab_strategy": "sequence_conflict",
                    "collab_target": task_a,
                },
            )
            task_b = dep_res["id"]
            tb_row = one(db, "SELECT * FROM tasks WHERE id=?", (task_b,))
            self.assertEqual(tb_row["status"], "waiting")
            self.assertEqual(tb_row["reason"], "dep:" + task_a)

            # While Task A is still running on antigravity, also dispatch a parallel_shared task C with agent='auto'
            par_res = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "transcription 竞品定价对照",
                    "body": "梳理 rev.com 定价档位",
                    "flow": "brief",
                    "agent": "auto",
                    "reviewer": "auto",
                    "request_id": "par-1",
                    "collab_strategy": "parallel_shared",
                    "collab_target": task_a,
                },
            )
            task_c = par_res["id"]
            job_c = claim(db, {"antigravity", "codex"})
            self.assertIsNotNone(job_c)
            self.assertEqual(job_c["id"], task_c)
            # Because Task A is running on antigravity, auto balancing should pick codex!
            self.assertEqual(job_c["runner"], "codex")
            self.assertEqual(len(job_c["peer_contexts"]), 1)
            self.assertEqual(job_c["peer_contexts"][0]["task_id"], task_a)

            # Finish Task A -> wakes Task B into queued and injects Task A's final findings into Task B!
            db.execute("INSERT INTO steps VALUES(?,?,?,?,?)", (task_a, 0, "**核心结论**：market_report.md 初稿已完成。", "antigravity", now()))
            db.execute("UPDATE tasks SET status='running',stage=1,lease='L1',expires=? WHERE id=?", (now() + 90, task_a))
            finish(db, {"id": task_a, "line": "personal", "flow": "brief", "stage": 1, "runner": "antigravity", "lease": "L1"}, {"pass": True, "output": "ok"})
            tb_after = one(db, "SELECT * FROM tasks WHERE id=?", (task_b,))
            self.assertEqual(tb_after["status"], "queued")
            self.assertEqual(tb_after["reason"], "")

            # Merge test on done Task A triggers Round 2 continue_task!
            m_done = collab.merge_into_task(db, task_a, "personal", "请顺便把第 6 页也补上")
            self.assertTrue(m_done["merged"])
            self.assertEqual(m_done["mode"], "followup")
            self.assertEqual(m_done["round"], 2)

            # Synthesize tasks B & C into one consolidation task
            syn = collab.synthesize_tasks(db, "personal", [task_b, task_c], title="市场与定价总览")
            self.assertTrue(syn["id"])
            links = collab.task_links_for(db, syn["id"])
            self.assertEqual(len(links), 2)
            snap = snapshot(db)
            self.assertTrue(snap["collab_links"])
            self.assertTrue(snap["context_cards"])

    def test_terminal_info_pwa_assets_and_remote_mobile_whitelist(self):
        with self.store.tx() as db:
            ver = db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, 5)
            snap = snapshot(db)
            term = snap.get("terminal")
            self.assertIsInstance(term, dict)
            self.assertTrue(term.get("hostname"))
            self.assertTrue(term.get("display_addr"))
            self.assertIsInstance(term.get("agents"), list)
            self.assertTrue(term.get("artifacts_ready"))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("mob-tok"), now() + 3600, "s1", "手机"))

        # Main server HTTP checks
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        # Tailscale mobile_handler checks
        ts_srv = ThreadingHTTPServer(("127.0.0.1", 0), remote_access.mobile_handler(self.store, "owner@example.com"))
        ts_t = threading.Thread(target=ts_srv.serve_forever, daemon=True)
        ts_t.start()
        try:
            for base_srv, extra_hdr in ((srv, {}), (ts_srv, {"Tailscale-User-Login": "owner@example.com"})):
                port = base_srv.server_address[1]
                for path, expect_mime in (
                    ("/manifest.json", "application/manifest+json"),
                    ("/mobile_codex.js", "javascript"),
                    ("/favicon.png", "image/png"),
                    ("/icon-180.png", "image/png"),
                    ("/icon-192.png", "image/png"),
                    ("/icon-512.png", "image/png"),
                ):
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}{path}",
                        headers={"Cookie": "apliot=mob-tok", **extra_hdr},
                    )
                    with urllib.request.urlopen(req, timeout=4) as res:
                        self.assertEqual(res.status, 200)
                        ctype = res.headers.get("Content-Type", "")
                        self.assertIn(expect_mime, ctype)
                        raw = res.read()
                        self.assertGreater(len(raw), 10)
                        if path == "/manifest.json":
                            m = json.loads(raw.decode())
                            self.assertEqual(m.get("short_name"), "Veeco")

                req_info = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/terminal/info",
                    headers={"Cookie": "apliot=mob-tok", **extra_hdr},
                )
                with urllib.request.urlopen(req_info, timeout=4) as res:
                    info = json.loads(res.read().decode())
                    self.assertTrue(info.get("display_addr"))

                req_pair = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/device/pair",
                    data=b"{}",
                    method="POST",
                    headers={"Content-Type": "application/json", "Cookie": "apliot=mob-tok", **extra_hdr},
                )
                with urllib.request.urlopen(req_pair, timeout=4) as res:
                    paired = json.loads(res.read().decode())
                    self.assertTrue(paired.get("code"))
                    self.assertTrue(paired.get("terminal", {}).get("display_addr"))
        finally:
            srv.shutdown()
            srv.server_close()
            ts_srv.shutdown()
            ts_srv.server_close()

    def test_lan_tls_cert_and_listener_status(self):
        from workbench import lan_tls
        from workbench.server import _terminal_info, set_lan_listener_status

        self.assertTrue(lan_tls.is_valid_lan_ip("192.168.1.12"))
        self.assertTrue(lan_tls.is_valid_lan_ip("10.0.0.5"))
        self.assertFalse(lan_tls.is_valid_lan_ip("127.0.0.1"))
        self.assertFalse(lan_tls.is_valid_lan_ip("198.18.0.1"))
        self.assertFalse(lan_tls.is_valid_lan_ip("100.64.0.1"))

        with tempfile.TemporaryDirectory() as tmp_cert_dir:
            ctx, fp, cert, key = lan_tls.ensure_lan_cert(Path(tmp_cert_dir), "192.168.1.12")
            self.assertIsNotNone(ctx)
            self.assertEqual(len(fp), 64)
            self.assertTrue(cert.is_file())
            self.assertTrue(key.is_file())

        try:
            set_lan_listener_status(True, "https://192.168.1.12:8766", 8766, "")
            info = _terminal_info()
            self.assertTrue(info["lan_listening"])
            self.assertEqual(info["lan_url"], "https://192.168.1.12:8766")
        finally:
            set_lan_listener_status(False, "", 8766, "")

    def test_quick_flow_lifecycle_prompt_filtering_and_collab_noise_guard(self):
        with self.store.tx() as db:
            # First quick task ("test1") auto-infers quick, runs 1 stage, writes zero notes & zero context card
            q1 = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "test1",
                    "body": "test1",
                    "flow": "auto",
                    "agent": "auto",
                    "reviewer": "auto",
                    "request_id": "quick-1",
                },
            )
            q1_id = q1["id"]
            c1 = one(db, "SELECT * FROM candidates WHERE id=?", (q1_id,))
            self.assertEqual(c1["flow"], "quick")
            self.assertEqual(c1["criteria"], "")

            job1 = claim(db, {"antigravity", "codex", "local"})
            self.assertIsNotNone(job1)
            self.assertEqual(job1["id"], q1_id)
            self.assertEqual(job1["phase"], "直接回复")
            self.assertEqual(job1["peer_contexts"], [])
            self.assertEqual(job1["notes"], [])
            self.assertEqual(job1["shared"], [])

            quick_prompt = agents._build_prompt({**job1, "workspace_dir": "/tmp/ws-q1"}, True, False, [], computer_use=True)
            self.assertNotIn("cua-driver", quick_prompt)
            self.assertNotIn("浏览器强隔离规则", quick_prompt)
            self.assertNotIn("核心结论", quick_prompt)
            self.assertNotIn("待验证事项", quick_prompt)
            self.assertNotIn("workspace_dir", quick_prompt)

            finish(db, job1, {"output": "收到，test1 已就绪。需要处理什么任务请直接告诉我。"})
            t1 = one(db, "SELECT * FROM tasks WHERE id=?", (q1_id,))
            self.assertEqual(t1["status"], "done")
            self.assertEqual(t1["stage"], 1)
            deliv1 = one(db, "SELECT * FROM deliveries WHERE task=?", (q1_id,))
            self.assertEqual(deliv1["body"], "收到，test1 已就绪。需要处理什么任务请直接告诉我。")
            self.assertEqual(len(rows(db, "SELECT * FROM steps WHERE task=?", (q1_id,))), 1)
            self.assertEqual(len(rows(db, "SELECT * FROM notes WHERE task=?", (q1_id,))), 0)

            snap = snapshot(db)
            t1_snap = next(x for x in snap["tasks"] if x["id"] == q1_id)
            self.assertEqual(t1_snap["phases"], ["直接回复"])
            self.assertEqual(t1_snap["delivery_agent"], job1["runner"])

            # Second identical "test1" must return independent with zero peer match
            route2 = collab.analyze_routing(db, "personal", "test1", "test1", flow="quick")
            self.assertEqual(route2["decision"], "independent")
            self.assertEqual(route2["matches"], [])

            # Even if an old legacy "test1" brief task exists in DB, collab filters it out
            legacy = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "test1",
                    "body": "test1",
                    "flow": "brief",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                    "request_id": "legacy-test1",
                },
            )
            route_heavy = collab.analyze_routing(db, "personal", "test1 跟进报告", "整理 test1 调研报告", flow="research")
            self.assertEqual(route_heavy["matches"], [])

            # Follow-up on quick task with heavy request upgrades flow out of quick
            fu = mutate(
                db,
                "/api/task/followup",
                {
                    "id": q1_id,
                    "prompt": "帮我调研三款竞品的定价策略并生成对比报告",
                    "revision": t1["revision"],
                },
            )
            self.assertEqual(fu["round"], 2)
            c1_after = one(db, "SELECT * FROM candidates WHERE id=?", (q1_id,))
            self.assertEqual(c1_after["flow"], "research")
            self.assertTrue(c1_after["criteria"])

        # On-demand prompt injection for plain brief vs browser brief
        plain_brief_prompt = agents._build_prompt(
            {
                "title": "整理会议要点",
                "body": "将这三条要点精炼成一段简短汇报",
                "criteria": "简洁清晰",
                "flow": "brief",
                "phase": "交付草稿",
                "runner": "codex",
                "exec_mode": "full",
                "workspace_dir": "/tmp/ws-plain",
                "previous": [],
                "materials": [],
                "notes": [],
                "shared": [],
            },
            True,
            False,
            [],
            computer_use=True,
        )
        self.assertNotIn("cua-driver", plain_brief_prompt)
        self.assertNotIn("浏览器强隔离规则", plain_brief_prompt)
        self.assertNotIn("workspace_dir", plain_brief_prompt)

        web_brief_prompt = agents._build_prompt(
            {
                "title": "查看官网",
                "body": "打开 https://example.com 看看它是干嘛的",
                "criteria": "完整回应",
                "flow": "brief",
                "phase": "交付草稿",
                "runner": "codex",
                "exec_mode": "full",
                "workspace_dir": "/tmp/ws-web",
                "previous": [],
                "materials": [],
                "notes": [],
                "shared": [],
            },
            True,
            False,
            [],
            computer_use=True,
        )
        self.assertIn("浏览器强隔离规则", web_brief_prompt)
        self.assertNotIn("本机电脑操作模式（Computer-Use）", web_brief_prompt)

        desktop_brief_prompt = agents._build_prompt(
            {
                "title": "检查桌面窗口",
                "body": "操控桌面 Finder 窗口查看当前目录",
                "criteria": "完整回应",
                "flow": "brief",
                "phase": "交付草稿",
                "runner": "codex",
                "exec_mode": "full",
                "workspace_dir": "/tmp/ws-desk",
                "previous": [],
                "materials": [],
                "notes": [],
                "shared": [],
            },
            True,
            False,
            [],
            computer_use=True,
        )
        self.assertIn("本机电脑操作模式（Computer-Use）", desktop_brief_prompt)

    def test_followup_greeting_downgrades_to_quick_and_filters_token_live_noise(self):
        with self.store.tx() as db:
            brief_task = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "哈哈哈",
                    "body": "帮我梳理今天的项目背景",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "brief-to-quick-1",
                },
            )
            tid = brief_task["id"]
            j0 = claim(db, {"codex", "antigravity", "local"})
            self.assertEqual(j0["id"], tid)
            finish(db, j0, {"output": "**核心结论**：已梳理项目背景。"})
            j1 = claim(db, {"codex", "antigravity", "local"})
            finish(db, j1, {"pass": True, "output": "ok"})
            t_done = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t_done["status"], "done")

            # Casual greeting follow-up on an existing brief session downgrades to 1-stage quick flow
            fu = mutate(
                db,
                "/api/task/followup",
                {
                    "id": tid,
                    "prompt": "hello",
                    "agent": "codex",
                    "revision": t_done["revision"],
                },
            )
            self.assertEqual(fu["round"], 2)
            c_after = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
            self.assertEqual(c_after["flow"], "quick")
            self.assertEqual(c_after["criteria"], "")

            jq = claim(db, {"codex", "antigravity", "local"})
            self.assertEqual(jq["id"], tid)
            self.assertEqual(jq["phase"], "直接回复")
            qp = agents._build_prompt({**jq, "workspace_dir": "/tmp/ws-q"}, True, False, [], computer_use=True)
            qp_head = qp.splitlines()[0]
            self.assertIn("日常对话口吻", qp_head)
            self.assertNotIn("**核心结论**", qp_head)
            self.assertNotIn("依据与备注", qp_head)

        # Standalone numeric token counts & bare Codex CLI headings are stripped from live stream
        self.assertEqual(agents._clean_live_line("20,632"), "")
        self.assertEqual(agents._clean_live_line("tokens used"), "")
        self.assertEqual(agents._clean_live_line("codex"), "")
        self.assertEqual(agents._clean_live_line("正在检查 static/agent.js"), "正在检查 static/agent.js")

    def test_ignores_and_cleans_agy_sdk_materialized_system_skills(self):
        from workbench import agy_core

        with self.store.tx() as db:
            cid = create_candidate(db, {"line": "personal", "title": "hello", "body": "hello", "flow": "quick"})
            confirm(db, [{"id": cid, "version": 1}])
            ws = artifacts.task_workspace(self.store.root, "personal", cid, create=True)
            sys_skill = ws / "skills" / "system" / "run-workflow" / "SKILL.md"
            sys_skill.parent.mkdir(parents=True, exist_ok=True)
            sys_skill.write_text("---\nname: run-workflow\n---\n", encoding="utf-8")

            # Scan skips SDK-materialized skills/system/* files
            synced = artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", cid)
            self.assertEqual(synced, [])

            # Historical pre-indexed rows under skills/system/* are hidden from lists and counts
            stamp = now()
            db.execute(
                """INSERT INTO task_artifacts(id,task,line,rel_path,name,mime,kind,size,sha256,stage,round,created,updated)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("a" * 24, cid, "personal", "skills/system/run-workflow/SKILL.md", "SKILL.md", "text/markdown", "markdown", 100, "sha", 0, 1, stamp, stamp),
            )
            self.assertEqual(artifacts.list_task_artifacts(db, self.store.root, cid), [])
            self.assertEqual(artifacts.list_workspace_artifacts(db, self.store.root, line="personal"), [])
            self.assertEqual(artifacts.artifacts_count_map(db).get(cid, 0), 0)

            # Genuine user skill files outside skills/system/ are still indexed normally
            user_skill = ws / "skills" / "custom-helper" / "SKILL.md"
            user_skill.parent.mkdir(parents=True, exist_ok=True)
            user_skill.write_text("# custom skill\n", encoding="utf-8")
            synced2 = artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", cid)
            self.assertEqual([x["rel_path"] for x in synced2], ["skills/custom-helper/SKILL.md"])
            self.assertEqual(artifacts.artifacts_count_map(db).get(cid, 0), 1)

            # Cleanup helper removes skills/system while preserving user sibling files, and removes empty skills/ dir
            agy_core._cleanup_sdk_materialized_skills(ws, had_skills_dir=False, had_system_dir=False)
            self.assertFalse((ws / "skills" / "system").exists())
            self.assertTrue(user_skill.is_file())

            with tempfile.TemporaryDirectory() as clean_ws:
                cws = Path(clean_ws)
                f = cws / "skills" / "system" / "run-workflow" / "SKILL.md"
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("sys", encoding="utf-8")
                agy_core._cleanup_sdk_materialized_skills(cws, had_skills_dir=False, had_system_dir=False)
                self.assertFalse((cws / "skills").exists())

    def test_scan_and_sync_preserves_round_and_stage_for_unchanged_artifacts(self):
        with self.store.tx() as db:
            cid = create_candidate(db, {"line": "personal", "title": "多轮产物归属", "body": "第一轮任务", "flow": "brief"})
            confirm(db, [{"id": cid, "version": 1}])
            ws = artifacts.task_workspace(self.store.root, "personal", cid, create=True)
            (ws / "round1-shot.png").write_bytes(b"\x89PNG\r\n\x1a\nround1")
            s1 = artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", cid, stage=1, round_no=11)
            self.assertEqual(len(s1), 1)
            self.assertEqual(s1[0]["round"], 11)
            self.assertEqual(s1[0]["stage"], 1)

            # Second round rescans workspace with an added file: unchanged round1 file MUST keep round=11 & stage=1
            (ws / "round2-notes.md").write_text("# round 2\n", encoding="utf-8")
            s2 = artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", cid, stage=0, round_no=12)
            by_name = {x["name"]: x for x in s2}
            self.assertEqual(by_name["round1-shot.png"]["round"], 11)
            self.assertEqual(by_name["round1-shot.png"]["stage"], 1)
            self.assertEqual(by_name["round2-notes.md"]["round"], 12)
            self.assertEqual(by_name["round2-notes.md"]["stage"], 0)
