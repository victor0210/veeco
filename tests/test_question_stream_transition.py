"""Regression tests for interactive question (`[VEECO_QUESTION]`) & plan_confirm SSE termination
and post-commit delivery guarantees."""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workbench import stream_bus
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, finish, now, one


QUESTION_OUTPUT = (
    "已完成现状分析，以下是两个体验取舍：\n\n"
    '[VEECO_QUESTION]{"questions":[{"question":"轻量化图文调度层的触发策略倾向哪一种？",'
    '"options":[{"label":"硬信号秒过 + 模糊/含图走图文模型调度","detail":"手动锁项目 0ms 跳过","recommended":true},'
    '{"label":"未锁项目全部统一走图文模型调度","detail":"语义判断最统一"}]},'
    '{"question":"当当前选中引擎是 CLI 时，调度层怎么兼顾速度？",'
    '"options":[{"label":"有同家直连 API 时优先 API 低思考直连","recommended":true},'
    '{"label":"严格只用当前选中的同一引擎"}]}],'
    '"context":"涉及调度触发范围与 CLI 延迟取舍。","category":"preference","risk":"low","cost":"low"}[/VEECO_QUESTION]'
)


class QuestionStreamTransitionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="veeco_q_stream_")
        self.store = Store(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_running_task(self, *, flow: str = "quick", phases: list[str] | None = None) -> tuple[str, dict]:
        with self.store.tx() as db:
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "交互式选项实时刷新回归测试",
                    "body": "调研后输出交互式选项供拍板",
                    "criteria": "输出清晰选项",
                    "flow": flow,
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            if phases:
                db.execute(
                    "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                    ("task_phases:" + tid, json.dumps(phases, ensure_ascii=False)),
                )
            lease = "test-lease-1"
            db.execute(
                "UPDATE tasks SET status='running', lease=?, expires=?, updated=? WHERE id=?",
                (lease, now() + 300, now(), tid),
            )
        job = {"id": tid, "line": "personal", "flow": flow, "lease": lease, "stage": 0, "runner": "codex"}
        return tid, job

    def test_finish_agent_question_emits_done_post_commit(self) -> None:
        tid, job = self._make_running_task(flow="brief")
        stream_bus.start_stage(tid, phase="直接回复", runner="codex")
        stream_bus.publish(tid, "text_delta", {"delta": QUESTION_OUTPUT})

        observed_in_sub: list[tuple[str, str, str]] = []
        done_evt = threading.Event()

        def _subscriber() -> None:
            with stream_bus.subscribe(tid) as (_snap, sub_q):
                while True:
                    item = sub_q.get(timeout=5.0)
                    ev = str(item.get("event") or "")
                    if ev == "done":
                        with self.store.read() as rdb:
                            row = one(rdb, "SELECT status, reason FROM tasks WHERE id=?", (tid,))
                            qrow = rdb.execute(
                                "SELECT value FROM meta WHERE key=?",
                                ("task_question:" + tid,),
                            ).fetchone()
                        observed_in_sub.append((row["status"], row["reason"], "yes" if qrow else "no"))
                        done_evt.set()
                        return

        t = threading.Thread(target=_subscriber, daemon=True)
        t.start()

        with self.store.tx() as db:
            finish(db, job, {"output": QUESTION_OUTPUT})

        self.assertTrue(done_evt.wait(timeout=3.0), "SSE subscriber did not receive `done` on agent_question")
        t.join(timeout=2.0)
        self.assertEqual(observed_in_sub, [("waiting", "agent_question", "yes")])

    def test_finish_plan_confirm_emits_done_post_commit(self) -> None:
        tid, job = self._make_running_task(flow="brief", phases=["制定方案", "执行交付"])
        stream_bus.start_stage(tid, phase="制定方案", runner="codex")
        plan_out = (
            "## 执行方案\n"
            "1. 检查 SSE 结束信号\n"
            "2. 补齐前端状态同步\n"
            "## 验收标准\n"
            "- 单测与 E2E 通过\n"
        )
        done_evt = threading.Event()
        received: list[dict] = []

        def _subscriber() -> None:
            with stream_bus.subscribe(tid) as (_snap, sub_q):
                while True:
                    item = sub_q.get(timeout=5.0)
                    if item.get("event") == "done":
                        received.append(item)
                        done_evt.set()
                        return

        t = threading.Thread(target=_subscriber, daemon=True)
        t.start()

        with self.store.tx() as db:
            finish(db, job, {"output": plan_out})

        self.assertTrue(done_evt.wait(timeout=3.0), "SSE subscriber did not receive `done` on plan_confirm")
        t.join(timeout=2.0)
        self.assertEqual(received[0]["data"].get("status"), "waiting")
        self.assertEqual(received[0]["data"].get("reason"), "plan_confirm")

    def test_sse_endpoint_closes_immediately_when_task_is_waiting(self) -> None:
        tid, job = self._make_running_task(flow="brief")
        raw_tok = "test-sse-waiting-token"
        with self.store.tx() as db:
            db.execute(
                "INSERT INTO sessions(token, name, until) VALUES(?, ?, ?)",
                (digest(raw_tok), "本机桌面", now() + 3600),
            )
            finish(db, job, {"output": QUESTION_OUTPUT})

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            req = Request(
                f"http://127.0.0.1:{port}/api/task/{tid}/stream",
                method="GET",
                headers={"Cookie": f"apliot={raw_tok}"},
            )
            with urlopen(req, timeout=4.0) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            self.assertIn("event: done", body)
            data_line = next(
                (ln[5:].strip() for ln in body.splitlines() if ln.startswith("data:")),
                "{}",
            )
            payload = json.loads(data_line)
            self.assertEqual(payload.get("status"), "waiting")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
