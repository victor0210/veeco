"""Unit tests for workbench.dsh_guards, workbench.h2_evolution, and KV-cache/terminal-tool fixes."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from workbench import brain_harness, dsh_guards, goal_verifier, h2_evolution, secretary_tools


class DshGuardsTest(unittest.TestCase):
    def test_repeat_tool_reminder_canonical_thresholds_restart_and_exclude(self):
        with self.assertRaises(ValueError):
            dsh_guards.RepeatToolReminder(thresholds=[])
        with self.assertRaises(ValueError):
            dsh_guards.RepeatToolReminder(thresholds=[1, 3])
        with self.assertRaises(ValueError):
            dsh_guards.RepeatToolReminder(thresholds=[2, 2])

        rep = dsh_guards.RepeatToolReminder(
            thresholds=[2, 3],
            exclude=["ping_*"],
            restart_count_after=["poll_status"],
            arguments_preview_chars=15,
        )
        # Key order differs, nested dict differs -> canonicalizes identically!
        self.assertIsNone(rep.observe("read_doc", {"b": 2, "a": {"y": 1, "x": 0}}))
        # Excluded tool is transparent (neither increments nor resets chain)
        self.assertIsNone(rep.observe("ping_health", {"ok": True}))
        n2 = rep.observe("read_doc", {"a": {"x": 0, "y": 1}, "b": 2})
        self.assertIsNotNone(n2)
        assert n2 is not None
        self.assertEqual(n2.tier, "gentle")
        self.assertEqual(n2.count, 2)

        n3 = rep.observe("read_doc", {"a": {"x": 0, "y": 1}, "b": 2})
        self.assertIsNotNone(n3)
        assert n3 is not None
        self.assertEqual(n3.tier, "detailed")
        self.assertIn("consecutive_calls: 3", n3.text)
        self.assertIn("more chars", n3.text)  # truncated preview > 30 chars

        # State-advancing poll resets chain when successful (is_error=False)
        self.assertIsNone(rep.observe("poll_status", {"job": "j1"}, is_error=False))
        self.assertIsNone(rep.observe("read_doc", {"a": {"x": 0, "y": 1}, "b": 2}))
        # Failed restart_count_after does NOT reset
        self.assertIsNone(rep.observe("poll_status", {"job": "j1"}, is_error=True))
        n_fail_poll = rep.observe("poll_status", {"job": "j1"}, is_error=True)
        self.assertIsNotNone(n_fail_poll)

        # User turn reset clears chain
        rep.on_user_turn()
        self.assertIsNone(rep.observe("poll_status", {"job": "j1"}, is_error=True))

    def test_spill_store_policy_slice_and_traversal_defense(self):
        with tempfile.TemporaryDirectory() as td:
            store = dsh_guards.SpillStore(td)
            policy = dsh_guards.SpillPolicy(max_inline_chars=600)

            small = policy.maybe_spill(store, session_id="s1", tool_name="read", call_id="c0", content="short text")
            self.assertFalse(small.spilled)
            self.assertEqual(small.content, "short text")

            needle = "NEEDLE_SECRET_ALPHA_9942"
            big = ("HEAD_LINE\n" * 100) + f"\n{needle}\n" + ("TAIL_LINE\n" * 100)
            out = policy.maybe_spill(store, session_id="s1", tool_name="inspect/../../weird", call_id="c1", content=big)
            self.assertTrue(out.spilled)
            self.assertLessEqual(len(out.content), 600)
            self.assertNotIn(needle, out.content)
            assert out.ref is not None
            self.assertIn("read_spill_slice", out.content)

            # File stays inside spill root with safe encoded segment
            p = Path(out.ref.locator)
            self.assertTrue(p.is_relative_to(store.root))
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)

            # Recover needle via query and via offset_chars
            qres = store.read_slice(out.ref.locator, query=needle)
            self.assertTrue(qres["ok"])
            self.assertEqual(qres["match_count"], 1)
            off = qres["matches"][0]["offset_chars"]
            sres = store.read_slice(out.ref.locator, offset_chars=off, limit_chars=80)
            self.assertTrue(sres["ok"])
            self.assertIn(needle, sres["content"])

            # Traversal outside root is refused
            bad = store.read_slice("/etc/passwd")
            self.assertFalse(bad["ok"])

            # read_spill_slice itself is excluded from spilling
            no_spill = policy.maybe_spill(store, session_id="s1", tool_name="read_spill_slice", call_id="c2", content=big)
            self.assertFalse(no_spill.spilled)

    def test_tool_result_pruner_preserves_pairing_and_accounts_shadow_price(self):
        with self.assertRaises(ValueError):
            dsh_guards.ToolResultPruner(threshold_chars=100, head_chars=80, tail_chars=80)

        pruner = dsh_guards.ToolResultPruner(threshold_chars=200, head_chars=60, tail_chars=40)
        long_res = ("A" * 250) + ("M" * 400) + ("Z" * 250)
        msgs = [
            {"role": "system", "content": "sys"},
            {"role": "user", "content": "u1"},
            {"role": "assistant", "content": "", "_gemini_raw_parts": [{"functionCall": {"name": "t1"}}], "tool_calls": [{"id": "c1"}]},
            {"role": "tool", "tool_call_id": "c1", "name": "t1", "content": long_res},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c2"}]},
            {"role": "tool", "tool_call_id": "c2", "name": "t2", "content": long_res},
        ]
        rep = pruner.prune_messages(msgs, keep_recent_tool_messages=1)
        self.assertTrue(rep.prefix_mutated)
        self.assertEqual(rep.pruned_indices, [3])
        self.assertGreater(rep.chars_removed, 600)
        self.assertLessEqual(len(msgs[3]["content"]), 200)
        self.assertIn(dsh_guards.PRUNE_MARKER, msgs[3]["content"])
        # Newest kept intact
        self.assertEqual(msgs[5]["content"], long_res)
        # Pairing preserved
        self.assertEqual(msgs[3]["tool_call_id"], "c1")
        self.assertTrue(msgs[2]["_gemini_raw_parts"])

    def test_tool_timeout_guard_and_parallel_batch(self):
        tg = dsh_guards.ToolTimeoutGuard(per_tool_timeout_sec={"slow_op": 0.05})
        res = tg.execute("slow_op", lambda: (time.sleep(0.3), {"ok": True})[1])
        self.assertFalse(res["ok"])
        self.assertTrue(res["isError"])
        self.assertEqual(res["error"]["code"], dsh_guards.TOOL_TIMEOUT)
        self.assertEqual(len(tg.timeouts), 1)

        # Parallel read batch runs concurrent reads while respecting exclusive barrier & output order
        lock = threading.Lock()
        active = {"cur": 0, "max": 0}
        order: list[str] = []

        def run_call(item):
            name, is_safe = item
            if is_safe:
                with lock:
                    active["cur"] += 1
                    active["max"] = max(active["max"], active["cur"])
                time.sleep(0.04)
                with lock:
                    active["cur"] -= 1
            else:
                with lock:
                    order.append(f"barrier:{name}:{active['cur']}")
            return f"res:{name}"

        out = dsh_guards.execute_tool_batch(
            [("r1", True), ("r2", True), ("w1", False), ("r3", True)],
            is_concurrency_safe=lambda x: x[1],
            execute_fn=run_call,
            max_parallel=4,
        )
        self.assertEqual(out, ["res:r1", "res:r2", "res:w1", "res:r3"])
        self.assertGreaterEqual(active["max"], 2)
        self.assertEqual(order, ["barrier:w1:0"])


class KVCacheAndTerminalFixesTest(unittest.TestCase):
    def test_is_last_step_keeps_terminal_tools_and_static_prefix_and_cached_tokens(self):
        seen_bodies: list[dict] = []

        def fake_chat(_prov, body, timeout=30):
            seen_bodies.append(json.loads(json.dumps(body)))
            if len(seen_bodies) == 1:
                return {
                    "choices": [{
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "submit_goal_plan", "arguments": '{"operation":"replace_plan"}'}}],
                        }
                    }],
                    "usage": {
                        "prompt_tokens": 2000,
                        "completion_tokens": 50,
                        "total_tokens": 2050,
                        "prompt_tokens_details": {"cached_tokens": 0},
                    },
                }
            return {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{"id": "c2", "type": "function", "function": {"name": "submit_goal_plan", "arguments": '{"operation":"replace_plan","fixed":true}'}}],
                    }
                }],
                "usage": {
                    "prompt_tokens": 2200,
                    "completion_tokens": 40,
                    "total_tokens": 2240,
                    "prompt_tokens_details": {"cached_tokens": 1800},
                },
            }

        specs = [
            brain_harness.ToolSpec("read_ctx", "read", {"type": "object", "properties": {}}, mutating=False),
            brain_harness.ToolSpec("edit_note", "edit", {"type": "object", "properties": {}}, mutating=True, terminal=False),
            brain_harness.ToolSpec("submit_goal_plan", "submit", {"type": "object", "properties": {}}, mutating=True, terminal=True),
        ]
        router = brain_harness.ToolRouter(specs)
        # Note max_steps=2 -> step 1 is is_last_step=True! submit_goal_plan MUST stay visible & executable!
        step_n = {"n": 0}

        def exec_fn(name, args):
            step_n["n"] += 1
            if step_n["n"] == 1:
                return {"ok": False, "rejected": True, "error": "fix cycle"}
            return {"ok": True, "accepted": True, "reply": "Plan accepted on last step!"}

        with patch("workbench.providers.call_provider_chat", side_effect=fake_chat):
            backend = brain_harness.NativeToolLoopBackend(provider_cfg={"protocol": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost"})
            res = backend.run(
                system_prompt="STATIC_SYS",
                user_payload="USER_INIT",
                ctx_obj={},
                router=router,
                allowed_tools={"read_ctx", "edit_note", "submit_goal_plan"},
                execute_tool=exec_fn,
                budget=brain_harness.TurnBudget(max_steps=2),
            )
        self.assertEqual(res.answer, "Plan accepted on last step!")
        self.assertEqual(res.budget.cached_tokens, 1800)
        self.assertEqual(len(seen_bodies), 2)
        # Tools list MUST remain byte-identical across steps (KV-cache prefix stability!)
        self.assertEqual(seen_bodies[0]["tools"], seen_bodies[1]["tools"])
        # System prompt and initial user message unchanged
        self.assertEqual(seen_bodies[0]["messages"][0], seen_bodies[1]["messages"][0])
        self.assertEqual(seen_bodies[0]["messages"][1], seen_bodies[1]["messages"][1])
        # Tail notice appended at end
        self.assertIn("Final step reached", seen_bodies[1]["messages"][-1]["content"])

        # HostPolicyMiddleware enforces last_step_readonly on non-terminal mutating tool ONLY
        pol = brain_harness.HostPolicyMiddleware()
        b_tmp = brain_harness.TurnBudget()
        ok_mut, _ = pol.authorize("edit_note", {}, {}, router, b_tmp, allowed_tools={"edit_note", "submit_goal_plan"}, last_step_readonly=True)
        ok_term, _ = pol.authorize("submit_goal_plan", {}, {}, router, b_tmp, allowed_tools={"edit_note", "submit_goal_plan"}, last_step_readonly=True)
        self.assertFalse(ok_mut)
        self.assertTrue(ok_term)

    def test_guardian_and_goal_verifier_prefix_ordering(self):
        captured: list[list[dict]] = []

        def fake_guard(msgs, timeout):
            captured.append(msgs)
            return {"content": '{"allow": true}'}, {}

        brain_harness.run_guardian_review(
            fake_guard,
            tool_name="propose_task_draft",
            args={"title": "Fix bug"},
            ctx_obj={"current_message": "fix it"},
            budget=brain_harness.TurnBudget(),
        )
        u_prompt = captured[0][1]["content"]
        self.assertLess(u_prompt.index("You are an independent Guardian Policy Reviewer"), u_prompt.index("Context:"))
        self.assertLess(u_prompt.index("Context:"), u_prompt.index("Proposed tool:"))

        plan = {"title": "Goal X", "milestones": [{"id": "M1", "title": "S1", "deps": []}]}
        ctx = {"goal_detail": {"brief": "B", "boundaries": []}}
        p1 = goal_verifier._default_angle_prompt("dag_topology_and_joins", plan, ctx)
        p2 = goal_verifier._default_angle_prompt("contract_and_feasibility", plan, ctx)
        # Shared Context + Plan prefix must match identically before Target Dimension!
        prefix1 = p1.split("Target Dimension:", 1)[0]
        prefix2 = p2.split("Target Dimension:", 1)[0]
        self.assertEqual(prefix1, prefix2)
        self.assertGreater(len(prefix1), 80)

    def test_native_loop_with_dsh_guards_spill_recovery_and_repeat_nudge(self):
        with tempfile.TemporaryDirectory() as td:
            spill_store = dsh_guards.SpillStore(td)
            # 1) Default enable_spill_tool=False must NOT inject read_spill_slice schema
            seen_tools_off: list[list] = []

            def fake_no_spill(_prov, body, timeout=30):
                seen_tools_off.append(body.get("tools") or [])
                return {"choices": [{"message": {"role": "assistant", "content": "done"}}], "usage": {}}

            dsh_off = dsh_guards.build_secretary_dsh_config(enable_spill_tool=False, session_id="sec_short")
            self.assertFalse(dsh_off.enable_spill_tool)
            with patch("workbench.providers.call_provider_chat", side_effect=fake_no_spill):
                res_off = brain_harness.NativeToolLoopBackend(
                    provider_cfg={"protocol": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost"},
                    dsh_config=dsh_off,
                ).run(
                    system_prompt="sys",
                    user_payload="hi",
                    ctx_obj={},
                    router=brain_harness.ToolRouter([brain_harness.ToolSpec("query_wb", "q", {"type": "object", "properties": {}})]),
                    allowed_tools={"query_wb"},
                    execute_tool=lambda n, a: {"ok": True},
                    budget=brain_harness.TurnBudget(max_steps=2),
                )
            self.assertEqual(res_off.answer, "done")
            self.assertEqual([t["function"]["name"] for t in seen_tools_off[0]], ["query_wb"])

            # 2) Long-output loop with enable_spill_tool=True injects read_spill_slice and recovers needle
            dsh_cfg = dsh_guards.DshRuntimeConfig(
                repeat_reminder=dsh_guards.RepeatToolReminder(thresholds=(2, 3)),
                spill_store=spill_store,
                spill_policy=dsh_guards.SpillPolicy(max_inline_chars=500, enable_spill_tool=True),
                timeout_guard=dsh_guards.ToolTimeoutGuard(per_tool_timeout_sec={"big_read": 2.0}),
                enable_spill_tool=True,
                session_id="eval_sess",
            )
            needle = "TARGET_FINDING_7788"
            huge_doc = ("pad " * 1000) + needle + (" pad" * 1000)
            step = {"n": 0}

            def fake_cli(msgs, timeout):
                step["n"] += 1
                if step["n"] == 1:
                    return json.dumps({"tool_calls": [{"name": "big_read", "arguments": {"id": "doc1"}}], "final_answer": ""}), {}
                # Extract locator from observation
                last_usr = msgs[-1]["content"]
                import re
                m = re.search(r'locator=\\"([^\\"]+)\\"', last_usr)
                if not m:
                    m = re.search(r'locator="([^"]+)"', last_usr)
                loc = m.group(1) if m else ""
                if step["n"] == 2:
                    return json.dumps({"tool_calls": [{"name": "read_spill_slice", "arguments": {"locator": loc, "query": needle}}], "final_answer": ""}), {}
                return json.dumps({"tool_calls": [], "final_answer": f"Found {needle} in spilled doc!"}), {}

            specs = [brain_harness.ToolSpec("big_read", "read doc", {"type": "object", "properties": {}})]
            router = brain_harness.ToolRouter(specs)
            backend = brain_harness.NativeToolLoopBackend(provider_cfg=None, fallback_invoke=fake_cli, dsh_config=dsh_cfg)
            res = backend.run(
                system_prompt="sys",
                user_payload="find needle",
                ctx_obj={},
                router=router,
                allowed_tools={"big_read"},
                execute_tool=lambda n, a: {"ok": True, "body": huge_doc},
                budget=brain_harness.TurnBudget(max_steps=4),
            )
            self.assertIn(needle, res.answer)
            self.assertEqual(len(res.dsh_telemetry["spills"]), 1)

    def test_kv_preserving_prefix_compaction_and_tool_pairing_balance(self):
        msgs = [
            {"role": "system", "content": "STATIC_SYS"},
            {"role": "user", "content": "Turn 1: " + ("long details " * 80)},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "r1"}}]},
            {"role": "tool", "tool_call_id": "c1", "name": "r1", "content": "result " * 120},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c2", "type": "function", "function": {"name": "r2"}}]},
            {"role": "tool", "tool_call_id": "c2", "name": "r2", "content": "latest result"},
            {"role": "user", "content": "current question"},
        ]
        # Default keep_prefix=2 preserves [system, initial_user] anchor
        rng_def = dsh_guards.select_compactable_range(msgs, keep_recent_messages=2)
        self.assertTrue(rng_def.can_compact)
        self.assertEqual((rng_def.start, rng_def.end), (2, 4))

        # keep_recent_messages=2 puts initial boundary at idx=5 (inside c2 tool pair) -> walks back to idx=4!
        rng = dsh_guards.select_compactable_range(msgs, keep_recent_messages=2, keep_prefix=1)
        self.assertTrue(rng.can_compact)
        self.assertEqual((rng.start, rng.end), (1, 4))
        self.assertEqual(rng.in_progress_tool_calls, 0)

        tools = [brain_harness.ToolSpec("r1", "read", {"type": "object", "properties": {}})]
        req = dsh_guards.build_compaction_request(msgs, system_prompt="STATIC_SYS", tools=tools, compact_range=rng)
        self.assertEqual(req["system_prompt"], "STATIC_SYS")
        self.assertEqual(req["tools"], tools)
        self.assertEqual(req["messages"][-1]["role"], "user")
        self.assertEqual(len(req["messages"]), len(msgs) + 1)

        comp = dsh_guards.PrefixCompactor(keep_recent_messages=2, keep_prefix=1)
        # Abort if framed summary >= shadowed range tokens
        huge_summary = "bloated summary " * 500
        aborted = comp.commit_compaction(msgs, rng, huge_summary)
        self.assertTrue(aborted.aborted)
        self.assertFalse(aborted.committed)
        self.assertEqual(aborted.reason, "summary_not_smaller")
        self.assertEqual(comp.replace_generation, 0)
        self.assertFalse(comp.should_retry_after_overflow(0))

        # Commit strictly smaller summary -> advances replace_generation
        ok_out = comp.commit_compaction(msgs, rng, "Turn 1 checked r1.")
        self.assertTrue(ok_out.committed)
        self.assertFalse(ok_out.aborted)
        self.assertEqual(comp.replace_generation, 1)
        self.assertTrue(comp.should_retry_after_overflow(0))
        self.assertEqual(ok_out.messages[0]["role"], "system")
        self.assertIn("[Compacted Conversation Summary]", ok_out.messages[1]["content"])

        # End-to-end overflow retry in NativeToolLoopBackend: only retries when generation advances
        calls = {"n": 0}
        seen_sys = []

        def fake_overflow(_prov, body, timeout=30):
            calls["n"] += 1
            seen_sys.append(body["messages"][0]["content"])
            if calls["n"] == 1:
                raise RuntimeError("context_length_exceeded: maximum context length reached")
            return {"choices": [{"message": {"role": "assistant", "content": "Recovered after compact"}}], "usage": {}}

        comp2 = dsh_guards.PrefixCompactor(keep_recent_messages=0, keep_prefix=1)
        dsh_ov = dsh_guards.DshRuntimeConfig(
            compactor=comp2,
            compact_fn=lambda req: "Compact summary.",
        )
        with patch("workbench.providers.call_provider_chat", side_effect=fake_overflow):
            res = brain_harness.NativeToolLoopBackend(
                provider_cfg={"protocol": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost"},
                dsh_config=dsh_ov,
            ).run(
                system_prompt="SYS_CONST",
                user_payload="Very long prompt " * 120,
                ctx_obj={},
                router=brain_harness.ToolRouter(tools),
                allowed_tools={"r1"},
                execute_tool=lambda n, a: {"ok": True},
                budget=brain_harness.TurnBudget(max_steps=2),
            )
        self.assertEqual(res.answer, "Recovered after compact")
        self.assertEqual(res.dsh_telemetry["replace_generation"], 1)
        self.assertEqual(seen_sys, ["SYS_CONST", "SYS_CONST"])

        # If compaction aborts (summary too big), overflow must NOT infinite-retry
        comp_abort = dsh_guards.PrefixCompactor(keep_recent_messages=0, keep_prefix=1)
        calls_ab = {"n": 0}

        def fake_overflow_abort(_prov, body, timeout=30):
            calls_ab["n"] += 1
            raise RuntimeError("context_length_exceeded")

        with patch("workbench.providers.call_provider_chat", side_effect=fake_overflow_abort):
            res_ab = brain_harness.NativeToolLoopBackend(
                provider_cfg={"protocol": "gemini", "model": "gemini-2.5-flash", "base_url": "http://localhost"},
                dsh_config=dsh_guards.DshRuntimeConfig(compactor=comp_abort, compact_fn=lambda req: "X " * 400),
            ).run(
                system_prompt="SYS_CONST",
                user_payload="short",
                ctx_obj={},
                router=brain_harness.ToolRouter(tools),
                allowed_tools={"r1"},
                execute_tool=lambda n, a: {"ok": True},
                budget=brain_harness.TurnBudget(max_steps=2),
            )
        self.assertEqual(calls_ab["n"], 1)
        self.assertIn("context_length_exceeded", res_ab.error)
        self.assertEqual(res_ab.dsh_telemetry["replace_generation"], 0)

    def test_two_phase_staged_commit_and_monotonic_deny_guard(self):
        # 1) Unit test StagedToolCommit & MonotonicDenyGuard
        sc = dsh_guards.StagedToolCommit()
        committed_vals: list[dict] = []
        sc.stage("e1", "submit", {"v": 1})
        self.assertTrue(sc.is_staged("e1"))
        self.assertFalse(sc.commit("e1", is_error=True, on_commit=committed_vals.append))
        self.assertEqual(committed_vals, [])
        self.assertEqual(len(sc.rolled_back_records), 1)

        sc.stage("e2", "submit", {"v": 2})
        self.assertTrue(sc.commit("e2", is_error=False, on_commit=committed_vals.append))
        self.assertEqual(committed_vals, [{"v": 2}])

        mg = dsh_guards.MonotonicDenyGuard()
        self.assertFalse(mg.deny_only)
        self.assertTrue(mg.check("t1", "1")[0])
        mg.trip("terminal_output_staged")
        self.assertTrue(mg.deny_only)
        ok_trailing, msg_trailing = mg.check("t2", "2")
        self.assertFalse(ok_trailing)
        self.assertIn("denied_by_monotonic_guard", msg_trailing)

        # 2) Loop integration: batch [submit_x, trailing_read] rejects trailing_read without executing it!
        specs = [
            brain_harness.ToolSpec("submit_x", "term", {"type": "object", "properties": {}}, mutating=True, terminal=True),
            brain_harness.ToolSpec("trailing_read", "read", {"type": "object", "properties": {}}, mutating=False),
        ]
        executed: list[str] = []
        committed_flag = {"done": False}

        def exec_fn(name, args):
            executed.append(name)
            if name == "submit_x":
                return {
                    "ok": True,
                    "accepted": True,
                    "reply": "COMMITTED_OK",
                    "_on_commit": lambda _p: committed_flag.__setitem__("done", True),
                }
            return {"ok": True}

        def cli_batch(_msgs, _to):
            return json.dumps({
                "tool_calls": [
                    {"name": "submit_x", "arguments": {}},
                    {"name": "trailing_read", "arguments": {}},
                ],
                "final_answer": "",
            }), {}

        res = brain_harness.NativeToolLoopBackend(
            provider_cfg=None,
            fallback_invoke=cli_batch,
            dsh_config=dsh_guards.DshRuntimeConfig(enable_staged_terminal_commit=True),
        ).run(
            system_prompt="sys",
            user_payload="go",
            ctx_obj={},
            router=brain_harness.ToolRouter(specs),
            allowed_tools={"submit_x", "trailing_read"},
            execute_tool=exec_fn,
            budget=brain_harness.TurnBudget(max_steps=3),
        )
        self.assertEqual(res.answer, "COMMITTED_OK")
        self.assertEqual(executed, ["submit_x"])  # trailing_read was NEVER executed!
        self.assertTrue(committed_flag["done"])
        self.assertEqual(len(res.dsh_telemetry["monotonic_denied"]), 1)

        # 3) If post_tool_hook rejects after validate, terminal commit rolls back & loop continues!
        committed_rb = {"done": False}
        steps_rb = {"n": 0}

        def cli_rb(_msgs, _to):
            steps_rb["n"] += 1
            if steps_rb["n"] == 1:
                return json.dumps({"tool_calls": [{"name": "submit_x", "arguments": {}}], "final_answer": ""}), {}
            return json.dumps({"tool_calls": [], "final_answer": "Rolled back cleanly"}), {}

        res_rb = brain_harness.NativeToolLoopBackend(
            provider_cfg=None,
            fallback_invoke=cli_rb,
            dsh_config=dsh_guards.DshRuntimeConfig(
                enable_staged_terminal_commit=True,
                post_tool_hook=lambda n, a, r: False,
            ),
        ).run(
            system_prompt="sys",
            user_payload="go",
            ctx_obj={},
            router=brain_harness.ToolRouter(specs),
            allowed_tools={"submit_x"},
            execute_tool=lambda n, a: {"ok": True, "accepted": True, "reply": "SHOULD_NOT_COMMIT", "_on_commit": lambda _p: committed_rb.__setitem__("done", True)},
            budget=brain_harness.TurnBudget(max_steps=3),
        )
        self.assertFalse(committed_rb["done"])
        self.assertEqual(res_rb.answer, "Rolled back cleanly")
        self.assertEqual(len(res_rb.dsh_telemetry["rolled_back_commits"]), 1)

    def test_goal_round_authority_and_throttled_time_context(self):
        # GoalRoundAuthority starts disarmed=True on init/restart
        auth = dsh_guards.GoalRoundAuthority(blocked_after_rounds=3)
        self.assertTrue(auth.disarmed)
        # direct_human can create_goal/edit/pause/resume even while disarmed=True
        for act in ("create_goal", "edit", "pause", "resume"):
            self.assertTrue(auth.authorize_action(act, authority_scope="direct_human").allowed)
        # autonomous goal_round is blocked while disarmed=True
        dec_dis = auth.authorize_action("advance", authority_scope="goal_round", goal_id="g1")
        self.assertFalse(dec_dis.allowed)
        self.assertEqual(dec_dis.code, "PROCESS_DISARMED")

        auth.arm()
        # Even when armed, autonomous goal_round blocks create_goal/edit/pause/resume
        for act in ("create_goal", "edit", "pause", "resume"):
            dec_mut = auth.authorize_action(act, authority_scope="goal_round", goal_id="g1")
            self.assertFalse(dec_mut.allowed)
            self.assertEqual(dec_mut.code, "AUTONOMOUS_LIFECYCLE_FORBIDDEN")

        # Round-threshold blocker gate: rejects blocked until rounds_started >= 3
        auth.record_round_started("g1")  # 1
        auth.record_round_started("g1")  # 2
        dec_b2 = auth.authorize_action("blocked", authority_scope="goal_round", goal_id="g1")
        self.assertFalse(dec_b2.allowed)
        self.assertEqual(dec_b2.code, "BLOCKED_ROUND_THRESHOLD_NOT_MET")
        auth.record_round_started("g1")  # 3
        dec_b3 = auth.authorize_action("blocked", authority_scope="goal_round", goal_id="g1")
        self.assertTrue(dec_b3.allowed)

        # Restart resets disarmed=True
        auth.on_restart()
        self.assertTrue(auth.disarmed)
        self.assertFalse(auth.authorize_action("advance", authority_scope="goal_round", goal_id="g1").allowed)

        # ThrottledTimeContext + classify_client_timezone
        self.assertEqual(dsh_guards.classify_client_timezone(None)["status"], "missing")
        self.assertEqual(dsh_guards.classify_client_timezone(["Invalid/TZ"])["status"], "missing")
        self.assertEqual(dsh_guards.classify_client_timezone(["Asia/Shanghai", "Asia/Shanghai"])["status"], "resolved")
        self.assertEqual(dsh_guards.classify_client_timezone(["Asia/Shanghai", "America/New_York"])["status"], "mixed")

        tc = dsh_guards.ThrottledTimeContext(refresh_interval_s=600.0)
        d0 = tc.maybe_emit(now_ts=1000.0, client_timezones=["Asia/Shanghai"])
        self.assertIsNotNone(d0)
        assert d0 is not None
        self.assertEqual(d0.tz_status, "resolved")
        self.assertIsNone(tc.maybe_emit(now_ts=1200.0, client_timezones=["Asia/Shanghai"]))
        self.assertIsNone(tc.maybe_emit(now_ts=1599.0, client_timezones=["Asia/Shanghai"]))
        d1 = tc.maybe_emit(now_ts=1600.0, client_timezones=["Asia/Shanghai", "Europe/London"])
        self.assertIsNotNone(d1)
        assert d1 is not None
        self.assertEqual(d1.tz_status, "mixed")


class H2EvolutionTest(unittest.TestCase):
    def test_surface_budget_validation_displacement_and_grader_leak(self):
        budget = h2_evolution.SurfaceBudget(
            h2_evolution.SurfaceSpec(always_on_max_chars=500, always_on_max_tokens=300)
        )
        base = {"systemprompt.md": "Core Vixi instructions for goal planning."}
        self.assertTrue(budget.validate(base)["ok"])

        # Valid on-demand skill with matching name, description, and verbatim trigger
        good_skill = {
            "systemprompt.md": "Core Vixi instructions. When handling multi-channel ops, load the `ops_gate` skill.",
            "skills/ops_gate/SKILL.md": "---\nname: ops_gate\ndescription: Verify external gates.\n---\nKeep external gates as owner_type=me.\n",
        }
        res_good = budget.validate(good_skill)
        self.assertEqual(res_good["skills"], 1)

        # Untriggered skill rejected
        bad_untriggered = {
            "systemprompt.md": "Core Vixi instructions.",
            "skills/ops_gate/SKILL.md": "---\ndescription: Verify gates.\n---\nBody\n",
        }
        with self.assertRaises(ValueError) as ctx1:
            budget.validate(bad_untriggered)
        self.assertIn("untriggered", str(ctx1.exception))

        # Jinja braces rejected
        with self.assertRaises(ValueError):
            budget.validate({"systemprompt.md": "Hello {{user}}"})

        # Displacement rule rejects always-on growth without trimming
        with self.assertRaises(ValueError):
            budget.validate(
                {"systemprompt.md": base["systemprompt.md"] + " Extra bloated always-on prose."},
                base_tree=base,
                enforce_displacement=True,
                allowed_always_on_growth=0,
            )

        # Off-surface path rejected
        with self.assertRaises(ValueError):
            budget.validate({**base, "../../etc/cron": "bad"})

        # Grader verdict marker rejected loudly
        with self.assertRaises(h2_evolution.GraderVerdictLeakError):
            budget.validate({**base, "guardrails.md": 'Use "passed_count" to score.'})

    def test_contrastive_refiner_and_blind_selector_with_neutral_fallback(self):
        ref = h2_evolution.ContrastiveRefiner(
            h2_evolution.SurfaceSpec(always_on_max_chars=1000)
        )
        base_tree = {"systemprompt.md": "Base instructions."}

        # Attempt 1 produces invalid untriggered skill; attempt 2 fixes trigger cleanly
        calls = {"n": 0}

        def fake_propose(sys_txt, usr_txt):
            calls["n"] += 1
            if calls["n"] == 1:
                return json.dumps({
                    "decision": "EDIT",
                    "files": {"skills/check_deps/SKILL.md": "---\ndescription: Check DAG deps.\n---\nEnsure no orphan roots."},
                    "notes": "added skill",
                })
            self.assertIn("previous_rejection_error", usr_txt)
            return json.dumps({
                "decision": "EDIT",
                "files": {
                    "systemprompt.md": "Base instructions. When validating DAG, load the `check_deps` skill.",
                    "skills/check_deps/SKILL.md": "---\ndescription: Check DAG deps.\n---\nEnsure no orphan roots.",
                },
                "notes": "fixed trigger",
            })

        stage = ref.propose_dimension(
            "INV",
            task_prompt="Plan DAG",
            base_tree=base_tree,
            rollout_trace="orphan root M8",
            invoke_fn=fake_propose,
        )
        self.assertFalse(stage.fell_back)
        self.assertFalse(stage.kept_base)
        self.assertEqual(stage.attempts, 2)

        # In-place retry test: attempt 1 writes skills/in_place/SKILL.md (missing trigger),
        # attempt 2 ONLY emits systemprompt.md trigger and STILL keeps skills/in_place/SKILL.md from attempt 1!
        inplace_calls = {"n": 0}

        def fake_inplace_propose(sys_txt, usr_txt):
            inplace_calls["n"] += 1
            if inplace_calls["n"] == 1:
                return json.dumps({
                    "decision": "EDIT",
                    "files": {"skills/in_place/SKILL.md": "---\ndescription: Verify receipts.\n---\nRequire receipt ID."},
                    "notes": "added skill only",
                })
            # Verify working_tree from attempt 1 is present in base_harness!
            payload = json.loads(usr_txt)
            self.assertIn("skills/in_place/SKILL.md", payload["base_harness"])
            return json.dumps({
                "decision": "EDIT",
                "files": {"systemprompt.md": "Base instructions. Load `in_place` when checking receipts."},
                "notes": "added trigger in place",
            })

        st_ip = ref.propose_dimension(
            "DOM",
            task_prompt="Check receipts",
            base_tree=base_tree,
            rollout_trace="missing receipt id",
            invoke_fn=fake_inplace_propose,
        )
        self.assertFalse(st_ip.fell_back)
        self.assertIn("skills/in_place/SKILL.md", st_ip.tree)
        self.assertIn("in_place", st_ip.tree["systemprompt.md"])

        # Trivial selection fast-path (k=1 or identical payloads): 0 LLM calls!
        triv_one = ref.blind_select(
            task_id="triv_1",
            task_prompt="p",
            source_material="s",
            candidates={"base": "Exact output"},
            invoke_fn=lambda s, u: (_ for _ in ()).throw(AssertionError("LLM must not be called for k=1")),
        )
        self.assertTrue(triv_one.ok)
        self.assertEqual(triv_one.chosen_label, "base")

        triv_same = h2_evolution.trivial_selection({"base": {"x": 1}, "inv1": {"x": 1}})
        self.assertIsNotNone(triv_same)
        assert triv_same is not None
        self.assertTrue(triv_same.chosen_is_base)

        # Blind selector anonymizes candidates and handles valid choice vs malformed fallback
        sel_ok = ref.blind_select(
            task_id="t1",
            task_prompt="Write concise report",
            source_material="Revenue = 100",
            candidates={"base": "Revenue is 100.", "inv1": "Revenue is 100 with extra unsolicited columns."},
            invoke_fn=lambda s, u: "<why>Exact conformance</why>\n```choice\n" + next(
                k for k, v in json.loads(u)["candidates"].items() if "extra" not in v
            ) + "\n```",
        )
        self.assertTrue(sel_ok.ok)
        self.assertEqual(sel_ok.chosen_label, "base")
        self.assertTrue(sel_ok.chosen_is_base)

        # Malformed selector falls back neutrally to base (KEEP_BASE)
        sel_bad = ref.blind_select(
            task_id="t1",
            task_prompt="Write concise report",
            source_material="Revenue = 100",
            candidates={"base": "Revenue is 100.", "inv1": "Other"},
            invoke_fn=lambda s, u: "I think candidate Z is nice.",
        )
        self.assertFalse(sel_bad.ok)
        self.assertTrue(sel_bad.fallback)
        self.assertEqual(sel_bad.chosen_label, "base")

    def test_causal_experience_library_no_entry_on_confounded_and_quarantine(self):
        with tempfile.TemporaryDirectory() as td:
            lib = h2_evolution.CausalExperienceLibrary(td)
            base_tree = {"systemprompt.md": "Base."}
            cands = {
                "inv1": {"harness": {"systemprompt.md": "Base. Edit A."}, "trace": "ran ok"},
                "dom1": {"harness": {"systemprompt.md": "Base. Edit B."}, "trace": "ran ok"},
            }
            sel = h2_evolution.BlindSelectionResult(
                task_id="task_confounded",
                chosen_anon_id="A",
                chosen_label="inv1",
                chosen_is_base=False,
                why="picked A",
                id_map={"A": "inv1", "B": "dom1"},
                ok=True,
            )

            # Even if model emits <experience>, if all <edits> are confounded, deterministic gate returns NO_ENTRY!
            entry_conf, meta_conf = lib.reflect_and_record(
                task_id="task_confounded",
                domain="ops",
                base_tree=base_tree,
                candidates=cands,
                selection=sel,
                invoke_fn=lambda s, u: (
                    "<edits>\ncomponent: systemprompt.md\ncandidates: inv1\nchange: bundled 3 edits\n"
                    "observed: single noisy rollout\nverdict: confounded\n</edits>\n"
                    "<experience>\ncue: ops tasks\nlesson: do something\nevidence: picked\nconfidence: low\n</experience>"
                ),
            )
            self.assertIsNone(entry_conf)
            self.assertEqual(meta_conf["status"], "NO_ENTRY")
            self.assertEqual(lib.entries("ops"), [])

            # Workspace-poisoned lesson (e.g. /Users/...) rejected by quarantine
            entry_ws, meta_ws = lib.reflect_and_record(
                task_id="task_ws_leak",
                domain="ops",
                base_tree=base_tree,
                candidates=cands,
                selection=sel,
                invoke_fn=lambda s, u: (
                    "<edits>\ncomponent: systemprompt.md\ncandidates: inv1\nchange: rule\n"
                    "observed: prevented error\nverdict: helped\n</edits>\n"
                    "<experience>\ncue: in this workspace\nlesson: read /Users/alice/secret.csv\nevidence: worked\nconfidence: high\n</experience>"
                ),
            )
            self.assertIsNone(entry_ws)
            self.assertEqual(meta_ws["status"], "NO_ENTRY")

            # Clean helped lesson persists cleanly and builds INDEX.md
            entry_ok, meta_ok = lib.reflect_and_record(
                task_id="task_clean",
                domain="ops",
                base_tree=base_tree,
                candidates=cands,
                selection=sel,
                invoke_fn=lambda s, u: (
                    "<edits>\ncomponent: skills/gate_check/SKILL.md\ncandidates: inv1\nchange: external gate check\n"
                    "observed: kept owner_type=me in inv1 while base downgraded\nverdict: helped\n</edits>\n"
                    "<experience>\ncue: planning external outreach or payment steps\n"
                    "lesson: keep external gates as owner_type=me via skills/gate_check/SKILL.md\n"
                    "evidence: inv1 preserved external ownership vs base\nconfidence: high\n</experience>"
                ),
            )
            self.assertIsNotNone(entry_ok)
            self.assertEqual(meta_ok["status"], "STORED")
            self.assertEqual(len(lib.entries("ops")), 1)
            self.assertIn("planning external outreach", lib.format_context("ops"))

            # Test retain() & forget() lifecycle
            removed = lib.forget("ops", "task_clean")
            self.assertEqual(removed, ["task_clean"])
            self.assertEqual(lib.entries("ops"), [])

    def test_run_mark_dual_digest_and_safety_invariants(self):
        # 1) RunMark dual-digest atomic marker & invalidation reasons
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            h_tree = {"systemprompt.md": "V1", "skills/s1/SKILL.md": "---\ndescription: d\n---\nbody"}
            h_dig = h2_evolution.compute_tree_digest(h_tree)
            i_dig = h2_evolution.compute_inputs_digest({"task": "t1", "limit": 5})
            mark = h2_evolution.RunMark(root / "trial_1" / ".complete.json", h_dig, i_dig)
            self.assertFalse(mark.is_complete())
            self.assertIn("missing", mark.why_not() or "")

            mark.mark_complete(extra={"score_note": "ok"})
            self.assertTrue(mark.is_complete())
            self.assertIsNone(mark.why_not())
            # No temp files left behind
            self.assertEqual([p.name for p in (root / "trial_1").iterdir()], [".complete.json"])

            # Mutated harness or inputs invalidates marker with clear why_not()
            h_dig2 = h2_evolution.compute_tree_digest({**h_tree, "systemprompt.md": "V2"})
            self.assertFalse(mark.is_complete(expected_harness=h_dig2))
            self.assertIn("harness_fingerprint mismatch", mark.why_not(expected_harness=h_dig2) or "")
            i_dig2 = h2_evolution.compute_inputs_digest({"task": "t1", "limit": 6})
            self.assertFalse(mark.is_complete(expected_inputs=i_dig2))
            self.assertIn("inputs_fingerprint mismatch", mark.why_not(expected_inputs=i_dig2) or "")

            # Corrupt marker detected cleanly
            mark.path.write_text("{corrupt", encoding="utf-8")
            self.assertFalse(mark.is_complete())
            self.assertIn("corrupt", mark.why_not() or "")

            # assert_no_leak_paths detects forbidden globs
            leak_dir = root / "sandbox"
            leak_dir.mkdir()
            (leak_dir / "notes.md").write_text("clean", encoding="utf-8")
            h2_evolution.assert_no_leak_paths(leak_dir)
            (leak_dir / "eval_rubric.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(h2_evolution.GraderVerdictLeakError):
                h2_evolution.assert_no_leak_paths(leak_dir)

        # 2) SYSTEM_ARG_MAX spill helper
        small_t = h2_evolution.prepare_cli_prompt_transport("A" * 1000, "usr")
        self.assertFalse(small_t["use_stdin"])
        self.assertEqual(small_t["argv_system_prompt"], "A" * 1000)

        huge_sys = "X" * (h2_evolution.SYSTEM_ARG_MAX + 5)
        big_t = h2_evolution.prepare_cli_prompt_transport(huge_sys, "usr")
        self.assertTrue(big_t["use_stdin"])
        self.assertEqual(big_t["argv_system_prompt"], "")
        self.assertIn(huge_sys, big_t["stdin_payload"])
        self.assertIn("usr", big_t["stdin_payload"])

        # 3) assert_jinja_safe rejects {{, {%, {# including inside skill descriptions
        with self.assertRaises(ValueError):
            h2_evolution.assert_jinja_safe({"skills/s1/SKILL.md": "---\ndescription: uses {# comment #}\n---\nbody"})
        with self.assertRaises(ValueError):
            h2_evolution.SurfaceBudget().validate({
                "systemprompt.md": "Use `s1`.",
                "skills/s1/SKILL.md": "---\ndescription: check {% if x %}\n---\nbody",
            })

        # 4) obs_trunc >= 10_000 floor invariant
        with self.assertRaises(ValueError):
            h2_evolution.validate_obs_trunc(9999)
        with self.assertRaises(ValueError):
            h2_evolution.SurfaceSpec(obs_trunc=5000)
        self.assertEqual(h2_evolution.validate_obs_trunc(10_000), 10_000)

        # 5) Renderer-Truncation Disclosure present in goal_verifier & h2_evolution
        self.assertIn("host-owned", goal_verifier.HOST_TRUNCATION_DISCLOSURE)
        self.assertIn("host-owned", h2_evolution.HOST_TRUNCATION_DISCLOSURE)
        ang = goal_verifier._default_angle_prompt("dag_topology_and_joins", {"milestones": []}, {})
        self.assertIn(goal_verifier.HOST_TRUNCATION_DISCLOSURE, ang)


if __name__ == "__main__":
    unittest.main()
