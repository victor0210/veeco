"""Workspace answers must never expand an unbound sub-Bot to the master workbench."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, secretary_pulse, secretary_store
from workbench.store import Store, confirm, create_candidate, now, uid


class WorkspaceScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ, {"HOME": tmp.name, "PATH": "", "CODEX_HOME": tmp.name,
                                                 "APLIOT_AGENT_MODE": "local"}, clear=True))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "demo"}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.store = Store(tmp.name)
        with self.store.tx() as db:
            db.executemany("INSERT INTO lines(id,name) VALUES(?,?)", [("a","Alpha"), ("b","Bravo"), ("c","Other")])
            self.master = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            self.bot = bot_group.create_member(db, {"name":"OnlyMe"}, store_root=self.store.root)
            self.thread = self.bot["thread_id"]
            self.peer = bot_group.create_member(db, {"name":"Peer", "line":"a"}, store_root=self.store.root)
            self.outside = self.item(db, "a", "同线他人任务", "running", self.master)
            self.remote = self.item(db, "b", "其他线完成", "done", self.master)
            self.item(db, "c", "他人未确认", "pending", self.master)

    def card(self, db, thread, kind, item, *, role="assistant"):
        db.execute("""INSERT INTO agent_messages(id,thread,role,content,cards,created)
                      VALUES(?,?,?,?,?,?)""",
                   (uid(), thread, role, "示例", json.dumps([{"kind":kind,"id":item}]), now()))

    def item(self, db, line, title, status, owner, kind=None):
        tid = create_candidate(db, {"line":line, "title":title, "flow":"brief"})
        if status != "pending":
            confirm(db, [{"id":tid, "version":1}])
            db.execute("UPDATE tasks SET status=? WHERE id=?", (status, tid))
        self.card(db, owner, kind or ("candidate" if status=="pending" else "bot_task"), tid)
        return tid

    def query(self, *slots, thread=None, locked="", suggested=""):
        with self.store.tx() as db:
            return agent_core._workspace_reply(
                db, self.store.root, secretary_pulse.WorkspaceRequest(slots, suggested),
                thread_id=thread or self.thread, message_id="", line=locked, text="", has_context=False)

    def ids(self, **opts):
        _, cards = self.query("running","deliverables", **opts)
        return {card["props"]["id"] for card in cards}

    def test_empty_unbound_bot_does_not_inherit_master_tasks_or_project_lists(self):
        self.assertEqual(self.ids(), set())
        self.assertEqual(self.ids(thread=self.master), {self.outside,self.remote})
        text, cards = self.query("today", "projects", "goals")
        self.assertNotIn("全部工作线", text)
        self.assertNotIn("Other", json.dumps(cards))
        self.assertFalse(any(card["props"].get("items") for card in cards))

    def test_owner_is_authoritative_before_line_filtering_and_limits(self):
        with self.store.tx() as db:
            first = self.item(db, "a", "自己的任务", "running", self.thread)
            second = self.item(db, "b", "自己确认的草案", "done", self.thread, "candidate")
            self.card(db, self.thread, "task", self.outside)
            self.card(db, self.thread, "bot_task", self.remote, role="user")
            for index in range(7):
                self.item(db, "b", "更新的同事交付" + str(index), "done", self.peer["thread_id"])
        self.assertEqual(self.ids(), {first, second})
        self.assertEqual(self.ids(suggested="a"), {first})
        self.assertEqual(self.ids(suggested="b"), {second})
        self.assertEqual(self.ids(suggested="c"), set())
        self.assertEqual(self.ids(locked="a"), {self.outside, first})
        self.assertEqual(self.ids(thread=self.peer["thread_id"], locked="a"), {self.outside, first})
        self.assertEqual(self.query("running", thread=self.peer["thread_id"], locked="a", suggested="b")[1], [])

    def test_previous_owned_thread_and_archive_are_respected(self):
        with self.store.tx() as db:
            tid = self.item(db, "a", "旧会话任务", "running", self.thread)
            self.thread = bot_group.new_member_thread(db, self.bot["id"], store_root=self.store.root)["id"]
        self.assertEqual(self.ids(), {tid})
        with self.store.tx() as db:
            db.execute("INSERT INTO meta(key,value) VALUES(?, '1')", ("archive:task:"+tid,))
        self.assertFalse(self.ids())

    def test_briefing_today_and_radar_exclude_other_members_on_the_same_line(self):
        with self.store.tx() as db:
            tid = self.item(db, "a", "自己的排期", "running", self.thread)
            self.item(db, "b", "我的草案", "pending", self.thread)
            for source, title in ((tid, "自己的排期"), (self.outside,"同线他人任务")):
                secretary_store.upsert_matter(db,line="a",bucket="tracking",sub_bucket="running",
                                              title=title,source_fingerprint="task:"+source)
            secretary_store.upsert_matter(db,line="c",bucket="todo",sub_bucket="urgent",title="别组急件")
        for slots in (("today",), ("briefing",), ("today","projects")):
            title, cards = self.query(*slots)
            rendered = title+json.dumps(cards,ensure_ascii=False)
            self.assertIn("自己的排期", rendered)
            for secret in ("同线他人任务","别组急件","Other",self.outside):
                self.assertNotIn(secret, rendered)
        _, cards = self.query("projects")
        projects = {item["line"]:item for item in cards[0]["props"]["items"]}
        self.assertEqual(set(projects),{"a","b"})
        self.assertEqual(projects["a"]["running_count"],1)
        self.assertEqual(projects["b"]["unstarted_count"],1)

    def test_group_and_schedule_titles_do_not_follow_model_suggested_line(self):
        with self.store.tx() as db:
            own = self.item(db, "a", "自有任务", "running", self.thread)
            for n,(title,kind,item,line) in enumerate((
                ("自己会话计划","thread",self.thread,"a"), ("自己任务计划","task",own,"a"),
                ("全局同线计划","thread",self.master,"a"), ("同线其他计划","task",self.outside,"a"),
                ("自己另一线计划","thread",self.thread,"b"),
            )):
                db.execute("""INSERT INTO schedules(id,line,title,instructions,session_kind,session_id,
                              request_key,created,updated) VALUES(?,?,?,'示例',?,?,?,1,1)""",
                           (uid(),line,title,kind,item,str(n)))
        self.assertIn("自己另一线计划", self.query("schedule_list")[0])
        text,_ = self.query("schedule_list",suggested="a")
        for visible in ("自己会话计划","自己任务计划"):
            self.assertIn(visible,text)
        for hidden in ("全局同线计划","同线其他计划","自己另一线计划"):
            self.assertNotIn(hidden,text)
        group,_ = self.query("group",suggested="a")
        self.assertIn("OnlyMe",group)
        self.assertNotIn("Peer",group)

    def test_legacy_status_cannot_forward_all_projects_to_a_second_model_turn(self):
        calls = []
        def classify(**kw):
            calls.append(kw["prompt"])
            return '{"intent":"status"}'
        result = agent_core.chat_turn(self.store, self.thread, "看看现在的情况", page_context="bot",
                                      cli_agent="codex", cli_qa_runner_fn=classify, include_state=False)
        self.assertEqual(len(calls),1)
        self.assertNotIn("同线他人任务", result["assistant_message"]["content"])
        self.assertNotIn("同线他人任务", calls[0])

    def test_unprojected_task_and_pending_draft_do_not_disappear_from_briefing(self):
        with self.store.tx() as db:
            self.item(db, "a", "未投影的自有任务", "running", self.thread)
            self.item(db, "b", "未投影的自有草案", "pending", self.thread)
        for slots in (("briefing",), ("today",)):
            text, cards = self.query(*slots)
            rendered = text + json.dumps(cards, ensure_ascii=False)
            self.assertIn("未投影的自有任务", rendered)
            self.assertIn("未投影的自有草案", rendered)

    def test_stale_matter_cannot_revive_archived_or_unowned_task(self):
        with self.store.tx() as db:
            tid = self.item(db, "a", "归档的任务", "running", self.thread)
            db.execute("INSERT INTO meta VALUES(?, '1')", ("archive:task:" + tid,))
            for item in (tid, self.outside):
                secretary_store.upsert_matter(db, line="a", bucket="tracking", sub_bucket="running",
                    title="失效任务", thread_id=self.thread, source_fingerprint="task:" + item)
        text, cards = self.query("today")
        self.assertNotIn("失效任务", text + json.dumps(cards, ensure_ascii=False))

    def test_chat_project_hint_only_narrows_member_ownership(self):
        with self.store.tx() as db:
            tid = self.item(db, "a", "我的任务", "running", self.thread)
            self.item(db, "b", "不在查询范围", "queued", self.thread)
        prompts = []
        def classify(**kw):
            prompts.append(kw["prompt"])
            return '{"intent":"workspace","project":"Alpha","slots":["running"]}'
        result = agent_core.chat_turn(self.store, self.thread, "Alpha 的任务情况？", page_context="bot",
                                      cli_agent="codex", cli_qa_runner_fn=classify, include_state=False)
        self.assertEqual(len(prompts), 1)
        self.assertNotIn("同线他人任务", prompts[0])
        self.assertEqual([card["props"]["id"] for card in result["assistant_message"]["cards"]], [tid])

    def test_linked_matter_is_not_double_counted_or_mixed_with_other_owners(self):
        with self.store.tx() as db:
            tid = self.item(db, "a", "自有任务", "running", self.thread)
            matter = secretary_store.upsert_matter(
                db, line="a", bucket="tracking", sub_bucket="running",
                title="关联后的标题", source_fingerprint="manual:link")
            secretary_store.link_source_to_matter(db, matter["id"], "task", tid)
        _, cards = self.query("today")
        self.assertEqual(cards[0]["props"]["running_count"], 1)
        self.assertEqual(cards[0]["props"]["items"][0]["title"], "关联后的标题")
        with self.store.tx() as db:
            secretary_store.link_source_to_matter(db, matter["id"], "task", self.outside)
        _, cards = self.query("today")
        self.assertEqual(cards[0]["props"]["running_count"], 1)
        self.assertEqual(cards[0]["props"]["items"][0]["title"], "自有任务")
