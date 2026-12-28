import base64
import tempfile
import unittest
from pathlib import Path

from workbench import bot_hub, collab, task_queue, uploads
from workbench.server import mutate
from workbench.store import Store, claim, confirm, create_candidate, event, finish, now, one, rows, task_phases

_PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


class SilentAutoMergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")
        self.proj_dir = self.root / "vmeg-core"
        self.proj_dir.mkdir(parents=True, exist_ok=True)

    def _seed_running_live_translation(self, db, *, line_id: str = "vmeg-core") -> str:
        db.execute(
            "INSERT OR IGNORE INTO lines(id,name,share,learn) VALUES(?,?,0,1)",
            (line_id, line_id),
        )
        mutate(
            db,
            "/api/line/context",
            {"line": line_id, "root_path": str(self.proj_dir), "git_mode": "direct"},
        )
        tid = create_candidate(
            db,
            {
                "line": line_id,
                "title": "live translation",
                "body": "优化 live translation 下拉别把容器高度撑开",
                "flow": "build",
                "agent": "codex",
                "reviewer": "codex",
            },
            external="seed-live-translation",
        )
        confirm(db, [{"id": tid, "version": 1}])
        db.execute(
            "UPDATE tasks SET status='running',stage=1,lease='L-LIVE',expires=?,updated=? WHERE id=?",
            (now() + 300, now(), tid),
        )
        collab.upsert_context_card(db, tid, live_summary="正在调整 LiveMicrophoneSelect.vue 下拉高度")
        db.execute(
            "UPDATE task_context_cards SET touched_files_json=? WHERE task=?",
            ('["LiveMicrophoneSelect.vue","LiveSelect.vue"]', tid),
        )
        return tid

    def test_running_task_silent_merge_queues_with_attachments_idempotent_and_continues_on_finish(self):
        with self.store.tx() as db:
            running_id = self._seed_running_live_translation(db)
            img = uploads.save_upload_bytes(db, self.store.root, "vmeg-core", _PNG_1X1, "theme_diff.png")

            payload = {
                "line": "vmeg-core",
                "title": "live translation 把麦克风下拉的主题色统一改成 #7b4dff",
                "body": "live translation 把麦克风下拉的主题色统一改成 #7b4dff\n\n---\n当前聚焦上下文：不相关事项",
                "flow": "auto",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "attachments": [img["id"]],
                "collab_strategy": "auto",
                "request_id": "req-silent-merge-1",
            }
            res = mutate(db, "/api/candidate/run", payload)
            self.assertEqual(res["id"], running_id)
            self.assertTrue(res["merged"])
            self.assertTrue(res["auto_merged"])
            self.assertEqual(res["mode"], "queued")
            self.assertEqual(res["queue_size"], 1)
            self.assertEqual(res["target_title"], "live translation")

            # Idempotent retry with same request_id must NOT duplicate queued item
            res_retry = mutate(db, "/api/candidate/run", payload)
            self.assertEqual(res_retry["id"], running_id)
            q_items = task_queue.list_queue(db, running_id)
            self.assertEqual(len(q_items), 1)
            self.assertEqual(q_items[0]["attachment_ids"], [img["id"]])
            self.assertNotIn("当前聚焦上下文", q_items[0]["text"])

            # Finish final stage -> pops queue and starts Round 2 via continue_task with attachment!
            phases_row = db.execute("SELECT value FROM meta WHERE key=?", ("task_phases:" + running_id,)).fetchone()
            import json
            phases = json.loads(phases_row["value"]) if phases_row else ["调研", "设计", "研发", "测试与验收"]
            last_stage = len(phases) - 1
            db.execute(
                "INSERT OR REPLACE INTO steps VALUES(?,?,?,?,?)",
                (running_id, max(0, last_stage - 1), "第一轮下拉高度已修复", "codex", now()),
            )
            db.execute(
                "UPDATE tasks SET status='running',stage=?,lease='L-LAST',expires=? WHERE id=?",
                (last_stage, now() + 300, running_id),
            )
            finish(
                db,
                {
                    "id": running_id,
                    "line": "vmeg-core",
                    "flow": "build",
                    "stage": last_stage,
                    "runner": "codex",
                    "lease": "L-LAST",
                },
                {"pass": True, "output": "第 1 轮验收通过"},
            )
            t_after = one(db, "SELECT status, stage FROM tasks WHERE id=?", (running_id,))
            self.assertEqual(t_after["status"], "queued")
            self.assertEqual(task_queue.list_queue(db, running_id), [])
            turns = rows(db, "SELECT body FROM events WHERE task=? AND kind='turn_user' ORDER BY id ASC", (running_id,))
            self.assertEqual(len(turns), 2)
            r2 = json.loads(turns[-1]["body"])
            self.assertIn("#7b4dff", r2["prompt"])
            self.assertTrue(any(a["id"] == img["id"] for a in (r2.get("attachments") or [])))

    def test_readonly_acceptance_question_runs_independently_with_context_ref(self):
        with self.store.tx() as db:
            running_id = self._seed_running_live_translation(db)
            img = uploads.save_upload_bytes(db, self.store.root, "vmeg-core", _PNG_1X1, "check_color.png")

            res = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "vmeg-core live translation 这里的主题色是不是不一样？",
                    "body": "vmeg-core live translation 这里的主题色是不是不一样？",
                    "flow": "auto",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                    "attachments": [img["id"]],
                    "collab_strategy": "auto",
                    "request_id": "req-readonly-q-1",
                },
            )
            self.assertNotEqual(res["id"], running_id)
            self.assertFalse(res.get("merged"))
            self.assertEqual(res.get("linked_peer_id"), running_id)
            t_new = one(db, "SELECT status FROM tasks WHERE id=?", (res["id"],))
            self.assertEqual(t_new["status"], "queued")
            links = collab.task_links_for(db, res["id"])
            self.assertTrue(any(l["peer_id"] == running_id and l["kind"] == "context_ref" for l in links))
            self.assertEqual(task_queue.list_queue(db, running_id), [])

    def test_unrelated_screenshot_requests_can_be_claimed_while_original_build_runs(self):
        with self.store.tx() as db:
            line = "veeco"
            db.execute("INSERT INTO lines(id,name,share,learn) VALUES(?,?,0,1)", (line, line))
            mutate(db, "/api/line/context", {"line": line, "root_path": str(self.proj_dir), "git_mode": "direct"})
            original = "这里有两个问题：1. 我从邮箱里接收到了系统报错以后派agent排查，但是看起来好像在查veeco的问题，明明是vmeg的啊？2. 下面这里模型的展示不太对呢？"
            payload = {"line": line, "flow": "build", "agent": "codex", "reviewer": "antigravity", "collab_strategy": "auto"}
            host = mutate(db, "/api/candidate/run", {**payload, "title": original, "body": original, "request_id": "email-model"})["id"]
            self.assertEqual(claim(db, {"codex","antigravity"}, line=line)["id"], host)
            db.execute("UPDATE tasks SET stage=2 WHERE id=?", (host,))
            requests = [
                "这里可以不要滚动条吗，看着也没超出啊",
                "所以这个个人目标是已经做完了？？？你要不好好想一下这里应该怎么实现？？",
            ]
            expected = {}
            for index, prompt in enumerate(requests):
                attachment_ids = []
                if index == 0:
                    img = uploads.save_upload_bytes(db, self.store.root, line, _PNG_1X1, "goal-card.png")
                    attachment_ids.append(img["id"])
                incoming = {**payload, "title": prompt, "body": prompt, "attachments": attachment_ids, "request_id": f"goal-{index}"}
                result = mutate(db, "/api/candidate/run", incoming)
                self.assertFalse(result.get("merged"), prompt)
                self.assertFalse(result.get("sequenced"), prompt)
                self.assertEqual(mutate(db, "/api/candidate/run", incoming)["id"], result["id"])
                expected[result["id"]] = attachment_ids
            self.assertEqual(len({host, *expected}), 3)
            self.assertEqual(task_queue.list_queue(db, host), [])
            jobs = [claim(db, {"codex","antigravity"}, line=line) for _ in requests]
            self.assertEqual({job["id"] for job in jobs}, set(expected))
            for job in jobs:
                self.assertEqual([a["id"] for a in job["attachments"]], expected[job["id"]])
            leases = rows(db, "SELECT lease FROM tasks WHERE line=? AND status='running'", (line,))
            self.assertEqual(len({r["lease"] for r in leases}), 3)

            for first_stage in jobs:
                job = first_stage
                phases = task_phases(db, job["id"], job["flow"])
                for stage in range(len(phases)):
                    if stage:
                        job = claim(db, {"codex","antigravity"}, line=line)
                    self.assertEqual((job["id"], job["stage"]), (first_stage["id"], stage))
                    self.assertEqual(job["runner"], "antigravity" if stage == len(phases)-1 else "codex")
                    finish(db, job, {"output": "回放阶段通过", "pass": True})
                self.assertEqual(one(db, "SELECT status FROM tasks WHERE id=?", (job["id"],))["status"], "done")
                self.assertEqual(one(db, "SELECT status FROM tasks WHERE id=?", (host,))["status"], "running")

    def test_planning_task_and_related_disjoint_file_can_run_in_parallel(self):
        with self.store.tx() as db:
            host = self._seed_running_live_translation(db)
            db.execute("UPDATE tasks SET stage=0 WHERE id=?", (host,))
            plan = collab.decide_silent_routing(
                db, "vmeg-core", "live translation 修改 SubtitlePanel.vue", "live translation 修改 SubtitlePanel.vue", flow="build",
            )
            self.assertEqual(plan.get("integration_mode"), "parallel_branch")
            self.assertEqual(plan["target"]["id"], host)
            self.assertEqual(plan["preview"]["decision"], "parallel_shared")

    def test_single_active_build_does_not_absorb_unanchored_ui_or_unrelated_work(self):
        with self.store.tx() as db:
            running_id = self._seed_running_live_translation(db)
            img = uploads.save_upload_bytes(db, self.store.root, "vmeg-core", _PNG_1X1, "ui_issue.png")

            # A screenshot and casual follow-up wording do not establish a shared task.
            res_deictic = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "这里主题色不对，顺手一起改一下",
                    "body": "这里主题色不对，顺手一起改一下",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "attachments": [img["id"]],
                    "collab_strategy": "auto",
                    "request_id": "req-deictic-1",
                },
            )
            self.assertNotEqual(res_deictic["id"], running_id)
            self.assertFalse(res_deictic.get("merged"))
            self.assertEqual(task_queue.list_queue(db, running_id), [])

            # Unrelated new module in direct mode stays independent
            res_unrel = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "新增账单导出模块",
                    "body": "实现季度账单 CSV 导出接口与页面按钮",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-unrel-1",
                },
            )
            self.assertNotEqual(res_unrel["id"], running_id)
            self.assertFalse(res_unrel.get("merged"))
            self.assertEqual(one(db, "SELECT status FROM tasks WHERE id=?", (res_unrel["id"],))["status"], "queued")

            # Same-project unrelated feature using casual words ("顺手"/"这个页面") must NOT violently merge!
            res_unrel_deictic = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "顺手把设置页的账单导出按钮加一下",
                    "body": "顺手把设置页的账单导出按钮加一下",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-unrel-deictic-1",
                },
            )
            self.assertNotEqual(res_unrel_deictic["id"], running_id)
            self.assertFalse(res_unrel_deictic.get("merged"))
            self.assertFalse(res_unrel_deictic.get("sequenced"))
            self.assertEqual(one(db, "SELECT status FROM tasks WHERE id=?", (res_unrel_deictic["id"],))["status"], "queued")

            # Distinct file in same direct project with "顺手" must NOT merge either
            res_other_file = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "顺手把 footer.css 边距调一下",
                    "body": "顺手把 footer.css 边距调一下",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-other-file-1",
                },
            )
            self.assertNotEqual(res_other_file["id"], running_id)
            self.assertFalse(res_other_file.get("merged"))
            self.assertFalse(res_other_file.get("sequenced"))

    def test_distinct_feature_hitting_same_file_sequences_without_merging_and_multiround_turn_context_matches(self):
        with self.store.tx() as db:
            running_id = self._seed_running_live_translation(db)
            # Different feature hitting the same active component file -> sequence_conflict, NOT merge_into
            res_same_file = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "给 LiveSelect.vue 补无障碍键盘快捷键支持",
                    "body": "另开一个任务给 LiveSelect.vue 补无障碍键盘快捷键与 ARIA 属性支持",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-same-file-seq-1",
                },
            )
            self.assertNotEqual(res_same_file["id"], running_id)
            self.assertFalse(res_same_file.get("merged"))
            self.assertTrue(res_same_file.get("sequenced"))
            self.assertEqual(res_same_file.get("wait_for_id"), running_id)
            self.assertIn("LiveSelect.vue", res_same_file.get("conflicts") or [])
            t_seq = one(db, "SELECT status, reason FROM tasks WHERE id=?", (res_same_file["id"],))
            self.assertEqual(t_seq["status"], "waiting")
            self.assertEqual(t_seq["reason"], "dep:" + running_id)

            # Multi-round task: latest turn_user mentions a specific sub-component absent from initial body
            import json
            event(
                db,
                running_id,
                "turn_user",
                json.dumps({"round": 28, "prompt": "SubtitleBar.vue 字幕条间距调小一点"}, ensure_ascii=False),
            )
            collab.upsert_context_card(db, running_id)
            plan_r28 = collab.decide_silent_routing(
                db,
                "vmeg-core",
                "SubtitleBar.vue 字幕条字体颜色改成白色",
                "把 SubtitleBar.vue 字幕条字体颜色改成白色",
                flow="build",
            )
            self.assertEqual(plan_r28["action"], "merge_into")
            self.assertEqual(plan_r28["target"]["id"], running_id)
            self.assertGreaterEqual(plan_r28["relevance_score"], 0.52)
            self.assertGreaterEqual(plan_r28["conflict_score"], 0.55)

    def test_distinct_new_deliverable_and_cross_line_isolation_do_not_auto_merge(self):
        with self.store.tx() as db:
            running_id = self._seed_running_live_translation(db, line_id="vmeg-core")

            # Cross-line isolation: personal line must NOT merge into vmeg-core
            res_cross = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "live translation 把主题色改一下",
                    "body": "live translation 把麦克风下拉的主题色改一下",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-cross-line-1",
                },
            )
            self.assertNotEqual(res_cross["id"], running_id)
            self.assertFalse(res_cross.get("merged"))

            # Distinct new report deliverable on brief peer must NOT auto-merge
            brief_a = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "调研 transcription 前 5 页 Google 推荐词",
                    "body": "抓取 transcription 前 5 页 Google 推荐词并生成 transcription_google_top5.csv",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                external="seed-brief-a",
            )
            confirm(db, [{"id": brief_a, "version": 1}])
            db.execute("UPDATE tasks SET status='running',lease='L-BA',expires=? WHERE id=?", (now() + 300, brief_a))
            db.execute(
                "INSERT OR REPLACE INTO task_context_cards(task,line,goal,intent,entities_json,touched_files_json,findings,open_questions,status,updated) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (brief_a, "personal", "", "调研 transcription", '["transcription","rev.com"]', '["transcription_google_top5.csv"]', "已整理前5页", "", "active", now()),
            )
            res_new_doc = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "补充竞品 rev.com 定价对比",
                    "body": "基于刚才的 transcription_google_top5.csv 补充竞品 rev.com 定价对比并写 pricing_compare.md",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-new-doc-1",
                },
            )
            self.assertNotEqual(res_new_doc["id"], brief_a)
            self.assertFalse(res_new_doc.get("merged"))

    def test_auto_sequence_conflict_on_serial_repo_and_bot_light_hint_record(self):
        with self.store.tx() as db:
            lid = mutate(
                db,
                "/api/line",
                {"name": "SerialProj", "root_path": str(self.proj_dir), "git_mode": "serial"},
            )["id"]
            t1 = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": lid,
                    "title": "重构支付模块",
                    "body": "修改 payment.py 的结算逻辑",
                    "flow": "build",
                    "agent": "codex",
                    "reviewer": "codex",
                    "request_id": "ser-1",
                },
            )["id"]
            db.execute("UPDATE tasks SET status='running',lease='L-SER',expires=? WHERE id=?", (now() + 300, t1))

            res_seq = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": lid,
                    "title": "新增发票导出功能",
                    "body": "实现 invoice.py 导出接口",
                    "flow": "build",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "ser-2",
                },
            )
            self.assertFalse(res_seq.get("merged"))
            self.assertTrue(res_seq.get("sequenced"))
            self.assertEqual(res_seq.get("wait_for_id"), t1)
            t2_row = one(db, "SELECT status, reason FROM tasks WHERE id=?", (res_seq["id"],))
            self.assertEqual(t2_row["status"], "waiting")
            self.assertEqual(t2_row["reason"], "dep:" + t1)

            # Bot thread record-task light hint for silent merge & sequence
            th_merged = bot_hub.record_task_in_bot_thread(
                db,
                user_text="把主题色改统一",
                target_line=lid,
                task_id=t1,
                confirmed=True,
                merge_info={"merged": True, "mode": "queued", "queue_size": 1, "target_title": "重构支付模块"},
                store_root=self.store.root,
            )
            last_asst = [m for m in th_merged["messages"] if m["role"] == "assistant"][-1]
            self.assertIn("下一轮队列", last_asst["content"])
            self.assertTrue(any(c.get("id") == t1 and c.get("merged") for c in (last_asst.get("cards") or [])))

            th_seq = bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th_merged["id"],
                user_text="新增发票导出功能",
                target_line=lid,
                task_id=res_seq["id"],
                confirmed=True,
                sequence_info={"wait_for_id": t1, "wait_for_title": "重构支付模块"},
                store_root=self.store.root,
            )
            last_asst_seq = [m for m in th_seq["messages"] if m["role"] == "assistant"][-1]
            self.assertIn("等前面跑完就自动接上", last_asst_seq["content"])

    def test_stage_aware_co_design_mid_exec_tail_followup_and_dag_integration(self):
        from workbench import secretary_graph, secretary_prep, secretary_store

        with self.store.tx() as db:
            # 1) Planning stage (01 调研, stage=0) -> co_design into stage 1 (设计)
            tid_plan = self._seed_running_live_translation(db)
            db.execute("UPDATE tasks SET stage=0 WHERE id=?", (tid_plan,))
            res_co = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "live translation 补充暗色主题变量",
                    "body": "live translation 把麦克风下拉暗色主题 token 一起设计好",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-co-design-1",
                },
            )
            self.assertTrue(res_co["merged"])
            self.assertEqual(res_co["integration_mode"], "co_design")
            self.assertEqual(res_co["target_stage_idx"], 1)

            # Project DAG -> keeps all 4 stages AND places co_design node in stage 1 (设计)
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)
            mat = secretary_store.find_matter_by_link(db, "task", tid_plan)
            self.assertIsNotNone(mat)
            graph = secretary_graph.get_graph(db, mat["id"], sync_external=True)
            mrg_nodes = [n for n in graph["nodes"] if str(n["id"]).startswith("auto_mrg_")]
            self.assertEqual(len(mrg_nodes), 1)
            self.assertEqual(mrg_nodes[0]["stage_idx"], 1)
            self.assertEqual((mrg_nodes[0].get("collab_badge") or {}).get("mode"), "co_design")
            nd_det = secretary_graph.get_node_live_snapshot(db, mat["id"], mrg_nodes[0]["id"])
            self.assertEqual((nd_det.get("integration_meta") or {}).get("mode"), "co_design")
            self.assertIn("暗色主题", nd_det["result_summary"])

            # Finish stage 0 (调研) -> immediately consumes co_design into stage 1 (设计), NOT waiting for Round 2!
            finish(
                db,
                {"id": tid_plan, "line": "vmeg-core", "flow": "build", "stage": 0, "runner": "codex", "lease": "L-LIVE"},
                {"pass": True, "output": "调研已完成"},
            )
            self.assertEqual(task_queue.list_queue(db, tid_plan), [])
            t_after_0 = one(db, "SELECT status, stage FROM tasks WHERE id=?", (tid_plan,))
            self.assertEqual(t_after_0["stage"], 1)
            merged_list = task_queue.list_merged_items(db, tid_plan)
            self.assertEqual(merged_list[0]["status"], "running")

            # 2) Coding stage (03 研发, stage=2) -> mid_exec holds before review for 1 coding supplement pass
            db.execute("UPDATE tasks SET status='running', stage=2, lease='L-CODE', expires=? WHERE id=?", (now() + 300, tid_plan))
            res_mid = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "live translation 麦克风下拉圆角改成 10px",
                    "body": "live translation 顺便把 LiveMicrophoneSelect.vue 下拉圆角改成 10px",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-mid-exec-1",
                },
            )
            self.assertTrue(res_mid["merged"])
            self.assertEqual(res_mid["integration_mode"], "mid_exec")
            self.assertEqual(res_mid["target_stage_idx"], 2)

            # Finish stage 2 (研发) -> instead of pushing unimplemented code to review (stage 3), stays at stage 2 once!
            finish(
                db,
                {"id": tid_plan, "line": "vmeg-core", "flow": "build", "stage": 2, "runner": "codex", "lease": "L-CODE"},
                {"pass": True, "output": "初版研发完成"},
            )
            t_mid_sup = one(db, "SELECT status, stage FROM tasks WHERE id=?", (tid_plan,))
            self.assertEqual(t_mid_sup["status"], "queued")
            self.assertEqual(t_mid_sup["stage"], 2)
            mats = rows(db, "SELECT body FROM events WHERE task=? AND kind='material'", (tid_plan,))
            self.assertTrue(any("圆角改成 10px" in m["body"] for m in mats))

            # 3) Review stage (04 测试与验收, stage=3) -> tail_followup queues politely after acceptance
            db.execute("UPDATE tasks SET status='running', stage=3, lease='L-REV', expires=? WHERE id=?", (now() + 300, tid_plan))
            res_tail = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "live translation 下拉加个快捷搜索框",
                    "body": "live translation 给 LiveMicrophoneSelect.vue 下拉补一个快捷搜索框",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "req-tail-1",
                },
            )
            self.assertTrue(res_tail["merged"])
            self.assertEqual(res_tail["integration_mode"], "tail_followup")
            self.assertEqual(res_tail["target_stage_idx"], 4)

            graph_tail = secretary_graph.get_graph(db, mat["id"], sync_external=True)
            tail_nodes = [n for n in graph_tail["nodes"] if (n.get("collab_badge") or {}).get("mode") == "tail_followup"]
            self.assertEqual(len(tail_nodes), 1)
            self.assertEqual(tail_nodes[0]["stage_idx"], 4)
            self.assertIn("后续续跑", tail_nodes[0]["stage_label"])

    def test_non_conflicting_disjoint_file_spawns_parallel_branch_integrated_into_parent_matter(self):
        from workbench import secretary_graph, secretary_prep, secretary_store

        with self.store.tx() as db:
            host_id = self._seed_running_live_translation(db)
            # Host is already coding (stage=2, 研发), editing LiveMicrophoneSelect.vue & LiveSelect.vue
            db.execute("UPDATE tasks SET status='running', stage=2, lease='L-HOST', expires=? WHERE id=?", (now() + 300, host_id))

            # Incoming same-topic write task explicitly targets a DISJOINT file -> low write conflict -> parallel_branch!
            res_par = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg-core",
                    "title": "live translation 给 TranscriptExportModal.vue 加导出按钮",
                    "body": "live translation 在 TranscriptExportModal.vue 增加 SRT/TXT 导出按钮并自测验收",
                    "flow": "build",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                    "collab_strategy": "auto",
                    "request_id": "req-parallel-branch-1",
                },
            )
            self.assertNotEqual(res_par["id"], host_id)
            self.assertFalse(res_par.get("merged"))
            self.assertFalse(res_par.get("sequenced"))
            self.assertTrue(res_par.get("parallel_branch"))
            self.assertEqual(res_par.get("integration_mode"), "parallel_branch")
            self.assertEqual(res_par.get("attached_parent_id"), host_id)
            self.assertLess(float(res_par.get("conflict_score") or 0.0), 0.40)
            # Parallel branch runs independently without blocking!
            child_row = one(db, "SELECT status FROM tasks WHERE id=?", (res_par["id"],))
            self.assertEqual(child_row["status"], "queued")

            # Sync Bot workspace: child appears inside host's DAG & tree, NOT duplicated as a separate standalone matter!
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)
            ws = secretary_prep.build_workspace(db, tab="tracking", sync=False)
            tracking_fps = [m["source_fingerprint"] for m in ws["matters"]]
            self.assertIn(f"task:{host_id}", tracking_fps)
            self.assertNotIn(f"task:{res_par['id']}", tracking_fps)

            host_mat = secretary_store.find_matter_by_link(db, "task", host_id)
            graph = secretary_graph.get_graph(db, host_mat["id"], sync_external=True)
            # Host's 4 stages are preserved + 1 parallel_branch node in stage 2 (03 研发)
            self.assertEqual(len(graph["nodes"]), 5)
            p_nodes = [n for n in graph["nodes"] if n.get("linked_task_id") == res_par["id"]]
            self.assertEqual(len(p_nodes), 1)
            self.assertEqual(p_nodes[0]["stage_idx"], 2)
            self.assertEqual((p_nodes[0].get("collab_badge") or {}).get("mode"), "parallel_branch")
            p_det = secretary_graph.get_node_live_snapshot(db, host_mat["id"], p_nodes[0]["id"])
            self.assertEqual((p_det.get("integration_meta") or {}).get("mode"), "parallel_branch")
            self.assertEqual(p_det["linked_task_id"], res_par["id"])

            # Bot chat light hint for parallel branch
            th_par = bot_hub.record_task_in_bot_thread(
                db,
                user_text="live translation 给 TranscriptExportModal.vue 加导出按钮",
                target_line="vmeg-core",
                task_id=res_par["id"],
                confirmed=True,
                parallel_info={"parallel_branch": True, "peer_id": host_id, "peer_title": "live translation"},
                store_root=self.store.root,
            )
            last_asst = [m for m in th_par["messages"] if m["role"] == "assistant"][-1]
            self.assertIn("并行分支", last_asst["content"])
            self.assertNotIn("预判：", last_asst["content"])


if __name__ == "__main__":
    unittest.main()
