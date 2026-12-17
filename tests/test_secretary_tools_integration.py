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
        self.assertFalse(rt.result_obj.auto_start_eligible)
        self.assertEqual(rt.result_obj.data["flow"], "build")
        with self.store.tx() as db:
            txt, cards = rt.result_obj.persist(db, "th_d", "msg_d", auto_start=False)
            self.assertTrue(cards)
            self.assertEqual(cards[0]["kind"], "candidate")
            cand = db.execute("SELECT flow, status, title FROM candidates WHERE id=?", (cards[0]["id"],)).fetchone()
            self.assertEqual((cand["flow"], cand["status"], cand["title"]), ("build", "pending", "修复导出空白页"))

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


if __name__ == "__main__":
    unittest.main()
