"""Unit tests for dynamic follow-up prompt placeholder generation and caching."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from workbench import followup_hints
from workbench.store import (
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    delete_item,
    finish,
)


class FollowupHintsTests(unittest.TestCase):
    def setUp(self) -> None:
        followup_hints.reset_runtime_state()

    def tearDown(self) -> None:
        followup_hints.reset_runtime_state()

    def test_sanitize_hint_text_cleans_noise(self) -> None:
        self.assertEqual(
            followup_hints.sanitize_hint_text('  "建议追问：帮我把测试补齐并运行回归"  '),
            "帮我把测试补齐并运行回归",
        )
        self.assertEqual(
            followup_hints.sanitize_hint_text("- **修复上述报错**（Tab 填入）\n第二行忽略"),
            "修复上述报错",
        )
        self.assertEqual(followup_hints.sanitize_hint_text("好的"), "")
        self.assertEqual(followup_hints.sanitize_hint_text("None"), "")

    def test_heuristic_extracts_contextual_prompts(self) -> None:
        h_offer = followup_hints.build_heuristic_hint({
            "last_assistant": "已完成检查，目前只差本地提交。需要我帮你提交本地 commit 吗？",
        })
        self.assertEqual(h_offer, "帮我提交本地 commit")

        h_adjust = followup_hints.build_heuristic_hint({
            "last_assistant": "刚才看下来流式状态、折叠过程或收尾排版有哪块需要调整，直接说就行。",
        })
        self.assertEqual(h_adjust, "继续优化一下流式状态、折叠过程和收尾排版")
        self.assertNotIn("看下来", h_adjust)
        self.assertNotIn("或", h_adjust)

        h_adjust_single = followup_hints.build_heuristic_hint({
            "last_assistant": "整体测下来按钮配色哪里要调，告诉我直接改。",
        })
        self.assertEqual(h_adjust_single, "继续优化一下按钮配色的细节")
        self.assertNotIn("测下来", h_adjust_single)

        h_err = followup_hints.build_heuristic_hint({
            "last_assistant": "执行单测时出现 AssertionError 报错，test_api_auth 失败。",
        })
        self.assertIn("修复", h_err)

        h_ro = followup_hints.build_heuristic_hint({
            "last_assistant": "已持续只读检查（未修改任何文件），当前有 7 个未提交改动均通过语法检查。",
        })
        self.assertIn("未提交改动", h_ro)

        h_en = followup_hints.build_heuristic_hint({
            "last_assistant": "Audit finished with 2 minor warnings. Would you like me to fix both warnings and re-run tests?",
        })
        self.assertEqual(h_en, "Please fix both warnings and re-run tests")

    def test_hybrid_cache_dedupe_and_cleanup_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "核对流式输出样式",
                    "body": "帮我检查消息回复的流式状态",
                    "flow": "quick",
                    "agent": "codex",
                })
                confirm(db, [{"id": tid, "version": 1}])
                # Not done yet -> no hint
                self.assertIsNone(followup_hints.get_task_followup_hint(db, store.root, tid))
                job = claim(db, {"codex"})
                finish(db, job, {"output": "已完成只读巡检，未修改任何文件。当前工作区有 2 个未提交改动均通过检查。"})

            # Pure local mode -> instant heuristic, pending=False
            with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
                with store.tx() as db:
                    h_local = followup_hints.get_task_followup_hint(db, store.root, tid)
                self.assertIsNotNone(h_local)
                self.assertEqual(h_local["source"], "heuristic")
                self.assertFalse(h_local["pending"])
                self.assertTrue(len(h_local["text"]) >= 6)

            # Hybrid mode with concurrent wait calls -> deduplicated into 1 LLM call and cached
            call_count = 0
            count_lock = threading.Lock()

            def fake_chat(payload, timeout=8):
                nonlocal call_count
                with count_lock:
                    call_count += 1
                time.sleep(0.08)
                return {"choices": [{"message": {"content": "「帮我把当前 2 个未提交改动复核并提交」"}}]}

            with store.tx() as db:
                h_before = followup_hints.get_task_followup_hint(db, store.root, tid, chat_fn=fake_chat)
            self.assertEqual(h_before["source"], "heuristic")
            self.assertTrue(h_before["pending"])

            results = []
            def worker():
                results.append(followup_hints.resolve_task_followup_hint(store, tid, wait_llm=True, chat_fn=fake_chat))

            t1 = threading.Thread(target=worker)
            t2 = threading.Thread(target=worker)
            t1.start()
            t2.start()
            t1.join(timeout=5)
            t2.join(timeout=5)

            self.assertEqual(call_count, 1)
            for res in results:
                self.assertEqual(res["hint"]["source"], "llm")
                self.assertFalse(res["hint"]["pending"])
                self.assertEqual(res["hint"]["text"], "帮我把当前 2 个未提交改动复核并提交")

            # Cached hit should never invoke chat_fn again
            with store.tx() as db:
                h_cached = followup_hints.get_task_followup_hint(db, store.root, tid, chat_fn=fake_chat)
            self.assertEqual(h_cached["source"], "llm")
            self.assertFalse(h_cached["pending"])
            self.assertEqual(call_count, 1)

            # Continuing the task clears cached hint until next turn finishes
            with store.tx() as db:
                continue_task(db, tid, {"prompt": "帮我复核并提交"})
                meta_row = db.execute("SELECT value FROM meta WHERE key=?", (followup_hints.meta_key(tid),)).fetchone()
                self.assertIsNone(meta_row)
                self.assertIsNone(followup_hints.get_task_followup_hint(db, store.root, tid))

            # Finish turn 2 (including any L2 review stage) and delete task -> meta cleaned up
            with store.tx() as db:
                for _ in range(4):
                    job2 = claim(db, {"codex"})
                    if not job2:
                        break
                    finish(
                        db,
                        job2,
                        {
                            "output": "已整理好改动方案，需要我帮你直接提交本地 commit 吗？",
                            "pass": True,
                        },
                    )
            res2 = followup_hints.resolve_task_followup_hint(store, tid, wait_llm=True, chat_fn=fake_chat)
            self.assertEqual(res2["hint"]["source"], "llm")
            self.assertEqual(call_count, 2)

            with store.tx() as db:
                delete_item(db, "task", tid)
                meta_after_del = db.execute("SELECT value FROM meta WHERE key=?", (followup_hints.meta_key(tid),)).fetchone()
                self.assertIsNone(meta_after_del)

    def test_llm_failure_falls_back_to_heuristic_with_cooldown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "排查构建失败",
                    "body": "看看为什么单测挂了",
                    "flow": "quick",
                    "agent": "codex",
                })
                confirm(db, [{"id": tid, "version": 1}])
                job = claim(db, {"codex"})
                finish(db, job, {"output": "定位到根因：缺少环境变量，导致 test_build 失败。"})

            attempts = 0

            def failing_chat(payload, timeout=8):
                nonlocal attempts
                attempts += 1
                raise RuntimeError("network timeout")

            res = followup_hints.resolve_task_followup_hint(store, tid, wait_llm=True, chat_fn=failing_chat)
            self.assertEqual(attempts, 1)
            self.assertEqual(res["hint"]["source"], "heuristic")
            self.assertFalse(res["hint"]["pending"])

            # Within cooldown, pending stays False and LLM is not retried
            res_again = followup_hints.resolve_task_followup_hint(store, tid, wait_llm=True, chat_fn=failing_chat)
            self.assertEqual(attempts, 1)
            self.assertEqual(res_again["hint"]["source"], "heuristic")
            self.assertFalse(res_again["hint"]["pending"])


if __name__ == "__main__":
    unittest.main()
