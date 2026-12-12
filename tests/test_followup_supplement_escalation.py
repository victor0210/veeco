import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import acp_client, agents, line_context, smart_routing, task_todolist
from workbench.store import (
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    finish,
    infer_flow,
    task_action,
    task_phases,
    task_turns,
)


class FollowupSupplementEscalationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo_dir = self.root / "demo-repo"
        self.repo_dir.mkdir(parents=True, exist_ok=True)
        (self.repo_dir / "AGENTS.md").write_text("# Demo Repo Rules\nFollow release checklist.\n", encoding="utf-8")
        self.store = Store(self.root / "runtime")

    def tearDown(self) -> None:
        acp_client._POOL.clear()
        self.tmp.cleanup()

    def test_release_and_deploy_directives_infer_build_without_false_positive_on_advice(self) -> None:
        for text in ("发到线上吧", "发线上", "把 live header 分支发到线上吧", "部署到预发", "正式发版", "合入主干", "回滚线上"):
            with self.subTest(text=text):
                self.assertEqual(infer_flow("", text, agent="antigravity"), "build")
        self.assertNotEqual(infer_flow("", "先别动，只评估发到线上的风险给点建议", agent="antigravity"), "build")
        self.assertEqual(infer_flow("", "线上进展怎么样？", agent="antigravity"), "quick")

    def test_ok_then_inflight_supplement_release_escalates_out_of_lightweight_quick_mode(self) -> None:
        """Reproduces exact screenshot scenario: Round 1 build -> Round 2 'ok' + in-flight supplement '发到线上吧'."""
        with self.store.tx() as db:
            line_context.save_line_context(
                db,
                {"line": "personal", "root_path": str(self.repo_dir), "git_mode": "direct", "auto_docs": True},
            )
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "live功能里为什么在录制过程中的两个页面没有header？把header也要加上",
                    "body": "live功能里为什么在录制过程中的两个页面没有header？把header也要加上，跟任务也保持一致吧",
                    "flow": "auto",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            j_r1 = claim(db, {"antigravity"})
            self.assertEqual(j_r1["id"], tid)
            finish(
                db,
                j_r1,
                {
                    "output": "已补齐录制页顶部 Header 并部署至 dev 环境。",
                    "_session": {
                        "lane": "exec",
                        "runner": "antigravity",
                        "exec_mode": "full",
                        "plan_readonly": False,
                        "work_dir": str(self.repo_dir.resolve()),
                        "session_id": "sid-round1-warm",
                        "resumed": False,
                        "sent_att_ids": [],
                    },
                },
            )
            # Drain review stage if present so Round 1 reaches `done`
            t_mid = db.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
            if t_mid["status"] != "done":
                j_rev = claim(db, {"antigravity"})
                finish(db, j_rev, {"pass": True, "output": "验收通过"})

            # User sends "ok" first in Round 2
            ct = continue_task(db, tid, {"prompt": "ok", "agent": "antigravity", "exec_mode": "full"})
            self.assertEqual(ct["round"], 2)
            j_ok = claim(db, {"antigravity"})
            self.assertEqual(j_ok["id"], tid)
            self.assertEqual(j_ok["flow"], "quick")

            # 7s later while "ok" is running, user sends supplement "发到线上吧"
            rev_ok = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()["revision"]
            res_ctrl = task_action(
                db,
                tid,
                "material",
                {"revision": rev_ok, "body": "发到线上吧", "interrupt": True},
            )
            self.assertTrue(res_ctrl.get("interrupted"))

            crow = db.execute("SELECT title, body, flow, criteria FROM candidates WHERE id=?", (tid,)).fetchone()
            self.assertEqual(crow["flow"], "build")
            self.assertIn("发到线上吧", crow["body"])
            self.assertEqual(crow["criteria"], "附真实构建验证与改动说明")
            self.assertIn("研发与实现", task_phases(db, tid, "build"))
            disp = smart_routing.get_task_dispatch(db, tid)
            self.assertNotEqual(disp["tier"], "L0")
            self.assertIsNotNone(task_todolist.get_todolist(db, tid))

            # UI turn history keeps Round 2 user bubble "ok" separate from material event (no duplicate text)
            turns = task_turns(db, tid)
            r2_users = [tr for tr in turns if tr["round"] == 2 and tr["role"] == "user"]
            self.assertEqual(len(r2_users), 1)
            self.assertEqual(r2_users[0]["text"], "ok")

            # Re-claim Round 2 after interrupt: job carries full project context, materials, and session resume plan
            j_r2 = claim(db, {"antigravity"})
            self.assertEqual(j_r2["id"], tid)
            self.assertEqual(j_r2["flow"], "build")
            self.assertTrue(any("发到线上吧" in str(m.get("body") or "") for m in j_r2["materials"]))
            self.assertTrue(j_r2["session_plan"]["can_resume"])
            self.assertEqual(j_r2["session_plan"]["session_id"], "sid-round1-warm")

        prompt = agents._build_prompt(j_r2, True, False, [])
        self.assertNotIn("若为问候、测试或占位词，用 1–2 句简短确认就绪", prompt)
        self.assertIn("【项目上下文与工作目录】", prompt)
        self.assertIn("【本轮补充说明】", prompt)
        self.assertIn("发到线上吧", prompt)

    def test_quick_flow_with_non_build_supplement_upgrades_to_brief_and_full_prompt(self) -> None:
        with self.store.tx() as db:
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "ok",
                    "body": "ok",
                    "flow": "auto",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            j0 = claim(db, {"antigravity"})
            self.assertEqual(j0["flow"], "quick")

            rev0 = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()["revision"]
            task_action(
                db,
                tid,
                "material",
                {
                    "revision": rev0,
                    "body": "帮我把这套实时翻译双语字幕的产品商业化定价策略整理成一份详细方案说明",
                    "interrupt": True,
                },
            )
            crow = db.execute("SELECT title, body, flow FROM candidates WHERE id=?", (tid,)).fetchone()
            self.assertIn(crow["flow"], ("brief", "research"))
            self.assertNotEqual(crow["title"], "ok")
            j1 = claim(db, {"antigravity"})
            self.assertIn(j1["flow"], ("brief", "research"))

        prompt = agents._build_prompt(j1, True, False, [])
        self.assertNotIn("若为问候、测试或占位词，用 1–2 句简短确认就绪", prompt)
        self.assertIn("商业化定价策略", prompt)

    def test_build_prompt_never_uses_pure_ping_when_job_carries_substantive_materials(self) -> None:
        """Even if a legacy job arrives with flow='quick' and body='ok', substantive materials force full prompt."""
        legacy_job = {
            "id": "legacy_t1",
            "title": "live header",
            "body": "ok",
            "criteria": "",
            "flow": "quick",
            "phase": "直接回复",
            "runner": "antigravity",
            "exec_mode": "full",
            "previous": [],
            "materials": [{"body": "发到线上吧"}],
            "notes": [],
            "shared": [],
            "conversation": [
                {"round": 1, "role": "user", "agent": "antigravity", "exec_mode": "full", "at": 1, "text": "修 header"},
                {"round": 1, "role": "assistant", "agent": "antigravity", "exec_mode": "", "at": 2, "text": "已修好"},
                {"round": 2, "role": "user", "agent": "antigravity", "exec_mode": "full", "at": 3, "text": "ok"},
            ],
            "project_context": {
                "name": "demo",
                "root_path": str(self.repo_dir),
                "path_exists": True,
                "git_mode": "direct",
                "git_branch": "feat/demo",
            },
            "workspace_dir": str(self.root / "ws"),
        }
        self.assertTrue(agents._has_substantive_user_materials(legacy_job))
        prompt = agents._build_prompt(legacy_job, True, False, [])
        self.assertNotIn("若为问候、测试或占位词，用 1–2 句简短确认就绪", prompt)
        self.assertIn("【项目上下文与工作目录】", prompt)
        self.assertIn("【本轮补充说明】", prompt)
        self.assertIn("发到线上吧", prompt)

        captured_acp: dict = {}

        def _fake_acp_turn(**kwargs):
            captured_acp.update(kwargs)
            return {
                "text": "已发起线上发布单",
                "session_id": "sid-main-1",
                "session_resumed": False,
                "acp_warm": True,
                "model": "gemini-4-carbon-high",
            }

        with (
            mock.patch.object(agents.acp_client, "is_agy_acp_enabled", return_value=True),
            mock.patch.object(agents.acp_client, "run_agy_acp_turn", side_effect=_fake_acp_turn),
            mock.patch.object(agents, "subprocess") as mock_sub,
        ):
            mock_sub.Popen = agents._REAL_POPEN
            res = agents.run_agent(legacy_job, lambda: True)
        self.assertEqual(res["output"], "已发起线上发布单")
        self.assertEqual(captured_acp["lane"], "main")
        self.assertFalse(captured_acp["prefer_fast_model"])
        self.assertTrue(captured_acp["keep_session_open"])

    def test_acp_cross_lane_warm_session_affinity_and_empty_avail_models_fallback(self) -> None:
        # 1. Cross-lane warm session affinity: `quick` turn resuming a `main` session reuses warm `main` worker
        w_main = acp_client._AcpWorker("agy", "full-main-1", full_local=True, env={})
        w_main._open_session_id = "sid-warm-main"
        w_main.is_alive = lambda: True  # type: ignore[method-assign]
        w_main.is_expired = lambda: False  # type: ignore[method-assign]

        acp_client._POOL.clear()
        acp_client._POOL[("agy", "full", "main")] = [w_main]
        with acp_client._POOL_COND:
            picked = acp_client._try_claim_worker_locked(
                ("agy", "full", "quick"),
                "agy",
                "full",
                "quick",
                full_local=True,
                env={},
                preferred_session_id="sid-warm-main",
            )
        self.assertIs(picked, w_main)
        picked.lock.release()
        acp_client._POOL.clear()

        # 2. Cold boot when FetchAvailableModels timed out (`availableModels=[]`, `currentModelId=""`):
        #    run_agy_acp_turn still calls `session/set_model` so `plan model not specified` never triggers.
        fake_agy = self.root / "fake_agy_empty_models.py"
        fake_agy.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "cur_model = ''\n"
            "for raw in sys.stdin:\n"
            "    line = raw.strip()\n"
            "    if not line:\n"
            "        continue\n"
            "    msg = json.loads(line)\n"
            "    mid = msg.get('id')\n"
            "    m = msg.get('method')\n"
            "    p = msg.get('params') or {}\n"
            "    if m == 'initialize':\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':mid,'result':{'protocolVersion':1,'agentInfo':{'name':'fake','version':'1.0'}}}) + '\\n')\n"
            "    elif m == 'session/new':\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':mid,'result':{'sessionId':'s-cold-1','models':{'currentModelId':'','availableModels':[]}}}) + '\\n')\n"
            "    elif m == 'session/set_model':\n"
            "        cur_model = p.get('modelId') or ''\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':mid,'result':{}}) + '\\n')\n"
            "    elif m == 'session/set_config_option':\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':mid,'result':{}}) + '\\n')\n"
            "    elif m == 'session/close':\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':mid,'result':{}}) + '\\n')\n"
            "    elif m == 'session/prompt':\n"
            "        if not cur_model:\n"
            "            txt = '⚠ failed to construct executor: plan model not specified; you must specify a valid model'\n"
            "        else:\n"
            "            txt = f'OK MODEL={cur_model}'\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','method':'session/update','params':{'sessionId':'s-cold-1','update':{'sessionUpdate':'agent_message_chunk','content':{'type':'text','text':txt}}}}) + '\\n')\n"
            "        sys.stdout.write(json.dumps({'jsonrpc':'2.0','id':mid,'result':{'stopReason':'end_turn'}}) + '\\n')\n"
            "    sys.stdout.flush()\n",
            encoding="utf-8",
        )
        fake_agy.chmod(0o755)
        res_cold = acp_client.run_agy_acp_turn(
            agy_bin=str(fake_agy),
            tid="t_cold_empty",
            prompt="deploy now",
            work_dir=str(self.repo_dir),
            full_local=True,
            env=dict(os.environ),
            model="gemini-4-carbon-high",
            effort="high",
        )
        self.assertEqual(res_cold["text"], "OK MODEL=gemini-4-carbon-high")
        self.assertEqual(res_cold["model"], "gemini-4-carbon-high")
        cold_workers = [w for bucket in acp_client._POOL.values() for w in bucket]
        self.assertTrue(cold_workers and all(w._mcp_booted for w in cold_workers))
        for w in cold_workers:
            w.close()
            self.assertFalse(w._mcp_booted)


if __name__ == "__main__":
    unittest.main()
