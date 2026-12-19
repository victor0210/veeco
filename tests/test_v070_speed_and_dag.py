"""Unit tests for Veeco v0.7.0 Phase 1: speed, concurrency, DAG worktrees, failover, and scheduling."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from workbench import (
    agent_quota,
    goal_worktrees,
    goals_plans,
    intent_memory,
    native_agent,
    providers,
    relay_push,
    schedules,
    smart_routing,
)
from workbench.store import Store, claim, confirm, create_candidate, finish, now


class TestV070SpeedAndDag(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="veeco-v070-p1-")
        self.root = Path(self._tmp.name)
        self.store = Store(self.root / "data")
        with agent_quota._COOLDOWN_LOCK:
            agent_quota._COOLDOWN_MEM.clear()

    def tearDown(self) -> None:
        relay_push.flush_all_coalesced_pushes()
        with agent_quota._COOLDOWN_LOCK:
            agent_quota._COOLDOWN_MEM.clear()
        self._tmp.cleanup()

    def test_anthropic_cache_control_idempotent_and_safe(self) -> None:
        req = {
            "system": "System instructions",
            "tools": [{"name": "read_file", "input_schema": {"type": "object"}}],
            "messages": [
                {"role": "user", "content": "msg 1"},
                {"role": "assistant", "content": "reply 1"},
                {"role": "user", "content": [{"type": "text", "text": ""}, {"type": "text", "text": "msg 2"}]},
            ],
        }
        providers.apply_anthropic_cache_control(req, cache_messages=True)
        providers.apply_anthropic_cache_control(req, cache_messages=True)
        self.assertIsInstance(req["system"], list)
        self.assertEqual(req["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(req["tools"][-1]["cache_control"], {"type": "ephemeral"})
        # Empty text block must not get cache_control (Anthropic 400 hazard)
        self.assertNotIn("cache_control", req["messages"][-1]["content"][0])
        self.assertEqual(req["messages"][-1]["content"][1]["cache_control"], {"type": "ephemeral"})
        total_bp = 0
        for b in req["system"]:
            if b.get("cache_control"):
                total_bp += 1
        for t in req["tools"]:
            if t.get("cache_control"):
                total_bp += 1
        for m in req["messages"]:
            c = m.get("content")
            if isinstance(c, list):
                total_bp += sum(1 for b in c if isinstance(b, dict) and b.get("cache_control"))
        self.assertLessEqual(total_bp, 4)
        # P2 #5 regression: rolling across 6 subsequent user turns keeps <= 4 total breakpoints
        for k in range(3, 9):
            req["messages"].append({"role": "assistant", "content": f"reply {k}"})
            req["messages"].append({"role": "user", "content": f"msg {k}"})
            providers.apply_anthropic_cache_control(req, cache_messages=True)
        bp_after = sum(1 for b in req["system"] if b.get("cache_control"))
        bp_after += sum(1 for t in req["tools"] if t.get("cache_control"))
        for m in req["messages"]:
            c = m.get("content")
            if isinstance(c, list):
                bp_after += sum(1 for b in c if isinstance(b, dict) and b.get("cache_control"))
        self.assertLessEqual(bp_after, 4)

    def test_head_tail_truncation_and_inplace_tool_folding(self) -> None:
        body = "HEAD_MARK_" + ("x" * 900) + "_TAIL_MARK"
        out = native_agent._truncate_text(body, 300)
        self.assertIn("HEAD_MARK_", out)
        self.assertIn("_TAIL_MARK", out)
        self.assertIn("中间省略", out)

        msgs = [{"role": "user", "content": "go"}]
        for i in range(6):
            msgs.append({"role": "assistant", "tool_calls": [{"id": f"tc-{i}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]})
            msgs.append({"role": "tool", "tool_call_id": f"tc-{i}", "name": "read_file", "content": f"RESULT_{i}_" + ("a" * 15000)})
        folded = native_agent._fold_old_tool_results_inplace(msgs, char_budget=60000, keep_recent=4)
        self.assertGreater(folded, 0)
        tool_msgs = [m for m in msgs if m.get("role") == "tool"]
        self.assertEqual([m["tool_call_id"] for m in tool_msgs], [f"tc-{i}" for i in range(6)])
        self.assertIn("早期工具结果已折叠", tool_msgs[0]["content"])
        self.assertIn("早期工具结果已折叠", tool_msgs[1]["content"])
        self.assertIn("RESULT_5_", tool_msgs[5]["content"])

    def test_cooldown_zero_like_and_smart_routing_penalty(self) -> None:
        with self.store.tx() as db:
            agent_quota.record_engine_cooldown(db, "claude", seconds=120, reason="429 rate_limit")
            # P0 #1 regression: clearing in-memory cache must still reload cooldown cleanly from SQLite meta
            with agent_quota._COOLDOWN_LOCK:
                agent_quota._COOLDOWN_MEM.clear()
            self.assertTrue(agent_quota.is_engine_cooled_down(db, "claude"))
            plan = db.execute("EXPLAIN QUERY PLAN SELECT key, value FROM meta WHERE key >= ? AND key < ?", ("runner_cooldown:", "runner_cooldown;")).fetchall()
            plan_txt = " ".join(str(r[3]) for r in plan)
            self.assertNotIn("SCAN meta", plan_txt)
            self.assertTrue(agent_quota.is_engine_cooled_down(db, "claude"))
            self.assertFalse(agent_quota.is_engine_cooled_down(db, "codex"))
            # Healthy alternative should beat cooled-down engine even when normally competitive
            route = smart_routing.resolve_route(
                db,
                text="写一个 Python 单元测试并验证",
                flow="build",
                stage=0,
                stage_kind="exec",
                line="personal",
                pool={"claude", "codex"},
            )
            self.assertEqual(route["agent"], "codex")
            agent_quota.clear_engine_cooldown(db, "claude")
            self.assertFalse(agent_quota.is_engine_cooled_down(db, "claude"))

    def test_store_failover_caps_and_guards_computer_use(self) -> None:
        self.assertTrue(store_mod_has_failover("HTTP 429 rate_limit exceeded"))
        self.assertTrue(store_mod_has_failover("insufficient_quota"))
        self.assertFalse(store_mod_has_failover("AssertionError: test failed"))

        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {"line": "personal", "title": "Failover task", "body": "do work", "flow": "build", "agent": "auto", "reviewer": "auto"},
            )
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"claude", "codex", "antigravity"})
            self.assertIsNotNone(job)
            first_runner = job["runner"]
            finish(db, job, error="HTTP 429 rate_limit exceeded")
            t = db.execute("SELECT status FROM tasks WHERE id=?", (cid,)).fetchone()
            self.assertEqual(t["status"], "queued")
            ov = db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{cid}:0",)).fetchone()
            self.assertIsNotNone(ov)
            self.assertNotEqual(ov["value"], first_runner)
            # Next claim honors override (advance past 1s wake jitter)
            db.execute("UPDATE tasks SET wake=0 WHERE id=?", (cid,))
            job2 = claim(db, {"claude", "codex", "antigravity"})
            self.assertIsNotNone(job2)
            self.assertEqual(job2["runner"], ov["value"])
            # 2nd failover allowed
            finish(db, job2, error="overloaded_error")
            t2 = db.execute("SELECT status FROM tasks WHERE id=?", (cid,)).fetchone()
            self.assertEqual(t2["status"], "queued")
            # 3rd failover exceeds MAX_STAGE_FAILOVERS=2 -> does not ping-pong forever
            db.execute("UPDATE tasks SET wake=0 WHERE id=?", (cid,))
            job3 = claim(db, {"claude", "codex", "antigravity"})
            self.assertIsNotNone(job3)
            finish(db, job3, error="429 too many requests")
            cnt_row = db.execute("SELECT value FROM meta WHERE key=?", (f"task_failover_count:{cid}:0",)).fetchone()
            self.assertIsNotNone(cnt_row)
            self.assertEqual(int(cnt_row["value"]), 2)

            # Explicitly pinned runner on transient 429 (default executor_fallback="auto") keeps exponential backoff
            cid_pin = create_candidate(
                db,
                {"line": "personal", "title": "Pinned 429 task", "body": "do work", "flow": "quick", "agent": "codex", "reviewer": "auto"},
            )
            confirm(db, [{"id": cid_pin, "version": 1}])
            jp = claim(db, {"codex", "claude"})
            self.assertIsNotNone(jp)
            self.assertEqual(jp["runner"], "codex")
            t_before = now()
            finish(db, jp, error="HTTP 429")
            tp = db.execute("SELECT status, wake FROM tasks WHERE id=?", (cid_pin,)).fetchone()
            self.assertEqual(tp["status"], "queued")
            self.assertGreaterEqual(tp["wake"], t_before + 10)
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{cid_pin}:0",)).fetchone())
            # Same pinned task on hard quota exhaustion DOES fail over
            db.execute("UPDATE tasks SET wake=0 WHERE id=?", (cid_pin,))
            jp2 = claim(db, {"codex", "claude"})
            finish(db, jp2, error="insufficient_quota")
            ovp = db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{cid_pin}:0",)).fetchone()
            self.assertIsNotNone(ovp)
            self.assertEqual(ovp["value"], "claude")

    def test_goal_worktrees_clean_merge_and_conflict_patch(self) -> None:
        repo = self.root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
        (repo / "a.txt").write_text("base\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

        wt1 = goal_worktrees.prepare_milestone_worktree(repo, "g1", "n1")
        wt2 = goal_worktrees.prepare_milestone_worktree(repo, "g1", "n2")
        self.assertTrue(wt1 and wt1["ok"])
        self.assertTrue(wt2 and wt2["ok"])
        # Non-conflicting edit in wt1 merges cleanly
        (Path(wt1["worktree"]) / "b.txt").write_text("from n1\n", encoding="utf-8")
        r1 = goal_worktrees.reconcile_milestone_worktree(repo, Path(wt1["worktree"]), wt1["branch"])
        self.assertTrue(r1["ok"])
        self.assertTrue(r1["merged"])
        self.assertEqual((repo / "b.txt").read_text(encoding="utf-8"), "from n1\n")

        # Conflicting edit in wt2 vs main aborts cleanly and exports patch
        (repo / "a.txt").write_text("main edit\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "main change"], check=True, capture_output=True)
        (Path(wt2["worktree"]) / "a.txt").write_text("wt2 edit\n", encoding="utf-8")
        r2 = goal_worktrees.reconcile_milestone_worktree(repo, Path(wt2["worktree"]), wt2["branch"])
        self.assertFalse(r2["ok"])
        self.assertTrue(r2["conflict"])
        self.assertTrue(r2["patch_path"] and Path(r2["patch_path"]).is_file())
        self.assertEqual((repo / "a.txt").read_text(encoding="utf-8"), "main edit\n")

    def test_goal_dag_parallel_fanout_respects_budget_and_active_slots(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT INTO goals(id, line, title, metric, due) VALUES('g_par','personal','Parallel Goal','','')")
            milestones = [
                {"id": "m0", "title": "Root", "body": "root", "status": "done", "enabled": True, "deps": [], "owner_type": "agent"},
                {"id": "m1", "title": "Branch 1", "body": "b1", "status": "pending", "enabled": True, "deps": ["m0"], "owner_type": "agent"},
                {"id": "m2", "title": "Branch 2", "body": "b2", "status": "pending", "enabled": True, "deps": ["m0"], "owner_type": "agent"},
                {"id": "m3", "title": "Branch 3", "body": "b3", "status": "pending", "enabled": True, "deps": ["m0"], "owner_type": "agent"},
            ]
            db.execute(
                """INSERT INTO goal_specs(goal, autonomy, status, milestones_json, budget_json, created, updated)
                   VALUES('g_par','auto','active',?,?,1,1)""",
                (json.dumps(milestones), json.dumps({"max_parallel_milestones": 2, "worktree_isolation": True})),
            )
            res = goals_plans._advance_goal_after_node_done(db, "g_par", prev_task_id="", prev_excerpt="")
            self.assertEqual(len(res.get("dispatched_task_ids") or []), 2)
            # Verify isolation markers include node_id
            for dtid in res["dispatched_task_ids"]:
                iso = db.execute("SELECT value FROM meta WHERE key=?", (f"goal_wt_isolate:{dtid}",)).fetchone()
                self.assertIsNotNone(iso)
                obj = json.loads(iso["value"])
                self.assertIn(obj.get("node_id"), ("m1", "m2", "m3"))
            # Second advance sees 2 active tasks -> 0 new dispatched
            res2 = goals_plans._advance_goal_after_node_done(db, "g_par", prev_task_id="", prev_excerpt="")
            self.assertEqual(len(res2.get("dispatched_task_ids") or []), 0)

    def test_relay_push_coalescing(self) -> None:
        sent: list[dict] = []

        def fake_post(url, body):
            sent.append({"url": url, "body": body})
            return {"ok": True}

        cfg = {"enabled": True, "push_webhook_url": "https://example.invalid/hook", "push_events": ["blocked", "takeover"]}
        r1 = relay_push.enqueue_coalesced_push(cfg, event_kind="blocked", title="Task A", task_id="t1", line_id="personal", post_fn=fake_post, window_sec=10.0)
        r2 = relay_push.enqueue_coalesced_push(cfg, event_kind="takeover", title="Task B", task_id="t2", line_id="personal", post_fn=fake_post, window_sec=10.0)
        self.assertTrue(r1["queued"])
        self.assertEqual(r2["coalesced_count"], 2)
        self.assertEqual(len(sent), 0)
        relay_push.flush_all_coalesced_pushes()
        self.assertEqual(len(sent), 1)
        self.assertIn("2 项任务待你拍板", json.dumps(sent[0]["body"], ensure_ascii=False))

    def test_schedules_misfire_skip_and_three_strike_autopause(self) -> None:
        cur_ts = now()
        with self.store.tx() as db:
            db.execute(
                """INSERT INTO schedules(
                     id, line, title, instructions, repeat_kind, time_of_day, status,
                     next_run_at, misfire_grace_sec, consecutive_failures, max_consecutive_failures,
                     request_key, version, created, updated
                   ) VALUES('s_miss','personal','Miss','check','daily','09:00','active',?,60,0,3,'rk1',1,?,?)""",
                (cur_ts - 300, cur_ts - 500, cur_ts - 500),
            )
            db.execute(
                """INSERT INTO schedules(
                     id, line, title, instructions, repeat_kind, time_of_day, status,
                     next_run_at, misfire_grace_sec, consecutive_failures, max_consecutive_failures,
                     session_kind, session_id, request_key, version, created, updated
                   ) VALUES('s_fail','personal','Broken','run','daily','09:00','active',?,3600,0,3,'workflow','missing_wf','rk2',1,?,?)""",
                (cur_ts - 5, cur_ts - 10, cur_ts - 10),
            )
        triggered = schedules.tick_due(self.store, now_ts=cur_ts)
        self.assertEqual(triggered, 0)
        with self.store.read() as db:
            miss = db.execute("SELECT next_run_at, last_error, status FROM schedules WHERE id='s_miss'").fetchone()
            self.assertEqual(miss["status"], "active")
            self.assertGreater(miss["next_run_at"], cur_ts)
            self.assertIn("跳过逾期", miss["last_error"])

        # Drive 2nd and 3rd consecutive failure -> auto-pause
        for offset in (61, 122):
            schedules.tick_due(self.store, now_ts=cur_ts + offset)
        with self.store.read() as db:
            sf = db.execute("SELECT status, consecutive_failures, last_error FROM schedules WHERE id='s_fail'").fetchone()
            self.assertEqual(sf["status"], "paused")
            self.assertEqual(sf["consecutive_failures"], 3)
            self.assertIn("自动暂停", sf["last_error"])

    def test_intent_memory_async_reflect_waits_cleanly(self) -> None:
        from types import SimpleNamespace

        fake_session = SimpleNamespace(
            audit={"memory": None, "intent": "chat", "feedback_signal": ""},
            store=self.store,
            calls=0,
            MAX_CALLS=2,
            runner=None,
            engine="auto",
            params={},
            has_media=False,
        )
        ok = intent_memory.schedule_reflect_async(fake_session, None, "hi", [], lambda *a, **k: {})
        intent_memory.wait_pending_reflections(timeout=2.0)
        self.assertFalse(ok)


def store_mod_has_failover(msg: str) -> bool:
    from workbench import store as st
    return st.is_failover_eligible_error(msg)


if __name__ == "__main__":
    unittest.main()
