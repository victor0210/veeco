"""Startup uses a single chat channel, never the project or the whole model catalog."""
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import acp_client, bot_group, bot_hub, codex_client, composer_models, custom_agents, providers
from workbench.store import Store


class StartupRouterTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"APLIOT_ENABLED_AGENTS":"", "APLIOT_AGENT_MODE":"auto",
            "APLIOT_AGY_ACP":"1", "APLIOT_CODEX_APP_SERVER":"1", "APLIOT_AGY_BIN":"agy",
            "APLIOT_CODEX_BIN":"codex", "APLIOT_CLAUDE_BIN":"claude"}))
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
        self.enabled = dict(codex=True, antigravity=True, claude=True)
        self.enterContext(patch.object(providers, "_load_config",
            return_value={"cli_overrides":{"enabled_agents":self.enabled}}))
        self.find = self.enterContext(patch.object(providers, "_find_cli_binary", side_effect=lambda x:x))
        self.agy = self.enterContext(patch.object(acp_client, "warmup_pool_async"))
        self.codex = self.enterContext(patch.object(codex_client, "warmup_router_async"))
        self.catalog = self.enterContext(patch.object(providers, "discover_cli_models", return_value=[]))
        self.enterContext(patch.object(providers, "_discover_codex_models", return_value=[]))
        self.enterContext(patch.object(providers, "_codex_local_defaults", return_value={}))
        self.probe = self.enterContext(patch.object(custom_agents, "run_check_all_custom_agents_probes"))
        self.custom = self.enterContext(patch.object(custom_agents, "list_custom_agents",
            return_value=[dict(id=f"cli:custom_{i}", enabled=True, installed=True) for i in range(100)]))

    def receipt(self, runtime, *, outcome="ok", bot="master"):
        with self.store.tx() as db:
            rid = str(db.execute("SELECT count(*) FROM agent_messages").fetchone()[0])
            db.execute("""INSERT INTO agent_messages(id,thread,role,content,runtime,created)
                        VALUES(?,?,'assistant','',?,100)""", (rid,self.thread,runtime))
            db.execute("""INSERT INTO secretary_turn_traces(reply,question,bot,outcome,created)
                        VALUES(?,'question',?,?,100)""", (rid,bot,outcome))

    def test_main_choice_warms_single_quick_sandbox_even_with_many_models(self):
        self.receipt("cli-light:codex")
        with self.store.tx() as db:
            composer_models.save_bot(db,"master",{"agent":"antigravity","params":{}})
        with patch.object(providers, "_load_persisted_cli_models", return_value={
            "antigravity":{"updated":providers.now(),"models":[{"id":str(i)} for i in range(100)]}
        }), patch.dict(providers._CLI_MODEL_CACHE, {}, clear=True):
            providers.warmup_cli_models(self.store)
            self.assertEqual(len(providers._CLI_MODEL_CACHE["antigravity"][1]),100)
        self.agy.assert_called_once_with("agy", full_local=False, lanes=("quick",),
            work_dir=str(self.store.root / ".veeco_router_cwd"))
        self.codex.assert_not_called()
        self.catalog.assert_not_called()
        self.custom.assert_not_called()
        self.probe.assert_not_called()

    def test_no_history_and_disabled_or_other_channel_never_start_siblings(self):
        providers.warmup_cli_models(self.store)
        self.receipt("cli-light:antigravity")
        self.receipt("provider-direct")
        providers.warmup_cli_models(self.store)
        self.receipt("cli-light:codex")
        self.enabled["codex"] = False
        providers.warmup_cli_models(self.store)
        self.find.assert_not_called()
        self.agy.assert_not_called()
        self.codex.assert_not_called()
        self.probe.assert_not_called()

    def test_only_latest_public_success_from_master_can_supply_hint(self):
        self.receipt("cli-light:codex")
        self.receipt("cli-light:antigravity", outcome="private")
        self.receipt("cli-light:antigravity", bot="other")
        self.receipt("cli-light:antigravity", outcome="timeout")
        providers.warmup_cli_models(self.store)
        self.codex.assert_called_once()
        self.agy.assert_not_called()
        self.catalog.assert_not_called()

    def test_metadata_refresh_only_for_selected_cli(self):
        self.receipt("cli-light:claude")
        providers.warmup_cli_models(self.store)
        self.catalog.assert_called_once_with("claude", "claude", force_refresh=True, db=None)
        self.codex.assert_not_called()
        self.agy.assert_not_called()
        self.probe.assert_not_called()
