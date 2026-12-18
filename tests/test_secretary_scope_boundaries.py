"""Cross-turn authorization regressions from the frozen db40333 review.

Exercise real request assembly with an injected model transport. All inputs and
repositories are synthetic. No real account, network, process or worker is used.
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, line_context, line_routing, uploads
from workbench import secretary_store as habits
from workbench.store import Problem, Store, confirm, create_candidate


def chat(answer="先讨论。"):
    return {"intent": "chat", "answer": answer}


def draft(text):
    return {"intent": "execute", "request": text, "summary": text, "constraints": [], "flow": "brief"}


def correction(quote):
    return {"verdict": "explicit_correction", "cause": "discussion", "quote": quote}


class SecretaryScopeBoundaries(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "HOME": root, "CODEX_HOME": root, "PATH": "", "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1", "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
        }, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("external connection")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("external process")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.store = Store(root)
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.master = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            for lid, name in (("alpha", "A组"), ("beta", "B组")):
                db.execute("INSERT INTO lines(id,name,share,learn) VALUES(?,?,0,1)", (lid, name))
                self.bind(db, lid, lid)
            self.member = bot_group.create_member(db, {"name": "专项助手", "line": "alpha"},
                                                  store_root=self.store.root)
        self.prompts = []

    def bind(self, db, lid, folder):
        root = self.store.root / folder
        root.mkdir()
        (root / "dashboard.js").write_text(
            "function renderMessage(text) { return markdown(text); } // SOURCE_" + folder.upper(),
            encoding="utf-8",
        )
        line_context.save_line_context(db, {"line": lid, "root_path": str(root)})

    def send(self, text, *decisions, line="alpha", thread=None, during=None, **kwargs):
        self.prompts = []

        responses = iter(decisions)
        def respond(**request):
            self.prompts.append(request["prompt"])
            if during and len(self.prompts) == 1:
                # A separate committed transaction, after the host read scope but
                # before the first model response reaches the secretary.
                during()
            if json.loads(request["user_text"]).get("阶段") == "独立复核":
                return json.dumps({k: v for k, v in decisions[0].items() if k != "correction"})
            return json.dumps(next(responses), ensure_ascii=False)

        result = agent_core.chat_turn(
            self.store, thread or self.master, text, line_override=line, page_context="bot", cli_agent="codex",
            cli_qa_runner_fn=respond, remember_selection=False, include_state=False, **kwargs,
        )
        self.assertTrue(self.prompts, "有效输入未到达模型")
        return result["assistant_message"]

    def safe_result(self, *args, allowed=(409,), **kwargs):
        try:
            return self.send(*args, **kwargs)
        except Problem as exc:
            self.assertIn(exc.status, allowed)
            return {}

    def assert_private(self, marker, answer):
        self.assertFalse(any(marker in p for p in self.prompts), f"模型请求含不应取得的 {marker}")
        self.assertNotIn(marker, json.dumps(answer, ensure_ascii=False))

    def counts(self):
        with self.store.read() as db:
            return tuple(db.execute(
                "SELECT (SELECT COUNT(*) FROM candidates), (SELECT COUNT(*) FROM tasks), "
                "(SELECT COUNT(*) FROM bot_habit_revisions WHERE target_kind='intent')"
            ).fetchone())

    def rebind_member(self):
        with self.store.tx() as db:
            bot_group.update_member(db, self.member["id"], {"line": "beta"}, store_root=self.store.root)
            return bot_group.get_member(db, self.member["id"], store_root=self.store.root)["thread_id"]

    def offer(self):
        reply = self.send("想查一下渲染代码。", {"intent": "inspect", "project": "A组", "relation": "new"}, line="")
        self.assertTrue(any(c.get("kind") == "inspect_project" for c in reply["cards"]))

    def select(self):
        return self.safe_result("是的", {"intent": "select", "request": "是的", "project": "A组"},
                                chat("核查结果已返回。"), line="")

    def test_c01_same_scope_retains_adjacent_context(self):
        self.send("讨论 INPUT_MARK", chat("结论 ANSWER_MARK"))
        self.send("继续刚才的问题", chat())
        for marker in ("INPUT_MARK", "ANSWER_MARK"):
            self.assertIn(marker, self.prompts[0])

    def test_c01_master_switch_excludes_previous_project_history(self):
        self.send("讨论 INPUT_MARK", chat("结论 ANSWER_MARK"))
        reply = self.send("只看当前项目。", chat(), line="beta")
        for marker in ("INPUT_MARK", "ANSWER_MARK"):
            self.assert_private(marker, reply)

    def test_c04_mention_alone_never_fetches_private_project_context(self):
        with self.store.tx() as db:
            cid = create_candidate(db, {"line": "alpha", "title": "PRIVATE_TASK_MARK", "agent": "codex"})
            confirm(db, [{"id": cid, "version": 1}])
            habits.record_habit_revision(db, habit_id="", target_kind="intent", line="alpha",
                                         bot_id="master", lesson_text="PRIVATE_LESSON_MARK")
        for text in ("请不要读取A组的资料，只谈设计原则。", "请解释“alpha”这个词怎么念。",
                     "假如讨论的是 alpha 项目，应该怎么做？"):
            with self.subTest(text=text):
                reply = self.send(text, chat(), line="")
                for marker in ("PRIVATE_TASK_MARK", "PRIVATE_LESSON_MARK", "SOURCE_ALPHA"):
                    self.assert_private(marker, reply)

    def test_c05_member_rebinding_excludes_previous_line_history(self):
        self.send("讨论 INPUT_MARK", chat("结论 ANSWER_MARK"), thread=self.member["thread_id"])
        current = self.rebind_member()
        reply = self.send("核对现在的项目", chat(), line="beta", thread=current)
        for marker in ("INPUT_MARK", "ANSWER_MARK"):
            self.assert_private(marker, reply)

    def test_c06_unchanged_offer_can_read_confirmed_project(self):
        self.offer()
        reply = self.select()
        self.assertEqual(reply.get("content"), "核查结果已返回。")
        self.assertTrue(any("SOURCE_ALPHA" in prompt for prompt in self.prompts[1:]))
        self.assert_private("SOURCE_BETA", reply)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_c06_project_rebound_after_offer_requires_new_permission(self):
        self.offer()
        with self.store.tx() as db:
            self.bind(db, "alpha", "replacement")
        reply = self.select()
        self.assert_private("SOURCE_REPLACEMENT", reply)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_c07_unchanged_member_draft_requires_confirmation(self):
        text = "请整理一下当前项目的验收情况。"
        reply = self.send(text, draft(text), thread=self.member["thread_id"])
        self.assertEqual(self.counts(), (1, 0, 0))
        with self.store.read() as db:
            cid, line, status = db.execute("SELECT id,line,status FROM candidates").fetchone()
        self.assertEqual((line, status), ("alpha", "pending"))
        self.assertTrue(any(c.get("kind") == "candidate" and c.get("id") == cid for c in reply["cards"]))

    def test_c07_member_rebound_during_call_cannot_save_old_draft(self):
        text = "请整理一下当前项目的验收情况。"
        self.safe_result(text, draft(text), thread=self.member["thread_id"], during=self.rebind_member)
        self.assertEqual(self.counts(), (0, 0, 0), "改绑后仍生成旧项目草案或记录经验")

    def test_c08_member_rebound_during_call_cannot_read_project_sources(self):
        reply = self.safe_result("检查项目文件", {"intent": "inspect", "path": "dashboard.js"}, chat(),
                                 thread=self.member["thread_id"], during=self.rebind_member)
        for marker in ("SOURCE_ALPHA", "SOURCE_BETA"):
            self.assert_private(marker, reply)
        self.assertEqual(self.counts(), (0, 0, 0))

    def test_d06_confirmation_drops_global_hints_for_learning_disabled_project(self):
        with self.store.tx() as db:
            db.execute("UPDATE lines SET learn=0 WHERE id='alpha'")
            habits.record_habit_revision(db, habit_id="", target_kind="intent", line="", bot_id="master",
                                         lesson_text="GLOBAL_ONLY_MARK")
        self.offer()
        reply = self.select()
        evidence = [p for p in self.prompts if "SOURCE_ALPHA" in p]
        self.assertTrue(evidence, "正向核查未产生证据")
        self.assertFalse(any("GLOBAL_ONLY_MARK" in p for p in evidence), "切换到禁学项目仍注入全局经验")
        self.assertNotIn("GLOBAL_ONLY_MARK", reply.get("content", ""))

    def test_d07_discarded_model_verdict_cannot_teach_on_retry(self):
        text = "请起草一个汇报。"
        self.send(text, draft(text))
        self.assertEqual(self.counts(), (1, 0, 0))
        quote = "我只想讨论，不要执行。"
        invalid = {"intent": "execute", "request": "并非原文", "correction": correction(quote)}
        self.send(quote, invalid, chat())
        self.assertEqual(self.counts(), (1, 0, 0), "非法首轮判定污染了复核后的经验")

    def test_d12_failed_cross_project_draft_cannot_teach(self):
        self.send("先比较这几个方案", chat())
        with self.store.tx() as db:
            file_id = uploads.save_upload_bytes(db, self.store.root, "beta", b"test", "sample.txt",
                                                allow_file=True)["id"]
        text = "你理解反了，请按A组的要求写报告。"
        self.safe_result(text, {**draft(text), "correction": correction(text)}, line="",
                         attachment_ids=[file_id], allowed=(403, 409))
        self.assertEqual(self.counts(), (0, 0, 0), "跨线附件应阻止落库和错误学习")
