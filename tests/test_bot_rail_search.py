"""Unit tests for Veeco Bot right-panel cross-bucket search, ranking, and match snippets."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import secretary_prep, secretary_store as ss, task_todolist
from workbench.store import Store, confirm, create_candidate, now


class BotRailSearchTest(unittest.TestCase):
    def test_cross_bucket_search_snippets_and_ranking(self) -> None:
        with tempfile.TemporaryDirectory(prefix="veeco-bot-search-") as td, patch.dict(os.environ, {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
        }):
            store = Store(td)
            ts = now()
            with store.tx() as db:
                db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", ("veeco", "veeco"))

                # 1. Running task whose long title contains 感觉 near the middle
                t_run = create_candidate(db, {
                    "line": "veeco",
                    "title": "这两个大窗口切换的时候高度和左侧菜单栏感觉都会抖动，需要统一基线",
                    "body": "排查切换窗口高度抖动问题",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": t_run, "version": 1}])
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 30, t_run))
                task_todolist.save_todolist(db, t_run, {
                    "mode": "shadow",
                    "items": [
                        {"id": "s1", "title": "定位 Header 高度差", "status": "done", "stage": 0},
                        {"id": "s2", "title": "统一左侧导航栏布局", "status": "in_progress", "stage": 0},
                    ],
                })

                # 2. Todo decision matter in another bucket matching 感觉
                ss.upsert_matter(
                    db,
                    line="veeco",
                    bucket="todo",
                    sub_bucket="decision",
                    title="关于工作台感觉偏拥挤的布局方案确认",
                    one_line_meta="待拍板",
                    digest_md="请确认是否采纳新版紧凑布局方案。",
                    priority_score=85,
                )

                # 3. Archived matter matching ONLY in digest_md (not title)
                ss.upsert_matter(
                    db,
                    line="veeco",
                    bucket="archived",
                    sub_bucket="done",
                    title="这一行能给他找个合适的去处吗？",
                    one_line_meta="53m",
                    digest_md="已完成交付（默许通过 · 看过或 2h 无追问自动归档）：\n\n用户反馈这一行放到顶部工具栏总**感觉**太挤，已收拢到二级设置菜单中。",
                    priority_score=40,
                )

                # 4. Archived matter matching directly in title
                ss.upsert_matter(
                    db,
                    line="personal",
                    bucket="archived",
                    sub_bucket="done",
                    title="我感觉这些信息也有点多余，可以折叠起来",
                    one_line_meta="15h",
                    digest_md="已完成交付（默许通过 · 看过或 2h 无追问自动归档）：\n\n已将次要提示信息收纳到悬停预览卡。",
                    priority_score=40,
                )

                # 5. Unrelated archived matter
                ss.upsert_matter(
                    db,
                    line="veeco",
                    bucket="archived",
                    sub_bucket="done",
                    title="修复启动日志轮转上限",
                    one_line_meta="2d",
                    digest_md="日志轮转按 50MB 切分。",
                    priority_score=30,
                )

                # Query while on tracking tab -> search payload should still find todo + tracking + archived!
                ws = secretary_prep.build_workspace(
                    db,
                    store_root=store.root,
                    tab="tracking",
                    query="感觉",
                    sync=True,
                )

                search = ws.get("search")
                self.assertIsInstance(search, dict)
                self.assertEqual(search["query"], "感觉")
                self.assertEqual(search["terms"], ["感觉"])
                self.assertEqual(search["counts"]["tracking"], 1)
                self.assertEqual(search["counts"]["todo"], 1)
                self.assertEqual(search["counts"]["archived"], 2)
                self.assertEqual(search["total"], 4)

                archived_items = [it for it in search["items"] if it["bucket"] == "archived"]
                self.assertEqual(len(archived_items), 2)
                # Title match ranks before digest-only match
                self.assertIn("我感觉这些信息也有点多余", archived_items[0]["title"])
                self.assertTrue(archived_items[0]["search_match"]["title_matched"])

                # Digest-only match includes clean centered snippet without markdown/boilerplate
                digest_only = archived_items[1]
                self.assertEqual(digest_only["title"], "这一行能给他找个合适的去处吗？")
                self.assertFalse(digest_only["search_match"]["title_matched"])
                self.assertEqual(digest_only["search_match"]["snippet_source"], "digest")
                self.assertIn("感觉", digest_only["search_match"]["snippet"])
                self.assertNotIn("**", digest_only["search_match"]["snippet"])
                self.assertNotIn("已完成交付（默许通过", digest_only["search_match"]["snippet"])

                # Multi-term AND query across line_name + digest/title
                ws_multi = secretary_prep.build_workspace(
                    db,
                    store_root=store.root,
                    tab="tracking",
                    query="veeco 感觉",
                    sync=False,
                )
                self.assertEqual(ws_multi["search"]["total"], 3)
                self.assertTrue(all(it["line_name"] == "veeco" for it in ws_multi["search"]["items"]))

                # Match on active_step_title (node source)
                ws_step = secretary_prep.build_workspace(
                    db,
                    store_root=store.root,
                    tab="todo",
                    query="左侧导航栏",
                    sync=False,
                )
                self.assertEqual(ws_step["search"]["total"], 1)
                step_hit = ws_step["search"]["items"][0]
                self.assertEqual(step_hit["search_match"]["snippet_source"], "node")
                self.assertIn("左侧导航栏", step_hit["search_match"]["snippet"])

                # Empty query returns search=None (backward-compatible)
                ws_empty = secretary_prep.build_workspace(
                    db,
                    store_root=store.root,
                    tab="tracking",
                    query="",
                    sync=False,
                )
                self.assertIsNone(ws_empty.get("search"))


if __name__ == "__main__":
    unittest.main()
