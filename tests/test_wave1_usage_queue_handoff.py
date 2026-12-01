import tempfile
import unittest
from pathlib import Path

from workbench import agents, handoff, task_queue, usage
from workbench.store import Problem, Store, claim, confirm, create_candidate, finish


class Wave1UsageQueueHandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")

    def _create_confirmed_task(self, *, line="personal", flow="brief", agent="codex", body="测试任务内容"):
        with self.store.tx() as db:
            if line != "personal":
                db.execute("INSERT OR IGNORE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", (line, line))
            cid = create_candidate(db, {
                "line": line,
                "title": "测试任务",
                "body": body,
                "flow": flow,
                "agent": agent,
                "reviewer": agent,
                "criteria": "完成校验",
            })
            confirm(db, [{"id": cid, "version": 1}])
            return cid

    def test_usage_extraction_cache_exclusion_and_finish_persistence(self):
        # OpenAI format with cached tokens
        u_oa = usage.extract_usage_from_response({
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 200,
                "prompt_tokens_details": {"cached_tokens": 600},
            }
        })
        self.assertEqual(u_oa["input_tokens"], 400)
        self.assertEqual(u_oa["cache_read_tokens"], 600)
        self.assertTrue(u_oa["cache_reported"])

        # Anthropic format
        u_ant = usage.extract_usage_from_response({
            "usage": {
                "input_tokens": 500,
                "output_tokens": 120,
                "cache_read_input_tokens": 1500,
                "cache_creation_input_tokens": 250,
            }
        })
        self.assertEqual(u_ant["cache_read_tokens"], 1500)
        self.assertEqual(u_ant["cache_write_tokens"], 250)
        self.assertTrue(u_ant["cache_reported"])

        # CLI text without cache reporting
        u_cli = usage.extract_usage_from_cli_output("done\ntokens used: 1,000\n")
        self.assertIsNotNone(u_cli)
        self.assertFalse(u_cli["cache_reported"])

        # Persist via finish() + verify cache hit rate excludes non-reporting record
        tid = self._create_confirmed_task(flow="quick", agent="codex", body="简单测试")
        with self.store.tx() as db:
            usage.save_pricing(db, {"custom-fast": {"input": 1.0, "output": 2.0, "cache_read": 0.1, "cache_write": 1.0}})
            job = claim(db, {"codex"})
            self.assertIsNotNone(job)
            finish(db, job, {"output": "ok", "model": "custom-fast", "usage": u_ant})
            # Record one non-cache-reporting record in another line
            usage.record_usage(
                db,
                task_id="other-t",
                line_id="ops",
                stage=0,
                engine="codex",
                model="gpt-5",
                usage_data={"input_tokens": 5000, "output_tokens": 500, "cache_reported": False},
            )
            summary = usage.usage_summary(db, days=30)
        # Only u_ant (1500 read / (500 + 1500 + 250) = 66.7%) is in cache denominator!
        self.assertEqual(summary["totals"]["cache_reported_records"], 1)
        self.assertAlmostEqual(summary["totals"]["cache_hit_rate"], 66.7, places=1)
        self.assertGreater(summary["totals"]["estimated_cost"], 0.0)
        self.assertEqual(len(summary["by_line"]), 2)

    def test_in_flight_queue_edit_delete_stage_consume_and_finish_followup(self):
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="主任务")
        with self.store.tx() as db:
            job = claim(db, {"codex"})
            q1 = task_queue.enqueue_message(db, tid, "补充要求 A")
            q2 = task_queue.enqueue_message(db, tid, "补充要求 B")
            self.assertEqual(len(q2), 2)
            q_edited = task_queue.edit_queued_message(db, tid, q1[0]["id"], "补充要求 A-修订")
            self.assertEqual(q_edited[0]["text"], "补充要求 A-修订")
            q_after_del = task_queue.delete_queued_message(db, tid, q2[1]["id"])
            self.assertEqual(len(q_after_del), 1)
            # Finish stage 0 -> queued message pops into material event for stage 1
            finish(db, job, {"output": "草稿完成"})
            mats = db.execute("SELECT body FROM events WHERE task=? AND kind='material'", (tid,)).fetchall()
            self.assertTrue(any("补充要求 A-修订" in m["body"] for m in mats))
            self.assertEqual(task_queue.list_queue(db, tid), [])

            # Claim stage 1 (final review), enqueue another message, and finish -> auto continues task!
            job2 = claim(db, {"codex"})
            task_queue.enqueue_message(db, tid, "交付后顺手做第二轮补充")
            finish(db, job2, {"pass": True, "output": "验收通过"})
            t_row = db.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_row["status"], "queued")
            turns = db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0]
            self.assertEqual(turns, 2)

    def test_agent_question_pause_and_optimistic_lock_answer(self):
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="需要确认方向")
        with self.store.tx() as db:
            job = claim(db, {"codex"})
            finish(db, job, {
                "output": '先暂停，请确认：\n[VEECO_QUESTION]{"question":"导出格式选哪种？","options":[{"label":"CSV","recommended":true},{"label":"JSON"}]}[/VEECO_QUESTION]'
            })
            t_row = db.execute("SELECT status, reason, revision FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_row["status"], "waiting")
            self.assertEqual(t_row["reason"], "agent_question")
            pq = task_queue.get_pending_question(db, tid)
            self.assertEqual(pq["question"], "导出格式选哪种？")
            self.assertEqual(len(pq["options"]), 2)

            # Stale revision rejected
            with self.assertRaises(Problem):
                task_queue.answer_pending_question(db, tid, "CSV", revision=t_row["revision"] - 1)

            # Valid answer clears question & re-queues
            resumed = task_queue.answer_pending_question(db, tid, "", option_index=0, revision=t_row["revision"])
            self.assertEqual(resumed["status"], "queued")
            self.assertIsNone(task_queue.get_pending_question(db, tid))

    def test_cross_engine_handoff_isolation_and_context_meter(self):
        # Create secret task in another line ("other_line") to prove zero cross-line leakage
        other_tid = self._create_confirmed_task(line="other_line", flow="brief", agent="codex", body="SECRET_OTHER_LINE_TOKEN")
        with self.store.tx() as db:
            ojob = claim(db, {"codex"}, line="other_line")
            finish(db, ojob, {"output": "SECRET_OTHER_STEP_OUTPUT"})

        tid = self._create_confirmed_task(line="personal", flow="brief", agent="codex", body="主线调研")
        with self.store.tx() as db:
            job0 = claim(db, {"codex"}, line="personal")
            finish(db, job0, {"output": "第一阶段 Codex 结论"})
            # Switch reviewer to claude -> claim injects handoff_context
            db.execute("UPDATE candidates SET reviewer='claude' WHERE id=?", (tid,))
            job1 = claim(db, {"claude"}, line="personal")
            self.assertIsNotNone(job1.get("handoff_context"))
            self.assertEqual(job1["handoff_context"]["from_engine"], "codex")
            self.assertEqual(job1["handoff_context"]["to_engine"], "claude")
            prompt_txt = agents._build_prompt(job1, False, True, [])
            self.assertIn("跨引擎无损交接快照", prompt_txt)
            self.assertNotIn("SECRET_OTHER", prompt_txt)

            meter = handoff.estimate_context_meter(db, tid, agent="claude")
            self.assertTrue(meter["engine_switched"])
            self.assertEqual(meter["prev_engine"], "codex")
            self.assertGreater(meter["used_tokens"], 0)


if __name__ == "__main__":
    unittest.main()
