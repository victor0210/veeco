"""Live decision queries use scoped sources without confirming, syncing or reassigning anything."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, secretary_prep, secretary_pulse as pulse, secretary_store as ss
from workbench.store import Store, confirm, create_candidate, now, uid


class SecretaryDecisionTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": root, "CODEX_HOME": root, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("external process")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "fixture"}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.store = Store(root)
        with self.store.tx() as db:
            db.executemany("INSERT INTO lines(id,name) VALUES(?,?)", [("a", "Alpha"), ("b", "Bravo")])
            self.master = bot_hub.ensure_bot_thread(db, store_root=root)["id"]
            self.child = bot_group.create_member(db, {"name": "独立助手"}, store_root=root)

    def item(self, db, title, state="pending", reason="", line="a"):
        tid = create_candidate(db, {"line": line, "title": title, "flow": "brief"})
        if state != "pending":
            confirm(db, [{"id": tid, "version": 1}])
            db.execute("UPDATE tasks SET status=?,reason=? WHERE id=?", (state, reason, tid))
        if state == "done":
            db.execute("INSERT INTO deliveries(task,body,hash,created) VALUES(?,'合成交付','',?)", (tid, now()))
            db.execute("INSERT INTO meta VALUES(?, '1')", ("verify:explicit:" + tid,))
        return tid

    def query(self, slots=("decisions",), *, line="a", member=None):
        with self.store.tx() as db:
            before = db.total_changes
            request = pulse.WorkspaceRequest(slots, line)
            text, cards = agent_core._workspace_reply(db, self.store.root, request,
                thread_id=member["thread_id"] if member else self.master, message_id="",
                line="" if member else line, text="", has_context=False)
            self.assertEqual(before, db.total_changes)
            self.assertTrue(all(card.get("type") == "a2ui" and "kind" not in card for card in cards))
            return text, cards

    def agenda(self, cards):
        agenda, = [card["props"] for card in cards if card["component"] == "veeco.today_agenda"]
        self.assertFalse(any(item["kind"] == "matter_verify" for item in agenda["items"]))
        return agenda

    def test_pending_and_verified_projection_are_two_distinct_actions(self):
        with self.store.tx() as db:
            draft = self.item(db, "导出设置")
            done = self.item(db, "移动布局", "done")
            db.execute("INSERT INTO meta VALUES(?, '1')", ("ack:task:" + done,))
            projection = ss.upsert_matter(db, line="a", sub_bucket="verify", title="重复投影", source_fingerprint="task:" + done)
            ss.link_source_to_matter(db, projection["id"], "task", done)
            hidden = self.item(db, "已归档草案")
            db.execute("INSERT INTO meta VALUES(?, '1')", ("archive:candidate:" + hidden,))
            ss.upsert_matter(db, line="b", title="跨线事项", sub_bucket="decision")
        text, cards = self.query()
        self.assertIn("Alpha", text)
        self.assertIn("2 项", text)
        self.assertIn("确认", text)
        self.assertIn("验收", text)
        self.assertIn("下一步", text)
        agenda = self.agenda(cards)
        self.assertEqual(agenda["verify_count"], 2)
        self.assertEqual({item["task_id"] for item in agenda["items"]}, {draft, done})
        self.assertIn(projection["id"], [item["matter_id"] for item in agenda["items"]])
        for excluded in ("跨线事项", "已归档草案", "重复投影"):
            self.assertNotIn(excluded, text + str(cards))

    def test_stale_links_never_revive_accepted_confirmed_or_archived_work(self):
        with self.store.tx() as db:
            for state, key in (("done", "ack:done:"), ("done", "archive:task:"), ("running", "")):
                tid = self.item(db, "不再待审", state)
                if key:
                    db.execute("INSERT INTO meta VALUES(?, '1')", (key + tid,))
                ss.upsert_matter(db, line="a", title="过时卡片", sub_bucket="verify" if key else "decision",
                                 source_fingerprint=("task:" if key else "cand:") + tid)
        text, cards = self.query()
        self.assertIn("暂无", text)
        self.assertEqual(cards, [])

    def test_waiting_for_a_person_does_not_include_sleeping_jobs(self):
        with self.store.tx() as db:
            for reason in ("agent_question", "plan_confirm", "timer"):
                self.item(db, reason, "waiting", reason)
            manual = ss.upsert_matter(db, line="a", title="选发布日期", sub_bucket="decision")
        text, cards = self.query(("running", "decisions"))
        self.assertIn("3 项", text)
        self.assertIn("等待中", text)
        agenda = self.agenda(cards)
        self.assertEqual({i["title"] for i in agenda["items"]}, {"agent_question", "plan_confirm", "选发布日期"})
        self.assertIn(manual["id"], [i["matter_id"] for i in agenda["items"]])

    def test_unbound_bot_isolated_by_source_and_passive_cards_never_grant_ownership(self):
        with self.store.tx() as db:
            mine = self.item(db, "本助手交付", "done")
            other = self.item(db, "同线他人")
            cards = [{"kind": "bot_task", "id": mine}, {"kind": "task", "id": other},
                     {"type": "a2ui", "component": "veeco.task_status", "props": {"kind": "candidate", "id": other}}]
            db.execute("INSERT INTO agent_messages(id,thread,role,content,cards,created) VALUES(?,?,?,?,?,?)",
                       (uid(), self.child["thread_id"], "assistant", "回放", json.dumps(cards), now()))
            shared = ss.upsert_matter(db, line="a", title="混合归属", sub_bucket="verify")
            ss.link_source_to_matter(db, shared["id"], "task", mine)
            ss.link_source_to_matter(db, shared["id"], "candidate", other)
        text, cards = self.query(member=self.child)
        self.assertEqual([i["title"] for i in self.agenda(cards)["items"]], ["本助手交付"])
        for hidden in ("同线他人", "混合归属", other):
            self.assertNotIn(hidden, text + str(cards))
        self.assertFalse(self.query(member=self.child, line="b")[1])

    def test_today_combination_deduplicates_projections_without_sync(self):
        with self.store.tx() as db:
            tid = self.item(db, "演示草案")
            ss.upsert_matter(db, line="a", sub_bucket="decision", title="演示草案", source_fingerprint="cand:" + tid)
        with patch.object(secretary_prep, "sync_matters_from_sources") as sync:
            text, cards = self.query(("today", "decisions"))
        sync.assert_not_called()
        self.assertNotIn("已清空", text)
        self.assertEqual(len(self.agenda(cards)["items"]), 1)

    def test_authoritative_sources_survive_an_older_candidate_projection(self):
        with self.store.tx() as db:
            task = self.item(db, "等待计划", "waiting", "plan_confirm")
            ss.upsert_matter(db, line="a", bucket="archived", sub_bucket="archived",
                             title="旧草案", source_fingerprint="cand:" + task)
            same = self.item(db, "等待计划")
            ss.upsert_matter(db, line="a", sub_bucket="urgent", title="紧急草案", source_fingerprint="cand:" + same)
        text, cards = self.query(("today", "decisions"))
        self.assertIn("2 项", text)
        self.assertCountEqual([i["task_id"] for i in self.agenda(cards)["items"]], [task, same])

    def test_live_chat_queries_local_data_once_without_promoting_cards_to_ownership(self):
        with self.store.tx() as db:
            mine = self.item(db, "待议样例")
            self.item(db, "外线样例", line="b")
        calls = []

        def route(**kwargs):
            calls.append(kwargs["user_text"])
            return '{"intent":"workspace","slots":["decisions"]}'

        result = agent_core.chat_turn(self.store, self.master, "有什么要我决定？", page_context="bot",
                                      line_override="a", cli_agent="codex", cli_qa_runner_fn=route,
                                      include_state=False, remember_selection=False)
        self.assertEqual(len(calls), 1)
        answer = result["assistant_message"]
        self.assertEqual([r["task_id"] for r in self.agenda(answer["cards"])["items"]], [mine])
        self.assertNotIn("外线样例", json.dumps(answer, ensure_ascii=False))
        with self.store.read() as db:
            self.assertFalse(db.execute("SELECT 1 FROM tasks").fetchone())
            self.assertNotIn(mine, pulse._owned_workspace(db, {"id": "master"}, "a").items)
