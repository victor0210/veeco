"""Unit & integration tests for @-referenced task tags (#task1) and context-continuation injection."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from workbench import agent_core, collab, native_agent, providers
from workbench.agents import _build_continuation_prompt, _build_prompt
from workbench.store import (
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    delete_item,
    derive_task_title,
    finish,
    now,
    task_action,
    task_turns,
)


def _complete_round(db, agent="codex", output="round delivery output"):
    j0 = claim(db, {agent})
    assert j0 is not None
    finish(db, j0, {"output": output})
    j1 = claim(db, {agent})
    if j1:
        finish(db, j1, {"pass": True, "output": "ok"})
    return j0


class TaskRefMentionTests(unittest.TestCase):
    def test_extract_task_ref_items_parses_markers_and_dedups(self):
        text = (
            "基于之前讨论继续落地渠道配置\n\n"
            "[附带上下文]\n"
            "- 引用任务 #task1：关于veeco 0.3.0版本（含团队流程） (task:abc12345)\n"
            "- 引用任务 #task2：统一 loading 状态 (task:def67890)\n"
        )
        items = collab.extract_task_ref_items(
            text,
            explicit_ids=["abc12345", "ghi11223", "self9999"],
            exclude_task_id="self9999",
        )
        self.assertEqual([i["id"] for i in items], ["abc12345", "ghi11223", "def67890"])
        self.assertEqual([i["tag"] for i in items], ["#task1", "#task2", "#task3"])
        self.assertEqual(derive_task_title(text), "基于之前讨论继续落地渠道配置")

        only_ref_text = (
            "[附带上下文]\n"
            "- 引用任务 #task1：打通团队流程和消息渠道配置 (task:abc12345)"
        )
        self.assertEqual(derive_task_title(only_ref_text), "结合「打通团队流程和消息渠道配置」继续推进")

    def test_new_task_with_referenced_task_injects_rich_context_and_creates_same_line_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            with st.tx() as db:
                ref_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "关于veeco 0.3.0版本打通团队流程和消息渠道配置",
                    "body": "探讨 0.3.0 的团队流程和飞书/渠道消息配置架构。",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": ref_tid, "version": 1}])
                _complete_round(
                    db,
                    output="核心方案：采用统一 channel_registry 管理飞书/企微回调，保留个人工作台默认隔离。",
                )
                db.execute(
                    "INSERT INTO task_artifacts(id,task,line,name,rel_path,mime,size,kind,sha256,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ("art_1", ref_tid, "personal", "channel-spec.md", "docs/channel-spec.md", "text/markdown", 128, "file", "00", now(), now()),
                )

                new_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "落地消息渠道配置模块",
                    "body": (
                        "结合 #task1 的方案把配置页先做出来\n\n"
                        "[附带上下文]\n"
                        f"- 引用任务 #task1：关于veeco 0.3.0版本打通团队流程和消息渠道配置 (task:{ref_tid})"
                    ),
                    "referenced_task_ids": [ref_tid],
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": new_tid, "version": 1}])

                link = db.execute(
                    "SELECT kind, reason FROM task_links WHERE src_task=? AND dst_task=?",
                    (new_tid, ref_tid),
                ).fetchone()
                self.assertIsNotNone(link)
                self.assertEqual(link["kind"], "context_ref")

                job = claim(db, {"codex"})
                self.assertIsNotNone(job)
                self.assertEqual(job["id"], new_tid)
                refs = job.get("referenced_tasks") or []
                self.assertEqual(len(refs), 1)
                self.assertEqual(refs[0]["task_id"], ref_tid)
                self.assertEqual(refs[0]["ref_tag"], "#task1")
                self.assertFalse(refs[0]["cross_line"])
                self.assertIn("channel_registry", refs[0]["latest_delivery"])
                self.assertEqual(refs[0]["artifacts"][0]["rel_path"], "docs/channel-spec.md")

                prompt_txt = _build_prompt(job, False, False, [])
                self.assertIn("referenced_tasks", prompt_txt)
                self.assertIn("channel_registry", prompt_txt)
                self.assertIn("结合这些任务的既有上下文", prompt_txt)

                direct_msgs = native_agent._build_direct_messages(job)
                joined = "\n".join(str(m.get("content") or "") for m in direct_msgs)
                self.assertIn("#task1", joined)
                self.assertIn("channel_registry", joined)

    def test_cross_line_explicit_ref_marks_readonly_and_respects_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            with st.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('work', '研发项目')")
                ref_tid = create_candidate(db, {
                    "line": "work",
                    "title": "研发线架构评审结论",
                    "body": "评估多端协议兼容性",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": ref_tid, "version": 1}])
                _complete_round(db, output="架构结论：所有 API 仅做向后兼容增量字段。")

                cur_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "写一份给团队的同步说明",
                    "body": f"参考 #task1 整理对内宣讲提纲\n\n[附带上下文]\n- 引用任务 #task1：研发线架构评审结论 (task:{ref_tid})",
                    "referenced_task_ids": [ref_tid],
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": cur_tid, "version": 1}])

                # Cross-line task_links must NOT be created
                link = db.execute(
                    "SELECT 1 FROM task_links WHERE src_task=? AND dst_task=?",
                    (cur_tid, ref_tid),
                ).fetchone()
                self.assertIsNone(link)

                job = claim(db, {"codex"})
                self.assertIsNotNone(job)
                refs = job.get("referenced_tasks") or []
                self.assertEqual(len(refs), 1)
                self.assertTrue(refs[0]["cross_line"])
                self.assertIn("向后兼容增量字段", refs[0]["latest_delivery"])

    def test_followup_and_chat_turn_inject_referenced_task_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            with st.tx() as db:
                ref_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "前置调研：消息推送延迟",
                    "body": "定位飞书推送延迟原因",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": ref_tid, "version": 1}])
                _complete_round(db, output="根因定位：重试队列退避上限过大导致 90 秒延迟。")

                main_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "主任务：优化推送稳定性",
                    "body": "先梳理当前推送链路",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": main_tid, "version": 1}])
                _complete_round(db, output="已完成推送链路梳理。")

                continue_task(db, main_tid, {
                    "prompt": f"把 #task1 定位的延迟根因一起修掉\n\n[附带上下文]\n- 引用任务 #task1：前置调研：消息推送延迟 (task:{ref_tid})",
                    "referenced_task_ids": [ref_tid],
                    "agent": "codex",
                })
                turns = task_turns(db, main_tid)
                r2_user = [tr for tr in turns if tr["round"] == 2 and tr["role"] == "user"][0]
                self.assertEqual(r2_user["referenced_task_ids"], [ref_tid])

                job = claim(db, {"codex"})
                self.assertIsNotNone(job)
                self.assertEqual(job["referenced_tasks"][0]["task_id"], ref_tid)
                self.assertIn("90 秒延迟", job["referenced_tasks"][0]["latest_delivery"])

                # Direct chat provider prompt injection
                prov_cfg = {
                    "id": "mock_prov",
                    "label": "Mock Model",
                    "kind": "openai",
                    "base_url": "http://127.0.0.1:1/v1",
                    "api_key": "test-key",
                    "model": "mock-1",
                }
                ref_ctx = collab.build_referenced_task_contexts(db, [{"id": ref_tid, "tag": "#task1"}], current_line="personal")

            captured_payloads = []

            def fake_chat(payload):
                captured_payloads.append(payload)
                return {"choices": [{"message": {"content": "已结合 #task1 的 90 秒退避根因继续推进。"}}]}

            reply, _, _ = agent_core.run_provider_direct_turn(
                st,
                "personal",
                "基于 #task1 给我修复建议",
                [],
                "mock-1",
                prov_cfg,
                chat_fn=fake_chat,
                use_agent_core=False,
                referenced_tasks=ref_ctx,
            )
            self.assertIn("#task1", reply)
            self.assertEqual(len(captured_payloads), 1)
            sys_msg = captured_payloads[0]["messages"][0]["content"]
            self.assertIn("90 秒延迟", sys_msg)
            self.assertIn("#task1", sys_msg)

    def test_material_supplement_and_delta_prompt_carry_referenced_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            with st.tx() as db:
                ref_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "设计规范：统一消息标签样式",
                    "body": "梳理标签圆角与悬浮卡片规范",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": ref_tid, "version": 1}])
                _complete_round(db, output="结论：标签采用紧凑 #task1 样式，悬浮展示基础信息与查看原任务入口。")

                cur_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "实现工作台 @ 引用",
                    "body": "先检查现有 @ 菜单代码",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": cur_tid, "version": 1}])
                j_init = claim(db, {"codex"})
                self.assertIsNotNone(j_init)

                cur_rev = db.execute("SELECT revision FROM tasks WHERE id=?", (cur_tid,)).fetchone()["revision"]
                task_action(db, cur_tid, "material", {
                    "revision": cur_rev,
                    "body": f"结合 #task1 的样式规范一起改\n\n[附带上下文]\n- 引用任务 #task1：设计规范：统一消息标签样式 (task:{ref_tid})",
                    "referenced_task_ids": [ref_tid],
                })

                link = db.execute(
                    "SELECT kind FROM task_links WHERE src_task=? AND dst_task=?",
                    (cur_tid, ref_tid),
                ).fetchone()
                self.assertIsNotNone(link)
                self.assertEqual(link["kind"], "context_ref")

                j_next = claim(db, {"codex"})
                self.assertIsNotNone(j_next)
                refs = j_next.get("referenced_tasks") or []
                self.assertEqual(len(refs), 1)
                self.assertEqual(refs[0]["task_id"], ref_tid)

                delta_txt = _build_continuation_prompt(
                    j_next,
                    False,
                    False,
                    [],
                    session_plan={
                        "resume_reason": "mid_exec",
                        "last_phase": "执行",
                        "delta_materials": [{"body": "结合 #task1 的样式规范一起改"}],
                    },
                )
                self.assertIn("referenced_tasks", delta_txt)
                self.assertIn("紧凑 #task1 样式", delta_txt)
                self.assertIn("结合这些任务的既有背景、结论与产物一起往后推进", delta_txt)

    def test_bot_node_interject_binds_referenced_task_and_delete_cleans_meta(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            with st.tx() as db:
                ref_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "渠道配置前置方案",
                    "body": "梳理飞书和企微渠道架构",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": ref_tid, "version": 1}])
                _complete_round(db, output="架构结论：复用统一 channel_registry 并保持单线隔离。")

                node_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "执行节点任务",
                    "body": "搭建基础框架",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": node_tid, "version": 1}])
                _complete_round(db, output="初版框架已完成。")
                thread = agent_core.ensure_thread(db, line="personal", store_root=st.root)

            message = f"结合 #task1 的结论继续补齐回调\n\n[附带上下文]\n- 引用任务 #task1：渠道配置前置方案 (task:{ref_tid})"
            authored = "结合 #task1 的结论继续补齐回调"
            runner = Mock(return_value=json.dumps({"intent": "node_interject", "request": authored}))
            agent_core.chat_turn(
                st, thread["id"], message, line_override="personal", page_context="bot",
                cli_agent="codex", cli_qa_runner_fn=runner, include_state=False,
                focused_context={
                    "focus_kind": "node",
                    "node_slug": "执行节点",
                    "linked_task_id": node_tid,
                },
                referenced_task_ids=[ref_tid],
            )

            self.assertEqual(runner.call_count, 2)
            self.assertIn("渠道配置前置方案", runner.call_args_list[0].kwargs["user_text"])
            review = json.loads(runner.call_args.kwargs["user_text"])
            self.assertEqual(review["当前消息"], authored)
            self.assertNotIn("渠道配置前置方案", runner.call_args.kwargs["user_text"])
            self.assertNotIn("引用", review)
            self.assertNotIn("channel_registry", runner.call_args.kwargs["user_text"])
            with st.tx() as db:
                stored = collab.load_stored_task_references(db, node_tid)
                self.assertEqual([r["id"] for r in stored], [ref_tid])
                job = claim(db, {"codex"})
                self.assertIsNotNone(job)
                self.assertEqual(job["referenced_tasks"][0]["task_id"], ref_tid)
                self.assertIn("channel_registry", job["referenced_tasks"][0]["latest_delivery"])

                delete_item(db, "task", node_tid)
                leftover = db.execute("SELECT 1 FROM meta WHERE key=?", (f"task_refs:{node_tid}",)).fetchone()
                self.assertIsNone(leftover)


if __name__ == "__main__":
    unittest.main()
