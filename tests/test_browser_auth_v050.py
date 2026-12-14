"""Unit and loopback integration tests for v0.5.0 M1 Smart Browser Auth Routing (`VEECO-BROW-002`)."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import threading
import unittest

from workbench import browser_auth, ext_bridge, line_context, mcp_server, task_queue
from workbench.server import handler
from workbench.store import Problem, Store, confirm, create_candidate, delete_item, finish, one, set_archived, stop_line_tasks, task_action


class _FakeExtWs:
    def __init__(self, handler_fn):
        self.closed = False
        self._handler_fn = handler_fn

    def send_text(self, raw: str) -> None:
        msg = json.loads(raw)
        if msg.get("type") == "rpc":
            req_id = msg["req_id"]
            action = msg["action"]
            params = msg.get("params") or {}
            try:
                res = self._handler_fn(action, params)
                ext_bridge.handle_client_message("ext_test_1", json.dumps({"type": "rpc_result", "req_id": req_id, "ok": True, "result": res}))
            except Exception as exc:
                ext_bridge.handle_client_message("ext_test_1", json.dumps({"type": "rpc_result", "req_id": req_id, "ok": False, "error": str(exc)}))

    def close(self) -> None:
        self.closed = True


class SmartBrowserAuthV050Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self._make_tmp_dir())
        self.store = Store(self.tmp / "data")
        ext_bridge.configure_store_root(self.store.root)
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('veeco', 'Veeco 研发', 0)")
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('ops', '运维线', 0)")

    def _make_tmp_dir(self) -> str:
        import tempfile
        d = tempfile.mkdtemp(prefix="veeco-brow050-")
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d

    def tearDown(self) -> None:
        ext_bridge.unregister_client("ext_test_1")

    def test_domain_normalization_and_org_line_policy_isolation(self) -> None:
        dom, sub = browser_auth.normalize_domain("https://GitHub.com/org/repo?tab=1")
        self.assertEqual(dom, "github.com")
        self.assertTrue(sub)
        self.assertTrue(browser_auth.domain_matches("api.github.com", dom, match_subdomains=sub))
        self.assertFalse(browser_auth.domain_matches("evilgithub.com", dom, match_subdomains=sub))

        with self.assertRaises(Problem):
            browser_auth.normalize_domain("http://127.0.0.1:8765")
        with self.assertRaises(Problem):
            browser_auth.normalize_domain("localhost")

        with self.store.tx() as db:
            browser_auth.upsert_domain_rule(db, line="veeco", domain="github.com")
            veeco_eff = browser_auth.effective_local_browser_domains(db, "t1", "veeco")
            ops_eff = browser_auth.effective_local_browser_domains(db, "t1", "ops")
            self.assertEqual([d["domain"] for d in veeco_eff["domains"]], ["github.com"])
            self.assertEqual(ops_eff["domains"], [])

    def test_ext_pair_token_persists_across_restart_in_0600_file(self) -> None:
        issued = ext_bridge.issue_pair_token(browser="Chrome")
        tok_file = self.store.root / "ext_pair_tokens.json"
        self.assertTrue(tok_file.is_file())
        self.assertEqual(tok_file.stat().st_mode & 0o777, 0o600)

        # Simulate daemon restart wiping in-memory `_PAIR_TOKENS`
        with ext_bridge._LOCK:
            ext_bridge._PAIR_TOKENS.clear()
        ext_bridge.configure_store_root(self.store.root)
        verified = ext_bridge.verify_pair_token(issued["token"])
        self.assertIsNotNone(verified)
        self.assertEqual(verified["browser"], "Chrome")

    def test_all_seven_lifecycle_paths_revoke_task_browser_grants(self) -> None:
        def _spawn_granted_task(line: str = "veeco") -> str:
            with self.store.tx() as db:
                cid = create_candidate(db, {"line": line, "title": "发版检查", "body": "检查 PR", "flow": "quick", "agent": "local", "reviewer": "local"})
                confirm(db, [{"id": cid, "version": 1}])
                browser_auth.grant_task_local_browser(db, task_id=cid, line=line, domains=["github.com"])
                self.assertIsNotNone(browser_auth.get_task_grant(db, cid))
                return cid

        # 1. finish()
        t1 = _spawn_granted_task()
        with self.store.tx() as db:
            from workbench.store import claim
            job = claim(db, {"local"})
            self.assertEqual(job["id"], t1)
            self.assertEqual([d["domain"] for d in job["authorized_local_browser"]["domains"]], ["github.com"])
            finish(db, job, {"output": "已完成"})
            self.assertIsNone(browser_auth.get_task_grant(db, t1))

        # 2. task_action('stop')
        t2 = _spawn_granted_task()
        with self.store.tx() as db:
            rev = one(db, "SELECT revision FROM tasks WHERE id=?", (t2,))["revision"]
            task_action(db, t2, "stop", {"revision": rev})
            self.assertIsNone(browser_auth.get_task_grant(db, t2))

        # 3. stop_line_tasks()
        t3 = _spawn_granted_task()
        with self.store.tx() as db:
            stop_line_tasks(db, "veeco")
            self.assertIsNone(browser_auth.get_task_grant(db, t3))

        # 4. set_archived(..., True)
        t4 = _spawn_granted_task()
        with self.store.tx() as db:
            rev = one(db, "SELECT revision FROM tasks WHERE id=?", (t4,))["revision"]
            task_action(db, t4, "pause", {"revision": rev})
            self.assertIsNotNone(browser_auth.get_task_grant(db, t4))
            set_archived(db, "task", t4, True)
            self.assertIsNone(browser_auth.get_task_grant(db, t4))

        # 5. delete_item()
        t5 = _spawn_granted_task()
        with self.store.tx() as db:
            delete_item(db, "task", t5)
            self.assertIsNone(browser_auth.get_task_grant(db, t5))

        # 6. finalize_preserved_draft()
        t6 = _spawn_granted_task()
        with self.store.tx() as db:
            from workbench.store import finalize_preserved_draft, now
            db.execute("INSERT OR REPLACE INTO steps VALUES(?,?,?,?,?)", (t6, 0, "草稿产物", "codex", now()))
            finalize_preserved_draft(db, t6, accept_note="直接采纳")
            self.assertIsNone(browser_auth.get_task_grant(db, t6))

        # 7. line_context.delete_line()
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('temp_line', '临时线', 0)")
            browser_auth.upsert_domain_rule(db, line="temp_line", domain="gitlab.com")
        t7 = _spawn_granted_task("temp_line")
        with self.store.tx() as db:
            line_context.delete_line(db, "temp_line", force=True)
            self.assertIsNone(browser_auth.get_task_grant(db, t7))
            self.assertEqual(browser_auth.get_line_policy(db, "temp_line")["rules"], [])

    def test_structured_auth_escalation_question_and_no_freeform_regex_grant(self) -> None:
        with self.store.tx() as db:
            tid = create_candidate(db, {"line": "veeco", "title": "发布 v0.5.0", "body": "创建 GitHub Release", "flow": "build", "agent": "codex", "reviewer": "codex"})
            confirm(db, [{"id": tid, "version": 1}])
            from workbench.store import claim
            job = claim(db, {"codex"})
            browser_auth.record_task_auth_request(db, task_id=tid, line="veeco", url="https://github.com/apliot/veeco", reason="GitHub API 401 Bad credentials")
            finish(db, job, {"output": "检测到 GitHub 尚未认证，已发起本机浏览器登录态一键授权请求。"})

            t_waiting = one(db, "SELECT status, reason, revision FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t_waiting["status"], "waiting")
            self.assertEqual(t_waiting["reason"], "agent_question")
            q = task_queue.get_pending_question(db, tid)
            self.assertIsNotNone(q)
            self.assertEqual(q["kind"], "browser_auth")
            self.assertEqual(q["domain"], "github.com")
            self.assertEqual([o["option_id"] for o in q["options"]], ["opt_local_once", "opt_local_remember", "opt_builtin_login", "opt_skip"])

            # Freeform reply WITHOUT structured option_id / option_index must NEVER silently grant personal browser (`P1-3`)
            task_queue.answer_pending_question(db, tid, "好的随便你", revision=t_waiting["revision"])
            self.assertIsNone(browser_auth.get_task_grant(db, tid))

            # Re-post auth question and click structured `opt_local_remember`
            job2 = claim(db, {"codex"})
            browser_auth.record_task_auth_request(db, task_id=tid, line="veeco", url="https://github.com/apliot/veeco", reason="401")
            finish(db, job2, {"output": "等待授权"})
            rev2 = one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]
            task_queue.answer_pending_question(db, tid, "", option_index=1, revision=rev2)
            grant = browser_auth.get_task_grant(db, tid)
            self.assertIsNotNone(grant)
            self.assertEqual([d["domain"] for d in grant["domains"]], ["github.com"])
            self.assertEqual([r["domain"] for r in browser_auth.get_line_policy(db, "veeco")["rules"]], ["github.com"])

    def test_loopback_cli_shim_hmac_capability_and_302_redirect_guard(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, False, local_desktop=True))
        port = srv.server_port
        t_srv = threading.Thread(target=srv.serve_forever, daemon=True)
        t_srv.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        api_url = f"http://127.0.0.1:{port}"
        browser_auth.set_runtime_local_api_url(api_url)
        shim_dir = browser_auth.ensure_local_browser_cli_shim(self.store.root)
        shim_exe = shim_dir / "apliot-browser"
        self.assertTrue(shim_exe.is_file())

        redirect_mode = {"evil": False}

        def _fake_rpc(action: str, params: dict):
            # Verify `line` and `allowed_domains` are forwarded down to extension on every RPC (`P0-6`)
            self.assertEqual(params.get("line"), "veeco")
            if action != "list_state":
                self.assertTrue(isinstance(params.get("allowed_domains"), list) and len(params["allowed_domains"]) == 1)
            if action == "open_tab":
                self.assertFalse(params.get("activate", True))
                return {"tab_id": 42, "group_id": 7, "url": params["url"], "title": "GitHub Repo"}
            if action == "read_dom":
                if redirect_mode["evil"]:
                    return {"tab_id": 42, "url": "https://accounts.google.com/signin", "title": "SSO Redirect", "text": "secret"}
                return {"tab_id": 42, "url": "https://github.com/apliot/veeco", "title": "apliot/veeco", "text": "Release ready", "elements": [{"tag": "button", "selector": "#publish-btn", "text": "Publish"}]}
            return {"ok": True}

        ext_bridge.register_client("ext_test_1", _FakeExtWs(_fake_rpc), browser="Chrome")

        git_repo_dir = self.tmp / "clean_git_repo"
        git_repo_dir.mkdir(parents=True, exist_ok=True)

        with self.store.tx() as db:
            tid = create_candidate(db, {"line": "veeco", "title": "检查仓库", "body": "读取 PR", "flow": "quick", "agent": "codex", "reviewer": "codex"})
            confirm(db, [{"id": tid, "version": 1}])
            from workbench.store import claim
            job = claim(db, {"codex"})

        cap_tok = browser_auth.issue_task_bridge_capability(self.store.root, task_id=tid, line="veeco", lease=job["lease"])
        browser_auth.write_runtime_bridge_lease(
            self.store.root,
            api_url=api_url,
            task_id=tid,
            line="veeco",
            token=cap_tok,
            cwd_paths=[git_repo_dir],
        )

        # Simulate pooled daemon child process (`codex app-server` / `agy acp`) with NO VEECO_TASK_ID in env, running inside `git_repo_dir`!
        clean_env = {
            "PATH": f"{shim_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": os.environ.get("HOME", str(self.tmp)),
        }
        # Zero untracked files created inside `git_repo_dir`!
        self.assertEqual(list(git_repo_dir.iterdir()), [])

        # 1. Ungranted domain -> blocked with 403
        p_denied = subprocess.run([str(shim_exe), "ext-open", "https://github.com/apliot/veeco"], cwd=str(git_repo_dir), env=clean_env, capture_output=True, text=True)
        self.assertNotEqual(p_denied.returncode, 0)
        self.assertIn("尚未获授权", p_denied.stderr)

        # 2. Grant `github.com` via `/api/task/browser-grant` logic
        with self.store.tx() as db:
            browser_auth.grant_task_local_browser(db, task_id=tid, line="veeco", domains=["github.com"])

        # 3. `ext-open` + `ext-read` succeed for `github.com`, fail for `feishu.cn`
        p_open = subprocess.run([str(shim_exe), "ext-open", "https://github.com/apliot/veeco"], cwd=str(git_repo_dir), env=clean_env, capture_output=True, text=True)
        self.assertEqual(p_open.returncode, 0, p_open.stderr)
        self.assertEqual(json.loads(p_open.stdout)["tab_id"], 42)

        p_other = subprocess.run([str(shim_exe), "ext-open", "https://feishu.cn/docs"], cwd=str(git_repo_dir), env=clean_env, capture_output=True, text=True)
        self.assertNotEqual(p_other.returncode, 0)

        p_read = subprocess.run([str(shim_exe), "ext-read", "42"], cwd=str(git_repo_dir), env=clean_env, capture_output=True, text=True)
        self.assertEqual(p_read.returncode, 0, p_read.stderr)
        self.assertIn("Release ready", json.loads(p_read.stdout)["text"])

        # 4. 302 redirect to `accounts.google.com` on tab 42 is caught & blocked (`P0-6`)!
        redirect_mode["evil"] = True
        p_redir = subprocess.run([str(shim_exe), "ext-read", "42"], cwd=str(git_repo_dir), env=clean_env, capture_output=True, text=True)
        self.assertNotEqual(p_redir.returncode, 0)
        self.assertIn("未授权域名", p_redir.stderr)

        # 5. MCP `ScopedToolbox` exposes `veeco_local_browser_*` for active non-sandbox task, hides for sandbox
        tb_full = mcp_server.ScopedToolbox(self.store, line="veeco", task_id=tid, exec_mode="full")
        tool_names = {s["function"]["name"] for s in tb_full.schemas()}
        self.assertIn("veeco_local_browser_open", tool_names)
        self.assertIn("veeco_request_browser_auth", tool_names)
        tb_sbx = mcp_server.ScopedToolbox(self.store, line="veeco", task_id=tid, exec_mode="sandbox")
        self.assertNotIn("veeco_local_browser_open", {s["function"]["name"] for s in tb_sbx.schemas()})


if __name__ == "__main__":
    unittest.main()
