"""Unit tests for Veeco v0.7.0 subagent inspector, tool humanization, checklist sync, and Pilot engine selection/failover."""
from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import a2ui, agent_quota, agents, providers, remote_screen, subagent_inspector, task_todolist
from workbench.store import Store


class TestV070SubagentsAndPilot(unittest.TestCase):
    def test_a2ui_humanizes_run_prefixed_orchestration_tools(self) -> None:
        self.assertEqual(a2ui.humanize_tool_item({"name": "Run send_message"})["target"], "子 Agent 协作消息")
        self.assertEqual(a2ui.humanize_tool_item({"name": "Run invoke_subagent", "subagent_role": "小林"})["target"], "子 Agent · 小林")
        self.assertEqual(a2ui.humanize_tool_item({"name": "Run update_steps"})["target"], "执行清单")
        self.assertEqual(a2ui.humanize_tool_item({"name": "Run define_subagent"})["verb"], "定义")
        self.assertEqual(a2ui.humanize_tool_item({"name": "Run manage_subagents"})["verb"], "核对")
        self.assertNotIn("Run ", a2ui.summarize_tool_group([{"name": "Run send_message", "status": "ok"}])["summary"])

    def test_subagent_inspector_unwraps_double_json_dedupes_and_redacts(self) -> None:
        parent_id = "11111111-1111-4111-8111-111111111111"
        child_id = "22222222-2222-4222-8222-222222222222"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p_log = root / parent_id / ".system_generated" / "logs" / "transcript.jsonl"
            c_log = root / child_id / ".system_generated" / "logs" / "transcript.jsonl"
            p_log.parent.mkdir(parents=True, exist_ok=True)
            c_log.parent.mkdir(parents=True, exist_ok=True)

            parent_rows = [
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-20T02:19:29Z",
                    "tool_calls": [
                        {
                            "name": "define_subagent",
                            "args": {
                                "Name": json.dumps("friend-partner"),
                                "Description": json.dumps("扮演好友模拟对话"),
                            },
                        }
                    ],
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-20T02:19:41Z",
                    "tool_calls": [
                        {
                            "name": "invoke_subagent",
                            "args": {
                                "TypeName": json.dumps("friend-partner"),
                                "Role": json.dumps("Friend Dialogue Partner"),
                                "Prompt": json.dumps("开场：下班吃火锅吗？"),
                            },
                        }
                    ],
                },
                {
                    "type": "GENERIC",
                    "content": f'Created the following subagent:\n{{"conversationId": "{child_id}"}}',
                },
                {
                    "type": "SYSTEM_MESSAGE",
                    "created_at": "2026-12-20T02:19:54Z",
                    "content": f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-20T02:19:53Z sender={child_id} priority=HIGH content=走啊，老地方见！\n</SYSTEM_MESSAGE>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-20T02:19:55Z",
                    "tool_calls": [
                        {
                            "name": "send_message",
                            "args": {
                                "Recipient": json.dumps(child_id),
                                "Message": json.dumps("行，我先去拿号！"),
                            },
                        }
                    ],
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-20T02:20:05Z",
                    "tool_calls": [
                        {
                            "name": "manage_subagents",
                            "args": {"Action": json.dumps("kill")},
                        }
                    ],
                },
            ]
            child_rows = [
                {
                    "type": "SYSTEM_MESSAGE",
                    "created_at": "2026-12-20T02:19:48Z",
                    "content": f"<SYSTEM_MESSAGE>\n[Message] sender={parent_id} content=开场：下班吃火锅吗？\n</SYSTEM_MESSAGE>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "model": "gemini-4-neon-high",
                    "created_at": "2026-12-20T02:19:49Z",
                    "thinking": "Checked /Users/alice/secret/file.txt and replying casually.",
                    "tool_calls": [
                        {
                            "name": "send_message",
                            "args": {
                                "Recipient": json.dumps(parent_id),
                                "Message": json.dumps("走啊，老地方见！"),
                            },
                        }
                    ],
                },
                {"type": "GENERIC", "content": f'Message sent to "{parent_id}".'},
                {"type": "PLANNER_RESPONSE", "content": "已回复。"},
                {
                    "type": "SYSTEM_MESSAGE",
                    "created_at": "2026-12-20T02:19:56Z",
                    "content": f"<SYSTEM_MESSAGE>\n[Message] sender={parent_id} content=行，我先去拿号！\n</SYSTEM_MESSAGE>",
                },
            ]
            p_log.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in parent_rows), "utf-8")
            c_log.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in child_rows), "utf-8")

            res = subagent_inspector.inspect_task_subagents(
                "task-test-1",
                task_status="done",
                session_meta={"lanes": {"exec": {"session_id": parent_id}}},
                detail_sub_id=child_id,
                brain_roots=[root],
            )
            self.assertTrue(res["has_subagents"])
            self.assertEqual(res["total"], 1)
            item = res["items"][0]
            self.assertEqual(item["id"], child_id)
            self.assertEqual(item["role"], "Friend Dialogue Partner")
            self.assertEqual(item["type_name"], "friend-partner")
            self.assertEqual(item["model"], "gemini-4-neon-high")
            self.assertEqual(item["turn_count"], 2)
            self.assertEqual(item["status"], "done")
            tl_texts = [x["text"] for x in item["timeline"]]
            # Double JSON quotes unwrapped, trivial "已回复。" ack deduplicated, /Users/alice/ redacted
            self.assertTrue(any("走啊，老地方见！" in t and '"' not in t for t in tl_texts))
            self.assertFalse(any(t.strip() == "已回复。" for t in tl_texts))
            self.assertFalse(any("/Users/alice/" in t for t in tl_texts))
            self.assertTrue(any("~/secret/file.txt" in t for t in tl_texts))

        # Block fallback for Claude Code / Codex
        fb = subagent_inspector.inspect_task_subagents(
            "task-claude-fb",
            task_status="running",
            blocks=[
                {
                    "type": "tool_group",
                    "tools": [
                        {
                            "name": "Agent",
                            "call_id": "tu_1",
                            "subagent_role": "Code Auditor",
                            "subagent_type": "research",
                            "label": "启动子 Agent · Code Auditor",
                            "status": "ok",
                            "output": "审计通过，无 P0 问题",
                        }
                    ],
                }
            ],
        )
        self.assertTrue(fb["has_subagents"])
        self.assertEqual(fb["items"][0]["role"], "Code Auditor")
        self.assertEqual(fb["items"][0]["reply_count"], 1)

    def test_todolist_agent_source_sync_and_overwrite_protection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            with st.tx() as db:
                db.execute(
                    "INSERT INTO candidates(id, line, title, body, criteria, flow, agent, reviewer, status, created) "
                    "VALUES('t1', 'personal', '测试', '正文', '', 'brief', 'antigravity', 'antigravity', 'confirmed', 1)"
                )
                db.execute(
                    "INSERT INTO tasks(id, line, status, revision, stage, priority, wake, reason, lease, expires, tries, created, updated) "
                    "VALUES('t1', 'personal', 'running', 1, 0, 1, 0, '', '', 0, 0, 1, 1)"
                )
                task_todolist.save_todolist(
                    db,
                    "t1",
                    {
                        "mode": "shadow",
                        "source": "heuristic",
                        "brain_label": "旁路追踪",
                        "items": [{"id": "h1", "title": "旧占位", "status": "in_progress", "stage": 0}],
                    },
                )
                saved = task_todolist.sync_from_stream_signals(
                    db,
                    "t1",
                    stage=0,
                    runner="antigravity",
                    snap={
                        "todo_steps": [
                            {"title": "排查子 Agent 日志格式", "status": "done"},
                            {"title": "接入 UI 折叠卡片", "status": "in_progress"},
                        ],
                        "tools": [],
                        "text": "",
                    },
                )
                self.assertIsNotNone(saved)
                assert saved is not None
                self.assertEqual(saved["source"], "agent")
                self.assertEqual(saved["brain_label"], "执行清单")
                self.assertEqual(len(saved["items"]), 2)
                self.assertEqual(saved["items"][1]["title"], "接入 UI 折叠卡片")

                # Heuristic stream signal update must NOT overwrite agent-authored checklist
                after = task_todolist.sync_from_stream_signals(
                    db,
                    "t1",
                    stage=0,
                    runner="antigravity",
                    snap={"tools": [{"name": "edit_file", "label": "修改 foo.py"}], "text": "x" * 300},
                )
                assert after is not None
                self.assertEqual(after["source"], "agent")
                self.assertEqual(after["items"][0]["title"], "排查子 Agent 日志格式")

            task_todolist._apply_note_fallback(st, "t1", stage=0, latest_line="不应该覆盖的备注", round_no=1)
            with st.read() as db:
                final_todo = task_todolist.get_todolist(db, "t1")
                assert final_todo is not None
                self.assertEqual(final_todo["items"][1]["note"], "")

    def test_pilot_engine_prefers_bot_composer_skips_exhausted_and_failovers(self) -> None:
        fake_caps = {"supported": ["antigravity", "codex", "claude"], "driver": {"available": True}}
        fake_prov = {
            "enabled_cli_agents": ["codex", "antigravity", "claude"],
            "default_engine": {"agent": "codex"},
            "items": [],
        }
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            st = Store(root)
            with st.tx() as db:
                db.execute(
                    "INSERT OR IGNORE INTO bot_group_members(id, name, role, shape, color, line, ctx_mode, focus_title, private_context_json, thread_id, status, status_label, is_master, archived, sort_order, created_at, updated_at) "
                    "VALUES('master', 'Vixi', '主控', 'fox', '#000000', '', 'all', '', '{}', '', 'idle', '', 1, 0, 0, 1, 1)"
                )
                db.execute(
                    "INSERT INTO composer_bot_models(member, config) VALUES('master', ?)",
                    (json.dumps({"agent": "antigravity", "params": {"model": "gemini-4-neon-high"}}),),
                )
                # Mark codex exhausted in cached quota snapshot
                db.execute(
                    "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (
                        agent_quota.QUOTA_CACHE_META_KEY,
                        json.dumps({"items": [{"agent_id": "codex", "status": "exhausted", "min_remaining_pct": 0}]}),
                    ),
                )

            with mock.patch.object(agents, "computer_use_capabilities", return_value=fake_caps), \
                 mock.patch.object(providers, "list_providers", return_value=fake_prov):
                eng = remote_screen.resolve_pilot_engine(root)
                self.assertTrue(eng["ready"])
                self.assertEqual(eng["id"], "antigravity")

                # Explicit pin respects user choice even when restricted
                pinned = remote_screen.resolve_pilot_engine(root, preferred_engine="codex")
                self.assertEqual(pinned["id"], "codex")
                self.assertTrue(pinned["pinned"])
                self.assertTrue(pinned["restricted"])

                # Pure-text model in Bot composer is skipped for computer-use Pilot
                with st.tx() as db:
                    db.execute(
                        "UPDATE composer_bot_models SET config=? WHERE member='master'",
                        (json.dumps({"agent": "model:deepseek"}),),
                    )
                eng_skip = remote_screen.resolve_pilot_engine(root)
                # codex is exhausted, so antigravity wins (not model:deepseek and not codex)
                self.assertEqual(eng_skip["id"], "antigravity")

                # Worker failover test: codex exec returns billing error -> auto-failover to antigravity
                with st.tx() as db:
                    db.execute(
                        "DELETE FROM meta WHERE key=?",
                        (agent_quota.QUOTA_CACHE_META_KEY,),
                    )
                    db.execute(
                        "UPDATE composer_bot_models SET config=? WHERE member='master'",
                        (json.dumps({"agent": "codex"}),),
                    )
                mgr = remote_screen.RemoteScreenManager()
                sess = mgr.start_session(mode="desktop", data_root=root, auto_stream=False)
                sid = sess["session_id"]
                mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "run_token": 1001}
                with mock.patch("workbench.codex_client.is_enabled", return_value=False), \
                     mock.patch("workbench.codex_client.prepare_persistent_codex_home", return_value=str(root)), \
                     mock.patch("workbench.remote_screen.subprocess.run", return_value=subprocess.CompletedProcess(["codex"], 1, stdout="", stderr="Error: insufficient_quota billing arrears")), \
                     mock.patch.object(remote_screen, "_run_pilot_fast_router", return_value=None), \
                     mock.patch.object(agents, "run_agent", return_value={"output": "已打开飞书"}) as m_agy:
                    mgr._run_pilot_worker(sid, "打开飞书", 1001, str(root), confirmed=False, preferred_engine="", line_id="personal")
                    m_agy.assert_called_once()
                    st_after = mgr.get_pilot_status(sid)["pilot"]
                    self.assertEqual(st_after["status"], "done")
                    self.assertIn("已切 Antigravity", st_after["summary"])
                    self.assertEqual(st_after["engine_id"], "antigravity")
                mgr.stop_session(sid)

    def test_pilot_cli_job_builds_prompt_without_criteria_keyerror(self) -> None:
        minimal_job = {
            "id": "pilot-test-1",
            "line": "personal",
            "runner": "antigravity",
            "title": "Pilot：打开微信",
            "body": "打开微信",
            "exec_mode": "computer_use",
            "flow": "quick",
        }
        prompt_min = agents._build_prompt(minimal_job, True, False, [], computer_use=True)
        self.assertIn("打开微信", prompt_min)

        captured_jobs: list[dict] = []
        mgr = remote_screen.RemoteScreenManager()
        sess = mgr.start_session(mode="desktop", auto_stream=False)
        sid = sess["session_id"]
        mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "run_token": 2002}

        def fake_run_agent(job, still_owned, on_live_lines=None):
            captured_jobs.append(job)
            # Invoke real _build_prompt to prove zero KeyError on Pilot job dict
            p = agents._build_prompt(job, True, False, [], computer_use=True)
            self.assertIn("打开微信", p)
            return {"output": "已打开微信"}

        with mock.patch.object(remote_screen, "resolve_pilot_engine", return_value={"ready": True, "kind": "cli", "id": "antigravity", "label": "Antigravity", "pinned": False}), \
             mock.patch.object(remote_screen, "_run_pilot_fast_router", return_value=None), \
             mock.patch.object(agents, "run_agent", side_effect=fake_run_agent):
            mgr._run_pilot_worker(sid, "打开微信", 2002, "", confirmed=False, preferred_engine="", line_id="personal")
        self.assertEqual(len(captured_jobs), 1)
        for req_k in ("criteria", "phase", "previous", "materials", "notes", "shared"):
            self.assertIn(req_k, captured_jobs[0])
        self.assertEqual(mgr.get_pilot_status(sid)["pilot"]["status"], "done")
        mgr.stop_session(sid)

    def test_voice_native_semantic_confirmation_approve_and_cancel(self) -> None:
        mgr = remote_screen.RemoteScreenManager()
        sess = mgr.start_session(mode="desktop", auto_stream=False)
        sid = sess["session_id"]

        # 1) High-risk instruction triggers synchronous confirm_required and persists pending state
        r1 = mgr.run_pilot_command(sid, "执行 rm -rf ~/tmp/old", secure_input=False, hid_idle_ms=5000, async_execute=False)
        self.assertFalse(r1["ok"])
        self.assertEqual(r1["status"], "confirm_required")
        self.assertEqual(mgr.get_pilot_status(sid)["pilot"]["status"], "confirm_required")
        self.assertEqual(mgr.get_pilot_status(sid)["pilot"]["instruction"], "执行 rm -rf ~/tmp/old")

        # 2) Semantic cancel clears pending confirmation cleanly
        tok_cancel = 5001
        mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "instruction": "算了", "run_token": tok_cancel}
        with mock.patch.object(remote_screen, "resolve_pilot_engine", return_value={"ready": True, "kind": "cli", "id": "antigravity", "label": "Antigravity", "pinned": False}), \
             mock.patch.object(remote_screen, "_run_pilot_fast_router", return_value={"route": "confirm_cancel", "summary": "已取消", "confirm_reason": "", "actions": []}):
            mgr._run_pilot_worker(sid, "算了", tok_cancel, "", confirmed=False, pending_confirm="执行 rm -rf ~/tmp/old", line_id="personal")
        st_cancel = mgr.get_pilot_status(sid)["pilot"]
        self.assertEqual(st_cancel["status"], "cancelled")
        self.assertEqual(st_cancel["instruction"], "")
        self.assertEqual(st_cancel["confirm_id"], "")

        # 3) Semantic approve promotes pending_confirm with confirmed=True and runs agent
        seen_prompts: list[str] = []
        tok_ok = 5002
        mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "instruction": "确定", "run_token": tok_ok}

        def fake_router(cmd, **kwargs):
            if kwargs.get("pending_confirm"):
                return {"route": "confirm_approve", "summary": "已确认", "confirm_reason": "", "actions": []}
            return {"route": "full_agent", "summary": "", "confirm_reason": "", "actions": []}

        def fake_run_agent(job, still_owned, on_live_lines=None):
            seen_prompts.append(job["body"])
            return {"output": "已清理完成"}

        with mock.patch.object(remote_screen, "resolve_pilot_engine", return_value={"ready": True, "kind": "cli", "id": "antigravity", "label": "Antigravity", "pinned": False}), \
             mock.patch.object(remote_screen, "_run_pilot_fast_router", side_effect=fake_router), \
             mock.patch.object(agents, "run_agent", side_effect=fake_run_agent):
            mgr._run_pilot_worker(sid, "确定", tok_ok, "", confirmed=False, pending_confirm="执行 rm -rf ~/tmp/old", line_id="personal")
        self.assertEqual(len(seen_prompts), 1)
        self.assertIn("执行 rm -rf ~/tmp/old", seen_prompts[0])
        self.assertIn("明确二次确认", seen_prompts[0])
        self.assertEqual(mgr.get_pilot_status(sid)["pilot"]["status"], "done")
        mgr.stop_session(sid)


if __name__ == "__main__":
    unittest.main()
