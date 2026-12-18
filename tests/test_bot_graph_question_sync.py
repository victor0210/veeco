"""Regression tests for Bot DAG node status sync after agent_question answers and task transitions."""
from __future__ import annotations

import json
import queue
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workbench import secretary_graph, secretary_store, task_queue
from workbench.store import Store, claim, confirm, create_candidate, finish, now, one


class _SpyDb:
    def __init__(self, calls: list[str]) -> None:
        self._calls = calls

    def execute(self, sql: str, params=()):  # pragma: no cover - must never be called
        self._calls.append(sql)
        raise AssertionError(f"Unexpected DB query with no graph subscribers: {sql}")


class BotGraphQuestionSyncTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="veeco_bg_qsync_")
        self.store = Store(Path(self._tmp.name))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _create_multi_stage_matter(self, *, phases: list[str] | None = None) -> tuple[str, str, dict]:
        phase_list = phases or ["调研", "设计", "研发", "测试与验收"]
        with self.store.tx() as db:
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "多阶段提问恢复回归任务",
                    "body": "执行调研并向用户提问",
                    "criteria": "提交答复后节点状态恢复",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                ("task_phases:" + tid, json.dumps(phase_list, ensure_ascii=False)),
            )
            lease = "lease-sync-1"
            db.execute(
                "UPDATE tasks SET status='running', lease=?, expires=?, updated=? WHERE id=?",
                (lease, now() + 300, now(), tid),
            )
            mat = secretary_store.upsert_matter(
                db,
                line="personal",
                bucket="tracking",
                sub_bucket="running",
                title="多阶段提问恢复回归任务",
                source_fingerprint=f"task:{tid}",
            )
            mid = str(mat["id"])
            secretary_store.link_source_to_matter(db, mid, "task", tid, role="primary")
            secretary_graph.get_graph(db, mid, sync_external=True)
        job = {"id": tid, "line": "personal", "flow": "build", "lease": lease, "stage": 0, "runner": "codex"}
        return tid, mid, job

    @staticmethod
    def _drain(q: queue.Queue) -> list[dict]:
        items: list[dict] = []
        while True:
            try:
                items.append(q.get_nowait())
            except queue.Empty:
                return items

    def test_notify_skips_db_when_no_subscribers(self) -> None:
        calls: list[str] = []
        with secretary_graph._GRAPH_LOCK:
            saved = dict(secretary_graph._GRAPH_SUBS)
            secretary_graph._GRAPH_SUBS.clear()
        try:
            secretary_graph.notify_task_graph_change(_SpyDb(calls), "task_unused", reason="noop")
        finally:
            with secretary_graph._GRAPH_LOCK:
                secretary_graph._GRAPH_SUBS.clear()
                secretary_graph._GRAPH_SUBS.update(saved)
        self.assertEqual(calls, [])

    def test_notify_emits_only_after_commit_and_not_on_rollback(self) -> None:
        tid, mid, _ = self._create_multi_stage_matter()
        with secretary_graph.subscribe_graph(mid) as sub_q:
            with self.assertRaises(RuntimeError):
                with self.store.tx() as db:
                    secretary_graph.notify_task_graph_change(db, tid, reason="rollback_case")
                    self.assertEqual(self._drain(sub_q), [])
                    raise RuntimeError("force rollback")
            self.assertEqual(self._drain(sub_q), [])

            with self.store.tx() as db:
                secretary_graph.notify_task_graph_change(db, tid, reason="commit_case")
                # Must not deliver before the enclosing transaction commits.
                self.assertEqual(self._drain(sub_q), [])
            events = self._drain(sub_q)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["type"], "node_update")
            self.assertEqual(events[0]["matter_id"], mid)
            self.assertEqual(events[0]["task_id"], tid)
            self.assertEqual(events[0]["reason"], "commit_case")

    def test_answer_question_and_claim_emit_graph_updates_and_clear_blocked(self) -> None:
        tid, mid, job = self._create_multi_stage_matter()
        q_out = (
            "请确认模式。\n"
            '[VEECO_QUESTION]{"question":"是否直接继续？","options":[{"label":"继续","recommended":true}],"category":"preference"}[/VEECO_QUESTION]'
        )
        with secretary_graph.subscribe_graph(mid) as sub_q:
            with self.store.tx() as db:
                finish(db, job, result={"output": q_out, "verdict": "pass"})
                g_blocked = secretary_graph.get_graph(db, mid, sync_external=True)
                n0 = g_blocked["nodes"][0]
                self.assertEqual(n0["status"], "blocked")
                self.assertEqual(n0["error_summary"], "agent_question")
            finish_events = self._drain(sub_q)
            self.assertTrue(any(ev.get("type") == "node_update" and ev.get("task_id") == tid for ev in finish_events))

            with self.store.tx() as db:
                t_row = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
                task_queue.answer_pending_question(db, tid, "继续", option_index=0, revision=int(t_row["revision"]))
                g_queued = secretary_graph.get_graph(db, mid, sync_external=True)
                # Multi-stage _stage_status projects the active stage of a queued task directly as running.
                self.assertEqual(g_queued["nodes"][0]["status"], "running")
                self.assertEqual(g_queued["nodes"][0]["error_summary"], "")
            ans_events = self._drain(sub_q)
            self.assertTrue(
                any(ev.get("type") == "node_update" and ev.get("task_id") == tid for ev in ans_events),
                f"Expected node_update after answering question, got {ans_events!r}",
            )

            with self.store.tx() as db:
                claimed = claim(db, ["codex"], line="personal")
                self.assertIsNotNone(claimed)
                g_running = secretary_graph.get_graph(db, mid, sync_external=True)
                self.assertEqual(g_running["nodes"][0]["status"], "running")
                self.assertEqual(g_running["nodes"][0]["error_summary"], "")
            claim_events = self._drain(sub_q)
            self.assertTrue(
                any(ev.get("type") == "node_update" and ev.get("task_id") == tid for ev in claim_events),
                f"Expected node_update after claim, got {claim_events!r}",
            )

    def test_manual_dag_clears_error_summary_on_recovery_and_updates_reason(self) -> None:
        tid, mid, _ = self._create_multi_stage_matter()
        with self.store.tx() as db:
            db.execute("DELETE FROM bot_task_nodes WHERE matter_id=?", (mid,))
            db.execute("DELETE FROM bot_task_edges WHERE matter_id=?", (mid,))
            secretary_graph.upsert_matter_graph(
                db,
                mid,
                nodes=[
                    {
                        "id": "manual_nd_1",
                        "stage_idx": 0,
                        "stage_label": "01 调研",
                        "slug": "调研",
                        "title": "调研",
                        "status": "blocked",
                        "error_summary": "agent_question",
                        "linked_task_id": tid,
                    },
                    {
                        "id": "manual_nd_2",
                        "stage_idx": 1,
                        "stage_label": "02 研发",
                        "slug": "研发",
                        "title": "研发",
                        "status": "waiting",
                    },
                ],
                edges=[{"src_node_id": "manual_nd_1", "dst_node_id": "manual_nd_2"}],
                replace=True,
            )
            # Same blocked status with new reason must refresh error_summary.
            db.execute("UPDATE tasks SET status='blocked', reason='等待权限放行', updated=? WHERE id=?", (now() + 1, tid))
            g1 = secretary_graph.get_graph(db, mid, sync_external=True)
            nd1 = next(n for n in g1["nodes"] if n["id"] == "manual_nd_1")
            self.assertEqual(nd1["status"], "blocked")
            self.assertEqual(nd1["error_summary"], "等待权限放行")

            # Recovering to running must clear stale error_summary.
            db.execute("UPDATE tasks SET status='running', reason='', updated=? WHERE id=?", (now() + 2, tid))
            g2 = secretary_graph.get_graph(db, mid, sync_external=True)
            nd2 = next(n for n in g2["nodes"] if n["id"] == "manual_nd_1")
            self.assertEqual(nd2["status"], "running")
            self.assertEqual(nd2["error_summary"], "")


if __name__ == "__main__":
    unittest.main()
