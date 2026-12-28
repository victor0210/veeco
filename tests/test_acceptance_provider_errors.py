"""Regression tests for acceptance-stage provider error classification, sanitization, and safe recovery."""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import agents, artifacts, claude_client, store, turn_distill
from workbench.store import (
    Problem,
    Store,
    claim,
    confirm,
    create_candidate,
    finish,
    get_review_recovery_info,
    is_failover_eligible_error,
    is_transient_retryable_error,
    task_action,
)


def _write_fake_claude_script(path: Path, events: list[dict], *, exit_code: int = 1, stderr_text: str = "") -> None:
    lines = [
        f"#!{sys.executable}",
        "import json, sys",
        "sys.stdin.read()",
        f"events = {json.dumps(events, ensure_ascii=False)}",
        "for ev in events:",
        "    print(json.dumps(ev, ensure_ascii=False), flush=True)",
    ]
    if stderr_text:
        lines.append(f"sys.stderr.write({stderr_text!r} + '\\n')")
        lines.append("sys.stderr.flush()")
    lines.append(f"sys.exit({int(exit_code)})")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class AcceptanceProviderErrorTests(unittest.TestCase):
    def test_claude_stream_http_426_not_misreported_and_sanitized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            fake_bin = ws / "fake_claude_426.py"
            raw_err = (
                'API Error: 426 {"type":"error","error":{"type":"upgrade_required",'
                '"message":"Client version is too old; please upgrade. request_id=req_019demo426 '
                'key=sk-ant-demo-secret-999999 url=https://relay.example.internal/v1/messages '
                'tenant=internal-demo-biz"}}'
            )
            _write_fake_claude_script(
                fake_bin,
                [
                    {"type": "system", "subtype": "init", "session_id": "sess-426"},
                    {"type": "assistant", "message": {"content": [{"type": "text", "text": raw_err}]}},
                    {"type": "result", "session_id": "sess-426", "is_error": True, "result": raw_err},
                ],
                exit_code=1,
            )
            claude_client.clear_task_session("t-426")
            with self.assertRaises(Problem) as ctx:
                claude_client.run_claude_stream_turn(
                    claude_bin=str(fake_bin),
                    tid="t-426",
                    prompt="verify",
                    work_dir=str(ws),
                    full_local=False,
                    env=dict(os.environ),
                    is_review=True,
                )
            msg = str(ctx.exception)
            self.assertEqual(ctx.exception.status, 426)
            self.assertIn("HTTP 426", msg)
            self.assertIn("客户端版本过旧", msg)
            self.assertNotIn("验收结果格式错误", msg)
            for secret in ("req_019demo426", "sk-ant-demo-secret-999999", "relay.example.internal", "internal-demo-biz"):
                self.assertNotIn(secret, msg)

    def test_claude_stream_http_421_not_misreported_and_sanitized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            fake_bin = ws / "fake_claude_421.py"
            raw_err = (
                'API Error: 421 {"type":"error","error":{"type":"subscription_expired",'
                '"message":"Your subscription has expired. trace_id=trace_demo421 '
                'Authorization: Bearer demo-bearer-token-888888 https://proxy.example.internal/anthropic"}}'
            )
            _write_fake_claude_script(
                fake_bin,
                [
                    {"type": "system", "subtype": "init", "session_id": "sess-421"},
                    {"type": "assistant", "message": {"content": [{"type": "text", "text": raw_err}]}},
                    {"type": "result", "session_id": "sess-421", "is_error": True, "result": raw_err},
                ],
                exit_code=1,
            )
            claude_client.clear_task_session("t-421")
            with self.assertRaises(Problem) as ctx:
                claude_client.run_claude_stream_turn(
                    claude_bin=str(fake_bin),
                    tid="t-421",
                    prompt="verify",
                    work_dir=str(ws),
                    full_local=False,
                    env=dict(os.environ),
                    is_review=True,
                )
            msg = str(ctx.exception)
            self.assertEqual(ctx.exception.status, 421)
            self.assertIn("HTTP 421", msg)
            self.assertIn("订阅", msg)
            self.assertNotIn("验收结果格式错误", msg)
            for secret in ("trace_demo421", "demo-bearer-token-888888", "proxy.example.internal"):
                self.assertNotIn(secret, msg)

    def test_finalize_stage_result_distinguishes_provider_errors_valid_json_and_malformed_json(self) -> None:
        # 1. HTTP 426 raw text reaching _finalize_stage_result (e.g. text-mode fallback exit 0)
        with self.assertRaises(Problem) as ctx_426:
            agents._finalize_stage_result(
                'API Error: 426 {"error":{"message":"Upgrade Required req_demo426 sk-secret-abc123"}}',
                True,
                runner="claude",
            )
        self.assertEqual(ctx_426.exception.status, 426)
        self.assertIn("HTTP 426", str(ctx_426.exception))
        self.assertNotIn("验收结果格式错误", str(ctx_426.exception))
        self.assertNotIn("req_demo426", str(ctx_426.exception))
        self.assertNotIn("sk-secret-abc123", str(ctx_426.exception))

        # 2. HTTP 421 raw text reaching _finalize_stage_result
        with self.assertRaises(Problem) as ctx_421:
            agents._finalize_stage_result(
                'HTTP 421: subscription expired (request_id=req_demo421)',
                True,
                runner="claude",
            )
        self.assertEqual(ctx_421.exception.status, 421)
        self.assertIn("HTTP 421", str(ctx_421.exception))
        self.assertNotIn("验收结果格式错误", str(ctx_421.exception))
        self.assertNotIn("req_demo421", str(ctx_421.exception))

        # 3. Valid pass=True JSON (even when output mentions HTTP 426 / 421)
        ok_res = agents._finalize_stage_result(
            '{"pass": true, "output": "已核验 HTTP 426 与 HTTP 421 错误处理全部通过"}',
            True,
            runner="claude",
        )
        self.assertIs(ok_res["pass"], True)
        self.assertIn("HTTP 426", ok_res["output"])

        # 4. Valid pass=False JSON mentioning HTTP 426 / 421 in review findings
        fail_res = agents._finalize_stage_result(
            '核验说明：\n```json\n{"pass": false, "need_input": false, "output": "仍缺少 HTTP 421 回归测试"}\n```',
            True,
            runner="codex",
        )
        self.assertIs(fail_res["pass"], False)
        self.assertIn("HTTP 421", fail_res["output"])

        # 5. Genuine malformed JSON still reports format error
        with self.assertRaises(Problem) as ctx_bad:
            agents._finalize_stage_result("这是一段没有 JSON 的普通验收回复", True, runner="claude")
        self.assertEqual(str(ctx_bad.exception), "验收结果格式错误，保留上一阶段产物")

        with self.assertRaises(Problem) as ctx_broken:
            agents._finalize_stage_result('{"pass": true, "output": ', True, runner="claude")
        self.assertEqual(str(ctx_broken.exception), "验收结果格式错误，保留上一阶段产物")

        # 6. Valid non-error JSON missing boolean pass still reports missing conclusion
        with self.assertRaises(Problem) as ctx_nopass:
            agents._finalize_stage_result('{"output": "看起来没问题"}', True, runner="claude")
        self.assertEqual(str(ctx_nopass.exception), "缺少验收结论")

    def test_provider_errors_block_without_blind_retry_preserve_artifacts_and_allow_safe_review_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            with st.tx() as db:
                cid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "验证独立验收错误恢复",
                        "body": "输出交付草稿并完成独立验收",
                        "criteria": "交付物完整并通过独立验收",
                        "flow": "brief",
                        "agent": "codex",
                    },
                )
                db.execute("UPDATE candidates SET reviewer='claude' WHERE id=?", (cid,))
                confirm(db, [{"id": cid, "version": 1}])
                # Stage 0: execute with codex and create a real workspace artifact
                j0 = claim(db, {"codex", "claude", "antigravity"})
                self.assertIsNotNone(j0)
                self.assertEqual(j0["stage"], 0)
                self.assertEqual(j0["runner"], "codex")
                ws_dir = artifacts.task_workspace(st.root, "personal", cid)
                art_file = ws_dir / "deliverable.md"
                art_file.write_text("# Stage 0 Deliverable\nVerified draft content.\n", encoding="utf-8")
                artifacts.scan_and_sync_artifacts(db, st.root, "personal", cid, stage=0, round_no=1, include_abs=False)
                finish(db, j0, result={"output": "阶段一完整交付草稿内容"})

                # Stage 1: claim acceptance with claude
                j1 = claim(db, {"codex", "claude", "antigravity"})
                self.assertIsNotNone(j1)
                self.assertEqual(j1["stage"], 1)
                self.assertEqual(j1["runner"], "claude")

                # Simulate HTTP 426 provider error during acceptance
                err_426 = agents.classify_provider_error(
                    'API Error: 426 {"error":{"message":"client version outdated"}}',
                    runner="claude",
                    is_review=True,
                )
                self.assertIsNotNone(err_426)
                err_msg = err_426["message"]
                self.assertFalse(is_transient_retryable_error(err_msg))
                self.assertFalse(is_failover_eligible_error(err_msg))
                self.assertIsNone(turn_distill.extract_review_block_question(err_msg, asked_by="claude", stage=1))

                # Also verify HTTP 421 error classification is non-retryable & non-failover
                err_421 = agents.classify_provider_error(
                    'API Error: 421 {"error":{"message":"subscription expired"}}',
                    runner="claude",
                    is_review=True,
                )
                self.assertIsNotNone(err_421)
                self.assertFalse(is_transient_retryable_error(err_421["message"]))
                self.assertFalse(is_failover_eligible_error(err_421["message"]))

                # finish() immediately blocks on stage 1 (no blind auto-retry, no silent failover)
                finish(db, j1, error=err_msg)
                t_blk = db.execute("SELECT * FROM tasks WHERE id=?", (cid,)).fetchone()
                self.assertEqual(t_blk["status"], "blocked")
                self.assertEqual(t_blk["stage"], 1)
                self.assertIn("HTTP 426", t_blk["reason"])
                self.assertNotIn("验收结果格式错误", t_blk["reason"])

                # Stage 0 output and workspace artifact remain intact
                s0_rows = db.execute("SELECT stage, agent, output FROM steps WHERE task=? ORDER BY stage", (cid,)).fetchall()
                self.assertEqual(len(s0_rows), 1)
                self.assertEqual(s0_rows[0]["stage"], 0)
                self.assertEqual(s0_rows[0]["output"], "阶段一完整交付草稿内容")
                self.assertTrue(art_file.exists())
                arts = artifacts.list_task_artifacts(db, st.root, cid, include_abs=False)
                self.assertTrue(any(a.get("rel_path") == "deliverable.md" for a in arts))

                # Enable independent acceptance phase ("独立验收") to verify independent gate enforcement
                db.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                    (f"task_phases:{cid}", json.dumps(["交付草稿", "独立验收"], ensure_ascii=False)),
                )

                # Review recovery info excludes failed claude, excludes prev_runner codex (indep_guard),
                # and never lists paid external model:* or deepseek providers
                rec = get_review_recovery_info(
                    db,
                    cid,
                    available_runners={"claude", "codex", "antigravity", "model:anthropic", "model:openai", "deepseek"},
                )
                self.assertIsNotNone(rec)
                self.assertTrue(rec["can_retry_review"])
                self.assertEqual(rec["stage"], 1)
                self.assertEqual(rec["failed_runner"], "claude")
                self.assertEqual(rec["prev_runner"], "codex")
                self.assertTrue(rec["indep_guard"])
                self.assertEqual(rec["alternative_runners"], ["antigravity"])

                # Reject switching to extra paid model provider
                with self.assertRaises(Problem) as ctx_paid:
                    task_action(
                        db,
                        cid,
                        "retry_review",
                        {
                            "revision": t_blk["revision"],
                            "runner": "model:openai",
                            "_available_runners": {"claude", "codex", "antigravity", "model:openai"},
                        },
                    )
                self.assertEqual(ctx_paid.exception.status, 400)

                # Reject violating independent_reviewer gate (stage 0 was executed by codex)
                with self.assertRaises(Problem) as ctx_indep:
                    task_action(
                        db,
                        cid,
                        "retry_review",
                        {
                            "revision": t_blk["revision"],
                            "runner": "codex",
                            "_available_runners": {"claude", "codex", "antigravity"},
                        },
                    )
                self.assertEqual(ctx_indep.exception.status, 409)

                # Reject unavailable local engine
                with self.assertRaises(Problem) as ctx_unavail:
                    task_action(
                        db,
                        cid,
                        "retry_review",
                        {
                            "revision": t_blk["revision"],
                            "runner": "gemini",
                            "_available_runners": {"claude", "codex", "antigravity"},
                        },
                    )
                self.assertEqual(ctx_unavail.exception.status, 400)

                # Safely retry ONLY acceptance stage with ready local alternative engine (antigravity)
                res_rr = task_action(
                    db,
                    cid,
                    "retry_review",
                    {
                        "revision": t_blk["revision"],
                        "runner": "antigravity",
                        "_available_runners": {"claude", "codex", "antigravity"},
                    },
                )
                self.assertTrue(res_rr["ok"])
                self.assertEqual(res_rr["stage"], 1)
                self.assertEqual(res_rr["runner"], "antigravity")

                # Task is queued at stage 1 (NOT fabricated pass or done), stage 0 steps & artifacts preserved
                t_q = db.execute("SELECT * FROM tasks WHERE id=?", (cid,)).fetchone()
                self.assertEqual(t_q["status"], "queued")
                self.assertEqual(t_q["stage"], 1)
                self.assertIsNone(db.execute("SELECT 1 FROM deliveries WHERE task=?", (cid,)).fetchone())
                self.assertEqual(
                    db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{cid}:1",)).fetchone()[0],
                    "antigravity",
                )

                # Claim & complete acceptance with antigravity
                j2 = claim(db, {"claude", "codex", "antigravity"})
                self.assertIsNotNone(j2)
                self.assertEqual(j2["stage"], 1)
                self.assertEqual(j2["runner"], "antigravity")
                finish(db, j2, result={"pass": True, "output": "由 Antigravity 独立复核通过"})

                t_done = db.execute("SELECT * FROM tasks WHERE id=?", (cid,)).fetchone()
                self.assertEqual(t_done["status"], "done")
                dlv = db.execute("SELECT body FROM deliveries WHERE task=?", (cid,)).fetchone()
                self.assertIsNotNone(dlv)
                self.assertEqual(dlv["body"], "阶段一完整交付草稿内容")
                s1 = db.execute("SELECT agent, output FROM steps WHERE task=? AND stage=1", (cid,)).fetchone()
                self.assertIsNotNone(s1)
                self.assertEqual(s1["agent"], "antigravity")
                self.assertIn("Antigravity", s1["output"])
                # Override cleaned up after acceptance succeeds
                self.assertIsNone(
                    db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{cid}:1",)).fetchone()
                )
                self.assertTrue(art_file.exists())

    def test_retry_review_same_engine_preserves_stage_and_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            with st.tx() as db:
                cid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "修复原引擎后仅重试验收",
                        "body": "写草稿并验收",
                        "criteria": "完整通过",
                        "flow": "brief",
                        "agent": "codex",
                    },
                )
                db.execute("UPDATE candidates SET reviewer='claude' WHERE id=?", (cid,))
                confirm(db, [{"id": cid, "version": 1}])
                j0 = claim(db, {"codex", "claude"})
                finish(db, j0, result={"output": "原阶段产物保留"})
                j1 = claim(db, {"codex", "claude"})
                err_421 = agents.classify_provider_error(
                    "HTTP 421 subscription expired", runner="claude", is_review=True
                )
                finish(db, j1, error=err_421["message"])
                t_blk = db.execute("SELECT * FROM tasks WHERE id=?", (cid,)).fetchone()
                self.assertEqual(t_blk["status"], "blocked")
                self.assertEqual(t_blk["stage"], 1)

                # Simulate a fresh, successful device probe after renewal.
                from workbench import agent_quota
                self.assertIn("claude", agent_quota.get_active_cooldowns(db))
                from workbench import custom_agents
                custom_agents.commit_test_custom_agent_result(db, {"kind":"builtin","id":"claude","name":"Claude"},
                    {"ok":True, "health_status":"healthy", "latency_ms":10})
                # Retry acceptance without changing runner (user renewed subscription manually)
                res_same = task_action(db, cid, "retry_review", {"revision": t_blk["revision"]})
                self.assertTrue(res_same["ok"])
                self.assertEqual(res_same["stage"], 1)
                self.assertEqual(res_same["runner"], "")
                j_retry = claim(db, {"codex", "claude"})
                self.assertIsNotNone(j_retry)
                self.assertEqual(j_retry["stage"], 1)
                self.assertEqual(j_retry["runner"], "claude")
                self.assertEqual(
                    db.execute("SELECT output FROM steps WHERE task=? AND stage=0", (cid,)).fetchone()[0],
                    "原阶段产物保留",
                )

    def test_frontend_review_recovery_wiring_has_no_fake_pass_bypass(self) -> None:
        root = Path(__file__).resolve().parent.parent
        office_js = (root / "static" / "office.js").read_text(encoding="utf-8")
        app_js = (root / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("review_recovery", office_js)
        self.assertIn('data-cmd="retryreview"', office_js)
        self.assertIn("仅重试验收", office_js)
        self.assertIn("case 'retryreview':", app_js)
        self.assertIn("action:'retry_review'", app_js)
        self.assertNotIn("skip_review", office_js)
        self.assertNotIn("force_pass", office_js)


if __name__ == "__main__":
    unittest.main()
