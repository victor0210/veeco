"""Regression tests for full multi-item draft display and matter thread follow-ups."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, line_routing, secretary_prep, secretary_store
from workbench.store import Problem, Store, create_candidate, pack


class MatterDraftAndFollowupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "HOME": self.tmp,
                    "CODEX_HOME": self.tmp,
                    "PATH": "",
                    "APLIOT_AGENT_MODE": "local",
                    "APLIOT_DISABLE_LARK_PROBE": "1",
                    "APLIOT_DISABLE_REMOTE_ACCESS": "1",
                    "APLIOT_DISABLE_UPDATE_CHECK": "1",
                },
                clear=True,
            )
        )
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("external connection")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("external process")))
        self.enterContext(
            patch.object(
                agent_core,
                "agent_status",
                return_value={
                    "configured_mode": "auto",
                    "preferred_runtime": "local-deterministic",
                    "has_enabled_agent": True,
                    "default_model": "fixture",
                },
            )
        )
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.store = Store(Path(self.tmp) / "data")
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name,share,learn) VALUES('alpha','项目Alpha',0,1)")
            db.execute("INSERT OR IGNORE INTO lines(id,name,share,learn) VALUES('beta','项目Beta',0,1)")
            bot_hub.ensure_bot_thread(db, store_root=self.store.root)

    def test_long_multi_item_candidate_preserves_full_draft_and_refreshes_seed_message(self) -> None:
        full_body = (
            "1. 删除「寄样列表」页标题下方的描述文案「基于官方活动 Open API 自动发现与回读，商家同意后进入待后台审批清单手动同步」；\n"
            "2. 扩展「商家管理」中新建/编辑群组时的「绑定店铺」搜索数据源，接入合作接口（如官方活动 Campaign API 已通过合作商品/商家数据），"
            "使尚未产生寄样记录但存在于合作接口中的店铺也能被搜索出来并录入绑定；\n"
            "3. 排查并优化「达人 -> 合作达人」列表页查询过慢及超时导致「操作未成功，请稍后重试 / 合作达人读取失败」的性能问题（需定位慢 SQL 与接口耗时瓶颈并优化分页/索引）；\n"
            "4. 修改「商务数据看板」中导出 BD 达人名单的文件名逻辑，将导出文件名设置为对应 BD 的名字并保留日期后缀与表头规范。"
        )
        self.assertGreater(len(full_body), 300)
        criteria = "1-4项全部完成：页面文案移除、合作接口店铺可搜、达人查询不超时、导出文件名为对应BD姓名。"

        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "完成 4 项修改与优化",
                    "body": full_body,
                    "criteria": criteria,
                    "flow": "build",
                    "agent": "codex",
                },
            )
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)
            mat = secretary_store.find_matter_by_link(db, "candidate", cid)
            self.assertIsNotNone(mat)
            assert mat is not None
            self.assertIn("2. 扩展「商家管理」", mat["digest_md"])
            self.assertIn("3. 排查并优化「达人 -> 合作达人」", mat["digest_md"])
            self.assertIn("4. 修改「商务数据看板」", mat["digest_md"])
            self.assertEqual(mat["evidence"][0]["detail"], full_body)
            self.assertEqual(len(mat["evidence"]), 2)
            self.assertEqual(mat["evidence"][1]["label"], "验收标准")
            self.assertEqual(mat["evidence"][1]["detail"], criteria)

            # Simulate a pre-fix truncated seed briefing message on the matter thread.
            th = secretary_prep.ensure_matter_thread(db, mat, store_root=self.store.root)
            db.execute(
                "UPDATE agent_messages SET content=?, cards=? WHERE thread=? AND runtime='veeco-secretary'",
                (
                    f"新任务草案待确认：{full_body[:240]}",
                    pack(
                        [
                            {
                                "kind": "secretary_briefing",
                                "matter_id": mat["id"],
                                "evidence": [{"label": "任务草案", "detail": full_body[:240], "source_kind": "candidate", "source_id": cid}],
                                "actions": mat["actions"],
                            }
                        ]
                    ),
                    th["id"],
                ),
            )
            # Re-syncing workspace or reopening the matter thread must refresh the stale truncated message.
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)
            refreshed = agent_core.get_thread(db, th["id"])
            seed_msg = refreshed["messages"][0]
            self.assertIn("4. 修改「商务数据看板」", seed_msg["content"])
            brief_card = next(c for c in seed_msg["cards"] if c.get("kind") == "secretary_briefing")
            self.assertEqual(brief_card["evidence"][0]["detail"], full_body)
            self.assertEqual(brief_card["evidence"][1]["detail"], criteria)

    def test_matter_thread_followup_succeeds_and_blocks_cross_line_or_archived_member(self) -> None:
        full_body = (
            "1. 删除描述文案；2. 扩展群组管理店铺搜索数据源；"
            "3. 优化合作达人列表查询性能；4. 修改商务数据看板导出文件名。"
        )
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "完成 4 项修改与优化",
                    "body": full_body,
                    "criteria": "4项全部达标",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)
            mat = secretary_store.find_matter_by_link(db, "candidate", cid)
            assert mat is not None
            detail = secretary_prep.get_matter_detail(db, mat["id"], store_root=self.store.root)
            tid = detail["thread"]["id"]

        prompts: list[str] = []

        def fake_runner(**request):
            prompts.append(request["prompt"])
            return json.dumps({"intent": "chat", "answer": "后面三点也都在草案里，我补充说明一下。"}, ensure_ascii=False)

        focused = {"focus_kind": "matter", "matter_id": mat["id"], "id": mat["id"], "line": "alpha"}

        # 1. Empty line_override (like a client without dispatchLine) resolves to the matter's line and succeeds.
        res1 = agent_core.chat_turn(
            self.store,
            tid,
            "第一点有了，后面三点呢？",
            line_override="",
            page_context="bot",
            cli_agent="codex",
            cli_qa_runner_fn=fake_runner,
            focused_context=focused,
            remember_selection=False,
            include_state=False,
        )
        self.assertEqual(res1["assistant_message"]["content"], "后面三点也都在草案里，我补充说明一下。")
        self.assertTrue(prompts)
        self.assertIn("4. 修改商务数据看板导出文件名", prompts[-1])

        # 2. Explicit matching line_override also succeeds.
        res2 = agent_core.chat_turn(
            self.store,
            tid,
            "第四点文件名按BD花名还是全名？",
            line_override="alpha",
            page_context="bot",
            cli_agent="codex",
            cli_qa_runner_fn=fake_runner,
            focused_context=focused,
            remember_selection=False,
            include_state=False,
        )
        self.assertEqual(res2["assistant_message"]["content"], "后面三点也都在草案里，我补充说明一下。")

        # 3. Cross-line override on the matter thread must still be rejected with 409.
        with self.assertRaises(Problem) as ctx_cross:
            agent_core.chat_turn(
                self.store,
                tid,
                "顺便改下 beta 项目的配置",
                line_override="beta",
                page_context="bot",
                cli_agent="codex",
                cli_qa_runner_fn=fake_runner,
                focused_context=focused,
                remember_selection=False,
                include_state=False,
            )
        self.assertEqual(ctx_cross.exception.status, 409)

        # 4. Archived Bot member thread (non-matter) must STILL raise 409 "这次对话已归档或切换，请重新打开当前 Bot。"
        with self.store.tx() as db:
            member = bot_group.create_member(db, {"name": "旧子Bot", "line": "alpha"}, store_root=self.store.root)
            bot_group.delete_member(db, member["id"])
        with self.assertRaises(Problem) as ctx_arch:
            agent_core.chat_turn(
                self.store,
                member["thread_id"],
                "还在吗？",
                line_override="alpha",
                page_context="bot",
                cli_agent="codex",
                cli_qa_runner_fn=fake_runner,
                remember_selection=False,
                include_state=False,
            )
        self.assertEqual(ctx_arch.exception.status, 409)
        self.assertIn("这次对话已归档或切换", str(ctx_arch.exception))


if __name__ == "__main__":
    unittest.main()
