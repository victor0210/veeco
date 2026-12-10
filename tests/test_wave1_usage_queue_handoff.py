import tempfile
import unittest
from pathlib import Path

from workbench import agents, handoff, task_queue, usage
from workbench.store import Problem, Store, claim, confirm, continue_task, create_candidate, event, finish, task_turns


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

    def test_agent_question_answer_injected_into_prompt_and_next_round_history(self):
        tid = self._create_confirmed_task(flow="brief", agent="codex", body="需要确认方向")
        with self.store.tx() as db:
            job = claim(db, {"codex"})
            finish(db, job, {
                "output": '先暂停，请确认：\n[VEECO_QUESTION]{"question":"导出格式选哪种？","options":[{"label":"CSV","recommended":true},{"label":"JSON"}]}[/VEECO_QUESTION]'
            })
            t_row = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()
            task_queue.answer_pending_question(db, tid, "", option_index=0, revision=t_row["revision"])
            event(db, tid, "material", "顺便带表头")
            job_resumed = claim(db, {"codex"})
            self.assertEqual(
                [m["body"] for m in job_resumed["materials"]],
                ["用户针对提问「导出格式选哪种？」答复：CSV", "顺便带表头"],
            )
            prompt_resumed = agents._build_prompt(job_resumed, True, False, [])
            self.assertIn("【本轮提问已获用户答复（必读）】", prompt_resumed)
            self.assertIn("严禁对已答复的同一问题再次输出 [VEECO_QUESTION]", prompt_resumed)

            finish(db, job_resumed, {"output": "已按 CSV 导出并带表头"})
            job_rev = claim(db, {"codex"})
            if job_rev:
                finish(db, job_rev, {"pass": True, "output": "ok"})

            continue_task(db, tid, {"prompt": "继续加上汇总行并导出详细报表", "agent": "codex"})
            job_r2 = claim(db, {"codex"})
            self.assertEqual(job_r2["materials"], [])
            self.assertIn("用户针对提问「导出格式选哪种？」答复：CSV", job_r2["conversation"][0]["text"])
            self.assertIn("顺便带表头", job_r2["conversation"][0]["text"])
            self.assertEqual(task_turns(db, tid)[0]["text"], "需要确认方向")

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

    def test_usage_local_ollama_zero_cost_and_daily_trend(self):
        with self.store.tx() as db:
            usage.record_usage(
                db,
                task_id="t-ollama",
                line_id="personal",
                stage=0,
                engine="model:conn_ollama",
                model="qwen3:4b-instruct-2507-q4_K_M",
                usage_data={"input_tokens": 40000, "output_tokens": 13000, "cache_reported": False},
            )
            usage.record_usage(
                db,
                task_id="t-cloud",
                line_id="personal",
                stage=0,
                engine="codex",
                model="gpt-5",
                usage_data={"input_tokens": 20000, "output_tokens": 5000, "cache_reported": False},
            )
            summary = usage.usage_summary(db, days=7)
        self.assertEqual(len(summary["by_day"]), 7)
        self.assertGreater(summary["by_day"][-1]["tokens"], 0)
        by_model = {m["model"]: m for m in summary["by_model"]}
        self.assertEqual(by_model["qwen3:4b-instruct-2507-q4_K_M"]["cost"], 0.0)
        self.assertGreater(by_model["gpt-5"]["cost"], 0.0)

    def test_smart_memory_relevance_gating_budget_dedup_and_safe_sharing(self):
        from workbench import learning
        from workbench.store import event, now, one

        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name,share,learn) VALUES('line_a','业务线A',1,1)")
            db.execute("INSERT OR IGNORE INTO lines(id,name,share,learn) VALUES('line_b','业务线B',1,1)")
            db.execute("INSERT OR IGNORE INTO lines(id,name,share,learn) VALUES('line_private','保密线',0,1)")

            # Seed several unrelated archived notes in personal line
            for i in range(6):
                db.execute(
                    "INSERT INTO notes VALUES(?,?,?,?,?)",
                    (f"n-unrel-{i}", "personal", f"t-u-{i}", f"报销财务季度发票归档模板说明 {i}\n" + ("细则内容" * 120), now() - i),
                )
            # Seed one relevant archived note
            db.execute(
                "INSERT INTO notes VALUES(?,?,?,?,?)",
                ("n-rel-1", "personal", "t-r-1", "Playwright 浏览器超时排查记录\n页面等待网络空闲需改用具体元素 wait_for，避免 networkidle 卡死\n阶段执行者：1 codex", now()),
            )

            # Unrelated task should receive ZERO auto-injected notes (no context bloat)
            unrel_tid = create_candidate(db, {
                "line": "personal",
                "title": "咖啡豆菜单整理",
                "body": "整理新款咖啡豆烘培风味菜单",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "codex",
                "criteria": "完成校验",
            })
            confirm(db, [{"id": unrel_tid, "version": 1}])
            job_unrel = claim(db, {"codex"}, line="personal")
            self.assertEqual(job_unrel["id"], unrel_tid)
            self.assertEqual(job_unrel["notes"], [])
            # Finish unrelated task so next claim picks up relevant one
            finish(db, job_unrel, {"output": "完成"})
            job_unrel_r = claim(db, {"codex"}, line="personal")
            finish(db, job_unrel_r, {"pass": True, "output": "ok"})

            # Relevant task recalls the matching note, stays strictly within hard budget, emits memory trace
            rel_tid = create_candidate(db, {
                "line": "personal",
                "title": "排查 Playwright 浏览器页面等待超时",
                "body": "定位自动化脚本 networkidle 等待超时原因并给出修复建议",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "codex",
                "criteria": "给出可验证方案",
            })
            confirm(db, [{"id": rel_tid, "version": 1}])
            job_rel = claim(db, {"codex"}, line="personal")
            self.assertTrue(any(n["id"] == "n-rel-1" for n in job_rel["notes"]))
            self.assertLessEqual(len(job_rel["notes"]), learning.MAX_AUTO_MEMORY_ITEMS)
            self.assertLessEqual(sum(len(n["body"]) for n in job_rel["notes"]), learning.MAX_AUTO_MEMORY_CHARS)
            mem_events = db.execute("SELECT body FROM events WHERE task=? AND kind='memory'", (rel_tid,)).fetchall()
            self.assertGreaterEqual(len(mem_events), 1)

            # Tip distillation strips boilerplate and deduplicates near-identical rules
            t_orig = create_candidate(db, {"line": "line_a", "title": "接口报表校验", "body": "导出 CSV 报表", "flow": "brief", "agent": "codex", "reviewer": "codex"})
            confirm(db, [{"id": t_orig, "version": 1}])
            event(db, t_orig, "rejected", "开工前核对之前的验收缺项：验收结论：未通过（已解除风控）核心问题：导出表格必须包含表头单位与统计口径说明")
            learning.settle_tip(db, t_orig)
            tip_row = one(db, "SELECT * FROM tips WHERE line='line_a'")
            self.assertNotIn("验收结论：未通过", tip_row["advice"])
            self.assertIn("表头单位", tip_row["advice"])

            # Duplicate rejection on another task in same line+flow deduplicates instead of creating noise
            t_dup = create_candidate(db, {"line": "line_a", "title": "接口报表校验二", "body": "导出 CSV 报表", "flow": "brief", "agent": "codex", "reviewer": "codex"})
            confirm(db, [{"id": t_dup, "version": 1}])
            event(db, t_dup, "rejected", "验收结论：未通过：导出表格必须包含表头单位与统计口径说明")
            learning.settle_tip(db, t_dup)
            self.assertEqual(db.execute("SELECT count(*) FROM tips WHERE line='line_a'").fetchone()[0], 1)

            # Promote generic tip to active with 3 real passes -> shareable with opted-in line_b, never with line_private
            for k in range(3):
                t_pass = create_candidate(db, {"line": "line_a", "title": f"接口报表校验通过 {k}", "body": "导出 CSV 表格表头单位与统计口径", "flow": "brief", "agent": "codex", "reviewer": "codex"})
                confirm(db, [{"id": t_pass, "version": 1}])
                latched = learning.prompt_tip(db, one(db, "SELECT * FROM candidates WHERE id=?", (t_pass,)))
                self.assertIsNotNone(latched)
                learning.settle_tip(db, t_pass)
            self.assertEqual(one(db, "SELECT state FROM tips WHERE id=?", (tip_row["id"],))["state"], "active")
            t_b = create_candidate(db, {"line": "line_b", "title": "接口报表导出校验", "body": "核对表格表头单位与统计口径", "flow": "brief", "agent": "codex", "reviewer": "codex"})
            confirm(db, [{"id": t_b, "version": 1}])
            shared_tip = learning.prompt_tip(db, one(db, "SELECT * FROM candidates WHERE id=?", (t_b,)))
            self.assertIsNotNone(shared_tip)
            self.assertTrue(shared_tip["shared"])

            t_priv = create_candidate(db, {"line": "line_private", "title": "接口报表导出校验", "body": "核对表格表头单位与统计口径", "flow": "brief", "agent": "codex", "reviewer": "codex"})
            confirm(db, [{"id": t_priv, "version": 1}])
            self.assertIsNone(learning.prompt_tip(db, one(db, "SELECT * FROM candidates WHERE id=?", (t_priv,))))

            # Private path rule is never shareable across lines even if share=1
            self.assertFalse(learning.is_shareable_generic_advice("检查 /Users/alice/secret.csv 与 https://internal.example.com"))
            self.assertTrue(learning.is_shareable_generic_advice("导出表格必须包含表头单位与统计口径说明"))

    def test_accurate_context_meter_and_usage_normalization(self):
        from workbench import acp_client, codex_client, native_agent
        from workbench.store import event, now

        # 1. DeepSeek cache hit/miss does not double-count cached tokens
        u_ds = usage.extract_usage_from_response({
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 200,
                "prompt_cache_hit_tokens": 800,
                "prompt_cache_miss_tokens": 200,
            }
        })
        self.assertEqual(u_ds["input_tokens"], 200)
        self.assertEqual(u_ds["cache_read_tokens"], 800)
        self.assertEqual(u_ds["output_tokens"], 200)
        self.assertEqual(u_ds["context_tokens"], 1200)
        self.assertTrue(u_ds["cache_reported"])

        # 2. Gemini native usageMetadata normalization
        u_gem = usage.extract_usage_from_response({
            "usageMetadata": {
                "promptTokenCount": 5000,
                "candidatesTokenCount": 400,
                "cachedContentTokenCount": 3000,
                "thoughtsTokenCount": 100,
            }
        })
        self.assertEqual(u_gem["input_tokens"], 2000)
        self.assertEqual(u_gem["cache_read_tokens"], 3000)
        self.assertEqual(u_gem["output_tokens"], 500)
        self.assertEqual(u_gem["context_tokens"], 5500)
        self.assertTrue(u_gem["cache_reported"])

        # 3. Native agent multi-step accumulation keeps billing cumulative, context_tokens as last step
        acc = {"input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0, "cache_reported": 0, "context_tokens": 0}
        native_agent._merge_usage(acc, {"prompt_tokens": 2000, "completion_tokens": 100, "prompt_tokens_details": {"cached_tokens": 0}})
        native_agent._merge_usage(acc, {"prompt_tokens": 3500, "completion_tokens": 250, "prompt_tokens_details": {"cached_tokens": 2000}})
        self.assertEqual(acc["input_tokens"], 3500)
        self.assertEqual(acc["cache_read_tokens"], 2000)
        self.assertEqual(acc["output_tokens"], 350)
        self.assertEqual(acc["context_tokens"], 3750)
        self.assertEqual(acc["cache_reported"], 1)

        # 4. ACP usage sets cache_reported=True and preserves usage_update context_tokens & context_window
        u_acp = acp_client._normalize_acp_usage(
            {"inputTokens": 50000, "outputTokens": 4000, "cachedReadTokens": 900000, "cachedWriteTokens": 0, "totalTokens": 954000},
            context_tokens=88500,
            context_window=1048576,
        )
        self.assertTrue(u_acp["cache_reported"])
        self.assertEqual(u_acp["context_tokens"], 88500)
        self.assertEqual(u_acp["context_window"], 1048576)

        # 5. Codex usage uses total for billing and last + modelContextWindow for context window meter
        u_cdx = codex_client._normalize_codex_usage({
            "total": {"inputTokens": 400000, "cachedInputTokens": 320000, "outputTokens": 6000, "totalTokens": 406000},
            "last": {"inputTokens": 48000, "cachedInputTokens": 42000, "outputTokens": 800, "totalTokens": 48800},
            "modelContextWindow": 272000,
        })
        self.assertEqual(u_cdx["input_tokens"], 80000)
        self.assertEqual(u_cdx["cache_read_tokens"], 320000)
        self.assertEqual(u_cdx["context_tokens"], 48800)
        self.assertEqual(u_cdx["context_window"], 272000)

        # 6. Context meter prefers exact runtime context_tokens & context_window over cumulative billing
        tid = self._create_confirmed_task(flow="quick", agent="antigravity", body="你好啊")
        with self.store.tx() as db:
            # Before any usage record: deduped estimate, model-aware 1M default for antigravity
            m0 = handoff.estimate_context_meter(
                db, tid, agent="antigravity",
                turns=[{"round": 1, "role": "user", "text": "你好啊", "at": now()}],
            )
            self.assertEqual(m0["source"], "estimated")
            self.assertEqual(m0["max_tokens"], 1_000_000)
            # Title ("测试任务") + "你好啊" should not triple-count body
            self.assertLess(m0["used_tokens"], 15)

            # Persist multi-tool ACP usage with huge cumulative cache_read_tokens (12M) but real 88.5k context
            ts_run = now()
            usage.record_usage(
                db,
                task_id=tid,
                line_id="personal",
                stage=0,
                engine="antigravity",
                model="gemini-4-neon-high",
                usage_data=u_acp,
                created=ts_run,
            )
            m1 = handoff.estimate_context_meter(db, tid, agent="antigravity")
            self.assertEqual(m1["source"], "actual")
            self.assertEqual(m1["used_tokens"], 88500)
            self.assertEqual(m1["max_tokens"], 1048576)
            self.assertEqual(m1["pct"], 8.4)
            self.assertEqual(m1["task_total_tokens"], 954000)
            self.assertEqual(m1["task_cache_read_tokens"], 900000)
            self.assertEqual(m1["model"], "gemini-4-neon-high")

            # After compact event newer than usage record, falls back to post-compact estimate
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (tid, "compact", "摘要", ts_run + 10))
            m2 = handoff.estimate_context_meter(
                db, tid, agent="antigravity",
                turns=[{"round": 1, "role": "user", "text": "你好啊", "at": ts_run}],
            )
            self.assertEqual(m2["source"], "estimated")
            self.assertLess(m2["used_tokens"], 1000)

        # 7. Legacy single-call record (context_tokens=0, cache_read_tokens=0) still yields actual occupancy
        tid_legacy = self._create_confirmed_task(flow="quick", agent="antigravity", body="单次对话")
        with self.store.tx() as db:
            usage.record_usage(
                db,
                task_id=tid_legacy,
                line_id="personal",
                stage=0,
                engine="antigravity",
                model="gemini-4-neon-high",
                usage_data={"input_tokens": 26367, "output_tokens": 339, "cache_read_tokens": 0, "cache_reported": True},
            )
            ml = handoff.estimate_context_meter(db, tid_legacy, agent="antigravity")
            self.assertEqual(ml["source"], "actual")
            self.assertEqual(ml["used_tokens"], 26706)
            self.assertEqual(ml["max_tokens"], 1_000_000)


if __name__ == "__main__":
    unittest.main()
