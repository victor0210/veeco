import io
import json
import os
import socket
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import ceo_channels, knowledge
from workbench.store import Problem, Store, rows


class _FakeResponse:
    def __init__(self, body: bytes, content_type: str = "text/html; charset=utf-8"):
        self._buf = io.BytesIO(body)
        self.headers = {"Content-Type": content_type}

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class CeoChannelsTests(unittest.TestCase):
    def test_web_provider_locator_ssrf_and_readonly(self):
        knowledge.validate_locator("web", "https://docs.qq.com/doc/Ddemo123")
        for bad in (
            "http://docs.qq.com/doc/Ddemo123",
            "https://localhost/secret",
            "https://127.0.0.1/admin",
            "https://169.254.169.254/latest/meta-data/",
            "https://10.0.0.5/internal",
        ):
            with self.assertRaises(Problem, msg=f"expected rejection for {bad}"):
                knowledge.validate_locator("web", bad)

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                with self.assertRaises(Problem):
                    knowledge.configure(
                        db,
                        "add",
                        {
                            "line": "personal",
                            "name": "腾讯文档",
                            "provider": "web",
                            "locator": "https://docs.qq.com/doc/Ddemo123",
                            "writable": True,
                        },
                    )
                added = knowledge.configure(
                    db,
                    "add",
                    {
                        "line": "personal",
                        "name": "腾讯文档只读",
                        "provider": "web",
                        "locator": "https://docs.qq.com/doc/Ddemo123",
                        "writable": False,
                    },
                )
                self.assertTrue(added["id"])

    def test_web_document_strips_scripts_and_blocks_private_dns_redirect(self):
        html_bytes = (
            "<html><head><style>.x{color:red}</style>"
            "<script>alert(1)</script></head>"
            "<body><h1>团队周报</h1><p>核心结论：Q4 目标已确认。</p></body></html>"
        ).encode("utf-8")

        class _FakeOpener:
            def open(self, req, timeout=15):
                return _FakeResponse(html_bytes, "text/html; charset=utf-8")

        public_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with patch.object(knowledge.socket, "getaddrinfo", return_value=public_addr), patch.object(
            knowledge.urllib.request, "build_opener", return_value=_FakeOpener()
        ):
            text = knowledge.web_document({"locator": "https://example.com/report"})
        self.assertIn("团队周报", text)
        self.assertIn("核心结论：Q4 目标已确认。", text)
        self.assertNotIn("alert(1)", text)
        self.assertNotIn("color:red", text)

        private_addr = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        with patch.object(knowledge.socket, "getaddrinfo", return_value=private_addr):
            with self.assertRaises(Problem):
                knowledge._verify_public_dns(knowledge._assert_public_https_url("https://example.com/report"))
            redir = knowledge._PublicRedirectHandler()
            with self.assertRaises(Problem):
                redir.redirect_request(None, None, 302, "Found", {}, "https://example.com/private")

    def test_plan_and_apply_ceo_channels_and_idempotency(self):
        with patch.dict(
            os.environ,
            {"APLIOT_CEO_LLM_PLAN": "0", "APLIOT_DISABLE_LARK_PROBE": "1"},
        ), tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            prompt = (
                "把研发群 oc_demo123 飞书消息接进来，"
                "接入钉钉消息通知，"
                "追踪腾讯文档 https://docs.qq.com/doc/Ddemo1 ，"
                "团队共享汇报写入 team-sync.md ，"
                "新建目标：Q4 自动化覆盖率达到 85%"
            )
            with store.tx() as db:
                before_sources = len(rows(db, "SELECT id FROM sources"))
                before_kbs = len(rows(db, "SELECT id FROM knowledge_sources"))
                before_goals = len(rows(db, "SELECT id FROM goals"))
                plan = ceo_channels.plan_ceo_channels(db, store.root, prompt, default_line="personal")
                # Must not mutate DB on planning step
                self.assertEqual(len(rows(db, "SELECT id FROM sources")), before_sources)
                self.assertEqual(len(rows(db, "SELECT id FROM knowledge_sources")), before_kbs)
                self.assertEqual(len(rows(db, "SELECT id FROM goals")), before_goals)

            kinds = [a["kind"] for a in plan["actions"]]
            self.assertIn("im_source", kinds)
            self.assertIn("doc_source", kinds)
            self.assertIn("report_share", kinds)
            self.assertIn("goal", kinds)
            self.assertTrue(plan["auth_notices"], "expected Feishu auth notice when unauthenticated")

            actions = list(plan["actions"]) + [
                {
                    "kind": "task_draft",
                    "line": "personal",
                    "title": "梳理本周通道上线清单",
                    "body": "核对飞书与共享文档写入状态",
                    "flow": "brief",
                    "summary": "生成待确认任务草案",
                }
            ]
            with store.tx() as db:
                res1 = ceo_channels.apply_ceo_channels(db, actions, default_line="personal")
                self.assertGreaterEqual(res1["count"], 5)
                src_rows = rows(db, "SELECT kind,scope,token FROM sources")
                self.assertEqual(len({r["token"] for r in src_rows}), len(src_rows))
                kb_rows = rows(db, "SELECT provider,locator,writable FROM knowledge_sources")
                self.assertTrue(any(r["provider"] == "web" and r["writable"] == 0 for r in kb_rows))
                self.assertTrue(any(r["provider"] == "local" and r["locator"] == "team-sync.md" and r["writable"] == 1 for r in kb_rows))
                # task_draft must stay in candidates (pending), never auto-confirmed into tasks
                cands = rows(db, "SELECT title,status FROM candidates WHERE title=?", ("梳理本周通道上线清单",))
                self.assertEqual(len(cands), 1)
                self.assertEqual(cands[0]["status"], "pending")
                tasks = rows(db, "SELECT id FROM tasks WHERE id IN (SELECT id FROM candidates WHERE title=?)", ("梳理本周通道上线清单",))
                self.assertEqual(tasks, [])

                # Duplicate re-apply skips IM sources & KB docs cleanly
                res2 = ceo_channels.apply_ceo_channels(
                    db,
                    [a for a in plan["actions"] if a["kind"] in ("im_source", "doc_source", "report_share")],
                    default_line="personal",
                )
                self.assertEqual(res2["count"], 0)
                self.assertGreaterEqual(len(res2["skipped"]), 3)

    def test_per_user_feishu_auth_isolation_and_oauth_flow(self):
        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}), tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            st0 = ceo_channels.feishu_auth_status(store.root)
            self.assertFalse(st0["ready"])

            with self.assertRaises(Problem):
                ceo_channels.configure_feishu_auth(
                    store.root, {"mode": "app_credentials", "app_id": "bad_id", "app_secret": "123456789"}
                )

            saved = ceo_channels.configure_feishu_auth(
                store.root,
                {"mode": "app_credentials", "app_id": "cli_testuser12345", "app_secret": "sec_very_secret_val", "verify": False},
            )
            self.assertTrue(saved["ok"])
            cred_file = Path(store.root) / "feishu_credentials.json"
            self.assertTrue(cred_file.is_file())
            self.assertEqual(stat.S_IMODE(cred_file.stat().st_mode), 0o600)
            serialized = json.dumps(saved)
            self.assertNotIn("sec_very_secret_val", serialized)
            self.assertTrue(saved["status"]["app_configured"])
            self.assertTrue(saved["status"]["ready"])

            cleared = ceo_channels.configure_feishu_auth(store.root, {"mode": "clear_app"})
            self.assertTrue(cleared["ok"])
            self.assertFalse(cred_file.exists())
            self.assertFalse(cleared["status"]["app_configured"])

        # Mock lark-cli personal OAuth Device Flow start + complete
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            fake_start = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps({
                    "verification_uri_complete": "https://accounts.feishu.cn/device?user_code=ABCD",
                    "user_code": "ABCD",
                    "device_code": "dev_tok_999",
                    "expires_in": 300,
                }),
                stderr="",
            )
            fake_complete = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"ok": true}', stderr="")
            with patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"), patch.object(
                ceo_channels, "_probe_lark_cli", return_value={"user_logged_in": False, "user_label": "", "detail": ""}
            ), patch.object(ceo_channels.subprocess, "run", return_value=fake_start):
                started = ceo_channels.configure_feishu_auth(store.root, {"mode": "user_oauth_start"})
            self.assertTrue(started["ok"])
            self.assertEqual(started["device_code"], "dev_tok_999")
            self.assertIn("feishu.cn", started["verification_url"])

            with patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"), patch.object(
                ceo_channels, "_probe_lark_cli", return_value={"user_logged_in": True, "user_label": "张三", "detail": ""}
            ), patch.object(ceo_channels.subprocess, "run", return_value=fake_complete):
                done = ceo_channels.configure_feishu_auth(
                    store.root, {"mode": "user_oauth_complete", "device_code": "dev_tok_999"}
                )
            self.assertTrue(done["ok"])
            self.assertTrue(done["status"]["user_logged_in"])
            self.assertEqual(done["status"]["active_mode"], "user_oauth")

    def test_probe_lark_cli_supports_nested_identities_schema(self):
        with patch.dict(os.environ, {}, clear=False), tempfile.TemporaryDirectory() as tmp:
            os.environ.pop("APLIOT_DISABLE_LARK_PROBE", None)
            store = Store(tmp)

            ready_proc = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps({
                    "appId": "cli_test123",
                    "brand": "feishu",
                    "identities": {
                        "bot": {"status": "ready", "available": True},
                        "user": {
                            "status": "ready",
                            "available": True,
                            "verified": True,
                            "openId": "ou_test123456",
                            "userName": "测试用户",
                            "tokenStatus": "valid",
                        },
                    },
                    "identity": "user",
                }),
                stderr="",
            )
            with patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"), patch.object(
                ceo_channels.subprocess, "run", return_value=ready_proc
            ):
                st = ceo_channels.feishu_auth_status(store.root)
            self.assertTrue(st["user_logged_in"])
            self.assertEqual(st["user_label"], "测试用户")
            self.assertTrue(st["ready"])
            self.assertEqual(st["active_mode"], "user_oauth")

            for bad_user in (
                {"status": "ready", "available": True, "tokenStatus": "expired", "userName": "A"},
                {"status": "ready", "available": False, "tokenStatus": "valid", "userName": "B"},
                {"status": "logged_out", "available": True, "tokenStatus": "valid", "userName": "C"},
            ):
                bad_proc = subprocess.CompletedProcess(
                    args=[],
                    returncode=0,
                    stdout=json.dumps({"identities": {"user": bad_user}}),
                    stderr="",
                )
                with patch.object(ceo_channels.subprocess, "run", return_value=bad_proc):
                    res = ceo_channels._probe_lark_cli("/usr/local/bin/lark-cli")
                self.assertFalse(res["user_logged_in"], bad_user)

            unverified_proc = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps({
                    "verified": False,
                    "identities": {"user": {"status": "ready", "available": True, "verified": False, "userName": "U"}},
                }),
                stderr="",
            )
            with patch.object(ceo_channels.subprocess, "run", return_value=unverified_proc):
                self.assertFalse(ceo_channels._probe_lark_cli("/usr/local/bin/lark-cli", verify_network=True)["user_logged_in"])

            legacy_proc = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps({"logged_in": True, "user": {"name": "旧版用户"}}),
                stderr="",
            )
            with patch.object(ceo_channels.subprocess, "run", return_value=legacy_proc):
                legacy_res = ceo_channels._probe_lark_cli("/usr/local/bin/lark-cli")
            self.assertTrue(legacy_res["user_logged_in"])
            self.assertEqual(legacy_res["user_label"], "旧版用户")


if __name__ == "__main__":
    unittest.main()
