"""Unit tests for Coding Agent live quota collector and HTTP API."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workbench import agent_quota, store


class AgentQuotaUnitTests(unittest.TestCase):
    def test_parse_antigravity_usage_json(self):
        raw = json.dumps({
            "status": "SUCCESS",
            "command": {
                "name": "usage",
                "data": {
                    "groups": [
                        {
                            "name": "Gemini Models",
                            "buckets": [
                                {
                                    "id": "gemini-weekly",
                                    "name": "Weekly Limit Remaining",
                                    "window": "weekly",
                                    "remaining_fraction": 0.756,
                                    "reset_time": "2026-12-08T06:05:01Z",
                                },
                                {
                                    "id": "gemini-5h",
                                    "name": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "remaining_fraction": 0.14,
                                    "reset_time": "2026-12-03T10:58:06Z",
                                },
                            ],
                        },
                        {
                            "name": "Claude and GPT models",
                            "buckets": [
                                {
                                    "id": "3p-5h",
                                    "name": "Five Hour Limit Remaining",
                                    "window": "5h",
                                    "remaining_fraction": 1.0,
                                    "reset_time": "1970-01-01T00:00:00Z",
                                },
                            ],
                        },
                    ],
                },
            },
        })
        parsed = agent_quota.parse_antigravity_usage_json(raw, now_ts=1796286000)
        self.assertIsNotNone(parsed)
        self.assertTrue(parsed["supported"])
        self.assertEqual(parsed["min_remaining_pct"], 14)
        self.assertEqual(parsed["summary_text"], "14%")
        self.assertEqual(parsed["status"], "low")
        self.assertEqual(len(parsed["groups"]), 2)
        self.assertEqual(parsed["groups"][0]["windows"][0]["remaining_pct"], 76)
        self.assertGreater(parsed["groups"][0]["windows"][0]["reset_at"], 1796000000)
        # Epoch 1970-01-01 reset_time must normalize to 0
        self.assertEqual(parsed["groups"][1]["windows"][0]["reset_at"], 0)

    def test_parse_codex_rate_limits_and_session_fallback(self):
        rl = {
            "limitId": "codex",
            "primary": {"usedPercent": 11, "windowDurationMins": 10080, "resetsAt": 1796887625},
            "secondary": {"usedPercent": 40, "windowDurationMins": 300, "resetsAt": 1796300000},
            "credits": {"hasCredits": True, "unlimited": False, "balance": "30710.7914"},
            "planType": "pro",
        }
        parsed = agent_quota._parse_codex_rate_limits_obj(rl, now_ts=1796286000)
        self.assertIsNotNone(parsed)
        self.assertTrue(parsed["supported"])
        self.assertEqual(parsed["plan"], "Pro")
        self.assertEqual(parsed["min_remaining_pct"], 60)
        self.assertEqual(parsed["summary_text"], "60%")
        self.assertEqual(parsed["credits"]["display"], "30,711 credits")
        self.assertEqual(parsed["groups"][0]["windows"][0]["label"], "周限额")
        self.assertEqual(parsed["groups"][0]["windows"][1]["label"], "5h 限额")

        with tempfile.TemporaryDirectory() as td:
            sess_dir = Path(td) / "sessions" / "2026" / "12"
            sess_dir.mkdir(parents=True)
            rollout = sess_dir / "rollout-sample.jsonl"
            rollout.write_text(
                json.dumps({
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "rate_limits": {
                            "limit_id": "codex",
                            "primary": {"used_percent": 15.0, "window_minutes": 10080, "resets_at": 1796887625},
                            "credits": {"has_credits": True, "unlimited": False, "balance": "1200"},
                            "plan_type": "plus",
                        },
                    },
                }) + "\n",
                encoding="utf-8",
            )
            cached = agent_quota._read_codex_session_rate_limits(codex_home=Path(td))
            self.assertIsNotNone(cached)
            self.assertEqual(cached["plan"], "Plus")
            self.assertEqual(cached["summary_text"], "85%")
            self.assertEqual(cached["source"], "codex_session_cache")

    def test_claude_passive_rate_limit_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            st = store.Store(Path(td))
            future_reset = int(time.time()) + 7200
            with st.tx() as db:
                win = agent_quota.record_passive_claude_rate_limit(
                    {"rateLimitType": "five_hour", "utilization": 0.35, "resetsAt": future_reset},
                    db=db,
                )
                self.assertIsNotNone(win)
                self.assertEqual(win["remaining_pct"], 65)
                passive = agent_quota._load_claude_passive(db)
            with mock.patch("workbench.agent_quota.shutil.which", return_value=""):
                entry = agent_quota.probe_claude("claude", passive_data=passive)
            self.assertTrue(entry["supported"])
            self.assertEqual(entry["summary_text"], "65%")
            self.assertEqual(entry["source"], "claude_passive")

    def test_claude_official_filter_and_allowlist(self):
        # Non-official ANTHROPIC_BASE_URL must return None
        with mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "https://proxy.example.com"}):
            with mock.patch("workbench.agent_quota.shutil.which", return_value=""):
                self.assertIsNone(agent_quota.probe_claude("claude", passive_data=None))

        # Allowlist keeps only codex, claude, antigravity, cli:cursor_agent
        snap = agent_quota._build_snapshot_payload(
            {
                "codex": {"agent_id": "codex", "label": "Codex"},
                "antigravity": {"agent_id": "antigravity", "label": "Antigravity"},
                "cli:hermes": {"agent_id": "cli:hermes", "label": "Hermes"},
                "model:deepseek": {"agent_id": "model:deepseek", "label": "DeepSeek"},
            },
            updated_at=1796286000,
        )
        self.assertEqual([it["agent_id"] for it in snap["items"]], ["codex", "antigravity"])
        self.assertNotIn("cli:hermes", snap["by_agent"])
        self.assertNotIn("model:deepseek", snap["by_agent"])

    def test_merge_preserves_valid_snapshot_on_transient_error(self):
        prev = {
            "antigravity": {
                "agent_id": "antigravity",
                "label": "Antigravity",
                "supported": True,
                "status": "ok",
                "summary_text": "60%",
                "groups": [{"name": "Gemini", "windows": [{"label": "5h 限额", "remaining_pct": 60}]}],
            }
        }
        fresh = {
            "antigravity": {
                "agent_id": "antigravity",
                "label": "Antigravity",
                "supported": False,
                "status": "error",
                "error": "timeout",
            }
        }
        merged = agent_quota._merge_preserving_valid(prev, fresh, partial=False)
        self.assertTrue(merged["antigravity"]["supported"])
        self.assertEqual(merged["antigravity"]["summary_text"], "60%")
        self.assertEqual(merged["antigravity"]["error"], "timeout")

    def test_get_agent_quotas_uses_persisted_cache_non_blocking(self):
        with tempfile.TemporaryDirectory() as td:
            st = store.Store(Path(td))
            snap = agent_quota._build_snapshot_payload(
                {
                    "codex": {
                        "agent_id": "codex",
                        "label": "Codex",
                        "kind": "cli",
                        "supported": True,
                        "status": "ok",
                        "plan": "Pro",
                        "summary_text": "88%",
                        "min_remaining_pct": 88,
                        "groups": [],
                        "credits": None,
                        "manage_url": "",
                        "source": "codex_app_server",
                        "note": "",
                        "updated_at": int(time.time()),
                        "error": "",
                    }
                },
                updated_at=int(time.time()),
            )
            with st.tx() as db:
                agent_quota._save_persisted_snapshot(db, snap)
            with mock.patch.dict(os.environ, {"APLIOT_QUOTA_DISABLE_PROBE": "1"}):
                with st.tx() as db:
                    loaded = agent_quota.get_agent_quotas(db, Path(td), trigger_bg_refresh=False)
            self.assertEqual(loaded["by_agent"]["codex"]["summary_text"], "88%")

    def test_codex_exhausted_pct_falls_back_to_credits(self):
        # 0% weekly limit + positive credits -> displays credits and status ok
        rl_with_credits = {
            "limitId": "codex",
            "primary": {"usedPercent": 100, "windowDurationMins": 10080, "resetsAt": 1796887625},
            "credits": {"hasCredits": True, "unlimited": False, "balance": "29298.4"},
            "planType": "pro",
        }
        parsed = agent_quota._parse_codex_rate_limits_obj(rl_with_credits, now_ts=1796286000)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["min_remaining_pct"], 0)
        self.assertEqual(parsed["summary_text"], "29,298 credits")
        self.assertEqual(parsed["status"], "ok")

        # 0% weekly limit + unlimited credits -> displays unlimited credits and status ok
        rl_unlimited = {
            "limitId": "codex",
            "primary": {"usedPercent": 100, "windowDurationMins": 10080, "resetsAt": 1796887625},
            "credits": {"hasCredits": True, "unlimited": True, "balance": None},
            "planType": "enterprise",
        }
        parsed_unlim = agent_quota._parse_codex_rate_limits_obj(rl_unlimited, now_ts=1796286000)
        self.assertEqual(parsed_unlim["summary_text"], "无限 credits")
        self.assertEqual(parsed_unlim["status"], "ok")

        # 0% weekly limit + zero credits -> stays 0% and exhausted
        rl_zero_credits = {
            "limitId": "codex",
            "primary": {"usedPercent": 100, "windowDurationMins": 10080, "resetsAt": 1796887625},
            "credits": {"hasCredits": True, "unlimited": False, "balance": "0"},
            "planType": "pro",
        }
        parsed_zero = agent_quota._parse_codex_rate_limits_obj(rl_zero_credits, now_ts=1796286000)
        self.assertEqual(parsed_zero["summary_text"], "0%")
        self.assertEqual(parsed_zero["status"], "exhausted")

        # 0% weekly limit + no credits -> stays 0% and exhausted
        rl_no_credits = {
            "limitId": "codex",
            "primary": {"usedPercent": 100, "windowDurationMins": 10080, "resetsAt": 1796887625},
            "credits": {"hasCredits": False, "unlimited": False, "balance": None},
            "planType": "pro",
        }
        parsed_none = agent_quota._parse_codex_rate_limits_obj(rl_no_credits, now_ts=1796286000)
        self.assertEqual(parsed_none["summary_text"], "0%")
        self.assertEqual(parsed_none["status"], "exhausted")

    def test_persisted_legacy_codex_zero_pct_normalizes_to_credits(self):
        with tempfile.TemporaryDirectory() as td:
            st = store.Store(Path(td))
            legacy_snap = {
                "items": [],
                "by_agent": {
                    "codex": {
                        "agent_id": "codex",
                        "label": "Codex",
                        "kind": "cli",
                        "supported": True,
                        "status": "exhausted",
                        "plan": "Pro",
                        "summary_text": "0%",
                        "min_remaining_pct": 0,
                        "groups": [
                            {
                                "name": "Codex 额度",
                                "windows": [{"id": "codex:primary", "label": "周限额", "remaining_pct": 0, "used_pct": 100}],
                            }
                        ],
                        "credits": {
                            "label": "Credits",
                            "display": "29,298 credits",
                            "amount": 29298.4,
                            "unit": "credits",
                            "unlimited": False,
                        },
                        "manage_url": "https://chatgpt.com/codex/settings/usage",
                        "source": "codex_app_server",
                        "note": "",
                        "updated_at": int(time.time()),
                        "error": "",
                    }
                },
                "updated_at": int(time.time()),
                "ttl_seconds": 300,
                "refreshing": False,
            }
            with st.tx() as db:
                agent_quota._save_persisted_snapshot(db, legacy_snap)
            with mock.patch.dict(os.environ, {"APLIOT_QUOTA_DISABLE_PROBE": "1"}):
                with st.tx() as db:
                    loaded = agent_quota.get_agent_quotas(db, Path(td), trigger_bg_refresh=False)
            codex = loaded["by_agent"]["codex"]
            self.assertEqual(codex["summary_text"], "29,298 credits")
            self.assertEqual(codex["status"], "ok")


if __name__ == "__main__":
    unittest.main()
