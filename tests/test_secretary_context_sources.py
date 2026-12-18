"""Synthetic context source replay at the secretary transport boundary (S01–S19)."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, harness, line_context, line_routing, uploads
from workbench import secretary_store as habits
from workbench.store import Problem, Store, confirm, create_candidate


def chat(answer="只读回答。"):
    return {"intent": "chat", "answer": answer}


class SecretaryContextSources(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "HOME": tmp, "CODEX_HOME": tmp, "PATH": "", "APLIOT_AGENT_MODE": "local",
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
        self.store = Store(tmp)
        self.members = {}
        self.tasks = {}
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.master = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            for line, name in (("alpha", "甲组"), ("beta", "乙组")):
                db.execute("INSERT INTO lines(id,name,learn,share) VALUES(?,?,1,0)", (line, name))
                directory = self.store.root / line
                directory.mkdir()
                (directory / "card.js").write_text(f"function renderMessage() {{}} // {line}_SOURCE")
                self.bind(db, line, directory)
                self.members[line] = bot_group.create_member(
                    db, {"name": name + "助手", "line": line}, store_root=self.store.root)
                cid = create_candidate(db, {"line": line, "agent": "codex", "title": line + "_TITLE",
                                            "body": line + "_BODY", "flow": "brief"})
                confirm(db, [{"id": cid, "version": 1}])
                db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid,))
                self.tasks[line] = cid
            self.alpha = self.members["alpha"]["thread_id"]
            self.upload = uploads.save_upload_bytes(db, self.store.root, "alpha", b"SOURCE_FILE_MARK",
                                                    "notes.txt", allow_file=True)["id"]

    @staticmethod
    def bind(db, line, directory):
        line_context.save_line_context(db, {"line": line, "root_path": str(directory)})

    def turn(self, text, *decisions, line="alpha", thread=None, during=None, rejectable=False, **opts):
        self.prompts = []

        responses = iter(decisions)
        def respond(**req):
            self.prompts.append(req["prompt"])
            if during and len(self.prompts) == 1:
                during()
            if json.loads(req["user_text"]).get("阶段") == "独立复核":
                return json.dumps({k: v for k, v in decisions[0].items() if k != "correction"})
            return json.dumps(next(responses), ensure_ascii=False)

        self.reply = {}
        try:
            result = agent_core.chat_turn(
                self.store, thread or self.master, text, page_context="bot", line_override=line, cli_agent="codex",
                remember_selection=False, include_state=False, cli_qa_runner_fn=respond, **opts)
        except Problem as exc:
            if not rejectable or exc.status not in (403, 404, 409):
                raise
            return
        self.assertTrue(self.prompts, "有效会话需要调用模型")
        self.reply = result["assistant_message"]

    def absent(self, marker):
        self.assertFalse(any(marker in p for p in self.prompts), f"模型收到 {marker}")
        self.assertNotIn(marker, json.dumps(self.reply, ensure_ascii=False))

    def request_draft(self, during):
        text = "请整理当前项目的简报。"
        self.turn(text, {"intent": "execute", "request": text, "summary": text, "constraints": []},
                  thread=self.alpha, during=during, rejectable=True)
        with self.store.read() as db:
            return db.execute("SELECT count(*) FROM candidates WHERE status='pending'").fetchone()[0]

    def test_s01_member_project_aba_cancels_draft(self):
        def change():
            with self.store.tx() as db:
                for line in ("beta", "alpha"):
                    bot_group.update_member(db, self.members["alpha"]["id"], {"line": line},
                                            store_root=self.store.root)
        self.assertEqual(self.request_draft(change), 0)

    def test_s01_renaming_without_rebinding_preserves_draft(self):
        def rename():
            with self.store.tx() as db:
                bot_group.update_member(db, self.members["alpha"]["id"], {"name": "甲组助理"},
                                        store_root=self.store.root)
        self.assertEqual(self.request_draft(rename), 1)

    def test_s02_directory_aba_cancels_draft(self):
        def change():
            with self.store.tx() as db:
                for folder in ("beta", "alpha"):
                    self.bind(db, "alpha", self.store.root / folder)
        self.assertEqual(self.request_draft(change), 0)

    def replace_directory(self):
        folder = self.store.root / "alpha"
        folder.rename(self.store.root / "previous")
        folder.mkdir()
        (folder / "card.js").write_text("function renderMessage() {} // OTHER_SOURCE")

    def read_card(self, during=None):
        self.turn("核对当前项目的实现", {"intent": "inspect", "path": "card.js"}, chat(),
                  during=during, rejectable=True)
        self.absent("OTHER_SOURCE")

    def test_s03_same_path_replaced_before_first_inference(self):
        original = harness.turn
        def before_model(*args, **kwargs):
            self.replace_directory()
            return original(*args, **kwargs)
        with patch.object(harness, "turn", side_effect=before_model):
            self.read_card()

    def test_s04_same_path_replaced_during_inference(self):
        self.read_card(self.replace_directory)

    def test_s05_disable_learning_during_read_stops_further_injection(self):
        with self.store.tx() as db:
            habits.create_habit(db, {"kind": "tone", "line": "alpha", "bot_id": "master",
                                     "title": "PRIVATE_TONE_MARK"})
        def disable():
            with self.store.tx() as db:
                db.execute("UPDATE lines SET learn=0 WHERE id='alpha'")
        self.read_card(disable)
        self.assertIn("PRIVATE_TONE_MARK", self.prompts[0])
        self.assertFalse(any("PRIVATE_TONE_MARK" in p for p in self.prompts[1:]))

    def archive(self):
        with self.store.tx() as db:
            bot_group.delete_member(db, self.members["alpha"]["id"])

    def test_s06_archived_bot_cannot_become_unbound_master(self):
        self.archive()
        self.turn("检查当前项目", chat(), line="beta", thread=self.alpha, rejectable=True)
        self.absent("beta_TITLE")

    def test_s07_archived_bot_cannot_write_context_as_other_member(self):
        self.archive()
        self.turn("核对当前状态", chat("STALE_BOT_WRITE"), line="beta", thread=self.alpha, rejectable=True,
                  focused_context={"focus_kind": "bot_member", "bot_id": self.members["beta"]["id"]})
        with self.store.read() as db:
            target = db.execute("SELECT private_context_json FROM bot_group_members WHERE id=?",
                                (self.members["beta"]["id"],)).fetchone()
            self.assertNotIn("STALE_BOT_WRITE", target[0])

    def test_s08_foreign_matter_preview_cannot_enter_bound_bot(self):
        self.turn("解释一下这件事", chat(), thread=self.alpha, rejectable=True, focused_context={
            "focus_kind": "matter", "line": "beta", "title": "FOREIGN_FOCUS", "summary": "FOREIGN_DETAIL"})
        self.absent("FOREIGN_FOCUS")
        self.absent("FOREIGN_DETAIL")

    def test_s09_conflicting_node_preview_cannot_enter_bound_bot(self):
        self.turn("这条呢？", chat(), thread=self.alpha, rejectable=True, focused_context={
            "focus_kind": "node", "line": "beta", "linked_task_id": self.tasks["beta"],
            "title": "FOREIGN_FOCUS", "summary": "FOREIGN_DETAIL"})
        self.absent("FOREIGN_FOCUS")
        self.absent("FOREIGN_DETAIL")

    def test_s10_explicit_read_only_task_reference(self):
        self.turn("请参考这份已选材料。", chat(), thread=self.alpha, referenced_task_ids=[self.tasks["beta"]])
        self.assertIn("beta_BODY", self.prompts[0])
        self.assertIn("跨项目只读参考", self.prompts[0])

    @property
    def ref(self):
        return f"- 引用任务 #task1：示例 (task:{self.tasks['beta']})"

    def test_s11_code_sample_is_not_a_reference(self):
        self.turn(f"只解释格式，不要读取实际任务。\n```\n{self.ref}\n```", chat(), thread=self.alpha)
        self.absent("beta_BODY")

    def test_s12_bare_line_is_not_a_reference(self):
        self.turn(f"不引用任务，仅试写\n{self.ref}", chat(), thread=self.alpha)
        self.absent("beta_BODY")

    def test_s13_legacy_reference_footer_still_works(self):
        self.turn(f"请参考任务。\n\n[附带上下文]\n{self.ref}", chat(), thread=self.alpha)
        self.assertIn("beta_BODY", self.prompts[0])

    def test_s14_project_attachment_scope(self):
        for thread, line in ((self.master, "beta"), (self.members["beta"]["thread_id"], "")):
            with self.subTest(line=line):
                self.turn("解读附件", chat(), line=line, thread=thread, attachment_ids=[self.upload], rejectable=True)
                self.absent("SOURCE_FILE_MARK")
        self.turn("解读附件", chat(), line="", attachment_ids=[self.upload])
        self.assertIn("SOURCE_FILE_MARK", self.prompts[0])

    def assert_not_shared(self, marker):
        with self.store.read() as db:
            shared = bot_group.list_shared_memories(db, line="beta")
            self.assertFalse(any(marker in m["summary"] for m in shared), "私有项目内容被写成全局共享摘要")

    def test_s15_master_with_selected_unshared_project(self):
        self.turn("甲组私有讨论", chat("ALPHA_SCOPED_RESPONSE"))
        self.assert_not_shared("ALPHA_SCOPED_RESPONSE")

    def test_s15_learning_disabled_bot_does_not_update_shared_summary(self):
        with self.store.tx() as db:
            db.execute("UPDATE lines SET learn=0, share=1 WHERE id='alpha'")
        self.turn("专属讨论", chat("NO_LEARN_RESPONSE"), thread=self.alpha)
        with self.store.read() as db:
            self.assertFalse(any("NO_LEARN_RESPONSE" in m["summary"]
                                 for m in bot_group.list_shared_memories(db, line="alpha")))

    def test_s16_named_workspace_query_is_limited_to_requested_project(self):
        for extra in ({}, {"project": "甲组"}):
            with self.subTest(extra=extra):
                self.turn("请列出甲组现在运行的任务", {"intent": "workspace", "slots": ["running"], **extra}, line="")
                ids = [card["props"]["id"] for card in self.reply["cards"]]
                self.assertEqual(ids, [self.tasks["alpha"]])

    def test_s17_legacy_status_does_not_send_private_tasks_back_to_model(self):
        with patch("workbench.mcp_server.computer_use_capabilities", return_value={}):
            self.turn("仅查甲组现在进展", {"intent": "status"}, chat(), line="")
        self.absent("beta_TITLE")
        self.assertFalse(any("alpha_TITLE" in p for p in self.prompts))

    def test_s18_global_attachment_read_is_not_consent_to_share(self):
        self.turn("总结一下附件内容。", chat("SOURCE_FILE_MARK 摘录。"), line="", attachment_ids=[self.upload])
        self.assertIn("SOURCE_FILE_MARK", self.prompts[0])
        self.assert_not_shared("SOURCE_FILE_MARK")

    def test_s19_replaced_member_thread_cannot_select_another_project(self):
        with self.store.tx() as db:
            bot_group.new_member_thread(db, self.members["alpha"]["id"], store_root=self.store.root)
        self.turn("查看当前项目状态", chat(), thread=self.alpha, line="beta", rejectable=True)
        self.absent("beta_TITLE")

    def test_s23_ownerless_archived_member_is_not_global(self):
        self.archive()
        with self.store.tx() as db:
            db.execute("DELETE FROM meta WHERE key=?", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + self.alpha,))
        self.turn("查看当前项目状态", chat(), thread=self.alpha, line="beta", rejectable=True)
        self.absent("beta_TITLE")

    def test_s23_active_member_without_legacy_owner_key_is_still_bound(self):
        with self.store.tx() as db:
            db.execute("DELETE FROM meta WHERE key=?", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + self.alpha,))
        self.turn("有哪些正在执行的任务？", {"intent": "workspace", "slots": ["running"]},
                  thread=self.alpha, line="beta")
        self.assertEqual([card["props"]["id"] for card in self.reply["cards"]], [self.tasks["alpha"]])
        self.absent("beta_TITLE")

    def test_s24_plain_thread_cannot_take_another_line_by_claiming_bot_context(self):
        with self.store.tx() as db:
            tid = agent_core.create_thread(db, line="alpha", title="普通助手", store_root=self.store.root,
                                           include_briefing=False)["id"]
        self.turn("查看当前项目状态", chat(), thread=tid, line="beta", rejectable=True)
        self.absent("beta_TITLE")

    def test_s24_active_master_before_first_roster_open_still_works(self):
        with self.store.tx() as db:
            db.execute("DELETE FROM bot_group_members WHERE id='master'")
        self.turn("有哪些正在执行的任务？", {"intent": "workspace", "slots": ["running"]},
                  thread=self.master, line="alpha")
        self.assertEqual([card["props"]["id"] for card in self.reply["cards"]], [self.tasks["alpha"]])
        self.absent("beta_TITLE")
