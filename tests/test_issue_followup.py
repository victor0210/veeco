import json
import tempfile
import unittest
from unittest.mock import patch

from workbench import feishu_proxy as proxy
from workbench.store import Problem, Store, now


class FollowupScanTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = Store(directory.name)
        self.t = now()
        with self.store.tx() as db:
            db.execute("INSERT INTO feishu_proxy_chats(chat_id,chat_type,name,updated_at) VALUES('demo','p2p','同事',1)")
        for ctx in (patch.object(proxy.ceo_channels, "feishu_auth_status", return_value={
                "user_logged_in": True, "user_open_id": "owner"}), patch.dict("os.environ", APLIOT_FEISHU_PROXY_LLM="0")):
            ctx.start()
            self.addCleanup(ctx.stop)

    def scan(self, *messages):
        feed = [{"message_id": str(n), "content": text, "sender": {"id": sender},
                 "create_time": self.t + (times[0] if times else n), "message_position": n,
                 "parent_id": parent} for n, sender, text, parent, *times in messages]
        with patch.object(proxy, "_run_lark_cli", return_value=(True, {"data": {"messages": feed}}, "")):
            proxy.scan_feishu_once(self.store, force=True, sync_chats=False)
        with self.store.read() as db:
            return [proxy._hydrate_item(dict(r)) for r in db.execute("SELECT * FROM feishu_proxy_items ORDER BY rowid")]

    def test_implicit_product_survives_intervening_turns_across_scans(self):
        clue = "Atlas 的六个页面要统一导出格式和输入方式。"
        self.scan((1, "owner", clue, ""), *[
            (i, "owner", f"这一条是会场签到的安排，第{i}组明早到场。", "")
            for i in range(2, 13)])
        item, = self.scan((13, "peer", "那六个页面支持哪些导出格式？", ""),
                          (14, "owner", "明天再讨论 Nova 的页面。", ""))
        history = item["self_review"]["prior_messages"]
        self.assertEqual(len(history), 8)
        self.assertEqual(history[0], clue)
        self.assertIn("第12组", history[-1])
        self.assertFalse(any("Nova" in text for text in history))

    def test_followup_keeps_product_clue_between_requests(self):
        earlier = "上周整理了 Nova 的帮助页。"
        clue = "今天这六个页面属于 Atlas 的开发版。"
        item, = self.scan((1, "owner", earlier, ""), (2, "peer", "六个页面要统一，支持哪些导出格式？", ""))
        item_updated, = self.scan((3, "owner", clue, ""), (4, "peer", "补充，六个页面都按开发版核对。", ""))
        self.assertEqual(item_updated["id"], item["id"])
        review = item_updated["self_review"]
        self.assertTrue(any(e["source"] == "native_reply" for e in review["evidence"]))
        with patch.dict("os.environ", APLIOT_FEISHU_PROXY_LLM="1"), patch.object(
                proxy.providers, "resolve_active_provider", return_value={"model": "fixture"}), patch.object(
                proxy.providers, "call_provider_chat") as generic_refiner:
            proxy._maybe_llm_refine_items(self.store, [item_updated["id"]])
            generic_refiner.assert_not_called()
        self.assertIn(clue, review["prior_messages"])
        self.assertEqual(review["prior_messages"].count(earlier), 1)
        self.assertIn("支持哪些导出格式", review["research_query"])
        self.assertIn("都按开发版核对", review["research_query"])

    def test_product_question_uses_the_quoted_context_across_scans(self):
        self.scan((1, "owner", "Atlas 的桌面版昨天已更新。", ""),
                  (2, "owner", "Nova 的网页也已经更新。", ""))
        item, = self.scan((3, "peer", "麻烦确认，开发版支持哪些格式？", "1"))
        self.assertEqual(item["item_kind"], "reply_draft")
        self.assertEqual(item["self_review"]["quoted_message"], "Atlas 的桌面版昨天已更新。")
        with patch.dict("os.environ", APLIOT_FEISHU_PROXY_LLM="1"), patch.object(
                proxy.providers, "resolve_active_provider", return_value={"model": "fixture"}), patch.object(
                proxy.feishu_reply_research, "_ask", return_value={"topic": "Atlas"}) as model:
            with self.store.tx() as db:
                chat = dict(db.execute("SELECT * FROM feishu_proxy_chats").fetchone())
                proxy._queue_chat_research(db, chat, self.t)
            self.assertTrue(proxy.run_reply_research_once(self.store))
            self.assertEqual(model.call_args_list[0].args[2]["quoted_message"], item["self_review"]["quoted_message"])
        with self.store.read() as db:
            sr = json.loads(db.execute("SELECT self_review_json FROM feishu_proxy_items").fetchone()[0])
        self.assertEqual(sr["research"]["clue"], item["self_review"]["quoted_message"])
        _, task = self.scan((4, "peer", "请帮我修复导出，当前是否支持导出？", ""))
        self.assertEqual(task["item_kind"], "task_proposal")

    def test_split_close_only_answered_replay_reopen_and_due(self):
        request = (1, "peer", "dev 首页功能区是否已测试？字幕落地页需要重新设计。", "")
        result = (2, "owner", "dev 首页测过了，结果正常", "")
        home, page = self.scan(request, result)
        self.assertEqual([home["status"], page["self_review"]["issue_state"]], ["resolved", "open"])
        self.assertEqual([e["id"] for e in home["self_review"]["evidence"]], ["1", "2"])
        self.assertEqual([r["revision"] for r in self.scan(request, result)], [home["revision"], page["revision"]])
        home, page = self.scan((3, "owner", "字幕落地页我周五给你方案", ""))
        self.assertEqual(page["self_review"]["issue_state"], "promised")
        home, page = self.scan((4, "peer", "移动端首页还是打不开？", ""))
        self.assertEqual((home["status"], home["source_msg_ids"]), ("pending", ["1", "4"]))
        with self.store.tx() as db:
            db.execute("UPDATE feishu_proxy_items SET self_review_json=json_set(self_review_json,'$.due_at',1) WHERE id=?", (page["id"],))
        self.assertEqual(self.scan()[1]["self_review"]["issue_state"], "due")

    def test_ambiguous_ack_private_context_and_retry(self):
        a, b = self.scan((1, "peer", "首页需要调整吗？", ""), (2, "peer", "字幕需要调整吗？", ""),
                         (3, "owner", "调整已完成", ""))
        self.assertTrue(all(it["self_review"]["issue_state"] == "ambiguous" for it in (a, b)))
        a, b = self.scan((4, "owner", "收到，我看看", "1"))
        self.assertEqual(a["self_review"]["issue_state"], "acknowledged")
        context = proxy.supplement_issue(self.store, a["id"], "只核对预发布环境", a["revision"])
        self.assertEqual(context["self_review"]["issue_state"], "context_added")
        self.assertEqual(context["status"], "pending")
        retry = proxy.supplement_issue(self.store, a["id"], "只核对预发布环境", a["revision"])
        self.assertEqual(context["revision"], retry["revision"])
        with self.assertRaises(Problem):
            proxy.supplement_issue(self.store, a["id"], "已办结", a["revision"])
        closed = proxy.supplement_issue(self.store, a["id"], "已办结", context["revision"])
        self.assertEqual(closed["status"], "resolved")
        self.assertEqual(self.scan()[1]["revision"], b["revision"])

    def test_comma_separated_requests_close_independently(self):
        request = (1, "peer", "dev 首页功能区是否已测试，字幕落地页需要重新设计。", "")
        reply = (2, "owner", "dev 首页测过了，结果正常", "1")
        home, page = self.scan(request, reply)
        self.assertEqual((home["status"], page["self_review"]["issue_state"]), ("resolved", "open"))
        self.assertEqual(page["self_review"]["evidence"][0]["text"], "字幕落地页需要重新设计。")
        self.assertEqual([r["revision"] for r in self.scan(request, reply)], [home["revision"], page["revision"]])
        for message in ("如果首页需要改版，字幕落地页是否也要重新设计？",
                        "首页是否已测试，如果失败需要重新设计。",
                        "首页是否已测试，需要重新设计吗？",
                        "我需要知道，字幕落地页是否已发布？"):
            self.assertEqual(proxy.issue_review.split_requests(message), [message])

    def test_distinct_reply_clauses_and_no_transfer_from_closed_request(self):
        a, b = self.scan((1, "peer", "首页是否已经测试？", ""), (2, "peer", "字幕落地页需要调整吗？", ""),
                         (3, "owner", "首页测试通过；字幕落地页周五给你方案", ""))
        self.assertEqual((a["status"], b["self_review"]["issue_state"]), ("resolved", "promised"))
        a, b2 = self.scan((4, "owner", "首页已修复", "1"), (5, "owner", "外部报表测试通过", ""))
        self.assertEqual(b["revision"], b2["revision"])

    def test_quoted_compound_reply_at_both_entry_points(self):
        for channel in ("native", "workbench"):
            with self.subTest(channel=channel):
                with self.store.tx() as db:
                    db.execute("DELETE FROM feishu_proxy_items")
                    db.execute("UPDATE feishu_proxy_chats SET cursor_json='{}',last_polled_ts=0")
                requests = [(1, "peer", "图标是否已测试？", "", -60),
                            (2, "peer", "看板需要重新设计。", "", -30)]
                icon, dashboard = self.scan(*requests)
                reply = "图标测试通过，看板周五给你方案"
                echo = (3, "owner", reply, "1", 0)
                if channel == "workbench":
                    with patch.object(proxy, "_run_lark_cli", return_value=(True, {"data": {"message_id": "3"}}, "")):
                        proxy.send_item_reply(self.store, icon["id"], reply_text=reply, revision=icon["revision"])
                icon, dashboard = self.scan(echo)
                self.assertEqual(icon["status"], "sent" if channel == "workbench" else "resolved")
                self.assertEqual(dashboard["self_review"]["issue_state"], "promised")
                for item, clause in ((icon, "图标测试通过"), (dashboard, "看板周五给你方案")):
                    evidence = [e for e in item["self_review"]["evidence"] if e["id"] == "3"]
                    self.assertEqual([e["text"] for e in evidence], [clause])
                    self.assertEqual(evidence[0]["source"], channel + "_reply")
                self.assertEqual([i["revision"] for i in self.scan(*requests, echo)],
                                 [icon["revision"], dashboard["revision"]])

    def test_quote_and_explicit_subject_disagree(self):
        icon, board = self.scan((1, "peer", "图标是否已测试？", ""), (2, "peer", "看板是否可用？", ""),
                                (3, "owner", "看板测试通过", "1"))
        for item in (icon, board):
            self.assertEqual((item["status"], item["self_review"]["issue_state"]), ("pending", "ambiguous"))

    def test_slow_send_preserves_concurrent_sibling_decision(self):
        icon, board = self.scan((1, "peer", "图标是否已测试？", "", -60),
                                (2, "peer", "看板需要重新设计。", "", -30))

        def finish_send(*args, **kwargs):
            proxy.supplement_issue(self.store, board["id"], "已办结", board["revision"])
            return True, {"data": {"message_id": "3"}}, ""

        with patch.object(proxy, "_run_lark_cli", side_effect=finish_send):
            proxy.send_item_reply(self.store, icon["id"], reply_text="图标测试通过，看板周五给你方案",
                                  revision=icon["revision"])
        icon, board = self.scan()
        self.assertEqual((icon["status"], board["status"]), ("sent", "resolved"))
        self.assertEqual(board["self_review"]["evidence"][-1]["source"], "local_context")

    def test_native_correction_reopens_only_the_closed_issue_it_contradicts(self):
        requests = (1, "peer", "首页是否已测试？字幕落地页需要重新设计。", "")
        result = (3, "owner", "首页测过了，结果正常", "")
        home, page = self.scan(requests, result)
        self.assertEqual(home["status"], "resolved")
        late = (2, "owner", "更正，首页还没测", "")
        home, unchanged = self.scan(late)
        self.assertEqual((home["status"], unchanged["revision"]), ("resolved", page["revision"]))
        correction = (4, "owner", "更正，首页还没测", "")
        home, unchanged = self.scan(correction)
        self.assertEqual((home["status"], home["self_review"]["issue_state"]), ("pending", "needs_context"))
        self.assertEqual(unchanged["revision"], page["revision"])
        self.assertEqual(home["self_review"]["evidence"][-1]["id"], "4")
        self.assertEqual(self.scan(requests, result, correction)[0]["revision"], home["revision"])

    def test_same_minute_correction_keeps_newest_decision(self):
        request = (1, "peer", "首页是否已测试？", "", 0)
        result = (3, "owner", "首页测过了，结果正常", "1", 0)
        correction = (5, "owner", "更正，首页还没测", "3", 0)
        item, = self.scan(request, result, correction)
        self.assertEqual(item["self_review"]["issue_state"], "needs_context")
        item, = self.scan((4, "owner", "首页已测试通过", "1", 0))
        self.assertEqual((item["status"], item["self_review"]["evidence"][-1]["id"]), ("pending", "5"))

    def test_subjectless_result_cannot_choose_between_old_and_recent_requests(self):
        old = (1, "peer", "通知图标需要更新。", "")
        new = (601, "peer", "看板布局需要调整。", "")
        result = (605, "owner", "已完成", "")
        items = self.scan(old, new, result)
        self.assertEqual([(i["status"], i["self_review"]["issue_state"]) for i in items],
                         [("pending", "ambiguous"), ("pending", "ambiguous")])
        self.assertEqual([i["revision"] for i in self.scan(old, new, result)],
                         [i["revision"] for i in items])
        first, second = self.scan((620, "owner", "通知图标已完成", "1"))
        self.assertEqual((first["status"], second["status"]), ("resolved", "pending"))
        self.assertEqual(first["self_review"]["evidence"][-1]["id"], "620")

    def test_questions_receipts_and_contradicted_results_stay_open(self):
        item, = self.scan((1, "peer", "首页功能区是否测过？", ""))
        for n, reply, expected in [(2, "首页已确认收到", "acknowledged"),
                                   (3, "首页已修复了吗", "needs_context"),
                                   (4, "首页测过了，结果不对", "needs_context")]:
            with self.subTest(reply=reply):
                item, = self.scan((n, "owner", reply, "1"))
                self.assertEqual((item["status"], item["self_review"]["issue_state"]), ("pending", expected))
        body = {"needs_attention": False, "answered_by": "4", "headline": "首页待核实"}
        with patch.dict("os.environ", APLIOT_FEISHU_PROXY_LLM="1"), patch.object(
                proxy.providers, "resolve_active_provider", return_value={"model": "fixture"}), patch.object(
                proxy.providers, "call_provider_chat", return_value={"choices": [{"message": {"content": json.dumps(body)}}]}):
            proxy._maybe_llm_refine_items(self.store, [item["id"]])
        self.assertEqual(self.scan()[0]["status"], "pending")

    def test_comma_separated_reply_preserves_commitment_and_evidence(self):
        a, b = self.scan((1, "peer", "首页是否测过？字幕落地页需要重新设计。", ""),
                         (2, "owner", "首页测过了，结果正常，字幕落地页周五给你方案", ""))
        self.assertEqual((a["status"], b["self_review"]["issue_state"]), ("resolved", "promised"))
        self.assertEqual(a["self_review"]["evidence"][-1]["text"], "首页测过了，结果正常")
        self.assertEqual(b["self_review"]["evidence"][-1]["text"], "字幕落地页周五给你方案")

    def test_model_factual_answer_requires_latest_matching_native_evidence(self):
        question = (1, "peer", "本次发布窗口是几点？", "")
        item, = self.scan(question, (2, "owner", "发布窗口定在下午三点", "1"))
        for mid, expected in (("unknown", "pending"), ("2", "resolved")):
            body = {"needs_attention": True, "answered_by": mid, "why_care": "本人已明确发布时间"}
            with patch.dict("os.environ", APLIOT_FEISHU_PROXY_LLM="1"), patch.object(
                    proxy.providers, "resolve_active_provider", return_value={"model": "fixture"}), patch.object(
                    proxy.providers, "call_provider_chat", return_value={"choices": [{"message": {"content": json.dumps(body)}}]}):
                proxy._maybe_llm_refine_items(self.store, [item["id"]])
            self.assertEqual(self.scan()[0]["status"], expected)

    def test_agent_research_precedes_request_for_missing_fact(self):
        question = "周报采用哪个时区？"
        item, = self.scan((1, "peer", question, ""))
        result = {"total": 1, "missing": [question], "citations": [], "reply": ""}
        with patch.dict("os.environ", APLIOT_FEISHU_PROXY_LLM="1"), patch.object(
                proxy.providers, "resolve_active_provider", return_value={"model": "fixture"}), patch.object(
                proxy.feishu_reply_research, "research", return_value=result):
            with self.store.tx() as db:
                chat = dict(db.execute("SELECT * FROM feishu_proxy_chats").fetchone())
                proxy._queue_chat_research(db, chat, self.t)
                pending = proxy.overview(db, include_feishu=False)
                self.assertEqual(pending["pending_items"][0]["id"], item["id"])
                self.assertEqual(pending["stats"]["pending_actionable"], 0)
                self.assertEqual(pending["stats"]["pending_fyi"], 1)
            self.assertTrue(proxy.run_reply_research_once(self.store))
            with self.store.read() as db:
                reviewed = proxy.overview(db, include_feishu=False)
            self.assertEqual(reviewed["stats"]["pending_actionable"], 1)
            self.assertIn(question, reviewed["pending_items"][0]["self_review"]["why_care"])
