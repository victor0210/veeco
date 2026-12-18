"""Tests for pre-dispatch multi-signal project (`line`) routing, API wiring, and reassignment learning."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from workbench import bot_hub, line_context, line_routing, secretary_prep, server, store as st, uploads


class LineRoutingEngineTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db_path = self.root / "workbench.sqlite3"
        self.repo_alpha = self.root / "alpha-app"
        self.repo_beta = self.root / "tk-partner"
        self.repo_gamma = self.root / "gamma-core"
        for d in (self.repo_alpha, self.repo_beta, self.repo_gamma):
            d.mkdir(parents=True, exist_ok=True)

        (self.repo_alpha / "AGENTS.md").write_text(
            "# Alpha Workbench\n支持 Bot 调度策略、工作线隔离、静默合并、输入框样式与 oMLX 本地模型管理。\n",
            encoding="utf-8",
        )
        (self.repo_alpha / "static").mkdir(exist_ok=True)
        (self.repo_alpha / "static" / "bot_console.js").write_text("// bot console\n", encoding="utf-8")

        (self.repo_beta / "README.md").write_text(
            "# Partner Portal\n处理达人建联、原申请待核实与资质审核流程。\n",
            encoding="utf-8",
        )
        (self.repo_gamma / "README.md").write_text(
            "# Gamma Core\nReal-time live translation pipeline and subtitle dubbing engine.\n",
            encoding="utf-8",
        )

        self.store = st.Store(self.root)
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
            db.execute("INSERT INTO lines(id, name) VALUES('line_alpha', 'alpha')")
            db.execute("INSERT INTO lines(id, name) VALUES('line_beta', 'acme-tkp')")
            db.execute("INSERT INTO lines(id, name) VALUES('line_gamma', 'acme-core')")
            line_context.save_line_context(db, {"line": "line_alpha", "root_path": str(self.repo_alpha)})
            line_context.save_line_context(db, {"line": "line_beta", "root_path": str(self.repo_beta)})
            line_context.save_line_context(db, {"line": "line_gamma", "root_path": str(self.repo_gamma)})

            # Seed historical tasks (intentionally imbalanced volume: 18 in alpha, 2 in beta, 2 in gamma)
            alpha_titles = [
                "Bot 输入框换行后样式错位修复",
                "智能调度策略与静默合并逻辑优化",
                "工作线选择器与本机 oMLX 模型开关排查",
                "Bot 任务管理验收列表交互优化",
            ]
            for i in range(16):
                t = alpha_titles[i % len(alpha_titles)]
                st.create_candidate(db, {"line": "line_alpha", "title": t, "body": t}, "手动", f"seed-a-{i}")
            st.create_candidate(
                db,
                {"line": "line_beta", "title": "核查原申请待核实状态异常", "body": "partner 资质审核回调延迟"},
                "手动",
                "seed-b-1",
            )
            st.create_candidate(
                db,
                {"line": "line_gamma", "title": "live translation 实时翻译延迟排查", "body": "subtitle pipeline lag"},
                "手动",
                "seed-g-1",
            )
        line_routing.invalidate_cache()

    def tearDown(self):
        line_routing.invalidate_cache()
        self._tmp.cleanup()

    def test_explicit_locked_line_always_wins(self):
        with self.store.read() as db:
            res = line_routing.analyze_line_routing(
                db,
                "tkp 原申请待核实怎么处理？",
                explicit_line="line_alpha",
                line_locked=True,
            )
        self.assertEqual(res["line"], "line_alpha")
        self.assertEqual(res["level"], "explicit")
        self.assertEqual(res["confidence"], 1.0)

    def test_unique_segment_and_root_basename_match(self):
        with self.store.read() as db:
            r1 = line_routing.analyze_line_routing(db, "tkp这个问题看下什么是原申请待核实？")
            r2 = line_routing.analyze_line_routing(db, "tk-partner 审核页面打不开")
        self.assertEqual(r1["line"], "line_beta")
        self.assertEqual(r1["level"], "high")
        self.assertTrue(r1["auto_assigned"])
        self.assertEqual(r2["line"], "line_beta")
        self.assertEqual(r2["level"], "high")

    def test_repo_file_and_folder_path_match(self):
        with self.store.read() as db:
            r_file = line_routing.analyze_line_routing(db, "static/bot_console.js 渲染时闪烁")
            r_dir = line_routing.analyze_line_routing(db, "帮我分析这个目录", ctx_paths=[str(self.repo_gamma)])
        self.assertEqual(r_file["line"], "line_alpha")
        self.assertEqual(r_file["level"], "high")
        self.assertEqual(r_dir["line"], "line_gamma")
        self.assertEqual(r_dir["level"], "high")

    def test_profile_bm25_matches_domain_terms_without_volume_bias(self):
        with self.store.read() as db:
            r_alpha = line_routing.analyze_line_routing(db, "智能调度策略和静默合并还有工作线配置都有点问题")
            r_gamma = line_routing.analyze_line_routing(db, "live translation 的字幕延迟排查一下")
            r_personal = line_routing.analyze_line_routing(db, "今天北京天气怎么样？帮我写一封请假邮件")
        self.assertEqual(r_alpha["line"], "line_alpha")
        self.assertIn(r_alpha["level"], ("high", "medium"))
        self.assertEqual(r_gamma["line"], "line_gamma")
        self.assertIn(r_gamma["level"], ("high", "medium"))
        self.assertEqual(r_personal["line"], "personal")
        self.assertEqual(r_personal["level"], "low")
        self.assertFalse(r_personal["auto_assigned"])

    def test_deictic_thread_continuity_without_polluting_general_queries(self):
        with self.store.tx() as db:
            th = bot_hub.ensure_bot_thread(db, store_root=self.root)
            cid = st.create_candidate(db, {"line": "line_alpha", "title": "输入框样式修复", "body": "输入框样式"}, "手动", "c-cont-1")
            st.confirm(db, [{"id": cid, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="输入框样式修复",
                target_line="line_alpha",
                candidate_id=cid,
                task_id=cid,
                confirmed=True,
                store_root=self.root,
            )
            r_deictic = line_routing.analyze_line_routing(
                db,
                "这里样式有点问题吧？",
                thread_id=th["id"],
                has_attachments=True,
            )
            r_general = line_routing.analyze_line_routing(
                db,
                "帮我查一下明天的高铁票价",
                thread_id=th["id"],
                has_attachments=False,
            )
        self.assertEqual(r_deictic["line"], "line_alpha")
        self.assertIn(r_deictic["level"], ("high", "medium"))
        self.assertEqual(r_general["line"], "personal")
        self.assertEqual(r_general["level"], "low")

    def test_candidate_run_auto_line_resolves_before_flow_and_attachments(self):
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with self.store.tx() as db:
            # Attachment initially uploaded under fallback line `personal`
            up = uploads.save_upload_bytes(db, self.root, "personal", png_bytes, "shot.png")
            out = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "auto_line": True,
                    "title": "tkp 原申请待核实修复",
                    "body": "tkp 这个页面点击提交后一直停在原申请待核实，帮我修复代码",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "attachments": [up["id"]],
                    "request_id": "req-auto-line-1",
                },
                store_root=self.root,
            )
            cand = st.one(db, "SELECT line, flow FROM candidates WHERE id=?", (out["id"],))
            task = st.one(db, "SELECT line FROM tasks WHERE id=?", (out["id"],))
            persisted_rt = line_routing.get_task_routing_decision(db, out["id"])
        self.assertEqual(out["line"], "line_beta")
        self.assertEqual(cand["line"], "line_beta")
        self.assertEqual(task["line"], "line_beta")
        # Because line resolved BEFORE infer_flow, line_beta has root_path -> flow is `build`!
        self.assertEqual(cand["flow"], "build")
        self.assertIsNotNone(persisted_rt)
        self.assertEqual(persisted_rt["line"], "line_beta")

    def test_reassign_task_line_updates_records_and_teaches_router(self):
        with self.store.tx() as db:
            th = bot_hub.ensure_bot_thread(db, store_root=self.root)
            out = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "auto_line": True,
                    "title": "星空巡航模式参数调优",
                    "body": "星空巡航模式在夜间切换时亮度抖动",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "req-reassign-1",
                },
                store_root=self.root,
            )
            self.assertEqual(out["line"], "personal")
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="星空巡航模式参数调优",
                target_line=out["line"],
                candidate_id=out["id"],
                task_id=out["id"],
                confirmed=True,
                routing_info=out.get("line_routing"),
                store_root=self.root,
            )
            secretary_prep.sync_matters_from_sources(db, store_root=self.root)

            # Reassign from personal -> line_gamma
            re_res = line_routing.reassign_task_line(db, out["id"], "line_gamma", record_learning=True)
            self.assertTrue(re_res["changed"])
            self.assertEqual(re_res["line"], "line_gamma")
            cand = st.one(db, "SELECT line FROM candidates WHERE id=?", (out["id"],))
            task = st.one(db, "SELECT line FROM tasks WHERE id=?", (out["id"],))
            self.assertEqual(cand["line"], "line_gamma")
            self.assertEqual(task["line"], "line_gamma")

            # Bot thread message card + text updated
            asst_msg = db.execute(
                "SELECT content, cards FROM agent_messages WHERE thread=? AND role='assistant' ORDER BY created DESC LIMIT 1",
                (th["id"],),
            ).fetchone()
            cards = json.loads(asst_msg["cards"])
            self.assertEqual(cards[0]["line"], "line_gamma")
            self.assertEqual(cards[0]["routing_level"], "explicit")
            self.assertIn("改派到 **acme-core**", asst_msg["content"])
            self.assertNotIn("不太确定归哪个项目", asst_msg["content"])
            self.assertNotIn("未识别到明确项目特征", asst_msg["content"])

            # Now a similar prompt automatically routes to line_gamma via learned correction memory!
            next_rt = line_routing.analyze_line_routing(db, "星空巡航模式切换亮度还是有抖动")
            self.assertEqual(next_rt["line"], "line_gamma")
            self.assertIn(next_rt["level"], ("high", "medium"))
            self.assertTrue(any(s["kind"] == "learned_correction" for s in next_rt["signals"]))

    def test_recent_active_other_project_never_hijacks_lexical_match_or_blindly_auto_assigns(self):
        with self.store.tx() as db:
            # Make line_beta actively running right now
            cid = st.create_candidate(
                db,
                {"line": "line_beta", "title": "资质审核任务", "body": "审核任务"},
                "手动",
                "c-active-beta",
            )
            st.confirm(db, [{"id": cid, "version": 1}])
            # Strong lexical match for line_alpha with attachment must NOT be hijacked by active line_beta
            r_alpha = line_routing.analyze_line_routing(
                db,
                "智能调度策略和静默合并还有工作线配置都有点问题",
                has_attachments=True,
            )
            self.assertEqual(r_alpha["line"], "line_alpha")
            self.assertIn(r_alpha["level"], ("high", "medium"))
            # Pure deictic screenshot with NO thread continuity must stay safe fallback (low) while suggesting line_beta
            r_deictic_no_th = line_routing.analyze_line_routing(
                db,
                "这里样式有点问题吧？",
                has_attachments=True,
            )
            self.assertEqual(r_deictic_no_th["line"], "personal")
            self.assertEqual(r_deictic_no_th["level"], "low")
            self.assertTrue(any(c["line"] == "line_beta" for c in r_deictic_no_th["candidates"]))
            # Filler phrase '排查一下' must not leak broken bigram '查一'
            r_clean = line_routing.analyze_line_routing(db, "live translation 的字幕延迟排查一下")
            self.assertEqual(r_clean["line"], "line_gamma")
            self.assertNotIn("查一", r_clean["reason"])

    def test_http_route_preview_and_reassign_endpoints(self):
        import urllib.request
        from http.server import ThreadingHTTPServer
        import threading

        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + st.digest("rt-api-test"), st.now() + 900))

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(self.store, local_desktop=True))
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            req_pair = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/pair",
                data=json.dumps({"code": "rt-api-test", "device": "rt-test"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_pair, timeout=8) as resp:
                raw_cookie = resp.headers.get("Set-Cookie") or ""
                cookie_hdr = raw_cookie.split(";", 1)[0]

            def _post(path: str, payload: dict) -> dict:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": cookie_hdr},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            prev = _post("/api/line/route-preview", {"text": "tkp 原申请待核实状态异常", "line_locked": False})
            self.assertEqual(prev["line"], "line_beta")
            self.assertEqual(prev["level"], "high")

            created = _post(
                "/api/candidate/run",
                {
                    "line": "personal",
                    "auto_line": True,
                    "title": "未明确归属任务",
                    "body": "量子校准器微调",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "http-rt-1",
                },
            )
            self.assertEqual(created["line"], "personal")

            moved = _post(
                "/api/task/reassign-line",
                {"id": created["id"], "line": "line_alpha", "record_learning": True},
            )
            self.assertTrue(moved["ok"])
            self.assertEqual(moved["line"], "line_alpha")
            self.assertTrue(moved["changed"])
            self.assertIn("state", moved)

            prev_after = _post("/api/line/route-preview", {"text": "量子校准器再次微调", "line_locked": False})
            self.assertEqual(prev_after["line"], "line_alpha")
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_reassign_updates_cand_attachments_and_auto_line_merge_realigns_uploads(self):
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with self.store.tx() as db:
            # 1. Task created in personal with attachment, then reassigned to line_gamma -> upload meta must follow
            up1 = uploads.save_upload_bytes(db, self.root, "personal", png_bytes, "rebind.png")
            out1 = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "auto_line": True,
                    "title": "未知项目截图",
                    "body": "星际跃迁引擎温度异常",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "attachments": [up1["id"]],
                    "request_id": "req-att-reassign-1",
                },
                store_root=self.root,
            )
            self.assertEqual(out1["line"], "personal")
            line_routing.reassign_task_line(db, out1["id"], "line_gamma", record_learning=False)
            up1_meta = json.loads(db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{up1['id']}",)).fetchone()["value"])
            self.assertEqual(up1_meta["line"], "line_gamma")

            # 2. Active task in line_beta + incoming auto_line request with personal-scoped attachment -> merge_into succeeds
            peer = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "line_beta",
                    "title": "tkp 原申请待核实修复",
                    "body": "tkp 原申请待核实页面修复代码",
                    "flow": "build",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "req-att-peer-1",
                },
                store_root=self.root,
            )
            up2 = uploads.save_upload_bytes(db, self.root, "personal", png_bytes, "merge_shot.png")
            merged = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "auto_line": True,
                    "collab_strategy": "merge_into",
                    "collab_target": peer["id"],
                    "title": "tkp 原申请待核实补充截图",
                    "body": "tkp 原申请待核实报错截图补充",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "attachments": [up2["id"]],
                    "request_id": "req-att-merge-1",
                },
                store_root=self.root,
            )
            self.assertTrue(merged.get("merged"))
            up2_meta = json.loads(db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{up2['id']}",)).fetchone()["value"])
            self.assertEqual(up2_meta["line"], "line_beta")

    def test_provider_supports_vision_and_multimodal_conversion(self):
        from workbench import providers

        self.assertTrue(providers.provider_supports_vision({"id": "gemini", "protocol": "gemini", "model": "gemini-2.5-flash"}))
        self.assertTrue(providers.provider_supports_vision({"id": "anthropic", "protocol": "anthropic", "model": "claude-sonnet-4-5"}))
        self.assertTrue(providers.provider_supports_vision({"id": "openai", "protocol": "openai", "model": "gpt-4o"}))
        self.assertTrue(providers.provider_supports_vision({"id": "qwen", "protocol": "openai", "model": "qwen2.5-vl-72b"}))
        self.assertFalse(providers.provider_supports_vision({"id": "deepseek", "protocol": "openai", "model": "deepseek-chat"}))
        self.assertFalse(providers.provider_supports_vision({"id": "deepseek", "protocol": "openai", "model": "deepseek-reasoner"}))
        self.assertFalse(providers.provider_supports_vision({"id": "qwen", "protocol": "openai", "model": "qwen-plus"}))

        mm_payload = {
            "model": "test-model",
            "messages": [
                {"role": "system", "content": "sys"},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "which project"},
                        {"type": "image_url", "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="}},
                    ],
                },
            ],
        }
        ant = providers._anthropic_request_from_openai(mm_payload)
        self.assertEqual(ant["messages"][0]["content"][1]["type"], "image")
        self.assertEqual(ant["messages"][0]["content"][1]["source"]["media_type"], "image/png")
        gem = providers._gemini_request_from_openai(mm_payload)
        self.assertEqual(gem["contents"][0]["parts"][1]["inlineData"]["mimeType"], "image/png")
        resp_req = providers._openai_responses_request_from_openai(mm_payload)
        self.assertEqual(resp_req["input"][0]["content"][1]["type"], "input_image")

    def test_ocr_text_overrides_thread_continuity_and_routes_accurately(self):
        with self.store.tx() as db:
            th = bot_hub.ensure_bot_thread(db, store_root=self.root)
            cid = st.create_candidate(db, {"line": "line_alpha", "title": "输入框样式修复", "body": "输入框样式"}, "手动", "c-ocr-1")
            st.confirm(db, [{"id": cid, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="输入框样式修复",
                target_line="line_alpha",
                candidate_id=cid,
                task_id=cid,
                confirmed=True,
                store_root=self.root,
            )
            # Generic user prompt + screenshot OCR text clearly showing acme-core / live translation
            res = line_routing.analyze_line_routing(
                db,
                "我看好多语言都没有国旗，在现在的系统里找不到匹配的资源吗？",
                thread_id=th["id"],
                has_attachments=True,
                ocr_text="acme-core · Live Translate\nLanguage list missing flag icons",
            )
        self.assertEqual(res["line"], "line_gamma")
        self.assertEqual(res["level"], "high")
        self.assertTrue(res["ocr_used"])
        self.assertFalse(res["needs_confirmation"])
        self.assertTrue(any(s["kind"].startswith("ocr_") for s in res["signals"]))

    def test_noisy_web_ui_ocr_stopwords_do_not_wash_out_brand_and_domain_match(self):
        # Add generic English UI words to unrelated repos so df=1 boilerplate would previously inflate them
        (self.repo_alpha / "README.md").write_text(
            "Free browser tools in real time, automatically off or on, two ways to continue.\n",
            encoding="utf-8",
        )
        (self.repo_beta / "AGENTS.md").write_text(
            "Contact sales pricing products solutions tools for two teams in it to up.\n",
            encoding="utf-8",
        )
        line_routing.invalidate_cache()
        noisy_ocr = (
            "• ACME\nProducts\nSolutions\nResources\nDevelopers\nEnterprise\nPricing\nContact sales\n"
            "Home > Tools > Live Translation\nUP TO 45% OFF\nExplore Pricing\n"
            "Start free in browser automatically with real-time subtitle dubbing pipeline\n"
            "Two languages continue both read or listen to it\n"
        )
        with self.store.read() as db:
            res = line_routing.analyze_line_routing(
                db,
                "这里有几个图标不见了，能排查一下资源吗？",
                has_attachments=True,
                ocr_text=noisy_ocr,
            )
        self.assertEqual(res["line"], "line_gamma")
        self.assertEqual(res["level"], "high")
        self.assertFalse(res["needs_confirmation"])
        self.assertTrue(any(s["kind"] == "ocr_alias" for s in res["signals"]))
        self.assertTrue(any(s["kind"] == "ocr_profile" for s in res["signals"]))

    def test_vision_llm_and_non_vision_fallback_and_uncertain_countdown(self):
        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        img_path = self.root / "dummy.png"
        img_path.write_bytes(png_bytes)

        # 1. Vision-capable model receives multimodal image_url payload and classifies with high confidence
        seen_payloads: list[dict] = []

        def _fake_vision_chat(payload: dict) -> dict:
            seen_payloads.append(payload)
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps({"line": "line_gamma", "confidence": 0.91, "reason": "界面为字幕翻译配置"})
                    }
                }]
            }

        with self.store.read() as db:
            r_vis = line_routing.analyze_line_routing(
                db,
                "这个页面的图标缺了好多",
                has_attachments=True,
                image_paths=[str(img_path)],
                ocr_text="",
                allow_ocr=False,
                allow_llm=True,
                provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                chat_fn=_fake_vision_chat,
            )
        self.assertEqual(r_vis["line"], "line_gamma")
        self.assertEqual(r_vis["level"], "high")
        self.assertTrue(r_vis["vision_used"])
        self.assertFalse(r_vis["needs_confirmation"])
        self.assertIsInstance(seen_payloads[0]["messages"][1]["content"], list)

        # 2. Non-vision model (deepseek-chat) sends text-only semantic call (no image_url)
        seen_non_vis: list[dict] = []

        def _fake_text_semantic(payload: dict) -> dict:
            seen_non_vis.append(payload)
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps({"line": "line_beta", "confidence": 0.85, "reason": "涉及达人合作流程"})
                    }
                }]
            }

        with self.store.read() as db:
            r_sem = line_routing.analyze_line_routing(
                db,
                "这个页面的流转一直卡住不推进",
                has_attachments=True,
                image_paths=[str(img_path)],
                ocr_text="KOL 商务邀约单：等待二次确认",
                allow_ocr=False,
                allow_llm=True,
                provider_cfg={"id": "deepseek", "protocol": "openai", "model": "deepseek-chat"},
                chat_fn=_fake_text_semantic,
            )
        self.assertEqual(r_sem["line"], "line_beta")
        self.assertTrue(r_sem["semantic_used"])
        self.assertFalse(r_sem["vision_used"])
        self.assertFalse(r_sem["needs_confirmation"])
        self.assertIsInstance(seen_non_vis[0]["messages"][1]["content"], str)

        # 3. When semantic LLM also returns uncertain -> needs_confirmation=True with 10s countdown + candidates
        def _fake_uncertain(_payload: dict) -> dict:
            return {
                "choices": [{
                    "message": {"content": json.dumps({"line": "uncertain", "confidence": 0.3, "reason": "信息不足"})}
                }]
            }

        with self.store.tx() as db:
            th = bot_hub.ensure_bot_thread(db, store_root=self.root)
            cid = st.create_candidate(db, {"line": "line_alpha", "title": "样式调整", "body": "样式"}, "手动", "c-unc-1")
            st.confirm(db, [{"id": cid, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="样式调整",
                target_line="line_alpha",
                candidate_id=cid,
                task_id=cid,
                confirmed=True,
                store_root=self.root,
            )
            # Soft-only thread continuity on unidentifiable screenshot -> asks user with 10s countdown defaulting to line_alpha
            r_soft = line_routing.analyze_line_routing(
                db,
                "这个页面图标怎么少了几个？",
                thread_id=th["id"],
                has_attachments=True,
                image_paths=[str(img_path)],
                ocr_text="",
                allow_ocr=False,
                allow_llm=True,
                provider_cfg={"id": "deepseek", "protocol": "openai", "model": "deepseek-chat"},
                chat_fn=_fake_uncertain,
            )
            # Zero-signal text prompt -> asks user with 10s countdown defaulting to personal
            r_low = line_routing.analyze_line_routing(
                db,
                "把这一组卡片顺序调一下",
                allow_ocr=False,
                allow_llm=True,
                provider_cfg={"id": "deepseek", "protocol": "openai", "model": "deepseek-chat"},
                chat_fn=_fake_uncertain,
            )
        self.assertEqual(r_soft["default_line"], "line_alpha")
        self.assertTrue(r_soft["needs_confirmation"])
        self.assertEqual(r_soft["auto_confirm_sec"], 10)
        self.assertGreaterEqual(len(r_soft["candidates"]), 3)
        self.assertTrue(r_soft["candidates"][0]["is_default"])

        self.assertEqual(r_low["default_line"], "personal")
        self.assertTrue(r_low["needs_confirmation"])
        self.assertEqual(r_low["auto_confirm_sec"], 10)
        self.assertTrue(any(c["line"] == "line_gamma" for c in r_low["candidates"]))

    def test_pre_dispatch_user_selection_records_learning_and_real_macos_vision_ocr(self):
        import subprocess
        import sys

        # 1. Pre-dispatch manual selection differing from default teaches router automatically
        with self.store.tx() as db:
            out = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "line_gamma",
                    "auto_line": True,
                    "title": "多语言国旗图标缺失排查",
                    "body": "语言下拉列表里很多语种没有国旗图标",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "req-user-choice-learn-1",
                    "routing_decision": {
                        "line": "line_gamma",
                        "line_name": "acme-core",
                        "level": "explicit",
                        "confirmed_by": "user",
                        "user_selected_from": "personal",
                        "reason": "已手动确认所属项目「acme-core」",
                    },
                },
                store_root=self.root,
            )
            self.assertEqual(out["line"], "line_gamma")
            rt_next = line_routing.analyze_line_routing(db, "多语言国旗图标资源补全")
            self.assertEqual(rt_next["line"], "line_gamma")
            self.assertTrue(any(s["kind"] == "learned_correction" for s in rt_next["signals"]))

        # 2. On macOS, verify real Apple Vision OCR on a synthetic screenshot routes via HTTP /api/line/route-preview
        if sys.platform == "darwin":
            synth_png = self.root / "synth_acme.png"
            make_jxa = (
                'ObjC.import("AppKit"); ObjC.import("Foundation");'
                'function run(argv) {'
                '  var img = $.NSImage.alloc.initWithSize($.NSMakeSize(720, 220));'
                '  img.lockFocus; $.NSColor.whiteColor.setFill; $.NSRectFill($.NSMakeRect(0,0,720,220));'
                '  var a = $({NSFont: $.NSFont.systemFontOfSize(32), NSForegroundColorAttributeName: $.NSColor.blackColor});'
                '  $("acme-core Live Translation").drawAtPointWithAttributes($.NSMakePoint(30, 120), a);'
                '  $("Language Flags Missing").drawAtPointWithAttributes($.NSMakePoint(30, 50), a);'
                '  img.unlockFocus;'
                '  var rep = $.NSBitmapImageRep.imageRepWithData(img.TIFFRepresentation);'
                '  rep.representationUsingTypeProperties(4, $.NSDictionary.dictionary).writeToFileAtomically(argv[0], true);'
                '  return "ok";'
                '}'
            )
            proc = subprocess.run(["osascript", "-l", "JavaScript", "-e", make_jxa, str(synth_png)], capture_output=True, text=True, timeout=8)
            if proc.returncode == 0 and synth_png.is_file():
                with self.store.tx() as db:
                    up = uploads.save_upload_bytes(db, self.root, "personal", synth_png.read_bytes(), "shot.png")
                rt_real = line_routing.analyze_line_routing_outside_tx(
                    self.store,
                    "这个界面看起来少了好多小图标，系统里找不到资源吗？",
                    attachment_ids=[up["id"]],
                    allow_ocr=True,
                    allow_llm=False,
                )
                self.assertEqual(rt_real["line"], "line_gamma")
                self.assertEqual(rt_real["level"], "high")
                self.assertTrue(rt_real["ocr_used"])
                self.assertEqual(rt_real["ocr_engine"], "apple_vision")
                self.assertFalse(rt_real["needs_confirmation"])

    def test_multilingual_ocr_unlocks_all_supported_languages_and_tokenization(self):
        import subprocess
        import sys
        from unittest import mock

        # 1. Non-ASCII multilingual tokenization preserves kana, hangul, cyrillic, arabic, thai, accented Latin
        terms = line_routing.extract_terms(
            "Français Tiếng Việt リアルタイム 한국어 субтитров ภาษาไทย العربية"
        )
        for expected in ("français", "tiếng", "việt", "リアルタイム", "한국어", "субтитров", "ภาษาไทย", "العربية"):
            self.assertIn(expected, terms)

        # 2. Tesseract fallback dynamically passes all installed language packs (excluding non-text osd/equ)
        seen_cmds: list[list[str]] = []

        def _fake_run(cmd, **_kwargs):
            seen_cmds.append(list(cmd))
            if "--list-langs" in cmd:
                return subprocess.CompletedProcess(
                    cmd,
                    0,
                    stdout="List of available languages in \"/usr/share/tessdata/\" (6):\nchi_sim\nchi_tra\neng\njpn\nkor\nosd\n",
                    stderr="",
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="한국어 翻訳 Live Translate", stderr="")

        dummy_img = self.root / "tess_multi.png"
        dummy_img.write_bytes(b"fake")
        line_routing._TESSERACT_LANGS_CACHE.clear()
        try:
            with mock.patch("shutil.which", return_value="/usr/local/bin/tesseract"), mock.patch(
                "subprocess.run", side_effect=_fake_run
            ):
                texts, engine = line_routing._ocr_images_tesseract([str(dummy_img)])
        finally:
            line_routing._TESSERACT_LANGS_CACHE.clear()
        self.assertEqual(engine, "tesseract")
        self.assertEqual(texts, ["한국어 翻訳 Live Translate"])
        ocr_cmd = [c for c in seen_cmds if "--list-langs" not in c][0]
        self.assertIn("-l", ocr_cmd)
        lang_spec = ocr_cmd[ocr_cmd.index("-l") + 1]
        self.assertEqual(lang_spec, "chi_sim+chi_tra+eng+jpn+kor")
        self.assertNotIn("osd", lang_spec)

        # 3. On macOS, verify real Apple Vision auto-detect recognizes non-EN/ZH scripts in a single pass
        if sys.platform == "darwin":
            multi_png = self.root / "synth_multilang.png"
            make_jxa = (
                'ObjC.import("AppKit"); ObjC.import("Foundation");'
                'function run(argv) {'
                '  var img = $.NSImage.alloc.initWithSize($.NSMakeSize(900, 320));'
                '  img.lockFocus; $.NSColor.whiteColor.setFill; $.NSRectFill($.NSMakeRect(0,0,900,320));'
                '  var a = $({NSFont: $.NSFont.systemFontOfSize(32), NSForegroundColorAttributeName: $.NSColor.blackColor});'
                '  $("한국어 실시간 번역").drawAtPointWithAttributes($.NSMakePoint(30, 230), a);'
                '  $("ภาษาไทย แปลภาษา").drawAtPointWithAttributes($.NSMakePoint(30, 140), a);'
                '  $("Русский перевод").drawAtPointWithAttributes($.NSMakePoint(30, 50), a);'
                '  img.unlockFocus;'
                '  var rep = $.NSBitmapImageRep.imageRepWithData(img.TIFFRepresentation);'
                '  rep.representationUsingTypeProperties(4, $.NSDictionary.dictionary).writeToFileAtomically(argv[0], true);'
                '  return "ok";'
                '}'
            )
            proc = subprocess.run(
                ["osascript", "-l", "JavaScript", "-e", make_jxa, str(multi_png)],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if proc.returncode == 0 and multi_png.is_file():
                ocr_res = line_routing.extract_image_ocr_text([str(multi_png)])
                self.assertEqual(ocr_res["engine"], "apple_vision")
                self.assertIn("한국어", ocr_res["text"])
                self.assertIn("ภาษาไทย", ocr_res["text"])
                self.assertIn("Русский", ocr_res["text"])


    def test_colloquial_routing_cue_and_warm_secretary_dispatch_copy(self):
        # 1. Structured signals map to natural one-line spoken cues without debug jargon
        cases = [
            ({"level": "high", "signals": [{"kind": "ocr_name", "label": "图中文字命中项目名「veeco」"}]}, "veeco", "看截图是 **veeco** 的界面"),
            ({"level": "high", "signals": [{"kind": "ocr_file", "label": "图中文字命中仓库文件 `bot.js`"}]}, "veeco", "看图里提到了 **veeco** 的文件"),
            ({"level": "high", "signals": [{"kind": "ocr_profile", "label": "图中文字命中项目特征「veeco、tiki」"}]}, "veeco", "看截图像是 **veeco** 这边的"),
            ({"level": "high", "signals": [{"kind": "profile_terms", "label": "命中项目特征「bot、任务、行中」"}]}, "veeco", "听着像是 **veeco** 这边的事"),
            ({"level": "high", "signals": [{"kind": "learned_correction", "label": "复用历史改派偏好「bot」"}]}, "veeco", "照你平时的习惯先归到 **veeco**"),
            ({"level": "high", "signals": [{"kind": "file_match", "label": "命中仓库文件 `static/bot.js`"}]}, "veeco", "看你提到了 **veeco** 里的文件"),
            ({"level": "medium", "signals": [{"kind": "thread_continuity", "label": "延续本对话近期「veeco」任务"}]}, "veeco", "顺着咱们刚才聊的 **veeco**"),
            ({"level": "explicit", "confirmed_by": "user", "reason": "已手动确认所属项目「veeco」"}, "veeco", "按你选的归到 **veeco**"),
            ({"level": "low", "confirmed_by": "countdown", "reason": "默认兜底"}, "个人工作", "先按默认的归到 **个人工作**"),
            ({"level": "low", "reason": "未识别到明确项目特征"}, "个人工作", ""),
        ]
        for info, lname, expected in cases:
            self.assertEqual(line_routing.format_colloquial_routing_cue(info, lname), expected)

        # 2. Consecutive dispatches in the same Bot thread stay warm, avoid robotic templates, and vary naturally
        with self.store.tx() as db:
            th = bot_hub.ensure_bot_thread(db, store_root=self.root)
            c1 = st.create_candidate(db, {"line": "line_alpha", "title": "为什么一切到进行中就切视图？", "body": "为什么一切到进行中就切视图？"}, "手动", "warm-1")
            st.confirm(db, [{"id": c1, "version": 1}])
            c2 = st.create_candidate(db, {"line": "line_alpha", "title": "这里的设计是什么意思？", "body": "这里的设计是什么意思？"}, "手动", "warm-2")
            st.confirm(db, [{"id": c2, "version": 1}])

            th1 = bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="为什么一切到进行中，视图就切换了？",
                target_line="line_alpha",
                candidate_id=c1,
                task_id=c1,
                confirmed=True,
                routing_info={
                    "level": "high",
                    "reason": "命中项目特征「bot、任务、行中」；复用历史改派偏好「bot、任务」",
                    "signals": [{"kind": "profile_terms", "label": "命中项目特征「bot、任务、行中」"}],
                },
                store_root=self.root,
            )
            msg1 = [m for m in th1["messages"] if m["role"] == "assistant"][-1]
            self.assertIn("听着像是 **alpha** 这边的事", msg1["content"])
            self.assertIn("查查", msg1["content"])
            for banned in ("预判：", "命中项目特征", "复用历史改派偏好", "行中", "我会直接在此对话内持续同步执行进度", "A1 自治边界"):
                self.assertNotIn(banned, msg1["content"])
            # Detailed provenance remains preserved on card metadata for hover tooltip
            self.assertIn("命中项目特征", msg1["cards"][0]["routing_reason"])

            th2 = bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="这里的设计是什么意思？就绪又是什么意思？",
                target_line="line_alpha",
                candidate_id=c2,
                task_id=c2,
                confirmed=True,
                routing_info={
                    "level": "high",
                    "reason": "图中文字命中项目名「alpha」；图中文字命中项目特征「alpha、bot」",
                    "signals": [{"kind": "ocr_name", "label": "图中文字命中项目名「alpha」"}],
                },
                store_root=self.root,
            )
            msg2 = [m for m in th2["messages"] if m["role"] == "assistant"][-1]
            self.assertIn("看截图是 **alpha** 的界面", msg2["content"])
            self.assertIn("看看", msg2["content"])
            self.assertNotEqual(msg1["content"], msg2["content"])
            self.assertNotIn("预判：", msg2["content"])

    def test_hard_signal_short_circuit_skips_llm_and_fuzzy_uses_rich_context_lowest_thinking(self):
        from workbench import providers

        # Seed rich entered project context (instructions + goal + knowledge) on line_gamma
        with self.store.tx() as db:
            line_context.save_line_context(
                db,
                {
                    "line": "line_gamma",
                    "root_path": str(self.repo_gamma),
                    "instructions": "负责多语种实时字幕翻译、声纹克隆与国旗图标资源维护。",
                },
            )
            db.execute(
                "INSERT INTO goals(id, line, title, metric, due) VALUES(?, ?, ?, ?, ?)",
                ("g-gamma-1", "line_gamma", "降低实时字幕端到端延迟至 800ms 内", "p95<800ms", ""),
            )
        line_routing.invalidate_cache()

        called = []

        def _spy_chat(payload: dict) -> dict:
            called.append(payload)
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps(
                            {
                                "line": "line_gamma",
                                "confidence": 0.92,
                                "reason": "匹配实时字幕与国旗资源说明",
                                "flow": "debug",
                                "tier": "L2",
                                "flow_reason": "涉及代码排查与回归验收",
                            },
                            ensure_ascii=False,
                        )
                    }
                }]
            }

        with self.store.read() as db:
            # 1. Hard signal (explicit project segment `tkp`) short-circuits in 0ms without calling LLM
            r_hard = line_routing.analyze_line_routing(
                db,
                "tkp 审核状态回调失败了帮我修一下",
                allow_llm=True,
                provider_cfg={"id": "gemini", "protocol": "gemini", "model": "gemini-2.5-flash"},
                chat_fn=_spy_chat,
            )
            self.assertEqual(r_hard["line"], "line_beta")
            self.assertEqual(r_hard["dispatch_mode"], "hard_signal")
            self.assertEqual(len(called), 0)

            # 2. Fuzzy prompt with NO hard signal invokes Gemini at lowest thinking (_effort=none, _thinking_budget=0)
            #    with rich entered project context (instructions + goals + doc_summary) in prompt!
            r_fuzzy = line_routing.analyze_line_routing(
                db,
                "语种切换时声纹跟画面总是慢一拍，还要排查国旗缺失并做回归验收",
                focused_line="line_alpha",  # even if another project is focused, high-conf model wins!
                allow_llm=True,
                provider_cfg={"id": "gemini", "protocol": "gemini", "model": "gemini-2.5-flash"},
                chat_fn=_spy_chat,
            )
        self.assertEqual(len(called), 1)
        sent = called[0]
        self.assertEqual(sent["_effort"], "none")
        self.assertEqual(sent["_thinking_budget"], 0)
        gem_wire = providers._gemini_request_from_openai(sent)
        self.assertEqual(gem_wire["generationConfig"]["thinkingConfig"]["thinkingBudget"], 0)
        usr_prompt = str(sent["messages"][1]["content"])
        self.assertIn("声纹克隆与国旗图标资源维护", usr_prompt)
        self.assertIn("降低实时字幕端到端延迟", usr_prompt)

        self.assertEqual(r_fuzzy["line"], "line_gamma")
        self.assertEqual(r_fuzzy["level"], "high")
        self.assertEqual(r_fuzzy["dispatch_mode"], "semantic_model")
        self.assertTrue(r_fuzzy["semantic_used"])
        # Synonym "debug" normalizes cleanly to "build"
        self.assertEqual(r_fuzzy["suggested_flow"], "build")
        self.assertEqual(r_fuzzy["suggested_tier"], "L2")
        self.assertEqual(r_fuzzy["router_effort"], "none")

        # 3. Verify Anthropic & OpenAI protocol lowest-thinking payloads
        self.assertEqual(line_routing._api_lowest_effort({"protocol": "anthropic"}), "none")
        self.assertEqual(line_routing._api_lowest_effort({"protocol": "gemini"}), "none")
        self.assertEqual(line_routing._api_lowest_effort({"protocol": "openai"}), "minimal")
        ant_wire = providers._anthropic_request_from_openai(
            {"model": "claude-sonnet-4-5", "_effort": "none", "_thinking_budget": 0, "messages": [{"role": "user", "content": "hi"}]}
        )
        self.assertNotIn("thinking", ant_wire)

    def test_same_engine_cli_routing_no_tools_lowest_thinking_and_model_authority(self):
        from unittest import mock

        png_bytes = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        img_path = self.root / "ui_bug.png"
        img_path.write_bytes(png_bytes)

        # 1. Antigravity model rebasing maps -high / -xhigh / -max and heavy orchestrator variants to -low
        self.assertEqual(line_routing._rebase_cli_low_model("antigravity", "gemini-4-neon-high"), "gemini-4-neon-low")
        self.assertEqual(line_routing._rebase_cli_low_model("antigravity", "gemini-4-neon-max"), "gemini-4-neon-low")
        self.assertEqual(line_routing._rebase_cli_low_model("antigravity", "gemini-pro-orchestrator"), "gemini-4-carbon-low")
        self.assertEqual(line_routing._rebase_cli_low_model("antigravity", "gemini-pro-orchestrator-neon"), "gemini-4-neon-low")
        self.assertEqual(line_routing._rebase_cli_low_model("antigravity", "gemini-pro-orchestrator-argon"), "gemini-4-carbon-low")
        self.assertEqual(line_routing._rebase_cli_low_model("codex", "gpt-5.4"), "gpt-5.4")

        # 2. Strict same-engine CLI resolution + no_tools=True + effort=low + native image passthrough
        seen_cli_reqs: list[dict] = []

        def _fake_cli_runner(req: dict) -> dict:
            seen_cli_reqs.append(req)
            return {
                "mode": "vision",
                "model": "gemini-4-neon-low",
                "text": json.dumps(
                    {
                        "line": "line_gamma",
                        "confidence": 0.90,
                        "reason": "截图为多语种字幕界面",
                        "title": "修复字幕语言切换",
                        "flow": "build",
                        "tier": "L2",
                        "flow_reason": "需修复并独立验收",
                    },
                    ensure_ascii=False,
                ),
            }

        with mock.patch("workbench.providers.is_cli_agent_enabled", return_value=True), mock.patch(
            "workbench.agents._resolve_binary", return_value="/usr/local/bin/agy"
        ):
            with self.store.read() as db:
                eng = line_routing._resolve_routing_engine(
                    db,
                    self.root,
                    agent="antigravity",
                    model_params={"model": "gemini-4-neon-high"},
                )
                self.assertIsNotNone(eng)
                self.assertEqual(eng["kind"], "cli")
                self.assertEqual(eng["cli_id"], "antigravity")
                self.assertEqual(eng["model"], "gemini-4-neon-high")
                self.assertTrue(eng["supports_vision"])

                r_cli = line_routing.analyze_line_routing(
                    db,
                    "这个页面的按钮位置歪了，顺便排查下原因",
                    focused_line="line_alpha",
                    has_attachments=True,
                    image_paths=[str(img_path)],
                    allow_ocr=True,
                    allow_llm=True,
                    agent="antigravity",
                    model_params={"model": "gemini-4-neon-high"},
                    cli_runner_fn=_fake_cli_runner,
                )

        self.assertEqual(len(seen_cli_reqs), 1)
        self.assertTrue(seen_cli_reqs[0]["no_tools"])
        self.assertEqual(seen_cli_reqs[0]["effort"], "low")
        self.assertEqual(seen_cli_reqs[0]["cli_id"], "antigravity")
        self.assertEqual(seen_cli_reqs[0]["image_paths"], [str(img_path)])
        self.assertEqual(r_cli["line"], "line_gamma")
        self.assertEqual(r_cli["dispatch_mode"], "multimodal_model")
        self.assertTrue(r_cli["vision_used"])
        self.assertFalse(r_cli["ocr_used"])  # Native vision skips redundant local OCR!
        self.assertEqual(r_cli["router_engine"], "antigravity")
        self.assertEqual(r_cli["router_model"], "gemini-4-neon-low")
        self.assertEqual(r_cli["suggested_title"], "修复字幕语言切换")
        self.assertEqual(r_cli["suggested_flow"], "build")
        self.assertEqual(r_cli["suggested_tier"], "L2")

        # 3. High-confidence "personal" model judgment beats noisy focused_context, and "uncertain" asks user!
        line_routing.invalidate_cache()
        with self.store.read() as db:
            r_pers = line_routing.analyze_line_routing(
                db,
                "帮我安排一下这周末的家庭旅行计划",
                focused_line="line_alpha",
                allow_llm=True,
                provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                chat_fn=lambda _p: {
                    "choices": [{
                        "message": {
                            "content": json.dumps({"line": "personal", "confidence": 0.92, "reason": "个人旅行安排", "flow": "chat", "tier": "L0"})
                        }
                    }]
                },
            )
            r_unc_focus = line_routing.analyze_line_routing(
                db,
                "把这个顺序调一下吧",
                focused_line="line_alpha",
                allow_llm=True,
                provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                chat_fn=lambda _p: {
                    "choices": [{
                        "message": {
                            "content": json.dumps({"line": "uncertain", "confidence": 0.30, "reason": "指代不明"})
                        }
                    }]
                },
            )
            r_unc_lexical = line_routing.analyze_line_routing(
                db,
                "这个页面的界面排版和状态同步有点怪",
                focused_line="line_alpha",
                allow_llm=True,
                provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                chat_fn=lambda _p: {
                    "choices": [{
                        "message": {
                            "content": json.dumps({"line": "uncertain", "confidence": 0.25, "reason": "描述偏泛难以区分项目"})
                        }
                    }]
                },
            )
        self.assertEqual(r_pers["line"], "personal")
        self.assertEqual(r_pers["suggested_flow"], "quick")
        self.assertEqual(r_pers["suggested_tier"], "L0")
        self.assertFalse(r_pers["needs_confirmation"])
        self.assertTrue(r_unc_focus["needs_confirmation"])
        self.assertEqual(r_unc_focus["default_line"], "line_alpha")
        self.assertTrue(r_unc_lexical["needs_confirmation"])
        self.assertEqual(r_unc_lexical["auto_confirm_sec"], 10)

    def test_candidate_run_adopts_multimodal_router_suggested_flow_and_tier(self):
        from workbench import smart_routing

        with self.store.tx() as db:
            out = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "line_gamma",
                    "auto_line": True,
                    "title": "字幕与语言图标体验优化",
                    "body": "帮我看看这里为什么显示不对",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "req-mm-flow-tier-1",
                    "routing_decision": {
                        "line": "line_gamma",
                        "line_name": "acme-core",
                        "level": "high",
                        "confidence": 0.94,
                        "vision_used": True,
                        "semantic_used": False,
                        "dispatch_mode": "multimodal_model",
                        "suggested_flow": "build",
                        "suggested_tier": "L2",
                        "flow_reason": "截图定位代码改动并需独立验收",
                        "router_engine": "codex",
                        "router_model": "gpt-5.4",
                        "router_effort": "low",
                        "reason": "图文调度：截图为字幕配置页",
                    },
                },
                store_root=self.root,
            )
            cand = st.one(db, "SELECT line, flow FROM candidates WHERE id=?", (out["id"],))
            disp = smart_routing.get_task_dispatch(db, out["id"])
            phases = json.loads(db.execute("SELECT value FROM meta WHERE key=?", ("task_phases:" + out["id"],)).fetchone()["value"])
        self.assertEqual(cand["line"], "line_gamma")
        self.assertEqual(cand["flow"], "build")
        self.assertIsNotNone(disp)
        self.assertEqual(disp["tier"], "L2")
        self.assertEqual(phases, ["研发与实现", "独立验收"])

    def test_bot_dispatch_reuses_outside_tx_multimodal_decision_and_flow_tier(self):
        from workbench import bot_hub, smart_routing

        pre_rt = {
            "line": "line_gamma",
            "line_name": "acme-core",
            "level": "high",
            "confidence": 0.91,
            "matched_specifically": True,
            "vision_used": True,
            "semantic_used": False,
            "dispatch_mode": "multimodal_model",
            "suggested_flow": "build",
            "suggested_tier": "L2",
            "flow_reason": "截图指向代码修改且需独立验收",
            "router_engine": "antigravity",
            "router_model": "gemini-4-neon-low",
            "router_effort": "low",
            "reason": "图文调度：命中字幕核心库",
        }
        with self.store.tx() as db:
            res = bot_hub.dispatch_message(
                db,
                {
                    "text": "帮我看看这里怎么改比较合理",
                    "mode": "task",
                    "agent": "antigravity",
                },
                store_root=self.root,
                routing_decision=pre_rt,
            )
            cid = res["candidate"]["id"]
            self.assertEqual(res["line"], "line_gamma")
            self.assertEqual(res["candidate"]["flow"], "build")
            self.assertEqual(res["line_routing"]["router_effort"], "low")
            # Confirming the candidate preserves `_auto_flow_inferred` and picks up `suggested_tier="L2"`
            st.confirm(db, [{"id": cid, "version": 1}])
            disp = smart_routing.get_task_dispatch(db, cid)
            phases = json.loads(db.execute("SELECT value FROM meta WHERE key=?", ("task_phases:" + cid,)).fetchone()["value"])
        self.assertIsNotNone(disp)
        self.assertEqual(disp["tier"], "L2")
        self.assertEqual(phases, ["研发与实现", "独立验收"])

    def test_bot_dispatch_binds_and_realigns_attachments_and_downscales_cli_images(self):
        from workbench import bot_hub, uploads

        # 1. Small 1x1 PNG uploaded under personal fallback gets realigned + bound on bot_hub.dispatch_message
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00"
            b"\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with self.store.tx() as db:
            up = uploads.save_upload_bytes(db, self.root, "personal", tiny_png, "screen.png")
            aid = str(up["id"])
            res = bot_hub.dispatch_message(
                db,
                {
                    "text": "帮我看看这张图怎么改",
                    "mode": "task",
                    "agent": "codex",
                    "attachment_ids": [aid],
                },
                store_root=self.root,
                routing_decision={
                    "line": "line_gamma",
                    "line_name": "acme-core",
                    "level": "high",
                    "confidence": 0.9,
                    "matched_specifically": True,
                    "vision_used": True,
                    "semantic_used": False,
                    "dispatch_mode": "multimodal_model",
                    "suggested_flow": "build",
                    "suggested_tier": "L2",
                },
            )
            cid = res["candidate"]["id"]
            up_meta = json.loads(db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()["value"])
            bound = json.loads(db.execute("SELECT value FROM meta WHERE key=?", (f"cand_attachments:{cid}",)).fetchone()["value"])
        self.assertEqual(up_meta["line"], "line_gamma")
        self.assertEqual([b["id"] for b in bound], [aid])

        # 2. _prepare_image_path_for_cli leaves small images untouched and caches compact thumbnails for oversize images
        small_path = self.root / "tiny.png"
        small_path.write_bytes(tiny_png)
        cache_dir = self.root / "router_cwd"
        cache_dir.mkdir(exist_ok=True)
        self.assertEqual(line_routing._prepare_image_path_for_cli(str(small_path), cache_dir), str(small_path))

    def test_trivial_greeting_short_circuits_and_suggested_domain_guides_auto_agent(self):
        from workbench import providers, smart_routing
        import urllib.error
        from unittest import mock

        called = []

        def _never_called(payload: dict) -> dict:
            called.append(payload)
            return {"choices": [{"message": {"content": "{}"}}]}

        with self.store.read() as db:
            r_hi = line_routing.analyze_line_routing(
                db,
                "你好！",
                allow_llm=True,
                provider_cfg={"id": "gemini", "protocol": "gemini", "model": "gemini-2.5-flash"},
                chat_fn=_never_called,
            )
        self.assertEqual(len(called), 0)
        self.assertEqual(r_hi["line"], "personal")
        self.assertEqual(r_hi["dispatch_mode"], "hard_signal")
        self.assertEqual(r_hi["suggested_flow"], "quick")
        self.assertEqual(r_hi["suggested_tier"], "L0")
        self.assertEqual(r_hi["suggested_domain"], "quick")
        self.assertFalse(r_hi["needs_confirmation"])

        # Multimodal router emits domain="code" for a fuzzy screenshot bug -> auto agent routing respects it
        with self.store.tx() as db:
            out = server.mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "line_gamma",
                    "auto_line": True,
                    "title": "页面异常排查",
                    "body": "点完还是跳回首页，顺便帮我改掉",
                    "flow": "auto",
                    "agent": "auto",
                    "reviewer": "auto",
                    "request_id": "req-mm-domain-code-1",
                    "routing_decision": {
                        "line": "line_gamma",
                        "line_name": "acme-core",
                        "level": "high",
                        "confidence": 0.93,
                        "vision_used": True,
                        "semantic_used": False,
                        "dispatch_mode": "multimodal_model",
                        "suggested_flow": "build",
                        "suggested_tier": "L2",
                        "suggested_domain": "code",
                        "flow_reason": "截图定位路由重定向缺陷",
                        "router_engine": "codex",
                        "router_model": "gpt-5.4",
                        "router_effort": "low",
                        "reason": "图文调度：命中项目前端路由问题",
                    },
                },
                store_root=self.root,
            )
            cand = st.one(db, "SELECT * FROM candidates WHERE id=?", (out["id"],))
            route_meta: dict = {}
            chosen = st._resolve_auto_agent(
                db,
                dict(cand),
                {"antigravity", "codex", "claude"},
                [{"id": "att1", "filename": "bug.png"}],
                [],
                is_plan=False,
                is_review=False,
                route_meta_out=route_meta,
            )
        self.assertEqual(route_meta.get("domain"), "code")
        self.assertEqual(chosen, "codex")

        # Stepped lowest-thinking fallback: Gemini thinkingBudget=0 -> 128 on HTTP 400
        gem_bodies: list[dict] = []

        class _FakeResp:
            def __init__(self, body: bytes):
                self._body = body

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=10):
            body = json.loads(req.data.decode("utf-8"))
            gem_bodies.append(body)
            if len(gem_bodies) == 1:
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, None)
            return _FakeResp(json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode("utf-8"))

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            res_gem = providers.call_provider_chat(
                {"id": "gemini", "protocol": "gemini", "base_url": "https://example.invalid/v1beta", "api_key": "k", "model": "gemini-2.5-pro"},
                {"model": "gemini-2.5-pro", "_effort": "none", "_thinking_budget": 0, "messages": [{"role": "user", "content": "hi"}]},
                timeout=5,
                hard_timeout=True,
            )
        self.assertEqual(res_gem["choices"][0]["message"]["content"], "ok")
        self.assertEqual(gem_bodies[0]["generationConfig"]["thinkingConfig"]["thinkingBudget"], 0)
        self.assertEqual(gem_bodies[1]["generationConfig"]["thinkingConfig"]["thinkingBudget"], 128)

        # Stepped lowest-thinking fallback: openai_responses reasoning.effort="minimal" -> "low" on HTTP 400
        resp_bodies: list[dict] = []

        def _fake_urlopen_oai(req, timeout=10):
            body = json.loads(req.data.decode("utf-8"))
            resp_bodies.append(body)
            if len(resp_bodies) == 1:
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, None)
            return _FakeResp(json.dumps({"output_text": "ok"}).encode("utf-8"))

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen_oai):
            res_oai = providers.call_provider_chat(
                {"id": "openai", "protocol": "openai_responses", "base_url": "https://example.invalid/v1", "api_key": "k", "model": "o4-mini"},
                {"model": "o4-mini", "_effort": "minimal", "messages": [{"role": "user", "content": "hi"}]},
                timeout=5,
                hard_timeout=True,
            )
        self.assertEqual(res_oai["choices"][0]["message"]["content"], "ok")
        self.assertEqual(resp_bodies[0]["reasoning"]["effort"], "minimal")
        self.assertEqual(resp_bodies[1]["reasoning"]["effort"], "low")

    def test_habits_context_dispatch_domain_image_only_bot_and_claude_effort_fallback(self):
        """Line-bound habits enrich LLM prompt; task_dispatch preserves suggested_domain;
        /api/bot/dispatch supports image-only & semantic build intent; Claude CLI retries without --effort."""
        from http.server import ThreadingHTTPServer
        import threading
        from unittest import mock
        import urllib.request
        from workbench import bot_hub, secretary_store, smart_routing, uploads
        from workbench.server import handler, mutate
        from workbench.store import digest, now

        # 1. Line-bound habit instruction is injected into the LLM catalog prompt even when image is attached
        png_1x1 = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
            b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with self.store.tx() as db:
            secretary_store.create_habit(
                db,
                {
                    "line": "line_beta",
                    "kind": "routing",
                    "title": "字幕语音克隆归入 Beta",
                    "instruction_text": "凡是涉及跨境短视频配音与字幕对齐的截图归到 acme-tkp",
                    "match": {"keywords": ["配音对齐"]},
                },
            )
            up_img = uploads.save_upload_bytes(db, self.root, "personal", png_1x1, "clip.png")
        line_routing.invalidate_cache()

        seen_prompts: list[str] = []

        def _fake_chat(payload: dict) -> dict:
            msgs = payload.get("messages") or []
            u = msgs[-1].get("content") if msgs else ""
            txt = u[0]["text"] if isinstance(u, list) and u else str(u)
            seen_prompts.append(txt)
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "line": "line_beta",
                            "confidence": 0.91,
                            "reason": "命中项目配音对齐习惯",
                            "flow": "build",
                            "tier": "L2",
                            "domain": "browser",
                            "flow_reason": "截图定位页面交互问题",
                        })
                    }
                }]
            }

        with self.store.read() as db:
            r_hab = line_routing.analyze_line_routing(
                db,
                "看看这个界面怎么调",
                attachment_ids=[up_img["id"]],
                store_root=self.root,
                allow_ocr=False,
                allow_llm=True,
                provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                chat_fn=_fake_chat,
            )
        self.assertEqual(r_hab["line"], "line_beta")
        self.assertEqual(r_hab["suggested_domain"], "browser")
        self.assertTrue(seen_prompts and "习惯:" in seen_prompts[0] and "跨境短视频配音" in seen_prompts[0])

        # 2. task_dispatch persisted on candidate confirm preserves suggested_domain ("browser")
        with self.store.tx() as db:
            cand_out = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "line_beta",
                    "auto_line": True,
                    "title": "调一下交互",
                    "body": "调一下交互",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "req-sug-domain-disp-1",
                    "routing_decision": r_hab,
                },
                store_root=self.root,
            )
            saved_disp = smart_routing.get_task_dispatch(db, cand_out["id"])
        self.assertIsNotNone(saved_disp)
        self.assertEqual(saved_disp["domain"], "browser")
        self.assertEqual(saved_disp["tier"], "L2")

        # 3. /api/bot/dispatch supports image-only submissions AND semantic suggested_flow="build" on short text
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-disp-mm"), now() + 900))
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store))
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            req_pair = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/pair",
                data=json.dumps({"code": "bot-disp-mm", "device": "t"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_pair, timeout=5) as resp:
                cookie_hdr = (resp.headers.get("Set-Cookie") or "").split(";", 1)[0]

            def _post(path: str, body: dict) -> dict:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": cookie_hdr},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            fake_mm_dec = {
                "line": "line_gamma",
                "line_name": "acme-core",
                "confidence": 0.92,
                "level": "high",
                "auto_assigned": True,
                "matched_specifically": True,
                "vision_used": True,
                "semantic_used": False,
                "dispatch_mode": "multimodal_model",
                "suggested_flow": "build",
                "suggested_tier": "L2",
                "suggested_domain": "code",
                "flow_reason": "截图报错修复",
                "reason": "图文调度：命中核心服务报错",
            }
            from workbench import secretary_pulse
            def vote(**decision):
                return json.dumps(decision), "cli-light:stub", "fixture"
            with (mock.patch.object(line_routing, "analyze_line_routing_outside_tx", return_value=fake_mm_dec),
                  mock.patch.object(line_routing, "extract_image_ocr_text", return_value={"text":"acme-core"}),
                  mock.patch.object(secretary_pulse,"run_cli_light_qa_turn", side_effect=[
                      vote(intent="chat", answer="这是一个操作提示"),
                      vote(intent="execute", request="点不动了", summary="修复点按响应", flow="build", constraints=[]),
                      vote(intent="execute", request="点不动了"),
                      vote(intent="chat", answer="崩溃是程序意外退出。"),
                  ]) as model):
                res_img_only = _post("/api/bot/dispatch", {"text": "", "attachment_ids": [up_img["id"]]})
                res_short_sem = _post("/api/bot/dispatch", {"text": "点不动了"})
                negative = _post("/api/bot/dispatch", {"text":"请不要修复任何东西，只解释崩溃这个词。"})
            self.assertEqual(model.call_count,4)
            self.assertEqual(len(model.call_args_list[0].kwargs["image_paths"]),1)
            self.assertEqual(res_img_only["route"], "thread")
            self.assertNotIn("candidate", res_img_only)
            self.assertNotIn("candidate", negative)
            self.assertIn("程序意外退出", negative["reply"])
            self.assertEqual(res_short_sem["route"], "candidate")
            self.assertEqual(res_short_sem["line"], "line_gamma")
            self.assertEqual(res_short_sem["candidate"]["flow"], "build")
        finally:
            httpd.shutdown()
            httpd.server_close()

        # 4. Claude CLI retries once without --effort when --effort low is rejected
        cli_cmds: list[list[str]] = []

        def _fake_subproc_run(cmd, **kwargs):
            cli_cmds.append(list(cmd))
            if "--effort" in cmd:
                return mock.Mock(returncode=2, stdout="", stderr="unknown option: --effort")
            return mock.Mock(
                returncode=0,
                stdout=json.dumps({"line": "line_alpha", "confidence": 0.9, "reason": "ok", "flow": "build", "tier": "L1"}),
                stderr="",
            )

        with mock.patch("subprocess.run", side_effect=_fake_subproc_run):
            parsed, mode, _ = line_routing._run_cli_line_routing(
                engine_spec={"kind": "cli", "cli_id": "claude", "agent": "claude", "bin": "/usr/bin/true", "model": "claude-sonnet-4-6"},
                sys_prompt="sys",
                user_prompt="usr",
                image_paths=[],
                timeout_sec=10.0,
            )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["line"], "line_alpha")
        self.assertEqual(mode, "semantic")
        self.assertEqual(len(cli_cmds), 2)
        self.assertIn("--effort", cli_cmds[0])
        self.assertNotIn("--effort", cli_cmds[1])

    def test_hyphenated_prefix_project_name_short_circuits_and_vision_overrides_text_habit(self):
        from workbench import secretary_store, uploads

        # Seed a sibling project whose name starts with an existing project's name ("alpha" vs "alpha-ops")
        repo_ops = self.root / "alpha-ops"
        repo_ops.mkdir(parents=True, exist_ok=True)
        (repo_ops / "README.md").write_text("# Alpha Ops\n负责发布公告与运营排期。\n", encoding="utf-8")
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00"
            b"\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id, name) VALUES('line_alpha_ops', 'alpha-ops')")
            line_context.save_line_context(db, {"line": "line_alpha_ops", "root_path": str(repo_ops)})
            secretary_store.create_habit(
                db,
                {
                    "line": "line_alpha",
                    "kind": "routing",
                    "title": "样式调整习惯",
                    "instruction_text": "提到样式与输入框时默认归入 alpha",
                    "match": {"keywords": ["样式错位"]},
                },
            )
            up_img = uploads.save_upload_bytes(db, self.root, "personal", tiny_png, "gamma_shot.png")
        line_routing.invalidate_cache()

        called: list[dict] = []

        def _spy_chat(payload: dict) -> dict:
            called.append(payload)
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "line": "line_gamma",
                            "confidence": 0.92,
                            "reason": "截图明确为 acme-core 字幕页",
                            "flow": "build",
                            "tier": "L1",
                            "domain": "code",
                        })
                    }
                }]
            }

        with self.store.read() as db:
            # 1. Exact hyphenated name "alpha-ops" must NOT collide with prefix project "alpha" -> 0ms hard_signal
            r_ops = line_routing.analyze_line_routing(
                db,
                "alpha-ops 发版公告文案润色一下",
                allow_llm=True,
                provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                chat_fn=_spy_chat,
            )
            # 2. Explicitly mentioning BOTH "alpha-ops" and "alpha" separately keeps both hard signals
            #    so it MUST NOT hard-signal short-circuit (hands off to LLM or ambiguous fallback)
            r_both = line_routing.analyze_line_routing(
                db,
                "alpha-ops 和 alpha 同步一下节奏",
                allow_llm=False,
            )
            # 3. Cross-project screenshot + text hitting another line's habit + lexical profile:
            #    high-confidence vision model (>=0.75) dampens the text habit + lexical noise and wins!
            r_vis = line_routing.analyze_line_routing(
                db,
                "这个输入框样式错位和智能调度策略感觉怪怪的，看截图",
                attachment_ids=[up_img["id"]],
                store_root=self.root,
                allow_ocr=False,
                allow_llm=True,
                provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                chat_fn=_spy_chat,
            )
        self.assertEqual(r_ops["line"], "line_alpha_ops")
        self.assertEqual(r_ops["level"], "high")
        self.assertEqual(r_ops["dispatch_mode"], "hard_signal")
        self.assertNotEqual(r_both["dispatch_mode"], "hard_signal")
        self.assertEqual({c["line"] for c in r_both["candidates"][:2]}, {"line_alpha_ops", "line_alpha"})
        self.assertEqual(len(called), 1)  # Only r_vis invoked the multimodal model
        self.assertEqual(r_vis["line"], "line_gamma")
        self.assertEqual(r_vis["level"], "high")
        self.assertTrue(r_vis["vision_used"])

    def test_knowledge_sources_schema_injection_and_blind_semantic_uncertain_ocr_fallback(self):
        """Real knowledge_sources columns (name/locator/content/enabled) feed routing catalog,
        and when native vision fails into blind text-only uncertain, local OCR still rescues routing."""
        import base64
        from unittest import mock
        from workbench import uploads

        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with self.store.tx() as db:
            db.execute(
                """INSERT INTO knowledge_sources(id, line, name, provider, locator, enabled, writable, content)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    "ks_beta_1",
                    "line_beta",
                    "星图结算对账规范",
                    "feishu",
                    "wiki://beta-settlement",
                    1,
                    0,
                    "包含发票回执归档与跨币种对账流程",
                ),
            )
            db.execute(
                """INSERT INTO knowledge_sources(id, line, name, provider, locator, enabled, writable, content)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    "ks_beta_disabled",
                    "line_beta",
                    "已停用废弃草稿",
                    "feishu",
                    "wiki://deprecated",
                    0,
                    0,
                    "不应注入",
                ),
            )
            up_img = uploads.save_upload_bytes(db, self.root, "personal", png_1x1, "blind_fallback.png")
        line_routing.invalidate_cache()

        seen_prompts: list[str] = []

        def _fail_vision_then_uncertain_text(payload):
            msgs = payload.get("messages") or []
            user_content = msgs[-1].get("content") if msgs else ""
            if isinstance(user_content, list):
                # Simulate native vision endpoint rejecting image payload
                raise RuntimeError("vision rejected")
            seen_prompts.append(str(user_content))
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "line": "uncertain",
                            "confidence": 0.2,
                            "reason": "缺少图片信息无法确定",
                            "flow": "brief",
                            "tier": "L1",
                            "domain": "vision",
                        })
                    }
                }]
            }

        ocr_calls: list[list[str]] = []

        def _fake_ocr(paths, timeout_sec=4.5):
            ocr_calls.append(list(paths))
            return {"text": "acme-tkp 结算页面 报错 502", "engine": "apple_vision", "image_count": len(paths), "cached": False}

        with mock.patch.object(line_routing, "extract_image_ocr_text", side_effect=_fake_ocr):
            with self.store.read() as db:
                res = line_routing.analyze_line_routing(
                    db,
                    "帮忙看看这个报错截图",
                    attachment_ids=[up_img["id"]],
                    store_root=self.root,
                    allow_ocr=True,
                    allow_llm=True,
                    provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                    chat_fn=_fail_vision_then_uncertain_text,
                )

        self.assertEqual(len(seen_prompts), 1)
        self.assertIn("星图结算对账规范", seen_prompts[0])
        self.assertNotIn("已停用废弃草稿", seen_prompts[0])
        self.assertEqual(len(ocr_calls), 1)
        self.assertTrue(res["ocr_used"])
        self.assertFalse(res["vision_used"])
        self.assertEqual(res["line"], "line_beta")
        self.assertEqual(res["level"], "high")
        self.assertFalse(res["needs_confirmation"])

    def test_blind_uncertain_clears_after_fresh_ocr_profile_and_claude_stream_assistant_fallback(self):
        """Fresh OCR profile terms rescue blind semantic uncertain without exact project name,
        and Claude CLI stream-json parses assistant text blocks when `result` event is omitted."""
        import base64
        from unittest import mock
        from workbench import uploads

        png_1x1 = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with self.store.tx() as db:
            db.execute(
                """INSERT INTO knowledge_sources(id, line, name, provider, locator, enabled, writable, content)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    "ks_gamma_ocr",
                    "line_gamma",
                    "双语字幕压制流水线",
                    "feishu",
                    "wiki://gamma-subtitle",
                    1,
                    0,
                    "包含双语时间轴对齐、音轨分离与多语种压制导出告警",
                ),
            )
            up_img = uploads.save_upload_bytes(db, self.root, "personal", png_1x1, "profile_only_ocr.png")
        line_routing.invalidate_cache()

        def _blind_uncertain(payload):
            msgs = payload.get("messages") or []
            if msgs and isinstance(msgs[-1].get("content"), list):
                raise RuntimeError("vision timeout")
            return {
                "choices": [{
                    "message": {
                        "content": json.dumps({
                            "line": "uncertain",
                            "confidence": 0.25,
                            "reason": "缺少截图内容",
                            "flow": "brief",
                            "tier": "L1",
                            "domain": "vision",
                        })
                    }
                }]
            }

        def _profile_only_ocr(paths, timeout_sec=4.5):
            # Domain terms only (no exact project name), exercising ocr_profile recovery
            return {
                "text": "双语字幕压制流水线 双语时间轴对齐 音轨分离 多语种压制导出告警",
                "engine": "apple_vision",
                "image_count": len(paths),
                "cached": False,
            }

        with mock.patch.object(line_routing, "extract_image_ocr_text", side_effect=_profile_only_ocr):
            with self.store.read() as db:
                res = line_routing.analyze_line_routing(
                    db,
                    "看下这张报错图",
                    attachment_ids=[up_img["id"]],
                    store_root=self.root,
                    allow_ocr=True,
                    allow_llm=True,
                    provider_cfg={"id": "openai", "protocol": "openai", "model": "gpt-4o"},
                    chat_fn=_blind_uncertain,
                )
        self.assertTrue(res["ocr_used"])
        self.assertFalse(res["vision_used"])
        self.assertEqual(res["line"], "line_gamma")
        self.assertEqual(res["level"], "high")
        self.assertFalse(res["needs_confirmation"])
        self.assertTrue(any(s["kind"] == "ocr_profile" for s in res["signals"]))

        # Claude CLI stream-json fallback when assistant event carries JSON without a `result` event
        img_file = self.root / "claude_stream_test.png"
        img_file.write_bytes(png_1x1)
        asst_ndjson = json.dumps({
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{
                    "type": "text",
                    "text": json.dumps({
                        "line": "line_gamma",
                        "confidence": 0.88,
                        "reason": "截图命中字幕压制页",
                        "flow": "build",
                        "tier": "L1",
                        "domain": "code",
                    }),
                }],
            },
        }) + "\n"
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=asst_ndjson, stderr="")):
            parsed, mode, _ = line_routing._run_cli_line_routing(
                engine_spec={"kind": "cli", "cli_id": "claude", "agent": "claude", "bin": "/usr/bin/true", "model": "claude-sonnet-4-6"},
                sys_prompt="sys",
                user_prompt="usr",
                image_paths=[str(img_file)],
                timeout_sec=10.0,
            )
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["line"], "line_gamma")
        self.assertEqual(mode, "vision")

    def test_codex_router_warmup_prewarms_notools_sandbox_quick_slot(self):
        """codex_client.warmup_router_async prepares router-sandbox-notools and warms the quick pool key."""
        import threading
        from unittest import mock
        from workbench import codex_client

        started_keys: list[tuple[str, str, bool, str]] = []
        done_ev = threading.Event()

        def _fake_ensure_started(client_self, *, init_timeout: float = 15.0):
            started_keys.append((client_self.codex_bin, client_self.codex_home, client_self.full_local, client_self.lane))
            client_self._initialized = True
            done_ev.set()
            return False, 5

        fake_src_home = self.root / "fake_codex_src"
        fake_src_home.mkdir(parents=True, exist_ok=True)
        (fake_src_home / "config.toml").write_text('model = "gpt-5.4"\nmodel_reasoning_effort = "high"\n', encoding="utf-8")

        codex_client.shutdown_all()
        try:
            with (
                mock.patch.object(codex_client, "is_enabled", return_value=True),
                mock.patch.object(codex_client, "supports_app_server", return_value=True),
                mock.patch.object(codex_client._CodexAppServerClient, "ensure_started", _fake_ensure_started),
            ):
                codex_client.warmup_router_async(
                    "/usr/bin/fake-codex",
                    base_dir=self.root,
                    src_codex_home=str(fake_src_home),
                    work_dir=str(self.root / ".veeco_router_cwd"),
                )
                self.assertTrue(done_ev.wait(timeout=3.0))
            self.assertEqual(len(started_keys), 1)
            cbin, chome, full_flag, lane = started_keys[0]
            self.assertEqual(cbin, "/usr/bin/fake-codex")
            self.assertFalse(full_flag)
            self.assertEqual(lane, "quick")
            self.assertIn("router-sandbox-notools", chome)
            cfg_txt = (Path(chome) / "config.toml").read_text(encoding="utf-8")
            self.assertIn("shell_tool = false", cfg_txt)
            self.assertIn('model_reasoning_effort = "low"', cfg_txt)
        finally:
            codex_client.shutdown_all()


if __name__ == "__main__":
    unittest.main()
