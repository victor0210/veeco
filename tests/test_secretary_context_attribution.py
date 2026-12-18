"""Orthogonal regression tests for excluded project mentions, visual chat topic continuity, and OpenOffer precision."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from routing_replay.model import IMAGE
from workbench import (
    agent_core,
    bot_group,
    bot_hub,
    composer_models,
    context_engine,
    line_context,
    line_routing,
    uploads,
)
from workbench.store import Store, confirm, create_candidate, one, task_params_map


VEEC_RICH_OCR = (
    "设备与安全\n"
    "管理多端互连（电脑A ↔ 电脑B）、手机多机切换与登录态复用。\n"
    "多端电脑双向互联\n"
    "切换查看其他电脑时，本机后台任务与页面（已断开）\n"
    "复用本机浏览器登录态 遇未登录时询问\n"
    "免询问域名白名单 vmeg-tkp 添加域名 github.com\n"
)

VEECO_CHAT_REPLY = (
    "截图里红框标出的是 Veeco「设置 -> 设备与安全」弹窗：\n\n"
    "1. 右上角那个下拉框（「遇未登录时询问」）的作用：它是「复用本机浏览器登录态」的全局默认策略开关。\n"
    "2. **位置与排版问题**：\n"
    "- 目前「复用本机浏览器登录态」头部说明文字偏长换行。\n"
    "- 下方「免询问域名白名单」里的工作线下拉框 `vmeg-tkp` 则是用来按项目填写白名单的。\n\n"
    "需要我在 **veeco** 起草任务，精简红框内的冗余说明文案并将「遇未登录时询问」下拉框规范对齐到标题行最右侧吗？"
    "（如果你指的是把下方 vmeg-tkp 工作线下拉框放到输入框右边，也可以直接告诉我。）"
)


class SecretaryContextAttributionTests(unittest.TestCase):
    def setUp(self):
        self._home_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "HOME": self._home_dir,
            "CODEX_HOME": self._home_dir,
            "PATH": "",
            "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        }, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("subprocess")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto",
            "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True,
            "default_model": "fixture",
        }))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.store_dir = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(self.store_dir)
        self.projects = {
            "veeco": "l_veeco",
            "vmeg-tkp": "l_tkp",
            "vmeg-core": "l_core",
            "vcrib": "l_vcrib",
        }
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.master = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            for name, lid in self.projects.items():
                db.execute("INSERT INTO lines(id,name,share,learn) VALUES(?,?,0,1)", (lid, name))
                pdir = Path(self.store_dir) / lid
                pdir.mkdir(parents=True, exist_ok=True)
                (pdir / "source.py").write_text(f"SOURCE_MARKER_{lid} = True\n", encoding="utf-8")
                line_context.save_line_context(db, {"line": lid, "root_path": str(pdir)})
                composer_models.save_project(db, lid, "execute", {"agent": "codex", "params": {"model": f"{lid}-model"}})
            self.tkp_bot = bot_group.create_member(
                db, {"name": "tkp-bot", "line": "l_tkp"}, store_root=self.store.root,
            )["thread_id"]

    def _seed_running_tkp_task(self):
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "l_tkp",
                "title": "停用老寄样入口与爬虫",
                "agent": "codex",
                "flow": "build",
            })
            confirm(db, [{"id": cid, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid,))
            ts = context_engine.now() - 120
            um = context_engine.uid()
            am = context_engine.uid()
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (um, self.master, "user", "tkp里面 老寄样的入口和爬虫都停了吧", "", "", "[]", "[]", ts - 2),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (am, self.master, "assistant", "已在「vmeg-tkp」直接启动任务。", "cli-light:codex", "codex", "[]",
                 json.dumps([{"kind": "task", "id": cid, "line": "l_tkp"}]), ts),
            )
            return cid

    def _run_chat_turn(
        self,
        text: str,
        decisions: list[dict],
        *,
        thread_id: str | None = None,
        line_override: str = "",
        image_bytes: bytes | None = None,
        ocr_text: str = "",
        filename: str = "screen.png",
    ) -> tuple[dict, list[dict]]:
        att_ids: list[str] = []
        if image_bytes is not None:
            with self.store.tx() as db:
                up = uploads.save_upload_bytes(db, self.store.root, line_override or "personal", image_bytes, filename)
                att_ids.append(up["id"])
        calls: list[dict] = []

        def respond(**kwargs):
            payload = json.loads(kwargs["user_text"])
            calls.append({"payload": payload, "prompt": kwargs.get("prompt", "")})
            idx = min(len(calls) - 1, len(decisions) - 1)
            return json.dumps(decisions[idx], ensure_ascii=False)

        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": ocr_text}):
            res = agent_core.chat_turn(
                self.store,
                thread_id or self.master,
                text,
                line_override=line_override,
                page_context="bot",
                attachment_ids=att_ids,
                cli_agent="codex",
                cli_qa_runner_fn=respond,
                inherit_project_exec=True,
                remember_selection=False,
                include_state=False,
            )
        return res, calls

    # ── Group 1: Exact Production 3-Turn Replay (`thread=999e22137733deedc4ee05e3`) ──

    def _run_turn1_veeco_screenshot_chat(self):
        self._seed_running_tkp_task()
        res1, calls1 = self._run_chat_turn(
            "看看这些问题，有些文案多余，可以不要，那个下拉框是干嘛的？要不要放右边？",
            [{
                "intent": "chat",
                "answer": VEECO_CHAT_REPLY,
                "vision": {"line": "veeco", "confidence": 0.98, "role": "subject"},
            }],
            image_bytes=IMAGE,
            ocr_text=VEEC_RICH_OCR,
        )
        self.assertEqual(len(calls1), 1)
        self.assertEqual(res1["assistant_message"]["cards"], [])
        with self.store.read() as db:
            rev, st = context_engine.load_working_state(db, self.master)
        self.assertGreaterEqual(rev, 1)
        topics = st.get("topics") or {}
        self.assertEqual(len(topics), 1)
        tp = next(iter(topics.values()))
        self.assertEqual(tp["line_id"], "l_veeco")
        self.assertTrue(tp["line_binding"])
        shelf = st.get("artifact_shelf") or {}
        self.assertEqual(len(shelf), 1)
        sh = next(iter(shelf.values()))
        self.assertEqual(sh["inferred_line"], "l_veeco")
        self.assertTrue(sh["line_binding"])
        self.assertEqual(sh["consumed_by"], "")
        # Analytical 1/2 points with nested bullets and heading colons must NOT create an OpenOffer.
        pending_offers = [
            o for o in (st.get("open_offers") or {}).values()
            if isinstance(o, dict) and o.get("status") == "pending"
        ]
        self.assertEqual(pending_offers, [])
        return next(iter(shelf.keys()))

    def test_production_replay_variants_a_b_c_d_draft_in_veeco_single_call(self):
        turn2_req = "我说的是“遇未登录时询问”，不涉及到vemg-tkp"
        variants = (
            ("variant_a_explicit_excluded_projects", turn2_req, {
                "intent": "execute",
                "request": turn2_req,
                "summary": "在 Veeco「设置 -> 设备与安全」中精简冗余文案并右对齐「遇未登录时询问」下拉框。",
                "constraints": ["不涉及 vmeg-tkp 项目"],
                "flow": "build",
                "project": "veeco",
                "excluded_projects": ["vemg-tkp"],
            }),
            ("variant_b_omitted_excluded_projects_exact_prod", turn2_req, {
                "intent": "execute",
                "request": turn2_req,
                "summary": "在 Veeco「设置 -> 设备与安全」中精简冗余文案并右对齐「遇未登录时询问」下拉框。",
                "constraints": ["不涉及 vmeg-tkp 项目"],
                "flow": "build",
                "project": "veeco",
            }),
            ("variant_c_small_model_omits_project", turn2_req, {
                "intent": "execute",
                "request": turn2_req,
                "summary": "精简红框冗余文案并右对齐「遇未登录时询问」下拉框。",
                "constraints": ["不涉及 vmeg-tkp 项目"],
                "flow": "build",
                "project": "",
                "excluded_projects": ["vemg-tkp"],
            }),
            ("variant_d_bare_affirmation_zh", "好，起草吧", {
                "intent": "execute",
                "request": "好，起草吧",
                "summary": "在 Veeco「设置 -> 设备与安全」中精简冗余文案并右对齐「遇未登录时询问」下拉框。",
                "constraints": [],
                "flow": "build",
                "project": "veeco",
            }),
            ("variant_d_bare_emoji", "👍", {
                "intent": "execute",
                "request": "👍",
                "summary": "在 Veeco「设置 -> 设备与安全」中精简冗余文案并右对齐「遇未登录时询问」下拉框。",
                "constraints": [],
                "flow": "build",
                "project": "",
            }),
        )
        for label, user_txt, dec in variants:
            with self.subTest(label=label):
                self.setUp()
                att_id = self._run_turn1_veeco_screenshot_chat()
                res2, calls2 = self._run_chat_turn(user_txt, [dec])
                self.assertEqual(len(calls2), 1, f"{label} expected 1 call, got {len(calls2)}")
                cards = res2["assistant_message"]["cards"]
                self.assertEqual([c["kind"] for c in cards], ["candidate"], f"{label} got cards {cards}")
                cid = cards[0]["id"]
                with self.store.read() as db:
                    row = one(db, "SELECT line, status, title FROM candidates WHERE id=?", (cid,))
                    self.assertEqual((row["line"], row["status"]), ("l_veeco", "pending"))
                    atts = uploads.resolved_attachments(db, cid)
                    self.assertEqual(len(atts), 1)
                    self.assertEqual(Path(atts[0]["path"]).read_bytes(), IMAGE)
                    self.assertEqual(task_params_map(db)[cid]["model"], "l_veeco-model")
                    self.assertEqual(line_routing.get_task_routing_decision(db, cid)["line"], "l_veeco")

    # ── Group 2: Adversarial & Fail-Closed Exclusion Guards ──────────────────

    def test_hallucinated_constraints_exclusion_fails_closed_without_continuity(self):
        user_txt = "把 vmeg-tkp 的配置改一下"
        res, calls = self._run_chat_turn(user_txt, [{
            "intent": "execute",
            "request": user_txt,
            "summary": "修改配置",
            "constraints": ["不涉及 vmeg-tkp"],
            "flow": "build",
            "project": "veeco",
        }])
        self.assertEqual(len(calls), 1)
        cards = res["assistant_message"]["cards"]
        self.assertEqual([c["kind"] for c in cards], ["draft_project"])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_excluded_project_with_screenshot_strips_presented_and_suggested(self):
        user_txt = "不要改 veeco，改另一边的按钮就行。"
        for excl_val in (["veeco"], "veeco"):
            with self.subTest(excl_val=excl_val):
                self.setUp()
                res, calls = self._run_chat_turn(
                    user_txt,
                    [{
                        "intent": "execute",
                        "request": user_txt,
                        "summary": "修改另一侧项目的按钮",
                        "constraints": ["不修改 veeco"],
                        "flow": "build",
                        "project": "",
                        "excluded_projects": excl_val,
                        "vision": {"line": "veeco", "confidence": 0.96},
                    }],
                    image_bytes=IMAGE,
                    ocr_text="veeco 工作台 · 页面布局",
                )
                self.assertEqual(len(calls), 1)
                cards = res["assistant_message"]["cards"]
                self.assertEqual([c["kind"] for c in cards], ["draft_project"])
                card = cards[0]
                self.assertNotEqual(card.get("suggested"), "l_veeco")
                presented_ids = [p["id"] for p in (card.get("presented") or [])]
                self.assertNotIn("l_veeco", presented_ids)
                self.assertNotIn("我在「veeco」里起草", res["assistant_message"]["content"])
                with self.store.read() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_invalid_excluded_projects_type_triggers_review_fail_closed(self):
        from workbench.harness import _proposal
        self.assertIsNone(_proposal("改一下", {
            "intent": "execute", "request": "改一下", "summary": "改一下", "flow": "build",
            "excluded_projects": {"bad": 1},
        }))
        self.assertIsNone(_proposal("改一下", {
            "intent": "execute", "request": "改一下", "summary": "改一下", "flow": "build",
            "excluded_projects": [123],
        }))

    def test_locked_line_exclusion_returns_scope_conflict_for_execute_and_goal(self):
        for intent_name, dec in (
            ("execute", {
                "intent": "execute",
                "request": "不要改 vmeg-tkp，改另一边",
                "summary": "修改另一边",
                "constraints": [],
                "flow": "build",
                "project": "",
                "excluded_projects": ["vmeg-tkp"],
            }),
            ("goal", {
                "intent": "goal",
                "request": "不要改 vmeg-tkp，改另一边",
                "title": "跨项目专项",
                "summary": "修改另一边",
                "criteria": ["完成修改"],
                "project": "",
                "excluded_projects": ["vmeg-tkp"],
            }),
        ):
            with self.subTest(intent_name=intent_name):
                res, _ = self._run_chat_turn(
                    "不要改 vmeg-tkp，改另一边",
                    [dec],
                    thread_id=self.tkp_bot,
                    line_override="l_tkp",
                )
                self.assertEqual(res["assistant_message"]["cards"], [])
                self.assertIn("排除当前项目", res["assistant_message"]["content"])
                with self.store.read() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_ambiguous_family_prefix_exclusion_resolves_target_in_one_call(self):
        user_txt = "改 veeco 的弹窗，不涉及 vmeg"
        res, calls = self._run_chat_turn(user_txt, [{
            "intent": "execute",
            "request": user_txt,
            "summary": "修改 veeco 弹窗",
            "constraints": ["不涉及 vmeg 系列项目"],
            "flow": "build",
            "project": "veeco",
            "excluded_projects": ["vmeg"],
        }])
        self.assertEqual(len(calls), 1)
        cards = res["assistant_message"]["cards"]
        self.assertEqual([c["kind"] for c in cards], ["candidate"])
        with self.store.read() as db:
            row = one(db, "SELECT line, status FROM candidates WHERE id=?", (cards[0]["id"],))
            self.assertEqual((row["line"], row["status"]), ("l_veeco", "pending"))

    def test_inspect_never_authorizes_unmentioned_project_via_excluded_projects(self):
        res, calls = self._run_chat_turn(
            "不要读 vmeg-tkp",
            [
                {
                    "intent": "inspect",
                    "relation": "new",
                    "project": "veeco",
                    "excluded_projects": ["vmeg-tkp"],
                    "path": "source.py",
                },
                {"intent": "chat", "answer": "请先确认项目。"},
            ],
        )
        for c in calls:
            self.assertNotIn("SOURCE_MARKER_l_veeco", json.dumps(c["payload"], ensure_ascii=False))
            self.assertNotIn("SOURCE_MARKER_l_tkp", json.dumps(c["payload"], ensure_ascii=False))
        cards = res["assistant_message"]["cards"]
        self.assertEqual([c["kind"] for c in cards], ["inspect_project"])

    # ── Group 3: Cross-Turn Screenshot Provenance & Rebind Isolation ──────────

    def test_directory_rebind_invalidates_chat_topic_and_artifact_shelf_attachment(self):
        att_id = self._run_turn1_veeco_screenshot_chat()
        new_dir = Path(self.store_dir) / "l_veeco_rebound"
        new_dir.mkdir(parents=True, exist_ok=True)
        (new_dir / "source.py").write_text("REBOUND = True\n", encoding="utf-8")
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "l_veeco", "root_path": str(new_dir)})

        res2, _ = self._run_chat_turn("嗯，起草吧", [{
            "intent": "execute",
            "request": "嗯，起草吧",
            "summary": "优化 Veeco 设置弹窗",
            "constraints": [],
            "flow": "build",
            "project": "veeco",
        }])
        cards = res2["assistant_message"]["cards"]
        # After directory rebind, unconfirmed prior topic & shelf attachment must be invalidated.
        if cards and cards[0]["kind"] == "candidate":
            with self.store.read() as db:
                atts = uploads.resolved_attachments(db, cards[0]["id"])
                self.assertEqual(atts, [], f"Rebound attachment {att_id} must NOT leak across rebind!")
        else:
            self.assertEqual([c["kind"] for c in cards], ["draft_project"])
            self.assertNotIn(att_id, cards[0].get("inherited_attachments") or {})

    def test_forced_select_other_project_never_inherits_veeco_screenshot(self):
        att_id = self._run_turn1_veeco_screenshot_chat()
        res2, _ = self._run_chat_turn("帮我调整这个界面并改掉提示文案", [{
            "intent": "execute",
            "request": "帮我调整这个界面并改掉提示文案",
            "summary": "调整界面提示文案",
            "constraints": [],
            "flow": "build",
            "project": "",
            "excluded_projects": ["veeco"],
        }])
        cards2 = res2["assistant_message"]["cards"]
        self.assertEqual([c["kind"] for c in cards2], ["draft_project"])

        res3, _ = self._run_chat_turn("vmeg-tkp", [{
            "intent": "select",
            "project": "vmeg-tkp",
            "request": "vmeg-tkp",
            "basis": "redirect",
        }])
        cards3 = res3["assistant_message"]["cards"]
        self.assertEqual([c["kind"] for c in cards3], ["candidate"])
        with self.store.read() as db:
            cid3 = cards3[0]["id"]
            self.assertEqual(one(db, "SELECT line FROM candidates WHERE id=?", (cid3,))["line"], "l_tkp")
            self.assertEqual(uploads.resolved_attachments(db, cid3), [],
                             f"Veeco screenshot {att_id} must NEVER bind into forced vmeg-tkp draft!")

    def test_split_screen_ocr_conflict_on_chat_never_locks_topic_or_shelf(self):
        for ocr_val in ("vmeg-tkp 工作台", "veeco / vmeg-tkp"):
            with self.subTest(ocr=ocr_val):
                self.setUp()
                self._run_chat_turn(
                    "帮我看看图里怎么回事",
                    [{
                        "intent": "chat",
                        "answer": "需要我在 **veeco** 起草任务吗？",
                        "project": "veeco",
                        "vision": {"line": "veeco", "confidence": 0.96, "role": "subject"},
                    }],
                    image_bytes=IMAGE,
                    ocr_text=ocr_val,
                )
                with self.store.read() as db:
                    _, st = context_engine.load_working_state(db, self.master)
                for tp in (st.get("topics") or {}).values():
                    self.assertEqual(tp.get("line_id", ""), "")
                for sh in (st.get("artifact_shelf") or {}).values():
                    self.assertEqual(sh.get("inferred_line", ""), "")

    def test_non_vision_cli_parity_on_chat_rich_ocr_vs_conflict(self):
        # Rich UI OCR when text-only CLI omits `vision` -> allows topic_line via `project`
        self._run_chat_turn(
            "看看这个设置弹窗",
            [{
                "intent": "chat",
                "answer": "建议把「遇未登录时询问」右对齐，在 veeco 中调整。",
                "project": "veeco",
            }],
            image_bytes=IMAGE,
            ocr_text=VEEC_RICH_OCR,
        )
        with self.store.read() as db:
            _, st_ok = context_engine.load_working_state(db, self.master)
        self.assertEqual(next(iter((st_ok.get("topics") or {}).values()))["line_id"], "l_veeco")

        # Short conflicting OCR when text-only CLI omits `vision` -> stays empty
        self.setUp()
        self._run_chat_turn(
            "看看这张图",
            [{
                "intent": "chat",
                "answer": "需要我在 veeco 起草任务吗？",
                "project": "veeco",
            }],
            image_bytes=IMAGE,
            ocr_text="vmeg-tkp 工作台",
        )
        with self.store.read() as db:
            _, st_bad = context_engine.load_working_state(db, self.master)
        for tp in (st_bad.get("topics") or {}).values():
            self.assertEqual(tp.get("line_id", ""), "")

    # ── Group 4: Pillar 4 OpenOffer Precision & Shared-Stem Disambiguation ────

    def test_shared_stem_two_options_without_offer_options_still_clarifies(self):
        self._run_chat_turn("顶栏按钮怎么改？", [{
            "intent": "chat",
            "project": "veeco",
            "answer": (
                "有两种改法：\n"
                "1. 把顶栏的 Bot 习惯按钮收进设置\n"
                "2. 把顶栏的 Bot 习惯按钮改成纯图标\n"
                "你希望采用哪一种？"
            ),
        }])
        for affirm in ("👍", "Yes", "좋아요"):
            with self.subTest(affirm=affirm):
                res2, calls2 = self._run_chat_turn(affirm, [{
                    "intent": "execute",
                    "request": affirm,
                    "summary": "把顶栏的 Bot 习惯按钮收进设置",
                    "constraints": [],
                    "flow": "build",
                    "project": "veeco",
                }])
                self.assertEqual(len(calls2), 1)
                self.assertEqual(res2["assistant_message"]["cards"], [])
                self.assertIn("方案", res2["assistant_message"]["content"])

    def test_flat_two_finding_analytical_list_allows_joint_execute(self):
        self._run_chat_turn("看看这张弹窗截图的问题", [{
            "intent": "chat",
            "project": "veeco",
            "answer": (
                "这张图有两个问题：\n"
                "1. 顶部说明文案重复。\n"
                "2. 右上角下拉框未对齐。\n"
                "需要我在 veeco 起草任务一起优化吗？"
            ),
        }])
        for affirm in ("好，起草吧", "👍"):
            with self.subTest(affirm=affirm):
                self.setUp()
                self._run_chat_turn("看看这张弹窗截图的问题", [{
                    "intent": "chat",
                    "project": "veeco",
                    "answer": (
                        "这张图有两个问题：\n"
                        "1. 顶部说明文案重复。\n"
                        "2. 右上角下拉框未对齐。\n"
                        "需要我在 veeco 起草任务一起优化吗？"
                    ),
                }])
                res2, calls2 = self._run_chat_turn(affirm, [{
                    "intent": "execute",
                    "request": affirm,
                    "summary": "精简顶部说明文案重复并把右上角下拉框对齐右侧",
                    "constraints": [],
                    "flow": "build",
                    "project": "veeco",
                }])
                self.assertEqual(len(calls2), 1)
                self.assertEqual([c["kind"] for c in res2["assistant_message"]["cards"]], ["candidate"])

    def test_explicit_empty_or_single_offer_options_skips_heuristic_extraction(self):
        for model_opts in ([], ["将说明文案精简并在右侧对齐下拉框"]):
            with self.subTest(model_opts=model_opts):
                self.setUp()
                self._run_chat_turn("看看弹窗问题", [{
                    "intent": "chat",
                    "project": "veeco",
                    "offer_options": model_opts,
                    "answer": (
                        "1. 说明文案偏长。\n"
                        "2. 下拉框未右对齐。\n"
                        "需要我起草任务吗？"
                    ),
                }])
                with self.store.read() as db:
                    _, st = context_engine.load_working_state(db, self.master)
                self.assertEqual(st.get("open_offers") or {}, {})

    # ── Group 5: Role 3 QA Regressions (`P0` & `P1` Fixes) ─────────────────

    def test_self_contradictory_project_and_excluded_projects_fails_closed(self):
        # Locked veeco bot: echoing excluded project in `project` MUST still return scope_conflict.
        with self.store.tx() as db:
            veeco_bot = bot_group.create_member(
                db, {"name": "veeco-bot", "line": "l_veeco"}, store_root=self.store.root,
            )["thread_id"]
        res_locked, _ = self._run_chat_turn(
            "不要改 veeco，改别的",
            [{
                "intent": "execute",
                "request": "不要改 veeco，改别的",
                "summary": "修改其他项目",
                "constraints": [],
                "flow": "build",
                "project": "veeco",
                "excluded_projects": ["veeco"],
            }],
            thread_id=veeco_bot,
            line_override="l_veeco",
        )
        self.assertEqual(res_locked["assistant_message"]["cards"], [])
        self.assertIn("排除当前项目", res_locked["assistant_message"]["content"])

        # Unlocked master bot: echoing excluded project in `project` MUST fail closed to chooser without veeco!
        res_un, _ = self._run_chat_turn(
            "不要改 veeco，也不要改 vmeg-tkp",
            [{
                "intent": "execute",
                "request": "不要改 veeco，也不要改 vmeg-tkp",
                "summary": "修改其他项目",
                "constraints": [],
                "flow": "build",
                "project": "veeco",
                "excluded_projects": ["veeco", "vmeg-tkp"],
            }],
        )
        cards_un = res_un["assistant_message"]["cards"]
        self.assertEqual([c["kind"] for c in cards_un], ["draft_project"])
        self.assertNotIn(cards_un[0].get("suggested"), ("l_veeco", "l_tkp"))
        pres_ids = {p["id"] for p in (cards_un[0].get("presented") or [])}
        self.assertNotIn("l_veeco", pres_ids)
        self.assertNotIn("l_tkp", pres_ids)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_excluded_lines_routing_and_small_model_empty_project_parity(self):
        # 1. Multilingual text-only turn with project="" and excluded_projects=["vmeg-tkp"]
        for user_txt in ("not vmeg-tkp, update veeco", "vmeg-tkpではなくveecoを更新"):
            with self.subTest(user_txt=user_txt):
                self.setUp()
                res, calls = self._run_chat_turn(user_txt, [{
                    "intent": "execute",
                    "request": user_txt,
                    "summary": "Update settings layout",
                    "constraints": [],
                    "flow": "build",
                    "project": "",
                    "excluded_projects": ["vmeg-tkp"],
                }])
                self.assertEqual(len(calls), 1)
                self.assertEqual([c["kind"] for c in res["assistant_message"]["cards"]], ["candidate"])
                with self.store.read() as db:
                    row = one(db, "SELECT line, status FROM candidates WHERE id=?", (res["assistant_message"]["cards"][0]["id"],))
                    self.assertEqual((row["line"], row["status"]), ("l_veeco", "pending"))

        # 2. Unique repo file (`unique_veeco_auth.py`) resolves via line_routing(excluded_lines=...)
        self.setUp()
        p_veeco = Path(self.store_dir) / "l_veeco" / "unique_veeco_auth.py"
        p_veeco.write_text("AUTH_FLAG = 1\n", encoding="utf-8")
        line_routing._REPO_INDEX_CACHE.clear()
        line_routing.invalidate_cache()
        u_file = "不要用 vmeg-tkp，把 unique_veeco_auth.py 里按钮右对齐"
        res_f, calls_f = self._run_chat_turn(u_file, [{
            "intent": "execute",
            "request": u_file,
            "summary": "右对齐 unique_veeco_auth.py 中的按钮",
            "constraints": ["不使用 vmeg-tkp"],
            "flow": "build",
            "project": "",
            "excluded_projects": ["vmeg-tkp"],
        }])
        self.assertEqual(len(calls_f), 1)
        self.assertEqual([c["kind"] for c in res_f["assistant_message"]["cards"]], ["candidate"])
        with self.store.read() as db:
            row_f = one(db, "SELECT line, status FROM candidates WHERE id=?", (res_f["assistant_message"]["cards"][0]["id"],))
            self.assertEqual((row_f["line"], row_f["status"]), ("l_veeco", "pending"))

    def test_unwrapped_two_para_paraphrase_and_specific_user_probe_1c_execute(self):
        # 1. Unwrapped 2-item analytical list with 2 trailing paragraphs -> no bogus OpenOffer
        self._run_chat_turn("帮我看下弹窗排版", [{
            "intent": "chat",
            "project": "veeco",
            "answer": (
                "发现以下两处可以优化：\n"
                "1. 顶部说明文案与副标题语义重复\n"
                "2. 右上角「遇未登录时询问」下拉框未贴右对齐\n\n"
                "整体布局骨架没问题，精简这两处会清爽很多。\n"
                "需要我在 veeco 起草任务按以上两项一起调整吗？"
            ),
        }])
        res_ok, calls_ok = self._run_chat_turn("好，起草吧", [{
            "intent": "execute",
            "request": "好，起草吧",
            "summary": "优化 Veeco 设置弹窗的整体排版和说明",
            "constraints": [],
            "flow": "build",
            "project": "veeco",
        }])
        self.assertEqual(len(calls_ok), 1)
        self.assertEqual([c["kind"] for c in res_ok["assistant_message"]["cards"]], ["candidate"])

        # 2. Probe 1c: heuristic option shares 2-bigram UI noun ("下拉框") with specific user instruction
        self.setUp()
        self._run_chat_turn("这两个怎么处理？", [{
            "intent": "chat",
            "project": "veeco",
            "answer": (
                "你可以参考：\n"
                "1. 右上角下拉框保留默认全局策略。\n"
                "2. 下方输入框右移到标签旁。\n"
                "需要调整哪个？"
            ),
        }])
        u_spec = "我说的是“遇未登录时询问”，不涉及到 vemg-tkp"
        res_1c, calls_1c = self._run_chat_turn(u_spec, [{
            "intent": "execute",
            "request": u_spec,
            "summary": "精简文案并右对齐遇未登录时询问下拉框",
            "constraints": ["不涉及 vmeg-tkp"],
            "flow": "build",
            "project": "veeco",
            "excluded_projects": ["vemg-tkp"],
        }])
        self.assertEqual(len(calls_1c), 1)
        self.assertEqual([c["kind"] for c in res_1c["assistant_message"]["cards"]], ["candidate"])
