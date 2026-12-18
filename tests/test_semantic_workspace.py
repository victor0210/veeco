"""Model-first Bot turns with deterministic workspace data and no live engines."""
import json
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, harness, line_routing, secretary_pulse, uploads
from workbench.mcp_server import get_proposal
from workbench.store import Store, confirm, create_candidate, now


class SemanticWorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "default_model": "demo", "has_enabled_agent": True,
        }))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        with self.store.tx() as db:
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            db.execute("INSERT INTO lines(id,name) VALUES('demo','Demo')")
            member = bot_group.create_member(db, {"name": "Agent", "line": "demo"}, store_root=self.store.root)
            self.sub = bot_group.ensure_member_thread(db, member["id"], store_root=self.store.root)["id"]
            self.task = create_candidate(db, {"line": "demo", "title": "Demo 页面的排版"})
            confirm(db, [{"id": self.task, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (self.task,))
            other = create_candidate(db, {"line": "personal", "title": "个人项目材料"})
            confirm(db, [{"id": other, "version": 1}])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (other,))
            create_candidate(db, {"line": "personal", "title": "无关待确认草案"})

    def send(self, text, decision, *, thread=None, **options):
        self.requests = []
        def respond(**request):
            self.requests.append(json.loads(request["user_text"]))
            return json.dumps(decision, ensure_ascii=False)
        return agent_core.chat_turn(
            self.store, thread or self.thread, text, page_context="bot", line_override="",
            cli_agent="codex", cli_qa_runner_fn=respond, remember_selection=False, include_state=False,
            **options,
        )["assistant_message"]

    def test_natural_language_is_not_a_control_or_confirmation(self):
        with (patch.object(secretary_pulse, "classify_workspace_pulse_intent", side_effect=AssertionError),
              patch.object(bot_hub, "try_apply_nl_policy_command", side_effect=AssertionError)):
            for text in ("请给我今日简报", "好的", "不同意这次提案", "先别设置提醒，只解释这项功能",
                         "帮我确认这段代码", "看看定时任务这个按钮是什么颜色",
                         "如果我设置提醒，同时切换到告警模式，会发生什么？",
                         "“今天的目标进展”这几个字怎么排版好看？"):
                with self.subTest(text=text):
                    answer = self.send(text, {"intent": "chat", "answer": "仅讨论"})
                    self.assertEqual(answer["content"], "仅讨论")
                    self.assertFalse(answer["cards"])

    def test_semantic_status_hits_live_data_and_respects_subbot_scope(self):
        with patch.object(secretary_pulse, "classify_workspace_pulse_intent", side_effect=AssertionError):
            reply = self.send("我这边还剩什么？", {"intent": "workspace", "slots": ["running", "deliverables"]},
                              thread=self.sub)
            self.assertEqual([c["props"]["id"] for c in reply["cards"]], [self.task])
            self.assertIn("1 项正在执行", reply["content"])
            self.assertNotIn("个人项目材料", reply["content"])
            reply = self.send("来份概览", {"intent": "workspace", "slots": ["goals", "projects", "today"]})
            self.assertEqual({c["component"] for c in reply["cards"]},
                             {"veeco.goal_pulse", "veeco.project_radar", "veeco.today_agenda"})
            reply = self.send("早上先看重点", {"intent": "workspace", "slots": ["briefing"]}, thread=self.sub)
            self.assertNotIn("个人项目材料", reply["content"])
            self.assertTrue(reply["content"])

    def test_button_slash_greeting_and_legacy_chat_always_consult_model(self):
        with patch.object(agent_core, "run_local_deterministic_turn", side_effect=AssertionError):
            for text, fields in (("今日简报", {"workspace_action": "pulse"}), ("/projects", {}),
                                 ("你好", {"provider_id": "chat"}), ("看看我的定时任务", {})):
                with self.subTest(text=text):
                    reply = self.send(text, {"intent": "chat", "answer": "仅讨论"}, **fields)
                    self.assertEqual(len(self.requests), 1)
                    self.assertEqual(self.requests[0]["当前消息"], text)
                    self.assertEqual(self.requests[0].get("快捷操作"), fields.get("workspace_action"))
                    self.assertEqual(reply["content"], "仅讨论")
                    self.assertFalse(reply["cards"])
        reply = self.send("进度", {"intent": "workspace", "slots": ["running"]},
                          workspace_action="running", thread=self.sub)
        self.assertEqual(reply["cards"][0]["props"]["id"], self.task)

    def test_unavailable_or_disabled_engine_never_uses_a_background_provider(self):
        with (patch.object(harness, "turn", wraps=harness.turn) as route,
              patch.object(agent_core, "run_local_deterministic_turn", side_effect=AssertionError),
              patch.object(bot_hub, "try_apply_nl_policy_command", side_effect=AssertionError),
              patch.object(line_routing, "_resolve_routing_engine", side_effect=AssertionError)):
            for fields in ({"provider_id": "chat"}, {"runtime_override": "local-deterministic"}, {}):
                with patch.object(agent_core, "agent_status", return_value={
                    "preferred_runtime": "local-deterministic", "default_model": "demo",
                }):
                    msg = agent_core.chat_turn(
                        self.store, self.thread, "每天 10 点巡检", page_context="bot",
                        include_state=False, workspace_action="pulse", **fields,
                    )["assistant_message"]
                    self.assertEqual(route.call_args.kwargs["engine"], "local")
                    self.assertIn("选择可用", msg["content"])
                    self.assertFalse(msg["cards"])
            self.assertEqual(route.call_count, 3)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM meta WHERE key LIKE 'agent_proposal:%'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 3)

    def test_focused_node_requires_valid_model_interjection_and_matching_task(self):
        text = "继续补充分页校验"
        focus = {"focus_kind": "node", "linked_task_id": self.task, "node_slug": "测试"}
        def count():
            with self.store.read() as db:
                return db.execute("SELECT count(*) FROM events WHERE kind='material' AND task=?",
                                  (self.task,)).fetchone()[0]
        for decision in ({"intent": "chat", "answer": "先核查"},
                         {"intent": "node_interject", "request": "另外一个指令"},
                         {"intent": "node_interject", "request": text, "task_id": self.task}):
            self.send(text, decision, thread=self.sub, focused_context=focus)
            self.assertTrue(self.requests)
            self.assertEqual(count(), 0)
        valid = {"intent": "node_interject", "request": text}
        for mismatch in ({"matter_id": "missing", "node_id": "missing"}, {"line": "personal"}):
            self.send(text, valid, thread=self.sub, focused_context={**focus, **mismatch})
            self.assertEqual(count(), 0)
        answer = self.send(text, valid, thread=self.sub, focused_context=focus)
        self.assertIn("已将指令", answer["content"])
        self.assertEqual(count(), 1)

    def test_node_changed_during_inference_cannot_resume_or_modify_work(self):
        text = "继续验证"
        def respond(**kwargs):
            with self.store.tx() as db:
                db.execute("UPDATE tasks SET status='paused' WHERE id=?", (self.task,))
            return json.dumps({"intent": "node_interject", "request": text})
        answer = agent_core.chat_turn(
            self.store, self.sub, text, page_context="bot", cli_agent="codex", cli_qa_runner_fn=respond,
            focused_context={"focus_kind": "node", "linked_task_id": self.task}, include_state=False,
        )["assistant_message"]
        self.assertIn("未写入", answer["content"])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (self.task,)).fetchone()[0], "paused")
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE kind='material'").fetchone()[0], 0)

    def test_schedule_only_persists_manual_proposal_for_current_request(self):
        text = "每天早上 9 点帮我巡检构建状态"
        request = {"intent": "workspace", "slots": ["schedule_proposal"], "request": text,
                   "schedule": {"repeat_kind":"daily","time_of_day":"09:00"}}
        with self.store.tx() as db:
            doc = uploads.save_upload_bytes(db, self.store.root, "personal", b"sample", "sample.txt", allow_file=True)
        self.send(text, request, attachment_ids=[doc["id"]])
        self.send(text, {**request, "request": "另一个指令"})
        self.send(text, {**request, "slots": ["schedule_proposal", "today"]})
        self.send(text, {**request, "line": "personal"})
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM meta WHERE key LIKE 'agent_proposal:%'").fetchone()[0], 0)
        reply = self.send(text, request, thread=self.sub)
        self.assertEqual(len(reply["cards"]), 1)
        card = reply["cards"][0]
        self.assertEqual(card["kind"], "schedule_proposal")
        with self.store.read() as db:
            proposal = get_proposal(db, card["id"])
            self.assertEqual((proposal["status"], proposal["line"], proposal["thread_id"]), ("pending", "demo", self.sub))
            self.assertEqual(proposal["payload"]["instructions"], text)
            self.assertEqual(db.execute("SELECT count(*) FROM schedules").fetchone()[0], 0)
        listed = self.send("看看我设过什么", {"intent": "workspace", "slots": ["schedule_list"]})
        self.assertIn("还没有配置定时任务", listed["content"])

    def test_stale_schedule_result_cannot_emit_a_proposal(self):
        text = "每天早上 9 点帮我巡检构建状态"

        def respond(**request):
            with self.store.tx() as db:
                db.execute("INSERT INTO agent_messages(id,thread,role,content,created) VALUES('next',?,'user','取消',?)",
                           (self.thread, now()))
            return json.dumps({"intent": "workspace", "slots": ["schedule_proposal"], "request": text,
                   "schedule": {"repeat_kind":"daily","time_of_day":"09:00"}})

        answer = agent_core.chat_turn(
            self.store, self.thread, text, page_context="bot", cli_agent="codex",
            cli_qa_runner_fn=respond, include_state=False,
        )["assistant_message"]
        self.assertFalse(answer["cards"])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM meta WHERE key LIKE 'agent_proposal:%'").fetchone()[0], 0)

    def _target(self, **extras):
        with self.store.read() as db:
            revision = db.execute("SELECT revision FROM tasks WHERE id=?", (self.task,)).fetchone()[0]
        return {"focus_kind": "task", "linked_task_id": self.task, "revision": revision, "line": "demo", **extras}

    def _follow(self, target, decision=None, *, text="按这个方案继续完成验证", thread=None, **options):
        self.requests = []
        def respond(**request):
            self.requests.append(json.loads(request["user_text"]))
            if callable(decision):
                return decision()
            return json.dumps(decision) if decision else None
        return agent_core.chat_turn(
            self.store, thread or self.thread, text, page_context="bot", line_override=target["line"],
            focused_context=target, cli_agent="codex", cli_qa_runner_fn=respond, include_state=False,
            remember_selection=False, **options,
        )

    def test_task_followup_requires_grounded_model_approval_and_a_current_task(self):
        from workbench import task_queue
        from workbench.store import Problem
        target = self._target()
        for decision, mode in ((None, "failed"), ({"intent": "unknown"}, "failed"),
                               ({"intent": "chat", "answer": "只讨论"}, "chat"),
                               ({"intent": "execute", "request": "按这个方案继续完成验证",
                                 "summary": "继续验证", "constraints": []}, "failed"),
                               ({"intent": "node_interject", "request": "继续"}, "failed")):
            result = self._follow(target, decision)
            self.assertEqual(result["followup"], {"mode": mode, "task_id": self.task})
            self.assertEqual(self.requests[0]["聚焦"]["类型"], "选中任务")
        for invalid in ({"revision": -1}, {"revision": True}, {"line": "personal"}, {"linked_task_id": "gone"}):
            with self.assertRaises(Problem) as exc:
                self._follow({**target, **invalid})
            self.assertEqual(exc.exception.status, 409)
            self.assertFalse(self.requests)
        with self.store.read() as db:
            self.assertFalse(task_queue.list_queue(db, self.task))
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 3)

    def test_task_interjection_steers_immediately_by_default_and_queues_with_slash_queue(self):
        from unittest.mock import patch
        from workbench import agents, collab, task_queue
        text = "请补充分页的空值测试"
        with self.store.tx() as db:
            doc = uploads.save_upload_bytes(db, self.store.root, "demo", b"sample", "sample.txt", allow_file=True)
            ref = create_candidate(db, {"line": "demo", "title": "验收示例"})
            confirm(db, [{"id": ref, "version": 1}])
            db.execute("UPDATE tasks SET lease='held' WHERE id=?", (self.task,))
        with patch.object(agents, "cancel_task_process", return_value=True) as mock_cancel:
            result = self._follow(self._target(), {"intent": "node_interject", "request": text},
                                  text=text, thread=self.sub, attachment_ids=[doc["id"]], referenced_task_ids=[ref])
        self.assertEqual(result["followup"]["task_id"], self.task)
        self.assertEqual(result["followup"]["mode"], "steered")
        self.assertTrue(result["followup"]["interrupted"])
        self.assertTrue(result.get("interrupted"))
        mock_cancel.assert_called_once_with(self.task, expected_lease="held")
        self.assertEqual(result["assistant_message"]["cards"][0]["id"], self.task)
        self.assertEqual(result["assistant_message"]["cards"][0]["followup_mode"], "steered")
        with self.store.read() as db:
            self.assertEqual(tuple(db.execute("SELECT status,lease FROM tasks WHERE id=?", (self.task,)).fetchone()),
                             ("queued", ""))
            self.assertFalse(task_queue.list_queue(db, self.task))
            fb = task_queue.get_steer_feedback(db, self.task)
            self.assertIsNotNone(fb)
            self.assertEqual(fb["state"], "restarting")
            self.assertEqual(collab.load_stored_task_references(db, self.task)[0]["id"], ref)

        # Explicit /queue queues without interrupting lease
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='running', lease='held2' WHERE id=?", (self.task,))
            rev_now = db.execute("SELECT revision FROM tasks WHERE id=?", (self.task,)).fetchone()[0]
        q_text = "顺便补一下超时重试日志"
        with patch.object(agents, "cancel_task_process", return_value=True) as mock_cancel_q:
            res_q = self._follow(self._target(revision=rev_now), {"intent": "node_interject", "request": q_text},
                                 text="/queue " + q_text, thread=self.sub)
        self.assertEqual(res_q["followup"], {"task_id": self.task, "mode": "queued", "queue_size": 1})
        mock_cancel_q.assert_not_called()
        with self.store.read() as db:
            self.assertEqual(tuple(db.execute("SELECT status,lease FROM tasks WHERE id=?", (self.task,)).fetchone()),
                             ("running", "held2"))
            item, = task_queue.list_queue(db, self.task)
            self.assertEqual(item["text"], q_text)

    def test_done_task_continues_with_selected_agent_plan_and_attachments(self):
        from workbench import goals_plans
        from workbench.store import task_params_map
        text = "请开始下一轮，先规划验证方案"
        with self.store.tx() as db:
            doc = uploads.save_upload_bytes(db, self.store.root, "demo", b"sample", "sample.txt", allow_file=True)
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (self.task,))
        target = self._target(exec_mode="sandbox", plan_mode=True, override_agent="claude",
                              override_params={"model": "chosen", "effort": "high"})
        result = self._follow(target, {"intent": "node_interject", "request": text},
                              text=text, attachment_ids=[doc["id"]])
        self.assertEqual(result["followup"], {"task_id": self.task, "mode": "followup", "round": 2})
        with self.store.read() as db:
            row = db.execute("SELECT agent,body FROM candidates WHERE id=?", (self.task,)).fetchone()
            self.assertEqual(tuple(row), ("claude", text))
            self.assertEqual(task_params_map(db)[self.task], target["override_params"])
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + self.task,)).fetchone()[0],
                             "sandbox")
            self.assertTrue(goals_plans.has_task_plan(db, self.task))
            self.assertEqual(uploads.resolved_attachments(db, self.task)[0]["id"], doc["id"])

    def test_intervening_message_or_revision_change_blocks_task_followup(self):
        from workbench import task_queue
        for change in ("message", "revision"):
            def respond():
                with self.store.tx() as db:
                    if change == "message":
                        db.execute("INSERT INTO agent_messages(id,thread,role,content,created) VALUES('next',?,'user','取消',?)",
                                   (self.thread, now()))
                    else:
                        db.execute("UPDATE tasks SET revision=revision+1 WHERE id=?", (self.task,))
                return json.dumps({"intent": "node_interject", "request": "继续验证"})

            result = self._follow(self._target(), respond, text="继续验证")
            self.assertEqual(result["followup"]["mode"], "failed")
            with self.store.read() as db:
                self.assertFalse(task_queue.list_queue(db, self.task))

    def test_task_followup_http_wakes_only_after_write(self):
        from routing_replay.clients import _client
        with _client() as (store, master, child, model, send), patch("workbench.server.wake_workers") as wake:
            with store.tx() as db:
                tid = create_candidate(db, {"line": "personal", "title": "补充示例"})
                confirm(db, [{"id": tid, "version": 1}])
                revision = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()[0]
            focus = {"focus_kind": "task", "linked_task_id": tid, "line": "personal", "revision": revision}
            with self.assertRaisesRegex(RuntimeError, "HTTP 409"):
                send(thread_id=child["thread_id"], bot_member_id=child["id"], focused_context=focus)
            model.assert_not_called()
            fields = {"thread_id": master, "bot_member_id": "master", "focused_context": focus}
            self.assertEqual(send(**fields)["followup"]["mode"], "chat")
            wake.assert_not_called()
            model.return_value = ('{"intent":"node_interject","request":"继续补充"}', "cli-light:stub", "demo")
            self.assertEqual(send(message="继续补充", **fields)["followup"]["mode"], "material")
            wake.assert_called_once_with()
            with self.assertRaisesRegex(RuntimeError, "HTTP 409"):
                send(message="继续补充", **fields)
            wake.assert_called_once_with()
