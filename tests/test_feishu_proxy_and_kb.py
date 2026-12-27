import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from workbench import ceo_channels, feishu_kb, feishu_proxy, store as st


class FeishuProxyAndKbTests(unittest.TestCase):
    def test_schema_stays_v5_and_defaults_privacy_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            with store.read() as db:
                ver = db.execute("PRAGMA user_version").fetchone()[0]
                self.assertEqual(ver, 5)
                cfg = feishu_proxy.get_config(db)
                self.assertEqual(cfg["scope_mode"], "selected")
                self.assertFalse(cfg["auto_poll"])
                pol = feishu_proxy.resolve_effective_policy(db)
                self.assertEqual(pol["max_level"], "research_draft")
            with store.tx() as db:
                kb_ov = feishu_kb.overview(db, store.root)
                self.assertTrue(kb_ov["write_jail_active"])
                self.assertIsNotNone(kb_ov["spaces_by_tier"]["local_private"])

    def test_scope_modes_watermark_muted_l0_gate_and_coalescing(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            # Seed 3 chats: 1 P2P, 1 normal group (unchecked), 1 muted group
            all_chats = [
                {"chat_id": "oc_p2p_1", "chat_mode": "p2p", "name": "Alice", "active_time": str(st.now())},
                {"chat_id": "oc_grp_active", "chat_mode": "group", "name": "研发大群", "active_time": str(st.now())},
                {"chat_id": "oc_grp_muted", "chat_mode": "group", "name": "告警免打扰群", "active_time": str(st.now())},
            ]
            unmuted_chats = [all_chats[0], all_chats[1]]

            def fake_cli(args, timeout=25):
                if "+chat-list" in args:
                    if "--exclude-muted" in args:
                        return True, {"ok": True, "data": {"chats": unmuted_chats}}, ""
                    return True, {"ok": True, "data": {"chats": all_chats}}, ""
                if "+chat-messages-list" in args:
                    cid = args[args.index("--chat-id") + 1]
                    t0 = st.now() - 20
                    if cid == "oc_p2p_1":
                        return True, {
                            "ok": True,
                            "data": {
                                "messages": [
                                    {"message_id": "om_1", "create_time": str(t0 * 1000), "sender": {"id": "ou_peer", "name": "Alice"}, "content": '{"text":"方便看下 Q4 退款口径吗？"}'},
                                    {"message_id": "om_2", "create_time": str((t0 + 15) * 1000), "sender": {"id": "ou_peer", "name": "Alice"}, "content": '{"text":"下午评审前要确认一下"}'},
                                    # Self message should be skipped
                                    {"message_id": "om_self", "create_time": str((t0 + 20) * 1000), "sender": {"id": "ou_me", "name": "Me"}, "content": '{"text":"好的稍等"}'},
                                ]
                            },
                        }, ""
                    if cid == "oc_grp_muted":
                        return True, {
                            "ok": True,
                            "data": {
                                "messages": [
                                    {"message_id": "om_m1", "create_time": str(t0 * 1000), "sender": {"id": "ou_bot", "name": "Bot"}, "content": '{"text":"每日例行巡检正常完成"}'},
                                ]
                            },
                        }, ""
                    return True, {
                        "ok": True,
                        "data": {
                            "messages": [
                                {"message_id": "om_g1", "create_time": str(t0 * 1000), "sender": {"id": "ou_dev", "name": "Bob"}, "content": '{"text":"麻烦帮忙排查一下同步超时 bug"}'},
                            ]
                        },
                    }, ""
                return True, {"ok": True, "data": {}}, ""

            with mock.patch.object(
                ceo_channels,
                "feishu_auth_status",
                return_value={"ready": True, "user_logged_in": True, "user_label": "DemoUser", "user_open_id": "ou_me"},
            ), mock.patch.object(feishu_proxy, "_run_lark_cli", side_effect=fake_cli):
                # 1. Default scope='selected': scans ONLY P2P (group unchecked)
                res1 = feishu_proxy.scan_feishu_once(store, force=True, sync_chats=True)
                self.assertEqual(res1["discovered_chats"], 3)
                self.assertEqual(res1["scanned_chats"], 1)
                self.assertEqual(res1["new_items"], 1)  # om_1 + om_2 coalesced into 1 card!

                # 2. Second non-force scan: watermark gate skips unchanged P2P chat
                res2 = feishu_proxy.scan_feishu_once(store, force=False, sync_chats=False)
                self.assertEqual(res2["scanned_chats"], 0)
                self.assertGreaterEqual(res2["skipped_watermark"], 1)

                # 3. Switch to all_including_muted -> scans active group + muted group
                with store.tx() as db:
                    feishu_proxy.update_config(db, {"scope_mode": "all_including_muted"})
                res3 = feishu_proxy.scan_feishu_once(store, force=False, sync_chats=False)
                self.assertEqual(res3["scanned_chats"], 2)
                self.assertEqual(res3["muted_digests"], 1)

                with store.read() as db:
                    pov = feishu_proxy.overview(db, store.root)
                    kinds = {it["item_kind"] for it in pov["pending_items"]}
                    self.assertIn("reply_draft", kinds)
                    self.assertIn("task_proposal", kinds)
                    self.assertIn("muted_digest", kinds)

                # 4. Blacklist override ('exclude') blocks even under all_including_muted
                with store.tx() as db:
                    feishu_proxy.update_chat_watch(db, "oc_grp_muted", watch_mode="exclude")
                    pov2 = feishu_proxy.overview(db, store.root)
                    muted_chat = next(c for c in pov2["chats"] if c["chat_id"] == "oc_grp_muted")
                    self.assertFalse(muted_chat["in_current_scope"])

    def test_policy_matrix_precedence_echo_guard_and_actions(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            with store.tx() as db:
                db.execute("INSERT INTO lines(id,name) VALUES('proj_x','项目X')")
                feishu_proxy.upsert_policy(db, scope_type="global", max_level="research_draft")
                feishu_proxy.upsert_policy(db, scope_type="line", scope_id="proj_x", max_level="safe_execute")
                feishu_proxy.upsert_policy(db, scope_type="chat", scope_id="oc_vip", max_level="delegated_reply", cooldown_seconds=20)

                p_glob = feishu_proxy.resolve_effective_policy(db)
                p_line = feishu_proxy.resolve_effective_policy(db, line_id="proj_x")
                p_chat = feishu_proxy.resolve_effective_policy(db, line_id="proj_x", chat_id="oc_vip")
                self.assertEqual(p_glob["max_level"], "research_draft")
                self.assertEqual(p_line["max_level"], "safe_execute")
                self.assertEqual(p_chat["max_level"], "delegated_reply")

                # Echo-Loop guard trips on auto_sent >= 1 or proxy marker
                g0 = feishu_proxy.check_echo_guard(db, "oc_vip", "正常消息")
                self.assertFalse(g0["tripped"])
                g_mark = feishu_proxy.check_echo_guard(db, "oc_vip", "[veeco-auto] 已收到")
                self.assertTrue(g_mark["tripped"])
                db.execute(
                    "INSERT INTO feishu_proxy_echo_log(chat_id, msg_hash, auto_sent, created_at) VALUES(?,?,1,?)",
                    ("oc_vip", "hash1", st.now()),
                )
                g_cnt = feishu_proxy.check_echo_guard(db, "oc_vip", "普通后续")
                self.assertTrue(g_cnt["tripped"])

                # Demo items -> promote to task & save to L1 local private KB & demo reply
                demos = feishu_proxy.create_demo_proxy_items(db)
                self.assertEqual(len(demos), 2)
                reply_item = next(d for d in demos if d["item_kind"] == "reply_draft")
                task_item = next(d for d in demos if d["item_kind"] == "task_proposal")

                # Wrong revision -> 409
                with self.assertRaises(st.Problem) as rctx:
                    feishu_proxy.promote_item_to_task(db, task_item["id"], revision=999)
                self.assertEqual(rctx.exception.status, 409)

                promoted = feishu_proxy.promote_item_to_task(db, task_item["id"], line_id="proj_x", confirm_now=True, revision=1)
                self.assertTrue(promoted["task_id"])
                trow = db.execute("SELECT status, line FROM tasks WHERE id=?", (promoted["task_id"],)).fetchone()
                self.assertEqual(trow["status"], "queued")
                self.assertEqual(trow["line"], "proj_x")

            sent = feishu_proxy.send_item_reply(store, reply_item["id"], reply_text="演练回复已确认", revision=1)
            self.assertEqual(sent["status"], "sent")

            saved = feishu_proxy.save_item_to_kb(store, reply_item["id"], tier="feishu_team")
            # Privacy guard forces proxy chat saves to L1 local_private instead of jumping directly to L3
            self.assertEqual(saved["entry"]["tier"], "local_private")
            self.assertTrue(Path(saved["entry"]["local_file_path"]).is_file())

    def test_three_tier_kb_write_jail_sanitization_and_skill_compile(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            # 1. Create L1 local private entry with sensitive local path, secret, phone, email
            # Synthetic test strings (hygiene: allow)
            e1 = feishu_kb.create_entry(
                store,
                title="数据库备份避坑 /Users/demo/ops/backup.sh",
                content_md="执行 /Users/demo/ops/backup.sh 发现 API_KEY=demo_secret_token_999，联系 13800138000 或 dev@example.com，切记用 VACUUM INTO 备份 SQLite WAL。",
                tier="local_private",
                kind="pitfall",
                line_id="personal",
            )
            self.assertEqual(e1["tier"], "local_private")
            self.assertTrue(Path(e1["local_file_path"]).is_file())

            # Hard privacy barrier: external recall (include_private=False) MUST NOT leak L1 private entry
            with store.read() as db:
                ext_hits = feishu_kb.recall_for_query(db, "VACUUM SQLite", include_private=False)
                self.assertEqual(ext_hits, [])
                priv_hits = feishu_kb.recall_for_query(db, "VACUUM SQLite", include_private=True)
                self.assertEqual(len(priv_hits), 1)

                # Promote preview exposes exact diff & redaction tags
                prev = feishu_kb.preview_promote(db, e1["id"], target_tier="feishu_team")
                san = prev["sanitized"]
                self.assertNotIn("/Users/demo", san["clean_content"])
                self.assertNotIn("13800138000", san["clean_content"])
                self.assertNotIn("dev@example.com", san["clean_content"])
                self.assertIn("[REDACTED_SECRET]", san["clean_content"])
                self.assertIn("[REDACTED_PHONE]", san["clean_content"])
                self.assertIn("[REDACTED_EMAIL]", san["clean_content"])
                self.assertGreaterEqual(san["changed_count"], 1)

            # 2. Initialize L3 team space with mocked lark-cli & verify Write Jail enforcement
            def fake_kb_cli(args, timeout=25):
                if "drive" in args and "+create-folder" in args:
                    return {"ok": True, "data": {"token": "fld_veeco_root_1", "url": "https://feishu.cn/drive/folder/fld_veeco_root_1"}}
                if "docs" in args and "+create" in args:
                    return {"ok": True, "data": {"document": {"document_id": "dox_created_1", "revision_id": 1, "url": "https://feishu.cn/docx/dox_created_1"}}}
                if "docs" in args and "+update" in args:
                    return {"ok": True, "data": {"document": {"document_id": "dox_created_1", "revision_id": 2}}}
                return {"ok": True, "data": {}}

            with mock.patch.object(feishu_kb, "_run_lark_cli", side_effect=fake_kb_cli):
                sp = feishu_kb.bind_or_init_feishu_space(
                    store,
                    tier="feishu_team",
                    name="Veeco 协作空间",
                    root_kind="drive",
                )
                self.assertEqual(sp["root_token"], "fld_veeco_root_1")

                # Write Jail MUST reject any arbitrary outside org document token with 403
                with store.read() as db:
                    with self.assertRaises(st.Problem) as jctx:
                        feishu_kb.assert_in_write_jail(db, sp["id"], "dox_external_org_doc_999")
                    self.assertEqual(jctx.exception.status, 403)

                # Promote L1 -> L3 (auto-sanitized + synced into Write Jail)
                prom = feishu_kb.promote_entry(store, e1["id"], target_tier="feishu_team", sync_remote=True)
                e3 = prom["promoted"]
                self.assertEqual(e3["tier"], "feishu_team")
                self.assertEqual(e3["remote_token"], "dox_created_1")
                self.assertNotIn("13800138000", e3["content_md"])

                # Subsequent sync appends (rev 2) inside Write Jail; outside override is blocked (403)
                with self.assertRaises(st.Problem) as bctx:
                    feishu_kb.sync_entry_to_feishu(store, e3["id"], target_token_override="dox_outside_jail")
                self.assertEqual(bctx.exception.status, 403)

                e3_appended = feishu_kb.sync_entry_to_feishu(store, e3["id"])
                self.assertEqual(e3_appended["remote_rev"], 2)

                # Validate twice + compile to structured SKILL.md draft
                with store.tx() as db:
                    feishu_kb.record_validation(db, e3["id"])
                    val2 = feishu_kb.record_validation(db, e3["id"])
                    self.assertEqual(val2["validated_count"], 2)
                skill_entry = feishu_kb.compile_skill_draft(store, e3["id"], sync_remote=False)
                self.assertEqual(skill_entry["kind"], "skill_draft")
                self.assertIn("name:", skill_entry["content_md"])
                self.assertIn("## 验收红线", skill_entry["content_md"])

    def test_missing_active_time_rank_watermark_and_drive_inspect_url_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            # Simulate lark-cli 1.0.77 +chat-list omitting active_time while sorting by activity
            order_state = {"list": [
                {"chat_id": "oc_top", "chat_mode": "p2p", "name": "Top"},
                {"chat_id": "oc_second", "chat_mode": "p2p", "name": "Second"},
            ]}
            polled_ids = []

            def fake_cli(args, timeout=25):
                if "+chat-list" in args:
                    return True, {"ok": True, "data": {"chats": list(order_state["list"])}}, ""
                if "+chat-messages-list" in args:
                    polled_ids.append(args[args.index("--chat-id") + 1])
                    return True, {"ok": True, "data": {"messages": []}}, ""
                return True, {"ok": True, "data": {}}, ""

            with mock.patch.object(
                ceo_channels,
                "feishu_auth_status",
                return_value={"ready": True, "user_logged_in": True, "user_label": "DemoUser", "user_open_id": "ou_me"},
            ), mock.patch.object(feishu_proxy, "_run_lark_cli", side_effect=fake_cli):
                # Poll 1: both chats discovered & scanned
                feishu_proxy.scan_feishu_once(store, force=False, sync_chats=True)
                self.assertEqual(polled_ids, ["oc_top", "oc_second"])
                polled_ids.clear()

                # Poll 2 (same order, immediate): oc_second stays at rank 1 and is skipped by watermark
                with store.tx() as db:
                    # Keep last_polled_ts fresh (>= last_active_ts) to verify rank-stable skip
                    db.execute("UPDATE feishu_proxy_chats SET last_polled_ts=last_active_ts+5")
                feishu_proxy.scan_feishu_once(store, force=False, sync_chats=True)
                self.assertNotIn("oc_second", polled_ids)

                # Poll 3: oc_second moves up to rank 0 -> advances synthetic active_ts and gets scanned
                polled_ids.clear()
                order_state["list"] = [
                    {"chat_id": "oc_second", "chat_mode": "p2p", "name": "Second"},
                    {"chat_id": "oc_top", "chat_mode": "p2p", "name": "Top"},
                ]
                with store.tx() as db:
                    db.execute("UPDATE feishu_proxy_chats SET last_active_ts=last_active_ts-10, last_polled_ts=last_polled_ts-10")
                feishu_proxy.scan_feishu_once(store, force=False, sync_chats=True)
                self.assertIn("oc_second", polled_ids)

            # Verify bind_or_init_feishu_space passes --url to drive +inspect
            inspect_cmds = []

            def fake_inspect(args, timeout=25):
                inspect_cmds.append(list(args))
                return {"ok": True, "data": {"node_token": "wik_inspected_1", "title": "Veeco 测试空间", "type": "wiki"}}

            with mock.patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"), mock.patch.object(
                feishu_kb, "_run_lark_cli", side_effect=fake_inspect
            ):
                sp = feishu_kb.bind_or_init_feishu_space(
                    store,
                    tier="feishu_team",
                    existing_token_or_url="https://example.feishu.cn/wiki/wik_raw_1",
                )
                self.assertEqual(sp["root_token"], "wik_inspected_1")
                self.assertTrue(inspect_cmds)
                self.assertIn("--url", inspect_cmds[0])

    def test_overviews_are_strictly_read_only_and_skip_external_calls_in_tx(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            with mock.patch.object(
                ceo_channels,
                "feishu_auth_status",
                side_effect=AssertionError("external lark-cli probe must not run inside SQLite tx"),
            ):
                with store.read() as db:
                    db.execute("PRAGMA query_only = ON")
                    pol = feishu_proxy.resolve_effective_policy(db)
                    self.assertEqual(pol["max_level"], "research_draft")
                    pov = feishu_proxy.overview(db, store.root, include_feishu=False)
                    self.assertEqual(pov["global_policy"]["max_level"], "research_draft")
                    self.assertEqual(pov["feishu"], {})
                    kb_ov = feishu_kb.overview(db, store.root)
                    self.assertIsNotNone(kb_ov["spaces_by_tier"]["local_private"])
                    self.assertTrue(kb_ov["write_jail_active"])

    def test_signal_noise_funnel_bot_filter_replied_skip_and_reclean(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            all_chats = [
                {"chat_id": "oc_bot_p2p", "chat_mode": "p2p", "name": "CI 机器人", "active_time": str(st.now())},
                {"chat_id": "oc_nancy", "chat_mode": "p2p", "name": "Nancy", "active_time": str(st.now())},
                {"chat_id": "oc_answered", "chat_mode": "p2p", "name": "Bob", "active_time": str(st.now())},
            ]

            def fake_cli(args, timeout=25):
                if "+chat-list" in args:
                    return True, {"ok": True, "data": {"chats": all_chats}}, ""
                if "+chat-messages-list" in args:
                    cid = args[args.index("--chat-id") + 1]
                    t0 = st.now() - 300
                    if cid == "oc_bot_p2p":
                        return True, {
                            "ok": True,
                            "data": {
                                "messages": [
                                    {
                                        "message_id": "om_b1",
                                        "msg_type": "interactive",
                                        "create_time": str(t0 * 1000),
                                        "sender": {"id": "cli_bot123", "sender_type": "app", "name": "CI"},
                                        "content": '{"header":{"title":{"content":"每日构建完成"}},"elements":[{"tag":"markdown","content":"全部通过"}]}',
                                    },
                                    {
                                        "message_id": "om_b2",
                                        "msg_type": "interactive",
                                        "create_time": str((t0 + 10) * 1000),
                                        "sender": {"id": "cli_bot123", "sender_type": "app", "name": "CI"},
                                        "content": '{"header":{"title":{"content":"定时同步完成"}},"elements":[{"tag":"markdown","content":"无变更"}]}',
                                    },
                                ]
                            },
                        }, ""
                    if cid == "oc_nancy":
                        return True, {
                            "ok": True,
                            "data": {
                                "messages": [
                                    {"message_id": "om_n1", "create_time": str(t0 * 1000), "sender": {"id": "ou_nancy", "sender_type": "user", "name": "Nancy"}, "content": '{"text":"嗯嗯，慢慢弄"}'},
                                    {"message_id": "om_n2", "create_time": str((t0 + 2400) * 1000), "sender": {"id": "ou_nancy", "sender_type": "user", "name": "Nancy"}, "content": '{"text":"先上吧，后面再调，哈哈"}'},
                                ]
                            },
                        }, ""
                    return True, {
                        "ok": True,
                        "data": {
                            "messages": [
                                {"message_id": "om_a1", "create_time": str(t0 * 1000), "sender": {"id": "ou_bob", "sender_type": "user", "name": "Bob"}, "content": '{"text":"线上登录报错帮忙看下？"}'},
                                {"message_id": "om_a2", "create_time": str((t0 + 20) * 1000), "sender": {"id": "ou_me", "sender_type": "user", "name": "Me"}, "content": '{"text":"已排查并修复发版，现在恢复正常了"}'},
                            ]
                        },
                    }, ""
                return True, {"ok": True, "data": {}}, ""

            with mock.patch.object(
                ceo_channels,
                "feishu_auth_status",
                return_value={"ready": True, "user_logged_in": True, "user_label": "Me", "user_open_id": "ou_me"},
            ), mock.patch.object(feishu_proxy, "_run_lark_cli", side_effect=fake_cli):
                res = feishu_proxy.scan_feishu_once(store, force=True, sync_chats=True)
                # All 3 noisy chats (bot cards, chitchat, already substantively replied) produce 0 spam cards!
                self.assertEqual(res["new_items"], 0)
                self.assertEqual(res["filtered_bot"], 2)
                self.assertEqual(res["filtered_noise"], 2)
                self.assertEqual(res["filtered_replied"], 1)

            # Verify reclean_pending_items & restore_item on legacy noisy DB rows
            stamp = st.now()
            with store.tx() as db:
                db.execute(
                    """INSERT INTO feishu_proxy_items(
                         id, chat_id, chat_name, chat_type, thread_key, item_kind, status,
                         autonomy_level, self_review_json, summary, draft_body, source_excerpt,
                         source_msg_ids_json, target_line_id, linked_task_id, linked_kb_id,
                         is_muted_source, echo_guard_flag, revision, created_at, updated_at
                       ) VALUES
                       ('fpi_old_bot','oc_b','Bot','p2p','t1','task_proposal','pending','research_draft','{}','old','d','{"elements":[{"tag":"markdown"}]}','["m1"]','personal','','',0,0,1,?,?),
                       ('fpi_old_chat','oc_n','Nancy','p2p','t2','reply_draft','pending','research_draft','{}','old','收到，关于「Nancy: 嗯嗯，慢慢弄」','Nancy: 嗯嗯，慢慢弄','["m2"]','personal','','',0,0,1,?,?),
                       ('fpi_real_1','oc_r','Alice','p2p','t3','reply_draft','pending','research_draft','{}','待回复建议（Alice）：Q4 口径确认吗？','收到，关于「Q4 口径确认吗？」','Alice: Q4 口径确认吗？','["m3"]','personal','','',0,0,1,?,?)""",
                    (stamp, stamp, stamp, stamp, stamp, stamp),
                )
                clean_res = feishu_proxy.reclean_pending_items(db)
                self.assertEqual(clean_res["filtered_bot"], 1)
                self.assertEqual(clean_res["filtered_noise"], 1)
                self.assertEqual(clean_res["kept"], 1)
                ov = feishu_proxy.overview(db, store.root, include_feishu=False)
                self.assertEqual(len(ov["pending_items"]), 1)
                self.assertEqual(ov["pending_items"][0]["id"], "fpi_real_1")
                self.assertFalse(ov["pending_items"][0]["draft_body"].startswith("收到，关于「"))
                self.assertEqual(len(ov["filtered_items"]), 2)
                # 1-click restore works cleanly
                restored = feishu_proxy.restore_item(db, "fpi_old_chat")
                self.assertEqual(restored["status"], "pending")

    def test_feishu_capability_probe_structured_missing_scope_and_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            fake_status_out = json.dumps({
                "identities": {
                    "bot": {"status": "ready", "available": True},
                    "user": {
                        "status": "ready",
                        "available": True,
                        "openId": "ou_demo_1",
                        "userName": "DemoUser",
                        "tokenStatus": "valid",
                        "scope": "im:chat:read im:message.p2p_msg:get_as_user contact:user:search docx:document:create",
                    },
                }
            })

            def fake_subproc(cmd, **kwargs):
                m = mock.MagicMock()
                m.returncode = 0
                m.stderr = ""
                if "status" in cmd:
                    m.stdout = fake_status_out
                elif "login" in cmd:
                    m.stdout = json.dumps({"verification_uri_complete": "https://open.feishu.cn/device?code=ABC", "device_code": "dev_123", "user_code": "ABCD-1234", "expires_in": 300})
                else:
                    m.stdout = "{}"
                return m

            # CI disables actual Lark probing. This scope has both executable
            # discovery and subprocess mocked, so let the synthetic probe run.
            with (mock.patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "0"}),
                  mock.patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"),
                  mock.patch.object(ceo_channels.subprocess, "run", side_effect=fake_subproc) as cli_mock):
                st_obj = ceo_channels.feishu_auth_status(store.root)
                self.assertTrue(st_obj["capabilities"]["read_chats"])
                self.assertTrue(st_obj["capabilities"]["read_messages"])
                self.assertFalse(st_obj["capabilities"]["send_reply"])
                self.assertIn("im:message.send_as_user", st_obj["missing_scopes"])

                grant = ceo_channels.configure_feishu_auth(store.root, {"mode": "grant_scopes"})
                self.assertTrue(grant["ok"])
                self.assertEqual(grant["device_code"], "dev_123")
                self.assertIn("im:message.send_as_user", grant["scopes"])
                self.assertTrue(any("status" in c.args[0] for c in cli_mock.call_args_list))
                self.assertTrue(any("login" in c.args[0] for c in cli_mock.call_args_list))

            # Verify send_item_reply raises clean human Problem (403) with structured extra, never raw JSON
            stamp = st.now()
            with store.tx() as db:
                db.execute(
                    """INSERT INTO feishu_proxy_items(
                         id, chat_id, chat_name, chat_type, thread_key, item_kind, status,
                         autonomy_level, self_review_json, summary, draft_body, source_excerpt,
                         source_msg_ids_json, target_line_id, linked_task_id, linked_kb_id,
                         is_muted_source, echo_guard_flag, revision, created_at, updated_at
                       ) VALUES('fpi_send_1','oc_1','Alice','p2p','t1','reply_draft','pending','research_draft','{}','问题','好的','你好','["om_1"]','personal','','',0,0,1,?,?)""",
                    (stamp, stamp),
                )
            err_json = {
                "ok": False,
                "identity": "user",
                "error": {
                    "type": "authorization",
                    "subtype": "missing_scope",
                    "message": "missing required scope(s): im:message.send_as_user",
                },
            }
            with mock.patch.object(feishu_proxy, "_run_lark_cli", return_value=(False, err_json, "raw")):
                with self.assertRaises(st.Problem) as ctx:
                    feishu_proxy.send_item_reply(store, "fpi_send_1", reply_text="收到", revision=1)
                self.assertEqual(ctx.exception.status, 403)
                self.assertNotIn("{", str(ctx.exception))
                self.assertEqual((ctx.exception.extra or {}).get("error_code"), "missing_scope")
                self.assertIn("im:message.send_as_user", (ctx.exception.extra or {}).get("missing_scopes") or [])

    def test_lark_xml_otp_file_only_key_points_and_qa_note_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            stamp = st.now()
            with store.tx() as db:
                # Seed a noisy QA acceptance note that MUST NOT pollute Feishu card recall
                db.execute(
                    "INSERT INTO notes(id,line,body,created) VALUES('n_qa','personal',?,?)",
                    ("hello\n### 验收结论\n**通过（pass）**。回答了今天天气咋样，文件 2026 确认接口没问题。", stamp),
                )
                # Seed legacy dirty pending items mirroring real-world Feishu edge cases
                db.execute(
                    """INSERT INTO feishu_proxy_items(
                         id, chat_id, chat_name, chat_type, thread_key, item_kind, status,
                         autonomy_level, self_review_json, summary, draft_body, source_excerpt,
                         source_msg_ids_json, target_line_id, linked_task_id, linked_kb_id,
                         is_muted_source, echo_guard_flag, revision, created_at, updated_at
                       ) VALUES
                       ('fpi_otp_1','oc_u1','ColleagueA','p2p','t1','reply_draft','pending','research_draft','{}','860102','d','860102','["m1"]','personal','','',0,0,1,?,?),
                       ('fpi_sms_1','oc_u2','ColleagueB','p2p','t2','reply_draft','pending','research_draft','{}','有','d','有\n来\n没收到\n应该是有话费\n来了\n274599\n[Image: img_v3_abc]','["m2"]','personal','','',0,0,1,?,?),
                       ('fpi_file_1','oc_u3','ColleagueC','p2p','t3','reply_draft','pending','research_draft',?,'<file key="file_v3_x" name="2026 BR.pdf"/>','收到，刚结合「工作线历史结论」核对了一下：hello','<file key="file_v3_x" name="2026 BR.pdf"/>\n[Image: img_v3_def]','["m3"]','personal','','',0,0,1,?,?),
                       ('fpi_real_q','oc_u4','ColleagueD','p2p','t4','task_proposal','pending','research_draft',?,'old','建议拆解任务：old','关于《学习产品》有 2 个排期卡点麻烦再确认下：\n1. 申请海外公司主体还是国内主体？预计哪天下来？\n2. 实时双语字幕走 WebSocket 还是短切片 REST？','["m4"]','personal','','',0,0,1,?,?),
                       ('fpi_md_1','oc_mail','邮箱助手','p2p','m1','muted_digest','pending','research_draft','{}','【免打扰静默摘要】邮箱助手：邮箱助手: <card title="Verify email">','d','邮箱助手: <card title="Verify email">\nbody1','["m5"]','personal','','',1,0,1,?,?),
                       ('fpi_md_2','oc_mail','邮箱助手','p2p','m2','muted_digest','pending','research_draft','{}','【免打扰静默摘要】邮箱助手：邮箱助手: <card title="接口异常 422">','d','邮箱助手: <card title="接口异常 422">\nbody2','["m6"]','personal','','',1,0,1,?,?)""",
                    (
                        stamp, stamp,
                        stamp, stamp,
                        json.dumps({"evidence_hits": [{"tier": "line_note", "title": "工作线历史结论", "excerpt": "hello\n### 验收结论"}]}),
                        stamp, stamp,
                        json.dumps({"evidence_hits": [{"tier": "line_note", "title": "工作线历史结论", "excerpt": "hello\n### 验收结论"}]}),
                        stamp, stamp,
                        stamp, stamp,
                        stamp, stamp,
                    ),
                )
                res = feishu_proxy.reclean_pending_items(db)
                self.assertEqual(res["filtered_noise"], 2)  # OTP + SMS micro-chatter filtered
                self.assertEqual(res["merged_dups"], 1)  # 2 muted_digest merged into 1
                self.assertEqual(res["kept"], 2)  # 1 real actionable + 1 fyi file share

                ov = feishu_proxy.overview(db, store.root, include_feishu=False)
                self.assertEqual(ov["stats"]["pending_actionable"], 1)
                self.assertEqual(ov["stats"]["pending_fyi"], 1)
                self.assertEqual(ov["stats"]["pending_muted_digest"], 1)

                by_id = {it["id"]: it for it in ov["pending_items"]}
                # Bare file share cleanly decoded, reclassified to fyi, polluted KB hit purged
                f_item = by_id["fpi_file_1"]
                self.assertEqual(f_item["item_kind"], "context_note")
                self.assertEqual(f_item["self_review"]["priority"], "fyi")
                self.assertIn("2026 BR.pdf", f_item["summary"])
                self.assertNotIn("<file", f_item["summary"])
                self.assertEqual(f_item["self_review"]["evidence_hits"], [])

                # Real actionable item extracts structured key_points, drops QA boilerplate hit,
                # and keeps reply_draft strictly separate from the structured task brief
                r_item = by_id["fpi_real_q"]
                self.assertGreaterEqual(len(r_item["self_review"].get("key_points") or []), 2)
                self.assertEqual(r_item["self_review"]["evidence_hits"], [])
                self.assertNotIn("验收结论", r_item["draft_body"])
                self.assertTrue(r_item["self_review"].get("reply_draft"))
                self.assertFalse(str(r_item["self_review"]["reply_draft"]).startswith("目标："))

                # Consolidated muted_digest has clean title with zero raw <card> XML
                m_item = next(it for it in ov["pending_items"] if it["item_kind"] == "muted_digest")
                self.assertNotIn("<card", m_item["summary"])
                self.assertNotIn("邮箱助手：邮箱助手", m_item["summary"])

                # Direct recall skips QA acceptance boilerplate notes
                self.assertEqual(feishu_proxy._recall_relevant_notes(db, "今天 2026 文件 确认 接口", "personal"), [])

            # Verify quick OAuth poll returns pending cleanly without raising on timeout
            with mock.patch.object(ceo_channels, "_find_lark_cli", return_value="/usr/local/bin/lark-cli"), mock.patch.object(
                ceo_channels.subprocess, "run", side_effect=ceo_channels.subprocess.TimeoutExpired(cmd="lark-cli", timeout=6)
            ):
                poll_res = ceo_channels.configure_feishu_auth(
                    store.root,
                    {"mode": "user_oauth_complete", "device_code": "dev_999", "quick": True},
                )
                self.assertFalse(poll_res["ok"])
                self.assertTrue(poll_res["pending"])

    def test_im_chat_messages_and_sent_reply_metadata_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = st.Store(Path(tmp))
            t0 = st.now() - 60

            def fake_cli(args, timeout=25):
                if "+chat-list" in args:
                    return True, {"ok": True, "data": {"chats": [{"chat_id": "oc_im_1", "chat_mode": "p2p", "name": "林周"}]}}, ""
                if "+chat-messages-list" in args:
                    return True, {
                        "ok": True,
                        "data": {
                            "messages": [
                                {"message_id": "om_a", "create_time": str(t0 * 1000), "sender": {"id": "ou_p", "name": "林周"}, "content": '{"text":"海外主体预计哪天下来？"}'},
                                {"message_id": "om_b", "create_time": str((t0 + 25) * 1000), "sender": {"id": "ou_p", "name": "林周"}, "content": '{"text":"实时双语字幕端侧走 WS 还是短切片？"}'},
                            ]
                        },
                    }, ""
                if "+messages-reply" in args:
                    return True, {"ok": True, "data": {"message_id": "om_reply_1"}}, ""
                return True, {"ok": True, "data": {}}, ""

            with mock.patch.object(
                ceo_channels,
                "feishu_auth_status",
                return_value={"ready": True, "user_logged_in": True, "user_label": "DemoUser", "user_open_id": "ou_me"},
            ), mock.patch.object(feishu_proxy, "_run_lark_cli", side_effect=fake_cli):
                feishu_proxy.scan_feishu_once(store, force=True, sync_chats=True)
                with store.read() as db:
                    ov = feishu_proxy.overview(db, store.root, include_feishu=False)
                self.assertEqual(len(ov["pending_items"]), 2)
                item = next(i for i in ov["pending_items"] if "哪天" in i["source_excerpt"])
                cm = item["self_review"].get("chat_messages") or []
                self.assertEqual(len(cm), 1)
                self.assertEqual(cm[0]["sender"], "林周")
                self.assertFalse(cm[0]["is_self"])

                sent = feishu_proxy.send_item_reply(store, item["id"], reply_text="按海外主体 + WS 推进", revision=item["revision"])
                # The outgoing decision is recorded, but gives no date.
                self.assertEqual(sent["status"], "pending")
                self.assertEqual(sent["self_review"]["evidence"][-1]["id"], "om_reply_1")
                self.assertEqual(sent["self_review"].get("sent_reply_text"), "按海外主体 + WS 推进")
                self.assertGreater(int(sent["self_review"].get("sent_at") or 0), 0)


if __name__ == "__main__":
    unittest.main()
