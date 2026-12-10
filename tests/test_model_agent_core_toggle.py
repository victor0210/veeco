"""Tests for standalone model direct-I/O default vs opt-in Agent Core scheduling."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, agents, code_changes, mcp_hub, native_agent, providers, task_todolist
from workbench.store import Store, claim, confirm, create_candidate, task_action, task_phases


class ModelAgentCoreToggleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")
        providers.clear_runtime_caches()

    def _register_local_provider(self, *, agent_core_default: bool = False) -> str:
        with self.store.tx() as db:
            providers.save_provider(
                db,
                self.store.root,
                {
                    "id": "conn_local",
                    "label": "Local MLX",
                    "protocol": "openai",
                    "base_url": "http://127.0.0.1:8000/v1",
                    "model": "MiniCPM-Test",
                    "key_optional": True,
                    "enabled": True,
                    "worker_enabled": True,
                    "agent_core": agent_core_default,
                },
            )
        return "model:conn_local"

    def test_provider_agent_core_defaults_off_and_supports_task_override(self) -> None:
        runner = self._register_local_provider(agent_core_default=False)
        with self.store.read() as db:
            prov = providers.resolve_active_provider(db, self.store.root, "conn_local")
            self.assertIsNotNone(prov)
            self.assertFalse(bool(prov.get("agent_core")))
            self.assertFalse(providers.is_model_agent_core_enabled(prov, {}))
            self.assertTrue(providers.is_direct_model_agent(db, runner, {}))
            self.assertTrue(providers.is_model_agent_core_enabled(prov, {"agent_core": "on"}))
            self.assertFalse(providers.is_direct_model_agent(db, runner, {"agent_core": "on"}))

        # Enabling on provider flips default, while per-task 'off' still forces direct I/O
        with self.store.tx() as db:
            providers.save_provider(db, self.store.root, {"id": "conn_local", "agent_core": True})
        with self.store.read() as db:
            prov_on = providers.resolve_active_provider(db, self.store.root, "conn_local")
            self.assertTrue(providers.is_model_agent_core_enabled(prov_on, {}))
            self.assertFalse(providers.is_direct_model_agent(db, runner, {}))
            self.assertFalse(providers.is_model_agent_core_enabled(prov_on, {"agent_core": "off"}))
            self.assertTrue(providers.is_direct_model_agent(db, runner, {"agent_core": "off"}))

    def test_direct_model_claim_and_execute_skips_heavy_context_and_clears_stale_todolist(self) -> None:
        runner = self._register_local_provider(agent_core_default=False)
        proj_dir = self.root / "proj"
        proj_dir.mkdir(parents=True)
        (proj_dir / "AGENTS.md").write_text("# Secret Heavy Project Rules\n" * 50, encoding="utf-8")

        with self.store.tx() as db:
            from workbench import line_context
            line_context.save_line_context(
                db,
                {"line": "personal", "root_path": str(proj_dir), "name": "DemoProj", "auto_docs": True},
            )
            cid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "简单问候",
                    "body": "hello",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                },
            )
            confirm(db, [{"id": cid, "version": 1}])
            task_todolist.seed_heuristic_todolist(
                db,
                cid,
                title="简单问候",
                body="hello",
                flow="brief",
                agent="auto",
            )
            self.assertIsNotNone(task_todolist.get_todolist(db, cid))
            rev = db.execute("SELECT revision FROM tasks WHERE id=?", (cid,)).fetchone()["revision"]
            task_action(db, cid, "config", {"agent": runner, "revision": rev})
            self.assertIsNone(task_todolist.get_todolist(db, cid))
            self.assertEqual(task_phases(db, cid, "brief"), ["直接回复"])

            # Even if a stale todolist row persisted in meta before upgrade, claim() clears it
            task_todolist.seed_heuristic_todolist(
                db,
                cid,
                title="旧调度残余",
                body="hello",
                flow="brief",
                agent="auto",
            )
            self.assertIsNotNone(task_todolist.get_todolist(db, cid))
            job = claim(db, {"codex", runner})
            self.assertIsNotNone(job)
            self.assertEqual(job["runner"], runner)
            self.assertIsNone(job["todolist"])
            self.assertIsNone(job["handoff_context"])
            self.assertEqual(job["notes"], [])
            self.assertIsNone(task_todolist.get_todolist(db, cid))
            pctx = job.get("project_context") or {}
            self.assertEqual(pctx.get("root_path"), str(proj_dir.resolve()))
            self.assertNotIn("doc_excerpts", pctx)
            ev_kinds = {
                r["kind"]
                for r in db.execute("SELECT kind FROM events WHERE task=?", (cid,)).fetchall()
            }
            self.assertNotIn("knowledge", ev_kinds)
            self.assertNotIn("memory", ev_kinds)

        with patch.object(code_changes, "capture_before_snapshot") as m_snap, \
             patch.object(mcp_hub, "resolve_servers_for_context") as m_mcp, \
             patch.object(native_agent, "run_direct_model_stage", return_value={"pass": True, "output": "你好！"}) as m_dir:
            ok = agents._execute_claimed_job(self.store, job)
        self.assertTrue(ok)
        m_dir.assert_called_once()
        m_snap.assert_not_called()
        m_mcp.assert_not_called()

    def test_build_direct_messages_extracts_material_dicts_and_runs_cleanly(self) -> None:
        msgs1 = native_agent._build_direct_messages({
            "body": "原始需求",
            "materials": [{"body": "补充问候 hello"}],
        })
        self.assertEqual(len(msgs1), 1)
        self.assertEqual(msgs1[0]["role"], "user")
        self.assertIn("原始需求", msgs1[0]["content"])
        self.assertIn("补充问候 hello", msgs1[0]["content"])
        self.assertNotIn("{'body'", msgs1[0]["content"])

        msgs2 = native_agent._build_direct_messages({
            "body": "第一轮问题",
            "conversation": [
                {"role": "user", "text": "第一轮问题"},
                {"role": "assistant", "text": "第一轮回答"},
            ],
            "materials": [{"body": "hello"}],
        })
        self.assertEqual([m["role"] for m in msgs2], ["user", "assistant", "user"])
        self.assertIn("hello", msgs2[-1]["content"])
        self.assertNotIn("第一轮问题", msgs2[-1]["content"])

        seen_calls: list[dict] = []

        def fake_stream(prov_cfg, messages, **kwargs):
            seen_calls.append({"messages": messages, **kwargs})
            return {"text": "直接回复成功", "usage": {"input_tokens": 5, "output_tokens": 4}}

        with patch.object(native_agent, "stream_provider_turn", side_effect=fake_stream):
            res = native_agent.run_direct_model_stage(
                {"id": "", "phase": "直接回复", "body": "hello"},
                True,
                lambda: True,
                provider_cfg={"id": "conn_local", "label": "Local MLX", "model": "MiniCPM-Test"},
            )
        self.assertTrue(res.get("pass"))
        self.assertEqual(res.get("output"), "直接回复成功")
        self.assertEqual(len(seen_calls), 1)
        self.assertIsNone(seen_calls[0]["tools"])
        self.assertEqual(seen_calls[0]["system_prompt"], "")

    def test_agent_core_chat_turn_direct_vs_toolbox(self) -> None:
        calls: list[dict] = []

        def fake_chat(payload: dict) -> dict:
            calls.append(payload)
            return {"choices": [{"message": {"content": "直接回答"}}]}

        prov_cfg = {"id": "conn_local", "label": "Local MLX", "model": "MiniCPM-Test"}
        txt_direct, traces_direct, cards_direct = agent_core.run_provider_direct_turn(
            self.store,
            "personal",
            "hello",
            [],
            "MiniCPM-Test",
            prov_cfg,
            chat_fn=fake_chat,
            use_agent_core=False,
        )
        self.assertEqual(txt_direct, "直接回答")
        self.assertEqual(traces_direct, [])
        self.assertEqual(cards_direct, [])
        self.assertNotIn("tools", calls[-1])
        self.assertEqual([m["role"] for m in calls[-1]["messages"]], ["user"])

        txt_core, _, _ = agent_core.run_provider_direct_turn(
            self.store,
            "personal",
            "hello",
            [],
            "MiniCPM-Test",
            prov_cfg,
            chat_fn=fake_chat,
            use_agent_core=True,
        )
        self.assertEqual(txt_core, "直接回答")
        self.assertIn("tools", calls[-1])
        self.assertEqual(calls[-1]["messages"][0]["role"], "system")

        # End-to-end chat_turn with default agent_core=False strips seeded briefing assistant message
        pid_runner = self._register_local_provider(agent_core_default=False)
        pid = pid_runner.split(":", 1)[1]
        with self.store.tx() as db:
            tid = agent_core.create_thread(db, line="personal", title="直连对话", store_root=self.store.root)["id"]
        with patch("workbench.providers.call_provider_chat", side_effect=lambda cfg, payload: fake_chat(payload)):
            res = agent_core.chat_turn(self.store, tid, "hello", provider_id=pid, include_state=False)
        self.assertEqual(res["assistant_message"]["content"], "直接回答")
        self.assertNotIn("tools", calls[-1])
        self.assertEqual(calls[-1]["messages"], [{"role": "user", "content": "hello"}])


if __name__ == "__main__":
    unittest.main()
