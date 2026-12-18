"""Tests for approval-mode-driven auto-start (`turbo` | `sandbox` | `review`)."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import (
    agent_core,
    agents,
    bot_hub,
    composer_models,
    harness,
    line_context,
    line_routing,
    session_scope,
    store as store_mod,
    task_recall,
    turn_grant,
)
from workbench.store import Problem, Store


class ApprovalModeAutoStartTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": home, "CODEX_HOME": home, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(
            patch.object(
                agent_core,
                "agent_status",
                return_value={
                    "configured_mode": "auto",
                    "preferred_runtime": "local-deterministic",
                    "has_enabled_agent": True,
                    "default_model": "demo",
                },
            )
        )
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.store = Store(home)
        with self.store.tx() as db:
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            for lid, name in (("l_veeco", "veeco"), ("l_beta", "beta")):
                db.execute("INSERT INTO lines(id,name) VALUES(?,?)", (lid, name))
                d = Path(home) / lid
                d.mkdir()
                line_context.save_line_context(db, {"line": lid, "root_path": str(d)})
                composer_models.save_project(db, lid, "execute", {"agent": "codex", "params": {"model": f"{name}-m"}})
            composer_models.save_project(db, "personal", "execute", {"agent": "codex", "params": {"model": "p-m"}})

    def _send(self, text, *responses, line="", approval_mode=None, allowed_lines=None, cli_agent="codex"):
        queue = list(responses)

        def run(**_kw):
            self.assertTrue(queue, "unexpected extra LLM call")
            item = queue.pop(0)
            return json.dumps(item, ensure_ascii=False) if isinstance(item, dict) else item

        res = agent_core.chat_turn(
            self.store,
            self.thread,
            text,
            line_override=line,
            page_context="bot",
            cli_agent=cli_agent,
            remember_selection=False,
            include_state=False,
            approval_mode=approval_mode,
            allowed_lines=allowed_lines,
            cli_qa_runner_fn=run,
        )
        self.assertEqual(queue, [])
        return res["assistant_message"]

    def test_bot_hub_config_defaults_compat_and_precedence(self):
        with self.store.tx() as db:
            cfg = bot_hub.get_config(db)
            self.assertEqual(cfg["approval_mode"], "turbo")
            self.assertTrue(cfg["auto_start_low_risk"])
            self.assertTrue(cfg["auto_start_feedback"])

            # Legacy saved config without approval_mode
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (bot_hub.BOT_CONFIG_KEY, json.dumps({"auto_start_low_risk": False})))
            cfg = bot_hub.get_config(db)
            self.assertEqual(cfg["approval_mode"], "review")
            self.assertFalse(cfg["auto_start_low_risk"])
            self.assertTrue(cfg["auto_start_feedback"])

            # Set sandbox and ensure unrelated update preserves sandbox
            cfg = bot_hub.update_config(db, {"approval_mode": "sandbox"})
            self.assertEqual(cfg["approval_mode"], "sandbox")
            self.assertTrue(cfg["auto_start_low_risk"])
            self.assertTrue(cfg["auto_start_feedback"])
            cfg = bot_hub.update_config(db, {"fast_text": False})
            self.assertEqual(cfg["approval_mode"], "sandbox")
            self.assertFalse(cfg["fast_text"])

            # Legacy auto_start_low_risk=True preserves sandbox
            cfg = bot_hub.update_config(db, {"auto_start_low_risk": True})
            self.assertEqual(cfg["approval_mode"], "sandbox")

            # Legacy auto_start_low_risk=False switches to review without altering auto_start_feedback
            bot_hub.update_config(db, {"auto_start_feedback": True})
            cfg = bot_hub.update_config(db, {"auto_start_low_risk": False})
            self.assertEqual(cfg["approval_mode"], "review")
            self.assertTrue(cfg["auto_start_feedback"])

            # Explicit approval_mode wins over legacy fields in the same patch
            cfg = bot_hub.update_config(db, {"auto_start_low_risk": False, "approval_mode": "turbo"})
            self.assertEqual(cfg["approval_mode"], "turbo")
            self.assertTrue(cfg["auto_start_low_risk"])
            self.assertTrue(cfg["auto_start_feedback"])

            # Invalid mode rejected
            with self.assertRaises(Problem):
                bot_hub.update_config(db, {"approval_mode": "invalid"})

    def test_turbo_autostarts_all_resolved_projects_including_personal_and_high_risk(self):
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_feedback": False})
        with patch.object(agents, "wake_workers") as wake:
            for text, decision, line in [
                (
                    "在 veeco 做一次大规模跨模块重构并发布生产",
                    {"intent": "execute", "request": "在 veeco 做一次大规模跨模块重构并发布生产", "summary": "跨模块重构", "flow": "build", "project": "veeco", "impact": "review", "auto_start": False},
                    "l_veeco",
                ),
                (
                    "veeco 侧边栏太挤了",
                    {"intent": "prepare", "request": "veeco 侧边栏太挤了", "summary": "调整侧边栏", "flow": "build", "project": "veeco", "impact": "review", "auto_start": False},
                    "l_veeco",
                ),
                (
                    "整理今天的工作待办",
                    {"intent": "execute", "request": "整理今天的工作待办", "summary": "整理待办", "flow": "brief", "project": "个人工作", "auto_start": False},
                    "personal",
                ),
                (
                    "删除 veeco 的 old.tmp",
                    {"intent": "execute", "request": "删除 veeco 的 old.tmp", "summary": "删除 old.tmp", "flow": "build", "project": "veeco", "auto_start": False, "authorization": {"action": "删除", "object": "old.tmp"}},
                    "l_veeco",
                ),
            ]:
                with self.subTest(text=text):
                    msg = self._send(text, decision, line=line)
                    self.assertEqual(msg["cards"][0]["kind"], "task")
                    tid = msg["cards"][0]["id"]
                    with self.store.read() as db:
                        self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + tid,)).fetchone())
            self.assertEqual(wake.call_count, 4)

    def test_turbo_respects_explicit_draft_only_private_local_and_allowed_lines(self):
        with patch.object(agents, "wake_workers") as wake:
            m_hold = self._send(
                "先帮我在 veeco 起草一个任务，暂不启动",
                {"intent": "execute", "request": "先帮我在 veeco 起草一个任务，暂不启动", "summary": "起草", "flow": "build", "project": "veeco", "draft_only": True, "auto_start": True},
                line="l_veeco",
            )
            self.assertEqual(m_hold["cards"][0]["kind"], "candidate")

            m_priv = self._send(
                "私密记录一下 veeco 备注",
                {"intent": "execute", "request": "私密记录一下 veeco 备注", "summary": "备注", "flow": "brief", "project": "veeco", "private": True, "auto_start": True},
                line="l_veeco",
            )
            self.assertFalse(any(c["kind"] == "task" for c in m_priv["cards"]))

            m_local = self._send(
                "归档这句话到 veeco",
                {"intent": "execute", "request": "归档这句话到 veeco", "summary": "归档", "flow": "brief", "project": "veeco", "auto_start": True},
                line="l_veeco",
                cli_agent="local",
            )
            self.assertFalse(any(c["kind"] == "task" for c in m_local["cards"]))

            m_scoped = self._send(
                "微调 veeco 按钮",
                {"intent": "execute", "request": "微调 veeco 按钮", "summary": "微调", "flow": "build", "project": "veeco", "auto_start": True},
                line="l_veeco",
                allowed_lines=["l_veeco"],
            )
            self.assertEqual(m_scoped["cards"][0]["kind"], "candidate")
            wake.assert_not_called()

    def test_sandbox_autostarts_with_sandbox_mode_and_no_turn_grant_deadlock(self):
        with patch.object(agents, "wake_workers") as wake:
            # Preparing intent should NOT overwrite sandbox feedback_scope
            msg = self._send(
                "看看 veeco 的部署配置有没有问题",
                {"intent": "prepare", "request": "看看 veeco 的部署配置有没有问题", "summary": "检查部署配置", "flow": "build", "project": "veeco", "impact": "review", "auto_start": False, "authorization": {"action": "看看", "object": "部署配置"}},
                line="l_veeco",
                approval_mode="sandbox",
            )
            self.assertEqual(msg["cards"][0]["kind"], "task")
            tid = msg["cards"][0]["id"]
            wake.assert_called_once()
            with self.store.tx() as db:
                self.assertEqual(db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + tid,)).fetchone()[0], "sandbox")
                self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + tid,)).fetchone())
                job = store_mod.claim(db, ["codex"])
                self.assertEqual(job["id"], tid)
                self.assertEqual(job["exec_mode"], "sandbox")

            # Draft-only in sandbox still persists task_mode='sandbox'
            m_hold = self._send(
                "先起草只读检查 veeco",
                {"intent": "execute", "request": "先起草只读检查 veeco", "summary": "只读检查", "flow": "research", "project": "veeco", "draft_only": True},
                line="l_veeco",
                approval_mode="sandbox",
            )
            self.assertEqual(m_hold["cards"][0]["kind"], "candidate")
            cid = m_hold["cards"][0]["id"]
            with self.store.read() as db:
                self.assertEqual(db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + cid,)).fetchone()[0], "sandbox")

    def test_review_mode_holds_all_and_cold_start_reads_db(self):
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
        with patch.object(agents, "wake_workers") as wake:
            # approval_mode=None reads DB -> review
            m_db = self._send(
                "微调 veeco 边距",
                {"intent": "execute", "request": "微调 veeco 边距", "summary": "微调边距", "flow": "build", "project": "veeco", "auto_start": True},
                line="l_veeco",
                approval_mode=None,
            )
            self.assertEqual(m_db["cards"][0]["kind"], "candidate")
            wake.assert_not_called()

            # Explicit snapshot overrides DB for that turn
            m_snap = self._send(
                "微调 veeco 字体",
                {"intent": "execute", "request": "微调 veeco 字体", "summary": "微调字体", "flow": "build", "project": "veeco", "auto_start": True},
                line="l_veeco",
                approval_mode="turbo",
            )
            self.assertEqual(m_snap["cards"][0]["kind"], "task")
            wake.assert_called_once()

    def test_sandbox_blocks_task_recall_continuation_into_full_task(self):
        with self.store.tx() as db:
            cid = store_mod.create_candidate(db, {"line": "l_veeco", "title": "Full task", "body": "do work", "flow": "build", "agent": "codex"})
            store_mod.confirm(db, [{"id": cid, "version": 1}])
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + cid, "full"))
            task_row = db.execute("SELECT revision FROM tasks WHERE id=?", (cid,)).fetchone()
            cont = task_recall.Continuation(cid, "l_veeco", task_row["revision"], "fp", "master", "queued")
            locked = {"id": cid, "line": "l_veeco", "title": "Full task", "revision": task_row["revision"], "status": "queued"}

        with (
            patch.object(harness, "turn", return_value=(cont, [], "codex", "demo")),
            patch.object(agent_core, "_locked_task", return_value=locked),
            patch.object(task_recall, "current", return_value=True),
            patch.object(agent_core, "_continue_locked_task") as cont_fn,
        ):
            res = agent_core.chat_turn(
                self.store,
                self.thread,
                "顺便改一下",
                line_override="l_veeco",
                page_context="bot",
                cli_agent="codex",
                approval_mode="sandbox",
                include_state=False,
            )
            self.assertIn("没有追加指令", res["assistant_message"]["content"])
            cont_fn.assert_not_called()

    def test_session_scope_clamps_approval_mode_when_no_host_exec(self):
        sinfo = {"access_scope": "lines", "allowed_lines": ["l_veeco"], "allow_host_exec": False}
        payload = {"line": "l_veeco", "message": "hi", "approval_mode": "turbo"}
        with self.store.read() as db:
            session_scope.enforce_scoped_endpoint_access(db, "/api/agent/chat", "POST", payload, sinfo)
        self.assertEqual(payload["approval_mode"], "sandbox")
        self.assertEqual(payload["exec_mode"], "sandbox")

        payload_rev = {"line": "l_veeco", "message": "hi", "approval_mode": "REVIEW"}
        with self.store.read() as db:
            session_scope.enforce_scoped_endpoint_access(db, "/api/agent/chat", "POST", payload_rev, sinfo)
        self.assertEqual(payload_rev["approval_mode"], "REVIEW")

    def test_draft_project_select_autostarts_under_turbo_and_holds_under_review(self):
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "l_veeco", "routing_brief": "视频翻译与工作台任务管理"})
            line_context.save_line_context(db, {"line": "l_beta", "routing_brief": "视频翻译与工作台任务管理"})
        with patch.object(agents, "wake_workers") as wake:
            m_ask = self._send(
                "修一下翻译页面",
                {"intent": "execute", "request": "修一下翻译页面", "summary": "修一下翻译页面", "flow": "build", "auto_start": False},
                approval_mode="turbo",
            )
            self.assertEqual(m_ask["cards"][0]["kind"], "draft_project")
            self.assertFalse(m_ask["cards"][0].get("draft_only"))
            m_go = self._send(
                "veeco",
                {"intent": "select", "request": "veeco", "project": "veeco"},
                approval_mode="turbo",
            )
            self.assertEqual(m_go["cards"][0]["kind"], "task")
            wake.assert_called_once()

            # Same round-trip under review stays candidate
            m_ask2 = self._send(
                "修一下导出页面",
                {"intent": "execute", "request": "修一下导出页面", "summary": "修一下导出页面", "flow": "build", "auto_start": True},
                approval_mode="review",
            )
            self.assertEqual(m_ask2["cards"][0]["kind"], "draft_project")
            m_hold = self._send(
                "veeco",
                {"intent": "select", "request": "veeco", "project": "veeco"},
                approval_mode="review",
            )
            self.assertEqual(m_hold["cards"][0]["kind"], "candidate")
            wake.assert_called_once()


class ApprovalModeServerClampTests(unittest.TestCase):
    def test_server_chat_clamps_full_scope_without_host_exec(self):
        from http.server import ThreadingHTTPServer
        import threading
        import urllib.request
        from workbench import server as server_mod
        from workbench.store import digest, now

        with tempfile.TemporaryDirectory() as home:
            store = Store(home)
            tok = "tok-no-exec"
            with store.tx() as db:
                thread = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]
                ts_now = now()
                db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(tok), ts_now + 3600, "dev-no-exec", "受限全量"))
                db.execute(
                    """INSERT OR REPLACE INTO session_meta(
                         token, peer_device_id, client_kind, platform, access_scope,
                         allowed_lines_json, allow_host_exec, created_at, last_seen_at
                       ) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (digest(tok), "", "web", "web", "full", "[]", 0, ts_now, ts_now),
                )
                bot_hub.update_config(db, {"approval_mode": "turbo"})

            seen_modes = []

            def spy_chat(*_args, **kwargs):
                seen_modes.append(kwargs.get("approval_mode"))
                return {
                    "thread": {"id": thread, "messages": []},
                    "user_message": {"id": "u1"},
                    "assistant_message": {"id": "a1", "content": "ok", "cards": []},
                }

            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_mod.handler(store, secure=False, local_desktop=False))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with patch.object(agent_core, "chat_turn", side_effect=spy_chat):
                    for body in (
                        {"thread_id": thread, "page_context": "bot", "message": "hi", "approval_mode": "turbo"},
                        {"thread_id": thread, "page_context": "bot", "message": "hi"},
                        {"thread_id": thread, "page_context": "bot", "message": "hi", "approval_mode": "review"},
                    ):
                        req = urllib.request.Request(
                            f"http://127.0.0.1:{port}/api/agent/chat",
                            data=json.dumps(body).encode("utf-8"),
                            headers={"Content-Type": "application/json", "Cookie": f"apliot={tok}"},
                            method="POST",
                        )
                        with urllib.request.urlopen(req, timeout=5) as resp:
                            self.assertEqual(resp.status, 200)
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertEqual(seen_modes, ["sandbox", "sandbox", "review"])


if __name__ == "__main__":
    unittest.main()
