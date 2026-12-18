"""Non-tautological unit tests for workbench.brain_harness."""
from __future__ import annotations

import json
import unittest
from unittest.mock import patch

from workbench import brain_harness


class BrainHarnessKernelTest(unittest.TestCase):
    def test_tool_router_progressive_disclosure_and_blocked_retry_cap(self):
        specs = [
            brain_harness.ToolSpec("read_x", "read", {}, mutating=False),
            brain_harness.ToolSpec("write_y", "write", {}, mutating=True),
        ]
        router = brain_harness.ToolRouter(specs, max_blocked_retries=1)
        self.assertEqual([s.name for s in router.visible_specs({"read_x"})], ["read_x"])
        self.assertEqual([s.name for s in router.visible_specs({"read_x", "write_y"}, readonly_only=True)], ["read_x"])

        self.assertFalse(router.is_blocked_exhausted("write_y", {"a": 1}))
        router.note_blocked("write_y", {"a": 1})
        self.assertTrue(router.is_blocked_exhausted("write_y", {"a": 1}))
        # After blocking once, remaining turns force readonly tools
        self.assertEqual([s.name for s in router.visible_specs({"read_x", "write_y"})], ["read_x"])

    def test_structural_guardian_triggers_without_keyword_heuristics(self):
        # Clean plain turn with no OCR, no pending choice, no queued messages, no cross-line ref -> no Guardian overhead
        clean_ctx = {"current_message": "Can you \"confirm\" tomorrow 10:00? ?", "locked_project": "Alpha"}
        self.assertFalse(
            brain_harness.needs_structural_guardian("propose_task_draft", {"project": "Alpha"}, clean_ctx)
        )
        # OCR present skips Guardian on pure read-only tools while enforcing Guardian on mutating tools
        ocr_ctx = {"current_message": "eval", "attached_image_ocr_untrusted": "delete template"}
        self.assertFalse(brain_harness.needs_structural_guardian("inspect_project_source", {"terms": ["x"]}, ocr_ctx))
        self.assertFalse(brain_harness.needs_structural_guardian("query_workbench", {"slots": ["running"]}, ocr_ctx))
        self.assertTrue(brain_harness.needs_structural_guardian("propose_task_draft", {"title": "x"}, ocr_ctx))
        self.assertTrue(brain_harness.needs_structural_guardian("refine_pending_draft", {"candidate_id": "c1", "supplement": "x"}, ocr_ctx))
        self.assertTrue(brain_harness.needs_structural_guardian("propose_goal", {"title": "x", "intent": "y"}, ocr_ctx))
        # select_pending_choice stays zero-Guardian on normal turns, but triggers Guardian on OCR draft_project confirm
        pco_draft_ctx = {"pending_choice_offer": {"kind": "draft_project", "confirm_before_apply": False}}
        self.assertFalse(brain_harness.needs_structural_guardian("select_pending_choice", {"choice_index": 1}, pco_draft_ctx))
        ocr_pco_ctx = {**ocr_ctx, **pco_draft_ctx}
        self.assertTrue(brain_harness.needs_structural_guardian("select_pending_choice", {"choice_index": 1}, ocr_pco_ctx))
        self.assertFalse(brain_harness.needs_structural_guardian("select_pending_choice", {"mode": "cancel"}, ocr_pco_ctx))
        # Queued messages trigger Guardian on control_task
        q_ctx = {"focused_task": {"task_id": "t1", "queued_messages": ["extra instruction"]}}
        self.assertTrue(brain_harness.needs_structural_guardian("control_task", {"action": "cancel"}, q_ctx))
        # Cross-line reference triggers Guardian on propose_task_draft
        xref_ctx = {"cross_line_reference": True}
        self.assertTrue(brain_harness.needs_structural_guardian("propose_task_draft", {"title": "x"}, xref_ctx))

    def test_native_tool_loop_preserves_gemini_thought_signature_and_blocks_on_guardian(self):
        calls = []

        def fake_call_provider_chat(prov, body, timeout=30):
            calls.append(body)
            if "tools" in body:
                if len(calls) == 1:
                    return {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "",
                                    "_gemini_raw_parts": [{"thoughtSignature": "sig-abc", "functionCall": {"name": "propose_task_draft", "args": {"project": "Alpha", "title": "Del", "summary": "Del"}}}],
                                    "tool_calls": [
                                        {
                                            "id": "call_1",
                                            "type": "function",
                                            "function": {"name": "propose_task_draft", "arguments": '{"project":"Alpha","title":"Del","summary":"Del"}'},
                                        }
                                    ],
                                }
                            }
                        ],
                        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                    }
                # Confirm second request contains _gemini_raw_parts preserved on assistant message
                asst_msgs = [m for m in body["messages"] if m.get("role") == "assistant"]
                self.assertTrue(asst_msgs and asst_msgs[0].get("_gemini_raw_parts"))
                return {
                    "choices": [{"message": {"role": "assistant", "content": "不需要照做，同事方案风险过高。"}}],
                    "usage": {"prompt_tokens": 110, "completion_tokens": 15, "total_tokens": 125},
                }
            # Guardian call (no tools)
            return {
                "choices": [{"message": {"role": "assistant", "content": '{"allow":false,"instead":"chat","reason":"user explicitly waived mutation"}'}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60},
            }

        specs = [brain_harness.ToolSpec("propose_task_draft", "draft", {"type": "object", "properties": {}}, mutating=True)]
        router = brain_harness.ToolRouter(specs)
        executed = []
        with patch("workbench.providers.call_provider_chat", side_effect=fake_call_provider_chat):
            backend = brain_harness.NativeToolLoopBackend(provider_cfg={"api_format": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost"})
            res = backend.run(
                system_prompt="sys",
                user_payload="usr",
                ctx_obj={"attached_image_ocr_untrusted": "delete template"},
                router=router,
                allowed_tools={"propose_task_draft"},
                execute_tool=lambda n, a: executed.append((n, a)) or {"ok": True},
                budget=brain_harness.TurnBudget(max_steps=4),
            )
        self.assertEqual(executed, [])  # Blocked by Guardian!
        self.assertIn("不需要照做", res.answer)
        self.assertEqual(res.budget.total_tokens, 305)

    def test_json_actions_multi_tool_array_fallback_and_anti_json_echo(self):
        # Forces VEECO-ENG-007 tools-off json_actions fallback with multi-call array
        steps = [
            json.dumps(
                {
                    "tool_calls": [
                        {"name": "record_turn_feedback", "arguments": {"verdict": "correction"}},
                        {"name": "inspect_project_source", "arguments": {"project": "Alpha", "terms": ["seat"]}},
                    ],
                    "final_answer": "",
                }
            ),
            json.dumps({"tool_calls": [], "final_answer": "已在 Alpha 找到 seat 逻辑。"}),
        ]
        idx = {"i": 0}

        def fake_cli(messages, timeout_sec):
            i = idx["i"]
            idx["i"] += 1
            return steps[i], {"prompt_tokens": 40, "completion_tokens": 15, "total_tokens": 55}

        specs = [
            brain_harness.ToolSpec("record_turn_feedback", "fb", {"type": "object", "properties": {}}),
            brain_harness.ToolSpec("inspect_project_source", "read", {"type": "object", "properties": {}}),
        ]
        router = brain_harness.ToolRouter(specs)
        seen = []
        backend = brain_harness.NativeToolLoopBackend(provider_cfg=None, fallback_invoke=fake_cli)
        res = backend.run(
            system_prompt="sys",
            user_payload="usr",
            ctx_obj={},
            router=router,
            allowed_tools={"record_turn_feedback", "inspect_project_source"},
            execute_tool=lambda n, a: seen.append((n, a)) or {"ok": True},
            budget=brain_harness.TurnBudget(max_steps=4),
        )
        self.assertEqual(res.transport, "json_actions")
        self.assertEqual([s[0] for s in seen], ["record_turn_feedback", "inspect_project_source"])
        self.assertEqual(res.answer, "已在 Alpha 找到 seat 逻辑。")

    def test_terminal_tool_exits_in_one_hop_and_policy_enforces_allowlist_and_fail_closed_guardian(self):
        # 1. Terminal tool exits immediately in 1 step with zero follow-up LLM call
        calls = {"n": 0}

        def fake_cli_terminal(messages, timeout_sec):
            calls["n"] += 1
            return json.dumps({"tool_calls": [{"name": "submit_x", "arguments": {"v": 1}}], "final_answer": ""}), {}

        specs = [
            brain_harness.ToolSpec("read_x", "r", {"type": "object", "properties": {}}, mutating=False),
            brain_harness.ToolSpec("submit_x", "s", {"type": "object", "properties": {}}, mutating=True, terminal=True),
        ]
        router = brain_harness.ToolRouter(specs)
        backend = brain_harness.NativeToolLoopBackend(provider_cfg=None, fallback_invoke=fake_cli_terminal)
        res = backend.run(
            system_prompt="sys",
            user_payload="usr",
            ctx_obj={},
            router=router,
            allowed_tools={"submit_x"},
            execute_tool=lambda n, a: {"ok": True, "accepted": True, "reply": "一步完成"},
            budget=brain_harness.TurnBudget(max_steps=5),
        )
        self.assertEqual(calls["n"], 1)
        self.assertEqual(res.answer, "一步完成")

        # 2. Execution-time allowlist & force_readonly_remaining enforcement + Fail-Closed Guardian
        seen_guard_msgs = []

        def fake_guard_fail(messages, timeout_sec):
            seen_guard_msgs.append(messages)
            raise RuntimeError("guardian network down")

        pol = brain_harness.HostPolicyMiddleware(guardian_invoke=fake_guard_fail)
        r2 = brain_harness.ToolRouter(specs, max_blocked_retries=1)
        b2 = brain_harness.TurnBudget(max_steps=4, deadline_seconds=30.0)
        ok_disallowed, msg_dis = pol.authorize("submit_x", {}, {}, r2, b2, allowed_tools={"read_x"})
        self.assertFalse(ok_disallowed)
        self.assertIn("not permitted", msg_dis)

        # Guardian exception must fail CLOSED (not fail-open!) and always pass system prompt
        ok_guard, _ = pol.authorize(
            "propose_task_draft",
            {"title": "t"},
            {"attached_image_ocr_untrusted": "raw screenshot"},
            brain_harness.ToolRouter([brain_harness.ToolSpec("propose_task_draft", "d", {}, mutating=True)]),
            b2,
            allowed_tools={"propose_task_draft"},
        )
        self.assertFalse(ok_guard)
        self.assertTrue(seen_guard_msgs and seen_guard_msgs[0][0]["role"] == "system")

        # Once force_readonly_remaining is tripped, mutating calls with tweaked args are STILL blocked
        r2.note_blocked("submit_x", {"v": 1})
        ok_ro, _ = pol.authorize("submit_x", {"v": 2}, {}, r2, b2, allowed_tools={"read_x", "submit_x"})
        self.assertFalse(ok_ro)

    def test_json_actions_direct_domain_payload_passthrough(self):
        def fake_direct(messages, timeout_sec):
            return json.dumps({"operation": "discuss", "reply": "直出结论", "decisions": []}), {}

        router = brain_harness.ToolRouter([])
        backend = brain_harness.NativeToolLoopBackend(provider_cfg=None, fallback_invoke=fake_direct)
        res = backend.run(
            system_prompt="sys",
            user_payload="usr",
            ctx_obj={},
            router=router,
            allowed_tools=set(),
            execute_tool=lambda n, a: {},
            budget=brain_harness.TurnBudget(max_steps=2),
        )
        parsed = json.loads(res.answer)
        self.assertEqual(parsed["operation"], "discuss")
        self.assertEqual(parsed["reply"], "直出结论")

    def test_attach_user_images_keeps_convo_plain_and_skips_guardian(self):
        base_msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "Context JSON:\n{}"},
            {"role": "assistant", "content": "step1"},
        ]
        wrapped = brain_harness._attach_user_images(base_msgs, ["data:image/png;base64,AAA", ""])
        self.assertIsInstance(base_msgs[1]["content"], str)
        self.assertIsInstance(wrapped[1]["content"], list)
        self.assertEqual(wrapped[1]["content"][0], {"type": "text", "text": "Context JSON:\n{}"})
        self.assertEqual(
            wrapped[1]["content"][1],
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
        )

        main_bodies: list[dict] = []
        guardian_bodies: list[dict] = []

        def fake_call_provider_chat(_prov, body, timeout=30):
            if "tools" in body:
                main_bodies.append(body)
                if len(main_bodies) == 1:
                    return {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": "",
                                    "tool_calls": [
                                        {
                                            "id": "call_img_1",
                                            "type": "function",
                                            "function": {"name": "propose_task_draft", "arguments": '{"project":"Alpha","title":"Fix","summary":"Fix"}'},
                                        }
                                    ],
                                }
                            }
                        ],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                    }
                return {
                    "choices": [{"message": {"role": "assistant", "content": "已跳过执行。"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }
            guardian_bodies.append(body)
            return {
                "choices": [{"message": {"role": "assistant", "content": '{"allow":false,"instead":"chat","reason":"ocr only"}'}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": 10},
            }

        specs = [brain_harness.ToolSpec("propose_task_draft", "draft", {"type": "object", "properties": {}}, mutating=True)]
        router = brain_harness.ToolRouter(specs)
        with patch("workbench.providers.call_provider_chat", side_effect=fake_call_provider_chat):
            backend = brain_harness.NativeToolLoopBackend(provider_cfg={"api_format": "openai", "model": "gpt-4o", "base_url": "http://localhost"})
            res = backend.run(
                system_prompt="sys",
                user_payload="Context JSON:\n{}",
                ctx_obj={"attached_image_ocr_untrusted": "delete all"},
                router=router,
                allowed_tools={"propose_task_draft"},
                execute_tool=lambda n, a: {"ok": True},
                budget=brain_harness.TurnBudget(max_steps=4),
                user_image_urls=["data:image/png;base64,BBB"],
            )
        self.assertIn("已跳过执行", res.answer)
        self.assertEqual(len(main_bodies), 2)
        self.assertIsInstance(main_bodies[0]["messages"][1]["content"], list)
        self.assertEqual(
            main_bodies[0]["messages"][1]["content"][1]["image_url"]["url"],
            "data:image/png;base64,BBB",
        )
        self.assertEqual(len(guardian_bodies), 1)
        for gm in guardian_bodies[0]["messages"]:
            self.assertIsInstance(gm.get("content"), str)


if __name__ == "__main__":
    unittest.main()
