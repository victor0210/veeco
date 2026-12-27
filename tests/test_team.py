import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time
import unittest
from unittest import mock
import urllib.request

from workbench import ceo_channels, mcp_server, store as st, team, team_client, team_sanitizer, turn_distill


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_hub_ready(url: str, timeout: float = 8.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"org-hub failed to start on {url}")


class TeamUnitAndTwoNodeTests(unittest.TestCase):
    def test_schema_stays_v5_and_personal_line_hard_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = st.Store(Path(tmp))
            with s.read() as db:
                ver = db.execute("PRAGMA user_version").fetchone()[0]
                self.assertEqual(ver, 5)
                cols = {r[1] for r in db.execute("PRAGMA table_info(lines)").fetchall()}
                self.assertTrue({"org_id", "shared_line_id", "share_scope"}.issubset(cols))
                summ = team.snapshot_summary(db)
                self.assertFalse(summ["enabled"])
                self.assertEqual(summ["pending_count"], 0)

            with s.tx() as db:
                with self.assertRaises(st.Problem) as ctx:
                    team.create_outbound_inquiry(
                        db,
                        line_id="personal",
                        target_capability="finance",
                        question="请确认口径",
                    )
                self.assertEqual(ctx.exception.status, 403)

    def test_outbound_sanitizer_redacts_paths_and_secrets_and_forces_draft(self):
        # Synthetic example fixture strings (hygiene: allow)
        res = team_sanitizer.sanitize_outbound_payload(
            question="检查 /Users/demo/project/secret.env 中的配置",
            context_summary="日志里出现 Bearer abcdefghijklmnopqrstuvwx 与 API_KEY=demo_placeholder_99999",
            suggested_options=[{"label": "忽略 /Users/demo/tmp.txt"}],
        )
        self.assertNotIn("/Users/demo", res["question"])
        self.assertIn("<local_path>/secret.env", res["question"])
        self.assertIn("[REDACTED_SECRET]", res["context_summary"])
        self.assertTrue(res["has_sensitive_match"])
        self.assertNotIn("/Users/demo", res["suggested_options"][0]["label"])

        # Strip protocol block preserves normal text and removes VEECO_PEER_INQUIRY
        raw = '前置说明\n[VEECO_PEER_INQUIRY]{"target_capability":"fin","question":"确认GMV"}[/VEECO_PEER_INQUIRY]'
        parsed = team.detect_peer_inquiry(raw)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["target_capability"], "fin")
        self.assertEqual(turn_distill.strip_protocol_blocks(raw), "前置说明")

    def test_timeout_fallback_converts_waiting_peer_inquiry_to_agent_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = st.Store(Path(tmp))
            with s.tx() as db:
                db.execute("INSERT INTO lines(id,name) VALUES('shared_a','交易共享线')")
                team.save_org_membership(
                    db,
                    hub_url="http://127.0.0.1:8790",
                    org={"id": "org_1", "slug": "acme", "name": "Acme"},
                    member={"id": "mem_a", "user_handle": "alice", "display_name": "Alice", "role": "owner"},
                    default_shared_line={"id": "sline_1", "slug": "trade", "name": "交易线"},
                )
                team.bind_line_to_shared_line(db, "shared_a", org_id="org_1", shared_line_id="sline_1")
                cid = st.create_candidate(
                    db,
                    {"line": "shared_a", "title": "核对GMV", "body": "整理口径", "criteria": "完成", "flow": "quick", "agent": "codex"},
                )
                st.confirm(db, [{"id": cid, "version": 1}])
                inq = team.create_outbound_inquiry(
                    db,
                    line_id="shared_a",
                    source_task_id=cid,
                    source_task_title="核对GMV",
                    target_capability="order-settlement",
                    question="仅退款是否扣除？",
                    timeout_sec=60,
                    auto_send=True,
                )
                # Force wake into the past
                db.execute("UPDATE tasks SET wake=? WHERE id=?", (st.now() - 10, cid))
                st.claim(db, ["codex"])
                trow = db.execute("SELECT status, reason, wake FROM tasks WHERE id=?", (cid,)).fetchone()
                self.assertEqual(trow["status"], "waiting")
                self.assertEqual(trow["reason"], "agent_question")
                self.assertEqual(trow["wake"], 0)
                irow = db.execute("SELECT status FROM team_inquiries WHERE id=?", (inq["id"],)).fetchone()
                self.assertEqual(irow["status"], "expired")

    def test_two_node_end_to_end_with_live_org_hub(self):
        repo_root = Path(__file__).resolve().parent.parent
        hub_script = repo_root / "org-hub" / "server.mjs"
        port = _free_port()
        hub_url = f"http://127.0.0.1:{port}"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            hub_data = tmp_path / "hub-data"
            node_a_dir = tmp_path / "node-a"
            node_b_dir = tmp_path / "node-b"

            proc = subprocess.Popen(
                ["node", str(hub_script), "--host", "127.0.0.1", "--port", str(port), "--data", str(hub_data)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                _wait_hub_ready(hub_url)
                store_a = st.Store(node_a_dir)
                store_b = st.Store(node_b_dir)

                # 1. Alice creates org on live Org Hub
                c_res = team_client.hub_create_org(
                    store_a,
                    hub_url=hub_url,
                    name="Veeco Alpha Team",
                    owner_handle="alice",
                    owner_display_name="Alice",
                    default_shared_line_name="增长共享线",
                )
                org_id = c_res["org"]["org_id"]
                shared_line_id = c_res["default_shared_line"]["id"]

                # 2. Alice invites Bob & Bob joins
                inv = team_client.hub_create_invite(store_a, org_id, {"preset_role": "member", "max_uses": 3})
                j_res = team_client.hub_join_org(
                    store_b,
                    hub_url=hub_url,
                    invite_code=inv["invite_code"],
                    user_handle="bob",
                    display_name="Bob",
                )
                bob_member_id = j_res["member"]["id"]

                # 3. Alice defines capability and assigns to Bob
                team_client.hub_upsert_capabilities(
                    store_a,
                    org_id,
                    {
                        "capabilities": [
                            {
                                "slug": "order-settlement",
                                "title": "订单结算口径",
                                "description": "GMV 与退款核算",
                                "keywords": ["GMV", "退款"],
                            }
                        ],
                        "assignments": [
                            {"member_id": bob_member_id, "capability_slug": "order-settlement", "routing_weight": 100}
                        ],
                    },
                )
                team_client.sync_org_once(store_a, org_id, force_directory=True)
                team_client.sync_org_once(store_b, org_id, force_directory=True)

                # 4. Both bind a local shared line; Bob adds a private note (personal) and a shared note (growth_b)
                with store_a.tx() as db:
                    db.execute("INSERT INTO lines(id,name) VALUES('growth_a','增长项目')")
                    team.bind_line_to_shared_line(db, "growth_a", org_id=org_id, shared_line_id=shared_line_id)
                    hint = team.build_prompt_directory_hint(db, "growth_a")
                    self.assertIn("order-settlement", hint)
                    self.assertEqual(team.build_prompt_directory_hint(db, "personal"), "")

                with store_b.tx() as db:
                    db.execute("INSERT INTO lines(id,name) VALUES('growth_b','增长协同')")
                    team.bind_line_to_shared_line(db, "growth_b", org_id=org_id, shared_line_id=shared_line_id)
                    # Private note on personal line MUST NEVER leak into Bob's distilled card
                    db.execute(
                        "INSERT INTO notes(id,line,task,body,created) VALUES(?,?,?,?,?)",
                        (st.uid(), "personal", "", "PRIVATE_SECRET_GMV_NOTE 个人私密财务草稿", st.now()),
                    )
                    # Shared line note SHOULD be hit by Bob's scoped distiller
                    db.execute(
                        "INSERT INTO notes(id,line,task,body,created) VALUES(?,?,?,?,?)",
                        (st.uid(), "growth_b", "", "Q3 退款核算口径约定：仅退款订单按净成交扣除 GMV", st.now()),
                    )

                # 5. Test MCP tools on Node A
                box_a = mcp_server.ScopedToolbox(store_a, line="growth_a")
                dir_out = box_a.call("veeco_org_directory", {"query": "退款"})
                self.assertTrue(dir_out["bound"])
                self.assertEqual(len(dir_out["capabilities"]), 1)

                # 6. Alice creates task & Agent emits [VEECO_PEER_INQUIRY]
                with store_a.tx() as db:
                    tid = st.create_candidate(
                        db,
                        {"line": "growth_a", "title": "Q4 渠道 GMV 报表", "body": "核对退款口径", "criteria": "准确", "flow": "quick", "agent": "codex"},
                    )
                    st.confirm(db, [{"id": tid, "version": 1}])
                    job = st.claim(db, ["codex"])
                    self.assertIsNotNone(job)
                    self.assertIn("order-settlement", job["team_directory_hint"])
                    st.finish(
                        db,
                        job,
                        {
                            "ok": True,
                            "output": '需要确认口径。\n[VEECO_PEER_INQUIRY]{"target_capability":"order-settlement","urgency":"blocking","question":"仅退款订单是否从 Q4 GMV 中扣除？","context_summary":"核对 /Users/demo/gmv.sql 发现未过滤仅退款","suggested_options":[{"label":"扣除仅退款","detail":"与财务净成交一致"},{"label":"保留毛GMV","detail":"与投放一致"}]}[/VEECO_PEER_INQUIRY]',
                        },
                    )
                    trow = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid,)).fetchone()
                    self.assertEqual(trow["status"], "waiting")
                    self.assertTrue(trow["reason"].startswith("peer_inquiry:"))
                    inq_id = trow["reason"].removeprefix("peer_inquiry:")
                    # Default auto_send_inquiry=0 -> draft_confirm, confirm send now
                    sent = team.confirm_send_inquiry(db, inq_id)
                    self.assertEqual(sent["status"], "queued_outbox")
                    self.assertNotIn("/Users/demo", sent["context_summary"])

                # 7. Sync Node A (flush outbox) -> Sync Node B (pull inbound & run scoped distiller)
                sync_a1 = team_client.sync_org_once(store_a, org_id)
                self.assertEqual(sync_a1["flushed"], 1)
                sync_b1 = team_client.sync_org_once(store_b, org_id)
                self.assertGreaterEqual(sync_b1["applied"], 1)

                with store_b.read() as db:
                    pending_b = team.list_pending_inbound(db)
                    self.assertEqual(len(pending_b), 1)
                    card = pending_b[0]["distilled_card"]
                    hits = card["peer_context_hits"]
                    self.assertTrue(any("净成交扣除 GMV" in h["excerpt"] for h in hits))
                    # Hard privacy invariant: personal line note MUST NOT appear
                    self.assertFalse(any("PRIVATE_SECRET_GMV_NOTE" in h["excerpt"] for h in hits))

                # 8. Bob approves with revision optimistic lock -> sync B -> sync A -> Alice's task wakes up!
                with store_b.tx() as db:
                    # Wrong revision rejected with 409
                    with self.assertRaises(st.Problem) as rctx:
                        team.answer_inbound_inquiry(db, inq_id, option_index=0, revision=999)
                    self.assertEqual(rctx.exception.status, 409)
                    ans_rec = team.answer_inbound_inquiry(
                        db,
                        inq_id,
                        option_index=0,
                        answer_text="按 Q3 财务口径扣除仅退款，看板可单列毛 GMV",
                        revision=1,
                    )
                    self.assertEqual(ans_rec["status"], "answered")

                sync_b2 = team_client.sync_org_once(store_b, org_id)
                self.assertEqual(sync_b2["flushed"], 1)
                sync_a2 = team_client.sync_org_once(store_a, org_id)
                self.assertTrue(sync_a2["woke_any"])

                with store_a.read() as db:
                    trow_after = db.execute("SELECT status, reason, wake FROM tasks WHERE id=?", (tid,)).fetchone()
                    self.assertEqual(trow_after["status"], "queued")
                    self.assertEqual(trow_after["reason"], "")
                    self.assertEqual(trow_after["wake"], 0)
                    mats = db.execute("SELECT body FROM events WHERE task=? AND kind='material'", (tid,)).fetchall()
                    self.assertTrue(any("扣除仅退款" in m["body"] for m in mats))
                    # Shared decision note persisted on Node A shared line
                    notes_a = db.execute("SELECT body FROM notes WHERE line='growth_a'").fetchall()
                    self.assertTrue(any("团队拍板结论" in n["body"] for n in notes_a))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def test_one_click_feishu_connect_and_auto_managed_hub(self):
        port = _free_port()
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            with mock.patch.dict(os.environ, {"VEECO_ORG_HUB_PORT": str(port)}, clear=False):
                try:
                    # 1. Unauthenticated + CLI installed -> oauth_pending
                    with mock.patch.object(
                        ceo_channels,
                        "feishu_auth_status",
                        return_value={"ready": False, "cli_installed": True, "user_logged_in": False, "app_configured": False},
                    ), mock.patch.object(
                        ceo_channels,
                        "configure_feishu_auth",
                        return_value={
                            "ok": True,
                            "verification_url": "https://open.feishu.cn/mock-auth",
                            "user_code": "ABCD-1234",
                            "device_code": "dev_mock_1",
                            "expires_in": 300,
                            "status": {"ready": False, "cli_installed": True},
                        },
                    ):
                        r_pending = team_client.connect_feishu_team(store, {})
                        self.assertTrue(r_pending["ok"])
                        self.assertFalse(r_pending["connected"])
                        self.assertEqual(r_pending["mode"], "oauth_pending")
                        self.assertEqual(r_pending["device_code"], "dev_mock_1")

                    # 2. Unauthenticated + no CLI -> need_app_creds
                    with mock.patch.object(
                        ceo_channels,
                        "feishu_auth_status",
                        return_value={"ready": False, "cli_installed": False, "user_logged_in": False, "app_configured": False},
                    ):
                        r_need = team_client.connect_feishu_team(store, {})
                        self.assertEqual(r_need["mode"], "need_app_creds")

                    # 3. Ready Feishu identity -> auto-starts local hub & creates team with feishu_open_id bound
                    with mock.patch.object(
                        ceo_channels,
                        "feishu_auth_status",
                        return_value={
                            "ready": True,
                            "cli_installed": True,
                            "user_logged_in": True,
                            "user_label": "测试同学",
                            "user_open_id": "ou_demo_owner_001",
                            "app_configured": False,
                        },
                    ):
                        r_ok = team_client.connect_feishu_team(store, {})
                        self.assertTrue(r_ok["ok"])
                        self.assertTrue(r_ok["connected"])
                        self.assertEqual(r_ok["mode"], "created")
                        self.assertEqual(r_ok["org"]["name"], "测试同学的飞书团队")

                        with store.read() as db:
                            ov = team.overview(db, store_root=store.root)
                        self.assertEqual(len(ov["orgs"]), 1)
                        org_id = ov["orgs"][0]["org_id"]
                        members = ov["directories"][org_id]["members"]
                        self.assertEqual(members[0]["external_identity"].get("feishu_open_id"), "ou_demo_owner_001")

                        # 4. Calling again links cleanly without duplicating org
                        r_linked = team_client.connect_feishu_team(store, {})
                        self.assertTrue(r_linked["connected"])
                        self.assertEqual(r_linked["mode"], "linked")

                        # 5. Restarting managed hub picks up updated creds even if parent forgot PID map
                        old_lock = json.loads((Path(tmp) / "org-hub" / ".org-hub.lock").read_text("utf-8"))
                        old_proc = team_client._MANAGED_HUB_PROCS.pop(port, None)
                        team_client.ensure_local_org_hub(store.root, port=port, restart_if_managed=True)
                        if old_proc is not None:
                            old_proc.wait(timeout=3)
                        new_lock = json.loads((Path(tmp) / "org-hub" / ".org-hub.lock").read_text("utf-8"))
                        self.assertNotEqual(old_lock.get("pid"), new_lock.get("pid"))
                finally:
                    team_client.stop_managed_org_hub(port)

    def test_demo_inbound_inquiry_idempotent_and_never_enqueues_outbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = st.Store(Path(tmp))
            with s.tx() as db:
                team.save_org_membership(
                    db,
                    hub_url="http://127.0.0.1:8790",
                    org={"id": "org_demo", "slug": "demo", "name": "Demo Team"},
                    member={"id": "mem_me", "user_handle": "me", "display_name": "Me", "role": "owner"},
                )
                d1 = team.create_demo_inbound_inquiry(db, "org_demo")
                d2 = team.create_demo_inbound_inquiry(db, "org_demo")
                self.assertEqual(d1["id"], d2["id"])
                self.assertTrue(d1["id"].startswith("demo_inq_"))
                self.assertTrue((d1.get("distilled_card") or {}).get("is_demo"))

                answered = team.answer_inbound_inquiry(db, d1["id"], option_index=0, revision=1)
                self.assertEqual(answered["status"], "answered")
                outbox_cnt = db.execute("SELECT count(*) FROM team_outbox").fetchone()[0]
                self.assertEqual(outbox_cnt, 0)

                # Creating another demo after answering works and rejecting also skips outbox
                d3 = team.create_demo_inbound_inquiry(db, "org_demo")
                self.assertNotEqual(d3["id"], d1["id"])
                rejected = team.reject_inbound_inquiry(db, d3["id"], revision=1)
                self.assertEqual(rejected["status"], "rejected")
                self.assertEqual(db.execute("SELECT count(*) FROM team_outbox").fetchone()[0], 0)

    def test_search_feishu_contacts_filters_self_inactive_and_handles_missing_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(ceo_channels, "_find_lark_cli", return_value=""):
                missing = ceo_channels.search_feishu_contacts(root)
                self.assertTrue(missing["ok"])
                self.assertFalse(missing["available"])
                self.assertEqual(missing["contacts"], [])

            sample_stdout = json.dumps(
                {
                    "ok": True,
                    "data": {
                        "users": [
                            {"open_id": "ou_self_01", "localized_name": "本人", "is_activated": True, "department": "研发"},
                            {"open_id": "ou_peer_01", "localized_name": "张产品", "is_activated": True, "department": "产品部", "has_chatted": True},
                            {"open_id": "ou_peer_01", "localized_name": "张产品重复", "is_activated": True},
                            {"open_id": "ou_off_01", "localized_name": "离职同事", "is_activated": False},
                        ],
                        "has_more": False,
                    },
                }
            )
            fake_proc = mock.Mock(returncode=0, stdout=sample_stdout, stderr="")
            # Synthetic contact discovery has no real CLI/auth/network. Keep
            # actual host discovery disabled outside these explicit mocks.
            with (mock.patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "0"}),
                  mock.patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"),
                  mock.patch.object(
                      ceo_channels,
                      "feishu_auth_status",
                      return_value={"user_logged_in": True, "user_open_id": "ou_self_01"},
                  ),
                  mock.patch.object(ceo_channels.subprocess, "run", return_value=fake_proc) as run_mock):
                res = ceo_channels.search_feishu_contacts(root, query="张")
                self.assertTrue(res["ok"])
                self.assertTrue(res["available"])
                self.assertEqual(len(res["contacts"]), 1)
                self.assertEqual(res["contacts"][0]["open_id"], "ou_peer_01")
                self.assertEqual(res["contacts"][0]["display_name"], "张产品")
                self.assertEqual(res["contacts"][0]["department"], "产品部")
                called_args = run_mock.call_args[0][0]
                self.assertIn("--query", called_args)
                self.assertIn("张", called_args)

    def test_goal_tree_two_node_team_delegation_verify_and_downstream_unlock(self):
        from workbench import goals_plans

        with tempfile.TemporaryDirectory() as tmp:
            hub_dir = Path(tmp) / "hub"
            hub_dir.mkdir(parents=True)
            port = _free_port()
            hub_url = f"http://127.0.0.1:{port}"
            repo_root = Path(__file__).resolve().parent.parent
            proc = subprocess.Popen(
                ["node", str(repo_root / "org-hub" / "server.mjs"), "--host", "127.0.0.1", "--port", str(port), "--data", str(hub_dir)],
                cwd=str(repo_root),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                _wait_hub_ready(hub_url)
                store_a = st.Store(Path(tmp) / "alice")
                store_b = st.Store(Path(tmp) / "bob")

                created = team_client.hub_create_org(
                    store_a,
                    hub_url=hub_url,
                    name="Goal Deleg Team",
                    owner_display_name="Alice",
                    owner_handle="alice",
                    default_shared_line_name="产品联调线",
                )
                org_id = created["org"]["org_id"]
                shared_line_id = created["default_shared_line"]["id"]
                inv = team_client.hub_create_invite(store_a, org_id, {"preset_role": "member", "max_uses": 3})
                joined = team_client.hub_join_org(
                    store_b,
                    hub_url=hub_url,
                    invite_code=inv["invite_code"],
                    display_name="Bob",
                    user_handle="bob",
                )
                bob_member_id = joined["member"]["id"]

                with store_a.tx() as db:
                    db.execute("INSERT INTO lines(id,name) VALUES('prod_a','产品A')")
                    team.bind_line_to_shared_line(db, "prod_a", org_id=org_id, shared_line_id=shared_line_id)
                with store_b.tx() as db:
                    db.execute("INSERT INTO lines(id,name) VALUES('prod_b','产品B')")
                    team.bind_line_to_shared_line(db, "prod_b", org_id=org_id, shared_line_id=shared_line_id)

                team_client.sync_org_once(store_a, org_id, force_directory=True)
                team_client.sync_org_once(store_b, org_id, force_directory=True)

                # Alice launches a 3-node Goal Tree: m1 (local) -> m2 (external Bob) -> m3 (local downstream)
                with store_a.tx() as db:
                    launched = goals_plans.launch_goal(
                        db,
                        {
                            "line": "prod_a",
                            "title": "v0.3.0 联调上线",
                            "scope": "org",
                            "phases": [
                                {"id": "p1", "title": "阶段 1 · 准备"},
                                {"id": "p2", "title": "阶段 2 · 协作联调"},
                                {"id": "p3", "title": "阶段 3 · 收口"},
                            ],
                            "milestones": [
                                {"id": "m1", "phase_id": "p1", "title": "整理接口文档", "owner_type": "agent", "deps": []},
                                {
                                    "id": "m2",
                                    "phase_id": "p2",
                                    "title": "后端联调与压测",
                                    "body": "对照接口文档完成压测并给出通过报告",
                                    "owner_type": "external",
                                    "owner_label": "Bob·团队",
                                    "owner_member_id": bob_member_id,
                                    "deps": ["m1"],
                                },
                                {"id": "m3", "phase_id": "p3", "title": "最终发布收口", "owner_type": "agent", "deps": ["m2"]},
                            ],
                            "request_id": "goal-deleg-e2e-1",
                        },
                    )
                    gid = launched["id"]
                    m1_tid = launched["first_task_id"]
                    self.assertTrue(m1_tid)
                    # Finish m1 -> triggers pending delegate approval card for m2 (never auto-dispatches)
                    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (st.now(), m1_tid))
                    db.execute("INSERT OR REPLACE INTO deliveries(task,body,created) VALUES(?,?,?)", (m1_tid, "接口文档 v1 已产出", st.now()))
                    goals_plans.on_goal_task_finished(db, m1_tid)
                    g_mid = goals_plans.get_goal_detail(db, gid)
                    del_aps = [a for a in g_mid["pending_approvals"] if a["kind"] == "delegate" and a["status"] == "pending"]
                    self.assertEqual(len(del_aps), 1)

                    # Alice confirms delegate card -> creates real team_delegation & enqueues outbox
                    ap_res = goals_plans.handle_goal_approval(
                        db,
                        {"goal_id": gid, "approval_id": del_aps[0]["id"], "action": "confirm", "revision": g_mid["revision"]},
                    )
                    self.assertEqual(ap_res["delivery_channel"], "team")
                    self.assertTrue(ap_res["wake_team_sync"])
                    deleg_id = ap_res["delegation_id"]
                    self.assertTrue(deleg_id)

                # Sync Alice -> Hub -> Bob
                team_client.sync_org_once(store_a, org_id)
                team_client.sync_org_once(store_b, org_id)

                # Bob sees pending_accept delegation and NO auto-created local task yet
                with store_b.tx() as db:
                    in_delegs = team.list_pending_inbound_delegations(db)
                    self.assertEqual(len(in_delegs), 1)
                    self.assertEqual(in_delegs[0]["id"], deleg_id)
                    self.assertEqual(in_delegs[0]["status"], "pending_accept")
                    self.assertEqual(in_delegs[0]["local_task_id"], "")

                    # Bob manually accepts -> creates real local task on Bob's prod_b line
                    acc = team.accept_inbound_delegation(db, deleg_id, revision=1)
                    self.assertEqual(acc["status"], "accepted")
                    self.assertTrue(acc["local_task_id"])

                # Sync Bob -> Hub -> Alice: Alice's goal node updates to running (45%)
                team_client.sync_org_once(store_b, org_id)
                team_client.sync_org_once(store_a, org_id)
                with store_a.read() as db:
                    g_acc = goals_plans.get_goal_detail(db, gid)
                    m2_acc = next(n for n in g_acc["nodes"] if n["id"] == "m2")
                    self.assertEqual(m2_acc["delegation_status"], "accepted")
                    self.assertEqual(m2_acc["status"], "running")

                # Bob delivers sanitized summary
                with store_b.tx() as db:
                    team.deliver_inbound_delegation(
                        db,
                        deleg_id,
                        delivery_summary="压测 500 QPS 全部通过，脚本位于 /Users/bob/secret/bench.py",
                    )
                team_client.sync_org_once(store_b, org_id)
                team_client.sync_org_once(store_a, org_id)

                # Alice's Goal Tree receives waiting_review + verify_delegation approval card (with sanitized summary!)
                with store_a.tx() as db:
                    g_rev = goals_plans.get_goal_detail(db, gid)
                    ver_aps = [a for a in g_rev["pending_approvals"] if a["kind"] == "verify_delegation" and a["status"] == "pending"]
                    self.assertEqual(len(ver_aps), 1)
                    self.assertNotIn("/Users/bob/", ver_aps[0]["preview_text"])
                    self.assertIn("<local_path>/bench.py", ver_aps[0]["preview_text"])

                    # Alice verifies delivery -> m2 becomes done AND downstream m3 auto-dispatches!
                    v_res = goals_plans.handle_goal_approval(
                        db,
                        {"goal_id": gid, "approval_id": ver_aps[0]["id"], "action": "confirm", "revision": g_rev["revision"]},
                    )
                    g_done = v_res["goal"]
                    m2_done = next(n for n in g_done["nodes"] if n["id"] == "m2")
                    m3_unblocked = next(n for n in g_done["nodes"] if n["id"] == "m3")
                    self.assertEqual(m2_done["status"], "done")
                    self.assertEqual(m2_done["pct"], 100)
                    self.assertEqual(m3_unblocked["status"], "running")
                    self.assertTrue(m3_unblocked["task_id"])
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def test_feishu_direct_text_and_delegation_fallback_to_personal_lark_cli(self):
        from workbench import goals_plans

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. No enterprise app & no lark-cli -> clean failure
            with mock.patch.object(ceo_channels, "_find_lark_cli", return_value=""):
                miss = team_client.send_feishu_direct_text(root, open_id="ou_peer_1", text="进度催办")
                self.assertFalse(miss["delivered"])
                self.assertEqual(miss["channel"], "lark_cli_user")
                self.assertEqual(miss["reason"], "lark_cli_not_installed")

            # 2. No enterprise app & lark-cli installed -> falls back to `lark-cli im +messages-send --as user --user-id`
            ok_proc = mock.Mock(
                returncode=0,
                stdout=json.dumps({"ok": True, "data": {"message_id": "om_cli_user_001"}}),
                stderr="",
            )
            with mock.patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"), \
                 mock.patch.object(team_client.subprocess, "run", return_value=ok_proc) as run_mock:
                res = team_client.send_feishu_direct_text(
                    root,
                    open_id="ou_peer_1",
                    text="辛苦看下竞品文档进展",
                    idempotency_key="veeco_idem_001",
                )
                self.assertTrue(res["delivered"])
                self.assertEqual(res["channel"], "lark_cli_user")
                self.assertEqual(res["message_id"], "om_cli_user_001")
                cmd = run_mock.call_args[0][0]
                self.assertIn("+messages-send", cmd)
                self.assertIn("--as", cmd)
                self.assertIn("user", cmd)
                self.assertIn("--user-id", cmd)
                self.assertIn("ou_peer_1", cmd)
                self.assertIn("--idempotency-key", cmd)
                self.assertIn("veeco_idem_001", cmd)

            # 3. End-to-end: Goal delegation to Feishu virtual member on live Org Hub (without Bot App) -> auto lark-cli DM fallback
            hub_dir = root / "hub_cli_fb"
            hub_dir.mkdir(parents=True)
            port = _free_port()
            hub_url = f"http://127.0.0.1:{port}"
            repo_root = Path(__file__).resolve().parent.parent
            proc = subprocess.Popen(
                ["node", str(repo_root / "org-hub" / "server.mjs"), "--host", "127.0.0.1", "--port", str(port), "--data", str(hub_dir)],
                cwd=str(repo_root),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                _wait_hub_ready(hub_url)
                store_a = st.Store(root / "alice_cli_fb")
                created = team_client.hub_create_org(
                    store_a,
                    hub_url=hub_url,
                    name="CLI Fallback Team",
                    owner_display_name="Alice",
                    owner_handle="alice",
                    default_shared_line_name="协作共享线",
                )
                org_id = created["org"]["org_id"]
                shared_line_id = created["default_shared_line"]["id"]
                vm = team_client.hub_add_virtual_member(
                    store_a,
                    org_id,
                    {"display_name": "林川", "feishu_open_id": "ou_linchuan_cli_99"},
                )
                vm_id = vm["member"]["id"]
                with store_a.tx() as db:
                    db.execute("INSERT INTO lines(id,name) VALUES('line_fb','协作线')")
                    team.bind_line_to_shared_line(db, "line_fb", org_id=org_id, shared_line_id=shared_line_id)
                team_client.sync_org_once(store_a, org_id, force_directory=True)

                with store_a.tx() as db:
                    launched = goals_plans.launch_goal(
                        db,
                        {
                            "line": "line_fb",
                            "title": "飞书零配置委派测试",
                            "scope": "org",
                            "milestones": [
                                {
                                    "id": "m_ext",
                                    "phase_id": "p1",
                                    "title": "确认发版窗口",
                                    "owner_type": "external",
                                    "owner_label": "林川·飞书",
                                    "owner_member_id": vm_id,
                                    "deps": [],
                                }
                            ],
                            "request_id": "cli-fb-goal-1",
                        },
                    )
                    gid = launched["id"]
                    goals_plans.update_goal_node(
                        db,
                        {"goal_id": gid, "node_id": "m_ext", "delegate_now": True, "revision": launched["goal"]["revision"]},
                    )

                with mock.patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"), \
                     mock.patch.object(team_client.subprocess, "run", return_value=ok_proc) as run_mock:
                    team_client.sync_org_once(store_a, org_id)
                    self.assertTrue(run_mock.called)
                    cmd = run_mock.call_args[0][0]
                    self.assertIn("ou_linchuan_cli_99", cmd)

                with store_a.read() as db:
                    g_after = goals_plans.get_goal_detail(db, gid)
                    node = g_after["nodes"][0]
                    self.assertEqual(node["wait_text"], "已发个人飞书 · 待确认")
                    self.assertTrue(any("个人飞书（lark-cli）" in e["body"] for e in g_after["pm_feed"]))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()

    def test_personal_cli_reply_classifier_and_goal_tree_routing_guardrails(self):
        from workbench import goals_plans, team_feishu_reply

        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            with store.tx() as db:
                team.save_org_membership(
                    db,
                    hub_url="http://127.0.0.1:8790",
                    org={"id": "org_cli_r", "slug": "clir", "name": "CLI Reply Org"},
                    member={"id": "mem_a", "user_handle": "alice", "display_name": "Alice", "role": "owner"},
                    default_shared_line={"id": "sl_r", "slug": "sl-r", "name": "共享线"},
                )
                db.execute("INSERT INTO lines(id,name) VALUES('line_r','研发线')")
                team.bind_line_to_shared_line(db, "line_r", org_id="org_cli_r", shared_line_id="sl_r")
                team.sync_directory_cache(
                    db,
                    "org_cli_r",
                    {
                        "directory_version": 2,
                        "members": [
                            {
                                "id": "mem_lin",
                                "user_handle": "lin",
                                "display_name": "林川",
                                "member_kind": "feishu_virtual",
                                "external_identity": {"feishu_open_id": "ou_lin_reply_01"},
                            }
                        ],
                        "capabilities": [],
                        "shared_lines": [{"id": "sl_r", "slug": "sl-r", "name": "共享线"}],
                    },
                )
                launched = goals_plans.launch_goal(
                    db,
                    {
                        "line": "line_r",
                        "title": "私聊语义流转验证",
                        "scope": "org",
                        "milestones": [
                            {
                                "id": "m_cli",
                                "phase_id": "p1",
                                "title": "竞品价格对比表整理",
                                "owner_type": "external",
                                "owner_label": "林川·飞书",
                                "owner_member_id": "mem_lin",
                                "deps": [],
                            }
                        ],
                        "request_id": "cli-reply-goal-1",
                    },
                )
                gid = launched["id"]
                upd = goals_plans.update_goal_node(
                    db,
                    {"goal_id": gid, "node_id": "m_cli", "delegate_now": True, "revision": launched["goal"]["revision"]},
                )
                deleg_id = upd["delegation_id"]
                db.execute(
                    """UPDATE team_delegations
                       SET status='pending_accept', feishu_peer_open_id='ou_lin_reply_01',
                           feishu_chat_id='oc_p2p_lin', feishu_message_id='om_sent_01'
                       WHERE id=?""",
                    (deleg_id,),
                )

            # 1. Irrelevant chitchat MUST be ignored (no status mutation)
            chat_msg = {
                "ok": True,
                "chat_id": "oc_p2p_lin",
                "items": [
                    {
                        "message_id": "om_r_chitchat",
                        "create_time": str(st.now() + 10),
                        "sender": {"id": {"open_id": "ou_lin_reply_01"}},
                        "body": {"content": json.dumps({"text": "哈哈中午吃啥"})},
                    }
                ],
            }
            with mock.patch.object(team_feishu_reply, "fetch_p2p_recent_messages", return_value=chat_msg):
                r1 = team_feishu_reply.poll_cli_delegation_replies(store, fast_provider_cfg=None, has_deepseek_key=False)
                self.assertEqual(r1["updated"], 0)

            # 2. Quoted accept reply -> automatically moves to `accepted`
            accept_msg = {
                "ok": True,
                "chat_id": "oc_p2p_lin",
                "items": [
                    {
                        "message_id": "om_r_accept",
                        "parent_id": "om_sent_01",
                        "create_time": str(st.now() + 20),
                        "sender": {"id": {"open_id": "ou_lin_reply_01"}},
                        "body": {"content": json.dumps({"text": "收到，我下午就来做"})},
                    }
                ],
            }
            with mock.patch.object(team_feishu_reply, "fetch_p2p_recent_messages", return_value=accept_msg):
                r2 = team_feishu_reply.poll_cli_delegation_replies(store, fast_provider_cfg=None, has_deepseek_key=False)
                self.assertEqual(r2["updated"], 1)
            with store.read() as db:
                row = db.execute("SELECT status FROM team_delegations WHERE id=?", (deleg_id,)).fetchone()
                self.assertEqual(row["status"], "accepted")

            # 3. Delivery reply -> MUST stop at `waiting_review` (NEVER auto-`done`) and create Goal Tree verify card!
            deliver_msg = {
                "ok": True,
                "chat_id": "oc_p2p_lin",
                "items": [
                    {
                        "message_id": "om_r_done",
                        "parent_id": "om_sent_01",
                        "create_time": str(st.now() + 30),
                        "sender": {"id": {"open_id": "ou_lin_reply_01"}},
                        "body": {"content": json.dumps({"text": "竞品价格对比表做完了，文档在 https://example.feishu.cn/docx/abc123"})},
                    }
                ],
            }
            with mock.patch.object(team_feishu_reply, "fetch_p2p_recent_messages", return_value=deliver_msg):
                r3 = team_feishu_reply.poll_cli_delegation_replies(store, fast_provider_cfg=None, has_deepseek_key=False)
                self.assertEqual(r3["updated"], 1)
            with store.read() as db:
                row = db.execute("SELECT status, delivery_summary FROM team_delegations WHERE id=?", (deleg_id,)).fetchone()
                self.assertEqual(row["status"], "waiting_review")
                self.assertIn("feishu.cn/docx/abc123", row["delivery_summary"])
                g_rev = goals_plans.get_goal_detail(db, gid)
                node = g_rev["nodes"][0]
                self.assertNotEqual(node["status"], "done")
                self.assertEqual(node["delegation_status"], "waiting_review")
                ver_aps = [a for a in g_rev["pending_approvals"] if a["kind"] == "verify_delegation" and a["status"] == "pending"]
                self.assertEqual(len(ver_aps), 1)


if __name__ == "__main__":
    unittest.main()
