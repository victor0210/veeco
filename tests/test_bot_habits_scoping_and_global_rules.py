"""Unit & HTTP API tests for Bot Habits in Settings, per-Bot scoping and Global Rules live learning integration."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from workbench import (
    bot_group,
    bot_hub,
    line_routing,
    secretary_autonomy as sa,
    secretary_prep as sp,
    secretary_store as ss,
)
from workbench.server import handler
from workbench.store import Store, now


def _http_json(url: str, *, method: str = "GET", payload: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(req, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class BotHabitsScopingAndGlobalRulesTests(unittest.TestCase):
    def test_legacy_sqlite_additive_migration_adds_bot_id_without_data_loss(self):
        with tempfile.TemporaryDirectory() as td:
            db_path = Path(td) / "legacy.sqlite3"
            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE bot_habits(
                  id TEXT PRIMARY KEY,
                  line TEXT NOT NULL DEFAULT '',
                  kind TEXT NOT NULL DEFAULT 'tone',
                  title TEXT NOT NULL DEFAULT '',
                  match_json TEXT NOT NULL DEFAULT '{}',
                  instruction_text TEXT NOT NULL DEFAULT '',
                  origin TEXT NOT NULL DEFAULT 'user_explicit',
                  hit_count INTEGER NOT NULL DEFAULT 0,
                  enabled INTEGER NOT NULL DEFAULT 1,
                  created_at INTEGER NOT NULL,
                  updated_at INTEGER NOT NULL
                );
                CREATE TABLE bot_habit_revisions(
                  id TEXT PRIMARY KEY,
                  habit_id TEXT NOT NULL DEFAULT '',
                  target_kind TEXT NOT NULL DEFAULT 'habit',
                  line TEXT NOT NULL DEFAULT '',
                  op TEXT NOT NULL DEFAULT 'edit',
                  source_origin TEXT NOT NULL DEFAULT 'user_explicit',
                  before_json TEXT NOT NULL DEFAULT '{}',
                  after_json TEXT NOT NULL DEFAULT '{}',
                  reason TEXT NOT NULL DEFAULT '',
                  lesson_text TEXT NOT NULL DEFAULT '',
                  prevent_pattern TEXT NOT NULL DEFAULT '',
                  lesson_enabled INTEGER NOT NULL DEFAULT 1,
                  created_at INTEGER NOT NULL
                );
                INSERT INTO bot_habits VALUES('hab_legacy_1','','tone','结论先行','{}','结论先行','user_explicit',3,1,100,100);
                """
            )
            ss.ensure_schema_columns(conn)
            conn.commit()
            row = conn.execute("SELECT id, bot_id, title FROM bot_habits WHERE id='hab_legacy_1'").fetchone()
            self.assertEqual(row, ("hab_legacy_1", "", "结论先行"))
            rev_cols = {r[1] for r in conn.execute("PRAGMA table_info(bot_habit_revisions)").fetchall()}
            self.assertIn("bot_id", rev_cols)
            conn.close()

    def test_per_bot_habit_isolation_and_global_inheritance_in_prompts(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td))
            with store.tx() as db:
                sub = bot_group.create_member(db, {"name": "数据盯盘", "role": "数据核对", "color": "mint"})
                sub_id = sub["id"]
                other = bot_group.create_member(db, {"name": "客服助手", "role": "工单跟进", "color": "peach"})
                other_id = other["id"]

                # 1. Global tone habit (bot_id='') -> inherited by all Bots
                ss.create_habit(db, {
                    "kind": "tone",
                    "bot_id": "",
                    "title": "全组通用：去掉寒暄客套",
                    "instruction_text": "全组通用：去掉寒暄客套",
                })
                # 2. Sub-Bot exclusive habit -> only injected for sub_id, never for master or other_id
                ss.create_habit(db, {
                    "kind": "tone",
                    "bot_id": sub_id,
                    "title": "数据汇报必附 SQL 时间口径",
                    "instruction_text": "数据汇报必附 SQL 时间口径",
                })
                # 3. Other sub-Bot exclusive habit
                ss.create_habit(db, {
                    "kind": "tone",
                    "bot_id": other_id,
                    "title": "回复客户保持温和致歉开场",
                    "instruction_text": "回复客户保持温和致歉开场",
                })

                sub_tones = sa.get_active_tone_instructions(db, bot_id=sub_id, limit=5)
                self.assertEqual(sub_tones[0], "数据汇报必附 SQL 时间口径")
                self.assertIn("全组通用：去掉寒暄客套", sub_tones)
                self.assertNotIn("回复客户保持温和致歉开场", sub_tones)

                master_tones = sa.get_active_tone_instructions(db, bot_id="master", limit=5)
                self.assertIn("全组通用：去掉寒暄客套", master_tones)
                self.assertNotIn("数据汇报必附 SQL 时间口径", master_tones)
                self.assertNotIn("回复客户保持温和致歉开场", master_tones)

                # Prompt summary for sub-Bot resolves bot_id cleanly
                prompt = bot_hub.build_bot_prompt_summary(
                    db, store.root, focused_context={"bot_id": sub_id}
                )
                self.assertIn("数据汇报必附 SQL 时间口径", prompt)
                self.assertNotIn("回复客户保持温和致歉开场", prompt)

                # Natural-language tone command in sub-Bot chat binds to sub_id
                nl = bot_hub.try_apply_nl_policy_command(
                    db, "回老板先列核心指标环比", line="", bot_id=sub_id
                )
                self.assertIsNotNone(nl)
                self.assertEqual(nl["habit"]["bot_id"], sub_id)
                self.assertIn("「设置 → Bot 习惯」", nl["reply"])

    def test_routing_corrections_and_task_tips_endpoints(self):
        from workbench.store import digest
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td))
            with store.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-habits-test"), now() + 900))
                db.execute(
                    "INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,?,?)",
                    ("veeco", "Veeco", 0, 1),
                )
                db.execute(
                    "INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,?,?)",
                    ("vmeg", "VMEG", 0, 1),
                )
                line_routing.record_routing_correction(
                    db,
                    "字幕精修导出偶发时间轴偏移",
                    "veeco",
                    "vmeg",
                    item_id="t_demo_1",
                )
                db.execute(
                    "INSERT INTO tips(id,line,flow,origin,advice,state,created) VALUES(?,?,?,?,?,?,?)",
                    ("tip_demo_1", "veeco", "build", None, "UI 改动前先核对全站零裸 select 与亮暗双主题", "active", now()),
                )

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            opener = build_opener(ProxyHandler({}))
            try:
                req_pair = Request(
                    f"{base}/api/pair",
                    data=json.dumps({"code": "bot-habits-test", "device": "habits-test"}).encode("utf-8"),
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with opener.open(req_pair, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    raw_cookie = resp.headers.get("Set-Cookie") or ""
                    auth_headers = {"Cookie": raw_cookie.split(";", 1)[0]}

                code, ws = _http_json(f"{base}/api/bot/v4/workspace", headers=auth_headers)
                self.assertEqual(code, 200)
                corrs = ws.get("routing_corrections") or []
                self.assertEqual(len(corrs), 1)
                self.assertEqual(corrs[0]["to_line"], "vmeg")
                self.assertEqual(corrs[0]["to_name"], "VMEG")
                self.assertTrue(len(corrs[0]["terms"]) >= 1)

                tips = ws.get("task_tips") or []
                self.assertTrue(any(tp["id"] == "tip_demo_1" for tp in tips))
                _, filtered_ws = _http_json(f"{base}/api/bot/v4/workspace?line=vmeg", headers=auth_headers)
                self.assertEqual(filtered_ws["task_tips"], [])
                _, rules_ws = _http_json(f"{base}/api/bot/v4/workspace?line=vmeg&rules=1", headers=auth_headers)
                self.assertEqual(rules_ws["line"], "vmeg")
                self.assertEqual(rules_ws["task_tips"][0]["id"], "tip_demo_1")

                # Parse natural habit with bot_id
                p_code, parsed = _http_json(
                    f"{base}/api/bot/habits/parse",
                    method="POST",
                    payload={"text": "对同事直接给结论", "line": "veeco", "bot_id": "master"},
                    headers=auth_headers,
                )
                self.assertEqual(p_code, 200)
                self.assertEqual(parsed["draft"]["bot_id"], "master")

                cid = corrs[0]["id"]
                correction_url = f"{base}/api/bot/routing-corrections/{cid}"
                retained, dropped, *_ = corrs[0]["editable_terms"]
                patch = {"to_line": "veeco", "terms": [retained], "revision": corrs[0]["revision"]}
                status, updated = _http_json(correction_url, method="PATCH", payload=patch, headers=auth_headers)
                self.assertEqual(status, 200)
                self.assertEqual(updated["routing_corrections"][0]["terms"], [retained])
                self.assertEqual(updated["routing_corrections"][0]["to_line"], "veeco")
                self.assertEqual(_http_json(correction_url, method="PATCH", payload=patch, headers=auth_headers)[0], 409)
                with store.read() as db:
                    weights = line_routing._load_corrections(db)["token_weights"]
                    self.assertEqual(weights[retained], {"veeco": 1.4})
                    self.assertNotIn(dropped, weights)

                # Delete the corrected rule and roll back its remaining weight.
                d_code, d_res = _http_json(
                    correction_url,
                    method="DELETE",
                    headers=auth_headers,
                )
                self.assertEqual(d_code, 200)
                self.assertTrue(d_res["deleted"])
                self.assertEqual(len(d_res["routing_corrections"]), 0)
                with store.read() as db:
                    self.assertNotIn(retained, line_routing._load_corrections(db)["token_weights"])

                # Disable task tip removes it from active/trial workspace list
                t_code, t_res = _http_json(
                    f"{base}/api/bot/task-tips/tip_demo_1/disable",
                    method="POST",
                    payload={},
                    headers=auth_headers,
                )
                self.assertEqual(t_code, 200)
                self.assertTrue(t_res["ok"])

                _, ws_after = _http_json(f"{base}/api/bot/v4/workspace", headers=auth_headers)
                self.assertFalse(any(tp["id"] == "tip_demo_1" for tp in (ws_after.get("task_tips") or [])))
            finally:
                srv.shutdown()
                srv.server_close()

    def test_frontend_bot_habits_in_settings_only_and_removed_right_rail_footer(self):
        static = Path(__file__).resolve().parents[1] / "static"
        bot_js = (static / "bot.js").read_text(encoding="utf-8")
        app_js = (static / "app.js").read_text(encoding="utf-8")
        views_js = (static / "views.js").read_text(encoding="utf-8")
        self.assertNotIn("_renderBotTopbarHabitsBtnHtml", bot_js)
        self.assertNotIn("bot-tb-habits", bot_js)
        self.assertIn('class="ap-sqm-row" data-cmd="botopenrules" data-key="bot"', app_js)
        self.assertIn("navLabel:viewUiText('Bot 习惯')", views_js)
        self.assertIn("'botopenrules','bot'", views_js)
        self.assertIn("'botopenrules','global'", views_js)
        # Right-rail footer habits button is removed from _renderBotLeftRailHtml
        rail_fn_start = bot_js.index("function _renderBotLeftRailHtml()")
        rail_fn_end = bot_js.index("function ", rail_fn_start + 30)
        rail_block = bot_js[rail_fn_start:rail_fn_end]
        self.assertNotIn("习惯与规则", rail_block)
        self.assertNotIn('data-cmd="botopenrules"', rail_block)
        # Dual-tab structure & weakened memory fold exist
        self.assertIn('data-cmd="botrulestab" data-key="bot"', bot_js)
        self.assertIn('data-cmd="botrulestab" data-key="global"', bot_js)
        self.assertIn("近期对话上下文", bot_js)
        self.assertIn("交付与归档", bot_js)
        self.assertIn("项目自动归属", bot_js)
        self.assertIn("自动外发审批", bot_js)


if __name__ == "__main__":
    unittest.main()
