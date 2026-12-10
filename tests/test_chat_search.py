import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from workbench import agent_core, chat_search
from workbench.server import handler
from workbench.store import (
    Store,
    confirm,
    create_candidate,
    digest,
    now,
    pack,
    set_archived,
)


def _create_line(db, line_id: str, name: str) -> None:
    db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES(?,?)", (line_id, name))


class ChatSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "data")

    def test_empty_query_returns_empty_result(self):
        with self.store.tx() as db:
            res = chat_search.search_chats(db, "   ")
            self.assertEqual(res["items"], [])
            self.assertEqual(res["total"], 0)
            self.assertFalse(res["truncated"])
            self.assertEqual(res["terms"], [])

    def test_agent_threads_messages_and_briefing_filter(self):
        with self.store.tx() as db:
            _create_line(db, "personal", "个人线")
            th1 = agent_core.create_thread(db, line="personal", title="发布检查清单讨论", store_root=self.store.root)
            tid1 = th1["id"]
            t0 = now() - 200
            # Simulate initial briefing message (must be excluded)
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_brief", tid1, "assistant", "当前工作范围：个人线。 briefing_only_marker", "briefing", "", "[]", "[]", t0),
            )
            # User + assistant messages
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_u1", tid1, "user", "请排查 Webhook_Signature_Mismatch 回调签名报错", "deepseek", "deepseek-chat", "[]", "[]", t0 + 10),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_a1", tid1, "assistant", "已定位到 HMAC 密钥末尾多了一个换行符，导致 Webhook_Signature_Mismatch 校验失败。", "deepseek", "deepseek-chat", "[]", "[]", t0 + 20),
            )

            # Briefing-only marker must NOT match
            brief_res = chat_search.search_chats(db, "briefing_only_marker")
            self.assertEqual(brief_res["items"], [])

            # Case-insensitive + multi-hit deduplication in thread
            res = chat_search.search_chats(db, "webhook_signature_mismatch")
            self.assertEqual(res["total"], 1)
            item = res["items"][0]
            self.assertEqual(item["kind"], "thread")
            self.assertEqual(item["id"], tid1)
            self.assertEqual(item["match_count"], 2)
            self.assertEqual(item["source"], "agent_message")
            self.assertIn(item["message_id"], ("m_u1", "m_a1"))
            self.assertIn("Webhook_Signature_Mismatch", item["snippet"])

            # Thread title-only search
            title_res = chat_search.search_chats(db, "发布检查清单")
            self.assertEqual(title_res["total"], 1)
            self.assertEqual(title_res["items"][0]["id"], tid1)
            self.assertEqual(title_res["items"][0]["source"], "thread_title")

    def test_task_multiturn_events_supplements_and_fallbacks(self):
        with self.store.tx() as db:
            _create_line(db, "rnd", "研发线")
            # 1. Multi-turn task with JSON events & user supplement
            cid = create_candidate(
                db,
                dict(
                    line="rnd",
                    title="多轮会话排查任务",
                    body="第2轮追问：把 Docker 镜像瘦身到 200MB 以内",
                    flow="quick",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            ts = now() - 500
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts + 120, cid))
            for kind_ev, payload_ev, ts_ev in (
                ("turn_user", pack({"round": 1, "prompt": "第1轮提问：查询 Alpine_Mirror_Key 代理配置", "at": ts}), ts),
                ("turn_assistant", pack({"round": 1, "text": "第1轮答复：Alpine_Mirror_Key 指向内网镜像站。", "at": ts + 10}), ts + 10),
                ("turn_user", pack({"round": 2, "prompt": "第2轮追问：把 Docker 镜像瘦身到 200MB 以内", "at": ts + 60}), ts + 60),
                ("turn_assistant", pack({"round": 2, "text": "第2轮答复：改用多阶段构建后体积降到 148MB。", "at": ts + 90}), ts + 90),
            ):
                db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (cid, kind_ev, payload_ev, ts_ev))
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (cid, "第2轮答复：改用多阶段构建后体积降到 148MB。", "h1", ts + 90))
            # User supplement material event (should match)
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (cid, "material", "补充材料：生产环境节点是 ARM64_Graviton3", ts + 100),
            )
            sup_eid = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            # System internal material event (must be excluded)
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (cid, "material", "验收返工：internal_rework_token_xyz", ts + 105),
            )
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (cid, "material", "【中枢预检已自动拍板】internal_preflight_token_xyz", ts + 106),
            )

            # 2. Legacy / confirm-only task without turn_* events (relies on candidates.body & deliveries.body)
            legacy_id = create_candidate(
                db,
                dict(
                    line="rnd",
                    title="旧任务归档核验",
                    body="请核对 Legacy_Candidate_Payload 字段兼容性",
                    flow="brief",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=legacy_id, version=1)])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts + 200, legacy_id))
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (legacy_id, "已完成 Legacy_Delivery_Report 校验。", "h2", ts + 200))

            # Round 1 buried prompt must still be searchable even though candidates.body was overwritten by Round 2
            r1 = chat_search.search_chats(db, "Alpine_Mirror_Key")
            self.assertEqual(r1["total"], 1)
            self.assertEqual(r1["items"][0]["kind"], "task")
            self.assertEqual(r1["items"][0]["id"], cid)
            self.assertEqual(r1["items"][0]["anchor"], "ses-r-1")
            self.assertEqual(r1["items"][0]["round"], 1)

            # Supplement material matches with ses-sup-<id>
            sup = chat_search.search_chats(db, "ARM64_Graviton3")
            self.assertEqual(sup["total"], 1)
            self.assertEqual(sup["items"][0]["anchor"], f"ses-sup-{sup_eid}")
            self.assertEqual(sup["items"][0]["source"], "supplement")

            # System material must NOT match
            self.assertEqual(chat_search.search_chats(db, "internal_rework_token_xyz")["items"], [])
            self.assertEqual(chat_search.search_chats(db, "internal_preflight_token_xyz")["items"], [])

            # Legacy fallback on candidates.body and deliveries.body
            leg_u = chat_search.search_chats(db, "Legacy_Candidate_Payload")
            self.assertEqual(leg_u["total"], 1)
            self.assertEqual(leg_u["items"][0]["id"], legacy_id)
            self.assertEqual(leg_u["items"][0]["anchor"], "ses-r-1")

            leg_d = chat_search.search_chats(db, "Legacy_Delivery_Report")
            self.assertEqual(leg_d["total"], 1)
            self.assertEqual(leg_d["items"][0]["id"], legacy_id)
            self.assertEqual(leg_d["items"][0]["source"], "delivery")

    def test_strips_system_footers_annotations_and_protocol_blocks(self):
        with self.store.tx() as db:
            _create_line(db, "personal", "个人线")
            th = agent_core.create_thread(db, line="personal", title="协议过滤测试", store_root=self.store.root)
            tid = th["id"]
            user_raw = (
                "请帮我看下顶部按钮间距\n\n"
                "[附带上下文]\n"
                "- 本地目录：/Users/demo/secret_ctx_marker\n\n"
                "---\n"
                "[veeco-ui-annotations]\n"
                '{"items":[{"selector":".secret_ann_selector","text":"太挤"}]}\n'
                "[/veeco-ui-annotations]\n\n"
                "---\n"
                "延续参考任务：secret_footer_ref_task\n前序核心结论：secret_footer_summary"
            )
            asst_raw = (
                "已调整顶部按钮间距。\n\n"
                "[VEECO_SUMMARY]{\"done\":[\"secret_proto_summary\"]}[/VEECO_SUMMARY]\n"
                "[VEECO_QUESTION]{\"question\":\"secret_proto_q\",\"options\":[{\"label\":\"A\"}]}[/VEECO_QUESTION]"
            )
            t0 = now()
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_u_clean", tid, "user", user_raw, "deepseek", "deepseek-chat", "[]", "[]", t0),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_a_clean", tid, "assistant", asst_raw, "deepseek", "deepseek-chat", "[]", "[]", t0 + 5),
            )

            for hidden in (
                "secret_ctx_marker",
                "secret_ann_selector",
                "secret_footer_ref_task",
                "secret_footer_summary",
                "secret_proto_summary",
                "secret_proto_q",
            ):
                self.assertEqual(chat_search.search_chats(db, hidden)["items"], [], msg=f"Should not match stripped token: {hidden}")

            visible = chat_search.search_chats(db, "顶部按钮间距")
            self.assertEqual(visible["total"], 1)
            self.assertEqual(visible["items"][0]["match_count"], 2)
            self.assertNotIn("VEECO_SUMMARY", visible["items"][0]["snippet"])
            self.assertNotIn("延续参考任务", visible["items"][0]["snippet"])

    def test_candidates_ignored_archived_and_line_isolation(self):
        with self.store.tx() as db:
            _create_line(db, "alpha", "Alpha项目")
            _create_line(db, "beta", "Beta项目")

            # Pending candidate in alpha
            p_id = create_candidate(
                db,
                dict(line="alpha", title="待确认Alpha事项", body="包含 Pending_Alpha_Keyword", flow="brief", agent="codex", reviewer="codex"),
            )
            # Ignored candidate in alpha (must never appear)
            ig_id = create_candidate(
                db,
                dict(line="alpha", title="已忽略事项", body="包含 Ignored_Secret_Keyword", flow="brief", agent="codex", reviewer="codex"),
            )
            db.execute("UPDATE candidates SET status='ignored' WHERE id=?", (ig_id,))

            # Archived thread in beta
            b_th = agent_core.create_thread(db, line="beta", title="Beta归档对话", store_root=self.store.root)
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_beta", b_th["id"], "user", "跨线检索测试 Cross_Beta_Token 与多关键词 MultiHit_A MultiHit_B", "deepseek", "deepseek-chat", "[]", "[]", now()),
            )
            set_archived(db, "thread", b_th["id"], True)

            # Pending candidate appears
            p_res = chat_search.search_chats(db, "Pending_Alpha_Keyword", line="alpha")
            self.assertEqual(p_res["total"], 1)
            self.assertEqual(p_res["items"][0]["kind"], "candidate")
            self.assertEqual(p_res["items"][0]["id"], p_id)

            # Ignored candidate excluded
            self.assertEqual(chat_search.search_chats(db, "Ignored_Secret_Keyword")["items"], [])

            # Line isolation: Cross_Beta_Token is NOT in alpha
            self.assertEqual(chat_search.search_chats(db, "Cross_Beta_Token", line="alpha")["items"], [])

            # Cross-line search (line="") finds archived beta thread when include_archived=True
            all_res = chat_search.search_chats(db, "MultiHit_B MultiHit_A", line="", include_archived=True)
            self.assertEqual(all_res["total"], 1)
            self.assertTrue(all_res["items"][0]["archived"])
            self.assertEqual(all_res["items"][0]["line_name"], "Beta项目")

            # include_archived=False excludes archived items
            active_only = chat_search.search_chats(db, "Cross_Beta_Token", line="", include_archived=False)
            self.assertEqual(active_only["items"], [])

    def test_http_endpoint_auth_and_params(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("chat-search-tok"), now() + 3600, "s1", "Test"))
            _create_line(db, "personal", "个人线")
            th = agent_core.create_thread(db, line="personal", title="HTTP搜索测试", store_root=self.store.root)
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_http", th["id"], "assistant", "接口响应 Http_Endpoint_Marker_99 正常", "deepseek", "deepseek-chat", "[]", "[]", now()),
            )

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=False))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        self.addCleanup(httpd.server_close)
        base = f"http://127.0.0.1:{httpd.server_port}"

        # Unauthenticated request must return 401
        with self.assertRaises(HTTPError) as ctx:
            urlopen(Request(base + "/api/search/chats?q=Http_Endpoint_Marker_99"))
        self.assertEqual(ctx.exception.code, 401)

        # Authenticated request returns expected JSON
        req = Request(
            base + "/api/search/chats?q=" + quote("Http_Endpoint_Marker_99") + "&line=personal&limit=5",
            headers={"Cookie": "apliot=chat-search-tok"},
        )
        with urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["id"], th["id"])
        self.assertEqual(payload["items"][0]["message_id"], "m_http")

        # Empty q & clamped limit
        req_empty = Request(
            base + "/api/search/chats?q=&limit=999",
            headers={"Cookie": "apliot=chat-search-tok"},
        )
        with urlopen(req_empty) as resp:
            self.assertEqual(resp.status, 200)
            empty_payload = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(empty_payload["items"], [])


if __name__ == "__main__":
    unittest.main()
