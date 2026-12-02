import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from workbench import goals_plans, task_todolist
from workbench.server import handler
from workbench.store import (
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    delete_item,
    digest,
    finish,
    now,
)


class TaskTodolistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "data")

    def test_heuristic_seeding_routing_only_and_lifecycle_progression(self):
        with self.store.tx() as db:
            # 1. Auto routing (non-archive) seeds todolist immediately on confirm
            cid_auto = create_candidate(
                db,
                dict(
                    line="personal",
                    title="排查登录接口并补单测",
                    body="帮我定位登录接口报错并补齐单元测试",
                    flow="build",
                    agent="auto",
                    reviewer="auto",
                ),
            )
            confirm(db, [dict(id=cid_auto, version=1)])
            todo = task_todolist.get_todolist(db, cid_auto)
            self.assertIsNotNone(todo)
            self.assertEqual(todo["source"], "heuristic")
            self.assertEqual(todo["items"][0]["status"], "in_progress")
            self.assertTrue(any(it["status"] == "pending" for it in todo["items"][1:]))

            # 2. Direct agent must NOT create a routing todolist
            cid_direct = create_candidate(
                db,
                dict(
                    line="personal",
                    title="直连 Codex 改样式",
                    body="调整按钮样式",
                    flow="build",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=cid_direct, version=1)])
            self.assertIsNone(task_todolist.get_todolist(db, cid_direct))

            # 3. Archive flow must NOT create a todolist even if agent='auto'
            cid_arch = create_candidate(
                db,
                dict(line="personal", title="原文归档", body="保留原文", flow="archive", agent="auto"),
            )
            confirm(db, [dict(id=cid_arch, version=1)])
            self.assertIsNone(task_todolist.get_todolist(db, cid_arch))

            # 4. Claim stage 0 promotes stage 0 item with runner label and attaches todolist to job
            job0 = claim(db, {"codex", "claude", "antigravity"})
            self.assertIsNotNone(job0)
            self.assertEqual(job0["id"], cid_auto)
            self.assertIsNotNone(job0.get("todolist"))
            todo_c0 = task_todolist.get_todolist(db, cid_auto)
            self.assertEqual(todo_c0["items"][0]["status"], "in_progress")
            self.assertTrue(todo_c0["items"][0]["agent"])

            # Finish stage 0 -> stage 0 items done, stage 1 promoted
            finish(db, job0, {"output": "阶段0完成"})
            todo_f0 = task_todolist.get_todolist(db, cid_auto)
            s0_items = [it for it in todo_f0["items"] if it["stage"] == 0]
            s1_items = [it for it in todo_f0["items"] if it["stage"] == 1]
            self.assertTrue(all(it["status"] == "done" for it in s0_items))
            if s1_items:
                self.assertEqual(s1_items[0]["status"], "in_progress")

            # Advance through review stage -> rejected rewinds to prior execution stage
            while True:
                job_next = claim(db, {"codex", "claude", "antigravity"})
                self.assertIsNotNone(job_next)
                if job_next["stage"] == len(task_todolist.task_phases(db, cid_auto, "build")) - 1:
                    break
                finish(db, job_next, {"output": "继续推进"})
            finish(db, job_next, {"pass": False, "output": "缺少回归测试"})
            todo_rej = task_todolist.get_todolist(db, cid_auto)
            self.assertIn("返工", todo_rej["summary"])
            self.assertTrue(any(it["status"] == "in_progress" and "返工" in it["note"] for it in todo_rej["items"]))

            # Re-run to final pass -> all items marked done
            while True:
                j = claim(db, {"codex", "claude", "antigravity"})
                if not j:
                    break
                is_rev = j["phase"] in ("验收", "测试与验收", "核对原文")
                finish(db, j, {"pass": True, "output": "验证通过"} if is_rev else {"output": "已补齐测试"})
            todo_done = task_todolist.get_todolist(db, cid_auto)
            self.assertTrue(all(it["status"] == "done" for it in todo_done["items"]))
            self.assertEqual(todo_done["summary"], "全部环节已完成并交付")

            # Followup round 2 with direct agent clears todolist; switching back to auto re-seeds round 2
            t_done = db.execute("SELECT revision FROM tasks WHERE id=?", (cid_auto,)).fetchone()
            continue_task(db, cid_auto, {"prompt": "用 Codex 再看下", "agent": "codex", "revision": t_done["revision"]})
            self.assertIsNone(task_todolist.get_todolist(db, cid_auto))
            t_r2 = db.execute("SELECT revision FROM tasks WHERE id=?", (cid_auto,)).fetchone()
            continue_task(db, cid_auto, {"prompt": "切回自动调度", "agent": "auto", "revision": t_r2["revision"]})
            todo_r3 = task_todolist.get_todolist(db, cid_auto)
            self.assertIsNotNone(todo_r3)
            self.assertEqual(todo_r3["round"], 3)

            # Delete task cleans up task_todolist meta
            delete_item(db, "task", cid_auto)
            self.assertIsNone(task_todolist.get_todolist(db, cid_auto))

    def test_brain_plan_and_monitor_with_monotonic_guards_and_http_api(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok"), now() + 3600, "s1", "Test"))
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="分析用户留存并出图表",
                    body="读取周报数据，找出留存下降原因并生成报告",
                    flow="research",
                    agent="auto",
                    reviewer="auto",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            job = claim(db, {"codex", "claude", "antigravity"})
            self.assertIsNotNone(job)

        def mock_plan_chat(payload, timeout=10):
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "先采集近期指标，再归因分析并独立复核",
                                    "items": [
                                        {"id": "b1", "title": "收集近四周留存原始数据", "stage": 0},
                                        {"id": "b2", "title": "定位核心流失环节与归因", "stage": 0},
                                        {"id": "b3", "title": "独立核查数据口径与结论", "stage": 1},
                                    ],
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            }

        ran = task_todolist.plan_with_brain_async(self.store, job, round_no=1, chat_fn=mock_plan_chat, sync=True)
        self.assertTrue(ran)
        with self.store.tx() as db:
            planned = task_todolist.get_todolist(db, cid)
            self.assertEqual(planned["source"], "brain")
            self.assertEqual([it["title"] for it in planned["items"]], [
                "收集近四周留存原始数据",
                "定位核心流失环节与归因",
                "独立核查数据口径与结论",
            ])
            ver_before = planned["version"]

        # Monitor updates b1->done, b2->in_progress with note, and cannot alter stage 1 item b3
        def mock_monitor_chat(payload, timeout=8):
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "summary": "已完成数据采集，正在定位流失原因",
                                    "updates": [
                                        {"id": "b1", "status": "done", "note": "已汇总 4 周留存明细"},
                                        {"id": "b2", "status": "in_progress", "note": "正在比对新老用户转化率"},
                                        {"id": "b3", "status": "done", "note": "不应提前完成阶段1"},
                                    ],
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            }

        mon_ok = task_todolist.monitor_progress_async(
            self.store,
            cid,
            stage=0,
            phase="执行调研",
            runner=job["runner"],
            live_lines=["reading retention.csv", "comparing cohort retention"],
            round_no=1,
            force=True,
            chat_fn=mock_monitor_chat,
            sync=True,
        )
        self.assertTrue(mon_ok)
        with self.store.tx() as db:
            monitored = task_todolist.get_todolist(db, cid)
            self.assertGreater(monitored["version"], ver_before)
            by_id = {it["id"]: it for it in monitored["items"]}
            self.assertEqual(by_id["b1"]["status"], "done")
            self.assertEqual(by_id["b2"]["status"], "in_progress")
            self.assertIn("转化率", by_id["b2"]["note"])
            # Stage 1 item b3 must remain pending due to stage monotonic guard
            self.assertEqual(by_id["b3"]["status"], "pending")

        # HTTP /api/state and /api/task/<id> expose todolist & todolist_version
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"
        for path in ("/api/state", f"/api/task/{cid}"):
            req = Request(base + path, headers={"Cookie": "apliot=tok"})
            with urlopen(req) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if path == "/api/state":
                t_entry = next(t for t in data["tasks"] if t["id"] == cid)
                self.assertEqual(t_entry["todolist"]["source"], "brain")
                self.assertEqual(t_entry["todolist_version"], t_entry["todolist"]["version"])
            else:
                self.assertEqual(data["todolist"]["source"], "brain")
                self.assertEqual(len(data["todolist"]["items"]), 3)

    def test_blocked_takeover_and_plan_approval_sync(self):
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="Plan 方案转 Todolist",
                    body="先规划再执行",
                    flow="brief",
                    agent="auto",
                    reviewer="auto",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            from workbench.store import task_phases
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + cid, json.dumps(["制定方案", "执行", "验收"])))
            goals_plans.on_plan_stage_finished(
                db,
                cid,
                json.dumps(
                    {
                        "summary": "分两步落地",
                        "criteria": ["准确清晰"],
                        "questions": [],
                        "steps": [
                            {"id": "s1", "title": "盘点现状与关键约束", "detail": "只读检查", "risk": "low"},
                            {"id": "s2", "title": "输出方案交付正文", "detail": "写报告", "risk": "write"},
                        ],
                    },
                    ensure_ascii=False,
                ),
            )
            plan_now = goals_plans.get_task_plan(db, cid)
            goals_plans.confirm_task_plan(db, {"id": cid, "decision": "approve", "revision": plan_now["revision"]})
            todo = task_todolist.get_todolist(db, cid)
            self.assertIsNotNone(todo)
            self.assertEqual(todo["source"], "plan")
            self.assertEqual([it["title"] for it in todo["items"]], ["盘点现状与关键约束", "输出方案交付正文", "验收与交付核对"])
            task_todolist.on_stage_finished(db, cid, stage=1, phases=["制定方案", "执行", "验收"], status="blocked", error="权限受限")
            failed_todo = task_todolist.get_todolist(db, cid)
            self.assertEqual(failed_todo["items"][0]["status"], "failed")
            self.assertIn("权限受限", failed_todo["items"][0]["note"])

    def test_brain_caller_never_hijacks_unconfigured_host_deepseek_env(self) -> None:
        from unittest.mock import patch

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-host-leak", "APLIOT_AGENT_MODE": "auto"}, clear=False):
            with self.store.connect() as db:
                self.assertIsNone(task_todolist._resolve_brain_caller(db, self.store.root))
                ctx = goals_plans.read_goal_propose_context(
                    db,
                    self.store.root,
                    {"line": "personal", "intent": "整理季度计划"},
                )
                self.assertFalse(ctx["has_deepseek_key"])

    def test_quick_greeting_skips_todolist_and_clears_on_quick_followup(self) -> None:
        with self.store.tx() as db:
            # 1. Simple greeting inferred as quick must NOT seed or plan a todolist even with agent='auto'
            cid_hi = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="hello",
                    agent="auto",
                    reviewer="auto",
                ),
            )
            c_hi = db.execute("SELECT flow FROM candidates WHERE id=?", (cid_hi,)).fetchone()
            self.assertEqual(c_hi["flow"], "quick")
            confirm(db, [dict(id=cid_hi, version=1)])
            self.assertIsNone(task_todolist.get_todolist(db, cid_hi))

            job_hi = claim(db, {"antigravity", "codex", "claude"})
            self.assertIsNotNone(job_hi)
            self.assertEqual(job_hi["id"], cid_hi)
            self.assertIsNone(job_hi.get("todolist"))
            self.assertIsNone(task_todolist.get_todolist(db, cid_hi))

        # plan_with_brain_async must refuse quick jobs
        called = []
        ran = task_todolist.plan_with_brain_async(
            self.store,
            job_hi,
            round_no=1,
            chat_fn=lambda payload, timeout=10: called.append(payload) or {},
            sync=True,
        )
        self.assertFalse(ran)
        self.assertEqual(called, [])

        with self.store.tx() as db:
            finish(db, job_hi, {"output": "你好，有什么我可以帮你？"})
            self.assertIsNone(task_todolist.get_todolist(db, cid_hi))

            # 2. Multi-stage task gets todolist; downgrading followup to quick ("谢谢") removes it
            cid_multi = create_candidate(
                db,
                dict(
                    line="personal",
                    title="排查 API 超时并补回归测试",
                    body="分析接口超时原因并修复，补充单元测试",
                    flow="build",
                    agent="auto",
                    reviewer="auto",
                ),
            )
            confirm(db, [dict(id=cid_multi, version=1)])
            self.assertIsNotNone(task_todolist.get_todolist(db, cid_multi))
            rev = db.execute("SELECT revision FROM tasks WHERE id=?", (cid_multi,)).fetchone()["revision"]
            continue_task(db, cid_multi, {"prompt": "谢谢", "agent": "auto", "revision": rev})
            c_after = db.execute("SELECT flow FROM candidates WHERE id=?", (cid_multi,)).fetchone()
            self.assertEqual(c_after["flow"], "quick")
            self.assertIsNone(task_todolist.get_todolist(db, cid_multi))


if __name__ == "__main__":
    unittest.main()
