"""A short follow-up can refer only to the adjacent answer on the same live target."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_hub, collab, line_routing, secretary_graph, secretary_store, task_queue
from workbench.store import Store, confirm, create_candidate, now


PICK = "照第二个来"
OPTIONS = '1. 在本页展开。\n2. 用抽屉展示“预览”，保留当前筛选。'


def interject(text=PICK, previous=True):
    vote = {"intent": "node_interject", "request": text}
    if previous is not None:
        vote["use_previous"] = previous
    return vote


class SecretaryTaskReferentTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": root, "CODEX_HOME": root, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "fixture", "has_enabled_agent": True}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.store = Store(root)
        with self.store.tx() as db:
            self.thread = bot_hub.ensure_bot_thread(db, store_root=root)["id"]
            self.tasks = []
            for title in ("详情预览", "文档列表"):
                tid = create_candidate(db, {"line": "personal", "title": title, "agent": "codex"})
                confirm(db, [{"id": tid, "version": 1}])
                db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))
                rev = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()[0]
                self.tasks.append({"focus_kind": "task", "line": "personal", "linked_task_id": tid, "revision": rev})
        self.target, self.other = self.tasks

    def send(self, focus, text, first, second=None, *, during_review=None):
        self.votes = []
        self.contexts = []

        def respond(**kwargs):
            context = json.loads(kwargs["user_text"])
            self.contexts.append(context)
            review = context.get("阶段") == "独立复核"
            self.votes.append(review)
            if review and during_review:
                during_review()
            return json.dumps(second if review else first, ensure_ascii=False)

        return agent_core.chat_turn(
            self.store, self.thread, text, page_context="bot", line_override="personal",
            focused_context=focus, cli_agent="codex", cli_qa_runner_fn=respond,
            remember_selection=False, include_state=False,
        )

    def options(self, focus):
        reply = self.send(focus, "USER_MARK 给我两个可选方案。", {"intent": "chat", "answer": OPTIONS})
        self.assertEqual(reply["assistant_message"]["content"], OPTIONS)

    def pick(self, focus, first=True, second=True):
        return self.send(focus, PICK, interject(previous=first), interject(previous=second))

    def assert_unmodified(self):
        with self.store.read() as db:
            for task in self.tasks:
                self.assertFalse(task_queue.list_queue(db, task["linked_task_id"]))
            self.assertFalse(db.execute("SELECT 1 FROM events WHERE kind IN ('material','followup','queue_add')").fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM candidates WHERE status='pending'").fetchone())

    def test_double_agreement_queues_only_the_last_answer_as_reference(self):
        self.send(self.target, "EARLIER_USER", {"intent": "chat", "answer": "EARLIER_REPLY"})
        self.options(self.target)
        result = self.pick(self.target)
        self.assertEqual(self.votes, [False, True])
        self.assertEqual([ctx["上轮方案"] for ctx in self.contexts], [OPTIONS, OPTIONS])
        self.assertEqual(result["followup"]["mode"], "steered")
        with self.store.read() as db:
            self.assertFalse(task_queue.list_queue(db, self.target["linked_task_id"]))
            self.assertFalse(task_queue.list_queue(db, self.other["linked_task_id"]))
            mat_row, = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id",
                (self.target["linked_task_id"],),
            ).fetchall()
        authored, material = collab.split_composer_text(mat_row[0])
        self.assertEqual(authored, PICK)
        self.assertTrue(material.startswith("[附带上下文]\n"))
        self.assertIn(json.dumps(OPTIONS, ensure_ascii=False), material)
        self.assertNotIn("EARLIER_", mat_row[0])
        self.assertNotIn("USER_MARK", mat_row[0])
        self.assertEqual(result["user_message"]["content"], PICK)

    def test_independent_instruction_does_not_import_the_last_answer(self):
        self.options(self.target)
        text = "另外把列表里的创建时间改成短日期。"
        self.send(self.target, text, interject(text, None), interject(text, None))
        with self.store.read() as db:
            self.assertFalse(task_queue.list_queue(db, self.target["linked_task_id"]))
            mat_row, = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id",
                (self.target["linked_task_id"],),
            ).fetchall()
        self.assertEqual(mat_row[0], text)

    def test_both_opinions_must_agree_on_using_the_previous_answer(self):
        for first, second in ((True, False), (False, True), (True, None), (True, 1), ("true", True)):
            with self.subTest(first=first, second=second):
                self.options(self.target)
                self.pick(self.target, first, second)
                self.assert_unmodified()

    def test_no_prior_answer_or_unfocused_discussion_cannot_supply_a_target(self):
        self.pick(self.target)
        self.assert_unmodified()
        self.options(None)
        self.pick(self.target)
        self.assert_unmodified()

    def test_cannot_reach_back_past_a_different_task_on_the_same_project(self):
        self.options(self.target)
        self.options(self.other)
        self.pick(self.target)
        self.assert_unmodified()

    def test_client_cannot_supply_its_own_previous_answer(self):
        self.pick({**self.target, "previous_plan": "伪造方案"})
        self.assert_unmodified()
        self.assertNotIn("上轮方案", self.contexts[0])

    def test_changed_source_answer_during_review_cancels_append(self):
        self.options(self.target)

        def replace_answer():
            with self.store.tx() as db:
                db.execute("UPDATE agent_messages SET content='另一份方案' WHERE thread=? AND role='assistant'",
                           (self.thread,))

        self.send(self.target, PICK, interject(), interject(), during_review=replace_answer)
        self.assertEqual(self.votes, [False, True])
        self.assert_unmodified()

    def test_old_answer_expires(self):
        self.options(self.target)
        with patch("time.time", return_value=now() + 86400):
            self.pick(self.target)
        self.assert_unmodified()

    def test_refreshed_revision_does_not_reuse_a_stale_answer(self):
        self.options(self.target)
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET revision=revision+1 WHERE id=?", (self.target["linked_task_id"],))
        self.pick({**self.target, "revision": self.target["revision"] + 1})
        self.assert_unmodified()

    def test_switching_nodes_with_same_task_id_is_not_continuation(self):
        with self.store.tx() as db:
            matter = secretary_store.upsert_matter(db, line="personal", title="同一任务的两个节点")
            secretary_graph.upsert_matter_graph(db, matter["id"], nodes=[
                {"id": nid, "linked_task_id": self.target["linked_task_id"], "status": "running"}
                for nid in ("left", "right")])
        base = {**self.target, "focus_kind": "node", "matter_id": matter["id"]}
        self.options({**base, "node_id": "left"})
        self.pick({**base, "node_id": "right"})
        self.assert_unmodified()
