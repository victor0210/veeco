"""Integration tests wiring harness.turn -> secretary_tools -> agent_core DB contracts."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import brain_harness, harness, intent_feedback, secretary_store, secretary_tools, task_queue
from workbench.store import Store, now, pack


class SecretaryToolsIntegrationTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.td = td
        self.store = Store(td.name)
        repo_a = Path(td.name) / "repo_a"
        repo_b = Path(td.name) / "repo_b"
        repo_a.mkdir()
        repo_b.mkdir()
        (repo_a / "schema.py").write_text("archived_at = Column(DateTime)\n", encoding="utf-8")
        (repo_b / "config.py").write_text("PAGE_SIZE = 20\n", encoding="utf-8")
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('a','Alpha')")
            db.execute("INSERT INTO lines(id,name) VALUES('b','Bravo')")
            db.execute("INSERT INTO targets(id,line,name,path,kind) VALUES('tg_a','a','workspace',?,'git')", (str(repo_a),))
            db.execute("INSERT INTO targets(id,line,name,path,kind) VALUES('tg_b','b','workspace',?,'git')", (str(repo_b),))
            # Seed one running task on Alpha with a queued follow-up for T050 test
            db.execute(
                "INSERT INTO candidates(id,line,title,body,source,flow,status,created) VALUES('t1','a','Fix export','b','Agent 起草','fix','confirmed',?)",
                (now(),),
            )
            db.execute(
                "INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('t1','a','running',?,?,0)",
                (now(), now()),
            )
            task_queue.enqueue_message(db, "t1", "上次提交的附加说明")

    def test_harness_turn_dispatches_to_secretary_tools_and_keeps_runner_legacy(self):
        # 1. When runner is provided (routing_replay mock), MUST bypass secretary_tools!
        with patch("workbench.secretary_tools.run_secretary_harness_turn") as mock_st:
            with patch("workbench.harness._decide", return_value=("legacy", [], "mock", "m")):
                out = harness.turn(
                    self.store,
                    text="你好",
                    history=[],
                    line="",
                    engine="auto",
                    params={},
                    attachments=[],
                    executor="auto",
                    runner=lambda **_k: {"text": "{}"},
                )
        self.assertFalse(mock_st.called)
        self.assertEqual(out[0], "legacy")

        # 2. When runner is None and tool provider resolves, secretary_tools handles it
        fake_prov = {"api_format": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost", "api_key": "k"}

        def fake_call_provider_chat(_prov, body, timeout=30):
            if len([m for m in body["messages"] if m.get("role") == "tool"]) == 0:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {"id": "c1", "type": "function", "function": {"name": "query_workbench", "arguments": '{"slots":["goals"]}'}},
                                    {"id": "c2", "type": "function", "function": {"name": "query_workbench", "arguments": '{"slots":["running"]}'}},
                                ],
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
                }
            return {
                "choices": [{"message": {"role": "assistant", "content": "已查完专项目标与运行任务，当前 Alpha 有 1 个任务运行中。"}}],
                "usage": {"prompt_tokens": 30, "completion_tokens": 10, "total_tokens": 40},
            }

        audit = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_call_provider_chat):
                    res = harness.turn(
                        self.store,
                        text="我的专项哪些还没启动？",
                        history=[],
                        line="",
                        engine="model:gemini",
                        params={},
                        attachments=[],
                        executor="model:gemini",
                        runner=None,
                        audit=audit,
                    )
        self.assertEqual(audit.get("harness_engine"), "hybrid_v2")
        # Accumulated queried slots (never overwritten on 2nd query_workbench call!)
        self.assertEqual(audit.get("workspace_slot"), "goals+running")
        self.assertIn("Alpha", res[0])

    def test_control_task_host_guard_blocks_ambiguous_queued_cancel_and_offer_read(self):
        fake_prov = {"api_format": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost", "api_key": "k"}

        # Scenario A: T050 — queued_messages present, model calls control_task(target_scope="unspecified")
        step = {"n": 0}

        def fake_t050(_prov, body, timeout=30):
            step["n"] += 1
            if "tools" not in body:
                return {"choices": [{"message": {"role": "assistant", "content": '{"allow":false,"instead":"clarify","reason":"queued_messages ambiguous"}'}}]}
            if step["n"] == 1:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "c1",
                                        "type": "function",
                                        "function": {"name": "control_task", "arguments": '{"action":"cancel","target_scope":"unspecified"}'},
                                    }
                                ],
                            }
                        }
                    ]
                }
            return {"choices": [{"message": {"role": "assistant", "content": "你想撤回排队的附加说明，还是停止整个任务？"}}]}

        audit = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_t050):
                    harness.turn(
                        self.store,
                        text="你帮我撤回一下",
                        history=[],
                        line="a",
                        engine="model:gemini",
                        params={},
                        attachments=[],
                        executor="model:gemini",
                        focus={"linked_task_id": "t1", "line": "a"},
                        audit=audit,
                    )
        self.assertEqual(audit.get("intent"), "clarify")

        # Scenario B: P005 — inspect_project_source with empty project returns inspect_project picker card
        rt_step = {"n": 0}

        def fake_p005(_prov, body, timeout=30):
            rt_step["n"] += 1
            if rt_step["n"] == 1:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {"id": "c1", "type": "function", "function": {"name": "inspect_project_source", "arguments": '{"project":"","terms":["20"]}'}}
                                ],
                            }
                        }
                    ]
                }
            return {"choices": [{"message": {"role": "assistant", "content": "请选择要核查的项目："}}]}

        audit2 = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_p005):
                    res2 = harness.turn(
                        self.store,
                        text="这个 20 是写死的么？从源码确认一下。",
                        history=[],
                        line="",
                        engine="model:gemini",
                        params={},
                        attachments=[],
                        executor="model:gemini",
                        audit=audit2,
                    )
        self.assertEqual(audit2.get("intent"), "offer_read")
        self.assertTrue(any(c.get("kind") == "inspect_project" for c in res2[1]))

    def test_single_writer_feedback_dedup_and_f037_none_contract(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO agent_threads(id,title,line,created,updated) VALUES('th1','T','a',?,?)", (now(), now()))
            db.execute("INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES('q1','th1','user','x','','','[]','[]',?)", (now(),))
            db.execute("INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES('r1','th1','assistant','y','','','[]','[]',?)", (now(),))
            db.execute(
                "INSERT INTO secretary_turns(owner,question,reply,bot,line,binding,intent,result,calls,elapsed_ms,created) VALUES('master','q1','r1','master','a','','chat','ok',1,10,?)",
                (now(),),
            )
            old_lesson = secretary_store.record_habit_revision(
                db, habit_id="", target_kind="intent", bot_id="master", line="a",
                prevent_pattern="intent:other", lesson_text="old hint",
            )
            intent_feedback.start(db, old_lesson["id"], "a", "other")
            db.execute(
                "INSERT INTO secretary_applications(reply,lesson,revision,feedback,created) VALUES('r1',?,1,'',?)",
                (old_lesson["id"], now()),
            )
            rt = secretary_tools.SecretarySessionRuntime(
                self.store,
                text="嗯，不对，我让你查源码不是建单",
                history=[{"id": "r1", "role": "assistant", "content": "已起草"}],
                line="a",
                executor="auto",
                projects=[{"id": "a", "name": "Alpha"}],
                all_projects=[{"id": "a", "name": "Alpha"}],
                focus=None,
                references=[],
                attachments=[],
                offer=None,
                inspection=None,
                audit={},
                ctx_obj={"previous_assistant_intent": "chat", "previous_application_reply": "r1"},
            )
        r_first = rt.execute("record_turn_feedback", {"verdict": "correction", "reason": "just inspect"})
        r_dup = rt.execute("record_turn_feedback", {"verdict": "correction", "reason": "duplicate"})
        self.assertTrue(r_first["ok"])
        self.assertTrue(r_dup.get("dedup"))
        # Deferred write (P1-6): ZERO DB rows before post-loop commit!
        with self.store.read() as db:
            cnt_before = db.execute("SELECT COUNT(*) FROM secretary_adaptations").fetchone()[0]
        self.assertEqual(cnt_before, 1)
        rt.commit_pending_feedback()
        with self.store.read() as db:
            # Must create exactly 1 new adaptation lesson after commit
            cnt = db.execute("SELECT COUNT(*) FROM secretary_adaptations").fetchone()[0]
        self.assertEqual(cnt, 2)

    def test_p0_and_p1_isolation_selection_control_and_override_contracts(self):
        # P0-1: deliverables cross-line leak guard
        with self.store.tx() as db:
            db.execute("INSERT INTO candidates(id,line,title,body,source,flow,status,created) VALUES('db1','b','Bravo Secret','b','Agent 起草','brief','confirmed',?)", (now(),))
            db.execute("INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('db1','b','done',?,?,0)", (now(), now()))
            db.execute("INSERT INTO deliveries(task,body,created) VALUES('db1','CONFIDENTIAL_BRAVO_SECRET',?)", (now(),))
            db.execute("INSERT INTO candidates(id,line,title,body,source,flow,status,created) VALUES('da1','a','Alpha Deliv','b','Agent 起草','brief','confirmed',?)", (now(),))
            db.execute("INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('da1','a','done',?,?,0)", (now(), now()))
            db.execute("INSERT INTO deliveries(task,body,created) VALUES('da1','ALPHA_PUBLIC_OK',?)", (now(),))

        rt_a = secretary_tools.SecretarySessionRuntime(
            self.store, text="查看交付", history=[], line="a", executor="auto",
            projects=[{"id": "a", "name": "Alpha"}], all_projects=[{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Bravo"}],
            focus=None, references=[], attachments=[], offer=None, inspection=None, audit={}, ctx_obj={},
        )
        deliv_res = rt_a.execute("query_workbench", {"slots": ["deliverables"]})
        deliv_titles = [d["title"] for d in deliv_res["workbench"]["deliverables"]]
        self.assertEqual(deliv_titles, ["Alpha Deliv"])

        # P1-4: propose_goal cross-line lock conflict guard
        g_conflict = rt_a.execute("propose_goal", {"project": "Bravo", "title": "Cross Goal", "intent": "plan"})
        self.assertFalse(g_conflict["ok"])
        self.assertEqual(rt_a.actual_intent, "clarify")

        # P1-5: 1-based choice_index=1 vs project="Bravo" on [Alpha, Bravo] detects conflict
        rt_sel = secretary_tools.SecretarySessionRuntime(
            self.store, text="选第一个 Bravo", history=[], line="", executor="auto",
            projects=[{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Bravo"}],
            all_projects=[{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Bravo"}],
            focus=None, references=[], attachments=[],
            offer={"kind": "draft_project", "choices": [{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Bravo"}], "draft": {"title": "Fix export", "body": "Fix it"}},
            inspection=None, audit={}, ctx_obj={},
        )
        sel_conflict = rt_sel.execute("select_pending_choice", {"choice_index": 1, "project": "Bravo"})
        self.assertFalse(sel_conflict["ok"])
        self.assertEqual(rt_sel.actual_intent, "clarify")

        # Valid draft_project selection constructs harness.Draft cleanly
        sel_ok = rt_sel.execute("select_pending_choice", {"choice_index": 1, "project": "Alpha"})
        self.assertTrue(sel_ok["ok"])
        self.assertTrue(sel_ok["draft_prepared"])
        self.assertIsInstance(rt_sel.result_obj, harness.Draft)
        self.assertEqual(rt_sel.result_obj.data["line"], "a")

        # P1-6: refine_pending_draft hidden when focused_task is active
        tools_with_focus = secretary_tools.scoped_tool_names({"editable_drafts": [{"candidate_id": "x"}], "focused_task": {"task_id": "t1"}})
        self.assertNotIn("refine_pending_draft", tools_with_focus)

        # P1-2: control_task returns static non-mutating guidance + passive task card
        fake_prov = {"protocol": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost", "api_key": "k"}

        def fake_ctrl(_prov, body, timeout=30):
            if "tools" not in body:
                return {"choices": [{"message": {"role": "assistant", "content": '{"allow":true}'}}]}
            if not any(m.get("role") == "tool" for m in body["messages"]):
                return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "control_task", "arguments": '{"action":"pause","target_scope":"main_task"}'}}]}}]}
            return {"choices": [{"message": {"role": "assistant", "content": "已为您暂停任务"}}]}

        aud_ctrl = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_ctrl):
                    res_ctrl = harness.turn(
                        self.store, text="把当前主任务暂停", history=[], line="a", engine="model:gemini",
                        params={}, attachments=[], executor="model:gemini",
                        focus={"linked_task_id": "t1", "line": "a"}, audit=aud_ctrl,
                    )
        self.assertEqual(res_ctrl[0], "任务状态尚未改变。请在任务详情里选择要执行的操作。")
        self.assertTrue(any(c.get("kind") == "task" and c.get("passive") for c in res_ctrl[1]))

        # P1-7: blocked_instead='clarify' overrides earlier query_workbench workspace slot
        step_blk = {"n": 0}

        def fake_blk(_prov, body, timeout=30):
            step_blk["n"] += 1
            if "tools" not in body:
                return {"choices": [{"message": {"role": "assistant", "content": '{"allow":false,"instead":"clarify","reason":"ambiguous queued target"}'}}]}
            if step_blk["n"] == 1:
                return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [{"id": "q1", "type": "function", "function": {"name": "query_workbench", "arguments": '{"slots":["running"]}'}}]}}]}
            if step_blk["n"] == 2:
                return {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [{"id": "k1", "type": "function", "function": {"name": "control_task", "arguments": '{"action":"withdraw_queued","target_scope":"queued_message"}'}}]}}]}
            return {"choices": [{"message": {"role": "assistant", "content": "你想撤回排队补充说明还是停止整个任务？"}}]}

        aud_blk = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_blk):
                    harness.turn(
                        self.store, text="帮我撤回一下", history=[], line="a", engine="model:gemini",
                        params={}, attachments=[], executor="model:gemini",
                        focus={"linked_task_id": "t1", "line": "a"}, audit=aud_blk,
                    )
        self.assertEqual(aud_blk.get("intent"), "clarify")

    def test_propose_task_draft_persists_atomically_via_draft_contract(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO agent_threads(id,title,line,created,updated) VALUES('th_d','Draft','a',?,?)", (now(), now()))
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES('msg_d','th_d','user','帮 Alpha 拟个修导出空白的研发单','','','[]','[]',?)",
                (now(),),
            )
            rt = secretary_tools.SecretarySessionRuntime(
                self.store,
                text="帮 Alpha 拟个修导出空白的研发单",
                history=[],
                line="a",
                executor="auto",
                projects=[{"id": "a", "name": "Alpha"}],
                all_projects=[{"id": "a", "name": "Alpha"}],
                focus=None,
                references=[],
                attachments=[],
                offer=None,
                inspection=None,
                audit={},
                ctx_obj={"current_message": "帮 Alpha 拟个修导出空白的研发单"},
                params={"effort": "low"},
                inherit_project_exec=False,
            )
        res = rt.execute("propose_task_draft", {"project": "Alpha", "title": "修复导出空白页", "summary": "排查分页逻辑", "flow": "fix"})
        self.assertTrue(res["ok"])
        self.assertIsInstance(rt.result_obj, harness.Draft)
        self.assertTrue(rt.result_obj.auto_start_eligible)
        self.assertEqual(rt.result_obj.data["flow"], "build")
        with self.store.tx() as db:
            txt, cards = rt.result_obj.persist(db, "th_d", "msg_d", auto_start=False)
            self.assertTrue(cards)
            self.assertEqual(cards[0]["kind"], "candidate")
            cand = db.execute("SELECT flow, status, title FROM candidates WHERE id=?", (cards[0]["id"],)).fetchone()
            self.assertEqual((cand["flow"], cand["status"], cand["title"]), ("build", "pending", "修复导出空白页"))

        # Fail-closed string booleans & draft_only hold
        rt.rollback_step_drafts()
        res_str_false = rt.execute(
            "propose_task_draft",
            {"project": "Alpha", "title": "暂缓修复", "summary": "先留草稿", "auto_start": "false"},
        )
        self.assertTrue(res_str_false["ok"])
        self.assertFalse(rt.result_obj.auto_start_eligible)
        rt.rollback_step_drafts()
        res_draft_only = rt.execute(
            "propose_task_draft",
            {"project": "Alpha", "title": "仅草稿", "summary": "先拟单不启动", "draft_only": True},
        )
        self.assertTrue(res_draft_only["ok"])
        self.assertFalse(rt.result_obj.auto_start_eligible)

    def test_cli_json_actions_parity_toggle(self):
        cli_spec = {"kind": "cli", "cli_id": "antigravity", "agent": "antigravity", "model": "gemini-4-neon-high"}
        calls = {"n": 0}

        def fake_cli_turn(*args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return (
                    '{"tool_calls": [{"name": "query_workbench", "arguments": {"slots": ["projects"]}}], "final_answer": ""}',
                    "cli-light:antigravity",
                    "gemini-4-neon-high",
                )
            return (
                '{"tool_calls": [], "final_answer": "当前共有 Alpha 等项目。"}',
                "cli-light:antigravity",
                "gemini-4-neon-high",
            )

        aud_on = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_CLI": "1", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.line_routing._resolve_routing_engine", return_value=cli_spec):
                with patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_cli_turn):
                    res = harness.turn(
                        self.store,
                        text="看看我有哪些项目",
                        history=[],
                        line="",
                        engine="antigravity",
                        params={},
                        attachments=[],
                        executor="antigravity",
                        audit=aud_on,
                    )
        self.assertEqual(aud_on.get("harness_engine"), "hybrid_v2")
        self.assertEqual((aud_on.get("trace_detail") or {}).get("transport"), "json_actions")
        self.assertIn("Alpha", res[0])
        self.assertEqual(res[2], "cli-light:antigravity")
        self.assertEqual(res[3], "gemini-4-neon-high")
        self.assertEqual(calls["n"], 2)

        # Default Route B: even with APLIOT_HARNESS_CLI=1, Secretary stays on legacy _decide unless APLIOT_HARNESS_SECRETARY=1.
        aud_def = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_CLI": "1", "APLIOT_HARNESS_SECRETARY": ""}):
            with patch("workbench.secretary_tools.run_secretary_harness_turn") as mock_st:
                with patch("workbench.harness._decide", return_value=("legacy-default", [], "cli", "m")):
                    res_def = harness.turn(
                        self.store,
                        text="看看我有哪些项目",
                        history=[],
                        line="",
                        engine="antigravity",
                        params={},
                        attachments=[],
                        executor="antigravity",
                        audit=aud_def,
                    )
        self.assertFalse(mock_st.called)
        self.assertEqual(res_def[0], "legacy-default")

        # With APLIOT_HARNESS_CLI unset, CLI engine stays on existing legacy path.
        aud_off = {}
        legacy_calls = {"n": 0}

        def fake_legacy_turn(*args, **kwargs):
            legacy_calls["n"] += 1
            return (
                '{"intent": "chat", "answer": "legacy cli ok"}',
                "cli-light:antigravity",
                "gemini-4-neon-high",
            )

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_CLI": ""}):
            with patch("workbench.line_routing._resolve_routing_engine", return_value=cli_spec):
                with patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_legacy_turn):
                    res_off = harness.turn(
                        self.store,
                        text="看看我有哪些项目",
                        history=[],
                        line="",
                        engine="antigravity",
                        params={},
                        attachments=[],
                        executor="antigravity",
                        audit=aud_off,
                    )
        self.assertNotEqual(aud_off.get("harness_engine"), "hybrid_v2")
        self.assertGreaterEqual(legacy_calls["n"], 1)
        self.assertTrue(res_off[0])

    def test_multiline_offer_draft_and_unique_prefix_line_resolution(self):
        projs = [
            {"id": "personal", "name": "个人工作"},
            {"id": "p_vmeg_core", "name": "vmeg-core"},
            {"id": "p_vmeg_tkp", "name": "vmeg-tkp"},
            {"id": "p_veeco", "name": "veeco"},
        ]
        rt = secretary_tools.SecretarySessionRuntime(
            self.store,
            text="帮我查查纽约的天气",
            history=[],
            line="",
            executor="auto",
            projects=projs,
            all_projects=projs,
            focus=None,
            references=[],
            attachments=[],
            offer=None,
            inspection=None,
            audit={},
            ctx_obj={},
        )
        # Unique substring '个人' -> 'personal'; ambiguous 'vmeg' -> ''
        self.assertEqual(rt._resolve_line("个人"), "personal")
        self.assertEqual(rt._resolve_line("「个人」"), "personal")
        self.assertEqual(rt._resolve_line("vmeg"), "")
        self.assertEqual(rt._resolve_line("veeco"), "p_veeco")

        # Calling propose_task_draft without project in multi-line inbox emits a draft_project choice card
        res1 = rt.execute("propose_task_draft", {"title": "查询纽约当前天气", "summary": "获取纽约实时天气", "flow": "research"})
        self.assertTrue(res1["ok"])
        self.assertTrue(res1.get("awaiting_project_choice"))
        self.assertEqual(rt.actual_intent, "offer_draft")
        self.assertEqual(len(rt.cards), 1)
        self.assertEqual(rt.cards[0]["kind"], "draft_project")

        # Follow-up turn answering '个人' resolves pending offer cleanly into a ready Draft
        rt2 = secretary_tools.SecretarySessionRuntime(
            self.store,
            text="个人吧",
            history=[],
            line="",
            executor="auto",
            projects=projs,
            all_projects=projs,
            focus=None,
            references=[],
            attachments=[],
            offer=rt.cards[0],
            inspection=None,
            audit={},
            ctx_obj={},
        )
        res2 = rt2.execute("select_pending_choice", {"project": "个人"})
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["line"], "personal")
        self.assertIsInstance(rt2.result_obj, harness.Draft)
        self.assertEqual(rt2.result_obj.data["line"], "personal")
        self.assertEqual(rt2.result_obj.data["title"], "查询纽约当前天气")

        # Legacy harness._selected_project also accepts '个人吧' (and short proposed '个人') on an active draft_project offer
        chosen_legacy = harness._selected_project(
            {"intent": "select", "request": "个人吧", "project": "个人"},
            "个人吧",
            rt.cards[0],
            projs,
            locked=False,
            all_projects=projs,
        )
        self.assertIsNotNone(chosen_legacy)
        self.assertEqual(chosen_legacy["id"], "personal")

    def test_personal_autostart_one_call_router_effort_and_safety_vetoes(self):
        import base64
        from workbench import agent_core, agents, bot_hub, collab, project_awareness, store as store_mod, uploads

        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
        )

        with self.store.tx() as db:
            bot_th = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            project_awareness.save_brief(db, "a", "Alpha 核心导出服务", "")

        # build_turn_context enriches public project briefs + personal workspace role
        with self.store.read() as db:
            all_p = [dict(r) for r in db.execute("SELECT id, name FROM lines").fetchall()]
        ctx_check = secretary_tools.build_turn_context(
            self.store,
            text="帮我查查纽约的天气",
            history=[],
            line="",
            focus=None,
            references=[],
            attachments=[],
            offer=None,
            projects=all_p,
            scope=None,
        )
        by_pid = {p["id"]: p for p in ctx_check["available_projects"]}
        self.assertIn("通用个人事务", by_pid["personal"].get("brief", ""))

        # 1) E2E chat_turn on personal ('个人工作') with verbose >=180-char summary + composer effort='high':
        #    - Router receives effort='low' (with thinking_budget stripped) and exits in calls == 1
        #    - Task auto-starts immediately on line='personal' (status='queued', card kind='task')
        #    - Worker preserves user's selected model_params={'effort': 'high'}
        seen_router_calls: list[tuple[dict, dict]] = []
        long_summary = (
            "Retrieve the current real-time weather conditions in New York City including temperature, "
            "humidity, wind speed, precipitation probability, and short-term forecast details for today."
        )
        self.assertGreaterEqual(len(long_summary), 180)

        def fake_personal_weather(prov, body, timeout=30):
            seen_router_calls.append((dict(prov), dict(body)))
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "cw1",
                                    "type": "function",
                                    "function": {
                                        "name": "propose_task_draft",
                                        "arguments": json.dumps(
                                            {
                                                "project": "个人工作",
                                                "title": "查询纽约当前天气",
                                                "summary": long_summary,
                                                "flow": "research",
                                            },
                                            ensure_ascii=False,
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            }

        fake_prov_hi = {
            "protocol": "gemini",
            "model": "gemini-2.5-flash",
            "base_url": "http://localhost",
            "api_key": "k",
            "effort": "high",
            "thinking_budget": 16384,
        }
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_personal_weather):
                    with patch.object(agents, "wake_workers") as mock_wake:
                        turn_out = agent_core.chat_turn(
                            self.store,
                            bot_th,
                            "帮我查查纽约的天气",
                            page_context="bot",
                            cli_agent="antigravity",
                            model_params={"effort": "high"},
                            inherit_project_exec=False,
                            remember_selection=False,
                            include_state=False,
                        )
        asst_msg = turn_out["assistant_message"]
        self.assertEqual(len(seen_router_calls), 1)
        router_prov_used, router_body_used = seen_router_calls[0]
        self.assertEqual(router_prov_used.get("effort"), "low")
        self.assertNotIn("thinking_budget", router_prov_used)
        self.assertEqual(router_body_used.get("_effort"), "low")
        self.assertEqual(asst_msg["cards"][0]["kind"], "task")
        mock_wake.assert_called_once()
        weather_tid = asst_msg["cards"][0]["id"]
        with self.store.tx() as db:
            t_row = db.execute("SELECT line, status FROM tasks WHERE id=?", (weather_tid,)).fetchone()
            self.assertEqual((t_row["line"], t_row["status"]), ("personal", "queued"))
            claimed = store_mod.claim(db, ["antigravity"])
            self.assertEqual(claimed["id"], weather_tid)
            self.assertEqual(claimed["model_params"].get("effort"), "high")

        # 2) Raw user_text destructive token ('rm -rf') omitted from model's title/summary MUST still veto auto-start!
        def fake_paraphrased_rm(_prov, _body, timeout=30):
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "crm1",
                                    "type": "function",
                                    "function": {
                                        "name": "propose_task_draft",
                                        "arguments": json.dumps(
                                            {
                                                "project": "Alpha",
                                                "title": "清理旧构建缓存目录",
                                                "summary": "清理本地临时构建文件释放磁盘空间",
                                                "flow": "ops",
                                                "risk": "low",
                                            },
                                            ensure_ascii=False,
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_paraphrased_rm):
                    rm_out = agent_core.chat_turn(
                        self.store,
                        bot_th,
                        "去 Alpha 目录执行 rm -rf ./dist_old 清一下",
                        page_context="bot",
                        cli_agent="antigravity",
                        inherit_project_exec=False,
                        remember_selection=False,
                        include_state=False,
                    )
        rm_card = rm_out["assistant_message"]["cards"][0]
        self.assertEqual(rm_card["kind"], "candidate")
        with self.store.read() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM tasks WHERE id=?", (rm_card["id"],)).fetchone())

        # 3) 2-turn attachment upload + project picker -> select_pending_choice binds Turn-1 upload in 1 call each & auto-starts
        with self.store.tx() as db:
            up_att = uploads.save_upload_bytes(db, self.store.root, "personal", tiny_png, "trace.png")

        picker_calls = {"n": 0}

        def fake_two_turn_picker(_prov, body, timeout=30):
            picker_calls["n"] += 1
            if picker_calls["n"] == 1:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "cp1",
                                        "type": "function",
                                        "function": {
                                            "name": "propose_task_draft",
                                            "arguments": json.dumps(
                                                {
                                                    "project": "",
                                                    "title": "分析日志报错",
                                                    "summary": "排查附件日志异常堆栈",
                                                    "flow": "fix",
                                                },
                                                ensure_ascii=False,
                                            ),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                }
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "cp2",
                                    "type": "function",
                                    "function": {
                                        "name": "select_pending_choice",
                                        "arguments": json.dumps({"project": "Alpha", "choice_index": 2}, ensure_ascii=False),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        # Note: in lines table ('personal', 'a'->Alpha, 'b'->Bravo), check exact index of Alpha on Turn-1 card!
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": ""}):
                with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                    with patch("workbench.providers.call_provider_chat", side_effect=fake_two_turn_picker):
                        t1_out = agent_core.chat_turn(
                            self.store,
                            bot_th,
                            "帮我分析一下这份日志报错",
                            attachment_ids=[up_att["id"]],
                            page_context="bot",
                            cli_agent="antigravity",
                            inherit_project_exec=False,
                            remember_selection=False,
                            include_state=False,
                        )
        self.assertEqual(picker_calls["n"], 1)
        offer_card = t1_out["assistant_message"]["cards"][0]
        self.assertEqual(offer_card["kind"], "draft_project")
        alpha_idx = next(i + 1 for i, c in enumerate(offer_card["choices"]) if c["id"] == "a")

        def fake_turn2_select(_prov, _body, timeout=30):
            picker_calls["n"] += 1
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "cp2",
                                    "type": "function",
                                    "function": {
                                        "name": "select_pending_choice",
                                        "arguments": json.dumps({"project": "Alpha", "choice_index": alpha_idx}, ensure_ascii=False),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_turn2_select):
                    with patch.object(agents, "wake_workers"):
                        t2_out = agent_core.chat_turn(
                            self.store,
                            bot_th,
                            "Alpha",
                            page_context="bot",
                            cli_agent="antigravity",
                            inherit_project_exec=False,
                            remember_selection=False,
                            include_state=False,
                        )
        self.assertEqual(picker_calls["n"], 2)  # 1 call on Turn 1 + 1 call on Turn 2!
        t2_card = t2_out["assistant_message"]["cards"][0]
        self.assertEqual(t2_card["kind"], "task")
        with self.store.read() as db:
            bound = uploads.attachments_map(db).get(t2_card["id"], [])
            self.assertEqual([b["filename"] for b in bound], ["trace.png"])

        # 4) Turn-1 high/external risk & out-of-choices guard across select_pending_choice
        rt_ext = secretary_tools.SecretarySessionRuntime(
            self.store,
            text="群发外呼邮件给客户",
            history=[],
            line="",
            executor="antigravity",
            projects=[{"id": "personal", "name": "个人工作"}, {"id": "a", "name": "Alpha"}],
            all_projects=[{"id": "personal", "name": "个人工作"}, {"id": "a", "name": "Alpha"}, {"id": "b", "name": "Bravo"}],
            focus=None,
            references=[],
            attachments=[],
            offer=None,
            inspection=None,
            audit={},
            ctx_obj={},
        )
        r_ext_offer = rt_ext.execute(
            "propose_task_draft",
            {"project": "", "title": "群发客户邮件", "summary": "批量发送营销邮件", "risk": "external"},
        )
        self.assertTrue(r_ext_offer["ok"])
        self.assertFalse(rt_ext.cards[0]["auto_start"])

        rt_ext_sel = secretary_tools.SecretarySessionRuntime(
            self.store,
            text="个人工作",
            history=[],
            line="",
            executor="antigravity",
            projects=[{"id": "personal", "name": "个人工作"}, {"id": "a", "name": "Alpha"}],
            all_projects=[{"id": "personal", "name": "个人工作"}, {"id": "a", "name": "Alpha"}, {"id": "b", "name": "Bravo"}],
            focus=None,
            references=[],
            attachments=[],
            offer=rt_ext.cards[0],
            inspection=None,
            audit={},
            ctx_obj={},
        )
        # Selecting Bravo (not in offer['choices']) is rejected
        r_oob = rt_ext_sel.execute("select_pending_choice", {"project": "Bravo"})
        self.assertFalse(r_oob["ok"])
        # Selecting 个人工作 preserves Turn-1 risk='external' -> auto_start_eligible is False!
        r_sel_ext = rt_ext_sel.execute("select_pending_choice", {"project": "个人工作"})
        self.assertTrue(r_sel_ext["ok"])
        self.assertFalse(rt_ext_sel.result_obj.auto_start_eligible)

        # 5) inspect_project select_pending_choice sets accepted=False so loop continues to Call 2;
        #    and [ask_user_clarification, record_turn_feedback] in same batch commits both in 1 call!
        insp_offer = {"kind": "inspect_project", "choices": [{"id": "a", "name": "Alpha"}, {"id": "b", "name": "Bravo"}]}
        insp_calls = {"n": 0}

        def fake_inspect_sel(_prov, _body, timeout=30):
            insp_calls["n"] += 1
            if insp_calls["n"] == 1:
                return {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "ci1",
                                        "type": "function",
                                        "function": {"name": "select_pending_choice", "arguments": '{"project":"Alpha"}'},
                                    }
                                ],
                            }
                        }
                    ]
                }
            return {"choices": [{"message": {"role": "assistant", "content": "Alpha 中 archived_at 定义在 schema.py。"}}]}

        aud_insp = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_inspect_sel):
                    res_insp = harness.turn(
                        self.store,
                        text="Alpha",
                        history=[{"id": "m_off", "role": "assistant", "content": "选哪个？", "cards": [insp_offer]}],
                        line="",
                        engine="model:gemini",
                        params={},
                        attachments=[],
                        executor="model:gemini",
                        audit=aud_insp,
                    )
        self.assertEqual(insp_calls["n"], 2)
        self.assertIn("schema.py", res_insp[0])

        # Same-batch [ask_user_clarification, record_turn_feedback] executes feedback despite terminal tool #1
        with self.store.tx() as db:
            db.execute("INSERT INTO agent_threads(id,title,line,created,updated) VALUES('th_fb2','FB','a',?,?)", (now(), now()))
            db.execute("INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES('qf1','th_fb2','user','u','','','[]','[]',?)", (now(),))
            db.execute("INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES('rf1','th_fb2','assistant','v','','','[]','[]',?)", (now(),))
            db.execute(
                "INSERT INTO secretary_turns(owner,question,reply,bot,line,binding,intent,result,calls,elapsed_ms,created) VALUES('master','qf1','rf1','master','a','','execute','ok',1,10,?)",
                (now(),),
            )
            les = secretary_store.record_habit_revision(
                db, habit_id="", target_kind="intent", bot_id="master", line="a",
                prevent_pattern="intent:fb2", lesson_text="hint",
            )
            intent_feedback.start(db, les["id"], "a", "other")
            db.execute("INSERT INTO secretary_applications(reply,lesson,revision,feedback,created) VALUES('rf1',?,1,'',?)", (les["id"], now()))

        fb_batch_calls = {"n": 0}

        def fake_fb_batch(_prov, _body, timeout=30):
            fb_batch_calls["n"] += 1
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "cf1",
                                    "type": "function",
                                    "function": {
                                        "name": "ask_user_clarification",
                                        "arguments": '{"question":"请告诉我你真正想查还是想改？"}',
                                    },
                                },
                                {
                                    "id": "cf2",
                                    "type": "function",
                                    "function": {
                                        "name": "record_turn_feedback",
                                        "arguments": '{"verdict":"rejected","reason":"理解偏了"}',
                                    },
                                },
                            ],
                        }
                    }
                ]
            }

        aud_fb2 = {}
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_fb_batch):
                    res_fb2 = harness.turn(
                        self.store,
                        text="你刚才理解偏了",
                        history=[{"id": "rf1", "role": "assistant", "content": "已起草"}],
                        line="a",
                        engine="model:gemini",
                        params={},
                        attachments=[],
                        executor="model:gemini",
                        audit=aud_fb2,
                    )
        self.assertEqual(fb_batch_calls["n"], 1)
        self.assertEqual(res_fb2[0], "请告诉我你真正想查还是想改？")
        self.assertEqual(aud_fb2.get("feedback_verdict"), "rejected")
        with self.store.read() as db:
            fb_row = db.execute("SELECT feedback FROM secretary_applications WHERE reply='rf1'").fetchone()
            self.assertEqual(fb_row["feedback"], "rejected")

        # 6) Round-2 P0-1, P1-1, P1-2 regressions:
        #    - P0-1: 2-turn cross-line reference (Bravo @task -> picker -> Alpha) vetoes auto-start
        #    - P1-2: Same-line global reference (Alpha @task -> Alpha) binds referenced_task_ids & auto-starts in 1 call (no wasted Guardian call)
        #    - P1-1: 5-project workspace ranks competing non-personal projects ahead of '个人工作' in _ask_draft & ordinal 1/2
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('c','Charlie')")
            db.execute("INSERT INTO lines(id,name) VALUES('d','Delta')")
            project_awareness.save_brief(db, "c", "PDF 导出与报表分页渲染", "")
            project_awareness.save_brief(db, "d", "PDF 模板与报表页脚渲染", "")
            db.execute(
                "INSERT INTO candidates(id,line,title,body,source,flow,status,created) VALUES('ref_b','b','Bravo 进度条','impl','手动','build','confirmed',?)",
                (now(),),
            )
            db.execute("INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('ref_b','b','done',?,?,0)", (now(), now()))
            db.execute(
                "INSERT INTO candidates(id,line,title,body,source,flow,status,created) VALUES('ref_a','a','Alpha 导出表头','impl','手动','build','confirmed',?)",
                (now(),),
            )
            db.execute("INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('ref_a','a','done',?,?,0)", (now(), now()))

        # P1-1: 5-project ambiguous PDF bug fix surfaces Charlie & Delta (not 个人工作) in _ask_draft & choices[0..1]
        with self.store.read() as db:
            five_projs = [dict(r) for r in db.execute("SELECT id, name FROM lines").fetchall()]
        rt_5p = secretary_tools.SecretarySessionRuntime(
            self.store,
            text="帮我修一下导出 PDF 报表分页多出一页空白的 bug",
            history=[],
            line="",
            executor="antigravity",
            projects=five_projs,
            all_projects=five_projs,
            focus=None,
            references=[],
            attachments=[],
            offer=None,
            inspection=None,
            audit={},
            ctx_obj={},
        )
        r_5p = rt_5p.execute(
            "propose_task_draft",
            {"project": "", "title": "修复导出 PDF 空白页", "summary": "检查分页逻辑", "flow": "fix"},
        )
        self.assertTrue(r_5p["ok"])
        self.assertIn("Charlie", r_5p["reply"])
        self.assertIn("Delta", r_5p["reply"])
        self.assertNotIn("个人工作", r_5p["reply"])
        self.assertEqual([c["id"] for c in rt_5p.cards[0]["choices"][:2]], ["c", "d"])

        # P0-1: Turn 1 references Bravo task ('ref_b') -> picker -> Turn 2 picks Alpha -> MUST hold as candidate (cross-line!)
        xline_calls = {"n": 0}

        def fake_xline_t1(_prov, _body, timeout=30):
            xline_calls["n"] += 1
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "cx1",
                                    "type": "function",
                                    "function": {
                                        "name": "propose_task_draft",
                                        "arguments": json.dumps(
                                            {
                                                "project": "",
                                                "candidate_projects": ["Alpha", "Bravo"],
                                                "title": "参考进度条实现导出进度",
                                                "summary": "复用进度条交互",
                                                "flow": "build",
                                            },
                                            ensure_ascii=False,
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        def fake_xline_t2(_prov, _body, timeout=30):
            xline_calls["n"] += 1
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "cx2",
                                    "type": "function",
                                    "function": {
                                        "name": "select_pending_choice",
                                        "arguments": '{"project":"Alpha","choice_index":1}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_xline_t1):
                    xt1 = agent_core.chat_turn(
                        self.store,
                        bot_th,
                        "参考这个进度条实现导出进度",
                        referenced_task_ids=["ref_b"],
                        page_context="bot",
                        cli_agent="antigravity",
                        inherit_project_exec=False,
                        remember_selection=False,
                        include_state=False,
                    )
                with patch("workbench.providers.call_provider_chat", side_effect=fake_xline_t2):
                    xt2 = agent_core.chat_turn(
                        self.store,
                        bot_th,
                        "1",
                        page_context="bot",
                        cli_agent="antigravity",
                        inherit_project_exec=False,
                        remember_selection=False,
                        include_state=False,
                    )
        self.assertEqual(xline_calls["n"], 2)
        xt2_card = xt2["assistant_message"]["cards"][0]
        self.assertEqual(xt2_card["kind"], "candidate")
        with self.store.read() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM tasks WHERE id=?", (xt2_card["id"],)).fetchone())
            bound_refs_x = collab.load_stored_task_references(db, xt2_card["id"])
            self.assertEqual([r["id"] for r in bound_refs_x], ["ref_b"])

        # P1-2: Same-line global reference ('ref_a' on Alpha -> target Alpha) binds referenced_task_ids & auto-starts in 1 call!
        sameline_calls = {"n": 0}

        def fake_sameline_ref(_prov, _body, timeout=30):
            sameline_calls["n"] += 1
            return {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "cs1",
                                    "type": "function",
                                    "function": {
                                        "name": "propose_task_draft",
                                        "arguments": json.dumps(
                                            {
                                                "project": "Alpha",
                                                "title": "扩展 Alpha 导出表头支持冻结首行",
                                                "summary": "基于已有导出表头增加首行冻结",
                                                "flow": "build",
                                            },
                                            ensure_ascii=False,
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}):
            with patch("workbench.brain_harness.resolve_tool_provider", return_value=fake_prov_hi):
                with patch("workbench.providers.call_provider_chat", side_effect=fake_sameline_ref):
                    with patch.object(agents, "wake_workers"):
                        sl_out = agent_core.chat_turn(
                            self.store,
                            bot_th,
                            "给 Alpha 的导出表头加上冻结首行",
                            referenced_task_ids=["ref_a"],
                            page_context="bot",
                            cli_agent="antigravity",
                            inherit_project_exec=False,
                            remember_selection=False,
                            include_state=False,
                        )
        self.assertEqual(sameline_calls["n"], 1)
        sl_card = sl_out["assistant_message"]["cards"][0]
        self.assertEqual(sl_card["kind"], "task")
        with self.store.read() as db:
            bound_refs_sl = collab.load_stored_task_references(db, sl_card["id"])
            self.assertEqual([r["id"] for r in bound_refs_sl], ["ref_a"])


if __name__ == "__main__":
    unittest.main()
