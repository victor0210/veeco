"""Bot reply defaults and execution choice across project selection. No live engines."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from routing_replay.clients import _client
from routing_replay.model import IMAGE
from workbench import agent_core, bot_group, bot_hub, composer_models, providers, uploads
from workbench.store import Store, task_params_map


WORK = "请给导出预览补一个关闭按钮"
PROJECT = "演示项目"


def decision(text):
    if text == PROJECT:
        return {"intent": "select", "project": PROJECT, "request": text}
    return {"intent": "execute", "request": text, "summary": WORK, "constraints": [], "flow": "build"}


def config(agent, model):
    return {"agent": agent, "params": {"model": model, "effort": "high"}}


class SecretarySelectionModelTests(unittest.TestCase):
    def assert_draft(self, store, line, expected):
        with store.read() as db:
            rows = db.execute("SELECT id,line,agent,status FROM candidates").fetchall()
            self.assertEqual(len(rows), 1)
            cid, scope, agent, state = rows[0]
            self.assertEqual((scope, state), (line, "pending"))
            self.assertEqual({"agent": agent, "params": task_params_map(db)[cid]}, expected)
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_chat_turn_snapshots_member_default_during_review(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, {"HOME": root, "PATH": ""}, clear=True):
            store = Store(Path(root))
            quick = config("codex", "new-reply")
            execute = config("claude", "project-work")
            with store.tx() as db:
                bot_hub.update_config(db, {"approval_mode": "review"})
                member = bot_group.ensure_master_member(db, store_root=store.root)
                composer_models.save_bot(db, member["id"], quick)
                composer_models.save_project(db, "personal", "execute", execute)
            seen = []

            def model(**request):
                seen.append((request["cli_agent"], request["engine_spec"]["model"]))
                if len(seen) == 1:
                    with store.tx() as db:
                        composer_models.save_bot(db, "master", config("claude", "next-turn"))
                return json.dumps(decision(WORK))

            with (patch.object(agent_core, "agent_status", return_value={
                    "preferred_runtime": "local-deterministic", "has_enabled_agent": True, "default_model": "demo"}),
                  patch.object(providers, "resolve_active_provider", return_value=None),
                  patch.object(providers, "resolve_default_engine", return_value={"agent": "codex"}),
                  patch.object(providers, "is_cli_agent_enabled", return_value=True),
                  patch.object(providers, "cli_agent_model", return_value="old-global"),
                  patch("workbench.agents._resolve_binary", return_value="unused-offline-bin")):
                agent_core.chat_turn(store, member["thread_id"], WORK, page_context="bot", line_override="personal",
                                     cli_agent="auto", cli_qa_runner_fn=model, remember_selection=False,
                                     inherit_project_exec=True, include_state=False)
            self.assertEqual(seen, [("codex", "new-reply")])
            self.assert_draft(store, "personal", execute)

    def test_auto_uses_own_bot_then_legacy_default_and_never_replaces_explicit_cli(self):
        with _client() as (store, master, child, model, send):
            with store.tx() as db:
                bot_group.ensure_master_member(db, store_root=store.root)
                bot_hub.update_config(db, {"default_agent": "codex", "default_model": "legacy"})
                composer_models.save_bot(db, "master", config("codex", "master-only"))
                composer_models.save_bot(db, child["id"], config("claude", "child-only"))
            for thread, fields, expected in (
                (master, {"state_scope": "mobile", "state_lite": True}, ("codex", "master-only")),
                (child["thread_id"], {"state_scope": "mobile"}, ("claude", "child-only")),
                (master, {"cli_agent": "claude", "model_params": {"model": "manual"}}, ("claude", "manual")),
            ):
                send(thread_id=thread, inherit_project_exec=True, **fields)
                args = model.call_args.kwargs
                self.assertEqual((args["cli_agent"], args["model_params"]["model"]), expected)
            with store.tx() as db:
                composer_models.save_bot(db, child["id"], None)
            send(thread_id=child["thread_id"], state_scope="mobile")
            self.assertEqual(model.call_args.kwargs["cli_agent"], "codex")
            self.assertEqual(model.call_args.kwargs["model_params"]["model"], "legacy")

    def test_automatic_provider_is_pinned_for_review_and_yields_to_the_project_executor(self):
        with _client() as (store, master, _, model, send):
            execute = config("codex", "work-model")
            with store.tx() as db:
                bot_group.ensure_master_member(db, store_root=store.root)
                composer_models.save_bot(db, "master", {"agent": "model:deepseek", "params": {}})
                composer_models.save_project(db, "demo", "execute", execute)
            provider = {"id": "deepseek", "model": "first-default", "ready": True}

            def decide(_store, **kwargs):
                provider["model"] = "changed-between-opinions"
                return json.dumps(decision(WORK)), "provider-direct", "first-default"

            model.side_effect = decide
            with patch.object(providers, "resolve_active_provider", return_value=provider):
                send(thread_id=master, line="demo", state_scope="mobile",
                     inherit_project_exec=True, message=WORK)
            self.assertEqual([(call.kwargs["cli_agent"], call.kwargs["model_params"]["model"])
                              for call in model.call_args_list], [("model:deepseek", "first-default")])
            self.assert_draft(store, "demo", execute)

    def test_unavailable_saved_provider_does_not_fall_back_to_another_engine(self):
        with _client() as (store, master, _, model, send):
            with store.tx() as db:
                bot_group.ensure_master_member(db, store_root=store.root)
                composer_models.save_bot(db, "master", config("model:deepseek", "unavailable"))
            with self.assertRaisesRegex(RuntimeError, "HTTP 409"):
                send(thread_id=master, state_scope="mobile", inherit_project_exec=True)
            model.assert_not_called()
            with store.read() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_explicit_provider_disables_automatic_quick_model_override(self):
        with _client() as (store, master, _, model, send):
            with store.tx() as db:
                bot_group.ensure_master_member(db, store_root=store.root)
                composer_models.save_bot(db, "master", config("codex", "saved"))
            send(thread_id=master, provider_id="chat", inherit_project_exec=True)
            self.assertEqual(model.call_args.kwargs["cli_agent"], "local")
            self.assertFalse(model.call_args.kwargs["model_params"]["model"])

    def test_project_confirmation_resolves_the_current_turn_without_erasing_legacy_picks(self):
        first = config("codex", "original")
        latest = config("claude", "new-selection")
        project = config("codex", "latest-project")
        for inherited, second, expected in (
            (True, {"inherit_project_exec": False}, latest),
            (False, {"inherit_project_exec": False}, latest),
            (True, {"inherit_project_exec": True}, project),
            (False, {"inherit_project_exec": True}, first),
            (False, {}, first),
            (False, {"inherit_project_exec": "false"}, first),
            (False, {"inherit_project_exec": False, "cli_agent": "auto", "model_params": {}}, first),
        ):
            with self.subTest(inherited=inherited, selection=second), _client() as (store, master, _, model, send):
                with store.tx() as db:
                    photo = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "sheet.png")
                    composer_models.save_project(db, "demo", "execute", config("claude", "outdated"))
                model.return_value = (json.dumps(decision(WORK)), "cli-light:stub", "original")
                with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "预览"}):
                    reply = send(thread_id=master, line="", message=WORK, cli_agent=first["agent"],
                                 model_params=first["params"], inherit_project_exec=inherited, attachment_ids=[photo["id"]])
                self.assertEqual(reply["assistant_message"]["cards"][0]["kind"], "draft_project")
                with store.tx() as db:
                    composer_models.save_project(db, "demo", "execute", project)
                model.reset_mock()
                model.return_value = (json.dumps(decision(PROJECT)), "cli-light:stub", "new-selection")
                fields = {"cli_agent": latest["agent"], "model_params": latest["params"], **second}
                send(thread_id=master, line="", message=PROJECT, **fields)
                if fields["cli_agent"] != "auto":
                    self.assertEqual([(call.kwargs["cli_agent"], call.kwargs["model_params"]["model"])
                                      for call in model.call_args_list], [("claude", "new-selection")])
                self.assert_draft(store, "demo", expected)
