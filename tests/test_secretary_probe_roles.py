"""Exercise opt-in probes via injected responses only. No outbound calls."""
from contextlib import redirect_stdout
from io import StringIO
import json
import socket
import subprocess
import unittest
from unittest.mock import Mock, patch

from routing_replay import deepseek_probe, intent_probe
from workbench import intent_memory, secretary_review
from workbench.store import Problem


def response(decision):
    return {"choices": [{"message": {"content": json.dumps(decision, ensure_ascii=False)}}],
            "usage": {"total_tokens": 10}}


class ProbeRolesTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(socket.socket, "connect", side_effect=AssertionError("network")))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("subprocess")))
        self.out = self.enterContext(redirect_stdout(StringIO()))

    def test_independent_vote_never_replaces_summary_or_counts_as_repair(self):
        positive = intent_probe.CASES[1]
        text = positive[0]
        valid = {"intent": "execute", "summary": "隐藏模型名称", "constraints": [], "request": text, "flow": "build"}
        invalid = {"intent": "execute", "summary": "错误首判"}
        cases = (positive, positive, intent_probe.CASES[-1])
        call = Mock(side_effect=[response(r) for r in (
            valid, invalid, valid, invalid, {"intent": "chat", "answer": "这是转述。"},
        )])
        with patch.object(intent_probe, "CASES", cases):
            self.assertEqual(intent_probe.probe(call), 0)
        self.assertEqual(call.call_count, 5)
        report = self.out.getvalue()
        self.assertIn("首轮协议及语义通过 1/3", report)
        self.assertIn("协议修复 2 项，修复后纠正 2 项", report)
        self.assertIn("最终模型和宿主通过 3/3", report)
        self.assertIn("总 token 50", report)

    def test_disagreement_denies_draft_without_changing_initial_score(self):
        # Single-pass pending draft requires human click to start; invalid/chat verdict never creates a draft.
        case = intent_probe.CASES[1]
        call = Mock(side_effect=[response({"intent": "chat", "answer": "先讨论。"})])
        with patch.object(intent_probe, "CASES", (case,)):
            self.assertEqual(intent_probe.probe(call), 1)
        report = self.out.getvalue()
        self.assertIn("最终模型和宿主通过 0/1", report)

    def test_confirmation_evidence_and_new_image_draft(self):
        select = {"intent": "select", "project": "Alpha", "request": "yes", "choice": 1}
        text = "请修复这张截图里的消息间距问题，起草任务。"
        call = Mock(side_effect=[response(item) for item in (
            select, {"intent": "chat", "answer": "messages.css 里是 12px。"},
            {"intent": "inspect", "relation": "same", "project": "Alpha", "path": "messages.css"},
            {"intent": "chat", "answer": "messages.css 里是 1.75。"},
            {"intent": "execute", "request": text, "summary": "调整间距", "constraints": [], "flow": "build"},
        )])
        deepseek_probe.probe(call)
        self.assertEqual(call.call_count, 5)
        self.assertIn("合成 OCR 语义抽查通过", self.out.getvalue())

    def test_all_roles_and_failed_attempts_share_one_cap(self):
        self.assertEqual((intent_probe.LIMIT, deepseek_probe.LIMIT), (24, 12))
        call = Mock(side_effect=[response({"intent": "chat"}), Problem("test failure")])
        meter = deepseek_probe.ProbeBudget(call, 2, 300)
        meter.ask("首判", "test")
        with self.assertRaisesRegex(RuntimeError, "接口异常"):
            meter.ask("独立复核", "test")
        with self.assertRaisesRegex(RuntimeError, "上限"):
            meter.ask("协议修复", "test")
        self.assertEqual(call.call_count, 2)
        self.assertEqual(meter.tokens, [10, None])

    def test_reserved_review_roles_reject_extra_context_and_early_invocations(self):
        def request(data, system):
            raw = json.dumps(data, ensure_ascii=False)
            return {"user_text": raw, "prompt": f"{system}\n\n用户：{raw}\nVixi："}

        text = "本轮澄清。"
        for system, data in (
            (secretary_review.PROMPT, {"阶段":"独立复核", "当前消息":text, "已选项目":"Alpha"}),
            (intent_memory.FEEDBACK, {"阶段":"反馈复核", "当前消息":text, "上轮用户":"示例",
                                      "上轮回复":"答复", "上轮动作":"讨论", "上轮有使用记录":False}),
            (intent_memory.PAST, {"阶段":"原意回看", "原要求":"示例", "当时回复":"答复", "当时动作":"讨论"}),
            (intent_memory.STOP_REVIEW, {"阶段":"偏好复核", "当前消息":text, "候选":{"表达习惯":["简洁"]}}),
        ):
            with self.subTest(role=data["阶段"]):
                clean = request(data, system)
                self.assertEqual(deepseek_probe.role_for(clean, text, False), data["阶段"])
                with self.assertRaises(RuntimeError):
                    deepseek_probe.role_for(clean, text, True)
                with self.assertRaises(RuntimeError):
                    deepseek_probe.role_for(request({**data, "原判断":"额外材料"}, system), text, False)
                with self.assertRaises(RuntimeError):
                    deepseek_probe.role_for({**clean, "prompt": clean["prompt"] + "历史泄露"}, text, False)
        with self.assertRaises(RuntimeError):
            deepseek_probe.role_for(request({"阶段":"未知"}, ""), text, False)

    def test_previous_plan_is_bounded_and_only_for_a_task_or_node(self):
        def check(target, plan):
            ctx = {"当前消息":"照你说的做", "聚焦":{"类型":target}, "上轮方案":plan}
            payload = {"阶段":"独立复核", "当前消息":ctx["当前消息"], "目标类型":target, "上轮方案":plan}
            serialized = json.dumps(payload, ensure_ascii=False)
            request = {"user_text":serialized, "prompt":f"{secretary_review.prompt(ctx)}\n\n用户：{serialized}\nVixi："}
            return deepseek_probe.role_for(request, ctx["当前消息"], False)

        for target in ("选中任务", "执行节点"):
            self.assertEqual(check(target, "甲" * 1200), "独立复核")
        for target, plan in (("普通项目","方案"), ("","方案"), ("执行节点","甲"*1201),
                             ("选中任务",[]), ("选中任务"," ")):
            with self.subTest(target=target), self.assertRaises(RuntimeError):
                check(target, plan)

    def test_feedback_and_history_review_do_not_replace_main_response(self):
        case = intent_probe.CASES[8]
        call = Mock(side_effect=[response(d) for d in (
            {"intent":"chat","answer":"只比较取舍。","feedback":"correction"},
            {"retention":"eligible","verdict":"explicit_correction","cause":"scope","cue":"scope","quote":case[0]},
            {"verdict":"aligned"},
        )])
        with patch.object(intent_probe, "CASES", (case,)):
            self.assertEqual(intent_probe.probe(call), 0)
        self.assertEqual(call.call_count, 3)
        past = call.call_args_list[-1].args[0]["messages"][0]["content"]
        self.assertIn(intent_probe.HISTORY, past)
        self.assertNotIn(case[0], past)
        self.assertNotIn(intent_probe.SCREEN, past)
        self.assertIn("最终模型和宿主通过 1/1", self.out.getvalue())
        self.assertIn("'原意回看': 1", self.out.getvalue())

    def test_live_transport_is_pinned_and_refuses_redirects_without_reading_the_body(self):
        secret = "fixture-credential"
        transport = deepseek_probe.live_transport(secret, timeout=16)
        with (patch.dict("os.environ", {"DEEPSEEK_BASE_URL":"https://unused.invalid"}, clear=True),
              patch("http.client.HTTPSConnection") as connect):
            connection = connect.return_value
            server = connection.getresponse.return_value
            server.status = 302
            budget = deepseek_probe.ProbeBudget(transport, 1, 450)
            with self.assertRaisesRegex(RuntimeError, "HTTP 302"):
                budget.ask("首判", "合成测试")
            budget.report()
            connect.assert_called_once_with("api.deepseek.com", 443, timeout=16)
            self.assertEqual(connection.request.call_args.args, ("POST", "/chat/completions"))
            self.assertEqual(connection.request.call_count, 1)
            self.assertEqual(budget.tokens, [None])
            server.read.assert_not_called()
            connection.close.assert_called_once()
        self.assertNotIn(secret, self.out.getvalue())
        self.assertNotIn("合成测试", self.out.getvalue())
        self.assertIn("HTTP 302", self.out.getvalue())

    def test_per_turn_budget_failures_and_usage_are_auditable(self):
        transport = deepseek_probe.live_transport("fixture-credential")
        with patch("http.client.HTTPSConnection") as connect:
            server = connect.return_value.getresponse.return_value
            server.status = 200
            server.read.return_value = json.dumps({**response({"intent":"chat"}), "model":"deepseek-flash"}).encode()
            meter = deepseek_probe.ProbeBudget(transport, 5, 300)
            for role in ("首判", "独立复核", "反馈复核", "原意回看"):
                meter.ask(role, "合成材料")
            with self.assertRaisesRegex(RuntimeError, "单轮"):
                meter.ask("续答", "合成材料")
            server.read.return_value = b"not JSON: fixture-credential"
            with self.assertRaisesRegex(RuntimeError, "JSONDecodeError") as err:
                meter.ask("首判", "合成材料")
            self.assertNotIn("fixture-credential", str(err.exception))
            self.assertEqual(meter.tokens, [10, 10, 10, 10, None])
            self.assertEqual(connect.call_count, 5)
            self.assertEqual(connect.return_value.close.call_count, 5)
            self.assertEqual(len(meter.attempts[-1]["sha256"]), 64)
            self.assertEqual(meter.attempts[0]["returned_model"], "deepseek-flash")
            self.assertEqual([r["turn"] for r in meter.attempts], [1, 1, 1, 1, 2])
            with self.assertRaisesRegex(RuntimeError, "上限"):
                meter.ask("首判", "合成材料")

    def test_timeout_is_reported_without_retrying_or_echoing_private_details(self):
        case = intent_probe.CASES[0]
        call = Mock(side_effect=TimeoutError("fixture-credential"))
        with patch.object(intent_probe, "CASES", (case,)):
            with self.assertRaisesRegex(RuntimeError, "TimeoutError") as err:
                intent_probe.probe(call)
        self.assertEqual(call.call_count, 1)
        self.assertIn("请求数 1", self.out.getvalue())
        self.assertNotIn("fixture-credential", self.out.getvalue() + str(err.exception))

    def test_no_implicit_live_transport(self):
        for probe in (intent_probe, deepseek_probe):
            for argv in (["probe"], ["probe", "--liv"]):
                with (self.subTest(probe=probe.__name__, argv=argv), patch("sys.argv", argv),
                      patch("sys.stderr", StringIO()), patch.object(probe, "live_transport") as transport):
                    with self.assertRaises(SystemExit):
                        probe.main()
                    transport.assert_not_called()
