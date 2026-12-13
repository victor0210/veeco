"""Comprehensive unit & HTTP API tests for Veeco Secretary (Veeco Bot v4)."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import cf_tunnel
import remote_access
from workbench import (
    agent_core,
    bot_group,
    bot_hub,
    secretary_autonomy as sa,
    secretary_graph as sg,
    secretary_prep as sp,
    secretary_store as ss,
    work_tracks,
)
from workbench.server import handler
from workbench.store import Problem, Store, confirm, create_candidate, digest, now


def _http_json(url: str, *, method: str = "GET", payload: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urlopen(req, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


def _seed_20_node_dag(db, matter_id: str, line: str = "vmeg") -> dict:
    """Create a realistic 20-node, 4-stage DAG matching the finalized v10 spec."""
    nodes = [
        # Stage 0: 01 调研与契约 (6/6 done)
        {"id": "n01", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "mx-funnel-audit", "status": "done", "runner": "Claude"},
        {"id": "n02", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "legal-copy-check", "status": "done", "runner": "Claude"},
        {"id": "n03", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "schema-v2-spec", "status": "done", "runner": "Claude", "progress_text": "上游契约"},
        {"id": "n04", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "pricing-offer-rules", "status": "done", "runner": "Claude"},
        {"id": "n05", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "i18n-es-mx-keys", "status": "done", "runner": "Codex"},
        {"id": "n06", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "event-taxonomy", "status": "done", "runner": "Claude"},
        # Stage 1: 02 并行开发 (4 done, 2 running, 1 blocked, 1 waiting)
        {"id": "n07", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "checkout-track", "status": "done", "runner": "Claude"},
        {"id": "n08", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "refund-api", "status": "done", "runner": "Claude", "progress_text": "已交付"},
        {"id": "n09", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "offer-engine-rpc", "status": "done", "runner": "Codex"},
        {"id": "n10", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "es-mx-copy-bundle", "status": "done", "runner": "Claude"},
        {"id": "n11", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "cancel-modal-ui", "status": "running", "runner": "Codex", "progress_text": "85%"},
        {"id": "n12", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "retry-queue-worker", "status": "running", "runner": "Claude", "progress_text": "60%"},
        {"id": "n13", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "prod-whitelist", "status": "blocked", "runner": "SRE", "error_summary": "缺线上白名单权限"},
        {"id": "n14", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "billing-webhook-guard", "status": "waiting", "runner": "Codex"},
        # Stage 2: 03 联调与回归 (1 done, 2 running, 1 blocked)
        {"id": "n15", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "api-contract-test", "status": "done", "runner": "Codex"},
        {"id": "n16", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "cancel-modal-e2e", "status": "running", "runner": "Codex", "progress_text": "3/4 用例"},
        {"id": "n17", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "webhook-replay-e2e", "status": "running", "runner": "Claude", "progress_text": "1/3"},
        {"id": "n18", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "mx-sandbox-pay", "status": "blocked", "runner": "Codex", "error_summary": "沙箱商户证书过期"},
        # Stage 3: 04 发布与验收 (0/2 waiting)
        {"id": "n19", "stage_idx": 3, "stage_label": "04 发布与验收", "slug": "canary-rollout-mx", "status": "waiting", "runner": "Release"},
        {"id": "n20", "stage_idx": 3, "stage_label": "04 发布与验收", "slug": "merge-acceptance", "status": "waiting", "runner": "Veeco"},
    ]
    edges = [
        {"src": "n01", "dst": "n07"},
        {"src": "n03", "dst": "n08"},
        {"src": "n03", "dst": "n09"},
        {"src": "n03", "dst": "n11"},
        {"src": "n05", "dst": "n10"},
        {"src": "n06", "dst": "n13"},
        {"src": "n06", "dst": "n14"},
        {"src": "n08", "dst": "n16"},
        {"src": "n11", "dst": "n16"},
        {"src": "n09", "dst": "n15"},
        {"src": "n12", "dst": "n17"},
        {"src": "n13", "dst": "n18"},
        {"src": "n16", "dst": "n19"},
        {"src": "n17", "dst": "n20"},
        {"src": "n18", "dst": "n20"},
        {"src": "n19", "dst": "n20"},
    ]
    return sg.upsert_matter_graph(db, matter_id, line=line, nodes=nodes, edges=edges, replace=True)


class SecretaryV4Tests(unittest.TestCase):
    def test_chat_daily_briefing_uses_bound_line_and_stays_in_conversation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('alpha', 'Alpha'), ('beta', 'Beta')")
                ss.upsert_matter(db, line="alpha", bucket="todo", sub_bucket="urgent", title="Alpha 待处理事项")
                ss.upsert_matter(db, line="beta", bucket="todo", sub_bucket="urgent", title="Beta 待处理事项")
                member = bot_group.create_member(db, {"name": "Alpha Bot", "line": "alpha"}, store_root=store.root)
                thread = bot_group.ensure_member_thread(db, member["id"], store_root=store.root)
                memories = bot_group.list_shared_memories(db)

            runner = Mock(return_value=json.dumps({"intent": "workspace", "slots": ["briefing"]}))
            result = agent_core.chat_turn(
                store, thread["id"], "请给我一份今天的工作简报",
                cli_agent="codex", cli_qa_runner_fn=runner, page_context="bot", line_override="", include_state=False,
            )
            runner.assert_called_once()
            self.assertEqual(json.loads(runner.call_args.kwargs["user_text"])["项目"], "Alpha")
            reply = result["assistant_message"]["content"]
            self.assertIn("急件 1", reply)
            self.assertIn("Alpha 待处理事项", reply)
            self.assertNotIn("Beta 待处理事项", reply)
            with store.read() as db:
                self.assertEqual(agent_core.get_thread(db, thread["id"])["messages"][-1]["content"], reply)
                self.assertEqual(bot_group.list_shared_memories(db), memories)

    def test_alert_flood_52_dedupe_no_split_and_verify_isolation(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
            stamp = now()

            # 1. Insert 52 identical 500 alert items from Feishu -> MUST collapse into 1 matter with source_count=52
            batch = [
                (
                    f"fp_500_{i}", "chat_alerts", "邮箱助手", "vmeg", "muted_digest", "pending",
                    "邮箱助手：错误码 500 /v2/pay/callback 接口异常", "", "HTTP 500 timeout", "{}", "[]",
                    stamp - i, stamp - i,
                )
                for i in range(52)
            ]
            db.executemany(
                """INSERT INTO feishu_proxy_items
                   (id, chat_id, chat_name, target_line_id, item_kind, status,
                    summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                batch,
            )

            # 2. Local task + attached work_track -> MUST NOT split into 2 matters
            tid_run = create_candidate(db, {"line": "vmeg", "title": "寄样升级同步", "body": "并行联调"})
            confirm(db, [{"id": tid_run, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (stamp, tid_run))
            work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": tid_run, "track_state": "active", "auto_prefill": False})

            # 3. Completed task -> MUST appear in todo/verify («待验收»), NOT archived until accepted
            tid_done = create_candidate(db, {"line": "vmeg", "title": "支付接口单测补齐", "body": "补齐单测"})
            confirm(db, [{"id": tid_done, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 5, tid_done))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?, ?, '', ?)", (tid_done, "24/24 测试通过", stamp - 5))

            # Historical (>72h old) done task must NOT flood todo/verify
            tid_ancient = create_candidate(db, {"line": "vmeg", "title": "一周前的历史任务", "body": "旧归档"})
            confirm(db, [{"id": tid_ancient, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 96 * 3600, tid_ancient))

            ws = sp.build_workspace(db, line="vmeg", tab="todo")
            all_matters = ss.list_matters(db, line="vmeg", include_archived=False)

            alert_matters = [m for m in all_matters if m["source_count"] == 52]
            self.assertEqual(len(alert_matters), 1)
            self.assertEqual(alert_matters[0]["bucket"], "todo")
            self.assertEqual(alert_matters[0]["sub_bucket"], "urgent")
            self.assertEqual(alert_matters[0]["one_line_meta"], "52条")

            # Linked task + work_track must only produce ONE matter
            run_matters = [m for m in all_matters if "寄样升级同步" in m["title"]]
            self.assertEqual(len(run_matters), 1)
            self.assertEqual(run_matters[0]["bucket"], "tracking")

            # Done unverified task must sit in todo/verify
            verify_matters = [m for m in all_matters if m["bucket"] == "todo" and m["sub_bucket"] == "verify"]
            self.assertEqual(len(verify_matters), 1)
            vmat = verify_matters[0]

            # Accept moves it to archived and sets ack:done
            res = sp.execute_matter_action(db, vmat["id"], {"action": "accept", "revision": vmat["revision"]})
            self.assertEqual(res["matter"]["bucket"], "archived")
            self.assertEqual(ws["counts"]["todo_verify"], 1)
            ws2 = sp.build_workspace(db, line="vmeg", tab="todo")
            self.assertEqual(ws2["counts"]["todo_verify"], 0)

    def test_mail_alert_research_keeps_origin_and_uses_confirmed_project(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('video','Video')")
            db.execute("INSERT INTO line_contexts(line,root_path) VALUES('video',?)", (tmp,))
            for n in range(3):
                db.execute("""INSERT INTO feishu_proxy_items
                    (id,chat_id,chat_name,target_line_id,item_kind,status,summary,source_excerpt,created_at,updated_at)
                    VALUES(?, 'mail', '邮箱助手','personal','muted_digest','pending',
                           '接口异常，状态码500','POST /api/ppt-to-video/?token=sample', ?, ?)""", (str(n), now(), now()))
            sp.sync_matters_from_sources(db)
            matter = ss.find_matter_by_link(db, "feishu_item", "1")
            request = {"action": "assign_research", "revision": matter["revision"]}
            with self.assertRaisesRegex(Problem, "请选择"):
                sp.execute_matter_action(db, matter["id"], {**request, "research_line": "absent"})
            res = sp.execute_matter_action(db, matter["id"], {**request, "research_line": "video"})
            cid = res["candidate_id"]
            retry = sp.execute_matter_action(db, matter["id"], {**request, "research_line": "video"})
            self.assertEqual(retry["candidate_id"], cid)
            cand = db.execute("SELECT * FROM candidates WHERE id=?", (cid,)).fetchone()
            self.assertEqual((cand["line"], cand["flow"], cand["status"]), ("video", "quick", "pending"))
            self.assertIn("POST /api/ppt-to-video/", cand["body"])
            self.assertNotIn("token=sample", cand["body"])
            sp.sync_matters_from_sources(db)
            refreshed = ss.get_matter(db, matter["id"])
            self.assertEqual(refreshed["line"], "personal")
            self.assertIn("Video", refreshed["actions"][0]["label"])
            confirm_action = {"action": "confirm_task", "candidate_id": cid}
            sp.execute_matter_action(db, matter["id"], confirm_action)
            self.assertEqual(sp.execute_matter_action(db, matter["id"], confirm_action)["task_id"], cid)
            sp.sync_matters_from_sources(db)
            self.assertEqual(ss.get_matter(db, matter["id"])["line"], "personal")
            self.assertEqual(ss.find_matter_by_link(db, "task", cid)["line"], "video")
            from workbench.store import claim
            job = claim(db, {"codex"})
            self.assertEqual(job["project_context"]["root_path"], tmp)
            self.assertEqual(job["id"], cid)
            # An unbound account can still investigate the message itself.
            db.execute("UPDATE feishu_proxy_items SET chat_id='second' WHERE id='1'")
            sp.sync_matters_from_sources(db)
            second = ss.find_matter_by_link(db, "feishu_item", "1")
            result = sp.execute_matter_action(db, second["id"], {"action": "assign_research"})
            evidence_id = result["candidate_id"]
            mode = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:" + evidence_id,)).fetchone()
            self.assertEqual(mode["value"], "sandbox")
            self.assertIn("仅根据本事项", db.execute("SELECT body FROM candidates WHERE id=?", (evidence_id,)).fetchone()["body"])

    def test_alert_research_dedup_single_row_and_only_new_alerts_reopen(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('video','Video')")
            db.execute("INSERT INTO line_contexts(line,root_path) VALUES('video',?)", (tmp,))
            base = now() - 600
            t0 = base
            for n in range(3):
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id,chat_id,chat_name,target_line_id,item_kind,status,summary,source_excerpt,created_at,updated_at)
                       VALUES(?, 'mail', '邮箱助手','personal','muted_digest','pending',
                              '接口异常，状态码500','POST /api/ppt-to-video/?token=sample', ?, ?)""",
                    (f"a0_{n}", t0, t0),
                )
            sp.sync_matters_from_sources(db)
            ws0 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws0["counts"]["todo_urgent"], 1)
            matter = ss.find_matter_by_link(db, "feishu_item", "a0_0")

            res = sp.execute_matter_action(
                db,
                matter["id"],
                {"action": "assign_research", "revision": matter["revision"], "research_line": "video"},
            )
            cid = res["candidate_id"]
            sp.sync_matters_from_sources(db)
            ws1 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws1["counts"]["todo_urgent"], 0)
            self.assertEqual(ws1["counts"]["todo_decision"], 1)
            self.assertEqual(ws1["counts"]["tracking_running"], 0)

            sp.execute_matter_action(db, matter["id"], {"action": "confirm_task", "candidate_id": cid})
            sp.sync_matters_from_sources(db)
            ws2 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws2["counts"]["todo_urgent"], 0)
            self.assertEqual(ws2["counts"]["todo_decision"], 0)
            self.assertEqual(ws2["counts"]["tracking_running"], 1)
            self.assertEqual(ws2["counts"]["archived"], 0)
            running_items = [m for m in ws2["matters"] if m["sub_bucket"] == "running"]
            self.assertEqual(len(running_items), 1)
            self.assertEqual(running_items[0]["line"], "video")

            # Incoming duplicate 500 alerts while research is running are absorbed without recreating urgent
            for n in range(3):
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id,chat_id,chat_name,target_line_id,item_kind,status,summary,source_excerpt,created_at,updated_at)
                       VALUES(?, 'mail', '邮箱助手','personal','muted_digest','pending',
                              '接口异常，状态码500','POST /api/ppt-to-video/', ?, ?)""",
                    (f"a1_{n}", t0 + 30, t0 + 30),
                )
            sp.sync_matters_from_sources(db)
            ws3 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws3["counts"]["todo_urgent"], 0)
            self.assertEqual(ws3["counts"]["tracking_running"], 1)

            # Stopping the task retires it from 执行中 and covered old alerts do not bounce back
            t_stop = t0 + 60
            db.execute(
                "UPDATE tasks SET status='paused', reason='已手动停止', lease='', expires=0, tries=0, updated=? WHERE id=?",
                (t_stop, cid),
            )
            sp.sync_matters_from_sources(db)
            ws4 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws4["counts"]["tracking_running"], 0)
            self.assertEqual(ws4["counts"]["todo_urgent"], 0)

            # Resuming returns the investigation task to 执行中 cleanly without reviving old alerts
            db.execute("UPDATE tasks SET status='running', reason='', updated=? WHERE id=?", (t0 + 70, cid))
            sp.sync_matters_from_sources(db)
            ws5 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws5["counts"]["tracking_running"], 1)
            self.assertEqual(ws5["counts"]["todo_urgent"], 0)

            # Completing the task keeps old covered alerts quiet
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (t0 + 90, cid))
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (cid, "只读排查完成。", "h_done", t0 + 90))
            sp.sync_matters_from_sources(db)
            ws6 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws6["counts"]["tracking_running"], 0)
            self.assertEqual(ws6["counts"]["todo_urgent"], 0)

            # Brand-new alerts arriving after completion (and after confirm watermark) reopen 急件 with ONLY the new wave count
            t_new_wave = now() + 5
            for n in range(3):
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id,chat_id,chat_name,target_line_id,item_kind,status,summary,source_excerpt,created_at,updated_at)
                       VALUES(?, 'mail', '邮箱助手','personal','muted_digest','pending',
                              '接口异常，状态码500','POST /api/ppt-to-video/', ?, ?)""",
                    (f"a2_{n}", t_new_wave, t_new_wave),
                )
            sp.sync_matters_from_sources(db)
            ws7 = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws7["counts"]["todo_urgent"], 1)
            urgent_items = [m for m in ws7["matters"] if m["sub_bucket"] == "urgent"]
            self.assertEqual(len(urgent_items), 1)
            self.assertEqual(urgent_items[0]["source_count"], 3)
            self.assertEqual(urgent_items[0]["one_line_meta"], "3条")

    def test_legacy_alert_task_split_self_heals_on_sync(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            t_base = now() - 600
            t_stop = now() - 200
            t_new = now() - 30
            # Seed pre-fbc6d4e split: paused task matter whose source_fingerprint was overwritten to task:<cid>
            for n in range(4):
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id,chat_id,chat_name,target_line_id,item_kind,status,summary,source_excerpt,created_at,updated_at)
                       VALUES(?, 'mail', '邮箱助手','personal','muted_digest','pending',
                              '接口异常，状态码500','POST /api/v1/test', ?, ?)""",
                    (f"leg_old_{n}", t_base, t_base + n),
                )
            sample_item = dict(db.execute("SELECT * FROM feishu_proxy_items WHERE id='leg_old_0'").fetchone())
            fp, is_alert = sp._compute_feishu_fingerprint(sample_item)
            self.assertTrue(is_alert)

            legacy_mat = ss.upsert_matter(
                db,
                line="personal",
                bucket="tracking",
                sub_bucket="running",
                title="排查：邮箱助手 500 报错告警",
                one_line_meta="2/3",
                source_fingerprint="task:temp",
                updated_at=t_stop - 10,
            )
            cid = create_candidate(
                db,
                {"line": "personal", "title": "排查：邮箱助手 500 报错告警", "body": "排查500", "flow": "build"},
                "veeco-secretary",
                f"sec:{legacy_mat['id']}:{t_stop - 15}",
            )
            confirm(db, [{"id": cid, "version": 1}])
            db.execute(
                "UPDATE tasks SET status='paused', reason='已手动停止', lease='', expires=0, tries=0, created=?, updated=? WHERE id=?",
                (t_stop - 10, t_stop, cid),
            )
            db.execute("UPDATE bot_matters SET source_fingerprint=? WHERE id=?", (f"task:{cid}", legacy_mat["id"]))
            ss.link_source_to_matter(db, legacy_mat["id"], "task", cid, role="primary")
            ss.link_source_to_matter(db, legacy_mat["id"], "feishu_item", "leg_old_0", role="primary")

            dup_mat = ss.upsert_matter(
                db,
                line="personal",
                bucket="todo",
                sub_bucket="urgent",
                title="邮箱助手 500 报错告警",
                one_line_meta="7条",
                source_count=7,
                source_fingerprint=fp,
                updated_at=t_new,
            )
            for n in range(4):
                ss.link_source_to_matter(db, dup_mat["id"], "feishu_item", f"leg_old_{n}", role="evidence")
            for n in range(3):
                iid = f"leg_new_{n}"
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id,chat_id,chat_name,target_line_id,item_kind,status,summary,source_excerpt,created_at,updated_at)
                       VALUES(?, 'mail', '邮箱助手','personal','muted_digest','pending',
                              '接口异常，状态码500','POST /api/v1/test', ?, ?)""",
                    (iid, t_new, t_new),
                )
                ss.link_source_to_matter(db, dup_mat["id"], "feishu_item", iid, role="evidence")

            sp.sync_matters_from_sources(db)
            ws = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws["counts"]["tracking_running"], 0)
            self.assertEqual(ss.get_matter(db, legacy_mat["id"])["bucket"], "archived")
            self.assertEqual(ws["counts"]["todo_urgent"], 1)
            urgent_items = [m for m in ws["matters"] if m["sub_bucket"] == "urgent"]
            self.assertEqual(urgent_items[0]["source_count"], 3)
            self.assertEqual(urgent_items[0]["one_line_meta"], "3条")

            # Removing the 3 post-stop alerts leaves only <= t_stop alerts -> urgent disappears cleanly
            db.execute("DELETE FROM feishu_proxy_items WHERE id LIKE 'leg_new_%'")
            sp.sync_matters_from_sources(db)
            ws_after = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws_after["counts"]["todo_urgent"], 0)

    def test_ignore_alert_closes_pending_research_candidate(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('video','Video')")
            db.execute("INSERT INTO line_contexts(line,root_path) VALUES('video',?)", (tmp,))
            for n in range(3):
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id,chat_id,chat_name,target_line_id,item_kind,status,summary,source_excerpt,created_at,updated_at)
                       VALUES(?, 'mail', '邮箱助手','personal','muted_digest','pending',
                              '接口异常，状态码500','POST /api/ppt-to-video/', ?, ?)""",
                    (f"ign_{n}", now(), now()),
                )
            sp.sync_matters_from_sources(db)
            matter = ss.find_matter_by_link(db, "feishu_item", "ign_0")
            res = sp.execute_matter_action(
                db,
                matter["id"],
                {"action": "assign_research", "revision": matter["revision"], "research_line": "video"},
            )
            cid = res["candidate_id"]
            refreshed = ss.get_matter(db, matter["id"])
            sp.execute_matter_action(db, refreshed["id"], {"action": "ignore", "revision": refreshed["revision"]})
            sp.sync_matters_from_sources(db)
            self.assertEqual(db.execute("SELECT status FROM candidates WHERE id=?", (cid,)).fetchone()["status"], "ignored")
            ws = sp.build_workspace(db, line="", tab="all")
            self.assertEqual(ws["counts"]["todo_decision"], 0)

    def test_20_node_dag_lineage_and_unblock_downstream_wakeup(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
            mat = ss.upsert_matter(db, line="vmeg", bucket="tracking", sub_bucket="blocked", title="墨西哥站退款挽留全链路重构")
            graph = _seed_20_node_dag(db, mat["id"], line="vmeg")

            self.assertTrue(graph["is_multi_task"])
            self.assertEqual(graph["stats"]["total"], 20)
            self.assertEqual(graph["stats"]["done"], 11)
            self.assertEqual(graph["stats"]["running"], 4)
            self.assertEqual(graph["stats"]["blocked"], 2)
            self.assertEqual(graph["stats"]["waiting"], 3)
            self.assertEqual(len(graph["stages"]), 4)

            # Causal lineage of n16 (cancel-modal-e2e)
            lin = sg.compute_lineage(graph["nodes"], graph["edges"], "n16")
            self.assertIn("n03", lin["ancestors"])
            self.assertIn("n08", lin["ancestors"])
            self.assertIn("n11", lin["ancestors"])
            self.assertIn("n19", lin["descendants"])
            self.assertIn("n20", lin["descendants"])
            self.assertNotIn("n01", lin["lineage_ids"])

            # Pause n16 -> status becomes paused
            p_res = sg.control_node(db, mat["id"], "n16", "pause")
            self.assertEqual(p_res["node"]["status"], "paused")

            # Subscribe to graph-stream and verify unblock publishes event & wakes downstream
            with sg.subscribe_graph(mat["id"]) as sub_q:
                # Unblock n13 first (n18 is still blocked) -> n18 is blocked not waiting
                sg.control_node(db, mat["id"], "n13", "unblock")
                # Unblock n18 -> downstream n20 is waiting and n13 is no longer blocked -> n20 wakes!
                u_res = sg.control_node(db, mat["id"], "n18", "unblock")
                self.assertEqual(u_res["node"]["status"], "running")
                self.assertIn("n20", u_res["woken_downstream"])
                ev = sub_q.get(timeout=1.0)
                self.assertEqual(ev["type"], "node_update")

    def test_l2_cooldown_5_gates_restart_grace_and_echo_breaker(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('other', 'Other')")
                # Track B starts empty (0 approved proposals)
                self.assertEqual(ss.list_proposals(db, status="approved"), [])

                # Creating a pending proposal MUST NOT allow cooldown enqueue
                prop = ss.create_proposal(
                    db,
                    {"line": "vmeg", "action_kind": "feishu_reply", "title": "常规排期自动回复", "status": "pending"},
                )
                with self.assertRaises(Problem) as ctx:
                    sa.enqueue_cooldown(
                        db, matter_id="m1", line="vmeg", proposal_id=prop["id"],
                        action_kind="feishu_reply", target_ref="chat_1", title="回复排期",
                    )
                self.assertEqual(ctx.exception.status, 403)

                # Approve proposal explicitly (VEECO-PROD-001)
                approved = sa.mutate_proposal(db, prop["id"], "approve", expected_revision=1)
                self.assertEqual(approved["status"], "approved")

                # Cross-line isolation guard (VEECO-PROD-002)
                with self.assertRaises(Problem) as ctx2:
                    sa.enqueue_cooldown(
                        db, matter_id="m2", line="other", proposal_id=prop["id"],
                        action_kind="feishu_reply", target_ref="chat_2", title="越线回复",
                    )
                self.assertEqual(ctx2.exception.status, 403)

                # 1. Normal due item -> executes cleanly
                cd_ok = sa.enqueue_cooldown(
                    db, matter_id="m1", line="vmeg", proposal_id=prop["id"],
                    action_kind="feishu_reply", target_ref="chat_ok", title="正常到期回复",
                    payload={"chat_id": "chat_ok", "reply_text": "周四下午 3 点可以"},
                    cooldown_seconds=10,
                )
                # 2. Stale item (>600s overdue after restart/sleep) -> paused, never fired
                cd_stale = sa.enqueue_cooldown(
                    db, matter_id="m1", line="vmeg", proposal_id=prop["id"],
                    action_kind="feishu_reply", target_ref="chat_stale", title="休眠过期回复",
                    payload={"chat_id": "chat_stale", "reply_text": "过期消息"},
                    cooldown_seconds=10,
                )
                db.execute("UPDATE bot_cooldown_queue SET execute_at=? WHERE id=?", (now() - 1200, cd_stale["id"]))

                # 3. Echo-loop duplicate -> cancelled
                cd_echo = sa.enqueue_cooldown(
                    db, matter_id="m1", line="vmeg", proposal_id=prop["id"],
                    action_kind="feishu_reply", target_ref="chat_echo", title="重复回声回复",
                    payload={"chat_id": "chat_echo", "reply_text": "已经发过的内容"},
                    cooldown_seconds=10,
                )
                import hashlib as _hl
                echo_hash = _hl.sha256("已经发过的内容".encode("utf-8")).hexdigest()[:24]
                db.execute(
                    "INSERT INTO feishu_proxy_echo_log(chat_id, msg_hash, auto_sent, created_at) VALUES(?,?,1,?)",
                    ("chat_echo", echo_hash, now() - 20),
                )

                # Optimistic revision lock on cancel
                cd_cancel = sa.enqueue_cooldown(
                    db, matter_id="m1", line="vmeg", proposal_id=prop["id"],
                    action_kind="feishu_reply", target_ref="chat_c", title="撤回测试",
                    cooldown_seconds=60,
                )
                with self.assertRaises(Problem) as ctx_rev:
                    sa.mutate_cooldown(db, cd_cancel["id"], "cancel", expected_revision=99)
                self.assertEqual(ctx_rev.exception.status, 409)
                sa.mutate_cooldown(db, cd_cancel["id"], "cancel", expected_revision=1)

            fired: list[str] = []
            res = sa.process_due_cooldowns(
                store,
                current_ts=now() + 20,
                executor=lambda _st, item: fired.append(item["id"]) or {"ok": True},
            )
            self.assertEqual(res["executed"], [cd_ok["id"]])
            self.assertEqual(res["paused_stale"], [cd_stale["id"]])
            self.assertEqual(res["cancelled"], [cd_echo["id"]])
            self.assertEqual(fired, [cd_ok["id"]])

    def test_self_iteration_track_a_and_track_b(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
            # Track A: rescue learns filter habit
            mat = ss.upsert_matter(db, line="vmeg", bucket="info", sub_bucket="muted", title="Staging 压测告警")
            r_res = sp.execute_matter_action(db, mat["id"], {"action": "rescue", "revision": mat["revision"]})
            self.assertEqual(r_res["matter"]["bucket"], "todo")
            self.assertIsNotNone(r_res["learned_habit"])
            self.assertEqual(r_res["learned_habit"]["origin"], "rescue_feedback")

            # Track A: tone learning from draft edit + bounded <= 5 prompt injection
            learned = sa.learn_tone_from_edit(
                db,
                line="vmeg",
                draft_body="你好！非常感谢你的反馈！我已经帮你仔细看过了所有相关文档，我们建议明天下午安排一次详细讨论会议来同步结论！",
                sent_body="结论：按方案 A 执行，明早发版。",
            )
            self.assertGreaterEqual(len(learned), 2)
            tone_list = sa.get_active_tone_instructions(db, line="vmeg", limit=5)
            self.assertLessEqual(len(tone_list), 5)
            self.assertGreaterEqual(len(tone_list), 2)

            # Track A: NL instruction
            nl = bot_hub.try_apply_nl_policy_command(db, "以后把周报通知静默")
            self.assertIsNotNone(nl)
            self.assertIn("周报", nl["reply"])

            # Track B: 5 consecutive zero-edit approvals -> creates pending proposal (never auto-approved)
            for idx in range(5):
                tr = sa.record_zero_edit_approval(
                    db, line="vmeg", action_kind="feishu_reply",
                    scope_fingerprint="colleague_schedule",
                    title="常规排期询问 → 自动回复",
                    scope_desc="飞书私聊 · 仅内部同事",
                    was_zero_edit=True,
                )
                if idx < 4:
                    self.assertIsNone(tr["proposal"])
                else:
                    self.assertIsNotNone(tr["proposal"])
                    self.assertEqual(tr["proposal"]["status"], "pending")

    def test_http_v4_routes_and_static_whitelist_parity(self):
        from pathlib import Path
        from workbench.store import digest
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("sec-v4-test"), now() + 900))
                mat = ss.upsert_matter(db, line="vmeg", bucket="tracking", sub_bucket="blocked", title="墨西哥站退款挽留全链路重构")
                _seed_20_node_dag(db, mat["id"], line="vmeg")
                prop = ss.create_proposal(db, {"line": "vmeg", "action_kind": "feishu_reply", "title": "测试提案", "status": "pending"})

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                req_pair = Request(
                    f"{base}/api/pair",
                    data=json.dumps({"code": "sec-v4-test", "device": "sec-v4"}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_pair, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    raw_cookie = resp.headers.get("Set-Cookie") or ""
                    auth_headers = {"Cookie": raw_cookie.split(";", 1)[0]}

                # Static /bot_graph.js served & whitelisted across all 3 gateways
                req = Request(f"{base}/bot_graph.js")
                with urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn("renderBotGraphHtml", resp.read().decode("utf-8"))
                self.assertIn("/bot_graph.js", cf_tunnel.ALLOWED_STATIC)
                self.assertIn("/bot_graph.js", Path(remote_access.__file__).read_text(encoding="utf-8"))

                # Workspace GET
                st, ws = _http_json(f"{base}/api/bot/v4/workspace?tab=tracking", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(ws["counts"]["tracking_blocked"], 1)

                # Matter detail + 20-node graph
                st, det = _http_json(f"{base}/api/bot/matters/{mat['id']}", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(det["graph"]["stats"]["total"], 20)

                # Node control POST
                st, ctrl = _http_json(f"{base}/api/bot/matters/{mat['id']}/nodes/n18/control", method="POST", payload={"op": "unblock"}, headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(ctrl["node"]["status"], "running")

                # Habits POST / PATCH / DELETE
                st, h_new = _http_json(f"{base}/api/bot/habits", method="POST", payload={"kind": "tone", "title": "直接给结论"}, headers=auth_headers)
                self.assertEqual(st, 200)
                hid = h_new["habit"]["id"]
                st, h_upd = _http_json(f"{base}/api/bot/habits/{hid}", method="PATCH", payload={"title": "结论先行、去客套"}, headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(h_upd["habit"]["title"], "结论先行、去客套")
                st, h_del = _http_json(f"{base}/api/bot/habits/{hid}", method="DELETE", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertTrue(h_del["ok"])

                # Proposal approve POST
                st, p_app = _http_json(f"{base}/api/bot/proposals/{prop['id']}/approve", method="POST", payload={"revision": 1}, headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(p_app["proposal"]["status"], "approved")

                # Config update (default_model + cooldown_seconds + auto_paused)
                st, cfg_res = _http_json(f"{base}/api/bot/config", method="POST", payload={"default_model": "gemini-2.5-pro", "cooldown_seconds": 300, "auto_paused": True}, headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(cfg_res["config"]["default_model"], "gemini-2.5-pro")
                self.assertEqual(cfg_res["config"]["cooldown_seconds"], 300)
                self.assertTrue(cfg_res["config"]["auto_paused"])

                # On-demand briefing GET + Legacy /api/bot/overview compat
                st, br = _http_json(f"{base}/api/bot/briefing", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertIn("summary_md", br)
                st, leg = _http_json(f"{base}/api/bot/overview", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertIn("buckets", leg)
                # Batch verify ack-all POST
                st, ack = _http_json(f"{base}/api/bot/v4/verify/ack-all", method="POST", payload={"line": "vmeg"}, headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertTrue(ack["ok"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_p2p_feishu_clustering_snapshot_parity_and_ack_all_verify(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
            stamp = now()
            # Insert 4 consecutive P2P messages from the same colleague (no sender_name column in real schema)
            msgs = [
                ("fpi_q1", "后续六个页面需要统一产品口径，避免出现互相矛盾的描述", "已按 live-translation 核对完毕"),
                ("fpi_q2", "主要是这样好对齐", ""),
                ("fpi_q3", "[https://example.feishu.cn/wiki/truncated", ""),
                ("fpi_q4", "那就等他先再跑跑", ""),
            ]
            for idx, (fid, sm, dr) in enumerate(msgs):
                sr = json.dumps({"participants": ["漆鑫"], "key_points": ["统一产品事实"] if idx == 0 else [], "is_bot_source": False}, ensure_ascii=False)
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id, chat_id, chat_name, chat_type, target_line_id, item_kind, status,
                        summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (fid, "oc_p2p_qixin", "漆鑫", "p2p", "personal", "reply_draft", "pending", sm, dr, sm, sr, "[]", stamp - 300 + idx * 10, stamp - 300 + idx * 10),
                )
            # Also seed 2 strict-verify completed tasks within 24h (explicit verify + high-risk) -> todo/verify
            strict_specs = [
                ("已完成交付 1", "做完等我验收"),
                ("正式上线发布核对", "生产环境发布变更"),
            ]
            for s_title, s_body in strict_specs:
                tid = create_candidate(db, {"line": "personal", "title": s_title, "body": s_body})
                confirm(db, [{"id": tid, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 60, tid))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid, "交付完成", "", stamp - 60))

            ws = sp.build_workspace(db, tab="todo", sync=True)
            dec_grp = next((g for g in ws["groups"] if g["id"] == "decision"), None)
            self.assertIsNotNone(dec_grp)
            self.assertEqual(dec_grp["tone"], "warn")
            dec_items = [m for m in ws["matters"] if m["sub_bucket"] == "decision"]
            self.assertEqual(len(dec_items), 1)
            self.assertTrue(dec_items[0]["title"].startswith("漆鑫 · "))
            self.assertEqual(dec_items[0]["source_count"], 4)
            self.assertEqual(dec_items[0]["one_line_meta"], "4条")
            self.assertNotIn("[链接", dec_items[0]["title"])

            # Snapshot summary matches v4 counts and never leaks raw message text
            snap = bot_hub.snapshot_summary(db)
            self.assertEqual(snap["counts"]["action_required"], ws["counts"]["todo"])
            self.assertEqual(snap["counts"]["todo_decision"], 1)
            self.assertEqual(snap["counts"]["todo_verify"], 2)
            self.assertIn("待拍板 1", snap["top_preview"])
            self.assertNotIn("后续六个页面", snap["top_preview"])

            # Batch ack all verify matters -> moves to archived_matters with verify_source='manual'
            ack_res = sp.ack_all_verify_matters(db, line="personal")
            self.assertEqual(ack_res["acked"], 2)
            self.assertEqual(ack_res["verify_source"], "manual")
            ws2 = sp.build_workspace(db, tab="todo", sync=True)
            self.assertEqual(ws2["counts"]["todo_verify"], 0)
            self.assertEqual(ws2["counts"]["todo"], 1)
            self.assertEqual(ws2["counts"]["archived"], 2)
            self.assertEqual(len(ws2["archived_matters"]), 2)
            self.assertEqual(ws2["archived_matters"][0]["verify_source"], "manual")
            self.assertEqual(ws2["archived_matters"][0]["verify_label"], "手动验收")
            self.assertNotEqual(ws2["archived_matters"][0]["one_line_meta"], "待验收")

            # Passive read (`ack:task:` via main workbench / notch) must NOT auto-archive strict-verify tasks out of «待验收»
            from workbench.store import ack_tasks
            tid_viewed = create_candidate(db, {"line": "personal", "title": "普通会话已查看交付", "body": "做完等我验收"})
            confirm(db, [{"id": tid_viewed, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 30, tid_viewed))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_viewed, "已看", "", stamp - 30))
            ack_tasks(db, [tid_viewed], True)
            ws3 = sp.build_workspace(db, tab="todo", sync=True)
            self.assertEqual(ws3["counts"]["todo_verify"], 1)
            viewed_mat = [m for m in ws3["matters"] if m["sub_bucket"] == "verify"][0]

            # Secretary smart-verify tags archived matter as 'secretary_auto' («智能验收»)
            auto_res = sp.auto_verify_matter(db, viewed_mat["id"], expected_revision=viewed_mat["revision"])
            self.assertEqual(auto_res["matter"]["bucket"], "archived")
            self.assertEqual(auto_res["matter"]["verify_source"], "secretary_auto")
            self.assertEqual(auto_res["matter"]["verify_label"], "智能验收")
            ws4 = sp.build_workspace(db, tab="todo", sync=True)
            self.assertEqual(ws4["counts"]["todo_verify"], 0)
            auto_item = next(m for m in ws4["archived_matters"] if m["id"] == viewed_mat["id"])
            self.assertEqual(auto_item["verify_source"], "secretary_auto")
            self.assertEqual(auto_item["verify_label"], "智能验收")

            # Reopen returns archived item back to todo/verify and clears verify_source
            reopen_res = sp.execute_matter_action(db, viewed_mat["id"], {"action": "reopen_verify", "revision": auto_res["matter"]["revision"]})
            self.assertEqual(reopen_res["matter"]["bucket"], "todo")
            self.assertEqual(reopen_res["matter"]["sub_bucket"], "verify")
            ws5 = sp.build_workspace(db, tab="todo", sync=True)
            self.assertEqual(ws5["counts"]["todo_verify"], 1)

            # Human cluster bullets must not contain empty fallback '飞书发来新消息'
            self.assertNotIn("飞书发来新消息", dec_items[0]["digest_md"])

    def test_clean_human_title_and_zero_error_bot_filtering(self):
        # 1. Strip bare URL query params & card action links
        self.assertEqual(
            sp.clean_human_title("邮箱助手：account_id=7404699897330515972&thread_id=hfu%2BXd883Bw…", chat_name="邮箱助手"),
            "邮箱助手通知汇总",
        )
        # 2. Collapse duplicated Feishu card title+body and strip '--- 用户上下文 ---'
        self.assertEqual(
            sp.clean_human_title("邮箱助手：告警：最近5个小时内 failed 的任务 [图片] 告警：最近5个小时内 failed 的任务 --- 用户上下文 --- projectId: (无)"),
            "告警：最近5个小时内 failed 的任务",
        )
        # 3. Zero-error counter ('异常 0 句') must not falsely match as an error alert
        self.assertIsNone(sp._extract_real_err_code("，Judge 异常 0 句｜[执行记录](https://example.com/run/1)"))
        self.assertIsNotNone(sp._extract_real_err_code("接口异常，状态码500"))
        # 4. Real cluster with query-param noise rows prefers substantive row as lead
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
            stamp = now()
            for idx, sm in enumerate([
                "邮箱助手：account_id=123456&thread_id=abc%3D&message_id=xyz",
                "邮箱助手：[分享至会话](https://applink.feishu.cn/client/mail/card/share",
                "邮箱助手：状态码405 [图片] 接口异常，状态码405 --- 用户上下文 --- projectId: (无)",
            ]):
                db.execute(
                    """INSERT INTO feishu_proxy_items
                       (id, chat_id, chat_name, chat_type, target_line_id, item_kind, status,
                        summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (f"fpi_mail_{idx}", "oc_mail_bot", "邮箱助手", "p2p", "vmeg", "muted_digest", "pending",
                     sm, "", sm, json.dumps({"is_bot_source": True}), "[]", stamp - 30 + idx, stamp - 30 + idx),
                )
            ws = sp.build_workspace(db, tab="info", sync=True)
            titles = [m["title"] for m in ws["matters"]]
            self.assertTrue(all("account_id=" not in t for t in titles), f"Raw query param leaked into titles: {titles}")
            self.assertTrue(all("用户上下文" not in t for t in titles), f"Context boilerplate leaked into titles: {titles}")

    def test_record_task_in_bot_thread_syncs_and_returns_matter(self):
        from unittest.mock import patch
        from workbench.store import digest
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-rec-test"), now() + 900))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                req_pair = Request(
                    f"{base}/api/pair",
                    data=json.dumps({"code": "bot-rec-test", "device": "bot-rec"}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_pair, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    raw_cookie = resp.headers.get("Set-Cookie") or ""
                    auth_headers = {"Cookie": raw_cookie.split(";", 1)[0]}

                with patch("workbench.server.wake_workers", return_value=None):
                    # 1. Confirmed running task via /api/candidate/run -> /api/bot/thread/record-task
                    st, run_res = _http_json(
                        f"{base}/api/candidate/run",
                        method="POST",
                        payload={
                            "line": "vmeg",
                            "title": "排查 Bot 提交同步",
                            "body": "排查 Bot 直接提交任务后同步展示",
                            "flow": "auto",
                            "request_id": "req-bot-record-run-1",
                        },
                        headers=auth_headers,
                    )
                    self.assertEqual(st, 200)
                    tid = run_res["id"]

                    st, rec = _http_json(
                        f"{base}/api/bot/thread/record-task",
                        method="POST",
                        payload={
                            "user_text": "排查 Bot 直接提交任务后同步展示",
                            "line": "vmeg",
                            "candidate_id": tid,
                            "task_id": tid,
                            "confirmed": True,
                        },
                        headers=auth_headers,
                    )
                    self.assertEqual(st, 200)
                    mat = rec.get("matter")
                    self.assertIsNotNone(mat)
                    self.assertEqual(mat["bucket"], "tracking")
                    self.assertEqual(mat["sub_bucket"], "running")
                    self.assertEqual(mat["source_fingerprint"], f"task:{tid}")
                    self.assertTrue(any(a.get("id") == "open_task" and a.get("task_id") == tid for a in (mat.get("actions") or [])))

                    # 2. Unconfirmed draft candidate -> synced to todo/decision
                    st, cand_res = _http_json(
                        f"{base}/api/candidate",
                        method="POST",
                        payload={
                            "line": "vmeg",
                            "title": "待确认任务草案",
                            "body": "等我确认再跑",
                            "request_id": "req-bot-record-cand-1",
                        },
                        headers=auth_headers,
                    )
                    self.assertEqual(st, 200)
                    cid = cand_res["id"]
                    st, rec2 = _http_json(
                        f"{base}/api/bot/thread/record-task",
                        method="POST",
                        payload={
                            "user_text": "等我确认再跑",
                            "line": "vmeg",
                            "candidate_id": cid,
                            "task_id": "",
                            "confirmed": False,
                        },
                        headers=auth_headers,
                    )
                    self.assertEqual(st, 200)
                    mat2 = rec2.get("matter")
                    self.assertIsNotNone(mat2)
                    self.assertEqual(mat2["bucket"], "todo")
                    self.assertEqual(mat2["sub_bucket"], "decision")
                    self.assertEqual(mat2["source_fingerprint"], f"cand:{cid}")
            finally:
                srv.shutdown()
                srv.server_close()

    def test_habit_active_entry_correction_revisions_and_anti_recurrence(self):
        from workbench.store import digest
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("hab-rev-test"), now() + 900))

                # 1. Secretary auto-learns a filter habit -> user corrects it -> anti-recurrence blocks re-learning old pattern
                sec_hab = sa.learn_filter_habit(
                    db,
                    line="vmeg",
                    keywords=["Staging"],
                    action="mute",
                    title="Staging 压测告警 → 自动静默",
                    origin="auto_learned",
                )
                self.assertIsNotNone(sec_hab)
                upd, rev = ss.update_habit(
                    db,
                    sec_hab["id"],
                    {
                        "title": "含「Staging」→ 折叠摘要",
                        "match": {"keywords": ["Staging"], "action": "digest", "source": "", "sender_kind": ""},
                        "reason": "Staging 压测偶尔需要回看摘要",
                        "prevent_recurrence": True,
                        "record_lesson": True,
                    },
                    return_revision=True,
                )
                self.assertEqual(upd["origin"], "user_corrected")
                self.assertIsNotNone(rev)
                self.assertEqual(rev["op"], "correct")
                self.assertTrue(rev["lesson_enabled"])
                self.assertIn("Staging", rev["lesson_text"])
                self.assertIn("filter:vmeg:mute:staging", rev["prevent_pattern"])

                # Auto-learning the old muted pattern again must be blocked
                re_learned = sa.learn_filter_habit(
                    db, line="vmeg", keywords=["Staging"], action="mute", origin="auto_learned"
                )
                self.assertIsNone(re_learned)
                self.assertEqual(ss.get_habit(db, sec_hab["id"])["match"]["action"], "digest")

                # 2. Natural-language quick parser: create, correction clause, and tone boundary
                p_create = sa.parse_natural_habit_input(db, "以后把周报通知静默", line="vmeg")
                self.assertEqual(p_create["mode"], "create")
                self.assertEqual(p_create["draft"]["kind"], "filter")
                self.assertEqual(p_create["draft"]["match"]["action"], "mute")
                self.assertEqual(p_create["draft"]["match"]["keywords"], ["周报"])

                p_corr = sa.parse_natural_habit_input(db, "别把 Staging 静默，改成折叠摘要", line="vmeg")
                self.assertEqual(p_corr["mode"], "correct")
                self.assertIsNotNone(p_corr["matched_existing"])
                self.assertEqual(p_corr["matched_existing"]["id"], sec_hab["id"])
                self.assertEqual(p_corr["draft"]["match"]["action"], "digest")

                p_tone1 = sa.parse_natural_habit_input(db, "回同事直接给结论", line="vmeg")
                self.assertEqual(p_tone1["draft"]["kind"], "tone")
                self.assertEqual(p_tone1["draft"]["title"], "对同事：直接给结论")

                p_tone2 = sa.parse_natural_habit_input(db, "对外部客户保留礼貌开场，不要太生硬", line="vmeg")
                self.assertEqual(p_tone2["draft"]["kind"], "tone")
                self.assertEqual(p_tone2["draft"]["title"], "对外部客户：保留礼貌开场，不要太生硬")

                # 3. On-demand lesson recall read-gate & prompt injection
                rel_lessons = sa.get_active_lesson_instructions(db, line="vmeg", query_text="Staging 压测异常", limit=5)
                self.assertTrue(any("Staging" in x for x in rel_lessons))
                unrel_lessons = sa.get_active_lesson_instructions(db, line="vmeg", query_text="墨西哥站退款率", limit=5)
                self.assertFalse(any("Staging" in x for x in unrel_lessons))

                prompt_block = bot_hub.build_bot_prompt_summary(db, store.root, line="vmeg", user_text="Staging 压测异常")
                self.assertIn("历史修正与避坑经验", prompt_block)
                self.assertIn("Staging", prompt_block)

                # 4. Revoke secretary-learned tone habit -> blocks re-learning; restore re-enables habit & clears guard
                tone_learned = sa.learn_tone_from_edit(
                    db,
                    line="vmeg",
                    draft_body="你好！非常感谢你的反馈！我已经帮你仔细看过了所有相关文档，我们建议明天下午安排一次详细讨论会议来同步结论！",
                    sent_body="结论：按方案 A 执行。",
                )
                concise = next((h for h in tone_learned if (h.get("match") or {}).get("trait") == "concise"), None)
                self.assertIsNotNone(concise)
                del_res = ss.delete_habit(db, concise["id"], reason="外部客户需保留背景说明", prevent_recurrence=True)
                self.assertTrue(del_res["ok"])
                tone_retry = sa.learn_tone_from_edit(
                    db,
                    line="vmeg",
                    draft_body="你好！非常感谢你的反馈！我已经帮你仔细看过了所有相关文档，我们建议明天下午安排一次详细讨论会议来同步结论！",
                    sent_body="结论：按方案 A 执行。",
                )
                self.assertFalse(any((h.get("match") or {}).get("trait") == "concise" for h in tone_retry))

                restored = ss.restore_revoked_habit(db, del_res["revision"]["id"])
                self.assertEqual(restored["habit"]["origin"], "user_explicit")
                self.assertEqual(restored["revision"]["op"], "restore")

                # 5. Proposal ignore sediments into habit_lessons
                prop = ss.create_proposal(
                    db,
                    {"line": "vmeg", "action_kind": "feishu_reply", "title": "自动回复客户报价", "status": "pending"},
                )
                sa.mutate_proposal(db, prop["id"], "ignore", expected_revision=1, reason="报价必须人工确认")
                lessons_all = ss.list_habit_lessons(db, line="vmeg")
                self.assertTrue(any(l["op"] == "proposal_ignore" and "报价必须人工确认" in l["lesson_text"] for l in lessons_all))

            # 6. HTTP routes for parse / revisions / lessons / restore / delete
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                req_pair = Request(
                    f"{base}/api/pair",
                    data=json.dumps({"code": "hab-rev-test", "device": "hab-rev"}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_pair, timeout=5) as resp:
                    raw_cookie = resp.headers.get("Set-Cookie") or ""
                    auth_headers = {"Cookie": raw_cookie.split(";", 1)[0]}

                st, parsed = _http_json(
                    f"{base}/api/bot/habits/parse",
                    method="POST",
                    payload={"text": "以后把日报提醒静默", "line": "vmeg"},
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                self.assertEqual(parsed["draft"]["match"]["action"], "mute")

                st, created = _http_json(
                    f"{base}/api/bot/habits",
                    method="POST",
                    payload={**parsed["draft"], "record_revision": True},
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                hid = created["habit"]["id"]

                st, revs_res = _http_json(f"{base}/api/bot/habits/{hid}/revisions", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertGreaterEqual(len(revs_res["revisions"]), 1)

                st, del_http = _http_json(
                    f"{base}/api/bot/habits/{hid}",
                    method="DELETE",
                    payload={"reason": "日报改人工看", "prevent_recurrence": True},
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                rev_id = del_http["revision"]["id"]

                st, les_patch = _http_json(
                    f"{base}/api/bot/habit-lessons/{rev_id}",
                    method="PATCH",
                    payload={"lesson_text": "不要自动静默日报提醒", "lesson_enabled": True},
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                self.assertEqual(les_patch["lesson"]["lesson_text"], "不要自动静默日报提醒")

                st, les_rest = _http_json(
                    f"{base}/api/bot/habit-lessons/{rev_id}/restore",
                    method="POST",
                    payload={},
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                self.assertEqual(les_rest["habit"]["id"], hid)

                st, les_del = _http_json(
                    f"{base}/api/bot/habit-lessons/{rev_id}",
                    method="DELETE",
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                self.assertTrue(les_del["ok"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_feishu_task_proposal_reply_separation_and_question_headline(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人')")
            stamp = now()

            # 1. task_proposal with internal task brief in draft_body + clean reply_draft in self_review_json
            db.execute(
                """INSERT INTO feishu_proxy_items
                   (id, chat_id, chat_type, chat_name, target_line_id, item_kind, status,
                    summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "fp_tp_1", "chat_nancy", "p2p", "Nancy", "personal", "task_proposal", "pending",
                    "首页的功能区你有空测试了吗",
                    "目标：首页的功能区你有空测试了吗\n来源：Nancy\n关键诉求：需要重新设计",
                    "dev 首页的功能区你有空测试了吗",
                    json.dumps({"reply_draft": "收到，我下午测一下 dev 首页并同步结果。"}, ensure_ascii=False),
                    "[]",
                    stamp - 10, stamp - 10,
                ),
            )
            # 2. Multi-message human burst: question should win headline over rambling tail
            db.executemany(
                """INSERT INTO feishu_proxy_items
                   (id, chat_id, chat_type, chat_name, target_line_id, item_kind, status,
                    summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [
                    ("fp_burst_1", "chat_zxh", "p2p", "周夕航", "personal", "reply_draft", "pending",
                     "你分支合并了没嘞？", "", "你分支合并了没嘞？", "{}", "[]", stamp - 30, stamp - 30),
                    ("fp_burst_2", "chat_zxh", "p2p", "周夕航", "personal", "reply_draft", "pending",
                     "我干脆也做个版本出来得了，反正都是让ai跑", "", "我干脆也做个版本出来得了", "{}", "[]", stamp - 5, stamp - 5),
                ],
            )
            # 3. Single bot notification with duplicated leading code tag
            db.execute(
                """INSERT INTO feishu_proxy_items
                   (id, chat_id, chat_type, chat_name, target_line_id, item_kind, status,
                    summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "fp_bot_dup", "chat_mail", "p2p", "邮箱助手", "personal", "muted_digest", "pending",
                    "状态码500 接口异常，状态码500", "", "状态码500 接口异常", "{}", "[]", stamp - 20, stamp - 20,
                ),
            )

            sp.sync_matters_from_sources(db)
            matters = ss.list_matters(db, line="personal", include_archived=False)

            nancy = next(m for m in matters if "Nancy" in m["title"])
            send_act = next(a for a in nancy["actions"] if a["id"] == "send_feishu")
            self.assertEqual(send_act["draft_body"], "收到，我下午测一下 dev 首页并同步结果。")
            self.assertNotIn("目标：", send_act["draft_body"])
            self.assertIn("建议跟进要点", nancy["digest_md"])

            zxh = next(m for m in matters if "周夕航" in m["title"])
            self.assertIn("你分支合并了没嘞", zxh["title"])
            self.assertEqual(zxh["source_count"], 2)

            mail = next(m for m in matters if m["bucket"] == "info")
            self.assertEqual(mail["title"], "接口异常，状态码500")
            self.assertNotIn("已归并 **1 条**", mail["digest_md"])

    def test_real_task_auto_dag_projection_and_live_snapshot(self):
        from workbench import stream_bus, task_todolist

        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
            stamp = now()

            # 1. Real build-flow task with 4 stages + 2 recorded turn_changes -> auto-projects multi-node DAG
            tid_build = create_candidate(
                db,
                {
                    "line": "vmeg",
                    "title": "重构支付回调与回归测试",
                    "body": "补齐回调埋点与 Playwright 校验",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_build, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=2, updated=? WHERE id=?", (stamp, tid_build))
            db.execute(
                "INSERT INTO steps(task, stage, output, agent, created) VALUES(?,?,?,?,?)",
                (tid_build, 0, "已完成上游契约与埋点调研", "codex", stamp - 300),
            )
            db.execute(
                "INSERT INTO steps(task, stage, output, agent, created) VALUES(?,?,?,?,?)",
                (tid_build, 1, "已输出方案设计文档", "codex", stamp - 180),
            )
            db.execute(
                """INSERT INTO task_turn_changes(id, task, line, round, files_count, added, removed, summary_json, diff_json, created, updated)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                ("tc_1", tid_build, "vmeg", 1, 2, 110, 6, json.dumps({"headline": "cancel-modal-ui"}), "[]", stamp - 90, stamp - 90),
            )
            db.execute(
                """INSERT INTO task_turn_changes(id, task, line, round, files_count, added, removed, summary_json, diff_json, created, updated)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                ("tc_2", tid_build, "vmeg", 2, 1, 42, 4, json.dumps({"headline": "cancel-modal-e2e"}), "[]", stamp - 20, stamp - 20),
            )

            # 2. Real task with brain-planned task_todolist -> auto-projects todolist DAG
            tid_todo = create_candidate(
                db,
                {"line": "vmeg", "title": "竞品 Q3 定价页抓取与对比", "body": "自动拆解任务", "flow": "research", "agent": "claude"},
            )
            confirm(db, [{"id": tid_todo, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=1, updated=? WHERE id=?", (stamp, tid_todo))
            task_todolist.save_todolist(
                db,
                tid_todo,
                {
                    "items": [
                        {"id": "t1", "title": "抓取定价页快照", "status": "done", "stage": 0, "agent": "claude"},
                        {"id": "t2", "title": "核对价格梯度变化", "status": "in_progress", "stage": 1, "agent": "codex"},
                        {"id": "t3", "title": "输出对比结论与建议", "status": "pending", "stage": 2, "agent": "claude"},
                    ]
                },
            )

            ws = sp.build_workspace(db, line="vmeg", tab="tracking")
            m_build = next(m for m in ws["matters"] if "重构支付回调" in m["title"])
            m_todo = next(m for m in ws["matters"] if "竞品 Q3 定价" in m["title"])

            # Sidebar must immediately have is_multi_task=True & exact 4 stage nodes (no opaque 第 N 轮 sub-nodes)
            self.assertTrue(m_build["is_multi_task"])
            self.assertEqual(m_build["node_stats"]["total"], 4)
            self.assertEqual(len(m_build["tree_stages"]), 4)
            self.assertTrue(all(stg["total"] == 1 for stg in m_build["tree_stages"]))
            self.assertFalse(any("第" in (n.get("slug") or "") and "轮" in (n.get("slug") or "") for n in m_build["preview_nodes"]))
            self.assertGreaterEqual(len(m_build["preview_nodes"]), 2)
            self.assertEqual(m_build["one_line_meta"], "2/4")
            self.assertEqual(m_build.get("task_flow"), "build")
            self.assertEqual(m_build.get("current_phase"), "研发")

            self.assertTrue(m_todo["is_multi_task"])
            self.assertEqual(m_todo["node_stats"]["total"], 3)
            self.assertEqual(m_todo["node_stats"]["done"], 1)
            self.assertEqual(m_todo.get("active_step_title"), "核对价格梯度变化")

            # Publish live stream_bus activity and verify get_node_live_snapshot picks up real diff & steps
            stream_bus.start_stage(tid_build, phase="研发", runner="codex")
            stream_bus.publish(tid_build, "tool_start", {"call_id": "c1", "name": "shell", "kind": "shell", "label": "npx playwright test e2e/mx.spec.ts"})
            stream_bus.publish(tid_build, "text_delta", {"delta": "intercept POST /v2/events/batch 200 OK"})

            det = sp.get_matter_detail(db, m_build["id"])
            self.assertTrue(det["graph"]["is_multi_task"])
            self.assertEqual(len(det["graph"]["nodes"]), 4)
            self.assertFalse(any(n["id"].endswith("_r1") or n["id"].endswith("_r2") for n in det["graph"]["nodes"]))
            live = det["focused_node_live"]
            # Active stage node (03 研发) attributes latest clean turn diff without spawning fake round nodes
            self.assertEqual(live["node"]["stage_idx"], 2)
            self.assertEqual(live["diff_summary"]["files"], 1)
            self.assertEqual(live["diff_summary"]["additions"], 42)
            self.assertEqual(live["diff_summary"]["deletions"], 4)
            self.assertIn("npx playwright", live["cmd_label"])
            self.assertTrue(any("200 OK" in ln["text"] for ln in live["stream_lines"]))
            # Executive summary fields: status health, progress summary, distilled result & raw step count
            self.assertEqual(live["health"]["code"], "normal")
            self.assertEqual(live["health"]["label"], "进度正常")
            self.assertTrue(bool(live["progress_summary"]))
            self.assertEqual(live["result_title"], "当前阶段结论")
            self.assertGreaterEqual(live["raw_step_count"], 1)

            # Verify raw shell/log dumps are filtered out of distilled result_summary
            noisy_text = "\n".join([
                "我用 caveman skill 保持汇报简洁。",
                "$ git diff --exit-code HEAD~1 HEAD -- apps/web",
                "运行命令: AWS_MAX_ATTEMPTS=1 aws logs describe-log-groups",
                "✓ 搜索 https://example.com/docs/oauth",
                "rg -n -o 'invalid_request' /tmp/demo",
                "[]",
                "23:## 本轮复查",
                "**Dev Google 登录卡在回调，返回了 HTTP 400。**",
                "本机复查正常跳到 Google，Cookie 或请求头过大是首要怀疑。",
            ])
            distilled = sg._extract_clean_result_summary(noisy_text, prefer_tail=True)
            self.assertIn("HTTP 400", distilled)
            self.assertIn("Cookie 或请求头过大", distilled)
            self.assertNotIn("AWS_MAX_ATTEMPTS", distilled)
            self.assertNotIn("git diff", distilled)
            self.assertNotIn("我用 caveman skill", distilled)

            # Completed delivery summaries keep top conclusions (prefer_tail=False), strip raw local file URLs, and never break markdown tokens
            long_delivery = "\n".join([
                "1. **核心结论**：登录回调 400 由 Cookie 头超限导致，详见 [secretary_graph.py](file:///tmp/demo/workbench/secretary_graph.py#L120)。",
                "2. **修复动作**：清理冗余会话 Cookie 并收敛回调参数长度。",
                "3. 回归验证：已覆盖 Dev 与本地模拟回归。",
                "4. 补充说明：不影响既有移动端会话兼容。",
                "5. 监控指标：400 报错率已归零。",
                "6. 尾巴备注：附带一条很长的尾注用于验证截断逻辑不会把行内代码 `tests/verify_bot_ui.py` 切残。",
            ])
            head_summary = sg._extract_clean_result_summary(long_delivery, max_lines=3, max_chars=240, prefer_tail=False)
            self.assertIn("核心结论", head_summary)
            self.assertIn("修复动作", head_summary)
            self.assertNotIn("file:///tmp/demo", head_summary)
            self.assertNotIn("尾巴备注", head_summary)
            self.assertEqual(head_summary.count("`") % 2, 0)
            self.assertEqual(head_summary.count("**") % 2, 0)

            # Running node without stage output must not leak user prompt into result_summary or show bare filenames
            tid_clean = create_candidate(
                db,
                {
                    "line": "vmeg",
                    "title": "游客任务绑定逻辑排查",
                    "body": "之前其他landing页的产品都会有游客任务绑定的逻辑，实时翻译也要",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_clean, "version": 1}])
            ws_clean = sp.build_workspace(db, line="vmeg", tab="tracking")
            m_clean = next(m for m in ws_clean["matters"] if "游客任务绑定逻辑排查" in m["title"])
            g_clean = sg.get_graph(db, m_clean["id"])
            st0_clean = next(n for n in g_clean["nodes"] if n["stage_idx"] == 0)
            db.execute("UPDATE bot_task_nodes SET progress_text=? WHERE id=?", ("app.css", st0_clean["id"]))
            snap_clean = sg.get_node_live_snapshot(db, m_clean["id"], st0_clean["id"])
            self.assertNotIn("之前其他landing页", snap_clean["result_summary"])
            self.assertIn("暂未输出阶段结论", snap_clean["result_summary"])
            self.assertEqual(snap_clean["progress_summary"], "正在修改 app.css")
            db.execute("UPDATE bot_task_nodes SET progress_text=? WHERE id=?", ("db", st0_clean["id"]))
            snap_token = sg.get_node_live_snapshot(db, m_clean["id"], st0_clean["id"])
            self.assertNotEqual(snap_token["progress_summary"], "db")
            self.assertIn("正在推进", snap_token["progress_summary"])

            # Advancing stage 2 -> 3 keeps exact 4 stage nodes (historical turns never teleport into stage 3)
            db.execute("UPDATE tasks SET stage=3, updated=? WHERE id=?", (stamp + 5, tid_build))
            det_adv = sp.get_matter_detail(db, m_build["id"])
            self.assertEqual(len(det_adv["graph"]["nodes"]), 4)
            self.assertEqual([n["stage_idx"] for n in det_adv["graph"]["nodes"]], [0, 1, 2, 3])
            self.assertEqual([n["status"] for n in det_adv["graph"]["nodes"]], ["done", "done", "done", "running"])
            db.execute("UPDATE tasks SET stage=2, updated=? WHERE id=?", (stamp, tid_build))
            det = sp.get_matter_detail(db, m_build["id"])

            # Verify _pick_turn_change_label filters hex artifact hashes, .agents/ metadata & prioritizes edited source files
            lbl = sg._pick_turn_change_label(
                [
                    {"path": ".runtime/uploads/42f0d7982a6fa5ad82581349ab12.bin", "added": 9999, "removed": 0},
                    {"path": "docs/engineering-logs/2026-12/20261208-log.md", "added": 40, "removed": 0},
                    {"path": "static/bot_graph.js", "added": 85, "removed": 12},
                ],
                "fallback",
            )
            self.assertEqual(lbl, "bot_graph.js 等2处")
            noise_only = [
                {"path": ".agents/skills.json", "added": 8, "removed": 0},
                {"path": ".pnpm-store/v10/files/01/42f0d7982a6fa5ad82581349ab12", "added": 999, "removed": 0},
            ]
            self.assertEqual(sg._pick_turn_change_label(noise_only, "fallback"), "fallback")
            self.assertEqual(sg._effective_turn_diff_stats(noise_only, 80, 11939, 0), (0, 0, 0))

            # Verify _clean_live_progress_label strips raw shell invocations, URLs & bare image filenames
            self.assertEqual(sg._clean_live_progress_label('已完成：curl -s "http://127.0.0.1:8765/health"'), "检查接口状态")
            self.assertEqual(sg._clean_live_progress_label("bash scripts/verify.sh --ci"), "执行构建校验")
            self.assertEqual(sg._clean_live_progress_label("File /Users/demo/repo/static/bot.js"), "bot.js")
            self.assertEqual(sg._clean_live_progress_label("real-01-initial.png"), "视觉截图自检")
            self.assertEqual(
                sg._extract_blocker_summary("本地录音与短时断点续传通过。整场离线补偿待返工。"),
                "整场离线补偿待返工",
            )
            self.assertEqual(
                sg._extract_blocker_summary("缺线上白名单权限"),
                "缺线上白名单权限",
            )

            # Verify Markdown cleanup on blocked error_summary, brief_text, preview_nodes & task_plans fallback
            tid_blk = create_candidate(
                db,
                {"line": "vmeg", "title": "实时翻译离线补偿", "body": "排查离线补偿", "flow": "build", "agent": "codex"},
            )
            confirm(db, [{"id": tid_blk, "version": 1}])
            raw_md_reason = "**本地录音与短时断点续传通过。整场离线补偿待返工。**\n\n- **构建与改动。** 135 项回归通过 [改动"
            db.execute("UPDATE tasks SET status='blocked', stage=2, reason=?, updated=? WHERE id=?", (raw_md_reason, stamp, tid_blk))
            db.execute(
                """INSERT OR REPLACE INTO task_plans(task, status, summary, steps_json, updated)
                   VALUES(?,?,?,?,?)""",
                (
                    tid_blk,
                    "confirmed",
                    "补齐离线续传",
                    json.dumps([
                        {"title": "核验本地分片缓存", "done": True, "enabled": True},
                        {"title": "修复整场离线补偿", "done": False, "enabled": True},
                    ]),
                    stamp,
                ),
            )
            ws_blk = sp.build_workspace(db, line="vmeg", tab="tracking")
            m_blk = next(m for m in ws_blk["matters"] if "实时翻译离线补偿" in m["title"])
            self.assertEqual(m_blk["sub_bucket"], "blocked")
            self.assertIn("/", m_blk["one_line_meta"])
            blk_prev = next(p for p in m_blk["preview_nodes"] if p["status"] == "blocked")
            self.assertNotIn("**", blk_prev["error_summary"])
            self.assertIn("整场离线补偿待返工", blk_prev["error_summary"])
            det_blk = sp.get_matter_detail(db, m_blk["id"])
            live_blk = det_blk["focused_node_live"]
            self.assertNotIn("**", live_blk["node"]["error_summary"])
            self.assertEqual(len(live_blk["live_steps"]), 2)
            self.assertEqual(live_blk["live_steps"][0]["status"], "done")
            self.assertEqual(live_blk["live_steps"][1]["status"], "blocked")

            # Verify per-stage snapshot isolation: done stage 0 shows stage 0 step output, waiting stage 3 stays clean
            stg0_node = next(n for n in det["graph"]["nodes"] if n["stage_idx"] == 0)
            stg3_node = next(n for n in det["graph"]["nodes"] if n["stage_idx"] == 3)
            snap0 = sg.get_node_live_snapshot(db, m_build["id"], stg0_node["id"])
            snap3 = sg.get_node_live_snapshot(db, m_build["id"], stg3_node["id"])
            self.assertIn("上游契约", snap0["brief_text"])
            self.assertNotIn("200 OK", " ".join(ln["text"] for ln in snap0["stream_lines"]))
            self.assertFalse(snap3["live_active"])
            self.assertEqual(snap3["diff_summary"]["files"], 0)

            # Verify UUID/timestamp-prefixed evidence files are filtered out of node labels & diff stats,
            # and stale turn_changes timestamps do not produce fake multi-day elapsed timers on active rounds.
            ev_entries = [
                {"path": "data/tk-sample-sync-evidence/1788504641179-0a8997af-9159-4557-ba5a-5bc08cde7e49-local-admin-success.json", "added": 12, "removed": 0},
                {"path": "data/tk-sample-sync-evidence/1788504641179-0a8997af-9159-4557-ba5a-5bc08cde7e49-local-admin-success.png", "added": 0, "removed": 0},
            ]
            self.assertEqual(sg._pick_turn_change_label(ev_entries, ""), "")
            self.assertEqual(sg._effective_turn_diff_stats(ev_entries, 2, 12, 0), (0, 0, 0))

            tid_stale = create_candidate(
                db,
                {"line": "vmeg", "title": "寄样升级回归", "body": "检查多轮次噪声过滤与计时", "flow": "build", "agent": "antigravity"},
            )
            confirm(db, [{"id": tid_stale, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=1, updated=? WHERE id=?", (stamp, tid_stale))
            db.execute("INSERT INTO steps(task, stage, output, agent, created) VALUES(?,?,?,?,?)", (tid_stale, 0, "调研完成", "antigravity", stamp - 300))
            for rnd_n, age in ((2, 160000), (3, 150000)):
                db.execute(
                    """INSERT INTO task_turn_changes(id, task, line, round, repo_root, branch, base_head, after_head, files_count, added, removed, summary_json, diff_json, truncated, created, updated)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        f"tc_stale_{rnd_n}",
                        tid_stale,
                        "vmeg",
                        rnd_n,
                        ".",
                        "dev/pc",
                        "aaa",
                        "bbb",
                        2,
                        12,
                        0,
                        json.dumps(ev_entries),
                        "[]",
                        0,
                        stamp - age,
                        stamp - age,
                    ),
                )
            ws_stale = sp.build_workspace(db, line="vmeg", tab="tracking")
            m_stale = next(m for m in ws_stale["matters"] if "寄样升级回归" in m["title"])
            det_stale = sp.get_matter_detail(db, m_stale["id"])
            run_nd = next(n for n in det_stale["graph"]["nodes"] if n["status"] == "running")
            self.assertEqual(run_nd["slug"], "设计")
            self.assertNotIn("第", run_nd["slug"])
            self.assertNotIn("0a8997af", run_nd["title"])
            self.assertNotIn("h", run_nd["elapsed_text"])
            # Truncated timestamp-prefix sanitizer & relational tree_stages order (1 clean node per stage)
            self.assertEqual(
                sg._sanitize_node_display_slug("1788504641179-0a8…", "设计 · 第 5 轮", "02 设计", "auto_st_x_1_r5"),
                "设计 · 第 5 轮",
            )
            self.assertEqual([s["stage_idx"] for s in m_stale["tree_stages"]], [0, 1, 2, 3])
            self.assertEqual([s["total"] for s in m_stale["tree_stages"]], [1, 1, 1, 1])

            # Verify linear causal edges st0 -> st1 -> st2 -> st3
            stale_edges = {(e["src_node_id"], e["dst_node_id"]) for e in det_stale["graph"]["edges"]}
            st0_id = next(n["id"] for n in det_stale["graph"]["nodes"] if n["stage_idx"] == 0)
            st1_id = next(n["id"] for n in det_stale["graph"]["nodes"] if n["stage_idx"] == 1)
            st2_id = next(n["id"] for n in det_stale["graph"]["nodes"] if n["stage_idx"] == 2)
            st3_id = next(n["id"] for n in det_stale["graph"]["nodes"] if n["stage_idx"] == 3)
            self.assertEqual(stale_edges, {(st0_id, st1_id), (st1_id, st2_id), (st2_id, st3_id)})
            # Live snapshot fallback on running stage with no stream_bus uses upstream handoff + clear status (never bare '执行中')
            stale_snap = sg.get_node_live_snapshot(db, m_stale["id"], st1_id)
            stale_lines = [ln["text"] for ln in (stale_snap.get("stream_lines") or [])]
            self.assertTrue(any("承接上一阶段" in ln for ln in stale_lines))
            self.assertFalse(any(ln == "执行中" for ln in stale_lines))

            # Verify tracking/running order is stable (multi-task before single-task; updated_at ticks never cause leapfrogging)
            m_single = ss.upsert_matter(
                db,
                line="vmeg",
                bucket="tracking",
                sub_bucket="running",
                title="单任务排障",
                one_line_meta="单任务",
                priority_score=75,
                updated_at=stamp + 500,
            )
            ws_ord1 = sp.build_workspace(db, line="vmeg", tab="tracking", sync=False)
            run_grp1 = next(g for g in ws_ord1["groups"] if g["id"] == "running")["items"]
            ids_ord1 = [x["id"] for x in run_grp1]
            # Multi-task matters sit cleanly before single-task matters
            self.assertEqual(ids_ord1[-1], m_single["id"])
            # Bumping updated_at on the last multi-task matter & calling ensure_matter_thread must NOT reorder
            last_multi_id = ids_ord1[-2]
            db.execute("UPDATE bot_matters SET updated_at=? WHERE id=?", (stamp + 9999, last_multi_id))
            sp.ensure_matter_thread(db, ss.get_matter(db, last_multi_id))
            ws_ord2 = sp.build_workspace(db, line="vmeg", tab="tracking", sync=False)
            run_grp2 = next(g for g in ws_ord2["groups"] if g["id"] == "running")["items"]
            self.assertEqual([x["id"] for x in run_grp2], ids_ord1)

            # Clean turn_changes diff files populate terminal lines when stream_bus is absent
            clean_diff_lines = sg._extract_clean_diff_lines([
                {"path": ".runtime/workbench.sqlite3", "status": "M", "added": 999, "removed": 0},
                {"path": "static/bot_graph.js", "status": "M", "added": 42, "removed": 12},
            ])
            self.assertEqual(len(clean_diff_lines), 1)
            self.assertIn("static/bot_graph.js (+42 -12)", clean_diff_lines[0]["text"])

            # Verify transitioning a multi-stage routine task to done (todo/recent_done under Tier A) refreshes all auto-projected DAG nodes to done
            db.execute("UPDATE tasks SET status='done', stage=4, updated=? WHERE id=?", (stamp + 30, tid_stale))
            sp.sync_matters_from_sources(db)
            m_stale_done = ss.get_matter(db, m_stale["id"])
            self.assertIsNotNone(m_stale_done)
            self.assertEqual(m_stale_done["bucket"], "todo")
            self.assertEqual(m_stale_done["sub_bucket"], "recent_done")
            g_done = sg.get_graph(db, m_stale["id"], sync_external=False)
            self.assertTrue(all(n["status"] == "done" for n in g_done["nodes"]))

            # Verify zero-duration completed nodes omit awkward "耗时 0s" and truncated file:// links stay clean
            self.assertEqual(
                sg._clean_summary_line("详见 [oauth.log](file:///tmp/oauth.log) 与 [trace.log](file:///tmp/very/long"),
                "详见 oauth.log 与 trace.log",
            )
            self.assertEqual(
                sg._clean_summary_line("参考 [官方文档](https://example.com/docs) 与 [local.ts](file:///tmp/local.ts)"),
                "参考 [官方文档](https://example.com/docs) 与 local.ts",
            )
            rich_md = "\n".join([
                "我用 caveman skill 保持汇报简洁。",
                "$ rg -n 'lang' /tmp/demo",
                "截图里的 **实时翻译支持 33 种目标语言**。",
                "",
                "| 模式 | 可选源语言 | 可选目标语言 |",
                "|---|---:|---:|",
                "| 实时字幕翻译 · 单向 | 60 种 | **33 种** |",
                "| 实时配音 | 33 种 | **33 种** |",
                "",
                "**参考资料**。 [Dev 页面](https://example.com/live) · [语言名单](/tmp/demo/liveCopy.ts:11)",
            ])
            cleaned_rich = sg._clean_rich_delivery_markdown(rich_md)
            self.assertNotIn("我用 caveman skill", cleaned_rich)
            self.assertNotIn("$ rg -n", cleaned_rich)
            self.assertIn("|---|---:|---:|", cleaned_rich)
            self.assertIn("[Dev 页面](https://example.com/live)", cleaned_rich)
            self.assertIn("[语言名单](/tmp/demo/liveCopy.ts:11)", cleaned_rich)
            self.assertIn("\n\n**参考资料**", cleaned_rich)
            # Compact summary extractor also keeps GFM table separators and clickable web links
            compact_tbl = sg._extract_clean_result_summary(rich_md, max_lines=8, max_chars=720, prefer_tail=False)
            self.assertIn("|---|---:|---:|", compact_tbl)
            self.assertIn("[Dev 页面](https://example.com/live)", compact_tbl)
            done_zero_nd = g_done["nodes"][0]
            db.execute(
                "INSERT OR REPLACE INTO steps(task, stage, agent, output, created) VALUES(?,?,?,?,?)",
                (tid_stale, 0, "codex", rich_md, stamp + 25),
            )
            db.execute(
                "UPDATE bot_task_nodes SET started_at=?, finished_at=? WHERE matter_id=? AND id=?",
                (stamp, stamp, m_stale["id"], done_zero_nd["id"]),
            )
            snap_done_zero = sg.get_node_live_snapshot(db, m_stale["id"], done_zero_nd["id"])
            self.assertEqual(snap_done_zero["health"]["code"], "done")
            self.assertNotIn("耗时 0s", snap_done_zero["health"]["detail"])
            self.assertIn("|---|---:|---:|", snap_done_zero["result_summary"])
            self.assertIn("[Dev 页面](https://example.com/live)", snap_done_zero["result_summary"])
            self.assertIn("[语言名单](/tmp/demo/liveCopy.ts:11)", snap_done_zero["result_summary"])

            # Verify multi-hour stalled running node formats hours cleanly instead of raw hundreds of minutes
            db.execute(
                "UPDATE bot_task_nodes SET status='running', started_at=?, finished_at=0, updated_at=? WHERE matter_id=? AND id=?",
                (stamp - 15000, stamp - 7500, m_stale["id"], done_zero_nd["id"]),
            )
            snap_slow_hr = sg.get_node_live_snapshot(db, m_stale["id"], done_zero_nd["id"])
            self.assertEqual(snap_slow_hr["health"]["code"], "slow")
            self.assertIn("小时", snap_slow_hr["health"]["detail"])

    def test_batch_verify_only_accepts_visible_matching_revisions_in_scope(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            def seed(title, sub="verify", line="personal"):
                return ss.upsert_matter(db, title=title, bucket="todo", sub_bucket=sub, line=line)

            target = seed("待签收")
            stale = seed("已更新")
            hidden = seed("已置顶")
            other = seed("另一工作线", line="other")
            recent = seed("常规完成", sub="recent_done")
            revisions = {m["id"]: m["revision"] for m in (target, stale, other, recent)}
            ss.bump_matter_state(db, stale["id"], expected_revision=stale["revision"])
            for expected in ([target["id"]], []):
                result = sp.ack_all_verify_matters(db, line="personal", revisions=revisions)
                self.assertEqual(result["acked_ids"], expected)
            for m in (stale, hidden, other, recent):
                self.assertEqual(ss.get_matter(db, m["id"])["bucket"], "todo")
            self.assertEqual(sp.ack_all_verify_matters(db, revisions={})["acked"], 0)

    def test_passive_ack_preserves_verify_and_explicit_verify_archives_with_tag(self):
        from workbench.store import digest
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("verify-gate-test"), now() + 900))
                stamp = now()
                tid = create_candidate(db, {"line": "personal", "title": "核对登录态超时修复", "body": "做完等我验收"})
                confirm(db, [{"id": tid, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 10, tid))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid, "修复已完成并通过单测", "", stamp - 10))
                tid_routine = create_candidate(db, {"line": "personal", "title": "微调右栏间距样式", "body": "调整右栏样式"})
                confirm(db, [{"id": tid_routine, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 15, tid_routine))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_routine, "样式已微调并通过检查", "", stamp - 15))
                sp.sync_matters_from_sources(db)

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                req_pair = Request(
                    f"{base}/api/pair",
                    data=json.dumps({"code": "verify-gate-test", "device": "test"}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with urlopen(req_pair, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    raw_cookie = resp.headers.get("Set-Cookie") or ""
                    auth_headers = {"Cookie": raw_cookie.split(";", 1)[0]}

                # 1. Passive /api/task/ack (without verify=True) MUST NOT archive strict-verify task out of todo/verify
                st, ack_res = _http_json(f"{base}/api/task/ack", method="POST", payload={"id": tid, "acked": True}, headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertTrue(ack_res["acked"])
                st, ws1 = _http_json(f"{base}/api/bot/v4/workspace?tab=todo", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(ws1["counts"]["todo_verify"], 1)
                self.assertEqual(ws1["counts"]["todo_recent_done"], 1)
                self.assertEqual(ws1["counts"]["todo"], 1)
                self.assertEqual(ws1["counts"]["archived"], 0)

                # 1b. Passive /api/task/ack on routine implicit-pass task consumes unread reminder (`is_seen=True`)
                # WITHOUT evicting it from «近期完成» (`todo_recent_done` stays 1); explicit archive moves it to `archived_matters`
                st, _ = _http_json(f"{base}/api/task/ack", method="POST", payload={"id": tid_routine, "acked": True}, headers=auth_headers)
                self.assertEqual(st, 200)
                st, ws1b = _http_json(f"{base}/api/bot/v4/workspace?tab=todo", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(ws1b["counts"]["todo_verify"], 1)
                self.assertEqual(ws1b["counts"]["todo_recent_done"], 1)
                self.assertEqual(ws1b["counts"]["todo_recent_done_unread"], 0)
                self.assertEqual(ws1b["counts"]["archived"], 0)
                routine_mat = next(m for m in ws1b["matters"] if m["source_fingerprint"] == f"task:{tid_routine}")
                self.assertTrue(routine_mat["is_seen"])
                self.assertEqual(routine_mat["verify_source"], "implicit_pass")

                st, _ = _http_json(
                    f"{base}/api/bot/v4/verify/ack-all",
                    method="POST",
                    payload={"scope": "recent_done"},
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                st, ws1c = _http_json(f"{base}/api/bot/v4/workspace?tab=todo", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(ws1c["counts"]["todo_recent_done"], 0)
                self.assertEqual(ws1c["counts"]["archived"], 1)
                self.assertEqual(ws1c["archived_matters"][0]["verify_source"], "implicit_pass")
                self.assertEqual(ws1c["archived_matters"][0]["verify_label"], "默许通过")

                # 2. Explicit /api/task/ack with verify=True DOES archive strict task into archived_matters with 手动验收
                st, _ = _http_json(
                    f"{base}/api/task/ack",
                    method="POST",
                    payload={"id": tid, "acked": True, "verify": True, "verify_source": "manual"},
                    headers=auth_headers,
                )
                self.assertEqual(st, 200)
                st, ws2 = _http_json(f"{base}/api/bot/v4/workspace?tab=todo", headers=auth_headers)
                self.assertEqual(st, 200)
                self.assertEqual(ws2["counts"]["todo_verify"], 0)
                self.assertEqual(ws2["counts"]["archived"], 2)
                manual_item = next(m for m in ws2["archived_matters"] if m["source_fingerprint"] == f"task:{tid}")
                self.assertEqual(manual_item["verify_source"], "manual")
                self.assertEqual(manual_item["verify_label"], "手动验收")
            finally:
                srv.shutdown()
                srv.server_close()

    def test_tier_a_done_task_verification_triage_and_policy_modes(self):
        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
            stamp = now()

            # 1. Pure Q&A (<24h) -> stays in «近期完成» (`todo/recent_done`) with `问答直出` provenance, never inflating counts.todo
            tid_qa = create_candidate(db, {"line": "personal", "title": "如何判断是不是单任务的呢？", "body": "请问单任务和DAG怎么区分", "flow": "brief"})
            confirm(db, [{"id": tid_qa, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 60, tid_qa))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_qa, "依据节点数量判断。\n### 依据与待验证事项\n- 待验证事项：本轮仅澄清定义、未改代码。", "", stamp - 60))

            # 2. Routine fresh local UI tweak (<24h, unseen) -> todo/recent_done (NOT counted in counts.todo!)
            tid_fresh = create_candidate(db, {"line": "personal", "title": "右边面板支持调宽", "body": "给右侧面板加拖拽宽度调节", "flow": "build"})
            confirm(db, [{"id": tid_fresh, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 300, tid_fresh))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_fresh, "已完成右侧面板调宽并通过回归测试，无待验证事项。", "", stamp - 300))

            # 3. Routine older local iteration (>24h default window) -> auto-archived («默许通过»)
            tid_aged = create_candidate(db, {"line": "personal", "title": "把秘书文案统一换成 Bot", "body": "统一按钮和提示文案", "flow": "build"})
            confirm(db, [{"id": tid_aged, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 25 * 3600, tid_aged))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_aged, "已统一全部文案。", "", stamp - 25 * 3600))

            # 4. High-risk task (production release) -> strict todo/verify with «高风险»
            tid_hr = create_candidate(db, {"line": "personal", "title": "正式上线发布 v2.4 版本", "body": "推送生产环境并对外发布", "flow": "build"})
            confirm(db, [{"id": tid_hr, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 120, tid_hr))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_hr, "已执行发布流程。", "", stamp - 120))

            # 5. Delivery with genuine pending manual verification -> strict todo/verify with «待核验»
            tid_pv = create_candidate(db, {"line": "personal", "title": "优化桌面端扫码弹窗", "body": "调整弹窗样式", "flow": "build"})
            confirm(db, [{"id": tid_pv, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 180, tid_pv))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_pv, "代码已改完，但 iPhone 推送弹窗仍待真机实测。", "", stamp - 180))

            # 6. Explicit user request -> strict todo/verify with «要求验收»
            tid_exp = create_candidate(db, {"line": "personal", "title": "调整 Bot 头像圆角", "body": "改完先停在待验收，等我验收", "flow": "build"})
            confirm(db, [{"id": tid_exp, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 240, tid_exp))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_exp, "头像圆角已调整。", "", stamp - 240))

            ws = sp.build_workspace(db, line="personal", tab="todo", sync=True)
            self.assertEqual(ws["counts"]["todo_verify"], 3)
            self.assertEqual(ws["counts"]["todo_recent_done"], 2)
            self.assertEqual(ws["counts"]["todo_recent_done_unread"], 2)
            # Crucial: recent_done does NOT inflate actionable todo count!
            self.assertEqual(ws["counts"]["todo"], 3)
            self.assertEqual(ws["counts"]["archived"], 1)

            snap = bot_hub.snapshot_summary(db)
            self.assertEqual(snap["counts"]["todo"], 3)
            self.assertEqual(snap["counts"]["todo_verify"], 3)
            self.assertEqual(snap["counts"]["todo_recent_done"], 2)

            verify_by_fp = {m["source_fingerprint"]: m for m in ws["matters"] if m["sub_bucket"] == "verify"}
            self.assertEqual(verify_by_fp[f"task:{tid_hr}"]["one_line_meta"], "高风险")
            self.assertEqual(verify_by_fp[f"task:{tid_pv}"]["one_line_meta"], "待核验")
            self.assertEqual(verify_by_fp[f"task:{tid_exp}"]["one_line_meta"], "要求验收")

            rd_by_fp = {m["source_fingerprint"]: m for m in ws["matters"] if m["sub_bucket"] == "recent_done"}
            self.assertEqual(rd_by_fp[f"task:{tid_qa}"]["verify_source"], "direct_qa")
            self.assertEqual(rd_by_fp[f"task:{tid_qa}"]["verify_label"], "问答直出")
            self.assertFalse(rd_by_fp[f"task:{tid_qa}"]["is_seen"])
            self.assertEqual(rd_by_fp[f"task:{tid_fresh}"]["verify_source"], "implicit_pass")
            self.assertFalse(rd_by_fp[f"task:{tid_fresh}"]["is_seen"])

            arch_by_fp = {m["source_fingerprint"]: m for m in ws["archived_matters"]}
            self.assertEqual(arch_by_fp[f"task:{tid_aged}"]["verify_source"], "implicit_pass")
            self.assertEqual(arch_by_fp[f"task:{tid_aged}"]["verify_label"], "默许通过")

            # Opening a recent_done matter in Bot consumes its unread reminder (`is_seen=True`) WITHOUT evicting it from recent_done
            fresh_mat = rd_by_fp[f"task:{tid_fresh}"]
            det_fresh = sp.get_matter_detail(db, fresh_mat["id"])
            self.assertTrue(det_fresh["matter"]["is_seen"])
            ws_after_view = sp.build_workspace(db, line="personal", tab="todo", sync=True)
            self.assertEqual(ws_after_view["counts"]["todo_recent_done"], 2)
            self.assertEqual(ws_after_view["counts"]["todo_recent_done_unread"], 1)
            self.assertEqual(ws_after_view["counts"]["archived"], 1)
            fresh_after_view = next(m for m in ws_after_view["matters"] if m["id"] == fresh_mat["id"])
            self.assertTrue(fresh_after_view["is_seen"])

            # Explicit single-item archive moves it into archived_matters with 默许通过
            sp.execute_matter_action(db, fresh_mat["id"], {"action": "archive", "revision": fresh_after_view["revision"]})
            ws_after_arch = sp.build_workspace(db, line="personal", tab="todo", sync=True)
            self.assertEqual(ws_after_arch["counts"]["todo_recent_done"], 1)
            self.assertEqual(ws_after_arch["counts"]["archived"], 2)
            fresh_arch = next(m for m in ws_after_arch["archived_matters"] if m["id"] == fresh_mat["id"])
            self.assertEqual(fresh_arch["verify_source"], "implicit_pass")

            # Pinning an archived item back via reopen_verify locks it in todo/verify even across re-syncs
            sp.execute_matter_action(db, fresh_arch["id"], {"action": "reopen_verify", "revision": fresh_arch["revision"]})
            ws_pinned = sp.build_workspace(db, line="personal", tab="todo", sync=True)
            self.assertEqual(ws_pinned["counts"]["todo_verify"], 4)

            # Switching verify_policy to Tier B drops high-risk task out of strict verify into recent_done (alongside tid_qa)
            bot_hub.update_config(db, {"verify_policy": {"mode": "tier_b", "auto_archive_hours": 4}})
            ws_b = sp.build_workspace(db, line="personal", tab="todo", sync=True)
            self.assertEqual(ws_b["counts"]["todo_verify"], 3)
            self.assertEqual(ws_b["counts"]["todo_recent_done"], 2)
            self.assertEqual(ws_b["config"]["verify_policy"]["mode"], "tier_b")
            self.assertEqual(ws_b["config"]["verify_policy"]["auto_archive_hours"], 4)

            # Batch sweeping recent_done archives all items while preserving per-item provenance (direct_qa vs implicit_pass)
            sweep_res = sp.ack_all_verify_matters(db, line="personal", scope="recent_done")
            self.assertEqual(sweep_res["acked"], 2)
            self.assertEqual(sweep_res["verify_source"], "implicit_pass")
            ws_b2 = sp.build_workspace(db, line="personal", tab="todo", sync=True)
            self.assertEqual(ws_b2["counts"]["todo_recent_done"], 0)
            arch2_by_fp = {m["source_fingerprint"]: m for m in ws_b2["archived_matters"]}
            self.assertEqual(arch2_by_fp[f"task:{tid_qa}"]["verify_source"], "direct_qa")
            self.assertEqual(arch2_by_fp[f"task:{tid_hr}"]["verify_source"], "implicit_pass")

            # Quota cap test: creating 22 fresh routine completed tasks keeps newest 20 in recent_done and overflows oldest 2 to archived
            overflow_ids: list[str] = []
            for idx in range(22):
                tid_ov = create_candidate(db, {"line": "personal", "title": f"微调近期完成缓冲项 {idx}", "body": "局部样式微调", "flow": "build"})
                confirm(db, [{"id": tid_ov, "version": 1}])
                t_ts = stamp - (220 - idx * 5)
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (t_ts, tid_ov))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (tid_ov, f"已完成第 {idx} 项。", "", t_ts))
                overflow_ids.append(tid_ov)
            ws_cap = sp.build_workspace(db, line="personal", tab="todo", sync=True)
            self.assertEqual(ws_cap["counts"]["todo_recent_done"], 20)
            rd_fps_cap = {m["source_fingerprint"] for m in ws_cap["matters"] if m["sub_bucket"] == "recent_done"}
            self.assertNotIn(f"task:{overflow_ids[0]}", rd_fps_cap)
            self.assertNotIn(f"task:{overflow_ids[1]}", rd_fps_cap)
            self.assertIn(f"task:{overflow_ids[2]}", rd_fps_cap)
            self.assertIn(f"task:{overflow_ids[-1]}", rd_fps_cap)

    def test_tracking_dedup_followup_bucket_and_line_reassignment_sync(self):
        from workbench import line_routing

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作'), ('vmeg', 'VMEG')")
                ts = now()
                # 1. Running task with a dedicated matter thread (reproduces smart-scheduling twin card)
                tid = create_candidate(
                    db,
                    {"line": "personal", "title": "智能调度策略排查与改造", "body": "排查任务分配前项目归属路由策略"},
                    "手动",
                    "seed-smart-routing-1",
                )
                confirm(db, [{"id": tid, "version": 1}])
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts, tid))
                sp.sync_matters_from_sources(db, store_root=store.root)
                task_mat = ss.find_matter_by_link(db, "task", tid)
                self.assertIsNotNone(task_mat)
                mat_thread = sp.ensure_matter_thread(db, task_mat, store_root=store.root)
                mat_tid = mat_thread["id"]

                # Seed a task-level work_track + item (to test line reassignment cascade)
                task_trk = work_tracks.enable_track(
                    db,
                    {
                        "entity_kind": "task",
                        "entity_id": tid,
                        "track_state": "active",
                        "progress_summary": "正在分析项目路由",
                        "auto_prefill": False,
                    },
                )["track"]
                work_tracks.upsert_track_item(db, {"track_id": task_trk["id"], "title": "补齐项目路由单测"})

                # Simulate a pre-existing leaked auto thread track on the matter's own thread + duplicate matter card
                leaked_mat_trk_id = "trk_leaked_matter_th"
                db.execute(
                    """INSERT INTO work_tracks(
                         id, entity_kind, entity_id, line, track_state, progress_summary, next_action,
                         summary_source, summary_turn_ref, anchors_json, parent_track_id, snooze_until,
                         origin, user_override, override_turn_ref, confidence, auto_reason, last_extracted_at,
                         revision, created, updated, closed_at
                       ) VALUES(?,'thread',?,'personal','active','多轮推进中','','distill',1,'[]','',0,'auto',0,0,70,'多轮持续沟通（第 3 轮，尚未收尾）',?,1,?,?,0)""",
                    (leaked_mat_trk_id, mat_tid, ts, ts, ts),
                )
                ss.upsert_matter(
                    db,
                    line="personal",
                    bucket="tracking",
                    sub_bucket="running",
                    title="智能调度策略排查与改造",
                    one_line_meta="追踪中",
                    source_fingerprint=f"track:{leaked_mat_trk_id}",
                )

                # 2. Veeco Bot global main thread: auto_sync must skip it, and pre-existing leaked track must self-heal
                bot_th = bot_hub.ensure_bot_thread(db, store_root=store.root)
                bot_tid = bot_th["id"]
                self.assertEqual(
                    work_tracks.auto_sync_entity(db, "thread", bot_tid, store_root=store.root, respect_cutoff=False)["action"],
                    "skip_internal_thread",
                )
                leaked_bot_trk_id = "trk_leaked_veeco_bot"
                db.execute(
                    """INSERT INTO work_tracks(
                         id, entity_kind, entity_id, line, track_state, progress_summary, next_action,
                         summary_source, summary_turn_ref, anchors_json, parent_track_id, snooze_until,
                         origin, user_override, override_turn_ref, confidence, auto_reason, last_extracted_at,
                         revision, created, updated, closed_at
                       ) VALUES(?,'thread',?,'','active','主会话消息','','distill',12,'[]','',0,'auto',0,0,70,'多轮持续沟通（第 12 轮，尚未收尾）',?,1,?,?,0)""",
                    (leaked_bot_trk_id, bot_tid, ts, ts, ts),
                )
                ss.upsert_matter(
                    db,
                    line="",
                    bucket="tracking",
                    sub_bucket="running",
                    title="Veeco Bot",
                    one_line_meta="追踪中",
                    source_fingerprint=f"track:{leaked_bot_trk_id}",
                )

                # 3. Genuine standalone user threads (active, hold, waiting_ext) -> separated from Agent 执行中
                th_active = agent_core.create_thread(db, line="vmeg", title="墨西哥站大促复盘讨论", include_briefing=False)["id"]
                th_hold = agent_core.create_thread(db, line="vmeg", title="Q4 定价策略暂缓项", include_briefing=False)["id"]
                th_ext = agent_core.create_thread(db, line="vmeg", title="等法务回传隐私协议", include_briefing=False)["id"]
                trk_active = work_tracks.enable_track(
                    db, {"entity_kind": "thread", "entity_id": th_active, "track_state": "active", "auto_prefill": False}
                )["track"]
                work_tracks.enable_track(
                    db, {"entity_kind": "thread", "entity_id": th_hold, "track_state": "hold", "auto_prefill": False}
                )
                work_tracks.enable_track(
                    db, {"entity_kind": "thread", "entity_id": th_ext, "track_state": "waiting_ext", "auto_prefill": False}
                )

                ws = sp.build_workspace(db, line="", tab="tracking", sync=True)
                grp_by_id = {g["id"]: g for g in ws["groups"]}
                self.assertEqual([g["id"] for g in ws["groups"]], ["blocked", "running", "followup", "waiting_ext"])
                self.assertEqual(grp_by_id["running"]["label"], "执行中")
                self.assertEqual(grp_by_id["followup"]["label"], "未竟追踪")

                # Agent 执行中 contains ONLY the genuine running task (no duplicates, no Veeco Bot, no passive tracks)
                self.assertEqual(ws["counts"]["tracking_running"], 1)
                self.assertEqual([m["source_fingerprint"] for m in grp_by_id["running"]["items"]], [f"task:{tid}"])

                # 未竟追踪 contains active + hold standalone threads; 等外部回复 contains waiting_ext (fixes waiting_other typo)
                self.assertEqual(ws["counts"]["tracking_followup"], 2)
                self.assertEqual(ws["counts"]["tracking_waiting_ext"], 1)
                hold_mat = next(m for m in grp_by_id["followup"]["items"] if "暂缓" in m["title"])
                self.assertEqual(hold_mat["one_line_meta"], "暂缓")

                # Both leaked auto tracks self-healed to done and their duplicate/ghost matters were archived
                for leaked_id in (leaked_mat_trk_id, leaked_bot_trk_id):
                    tr_row = db.execute("SELECT track_state FROM work_tracks WHERE id=?", (leaked_id,)).fetchone()
                    self.assertEqual(tr_row["track_state"], "done")
                    m_row = db.execute("SELECT bucket FROM bot_matters WHERE source_fingerprint=?", (f"track:{leaked_id}",)).fetchone()
                    self.assertEqual(m_row["bucket"], "archived")

                # 4. Clicking 'accept' (标记完结) on a followup track matter closes work_tracks.track_state='done'
                active_mat = next(m for m in grp_by_id["followup"]["items"] if m["source_fingerprint"] == f"track:{trk_active['id']}")
                sp.execute_matter_action(db, active_mat["id"], {"action": "accept", "revision": active_mat["revision"]})
                tr_closed = db.execute("SELECT track_state, closed_at FROM work_tracks WHERE id=?", (trk_active["id"],)).fetchone()
                self.assertEqual(tr_closed["track_state"], "done")
                self.assertGreater(int(tr_closed["closed_at"] or 0), 0)

                # 5. Smart scheduling line reassignment cascades cleanly to work_tracks, work_track_items, matter & thread
                re_res = line_routing.reassign_task_line(db, tid, "vmeg", record_learning=False)
                self.assertTrue(re_res["changed"])
                self.assertEqual(
                    db.execute("SELECT line FROM work_tracks WHERE id=?", (task_trk["id"],)).fetchone()["line"],
                    "vmeg",
                )
                self.assertEqual(
                    db.execute("SELECT line FROM work_track_items WHERE track_id=?", (task_trk["id"],)).fetchone()["line"],
                    "vmeg",
                )
                self.assertEqual(
                    db.execute("SELECT line FROM bot_matters WHERE id=?", (task_mat["id"],)).fetchone()["line"],
                    "vmeg",
                )
                self.assertEqual(
                    db.execute("SELECT line FROM agent_threads WHERE id=?", (mat_tid,)).fetchone()["line"],
                    "vmeg",
                )
                # Global Veeco Bot main thread must stay unscoped (line='')
                self.assertEqual(
                    db.execute("SELECT line FROM agent_threads WHERE id=?", (bot_tid,)).fetchone()["line"],
                    "",
                )
                # Workspace payload exposes line_routing metadata on the task matter
                ws_after = sp.build_workspace(db, line="vmeg", tab="tracking", sync=True)
                reassigned_mat = next(m for m in ws_after["matters"] if m["source_fingerprint"] == f"task:{tid}")
                self.assertEqual(reassigned_mat["line"], "vmeg")
                self.assertEqual(reassigned_mat["line_routing"]["line"], "vmeg")
                self.assertEqual(reassigned_mat["line_routing"]["reassigned_from"], "personal")

    def test_ignore_with_note_snooze_persistence_and_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            t0 = now()
            with store.tx() as db:
                # Seed 3 Feishu human message items in two separate DM chats
                db.execute(
                    """INSERT INTO feishu_proxy_items(
                        id, chat_id, chat_name, chat_type, target_line_id, item_kind, status,
                        summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        "fp_ign_1", "oc_dm_zhou", "周夕航", "p2p", "personal", "reply_draft", "pending",
                        "你说的垂类优化是指的啥垂类", "收到，我看下具体情况后回复你。", "你说的垂类优化是指的啥垂类",
                        "{}", "[]", t0 - 120, t0 - 60,
                    ),
                )
                db.execute(
                    """INSERT INTO feishu_proxy_items(
                        id, chat_id, chat_name, chat_type, target_line_id, item_kind, status,
                        summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        "fp_ign_2", "oc_dm_nancy", "Nancy", "p2p", "personal", "reply_draft", "pending",
                        "我这边应该OK，看看有几个页面可以先上dev测", "好的，我马上确认一下。", "我这边应该OK",
                        "{}", "[]", t0 - 100, t0 - 30,
                    ),
                )
                sp.sync_matters_from_sources(db, store_root=store.root)
                active = ss.list_matters(db, line="personal", include_archived=False)
                zhou = next(m for m in active if "周夕航" in m["title"])
                nancy = next(m for m in active if "Nancy" in m["title"])

                # Both human Feishu matters expose refined send_feishu + assign_research + mark_done + snooze + ignore actions
                act_ids = [a["id"] for a in zhou["actions"]]
                self.assertEqual(act_ids, ["send_feishu", "assign_research", "mark_done", "snooze", "ignore"])
                self.assertEqual(zhou["actions"][0]["label"], "发送回复")
                self.assertEqual(zhou["actions"][2]["label"], "已完成")
                self.assertTrue(zhou["actions"][-1].get("supports_note"))

                # 1. Snooze stays in info/digest across re-sync (no snap-back to todo)
                sn_res = sp.execute_matter_action(db, nancy["id"], {"action": "snooze", "revision": nancy["revision"]})
                self.assertEqual(sn_res["matter"]["bucket"], "info")
                self.assertEqual(sn_res["matter"]["one_line_meta"], "已挂起")
                sp.sync_matters_from_sources(db, store_root=store.root)
                nancy_after_sync = ss.get_matter(db, nancy["id"])
                self.assertEqual(nancy_after_sync["bucket"], "info")
                self.assertEqual(nancy_after_sync["one_line_meta"], "已挂起")

                # 2. Ignore with note archives matter, dismisses underlying feishu_item, persists note & thread record
                ign_res = sp.execute_matter_action(
                    db,
                    zhou["id"],
                    {"action": "ignore", "revision": zhou["revision"], "note": "已转他人处理：已交给小王直接跟进"},
                    store_root=store.root,
                )
                self.assertEqual(ign_res["matter"]["bucket"], "archived")
                self.assertEqual(ign_res["verify_source"], sp.VERIFY_SOURCE_IGNORED)
                self.assertEqual(ign_res["dismiss_note"], "已转他人处理：已交给小王直接跟进")
                fp_row = db.execute("SELECT status FROM feishu_proxy_items WHERE id='fp_ign_1'").fetchone()
                self.assertEqual(fp_row["status"], "dismissed")

                # Re-sync must NOT resurrect dismissed matter; workspace & detail expose verify_label & dismiss_note
                ws = sp.build_workspace(db, line="personal", tab="todo", sync=True)
                self.assertFalse(any(m["id"] == zhou["id"] for m in ws["matters"]))
                arch_zhou = next(m for m in ws["archived_matters"] if m["id"] == zhou["id"])
                self.assertEqual(arch_zhou["verify_source"], "ignored")
                self.assertEqual(arch_zhou["verify_label"], "已忽略")
                self.assertEqual(arch_zhou["dismiss_note"], "已转他人处理：已交给小王直接跟进")

                # Search finds archived matter by its dismiss note
                ws_q = sp.build_workspace(db, line="personal", tab="todo", query="小王", sync=False)
                self.assertTrue(any(m["id"] == zhou["id"] for m in ws_q["search"]["items"]))

                # Detail includes dismiss_note and thread message recording the ignore reason
                det = sp.get_matter_detail(db, zhou["id"], store_root=store.root)
                self.assertEqual(det["matter"]["dismiss_note"], "已转他人处理：已交给小王直接跟进")
                self.assertTrue(
                    any("已交给小王直接跟进" in str(msg.get("content") or "") for msg in det["thread"]["messages"])
                )

                # 3. Restore returns ignored matter back to todo/decision and restores feishu_item
                rst = sp.execute_matter_action(
                    db,
                    zhou["id"],
                    {"action": "restore_matter", "revision": det["matter"]["revision"]},
                )
                self.assertEqual(rst["matter"]["bucket"], "todo")
                self.assertEqual(rst["matter"]["sub_bucket"], "decision")
                self.assertEqual(rst["matter"]["dismiss_note"], "")
                fp_row2 = db.execute("SELECT status FROM feishu_proxy_items WHERE id='fp_ign_1'").fetchone()
                self.assertEqual(fp_row2["status"], "pending")

                # 4. Mark done resolves underlying feishu_item, archives with distinct 'manual_done' («已完成») tag,
                #    persists across re-sync, and supports 1-click restore_matter back to todo/decision
                done_res = sp.execute_matter_action(
                    db,
                    zhou["id"],
                    {"action": "mark_done", "revision": rst["matter"]["revision"]},
                    store_root=store.root,
                )
                self.assertEqual(done_res["matter"]["bucket"], "archived")
                self.assertEqual(done_res["verify_source"], sp.VERIFY_SOURCE_MANUAL_DONE)
                self.assertEqual(done_res["matter"]["verify_label"], "已完成")
                fp_row3 = db.execute("SELECT status FROM feishu_proxy_items WHERE id='fp_ign_1'").fetchone()
                self.assertEqual(fp_row3["status"], "resolved")

                ws_done = sp.build_workspace(db, line="personal", tab="todo", sync=True)
                self.assertFalse(any(m["id"] == zhou["id"] for m in ws_done["matters"]))
                arch_done = next(m for m in ws_done["archived_matters"] if m["id"] == zhou["id"])
                self.assertEqual(arch_done["verify_source"], "manual_done")
                self.assertEqual(arch_done["verify_label"], "已完成")

                rst_done = sp.execute_matter_action(
                    db,
                    zhou["id"],
                    {"action": "restore_matter", "revision": arch_done["revision"]},
                )
                self.assertEqual(rst_done["matter"]["bucket"], "todo")
                self.assertEqual(rst_done["matter"]["sub_bucket"], "decision")
                self.assertEqual(rst_done["matter"]["verify_source"], "")
                fp_row4 = db.execute("SELECT status FROM feishu_proxy_items WHERE id='fp_ign_1'").fetchone()
                self.assertEqual(fp_row4["status"], "pending")

    def test_workspace_unified_all_tab_priority_order_and_sub_filter(self):
        """tab='all' merges todo + tracking in urgency order, excludes info, and supports sub filters."""
        with tempfile.TemporaryDirectory() as td:
            store = Store(td)
            with store.tx() as db:
                for sub_b, title in [
                    ("urgent", "急件报警"),
                    ("decision", "待拍板事项"),
                    ("verify", "待验收交付"),
                    ("recent_done", "近期交付项"),
                ]:
                    ss.upsert_matter(
                        db,
                        line="personal",
                        bucket="todo",
                        sub_bucket=sub_b,
                        title=title,
                        source_fingerprint=f"test:todo:{sub_b}",
                    )
                for sub_b, title in [
                    ("blocked", "卡住节点"),
                    ("running", "执行中任务"),
                    ("followup", "未竟追踪项"),
                    ("waiting_ext", "等外部回复项"),
                ]:
                    ss.upsert_matter(
                        db,
                        line="personal",
                        bucket="tracking",
                        sub_bucket=sub_b,
                        title=title,
                        source_fingerprint=f"test:tracking:{sub_b}",
                    )
                ss.upsert_matter(
                    db,
                    line="personal",
                    bucket="info",
                    sub_bucket="digest",
                    title="低优先信息摘要",
                    source_fingerprint="test:info:digest",
                )

                ws_all = sp.build_workspace(db, line="personal", tab="all", sync=False)
                self.assertEqual(ws_all["tab"], "all")
                self.assertEqual(ws_all["counts"]["todo"], 3)
                self.assertEqual(ws_all["counts"]["tracking"], 4)
                self.assertEqual(ws_all["counts"]["all"], 7)
                self.assertEqual(ws_all["counts"]["info"], 1)
                grp_ids = [g["id"] for g in ws_all["groups"]]
                self.assertEqual(
                    grp_ids,
                    ["urgent", "blocked", "decision", "verify", "running", "followup", "waiting_ext", "recent_done"],
                )
                all_titles = [m["title"] for m in ws_all["matters"]]
                self.assertNotIn("低优先信息摘要", all_titles)
                self.assertEqual(all_titles[:4], ["急件报警", "卡住节点", "待拍板事项", "待验收交付"])

                # Sub-filter on tab='all' narrows cleanly
                ws_sub = sp.build_workspace(db, line="personal", tab="all", sub="blocked", sync=False)
                non_empty = [g["id"] for g in ws_sub["groups"] if g["items"]]
                self.assertEqual(non_empty, ["blocked"])
                self.assertEqual([m["title"] for m in ws_sub["matters"]], ["卡住节点"])

                # Info tab (Inbox) remains isolated
                ws_info = sp.build_workspace(db, line="personal", tab="info", sync=False)
                self.assertEqual([m["title"] for m in ws_info["matters"]], ["低优先信息摘要"])

    def test_preview_title_hydrates_truncated_task_without_overriding_manual_rename(self):
        long_prompt = (
            "1. 这个本地backup内容不要，直接删掉；2. 这里的自动检测不要勾选，"
            "必须要让用户选一个或者多个语言，对了，api支持传入多个语言吗？如果不支持的话就只让用户选一个语言"
        )
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                ts = now()
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                tid1 = create_candidate(
                    db,
                    {"line": "vmeg", "title": long_prompt[:80], "body": long_prompt},
                    "手动",
                    "seed-preview-title-1",
                )
                confirm(db, [{"id": tid1, "version": 1}])
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts, tid1))

                tid2 = create_candidate(
                    db,
                    {"line": "vmeg", "title": long_prompt[:80], "body": long_prompt},
                    "手动",
                    "seed-preview-title-2",
                )
                confirm(db, [{"id": tid2, "version": 1}])
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts, tid2))

                sp.sync_matters_from_sources(db)
                # Manually rename second matter so preview_title must NOT override user's custom title
                db.execute(
                    "UPDATE bot_matters SET title=? WHERE source_fingerprint=?",
                    ("自定义短标题…", f"task:{tid2}"),
                )
                ws = sp.build_workspace(db, line="vmeg", tab="all", sync=False)
                by_fp = {m.get("source_fingerprint"): m for m in ws["matters"]}
                m1 = by_fp.get(f"task:{tid1}")
                m2 = by_fp.get(f"task:{tid2}")
                self.assertIsNotNone(m1)
                self.assertTrue(m1["title"].endswith("…"))
                self.assertIn("如果不支持的话就只让用户选一个语言", m1.get("preview_title", ""))
                self.assertGreater(len(m1["preview_title"]), len(m1["title"]))
                self.assertIsNotNone(m2)
                self.assertFalse(m2.get("preview_title"))

    def test_control_node_pause_cancels_process_and_syncs_task_paused(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                tid = create_candidate(
                    db,
                    {"line": "vmeg", "title": "多阶段节点暂停一致性测试", "body": "验证节点暂停与任务停止对齐", "flow": "build"},
                    "手动",
                    "seed-node-pause-sync",
                )
                confirm(db, [{"id": tid, "version": 1}])
                db.execute(
                    "UPDATE tasks SET status='running', lease='worker-1', expires=?, tries=1, updated=? WHERE id=?",
                    (now() + 300, now(), tid),
                )
                mat = ss.upsert_matter(
                    db,
                    line="vmeg",
                    bucket="tracking",
                    sub_bucket="running",
                    title="多阶段节点暂停一致性测试",
                )
                ss.link_source_to_matter(db, mat["id"], "task", tid)
                sg.upsert_matter_graph(
                    db,
                    mat["id"],
                    nodes=[
                        {"id": "n_dev", "stage_idx": 0, "stage_label": "01 研发与实现", "slug": "研发与实现", "title": "研发与实现", "status": "running", "linked_task_id": tid},
                        {"id": "n_ver", "stage_idx": 1, "stage_label": "02 独立验收", "slug": "独立验收", "title": "独立验收", "status": "waiting"},
                    ],
                    edges=[{"src_node_id": "n_dev", "dst_node_id": "n_ver", "edge_kind": "depends_on"}],
                    replace=True,
                )
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("pause-sync"), now() + 3600))

            cancelled: list[str] = []
            with patch("workbench.server.cancel_task_process", side_effect=lambda x: cancelled.append(x)):
                srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
                t = threading.Thread(target=srv.serve_forever, daemon=True)
                t.start()
                try:
                    base = f"http://127.0.0.1:{srv.server_address[1]}"
                    req = Request(
                        f"{base}/api/pair",
                        data=json.dumps({"code": "pause-sync", "device": "test"}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urlopen(req, timeout=10) as resp:
                        cookie = (resp.headers.get("Set-Cookie") or "").split(";", 1)[0]
                    st, ctrl = _http_json(
                        f"{base}/api/bot/matters/{mat['id']}/nodes/n_dev/control",
                        method="POST",
                        payload={"op": "pause"},
                        headers={"Cookie": cookie},
                    )
                    self.assertEqual(st, 200)
                    self.assertEqual(ctrl["node"]["status"], "paused")
                finally:
                    srv.shutdown()
                    srv.server_close()

            self.assertEqual(cancelled, [tid])
            with store.read() as db:
                trow = db.execute("SELECT status, lease, expires, tries, reason FROM tasks WHERE id=?", (tid,)).fetchone()
                self.assertEqual(trow["status"], "paused")
                self.assertEqual(trow["lease"], "")
                self.assertEqual(int(trow["expires"] or 0), 0)
                self.assertEqual(int(trow["tries"] or 0), 0)
                self.assertTrue(trow["reason"])

    def test_stoptask_syncs_auto_projected_dag_node_paused_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                tid = create_candidate(
                    db,
                    {"line": "vmeg", "title": "底部停止同步DAG暂停标签", "body": "验证 stoptask 后节点状态与进度标签为已暂停", "flow": "build"},
                    "手动",
                    "seed-stoptask-dag-paused",
                )
                confirm(db, [{"id": tid, "version": 1}])
                db.execute(
                    "UPDATE tasks SET status='paused', reason='已手动停止', lease='', expires=0, tries=0, updated=? WHERE id=?",
                    (now(), tid),
                )
                mat = ss.upsert_matter(
                    db,
                    line="vmeg",
                    bucket="tracking",
                    sub_bucket="running",
                    title="底部停止同步DAG暂停标签",
                )
                ss.link_source_to_matter(db, mat["id"], "task", tid)
                graph = sg.get_graph(db, mat["id"], sync_external=True)
            nodes = graph.get("nodes") or []
            self.assertGreaterEqual(len(nodes), 2)
            self.assertEqual(nodes[0]["status"], "paused")
            self.assertEqual(nodes[0]["progress_text"], "已暂停")

            # Resuming the task via embedded composer must clear the paused state on auto-projected nodes
            with store.tx() as db:
                db.execute(
                    "UPDATE tasks SET status='running', reason='', updated=? WHERE id=?",
                    (now(), tid),
                )
                resumed_graph = sg.get_graph(db, mat["id"], sync_external=True)
            resumed_nodes = resumed_graph.get("nodes") or []
            self.assertEqual(resumed_nodes[0]["status"], "running")
            self.assertNotEqual(resumed_nodes[0]["progress_text"], "已暂停")

    def test_recent_completed_history_backfills_per_line_and_excludes_pure_chats(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            stamp = now()
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-core', 'vmeg-core')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")

                # Older (>24h) completed tasks on vmeg-core (one direct_qa, one routine implicit, one strict high-risk, one pre-acked)
                t_old_qa = create_candidate(db, {"line": "vmeg-core", "title": "老问答：国旗资源在哪里", "body": "请问国旗图标放哪", "flow": "quick"})
                confirm(db, [{"id": t_old_qa, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 48 * 3600, t_old_qa))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_old_qa, "位于 public/flags 目录。", "", stamp - 48 * 3600))

                t_old_impl = create_candidate(db, {"line": "vmeg-core", "title": "白名单配置调整", "body": "给韩国用户配置年包白名单", "flow": "build"})
                confirm(db, [{"id": t_old_impl, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 72 * 3600, t_old_impl))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_old_impl, "已完成白名单配置。", "", stamp - 72 * 3600))

                t_old_hr = create_candidate(db, {"line": "vmeg-core", "title": "旧版正式上线发布", "body": "发布生产环境", "flow": "build"})
                confirm(db, [{"id": t_old_hr, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 96 * 3600, t_old_hr))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_old_hr, "已完成生产发布。", "", stamp - 96 * 3600))

                t_acked = create_candidate(db, {"line": "vmeg-core", "title": "主工作台已确认的历史任务", "body": "修复导出编码", "flow": "build"})
                confirm(db, [{"id": t_acked, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 30 * 3600, t_acked))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_acked, "已修复导出编码。", "", stamp - 30 * 3600))
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{t_acked}", str(stamp - 29 * 3600)))

                # Hidden/archived task must stay excluded
                t_hidden = create_candidate(db, {"line": "vmeg-core", "title": "已手动归档隐藏的任务", "body": "无需展示", "flow": "build"})
                confirm(db, [{"id": t_hidden, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 12 * 3600, t_hidden))
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"archive:task:{t_hidden}", str(stamp - 10 * 3600)))

                # Pure chat thread on vmeg-core must NOT appear in archived_matters
                agent_core.create_thread(db, line="vmeg-core", title="纯闲聊会话不应进任务历史", store_root=store.root, include_briefing=False)

                # Busy sibling line with 65 done tasks to verify per-line ranking does not crowd out vmeg-core
                for idx in range(65):
                    bt = create_candidate(db, {"line": "veeco", "title": f"veeco 迭代任务 {idx}", "body": "局部优化", "flow": "build"})
                    confirm(db, [{"id": bt, "version": 1}])
                    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 4 * 3600 - idx * 60, bt))
                    db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (bt, "已完成。", "", stamp - 4 * 3600 - idx * 60))

                ws_vmeg = sp.build_workspace(db, line="vmeg-core", tab="all", sync=True)
                ws_all = sp.build_workspace(db, line="", tab="all", sync=False)

            # Older strict high-risk task (>24h) must NOT inflate 待验收; all 4 visible vmeg-core done tasks appear in history
            self.assertEqual(ws_vmeg["counts"]["todo_verify"], 0)
            vmeg_fps = {m["source_fingerprint"] for m in ws_vmeg["archived_matters"]}
            self.assertEqual(vmeg_fps, {f"task:{t_old_qa}", f"task:{t_old_impl}", f"task:{t_old_hr}", f"task:{t_acked}"})
            self.assertNotIn(f"task:{t_hidden}", vmeg_fps)
            vmeg_titles = [m["title"] for m in ws_vmeg["archived_matters"]]
            self.assertFalse(any("纯闲聊会话" in t for t in vmeg_titles))
            # All-lines payload keeps newest 20 (<24h) in «近期完成» and overflows the remaining 40+4 items into archived_matters
            self.assertEqual(ws_all["counts"]["todo_recent_done"], 20)
            self.assertGreaterEqual(len(ws_all["archived_matters"]), 40)
            self.assertGreaterEqual(len(ws_all["archived_matters"]) + ws_all["counts"]["todo_recent_done"], 60)
            self.assertLessEqual(len(ws_all["archived_matters"]), 120)


if __name__ == "__main__":
    unittest.main()
