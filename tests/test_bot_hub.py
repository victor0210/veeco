"""Unit and HTTP API tests for Veeco Bot Phase 1A (`workbench/bot_hub.py`)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import cf_tunnel
import remote_access
from workbench import agent_core, bot_hub, work_tracks
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, now


def _http_json(url: str, *, method: str = "GET", payload: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urlopen(req, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class BotHubTests(unittest.TestCase):
    def _turn(self, st, thread_id, message, decision, **kwargs):
        if decision["intent"] in ("execute", "node_interject", "select"):
            decision = {**decision, "request": message}
        runner = Mock(return_value=json.dumps(decision, ensure_ascii=False))
        with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": ""}):
            result = agent_core.chat_turn(
                st, thread_id, message, cli_agent="codex", cli_qa_runner_fn=runner,
                page_context="bot", remember_selection=False, include_state=False, **kwargs,
            )
        secondary_stages = [
            json.loads(c.kwargs["user_text"]).get("阶段")
            for c in runner.call_args_list[1:]
            if isinstance(c.kwargs.get("user_text"), str) and c.kwargs["user_text"].lstrip().startswith("{")
        ]
        extra = sum(1 for stg in secondary_stages if stg in ("独立复核", "重单复核"))
        self.assertEqual(runner.call_count, 1 + extra)
        if decision["intent"] == "node_interject" and bool(kwargs.get("focused_context", {}).get("linked_task_id")):
            self.assertIn("独立复核", secondary_stages)
        context = json.loads(runner.call_args_list[0].kwargs["user_text"])
        self.assertEqual(context["当前消息"], message)
        if kwargs.get("attachment_ids"):
            self.assertEqual(len(context["附件"]), len(kwargs["attachment_ids"]))
        if (focus := kwargs.get("focused_context")) and focus.get("title"):
            self.assertEqual(context["聚焦"]["title"], focus["title"])
        return result

    def test_config_defaults_update_and_validation(self):
        with tempfile.TemporaryDirectory() as folder, Store(folder).tx() as db:
            cfg = bot_hub.get_config(db)
            self.assertEqual(cfg["autonomy_level"], "A1")
            self.assertTrue(cfg["single_entry"])
            self.assertEqual(cfg["sources"], {"local": True, "feishu": True, "team": True})

            updated = bot_hub.update_config(
                db,
                {"autonomy_level": "a2", "single_entry": False, "sources": {"team": False}},
            )
            self.assertEqual(updated["autonomy_level"], "A2")
            self.assertFalse(updated["single_entry"])
            self.assertEqual(updated["sources"], {"local": True, "feishu": True, "team": False})

            with self.assertRaises(Exception):
                bot_hub.update_config(db, {"autonomy_level": "A9"})

    def test_four_bucket_aggregation_dedupe_null_guards_and_filters(self):
        with tempfile.TemporaryDirectory() as folder, Store(folder).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('alpha', 'Alpha 项目')")
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('beta', 'Beta 项目')")
            stamp = now()

            # 1. Local candidate (action_required)
            cand_id = create_candidate(
                db,
                {"line": "alpha", "title": "修复登录超时", "body": "排查鉴权超时", "priority": "high"},
            )

            # 2. Local blocked task + running task + done task
            t_blocked = create_candidate(db, {"line": "alpha", "title": "发布阻断排查", "body": "卡住"})
            confirm(db, [{"id": t_blocked, "version": 1}])
            db.execute("UPDATE tasks SET status='blocked', reason='缺少权限', updated=? WHERE id=?", (stamp, t_blocked))

            t_running = create_candidate(db, {"line": "alpha", "title": "跑回归脚本", "body": "运行中"})
            confirm(db, [{"id": t_running, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (stamp - 10, t_running))

            t_done = create_candidate(db, {"line": "beta", "title": "导出性能报告", "body": "报告"})
            confirm(db, [{"id": t_done, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 20, t_done))
            db.execute(
                "INSERT INTO deliveries(task, body, hash, created) VALUES(?, ?, '', ?)",
                (t_done, "已完成性能基线报告", stamp - 20),
            )

            # 3. Work track attached to t_done (waiting_me -> action_required)
            work_tracks.enable_track(
                db,
                {
                    "entity_kind": "task",
                    "entity_id": t_done,
                    "track_state": "waiting_me",
                    "auto_prefill": False,
                    "next_action": "确认是否推送给团队",
                },
            )

            # 4. Feishu proxy items (including empty/malformed self_review_json and grouped FYI digest)
            db.executemany(
                """INSERT INTO feishu_proxy_items
                   (id, chat_id, chat_name, target_line_id, item_kind, status,
                    summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    ("fp_act", "chat_1", "产品群", "alpha", "reply_draft", "pending", "确认上线窗口：问今晚能不能发版", "可以 21:00 发布", "今晚能发版吗", "null", "null", stamp, stamp),
                    ("fp_fyi_1", "chat_2", "监控告警群", "alpha", "muted_digest", "pending", "VM 流量 95% 提醒", "", "流量 95%", "{}", "[]", stamp - 5, stamp - 5),
                    ("fp_fyi_2", "chat_2", "监控告警群", "alpha", "muted_digest", "pending", "VM 流量 100% 已暂停", "", "流量 100%", "{}", "[]", stamp - 1, stamp - 1),
                    ("fp_done", "chat_1", "产品群", "alpha", "reply_draft", "sent", "已发版回复", "收到", "发版确认", "{}", "[]", stamp - 30, stamp - 30),
                ],
            )

            ov = bot_hub.overview(db)
            b = ov["buckets"]
            action_ids = {x["id"] for x in b["action_required"]}
            progress_ids = {x["id"] for x in b["in_progress"]}
            digest_ids = {x["id"] for x in b["inbox_digest"]}
            done_ids = {x["id"] for x in b["completed"]}

            self.assertIn(f"local:candidate:{cand_id}", action_ids)
            self.assertIn(f"local:task:{t_blocked}", action_ids)
            self.assertIn("feishu:item:fp_act", action_ids)
            self.assertIn(f"local:task:{t_running}", progress_ids)
            # Two muted_digest items from chat_2 must fold into ONE grouped card
            self.assertEqual(digest_ids, {"feishu:digest:chat_2"})
            digest_card = b["inbox_digest"][0]
            self.assertEqual(digest_card["group_count"], 2)
            self.assertEqual(len(digest_card["meta"]["proxy_item_ids"]), 2)
            self.assertIn(f"local:done:{t_done}", done_ids)
            self.assertIn("feishu:done:fp_done", done_ids)
            self.assertEqual(ov["counts"]["unacked_done"], 1)

            # Filter by line + source + query
            alpha_feishu = bot_hub.overview(db, line="alpha", source="feishu", query="上线窗口")
            self.assertEqual([x["id"] for x in alpha_feishu["buckets"]["action_required"]], ["feishu:item:fp_act"])
            self.assertEqual(alpha_feishu["buckets"]["inbox_digest"], [])

            # Batch ack done + digest
            ack_res = bot_hub.ack_all(db, "all")
            self.assertEqual(ack_res["acked_done"], 1)
            self.assertEqual(ack_res["dismissed_digest"], 2)
            after = bot_hub.overview(db)
            self.assertEqual(after["counts"]["unacked_done"], 0)
            self.assertEqual(after["counts"]["inbox_digest"], 0)

    def test_dispatch_routes_briefing_a1_candidate_and_thread(self):
        with tempfile.TemporaryDirectory() as folder, Store(folder).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('alpha', 'Alpha')")
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('beta', 'Beta')")
            create_candidate(db, {"line": "alpha", "title": "Alpha 待拍板事项", "body": "详情"})
            create_candidate(db, {"line": "beta", "title": "Beta 待拍板事项", "body": "详情"})

            # 1. Internal renderer requires an explicit command; auto is HTTP-only.
            with self.assertRaises(bot_hub.Problem):
                bot_hub.dispatch_message(db, {"text":"请先别修复，只讨论。", "mode":"auto"})
            b_global = bot_hub.dispatch_message(db, {"text": "汇总一下当前待拍板和进行中的事项", "mode": "briefing"})
            self.assertEqual(b_global["route"], "briefing")
            self.assertEqual(b_global["counts"]["action_required"], 2)

            # 2. Project-scoped briefing inferred from text
            b_alpha = bot_hub.dispatch_message(db, {"text": "Alpha 进度如何？有什么待处理", "mode": "briefing"})
            self.assertEqual(b_alpha["route"], "briefing")
            self.assertEqual(b_alpha["counts"]["action_required"], 1)
            self.assertIn("Alpha", b_alpha["title"])

            # 3. Task proposal creates A1 pending candidate (never auto-runs per VEECO-PROD-001)
            t_res = bot_hub.dispatch_message(db, {"text": "帮我排查 Alpha 项目的导出超时问题并给出修复方案", "mode": "task"})
            self.assertEqual(t_res["route"], "candidate")
            self.assertEqual(t_res["line"], "alpha")
            cand_id = t_res["candidate"]["id"]
            task_row = db.execute("SELECT id FROM tasks WHERE id=?", (cand_id,)).fetchone()
            self.assertIsNone(task_row)

            # 4. General chat routes to thread in target project
            c_res = bot_hub.dispatch_message(db, {"text": "聊聊 Beta 的架构设计思路", "mode": "chat", "line": "beta"})
            self.assertEqual(c_res["route"], "thread")
            self.assertEqual(c_res["line"], "beta")
            self.assertTrue(c_res["thread_id"])

    def test_http_endpoints_and_static_whitelist_parity(self):
        # Verify /bot.js is present in all 3 static whitelists (VEECO-COLLAB-003)
        cf_src = Path(cf_tunnel.__file__).read_text(encoding="utf-8")
        self.assertIn('"/bot.js"', cf_src)
        ra_src = Path(remote_access.__file__).read_text(encoding="utf-8")
        self.assertIn('"/bot.js"', ra_src)

        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ,
            {
                "APLIOT_DISABLE_LARK_PROBE": "1",
                "APLIOT_DISABLE_REMOTE_ACCESS": "1",
                "APLIOT_DISABLE_UPDATE_CHECK": "1",
            },
        ):
            store = Store(Path(folder))
            with store.tx() as db:
                from workbench.store import digest
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-api-test"), now() + 900))
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 0. Pair to obtain authenticated session cookie
                req_pair = Request(
                    f"{base}/api/pair",
                    data=json.dumps({"code": "bot-api-test", "device": "bot-test"}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_pair, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    raw_cookie = resp.headers.get("Set-Cookie") or ""
                    auth_headers = {"Cookie": raw_cookie.split(";", 1)[0]}

                # 1. /bot.js static asset returns 200
                with urlopen(f"{base}/bot.js", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("botView", resp.read().decode("utf-8"))

                # 2. /api/state includes compact bot summary
                st_code, st_body = _http_json(f"{base}/api/state", headers=auth_headers)
                self.assertEqual(st_code, 200)
                self.assertIn("bot", st_body)
                self.assertEqual(st_body["bot"]["autonomy_level"], "A1")
                self.assertTrue(st_body["bot"]["single_entry"])

                # 3. GET /api/bot/overview
                ov_code, ov_body = _http_json(f"{base}/api/bot/overview", headers=auth_headers)
                self.assertEqual(ov_code, 200)
                self.assertIn("buckets", ov_body)

                # 4. POST /api/bot/config
                cfg_code, cfg_body = _http_json(
                    f"{base}/api/bot/config",
                    method="POST",
                    payload={"autonomy_level": "A0", "single_entry": True},
                    headers=auth_headers,
                )
                self.assertEqual(cfg_code, 200)
                self.assertEqual(cfg_body["config"]["autonomy_level"], "A0")

                # 5. POST /api/bot/dispatch
                disp_code, disp_body = _http_json(
                    f"{base}/api/bot/dispatch",
                    method="POST",
                    payload={"text": "汇总一下工作台状态", "mode": "briefing"},
                    headers=auth_headers,
                )
                self.assertEqual(disp_code, 200)
                self.assertEqual(disp_body["route"], "briefing")
                self.assertIn("overview", disp_body)

                # 6. POST /api/bot/ack-all
                ack_code, ack_body = _http_json(
                    f"{base}/api/bot/ack-all",
                    method="POST",
                    payload={"scope": "done"},
                    headers=auth_headers,
                )
                self.assertEqual(ack_code, 200)
                self.assertTrue(ack_body["ok"])

                # 7. GET /api/bot/thread + POST /api/bot/policy/rule + POST /api/bot/thread/record-task + POST /api/bot/thread/new
                th_code, th_body = _http_json(f"{base}/api/bot/thread", headers=auth_headers)
                self.assertEqual(th_code, 200)
                bot_tid = th_body["thread"]["id"]
                self.assertTrue(bot_tid)

                rule_code, rule_body = _http_json(
                    f"{base}/api/bot/policy/rule",
                    method="POST",
                    payload={
                        "op": "upsert",
                        "rule": {
                            "name": "Production 折叠",
                            "match": {"source": "feishu", "sender_kind": "app_bot", "keywords": ["Production"]},
                            "action": "digest",
                        },
                    },
                    headers=auth_headers,
                )
                self.assertEqual(rule_code, 200)
                self.assertEqual(len(rule_body["config"]["policy_slot"]["rules"]), 1)

                # Inject model responses at the runner boundary only. A policy discussion must
                # not persist a new rule, and the supplied focus must survive HTTP decoding.
                runner = Mock(side_effect=[
                    json.dumps({"intent": "chat", "answer": "可以在全局规则设置这类通知静默。"}),
                    json.dumps({"intent": "chat", "answer": "客户申请退回 1,020 积分，先核实后再 1 键发送飞书。"}),
                ])
                self.enterContext(patch.object(
                    agent_core, "chat_turn", partial(agent_core.chat_turn, cli_qa_runner_fn=runner)
                ))
                chat_code, chat_body = _http_json(
                    f"{base}/api/agent/chat",
                    method="POST",
                    payload={
                        "thread_id": bot_tid,
                        "message": "以后把 邮箱助手 通知静默",
                        "line": "personal",
                        "cli_agent": "codex",
                        "page_context": "bot",
                    },
                    headers=auth_headers,
                )
                self.assertEqual(chat_code, 200)
                self.assertIn("静默", chat_body["assistant_message"]["content"])

                # Resolve the selection against a real server-side matter. A client
                # digest alone must not authorize a read from another project.
                from workbench import secretary_store
                with store.tx() as db:
                    secretary_store.upsert_matter(db, matter_id="feishu:fp_demo", line="personal",
                                                  title="客户申请退回 1,020 积分")
                # Chat turn with focused_context from Kanban card / right detail drawer
                fc_code, fc_body = _http_json(
                    f"{base}/api/agent/chat",
                    method="POST",
                    payload={
                        "thread_id": bot_tid,
                        "message": "这条怎么处理比较合适？",
                        "line": "personal",
                        "cli_agent": "codex",
                        "page_context": "bot",
                        "focused_context": {
                            "id": "feishu:fp_demo",
                            "source": "feishu",
                            "kind": "feishu_reply_draft",
                            "bucket": "action_required",
                            "title": "客户申请退回 1,020 积分",
                            "why_care": "同一文件重复扣费，AI 已拟好回复",
                            "draft": "您好，已为您申请退回 1,020 积分。",
                        },
                    },
                    headers=auth_headers,
                )
                self.assertEqual(fc_code, 200)
                self.assertIn("客户申请退回 1,020 积分", fc_body["assistant_message"]["content"])
                self.assertIn("1 键发送飞书", fc_body["assistant_message"]["content"])
                policy, focused = [json.loads(c.kwargs["user_text"]) for c in runner.call_args_list]
                self.assertEqual(policy["当前消息"], "以后把 邮箱助手 通知静默")
                self.assertEqual(focused["聚焦"]["title"], "客户申请退回 1,020 积分")
                with store.read() as db:
                    self.assertEqual(bot_hub.get_config(db)["policy_slot"]["rules"],
                                     rule_body["config"]["policy_slot"]["rules"])

                # Record a task inside Bot thread (stays in Bot chat for inline progress & delivery)
                cand_code, cand_body = _http_json(
                    f"{base}/api/candidate",
                    method="POST",
                    payload={"line": "personal", "title": "Bot 内联重任务", "body": "排查导出", "request_id": "bot-test-cand-1"},
                    headers=auth_headers,
                )
                self.assertEqual(cand_code, 200)
                rec_code, rec_body = _http_json(
                    f"{base}/api/bot/thread/record-task",
                    method="POST",
                    payload={
                        "thread_id": bot_tid,
                        "user_text": "帮我排查导出",
                        "line": "personal",
                        "candidate_id": cand_body["id"],
                        "confirmed": False,
                    },
                    headers=auth_headers,
                )
                self.assertEqual(rec_code, 200)
                asst_msgs = [m for m in rec_body["thread"]["messages"] if m["role"] == "assistant"]
                self.assertTrue(any(any(c.get("id") == cand_body["id"] for c in (m.get("cards") or [])) for m in asst_msgs))

                # New Bot thread rotates active thread
                new_code, new_body = _http_json(f"{base}/api/bot/thread/new", method="POST", payload={}, headers=auth_headers)
                self.assertEqual(new_code, 200)
                self.assertNotEqual(new_body["thread"]["id"], bot_tid)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_policy_slot_presets_app_bot_filtering_and_hidden_bot_thread(self):
        with tempfile.TemporaryDirectory() as folder, Store(folder).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
            stamp = now()
            # Seed a Production app/bot notification and a real human reply draft
            db.executemany(
                """INSERT INTO feishu_proxy_items
                   (id, chat_id, chat_name, target_line_id, item_kind, status,
                    summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        "fp_prod",
                        "chat_prod",
                        "发布通知机器人",
                        "veeco",
                        "context_note",
                        "pending",
                        "环境: Production 正式环境 · 打包完成",
                        "",
                        "环境: Production 正式环境",
                        json.dumps({"priority": "action", "priority_score": 75, "is_bot_source": True}),
                        json.dumps(["m1"]),
                        stamp,
                        stamp,
                    ),
                    (
                        "fp_human",
                        "chat_pm",
                        "产品同学",
                        "veeco",
                        "reply_draft",
                        "pending",
                        "今晚 8 点能发版吗",
                        "可以",
                        "今晚 8 点能发版吗",
                        json.dumps({"priority": "action", "priority_score": 80, "is_bot_source": False}),
                        json.dumps(["m2"]),
                        stamp - 5,
                        stamp - 5,
                    ),
                ],
            )

            # 1. Default 'balanced' folds app/bot notification into inbox_digest; human stays in action_required
            ov_bal = bot_hub.overview(db)
            self.assertEqual([x["id"] for x in ov_bal["buckets"]["action_required"]], ["feishu:item:fp_human"])
            self.assertEqual([x["id"] for x in ov_bal["buckets"]["inbox_digest"]], ["feishu:digest:chat_prod"])

            # 2. 'ops_oncall' promotes Production notification into action_required
            bot_hub.update_config(db, {"policy_slot": {"preset": "ops_oncall"}})
            ov_ops = bot_hub.overview(db)
            act_ids = {x["id"] for x in ov_ops["buckets"]["action_required"]}
            self.assertIn("feishu:item:fp_prod", act_ids)
            self.assertIn("feishu:item:fp_human", act_ids)

            # 3. 'focus_deep' mutes app/bot notification & reports filtered_by_policy
            bot_hub.update_config(db, {"policy_slot": {"preset": "focus_deep"}})
            ov_focus = bot_hub.overview(db)
            self.assertEqual(ov_focus["counts"]["filtered_by_policy"], 1)
            self.assertNotIn("feishu:item:fp_prod", {x["id"] for x in ov_focus["buckets"]["action_required"]})

            # 4. Custom rule overrides preset (promote Production back to action_required even in focus_deep)
            bot_hub.mutate_policy_rule(
                db,
                {
                    "op": "upsert",
                    "rule": {
                        "name": "Production 置顶",
                        "match": {"source": "feishu", "keywords": ["Production"]},
                        "action": "promote_action",
                    },
                },
            )
            ov_custom = bot_hub.overview(db)
            self.assertIn("feishu:item:fp_prod", {x["id"] for x in ov_custom["buckets"]["action_required"]})

            # 5. Persistent Bot thread is excluded from normal sidebar list_threads()
            bot_th = bot_hub.ensure_bot_thread(db)
            self.assertTrue(bot_hub.is_bot_thread(db, bot_th["id"]))
            normal_ids = {t["id"] for t in agent_core.list_threads(db)}
            self.assertNotIn(bot_th["id"], normal_ids)

    def test_bot_free_chat_natural_fix_request_and_attachment_draft_instead_of_canned_briefing(self):
        from workbench import uploads

        png_1px = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
            b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with tempfile.TemporaryDirectory() as folder:
            st = Store(folder)
            with st.tx() as db:
                bot_hub.update_config(db, {"approval_mode": "review"})
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                bot_th = bot_hub.ensure_bot_thread(db, store_root=st.root)
                up = uploads.save_upload_bytes(db, st.root, "veeco", png_1px, "icon-issue.png")

                # 1. A structured task command creates only a pending candidate (A1).
                res_disp = bot_hub.dispatch_message(
                    db,
                    {"mode": "task", "text": "veeco 里这个icon看着不知道是干嘛的，可以换成类似于chat agent那里的new chat吗?"},
                    store_root=st.root,
                )
                self.assertEqual(res_disp["route"], "candidate")
                self.assertEqual(res_disp["line"], "veeco")

            # 2. Model-classified UI change + image drafts a candidate for manual confirmation.
            res_chat = self._turn(
                st,
                bot_th["id"],
                "veeco 这个icon看着不知道是干嘛的，可以换成类似于chat agent那里的new chat吗?",
                {"intent": "execute", "flow": "build", "project": "veeco", "summary": "将这个icon改成 new chat 图标", "constraints": []}, line_override="",
                attachment_ids=[up["id"]],
            )
            reply = res_chat["assistant_message"]["content"]
            self.assertNotIn("目前没有待确认事项", reply)
            self.assertNotIn("当前作用域共有", reply)
            self.assertIn("起草任务", reply)
            cards = res_chat["assistant_message"]["cards"]
            self.assertTrue(any(c.get("kind") == "candidate" for c in cards))
            cand_id = next(c["id"] for c in cards if c.get("kind") == "candidate")
            with st.read() as db:
                crow = db.execute("SELECT line, title, flow, body FROM candidates WHERE id=?", (cand_id,)).fetchone()
                self.assertIsNotNone(crow)
                self.assertEqual(crow["line"], "veeco")
                self.assertEqual(crow["flow"], "build")
                self.assertNotIn("[用户随本消息附带图片]", crow["title"])
                self.assertIn("这个icon", crow["title"])
                self.assertIn("new chat", crow["body"])
                self.assertEqual([a["id"] for a in uploads.task_attachments(db, cand_id)], [up["id"]])
                self.assertFalse(db.execute("SELECT 1 FROM tasks WHERE id=?", (cand_id,)).fetchone())

            # 3. Greeting and clarification stay conversational, with no task or delivery dump.
            res_hi = self._turn(
                st,
                bot_th["id"],
                "你好",
                {"intent": "chat", "answer": "你好！"}, line_override="",
            )
            self.assertNotIn("目前没有待确认事项", res_hi["assistant_message"]["content"])
            self.assertEqual(res_hi["assistant_message"]["cards"], [])

            res_open = self._turn(
                st,
                bot_th["id"],
                "明天天气怎么样",
                {"intent": "clarify", "answer": "你想了解哪个城市的天气？"}, line_override="",
            )
            self.assertNotIn("目前没有待确认事项", res_open["assistant_message"]["content"])
            self.assertIn("哪个城市", res_open["assistant_message"]["content"])
            self.assertEqual(res_open["assistant_message"]["cards"], [])

            # 4. A concrete Feishu change creates a pending draft after project selection, not a briefing.
            res_feishu_fix = self._turn(
                st,
                bot_th["id"],
                "飞书消息卡片的按钮样式可以换成图标吗？",
                {"intent": "execute", "flow": "build", "summary": "把飞书消息卡片的按钮样式换成图标", "constraints": []}, line_override="",
            )
            # No project was named. Resolve the ambiguity before inspecting the pending draft.
            choices = res_feishu_fix["assistant_message"]["cards"]
            self.assertEqual([c.get("kind") for c in choices], ["draft_project"])
            self.assertIn("veeco", {p["id"] for p in choices[0]["choices"]})
            selected = self._turn(
                st, bot_th["id"], "veeco", {"intent": "select", "project": "veeco"}, line_override="",
            )["assistant_message"]
            self.assertIn("起草任务", selected["content"])
            self.assertEqual([c.get("kind") for c in selected["cards"]], ["candidate"])
            with st.read() as db:
                pending = db.execute("SELECT status,line,flow,body FROM candidates WHERE id=?",
                                     (selected["cards"][0]["id"],)).fetchone()
                self.assertEqual((pending["status"], pending["line"], pending["flow"]), ("pending", "veeco", "build"))
                self.assertIn("飞书消息卡片的按钮样式可以换成图标吗？", pending["body"])
                self.assertIsNone(db.execute("SELECT 1 FROM tasks").fetchone())

            # 5. Pure briefing query ("帮我判断今天先处理哪几项") stays a briefing query (no candidate drafted)
            res_brief = self._turn(
                st,
                bot_th["id"],
                "帮我判断今天先处理哪几项",
                {"intent": "workspace", "slots": ["briefing"]}, line_override="",
            )
            self.assertIn("项待处理", res_brief["assistant_message"]["content"])
            self.assertNotIn("任务草案", res_brief["assistant_message"]["content"])
            self.assertFalse(res_brief["assistant_message"]["cards"])

    def test_bot_draft_uses_structured_flow_even_with_identical_ui_terms(self):
        # Hold the text fixed to catch accidental reclassification from the word 样式.
        message = "请按刚才的方案处理按钮样式并交付。"
        for flow, expected in (("build", "build"), ("research", "research"), ("brief", "brief"), (None, "brief")):
            with self.subTest(flow=flow), tempfile.TemporaryDirectory() as folder:
                st = Store(folder)
                with st.tx() as db:
                    bot_hub.update_config(db, {"approval_mode": "review"})
                    tid = bot_hub.ensure_bot_thread(db, store_root=st.root)["id"]
                decision = {"intent": "execute", "summary": "处理按钮样式并交付", "constraints": []}
                if flow is not None:
                    decision["flow"] = flow
                result = self._turn(st, tid, message, decision, line_override="personal")
                cards = result["assistant_message"]["cards"]
                self.assertEqual([c.get("kind") for c in cards], ["candidate"])
                with st.read() as db:
                    items = db.execute("SELECT id,status,flow FROM candidates").fetchall()
                    self.assertEqual([tuple(row) for row in items], [(cards[0]["id"], "pending", expected)])
                    self.assertIsNone(db.execute("SELECT 1 FROM tasks").fetchone())

    def test_bot_invalid_workflow_cannot_bypass_manual_review(self):
        message = "请整理按钮样式说明"
        with tempfile.TemporaryDirectory() as folder:
            st = Store(folder)
            with st.tx() as db:
                tid = bot_hub.ensure_bot_thread(db, store_root=st.root)["id"]
            invalid = {"intent": "execute", "request": message, "summary": message, "constraints": [], "flow": "archive"}
            runner = Mock(return_value=json.dumps(invalid))
            result = agent_core.chat_turn(
                st, tid, message, cli_agent="codex", cli_qa_runner_fn=runner,
                page_context="bot", line_override="personal", include_state=False,
            )
            self.assertEqual(runner.call_count, 2)
            self.assertFalse(result["assistant_message"]["cards"])
            with st.read() as db:
                self.assertIsNone(db.execute("SELECT 1 FROM candidates").fetchone())
                self.assertIsNone(db.execute("SELECT 1 FROM tasks").fetchone())

    def test_bot_focused_matter_only_explicit_changes_draft_task(self):
        from workbench import uploads

        png_1px = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
            b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with tempfile.TemporaryDirectory() as folder:
            st = Store(folder)
            with st.tx() as db:
                bot_hub.update_config(db, {"approval_mode": "review"})
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                bot_th = bot_hub.ensure_bot_thread(db, store_root=st.root)
                up = uploads.save_upload_bytes(db, st.root, "personal", png_1px, "focused-bug.png")

                # dispatch_message routes attachment or defect reports to candidate
                res_att_disp = bot_hub.dispatch_message(
                    db,
                    {"mode": "task", "text": "看看这个按钮", "attachment_ids": [up["id"]], "line": "veeco"},
                    store_root=st.root,
                )
                self.assertEqual(res_att_disp["route"], "candidate")
                res_bug_disp = bot_hub.dispatch_message(
                    db,
                    {"mode": "task", "text": "veeco 暗色模式下这个按钮黑底黑字看不清"},
                    store_root=st.root,
                )
                self.assertEqual(res_bug_disp["route"], "candidate")
                self.assertEqual(res_bug_disp["line"], "veeco")

            focused_info = {
                "focus_kind": "matter",
                "id": "mat_demo_info",
                "matter_id": "mat_demo_info",
                "source": "local",
                "bucket": "info",
                "title": "发来文件：2026 BR.pdf",
                "summary": "低优先通知：发来文件：2026 BR.pdf。",
                "line": "personal",
                "line_name": "个人工作",
            }

            from workbench import secretary_store
            with st.tx() as db:
                secretary_store.upsert_matter(db, matter_id=focused_info["id"], line="personal",
                                              title=focused_info["title"], digest_md=focused_info["summary"])
            res_img_q = self._turn(
                st,
                bot_th["id"],
                "我在这里提的问题不会自动识别生成任务处理吗？感觉跟公共chat区域不太一样呢？",
                {"intent": "chat", "answer": "讨论问题不会自动启动任务。"}, line_override="",
                attachment_ids=[up["id"]],
                focused_context=focused_info,
            )
            self.assertFalse(any(c["kind"] == "candidate" for c in res_img_q["assistant_message"]["cards"]))

            res_defect = self._turn(
                st,
                bot_th["id"],
                "请修复 veeco 这个按钮黑底黑字看不清的问题",
                {"intent": "execute", "flow": "build", "project": "veeco", "summary": "修复按钮黑底黑字的对比度", "constraints": []}, line_override="",
                focused_context=focused_info,
            )
            self.assertIn("起草任务", res_defect["assistant_message"]["content"])
            cand_id_2 = next(c["id"] for c in res_defect["assistant_message"]["cards"] if c.get("kind") == "candidate")
            with st.read() as db:
                c2 = db.execute("SELECT line, flow FROM candidates WHERE id=?", (cand_id_2,)).fetchone()
                self.assertEqual(c2["line"], "veeco")
                self.assertEqual(c2["flow"], "build")

            res_q = self._turn(
                st,
                bot_th["id"],
                "为什么这里没有自动转成任务？",
                {"intent": "chat", "answer": "还没有明确交办。"}, line_override="",
                focused_context=focused_info,
            )
            self.assertFalse(any(c["kind"] == "candidate" for c in res_q["assistant_message"]["cards"]))

            # 4. Focused matter + pure briefing query with question mark -> stays briefing
            res_brief = self._turn(
                st,
                bot_th["id"],
                "帮我判断今天先处理哪几项？",
                {"intent": "workspace", "slots": ["briefing"]}, line_override="",
                focused_context=focused_info,
            )
            self.assertIn("项待处理", res_brief["assistant_message"]["content"])
            self.assertNotIn("任务草案", res_brief["assistant_message"]["content"])
            self.assertFalse(res_brief["assistant_message"]["cards"])

            # 5. No actual task is linked to this claimed node. A model cannot invent one.
            with st.read() as db:
                before = db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
            res_node = self._turn(
                st,
                bot_th["id"],
                "为什么这一步这么慢，先跳过弱网用例",
                {"intent": "node_interject"}, line_override="",
                focused_context={
                    "focus_kind": "node",
                    "matter_id": "mat_dag_1",
                    "matter_title": "并行验证",
                    "node_id": "node_1",
                    "node_slug": "ui-smoke",
                },
            )
            self.assertNotIn("已将指令直接注入节点", res_node["assistant_message"]["content"])
            self.assertEqual(res_node["assistant_message"]["cards"], [])
            with st.read() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], before)
                self.assertFalse(db.execute("SELECT 1 FROM events WHERE kind='material'").fetchone())

    def test_node_interject_unblocks_blocked_task_and_writes_material(self) -> None:
        from workbench import secretary_graph, secretary_store as ss

        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            with st.tx() as db:
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "智能调度策略排查",
                    "body": "核查调度归属问题",
                    "flow": "research",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                })
                confirm(db, [{"id": tid, "version": 1}])
                db.execute(
                    "UPDATE tasks SET status='blocked', lease='stale', tries=3, wake=9999999999, reason='old_reason' WHERE id=?",
                    (tid,),
                )
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_question:" + tid, '{"id":"q1"}'))
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("takeover:" + tid, '{"slot":"s1"}'))
                mat = ss.upsert_matter(
                    db,
                    matter_id="mat_blk_1",
                    line="personal",
                    bucket="tracking",
                    sub_bucket="blocked",
                    title="智能调度策略排查",
                    one_line_meta="0/2",
                    source_fingerprint=f"task:{tid}",
                )
                db.execute(
                    """INSERT INTO bot_task_nodes(
                        id, matter_id, line, parent_node_id, stage_idx, stage_label, slug, title,
                        status, runner, progress_text, error_summary, unblock_actions_json,
                        linked_task_id, linked_thread_id, sort_order, started_at, finished_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    ("nd_blk_0", mat["id"], "personal", "", 0, "01 调研", "调研", "调研",
                     "blocked", "Antigravity", "old_reason", "old_reason", "[]", tid, "", 0, 1, 0, 1),
                )
                db.execute(
                    """INSERT INTO bot_task_nodes(
                        id, matter_id, line, parent_node_id, stage_idx, stage_label, slug, title,
                        status, runner, progress_text, error_summary, unblock_actions_json,
                        linked_task_id, linked_thread_id, sort_order, started_at, finished_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    ("nd_blk_1", mat["id"], "personal", "", 1, "02 独立验收", "独立验收", "独立验收",
                     "waiting", "Antigravity", "等待调研完成", "", "[]", tid, "", 1, 0, 0, 1),
                )
                bot_th = agent_core.ensure_thread(db, line="personal", store_root=st.root)

            res = self._turn(
                st,
                bot_th["id"],
                "那就设计并且实现一下？",
                {"intent": "node_interject"}, line_override="",
                focused_context={
                    "focus_kind": "node",
                    "matter_id": "mat_blk_1",
                    "matter_title": "智能调度策略排查",
                    "node_id": "nd_blk_0",
                    "node_slug": "调研",
                    "linked_task_id": tid,
                },
            )
            self.assertIn("已将指令直接注入节点", res["assistant_message"]["content"])
            self.assertIn("解除阻塞", res["assistant_message"]["content"])

            with st.read() as db:
                trow = db.execute("SELECT status, lease, tries, wake, reason FROM tasks WHERE id=?", (tid,)).fetchone()
                self.assertEqual(trow["status"], "queued")
                self.assertEqual(trow["lease"], "")
                self.assertEqual(trow["tries"], 0)
                self.assertEqual(trow["wake"], 0)
                self.assertEqual(trow["reason"], "")
                mat_ev = db.execute("SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
                self.assertIsNotNone(mat_ev)
                self.assertIn("那就设计并且实现一下？", mat_ev["body"])
                res_ev = db.execute("SELECT body FROM events WHERE task=? AND kind='resume' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
                self.assertIsNotNone(res_ev)
                self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key=?", ("task_question:" + tid,)).fetchone())
                self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key=?", ("takeover:" + tid,)).fetchone())
                nd = db.execute("SELECT status, error_summary FROM bot_task_nodes WHERE id='nd_blk_0'").fetchone()
                self.assertEqual(nd["status"], "running")
                self.assertEqual(nd["error_summary"], "")
                mrow = db.execute("SELECT sub_bucket FROM bot_matters WHERE id='mat_blk_1'").fetchone()
                self.assertEqual(mrow["sub_bucket"], "running")

            # Also verify secretary_graph.control_node("unblock") resets lease/tries/wake and logs resume
            with st.tx() as db:
                db.execute(
                    "UPDATE tasks SET status='blocked', lease='stale2', tries=3, wake=9999999999, reason='err2' WHERE id=?",
                    (tid,),
                )
                db.execute("UPDATE bot_task_nodes SET status='blocked', error_summary='err2' WHERE id='nd_blk_0'")
                secretary_graph.control_node(db, "mat_blk_1", "nd_blk_0", "unblock")
                trow2 = db.execute("SELECT status, lease, tries, wake, reason FROM tasks WHERE id=?", (tid,)).fetchone()
                self.assertEqual(trow2["status"], "queued")
                self.assertEqual(trow2["lease"], "")
                self.assertEqual(trow2["tries"], 0)
                self.assertEqual(trow2["wake"], 0)
                self.assertEqual(trow2["reason"], "")

    def test_embedded_core_attention_notify_and_followup_matter_sync(self):
        from workbench import secretary_prep, secretary_store
        from workbench.store import confirm, continue_task, create_candidate

        with tempfile.TemporaryDirectory() as folder:
            st = Store(folder)
            with st.tx() as db:
                bot_hub.update_config(db, {"approval_mode": "review"})
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                cid = create_candidate(
                    db,
                    {
                        "line": "veeco",
                        "title": "验证内嵌 Agent Core 续聊与异常提醒",
                        "body": "执行检查并在异常时补提醒",
                        "flow": "brief",
                        "agent": "codex",
                    },
                )
                confirm(db, [{"id": cid, "version": 1}])
                th = bot_hub.record_task_in_bot_thread(
                    db,
                    user_text="帮我验证内嵌续聊同步",
                    target_line="veeco",
                    candidate_id=cid,
                    task_id=cid,
                    confirmed=True,
                    store_root=st.root,
                )
                bot_tid = th["id"]
                base_msgs = len(agent_core.get_thread(db, bot_tid)["messages"])

                # 1. Normal completion does NOT append redundant messages to Bot main chat
                db.execute("UPDATE tasks SET status='done', reason='', updated=? WHERE id=?", (now(), cid))
                db.execute(
                    "INSERT OR REPLACE INTO deliveries(task, body, created) VALUES(?,?,?)",
                    (cid, "第一轮正常交付完成。", now()),
                )
                notified_done = bot_hub.notify_bot_thread_task_attention(db, cid)
                self.assertFalse(notified_done)
                self.assertEqual(len(agent_core.get_thread(db, bot_tid)["messages"]), base_msgs)

                # Create & archive linked matter to verify followup re-activates it
                secretary_prep.sync_matters_from_sources(db, store_root=st.root)
                mat = secretary_store.find_matter_by_fingerprint(db, "veeco", f"task:{cid}")
                self.assertIsNotNone(mat)
                db.execute(
                    "UPDATE bot_matters SET bucket='archived', sub_bucket='archived' WHERE id=?",
                    (mat["id"],),
                )

                # 2. Direct Agent Core followup (Round 2) moves archived matter back to tracking/running
                cont = continue_task(db, cid, {"prompt": "继续补充性能验证", "agent": "codex"})
                self.assertEqual(cont["round"], 2)
                mat_after = secretary_store.get_matter(db, mat["id"])
                self.assertEqual(mat_after["bucket"], "tracking")
                self.assertEqual(mat_after["sub_bucket"], "running")
                self.assertIn("2", mat_after["one_line_meta"])

                # 3. Round 2 hits agent_question -> appends ONE concise reminder with bot_task card (idempotent!)
                db.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    (f"task_question:{cid}", '{"question":"是否启用缓存？"}'),
                )
                db.execute(
                    "UPDATE tasks SET status='waiting', reason='agent_question', updated=? WHERE id=?",
                    (now(), cid),
                )
                first_notify = bot_hub.notify_bot_thread_task_attention(db, cid)
                second_notify = bot_hub.notify_bot_thread_task_attention(db, cid)
                self.assertTrue(first_notify)
                self.assertFalse(second_notify)
                msgs_after_q = agent_core.get_thread(db, bot_tid)["messages"]
                self.assertEqual(len(msgs_after_q), base_msgs + 1)
                last_msg = msgs_after_q[-1]
                self.assertIn("第 2 轮", last_msg["content"])
                self.assertIn("是否启用缓存", last_msg["content"])
                self.assertNotIn("拿个主意", last_msg["content"])
                self.assertNotIn("点下面卡片", last_msg["content"])
                self.assertNotIn("测试内嵌续聊与提问提醒", last_msg["content"])
                self.assertTrue(any(c.get("kind") == "bot_task" and c.get("id") == cid for c in (last_msg.get("cards") or [])))

                # 4. Blocked state also notifies once idempotently with concise copy
                db.execute(
                    "UPDATE tasks SET status='blocked', reason='缺少环境变量', updated=? WHERE id=?",
                    (now(), cid),
                )
                self.assertTrue(bot_hub.notify_bot_thread_task_attention(db, cid))
                self.assertFalse(bot_hub.notify_bot_thread_task_attention(db, cid))
                msgs_after_blk = agent_core.get_thread(db, bot_tid)["messages"]
                self.assertEqual(len(msgs_after_blk), base_msgs + 2)
                self.assertIn("缺少环境变量", msgs_after_blk[-1]["content"])
                self.assertIn("卡了一下", msgs_after_blk[-1]["content"])
                self.assertNotIn("点下面卡片", msgs_after_blk[-1]["content"])

    def test_attention_notify_concise_copy_variants(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            with st.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'Veeco')")
                cid = create_candidate(
                    db,
                    {
                        "line": "veeco",
                        "title": "这种日常的对话，信息总结之类的是不是直接就汇总关键信息出来就好？",
                        "body": "原任务",
                        "agent": "codex",
                    },
                )
                confirm(db, [{"id": cid, "version": 1}])
                th = bot_hub.record_task_in_bot_thread(
                    db,
                    user_text="这种日常的对话，信息总结之类的是不是直接就汇总关键信息出来就好？",
                    target_line="veeco",
                    candidate_id=cid,
                    task_id=cid,
                    confirmed=True,
                    store_root=st.root,
                )
                bot_tid = th["id"]
                db.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    (
                        f"task_question:{cid}",
                        json.dumps(
                            {
                                "question": "这套优化想怎么推进落地？",
                                "questions": [
                                    {"id": "q1", "question": "这套优化想怎么推进落地？"},
                                    {"id": "q2", "question": "是否同步改移动端？"},
                                ],
                            },
                            ensure_ascii=False,
                        ),
                    ),
                )
                db.execute(
                    "UPDATE tasks SET status='waiting', reason='agent_question', updated=? WHERE id=?",
                    (now(), cid),
                )
                self.assertTrue(bot_hub.notify_bot_thread_task_attention(db, cid))
                msg_q = agent_core.get_thread(db, bot_tid)["messages"][-1]
                self.assertIn("2 个问题待确认", msg_q["content"])
                self.assertIn("**这套优化想怎么推进落地？**", msg_q["content"])
                self.assertNotIn("信息总结之类", msg_q["content"])
                self.assertEqual(msg_q["cards"][0]["attention"], "agent_question")
                self.assertEqual(msg_q["cards"][0]["question_count"], 2)

                db.execute(
                    "UPDATE tasks SET status='waiting', reason='plan_confirm', updated=? WHERE id=?",
                    (now(), cid),
                )
                self.assertTrue(bot_hub.notify_bot_thread_task_attention(db, cid))
                msg_plan = agent_core.get_thread(db, bot_tid)["messages"][-1]
                self.assertIn("执行方案已就绪", msg_plan["content"])
                self.assertNotIn("点下面卡片", msg_plan["content"])
                self.assertEqual(msg_plan["cards"][0]["attention"], "plan_confirm")

    def test_record_task_in_bot_thread_explicit_followup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            with st.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'Veeco')")
                cid = create_candidate(db, {"line": "veeco", "title": "修一下选项串台", "body": "原任务", "agent": "codex"})
                confirm(db, [{"id": cid, "version": 1}])
                th1 = bot_hub.record_task_in_bot_thread(
                    db,
                    user_text="顺便补一个快捷追问按钮",
                    target_line="veeco",
                    task_id=cid,
                    confirmed=True,
                    followup_info={"explicit": True, "mode": "followup", "round": 2},
                    store_root=st.root,
                )
                last1 = th1["messages"][-1]
                self.assertIn("第 2 轮追问", last1["content"])
                self.assertEqual(last1["cards"][0]["id"], cid)
                self.assertEqual(last1["cards"][0]["followup_mode"], "followup")

                th2 = bot_hub.record_task_in_bot_thread(
                    db,
                    thread_id=th1["id"],
                    user_text="排队补充暗色模式截图",
                    target_line="veeco",
                    task_id=cid,
                    confirmed=True,
                    followup_info={"explicit": True, "mode": "queued", "queue_size": 1},
                    store_root=st.root,
                )
                last2 = th2["messages"][-1]
                self.assertIn("下一轮队列", last2["content"])
                self.assertEqual(last2["cards"][0]["followup_mode"], "queued")


if __name__ == "__main__":
    unittest.main()
