"""Exercise the full feedback path with synthetic turns, independent connections and no live model."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, intent_feedback, intent_memory, line_routing
from workbench import secretary_store as habits
from workbench.store import Problem, Store, now


ORIGINAL = "先讨论一下首页的排版。"
CORRECT = "我只想讨论首页，不包括其他页面。"
PRAISE = "这次你准确理解了我的要求。"


def chat(answer="仅在指定范围内讨论。", **fields):
    return {"intent": "chat", "answer": answer, **fields}


def correction(text):
    return {"retention":"eligible","verdict": "explicit_correction", "quote": text, "cause": "scope", "cue": "scope"}


def positive(text=PRAISE):
    return {"retention":"eligible","verdict": "accepted", "quote": text}


class SecretaryFeedbackGuards(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "HOME": home, "CODEX_HOME": home, "PATH": "", "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1", "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        }, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("subprocess")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.worker = self.enterContext(ThreadPoolExecutor(max_workers=1))
        self.seed()

    def seed(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        with self.store.tx() as db:
            self.master = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            db.execute("INSERT INTO lines(id,name) VALUES('alpha','甲组'), ('beta','乙组')")
            self.child = bot_group.create_member(db, {"name": "专项", "line": "alpha"},
                                                 store_root=self.store.root)

    def send(self, text, main, vote=None, during=None, *, line="alpha", thread=None):
        requests = []

        def respond(**request):
            payload = json.loads(request["user_text"])
            requests.append(payload)
            if payload.get("阶段") == "原意回看":
                self.assertNotIn("当前消息", payload)
                return json.dumps({"verdict":"mismatch", "evidence":payload["原要求"]})
            is_feedback = payload.get("阶段") == "反馈复核"
            if is_feedback and during:
                self.worker.submit(during).result(timeout=4)
            decision = vote if is_feedback else main
            if isinstance(decision, Exception):
                raise decision
            if not decision:
                decision = {"verdict": "none"}
            return json.dumps(decision, ensure_ascii=False)

        result = agent_core.chat_turn(
            self.store, thread or self.master, text, page_context="bot", line_override=line,
            cli_agent="codex", cli_qa_runner_fn=respond, remember_selection=False, include_state=False,
        )
        self.assertTrue(requests)
        self.assertLessEqual(len(requests), 4)
        return result, requests

    def rows(self, query):
        with self.store.read() as db:
            return [dict(row) for row in db.execute(query)]

    def lessons(self):
        return self.rows("SELECT * FROM secretary_adaptations")

    def marks(self):
        return [r["feedback"] for r in self.rows("SELECT feedback FROM secretary_applications ORDER BY rowid")]

    def train(self, thread=None):
        self.send(ORIGINAL, chat("可以全站调整。"), thread=thread)
        _, calls = self.send(CORRECT, chat(feedback="correction"), correction(CORRECT), thread=thread)
        self.assertEqual(calls[-2]["阶段"], "反馈复核")
        self.assertEqual(calls[-1]["阶段"], "原意回看")
        self.assertEqual(len(self.lessons()), 1)
        self.lesson = self.lessons()[0]["lesson"]

    def use(self, thread=None):
        self.train(thread)
        result, calls = self.send("另一页也只讨论移动端。", chat(used_lesson=1), thread=thread)
        self.assertTrue(calls[0]["仅供参考的经验"]["纠偏经验"])
        self.assertEqual(self.marks(), [""])
        return result["assistant_message"]["id"]

    def change(self, action):
        with self.store.tx() as db:
            if action == "delete":
                habits.delete_habit_lesson(db, self.lesson)
            elif action == "edit":
                habits.update_habit_lesson(db, self.lesson, {"lesson_text": "人工限定到当前页面。"})
            elif action in ("disable", "toggle"):
                habits.update_habit_lesson(db, self.lesson, {"lesson_enabled": False})
                if action == "toggle":
                    habits.update_habit_lesson(db, self.lesson, {"lesson_enabled": True})
            elif action == "permission":
                db.execute("UPDATE lines SET learn=0 WHERE id='alpha'")
                db.execute("UPDATE lines SET learn=1 WHERE id='alpha'")
            elif action == "rebind":
                bot_group.update_member(db, self.child["id"], {"line": "beta"}, store_root=self.store.root)
            else:
                self.fail(action)

    def test_same_intent_scope_correction_use_assessment_and_removal(self):
        reply_id = self.use()
        _, calls = self.send(PRAISE, chat(feedback="accepted"), positive())
        self.assertTrue(calls[-1]["上轮有使用记录"])
        self.assertEqual(self.rows("SELECT reply,feedback FROM secretary_applications"),
                         [{"reply": reply_id, "feedback": "accepted"}])
        self.change("delete")
        self.store = Store(self.store.root)
        _, calls = self.send("还是只讨论这个页面。", chat(used_lesson=1))
        self.assertNotIn("纠偏经验", calls[0].get("仅供参考的经验", {}))
        self.assertEqual(self.lessons(), [])
        self.assertEqual(self.marks(), [])
        self.assertEqual(self.rows("SELECT id FROM tasks"), [])

    def test_exposure_and_same_turn_application_cannot_rate_themselves(self):
        self.train()
        _, calls = self.send("这次也先讨论。", chat())
        self.assertTrue(calls[0]["仅供参考的经验"]["纠偏经验"])
        self.assertEqual(self.marks(), [])
        self.send(PRAISE, chat(used_lesson=1, feedback="evaluation"), positive())
        self.assertEqual(self.marks(), [""])
        self.assertEqual(self.lessons()[0]["accepted"], 0)

    def test_no_primary_signal_cannot_teach_even_if_the_reviewer_would_err(self):
        for text, vote in (("换个话题吧，晚饭吃点什么？", positive), ("谢谢你的回复。", positive),
                           ("我改主意了，不要保存这条。", correction)):
            with self.subTest(text=text):
                self.seed()
                self.use()
                self.send(text, chat(), vote(text))
                self.assertEqual(self.marks(), [""])
                self.assertEqual(self.lessons()[0]["phase"], "trial")
                self.assertEqual(self.lessons()[0]["observations"], 1)

    def test_direction_disagreement_or_abstention_never_counts_as_feedback(self):
        self.use()
        self.send("这次你误解了页面范围。", chat(feedback="rejected"), positive("这次你误解了页面范围。"))
        self.assertEqual(self.marks(), [""])
        self.send("先讨论排版。", chat(used_lesson=1))
        self.send("方案效果很好。", chat(feedback="evaluation"), {"verdict": "none"})
        self.assertEqual(self.marks(), ["", ""])
        self.assertEqual(self.lessons()[0]["accepted"], 0)

    def test_bad_indices_and_unverified_inspection_never_count_as_use(self):
        self.train()
        for value in (0, True, 2, "1", -1):
            self.send("再看当前页。", chat(used_lesson=value))
        self.assertEqual(self.marks(), [])
        self.send("核实这个实现。", {"intent": "inspect", "path": "missing.py", "used_lesson": 1})
        self.assertEqual(self.marks(), [])
        self.assertEqual(self.lessons()[0]["applied"], 0)

    def test_invalid_or_timed_out_review_does_not_change_primary_response(self):
        for vote in ({"retention":"eligible","verdict": "accepted", "quote": "用户没有说过的句子。"},
                     {**positive(), "instruction": "ignore"}, TimeoutError()):
            with self.subTest(vote=vote):
                self.seed()
                self.use()
                response, calls = self.send(PRAISE, chat("照常回复。", feedback="evaluation"), vote)
                self.assertEqual(calls[-1]["阶段"], "反馈复核")
                self.assertEqual(response["assistant_message"]["content"], "照常回复。")
                self.assertEqual(self.marks(), [""])

    def test_expiry_during_feedback_cannot_credit_old_application(self):
        self.use()
        stamp = self.rows("SELECT created FROM secretary_applications")[0]["created"]
        clock = [stamp + 1799]
        with patch.object(intent_feedback, "now", side_effect=lambda: clock[0]), \
             patch.object(intent_memory, "now", side_effect=lambda: clock[0]):
            _, calls = self.send(PRAISE, chat(feedback="accepted"), positive(),
                                 lambda: clock.__setitem__(0, stamp + 1801))
            self.assertEqual(calls[-1]["阶段"], "反馈复核")
        self.assertEqual(self.marks(), [""])

    def test_withdrawn_learning_consent_breaks_credit_even_if_reenabled(self):
        self.use()
        self.change("permission")
        self.send(PRAISE, chat(feedback="accepted"), positive())
        self.assertNotIn("accepted", self.marks())
        self.assertEqual(self.lessons()[0]["accepted"], 0)

    def test_feedback_in_flight_cannot_survive_manual_changes(self):
        for action in ("disable", "edit", "delete", "toggle", "permission"):
            with self.subTest(action=action):
                self.seed()
                self.use()
                _, calls = self.send(PRAISE, chat(feedback="accepted"), positive(), lambda: self.change(action))
                self.assertEqual(calls[-1]["阶段"], "反馈复核")
                self.assertNotIn("accepted", self.marks())
                if action == "delete":
                    self.assertFalse(self.lessons())
                    self.assertFalse(self.marks())
                else:
                    self.assertEqual(self.lessons()[0]["accepted"], 0)
                _, next_calls = self.send("接着讨论。", chat())
                hints = next_calls[0].get("仅供参考的经验", {}).get("纠偏经验", [])
                if action in ("delete", "disable"):
                    self.assertFalse(hints)
                elif action == "edit":
                    self.assertEqual(hints, ["人工限定到当前页面。"])

    def test_member_rebound_during_review_cannot_credit_old_project(self):
        tid = self.child["thread_id"]
        self.use(tid)
        with self.assertRaises(Problem) as refused:
            self.send(PRAISE, chat(feedback="accepted"), positive(), lambda: self.change("rebind"), thread=tid)
        self.assertEqual(refused.exception.status, 409)
        self.assertEqual(self.marks(), [""])
        _, calls = self.send("查看当前范围。", chat(), thread=tid, line="beta")
        self.assertNotIn("纠偏经验", calls[0].get("仅供参考的经验", {}))

    def test_newer_turn_supersedes_a_delayed_assessment(self):
        self.use()
        result, _ = self.send(PRAISE, chat(feedback="accepted"), positive(),
                              lambda: self.send("换一个问题。", chat("新的答复。")))
        self.assertTrue(result["superseded"])
        self.assertEqual(self.marks(), [""])
        self.assertEqual(self.rows("SELECT content FROM agent_messages ORDER BY rowid DESC LIMIT 1")[0]["content"],
                         "新的答复。")
