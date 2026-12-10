"""Tests for v2 shared office stations, multi-instance profiles, compatibility migration, and DeepSeek worker execution."""
import base64
import copy
import io
import json
import os
import tempfile
import unittest
from email.message import Message
from unittest.mock import patch

from remote_access import mobile_handler
from workbench import office
from workbench.agents import _finalize_stage_result, available, run_agent, work_once
from workbench.learning import choose
from workbench.server import handler, snapshot
from workbench.store import Problem, Store, claim, confirm, create_candidate, digest, finish, now, one, rows, task_action


class OfficeTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.store = Store(self.folder.name)
        self._agy_lock_patch = patch.dict(
            os.environ,
            {"APLIOT_AGY_LOCK_FILE": os.path.join(self.folder.name, "agy.lock")},
            clear=False,
        )
        self._agy_lock_patch.start()
        self.addCleanup(self._agy_lock_patch.stop)

    def tearDown(self):
        self.folder.cleanup()

    def test_defaults_v1_migration_line_isolation_and_optimistic_conflict(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('ops','客户运营')")
            layouts = office.listing(db)
            self.assertEqual(layouts["all"]["schema"], 2)
            self.assertEqual(len(layouts["all"]["stations"]), 6)
            self.assertEqual(layouts["all"]["ceo"]["alias"], "CEO")
            bed = next(d for d in layouts["all"]["decor"] if d["id"] == "d-bed-1")
            self.assertEqual((bed["gx"], bed["gy"]), (6, 11))
            self.assertIn("deepseek", layouts["all"]["profiles"])
            self.assertFalse(layouts["all"]["board_open"])
            self.assertEqual(layouts["all"]["version"], 0)
            self.assertIn("ops", layouts)

            # Seed a legacy v1 "desks" record into meta and verify smooth compatibility migration.
            v1_blob = json.dumps({
                "schema": 1,
                "version": 3,
                "theme": "midnight-lab",
                "desks": {
                    "codex": {"gx": 6, "gy": 3, "alias": "架构师C", "shirt": "#E11D48", "accessory": "crown"},
                },
            })
            db.execute("INSERT INTO meta(key,value) VALUES('office_layout:ops',?)", (v1_blob,))
            migrated = office.load_layout(db, "ops")
            self.assertEqual(migrated["version"], 3)
            self.assertEqual(migrated["theme"], "midnight-lab")
            self.assertEqual(migrated["ceo"]["accessory"], "crown")
            self.assertEqual(migrated["profiles"]["codex"]["alias"], "架构师C")
            self.assertEqual(migrated["profiles"]["codex"]["accessory"], "crown")
            self.assertEqual(migrated["profiles"]["deepseek"]["alias"], "DeepSeek")
            self.assertEqual(len(migrated["stations"]), 6)

            # Verify unmodified legacy 6-station compact coordinates auto-rebalance across full 960px room.
            legacy_6_blob = json.dumps({
                "schema": 2,
                "version": 4,
                "board_open": True,
                "stations": [
                    {"id": "ws-1", "label": "工位 A1", "gx": 5, "gy": 2},
                    {"id": "ws-2", "label": "工位 A2", "gx": 10, "gy": 2},
                    {"id": "ws-3", "label": "工位 A3", "gx": 15, "gy": 2},
                    {"id": "ws-4", "label": "工位 B1", "gx": 5, "gy": 8},
                    {"id": "ws-5", "label": "工位 B2", "gx": 10, "gy": 8},
                    {"id": "ws-6", "label": "工位 B3", "gx": 15, "gy": 8},
                ],
                "decor": [
                    {"id": "d-plant-1", "kind": "plant-monstera", "gx": 19, "gy": 2},
                    {"id": "d-book-1", "kind": "bookshelf-mini", "gx": 9, "gy": 2},
                    {"id": "d-lamp-1", "kind": "floor-lamp", "gx": 14, "gy": 2},
                    {"id": "d-bed-1", "kind": "cat-bed", "gx": 6, "gy": 11},
                ],
            })
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('office_layout:ops',?)", (legacy_6_blob,))
            rebalanced = office.load_layout(db, "ops")
            self.assertEqual(
                [(s["gx"], s["gy"]) for s in rebalanced["stations"]],
                [(6, 2), (12, 2), (18, 2), (6, 8), (12, 8), (18, 8)],
            )
            self.assertEqual(next(d for d in rebalanced["decor"] if d["id"] == "d-plant-1")["gx"], 22)
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('office_layout:ops',?)", (v1_blob,))

            # Save a custom 7-station layout + custom CEO to 'all' without affecting 'personal' or 'ops'.
            custom_all = copy.deepcopy(office.DEFAULT_LAYOUT)
            custom_all["stations"].append({"id": "ws-7", "label": "工位 C1", "gx": 5, "gy": 5})
            custom_all["ceo"] = {"alias": "主理人", "shirt": "#0891B2", "accessory": "glasses", "style_idx": 1}
            custom_all["profiles"]["deepseek"]["style_idx"] = 1
            custom_all["profiles"]["deepseek"]["action"] = "dumbbell"
            custom_all["ceo"]["action"] = "coffee"
            custom_all["pet"] = {"enabled": True, "kind": "shiba", "name": "柴柴"}
            saved_all = office.save_layout(db, {"scope": "all", "previous_version": 0, "layout": custom_all})
            self.assertEqual(saved_all["layout"]["version"], 1)
            self.assertEqual(saved_all["layout"]["ceo"]["alias"], "主理人")
            self.assertEqual(saved_all["layout"]["ceo"]["action"], "coffee")
            self.assertEqual(len(saved_all["layout"]["stations"]), 7)
            self.assertEqual(saved_all["layout"]["profiles"]["deepseek"]["style_idx"], 1)
            self.assertEqual(saved_all["layout"]["profiles"]["deepseek"]["action"], "dumbbell")
            reloaded_all = office.load_layout(db, "all")
            self.assertEqual(reloaded_all["profiles"]["deepseek"]["action"], "dumbbell")
            self.assertEqual(saved_all["office_layouts"]["personal"]["version"], 0)

            with self.assertRaises(Problem) as conflict:
                office.save_layout(db, {"scope": "all", "previous_version": 0, "layout": custom_all})
            self.assertEqual(conflict.exception.status, 409)

            with self.assertRaises(Problem) as missing_line:
                office.save_layout(db, {"scope": "nonexistent", "previous_version": 0, "layout": custom_all})
            self.assertEqual(missing_line.exception.status, 404)

            reset_res = office.save_layout(db, {"scope": "all", "previous_version": 1, "reset": True})
            self.assertEqual(reset_res["layout"]["version"], 2)
            self.assertEqual(len(reset_res["layout"]["stations"]), 6)

    def test_validation_rejects_bad_station_counts_overlaps_and_profiles(self):
        bad_cases = []

        too_few_stations = copy.deepcopy(office.DEFAULT_LAYOUT)
        too_few_stations["stations"] = too_few_stations["stations"][:1]
        bad_cases.append(("few_stations", too_few_stations))

        too_many_stations = copy.deepcopy(office.DEFAULT_LAYOUT)
        for idx in range(7, 11):
            too_many_stations["stations"].append({"id": f"ws-{idx}", "label": f"S{idx}", "gx": 5, "gy": 5})
        bad_cases.append(("many_stations", too_many_stations))

        overlap_stations = copy.deepcopy(office.DEFAULT_LAYOUT)
        overlap_stations["stations"][1]["gx"] = 6
        overlap_stations["stations"][1]["gy"] = 3
        bad_cases.append(("overlap", overlap_stations))

        oob_station = copy.deepcopy(office.DEFAULT_LAYOUT)
        oob_station["stations"][0]["gx"] = 21
        bad_cases.append(("station_oob", oob_station))

        missing_profile = copy.deepcopy(office.DEFAULT_LAYOUT)
        del missing_profile["profiles"]["deepseek"]
        bad_cases.append(("missing_profile", missing_profile))

        bad_style = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_style["profiles"]["codex"]["style_idx"] = 9
        bad_cases.append(("bad_style_idx", bad_style))

        bad_action = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_action["profiles"]["codex"]["action"] = "flying"
        bad_cases.append(("bad_profile_action", bad_action))

        bad_ceo_style = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_ceo_style["ceo"]["style_idx"] = 5
        bad_cases.append(("bad_ceo_style", bad_ceo_style))

        bad_ceo_shirt = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_ceo_shirt["ceo"]["shirt"] = "invalid-color"
        bad_cases.append(("bad_ceo_shirt", bad_ceo_shirt))

        bad_neon = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_neon["decor"].append({"id": "n2", "kind": "neon-sign", "gx": 8, "gy": 5})
        bad_cases.append(("neon_floor", bad_neon))

        bad_zone_slot = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_zone_slot["zones"] = [{"id": "north", "label": "北翼", "kind": "lab"}]
        bad_cases.append(("bad_zone_slot", bad_zone_slot))

        bad_zone_dup = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_zone_dup["zones"] = [
            {"id": "west", "label": "西一", "kind": "meeting"},
            {"id": "west", "label": "西二", "kind": "lab"},
        ]
        bad_cases.append(("bad_zone_dup", bad_zone_dup))

        bad_zone_kind = copy.deepcopy(office.DEFAULT_LAYOUT)
        bad_zone_kind["zones"] = [{"id": "east", "label": "东翼", "kind": "kitchen"}]
        bad_cases.append(("bad_zone_kind", bad_zone_kind))

        with self.store.tx() as db:
            for label, bad in bad_cases:
                with self.subTest(label=label):
                    with self.assertRaises(Problem) as exc:
                        office.save_layout(db, {"scope": "all", "previous_version": 0, "layout": bad})
                    self.assertEqual(exc.exception.status, 400)

            # Verify default campus zones (west cafe, east gym, south garden) + legacy inheritance + all 7 kinds
            base_def = office.load_layout(db, "all")
            self.assertEqual([(z["id"], z["kind"]) for z in base_def["zones"]], [("west", "cafe"), ("east", "gym"), ("south", "garden")])

            legacy_no_zones = copy.deepcopy(office.DEFAULT_LAYOUT)
            del legacy_no_zones["zones"]
            merged = office._merge_default(legacy_no_zones)
            self.assertEqual([(z["id"], z["kind"]) for z in merged["zones"]], [("west", "cafe"), ("east", "gym"), ("south", "garden")])

            good_zones = copy.deepcopy(office.DEFAULT_LAYOUT)
            good_zones["zones"] = [
                {"id": "west", "label": "极客咖啡", "kind": "archive"},
                {"id": "east", "label": "研发东翼", "kind": "lab"},
                {"id": "south", "label": "星光花园", "kind": "garden"},
            ]
            saved_z = office.save_layout(db, {"scope": "all", "previous_version": 0, "layout": good_zones})
            self.assertEqual(saved_z["layout"]["zones"], good_zones["zones"])
            from workbench import office_skins
            applied_z = office_skins.apply_skin(db, {"scope": "all", "previous_version": 1, "skin_id": "builtin-orbital-station", "mode": "visual"})
            self.assertEqual(applied_z["layout"]["zones"], good_zones["zones"])

            empty_zones = copy.deepcopy(applied_z["layout"])
            empty_zones["zones"] = []
            saved_empty = office.save_layout(db, {"scope": "all", "previous_version": 2, "layout": empty_zones})
            self.assertEqual(saved_empty["layout"]["zones"], [])

    def test_deepseek_first_class_runner_availability_claim_and_stages(self):
        # Bare text-only deepseek worker stays disabled unless explicitly opted in.
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "APLIOT_ENABLE_DEEPSEEK_WORKER": ""}, clear=False):
            self.assertNotIn("deepseek", available())
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-unit-test", "APLIOT_ENABLE_DEEPSEEK_WORKER": ""}, clear=False):
            self.assertNotIn("deepseek", available())
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-unit-test", "APLIOT_ENABLE_DEEPSEEK_WORKER": "1"}, clear=False):
            self.assertIn("deepseek", available())

        with self.store.tx() as db:
            c1 = create_candidate(db, dict(line="personal", title="方案草案1", flow="brief", agent="deepseek", reviewer="deepseek"))
            c2 = create_candidate(db, dict(line="personal", title="方案草案2", flow="brief", agent="deepseek", reviewer="deepseek"))
            confirm(db, [dict(id=c1, version=1), dict(id=c2, version=1)])

        replies = [
            {"choices": [{"message": {"content": "初稿方案内容"}}]},
            {"choices": [{"message": {"content": '{"pass": true, "output": "条款全部满足"}'}}]},
            {"choices": [{"message": {"content": "第二份初稿"}}]},
            {"choices": [{"message": {"content": '说明如下：\n```json\n{"pass": true, "output": "第二份验收通过"}\n```'}}]},
        ]
        seen_models = []

        def fake_chat(payload, **_kwargs):
            seen_models.append(payload["model"])
            return replies.pop(0)

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-unit-test", "APLIOT_DEEPSEEK_MODEL": "deepseek-chat"}):
            with patch("workbench.agents.deepseek_bridge.call_deepseek_chat", side_effect=fake_chat):
                for _ in range(4):
                    self.assertTrue(work_once(self.store, {"deepseek"}))
                self.assertFalse(work_once(self.store, {"deepseek"}))

        with self.store.tx() as db:
            rows_done = db.execute("SELECT id, status FROM tasks ORDER BY id").fetchall()
            self.assertEqual([r["status"] for r in rows_done], ["done", "done"])
            # Revoked ownership before DeepSeek run fails closed with 409 Problem.
            with self.assertRaises(Problem) as revoked:
                run_agent({"runner": "deepseek", "phase": "交付草稿", "title": "x", "body": "b", "criteria": "c",
                           "previous": [], "materials": [], "notes": [], "shared": []}, lambda: False)
            self.assertEqual(revoked.exception.status, 409)
        self.assertEqual(len(seen_models), 4)

    def test_http_office_routes_and_mobile_handler_allowlist(self):
        cls = handler(self.store)

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(payload is not None)
            return captured[0]

        code, _, _, _ = invoke("/api/office/layout", {"scope": "all", "previous_version": 0, "reset": True})
        self.assertEqual(code, 401)

        code, raw_js, _, _ = invoke("/office.js")
        self.assertEqual(code, 200)
        self.assertIn(b"officeView", raw_js)
        code, raw_spr, _, _ = invoke("/sprites.js")
        self.assertEqual(code, 200)
        self.assertIn(b"PixelSprites", raw_spr)

        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("office-code"), now() + 300))
        code, _, _, hdrs = invoke("/api/pair", {"code": "office-code"})
        self.assertEqual(code, 200)
        cookie_val = hdrs["Set-Cookie"].split(";", 1)[0]

        code, state, _, _ = invoke("/api/state", cookie=cookie_val)
        self.assertEqual(code, 200)
        self.assertIn("office_layouts", state)
        self.assertEqual(len(state["office_layouts"]["all"]["stations"]), 6)

        mcls = mobile_handler(self.store, "owner@example.com")
        for mpath in ("/office.js", "/sprites.js"):
            mh = object.__new__(mcls)
            mh.path = mpath
            mh.headers = Message()
            mh.headers["Tailscale-User-Login"] = "owner@example.com"
            mh.rfile = io.BytesIO()
            status = []
            mh.reply = lambda c, *a, **kw: status.append(c)
            mh.safe(False)
            self.assertEqual(status[0], 200)

    def test_scheduling_order_need_input_fast_block_last_start_and_full_exec_flags(self):
        with self.store.tx() as db:
            self.assertEqual(choose(db, "personal", "brief", 0, {"deepseek", "antigravity", "codex"}), "codex")
            self.assertEqual(choose(db, "personal", "brief", 0, {"antigravity", "deepseek"}), "antigravity")

            cid = create_candidate(db, dict(
                line="personal",
                title="查询今日天气",
                body="看看今天天气如何",
                flow="brief",
                agent="auto",
                reviewer="auto",
            ))
            confirm(db, [dict(id=cid, version=1)])
            job0 = claim(db, {"codex", "deepseek"})
            self.assertEqual(job0["runner"], "codex")
            state_running = snapshot(db)
            t_running = next(t for t in state_running["tasks"] if t["id"] == cid)
            self.assertEqual(t_running["last_start"], "交付草稿 · codex")

            finish(db, job0, {"output": "### 阶段说明\n缺少私有条件，无法查实。"})
            job1 = claim(db, {"codex", "deepseek"})
            long_verdict = "## 验收未通过\n" + ("缺少私有参数或凭据，建议用户补充确认。" * 35)
            self.assertGreater(len(long_verdict), 650)
            finish(db, job1, {"pass": False, "need_input": True, "output": long_verdict})

            task = one(db, "SELECT * FROM tasks WHERE id=?", (cid,))
            self.assertEqual(task["status"], "blocked")
            self.assertEqual(task["stage"], 0)
            self.assertGreater(len(task["reason"]), 600)
            # Preserved stage 0 draft for drawer & theater inspection instead of deleting steps.
            saved_steps = rows(db, "SELECT * FROM steps WHERE task=?", (cid,))
            self.assertEqual(len(saved_steps), 1)
            self.assertEqual(saved_steps[0]["stage"], 0)

            task_action(db, cid, "material", {"revision": task["revision"], "body": "已补充说明"})
            rev2 = one(db, "SELECT revision FROM tasks WHERE id=?", (cid,))["revision"]
            task_action(db, cid, "resume", {"revision": rev2})
            reclaimed = claim(db, {"codex"})
            self.assertEqual(reclaimed["previous"], [])
            finish(db, reclaimed, {"output": "补充后草稿已完成。"})
            self.assertEqual(one(db, "SELECT output FROM steps WHERE task=? AND stage=0", (cid,))["output"], "补充后草稿已完成。")
            job_pass = claim(db, {"codex"})
            finish(db, job_pass, {"pass": True, "output": "条款全部通过"})
            snap_done = snapshot(db)
            t_done = next(t for t in snap_done["tasks"] if t["id"] == cid)
            self.assertEqual(t_done["delivery_excerpt"], "补充后草稿已完成。")
            self.assertIsNotNone(t_done["delivered_at"])

        # Verify _finalize_stage_result extracts valid JSON from wrapped prose, including literal newlines.
        parsed_review = _finalize_stage_result('核验完毕如下：\n{"pass": true, "need_input": false, "output": "OK"}\n以上', True)
        self.assertTrue(parsed_review["pass"])
        self.assertFalse(parsed_review["need_input"])
        parsed_multiline = _finalize_stage_result('{"pass": true, "need_input": false, "output": "第一行\n第二行"}', True)
        self.assertTrue(parsed_multiline["pass"])
        self.assertIn("第二行", parsed_multiline["output"])

        # Mock Popen to verify default full local execution flags and DEEPSEEK_API_KEY scrubbing vs sandbox mode.
        seen_calls = []

        class FakeProc:
            returncode = 0
            pid = 99999

            def poll(self):
                return 0

        def fake_popen(args, **kwargs):
            seen_calls.append((args, dict(kwargs.get("env") or {})))
            stderr = kwargs["stderr"]
            stderr.write(b"headless permission note")
            stderr.flush()
            return FakeProc()

        # Host DEEPSEEK_API_KEY alone must NOT hijack Codex CLI to DeepSeek bridge (prevents 400 on GPT models).
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-host-secret", "APLIOT_EXEC_MODE": ""}, clear=False):
            os.environ.pop("APLIOT_CODEX_PROVIDER", None)
            with patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                with self.assertRaises(Problem):
                    run_agent({
                        "runner": "codex", "phase": "交付草稿", "title": "x", "body": "b",
                        "criteria": "c", "previous": [], "materials": [], "notes": [], "shared": [],
                        "model_params": {"model": "gpt-6.2-astra", "effort": "high", "speed": "fast"},
                    }, lambda: True)
            cx_nat_args, cx_nat_env = seen_calls[-1]
            self.assertIn("-m", cx_nat_args)
            self.assertIn("gpt-6.2-astra", cx_nat_args)
            self.assertNotIn("APLIOT_BRIDGE_TOKEN", cx_nat_env)
            self.assertNotIn("DEEPSEEK_API_KEY", cx_nat_env)

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-host-secret", "APLIOT_CODEX_PROVIDER": "deepseek", "APLIOT_EXEC_MODE": ""}, clear=False):
            with patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                with self.assertRaises(Problem) as empty_err:
                    run_agent({
                        "runner": "antigravity", "phase": "交付草稿", "title": "x", "body": "b",
                        "criteria": "c", "previous": [], "materials": [], "notes": [], "shared": [],
                    }, lambda: True)
            agy_args, agy_env = seen_calls[-1]
            self.assertIn("--dangerously-skip-permissions", agy_args)
            self.assertIn("--disable-slash-commands", agy_args)
            self.assertNotIn("--sandbox", agy_args)
            self.assertNotIn("DEEPSEEK_API_KEY", agy_env)
            self.assertIn("headless permission note", str(empty_err.exception))

            with patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                with self.assertRaises(Problem):
                    run_agent({
                        "runner": "codex", "phase": "交付草稿", "title": "x", "body": "b",
                        "criteria": "c", "previous": [], "materials": [], "notes": [], "shared": [],
                    }, lambda: True)
            cx_args, cx_env = seen_calls[-1]
            self.assertIn("--dangerously-bypass-approvals-and-sandbox", cx_args)
            self.assertNotIn("--disable", cx_args)
            self.assertNotIn("--sandbox", cx_args)
            self.assertNotIn("DEEPSEEK_API_KEY", cx_env)
            self.assertIn("APLIOT_BRIDGE_TOKEN", cx_env)

            # Even with APLIOT_CODEX_PROVIDER=deepseek, explicit non-deepseek model must bypass DeepSeek bridge.
            with patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                with self.assertRaises(Problem):
                    run_agent({
                        "runner": "codex", "phase": "交付草稿", "title": "x", "body": "b",
                        "criteria": "c", "previous": [], "materials": [], "notes": [], "shared": [],
                        "model_params": {"model": "gpt-6.2-astra"},
                    }, lambda: True)
            cx_gpt_args, cx_gpt_env = seen_calls[-1]
            self.assertIn("gpt-6.2-astra", cx_gpt_args)
            self.assertNotIn("APLIOT_BRIDGE_TOKEN", cx_gpt_env)

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-host-secret", "APLIOT_CODEX_PROVIDER": "deepseek", "APLIOT_EXEC_MODE": "sandbox"}, clear=False):
            with patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                with self.assertRaises(Problem):
                    run_agent({
                        "runner": "codex", "phase": "交付草稿", "title": "x", "body": "b",
                        "criteria": "c", "previous": [], "materials": [], "notes": [], "shared": [],
                    }, lambda: True)
            sb_args, _ = seen_calls[-1]
            self.assertIn("--sandbox", sb_args)
            self.assertIn("read-only", sb_args)
            self.assertIn("shell_tool", sb_args)

    def test_omni_image_upload_isolation_routing_and_sandbox_override(self):
        cls = handler(self.store)

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(payload is not None)
            return captured[0]

        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        b64_png = "data:image/png;base64," + base64.b64encode(png_1px).decode("ascii")

        code, _, _, _ = invoke("/api/office/upload", {"line": "personal", "filename": "a.png", "data_base64": b64_png})
        self.assertEqual(code, 401)

        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('ops','客户运营')")
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("up-code"), now() + 300))
        code, _, _, hdrs = invoke("/api/pair", {"code": "up-code"})
        self.assertEqual(code, 200)
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]

        code, bad_res, _, _ = invoke("/api/office/upload", {
            "line": "personal",
            "filename": "bad.svg",
            "data_base64": base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode("ascii"),
        }, cookie=cookie)
        self.assertEqual(code, 400)
        self.assertIn("PNG", bad_res["error"])

        code, up, _, _ = invoke("/api/office/upload", {
            "line": "personal", "filename": "../shot.png", "data_base64": b64_png,
        }, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(up["filename"], "shot.png")
        self.assertEqual(up["mime"], "image/png")
        self.assertEqual(up["url"], f"/api/office/upload/{up['id']}")
        self.assertNotIn("path", up)

        code, raw_img, mime, _ = invoke(up["url"], cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(mime, "image/png")
        self.assertEqual(raw_img, png_1px)

        # Cross-line isolation: attachment uploaded under 'personal' cannot bind to 'ops'.
        code, cross_err, _, _ = invoke("/api/candidate/run", {
            "line": "ops", "title": "跨线测试", "body": "b", "flow": "brief",
            "criteria": "c", "agent": "auto", "reviewer": "auto",
            "attachments": [up["id"]], "exec_mode": "sandbox", "request_id": "cross-1",
        }, cookie=cookie)
        self.assertEqual(code, 403)
        self.assertIn("组织线", cross_err["error"])

        code, created, _, _ = invoke("/api/candidate/run", {
            "line": "personal", "title": "识图任务", "body": "分析这张图", "flow": "brief",
            "criteria": "c", "agent": "auto", "reviewer": "auto",
            "attachments": [up["id"]], "exec_mode": "sandbox", "request_id": "img-ok-1",
        }, cookie=cookie)
        self.assertEqual(code, 200)
        tid = created["id"]

        code, state, _, _ = invoke("/api/state", cookie=cookie)
        self.assertEqual(code, 200)
        t_snap = next(t for t in state["tasks"] if t["id"] == tid)
        self.assertEqual(t_snap["exec_mode"], "sandbox")
        self.assertEqual(t_snap["attachments"][0]["url"], up["url"])
        self.assertNotIn("path", t_snap["attachments"][0])

        code, t_detail, _, _ = invoke(f"/api/task/{tid}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(t_detail["exec_mode"], "sandbox")
        self.assertEqual(t_detail["attachments"][0]["url"], up["url"])

        with self.store.tx() as db:
            db.execute("UPDATE tasks SET priority=9 WHERE id=?", (tid,))
            job = claim(db, {"codex", "antigravity"})
        self.assertEqual(job["id"], tid)
        self.assertEqual(job["runner"], "antigravity")
        self.assertEqual(job["exec_mode"], "sandbox")
        self.assertTrue(os.path.isfile(job["attachments"][0]["path"]))

        seen = []

        class FakeProc:
            returncode = 0
            pid = 99998

            def poll(self):
                return 0

        def fake_popen(args, **kwargs):
            st = kwargs.get("stdin")
            stdin_txt = ""
            if st is not None:
                pos = st.tell()
                st.seek(0)
                stdin_txt = st.read().decode("utf-8", "replace")
                st.seek(pos)
            seen.append((args, stdin_txt))
            kwargs["stderr"].write(b"sandbox check")
            kwargs["stderr"].flush()
            return FakeProc()

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-host", "APLIOT_CODEX_PROVIDER": "deepseek", "APLIOT_EXEC_MODE": "full"}, clear=False):
            with patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                with self.assertRaises(Problem):
                    run_agent({**job, "runner": "codex"}, lambda: True)
        cx_sb_args, cx_sb_stdin = seen[-1]
        self.assertIn("--sandbox", cx_sb_args)
        self.assertIn("read-only", cx_sb_args)
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", cx_sb_args)
        self.assertIn("att-0.png", cx_sb_stdin)

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "APLIOT_EXEC_MODE": "full"}, clear=False):
            with patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                with self.assertRaises(Problem):
                    run_agent({**job, "runner": "codex"}, lambda: True)
        cx_native_args, _ = seen[-1]
        self.assertIn("-i", cx_native_args)
        self.assertTrue(any("att-0.png" in str(x) for x in cx_native_args))

    def test_archive_unarchive_tasks_candidates_threads_and_guards(self):
        from workbench import agent_core
        from workbench.mcp_server import ScopedToolbox

        cls = handler(self.store)

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(payload is not None)
            return captured[0]

        code, _, _, _ = invoke("/api/archive", {"kind": "task", "id": "x", "archived": True})
        self.assertEqual(code, 401)

        with self.store.tx() as db:
            cid_pending = create_candidate(db, dict(line="personal", title="待审归档候选", body="待审正文"))
            tid_queued = create_candidate(db, dict(line="personal", title="运行中不可归档", body="b"))
            tid_paused = create_candidate(db, dict(line="personal", title="已暂停可归档", body="b"))
            tid_done = create_candidate(db, dict(line="personal", title="已交付可归档", body="逐字交付正文", flow="archive"))
            confirm(db, [dict(id=tid_queued, version=1), dict(id=tid_paused, version=1), dict(id=tid_done, version=1)])
            paused_row = one(db, "SELECT revision FROM tasks WHERE id=?", (tid_paused,))
            task_action(db, tid_paused, "pause", {"revision": paused_row["revision"]})
            db.execute("UPDATE tasks SET priority=9 WHERE id=?", (tid_done,))
            j0 = claim(db, {"local"})
            self.assertEqual(j0["id"], tid_done)
            finish(db, j0, {"output": "逐字交付正文"})
            j1 = claim(db, {"local"})
            self.assertEqual(j1["id"], tid_done)
            finish(db, j1, {"pass": True, "output": "逐字一致"})
            th = agent_core.create_thread(db, line="personal", title="可归档会话")
            thread_id = th["id"]
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("arch-code"), now() + 300))

        code, _, _, hdrs = invoke("/api/pair", {"code": "arch-code"})
        self.assertEqual(code, 200)
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]

        # Queued / active task must reject archiving with 409.
        code, q_err, _, _ = invoke("/api/archive", {"kind": "task", "id": tid_queued, "archived": True}, cookie=cookie)
        self.assertEqual(code, 409)
        self.assertIn("暂停", q_err["error"])

        # Archive done task (idempotent), paused task, pending candidate, and thread.
        code, a1, _, _ = invoke("/api/archive", {"kind": "task", "id": tid_done, "archived": True}, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(a1["archived"] and a1["archived_at"] > 0)
        code, a2, _, _ = invoke("/api/archive", {"kind": "task", "id": tid_done, "archived": True}, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(a2["archived_at"], a1["archived_at"])

        for k, item_id in (("task", tid_paused), ("candidate", cid_pending), ("thread", thread_id)):
            code, res, _, _ = invoke("/api/archive", {"kind": k, "id": item_id, "archived": True}, cookie=cookie)
            self.assertEqual(code, 200)
            self.assertTrue(res["archived"] and res["archived_at"] > 0)

        # Verify state, task detail, threads list & detail reflect archived_at.
        code, state, _, _ = invoke("/api/state", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(next(c for c in state["candidates"] if c["id"] == cid_pending)["archived_at"] > 0)
        self.assertTrue(next(t for t in state["tasks"] if t["id"] == tid_done)["archived_at"] > 0)
        self.assertEqual(next(t for t in state["tasks"] if t["id"] == tid_queued)["archived_at"], 0)
        self.assertTrue(next(t for t in state["agent_threads"] if t["id"] == thread_id)["archived_at"] > 0)

        code, tdetail, _, _ = invoke(f"/api/task/{tid_done}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(tdetail["archived_at"], a1["archived_at"])

        code, th_list, _, _ = invoke("/api/agent/threads", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(next(t for t in th_list["threads"] if t["id"] == thread_id)["archived_at"] > 0)

        code, th_detail, _, _ = invoke(f"/api/agent/thread/{thread_id}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(th_detail["archived_at"] > 0)

        # ensure_thread skips archived threads; ScopedToolbox hides archived from lists & exposes no archive tool.
        with self.store.tx() as db:
            fresh_th = agent_core.ensure_thread(db, line="personal")
            self.assertNotEqual(fresh_th["id"], thread_id)
            self.assertEqual(fresh_th["archived_at"], 0)

        toolbox = ScopedToolbox(self.store, line="personal")
        schema_names = {s["function"]["name"] for s in toolbox.schemas()}
        self.assertFalse(any("archive" in name for name in schema_names))
        brief = toolbox.call("get_workspace_briefing", {})
        self.assertEqual(brief["counts"]["pending_candidates"], 0)
        self.assertEqual(brief["counts"]["done"], 0)
        self.assertEqual([c["id"] for c in toolbox.call("list_candidates", {})["candidates"]], [])
        self.assertEqual([t["id"] for t in toolbox.call("list_tasks", {"status_filter": "all"})["tasks"]], [tid_queued])
        inspected_task = toolbox.call("inspect_task", {"task_id": tid_done})
        self.assertTrue(inspected_task["archived_at"] > 0)
        inspected_cand = toolbox.call("inspect_candidate", {"candidate_id": cid_pending})
        self.assertTrue(inspected_cand["archived_at"] > 0)

        # Resuming the archived paused task clears its archive flag automatically.
        with self.store.tx() as db:
            rev = one(db, "SELECT revision FROM tasks WHERE id=?", (tid_paused,))["revision"]
            task_action(db, tid_paused, "resume", {"revision": rev})
        code, paused_detail, _, _ = invoke(f"/api/task/{tid_paused}", cookie=cookie)
        self.assertEqual(paused_detail["archived_at"], 0)

        # Explicit restore unarchives done task, candidate, and thread.
        for k, item_id in (("task", tid_done), ("candidate", cid_pending), ("thread", thread_id)):
            code, res, _, _ = invoke("/api/archive", {"kind": k, "id": item_id, "archived": False}, cookie=cookie)
            self.assertEqual(code, 200)
            self.assertFalse(res["archived"])
            self.assertEqual(res["archived_at"], 0)

    def test_task_ack_signoff_idempotency_guards_and_feedback_auto_ack(self):
        from workbench.mcp_server import ScopedToolbox

        cls = handler(self.store)

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(payload is not None)
            return captured[0]

        code, _, _, _ = invoke("/api/task/ack", {"id": "x", "acked": True})
        self.assertEqual(code, 401)

        with self.store.tx() as db:
            tid_queued = create_candidate(db, dict(line="personal", title="队列任务不可签收", body="b"))
            tid_done1 = create_candidate(db, dict(line="personal", title="待验收交付1", body="正文1", flow="archive"))
            tid_done2 = create_candidate(db, dict(line="personal", title="待验收交付2", body="正文2", flow="archive"))
            confirm(db, [dict(id=tid_queued, version=1), dict(id=tid_done1, version=1), dict(id=tid_done2, version=1)])
            for tid, body in ((tid_done1, "正文1"), (tid_done2, "正文2")):
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (tid,))
                j0 = claim(db, {"local"})
                self.assertEqual(j0["id"], tid)
                finish(db, j0, {"output": body})
                j1 = claim(db, {"local"})
                self.assertEqual(j1["id"], tid)
                finish(db, j1, {"pass": True, "output": "通过"})
                db.execute("UPDATE tasks SET priority=1 WHERE id=?", (tid,))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("ack-code"), now() + 300))

        code, _, _, hdrs = invoke("/api/pair", {"code": "ack-code"})
        self.assertEqual(code, 200)
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]

        # Non-done task cannot be acknowledged (409).
        code, q_err, _, _ = invoke("/api/task/ack", {"id": tid_queued, "acked": True}, cookie=cookie)
        self.assertEqual(code, 409)
        self.assertIn("已交付", q_err["error"])

        # Snapshot includes t.created and acked_at == 0 for freshly finished done tasks.
        code, state, _, _ = invoke("/api/state", cookie=cookie)
        self.assertEqual(code, 200)
        snap1 = next(t for t in state["tasks"] if t["id"] == tid_done1)
        self.assertGreater(snap1["created"], 0)
        self.assertEqual(snap1["acked_at"], 0)

        # Explicit ack is idempotent and preserves first acked_at timestamp.
        code, k1, _, _ = invoke("/api/task/ack", {"id": tid_done1, "acked": True}, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertTrue(k1["acked"] and k1["items"][0]["acked_at"] > 0)
        code, k2, _, _ = invoke("/api/task/ack", {"id": tid_done1, "acked": True}, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(k2["items"][0]["acked_at"], k1["items"][0]["acked_at"])

        code, d1, _, _ = invoke(f"/api/task/{tid_done1}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(d1["acked_at"], k1["items"][0]["acked_at"])

        # Submitting feedback on tid_done2 automatically marks it reviewed/acked.
        code, _, _, _ = invoke("/api/feedback", {"id": tid_done2, "version": 0, "rating": "useful", "lesson": "保持"}, cookie=cookie)
        self.assertEqual(code, 200)
        code, state2, _, _ = invoke("/api/state", cookie=cookie)
        self.assertGreater(next(t for t in state2["tasks"] if t["id"] == tid_done2)["acked_at"], 0)
        code, d2, _, _ = invoke(f"/api/task/{tid_done2}", cookie=cookie)
        self.assertGreater(d2["acked_at"], 0)

        # Undo + batch ack works cleanly.
        code, undo_res, _, _ = invoke("/api/task/ack", {"ids": [tid_done1], "acked": False}, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(undo_res["items"][0]["acked_at"], 0)
        code, batch_res, _, _ = invoke("/api/task/ack", {"ids": [tid_done1, tid_done2], "acked": True}, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(len(batch_res["items"]), 2)
        self.assertTrue(all(x["acked_at"] > 0 for x in batch_res["items"]))

        # AI toolbox remains read-only/draft-only with no ack mutation tool.
        toolbox = ScopedToolbox(self.store, line="personal")
        self.assertFalse(any("ack" in s["function"]["name"] for s in toolbox.schemas()))

    def test_build_prompt_concise_structure_and_reviewer_tolerance(self) -> None:
        from workbench.agents import _build_prompt

        job = {
            "title": "看看今天什么天气",
            "body": "看看今天什么天气",
            "criteria": "给出结论和出行建议",
            "phase": "draft",
            "previous": "",
            "materials": [],
            "notes": [],
            "shared": [],
        }
        worker_prompt = _build_prompt(job, full_local=True, last=False, prompt_atts=[])
        self.assertNotIn("第 1 行直接写 `**核心结论**`", worker_prompt)
        self.assertIn("### 依据与备注", worker_prompt)
        self.assertIn("curl", worker_prompt)
        self.assertIn("**加粗**", worker_prompt)
        self.assertNotIn("==高亮重点==", worker_prompt)
        self.assertIn("```diff", worker_prompt)
        self.assertIn("![图注]", worker_prompt)

        job_review = dict(
            job,
            phase="review",
            previous="**核心结论**：今天成都阴天为主。\n\n- 温度 9-14°C\n\n### 依据与备注\n- 来源：Open-Meteo",
        )
        reviewer_prompt = _build_prompt(job_review, full_local=True, last=True, prompt_atts=[])
        self.assertIn("未贴出原始 curl 命令", reviewer_prompt)
        self.assertIn("视为有效证据", reviewer_prompt)
        self.assertIn('"pass":true', reviewer_prompt)

    def test_agent_generated_local_image_capture_and_path_traversal_guard(self) -> None:
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from workbench import agents, uploads
        from workbench.store import confirm, create_candidate, one

        png_1px = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\xdac`\x00\x00"
            b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        with tempfile.TemporaryDirectory() as outer_dir:
            outer = Path(outer_dir)
            (outer / "escape.png").write_bytes(png_1px)
            job_dir = outer / "job"
            job_dir.mkdir()
            (job_dir / "chart.png").write_bytes(png_1px)
            (job_dir / "fake.png").write_text("not-a-png", encoding="utf-8")

            md = "\n".join([
                "**核心结论**：已生成图表。",
                "![趋势图](chart.png)",
                "![越界](../escape.png)",
                "![伪造](fake.png)",
                "![外链](https://example.com/a.png)",
            ])
            collected = agents._collect_local_images(md, job_dir)
            self.assertEqual(len(collected), 1)
            self.assertEqual(collected[0]["filename"], "chart.png")
            self.assertEqual(collected[0]["targets"], ["chart.png"])

        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "导出曲线图",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                    "body": "生成图片并返回",
                },
            )
            confirm(db, [{"id": cid, "version": 1}])

        fake_run = lambda job, hb: {
            "output": "**核心结论**：图片已生成。\n\n![趋势图](chart.png)",
            "_generated_images": [
                {"targets": ["chart.png"], "filename": "chart.png", "raw": png_1px}
            ],
        }
        with patch.object(agents, "available", return_value={"codex", "local"}), patch.object(agents, "run_agent", side_effect=fake_run):
            self.assertTrue(agents.work_once(self.store))

        with self.store.tx() as db:
            step = one(db, "SELECT * FROM steps WHERE task=? ORDER BY stage LIMIT 1", (cid,))
            self.assertNotIn("_generated_images", step["output"])
            self.assertRegex(step["output"], r"!\[趋势图\]\(/api/office/upload/[0-9a-f]{24}\)")
            aid = step["output"].split("/api/office/upload/", 1)[1].split(")", 1)[0]
            raw, mime, meta = uploads.load_upload(db, self.store.root, aid)
            self.assertEqual(raw, png_1px)
            self.assertEqual(mime, "image/png")
            self.assertEqual(meta["line"], "personal")

    def test_computer_use_capability_and_strict_assignment_gating(self) -> None:
        from email.message import Message
        import io
        import json
        import os
        from unittest.mock import patch
        from workbench import agents
        from workbench.mcp_server import ScopedToolbox
        from workbench.server import handler
        from workbench.store import Problem, claim, confirm, create_candidate, digest, now

        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("cu-code"), now() + 300))

        cls = handler(self.store)

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(payload is not None)
            return captured[0]

        code, _, _, hdrs = invoke("/api/pair", {"code": "cu-code"})
        self.assertEqual(code, 200)
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]

        fake_avail = {"codex", "antigravity", "deepseek", "grokbot", "local"}
        with patch.object(agents, "available", return_value=fake_avail), \
             patch.dict(os.environ, {"APLIOT_EXEC_MODE": "full", "APLIOT_CUA_DRIVER": ""}, clear=False):
            code, state, _, _ = invoke("/api/state", cookie=cookie)
            self.assertEqual(code, 200)
            cu = state["computer_use"]
            self.assertTrue(cu["enabled"])
            self.assertEqual(cu["supported"], ["antigravity", "codex"])
            self.assertEqual(cu["preferred"], "antigravity")
            self.assertFalse(cu["engines"]["deepseek"]["supported"])
            self.assertFalse(cu["engines"]["grokbot"]["supported"])
            self.assertFalse(cu["engines"]["local"]["supported"])

            for bad_agent, bad_flow in (("deepseek", "brief"), ("grokbot", "brief"), ("auto", "archive")):
                code, err, _, _ = invoke("/api/candidate/run", {
                    "line": "personal", "title": "CU 校验", "body": "打开桌面设置",
                    "flow": bad_flow, "criteria": "c", "agent": bad_agent, "reviewer": bad_agent,
                    "exec_mode": "computer_use", "request_id": f"cu-bad-{bad_agent}-{bad_flow}",
                }, cookie=cookie)
                self.assertEqual(code, 400)
                self.assertTrue(any(w in err["error"] for w in ("不支持", "无法操控", "无本机桌面", "不可用")), err)

            tb = ScopedToolbox(self.store, line="personal")
            with self.assertRaises(Problem):
                tb.call("draft_candidate", {
                    "title": "不可分配", "body": "操作电脑", "agent": "deepseek", "exec_mode": "computer_use",
                })
            drafted = tb.call("draft_candidate", {
                "title": "安全起草 CU", "body": "用本地电脑检查窗口", "agent": "codex", "exec_mode": "computer_use",
            })
            self.assertEqual(drafted["exec_mode"], "computer_use")
            self.assertTrue(drafted["requires_manual_confirm"])

            code, created, _, _ = invoke("/api/candidate/run", {
                "line": "personal", "title": "CU Auto 调度", "body": "检查桌面 Safari 状态",
                "flow": "brief", "criteria": "c", "agent": "auto", "reviewer": "auto",
                "exec_mode": "computer_use", "request_id": "cu-ok-1",
            }, cookie=cookie)
            self.assertEqual(code, 200)
            tid = created["id"]

            with self.store.tx() as db:
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (tid,))
                self.assertIsNone(claim(db, {"deepseek", "local"}))
                self.assertIsNone(claim(db, {"antigravity", "codex"}, remote=True))
                job = claim(db, fake_avail)
            self.assertEqual(job["id"], tid)
            self.assertEqual(job["runner"], "antigravity")
            self.assertEqual(job["exec_mode"], "computer_use")

            prompt = agents._build_prompt(job, True, False, [], computer_use=True)
            self.assertIn("本机电脑操作模式（Computer-Use）", prompt)
            with self.assertRaises(Problem):
                agents.run_agent({**job, "runner": "deepseek"}, lambda: True)

        with patch.object(agents, "available", return_value=fake_avail), \
             patch.dict(os.environ, {"APLIOT_EXEC_MODE": "sandbox"}, clear=False):
            code, cu_sb_err, _, _ = invoke("/api/candidate/run", {
                "line": "personal", "title": "Sandbox Deny", "body": "b",
                "flow": "brief", "criteria": "c", "agent": "antigravity",
                "exec_mode": "computer_use", "request_id": "cu-sb-deny",
            }, cookie=cookie)
            self.assertEqual(code, 400)
            self.assertIn("sandbox", cu_sb_err["error"].lower())

    def test_in_task_followup_continues_same_task_with_full_context(self) -> None:
        from email.message import Message
        import io
        import json
        import os
        from unittest.mock import patch
        from workbench import agents
        from workbench.server import handler
        from workbench.store import claim, confirm, create_candidate, digest, finish, now, one

        png_1px = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\xdac`\x00\x00"
            b"\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        cls = handler(self.store)

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(payload is not None)
            return captured[0]

        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("fu-code"), now() + 300))
            tid = create_candidate(db, {
                "line": "personal", "title": "Grok 服务排查", "body": "grokbot 现在可以使用吗？",
                "flow": "brief", "agent": "codex", "reviewer": "codex",
            })
            confirm(db, [{"id": tid, "version": 1}])
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": "**核心结论**：当前端点可达，缺少 API Key。"})
            j1 = claim(db, {"codex"})
            finish(db, j1, {"pass": True, "output": "已核对端点，通过。"})

        code, _, _, hdrs = invoke("/api/pair", {"code": "fu-code"})
        self.assertEqual(code, 200)
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]

        code, _, _, _ = invoke("/api/task/ack", {"id": tid, "acked": True}, cookie=cookie)
        self.assertEqual(code, 200)
        code, up, _, _ = invoke("/api/office/upload", {
            "line": "personal", "filename": "follow.png", "mime": "image/png",
            "data_base64": "data:image/png;base64," + __import__("base64").b64encode(png_1px).decode("ascii"),
        }, cookie=cookie)
        self.assertEqual(code, 200)

        code, pre_detail, _, _ = invoke(f"/api/task/{tid}", cookie=cookie)
        self.assertEqual(code, 200)
        rev = pre_detail["revision"]

        code, stale_err, _, _ = invoke("/api/task/followup", {
            "id": tid, "prompt": "过期并发请求", "revision": rev - 1,
        }, cookie=cookie)
        self.assertEqual(code, 409)
        self.assertIn("刷新", stale_err["error"])

        with patch.object(agents, "available", return_value={"codex", "antigravity", "local"}), \
             patch.dict(os.environ, {"APLIOT_EXEC_MODE": "full"}, clear=False):
            code, res, _, _ = invoke("/api/task/followup", {
                "id": tid,
                "prompt": "那 grokbot 是在我本地安装部署的吗？请查看图里配置文件",
                "exec_mode": "computer_use",
                "agent": "antigravity",
                "attachment_ids": [up["id"]],
                "revision": rev,
            }, cookie=cookie)
            self.assertEqual(code, 200)
            self.assertEqual(res["id"], tid)
            self.assertEqual(res["round"], 2)

        code, st_after, _, _ = invoke("/api/state", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(len(st_after["tasks"]), 1)
        t_row = st_after["tasks"][0]
        self.assertEqual(t_row["id"], tid)
        self.assertEqual(t_row["title"], "Grok 服务排查")
        self.assertEqual(t_row["status"], "queued")
        self.assertEqual(t_row["stage"], 0)
        self.assertEqual(t_row["acked_at"], 0)
        self.assertEqual(t_row["turns_count"], 2)

        code, mid_detail, _, _ = invoke(f"/api/task/{tid}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertIsNone(mid_detail["delivery"])
        self.assertEqual(mid_detail["status"], "queued")
        self.assertEqual(len(mid_detail["turns"]), 3)

        with patch.object(agents, "available", return_value={"codex", "antigravity", "local"}), \
             patch.dict(os.environ, {"APLIOT_EXEC_MODE": "full"}, clear=False):
            with self.store.tx() as db:
                j_r2_0 = claim(db, {"codex", "antigravity"})
            self.assertEqual(j_r2_0["id"], tid)
            self.assertEqual(j_r2_0["runner"], "antigravity")
            self.assertEqual(j_r2_0["exec_mode"], "computer_use")
            self.assertEqual(j_r2_0["body"], "那 grokbot 是在我本地安装部署的吗？请查看图里配置文件")
            self.assertEqual([x["round"] for x in j_r2_0["conversation"]], [1, 1, 2])
            r2_prompt = agents._build_prompt(j_r2_0, True, False, j_r2_0["attachments"], computer_use=True)
            self.assertIn("grokbot 现在可以使用吗？", r2_prompt)
            self.assertIn("当前端点可达，缺少 API Key", r2_prompt)
            self.assertIn("本机电脑操作模式（Computer-Use）", r2_prompt)

            with self.store.tx() as db:
                finish(db, j_r2_0, {"output": "**核心结论**：不是本地部署，而是远程在线服务，本地只需要配置凭证。"})
                j_r2_1 = claim(db, {"codex", "antigravity"})
                finish(db, j_r2_1, {"pass": True, "output": "延续上轮已查明问题，第二轮解答准确。"})

        code, detail2, _, _ = invoke(f"/api/task/{tid}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(detail2["status"], "done")
        self.assertIn("不是本地部署", detail2["delivery"]["body"])
        self.assertEqual([(x["round"], x["role"]) for x in detail2["turns"]], [(1, "user"), (1, "assistant"), (2, "user"), (2, "assistant")])
        self.assertTrue(all(ev["kind"] not in ("turn_user", "turn_assistant") for ev in detail2["events"]))

    def test_claim_clears_stale_reason_and_stderr_tail_skips_skill_noise(self) -> None:
        from email.message import Message
        import io
        import json
        import tempfile
        from workbench import agents
        from workbench.server import handler
        from workbench.store import claim, confirm, create_candidate, digest, finish, now, one

        with tempfile.TemporaryFile() as fp:
            fp.write(
                b"2026-11-27T09:03:53.146485Z ERROR codex_core::session::session: failed to load skill /Users/demo/.agents/skills/assistant-ui/SKILL.md: invalid description:\n"
                b"ERROR: upstream TLS handshake timed out after 30s\n"
            )
            summary = agents._extract_cli_error_summary(fp, limit=220)
        self.assertNotIn("failed to load skill", summary)
        self.assertIn("upstream TLS handshake timed out", summary)

        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("retry-code"), now() + 300))
            tid = create_candidate(db, {
                "line": "personal", "title": "重试清除旧错误", "body": "排查状态",
                "flow": "brief", "agent": "codex", "reviewer": "codex",
            })
            confirm(db, [{"id": tid, "version": 1}])
            j0 = claim(db, {"codex"})
            finish(db, j0, error="codex 连接超时 (ETIMEDOUT)：旧错误详情")
            t_after_err = one(db, "SELECT status, tries, reason, wake FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t_after_err["status"], "queued")
            self.assertIn("旧错误详情", t_after_err["reason"])
            db.execute("UPDATE tasks SET wake=0 WHERE id=?", (tid,))
            j_retry = claim(db, {"codex"})
            self.assertEqual(j_retry["id"], tid)
            t_running = one(db, "SELECT status, tries, reason, wake FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t_running["status"], "running")
            self.assertEqual(t_running["tries"], 2)
            self.assertEqual(t_running["reason"], "")
            self.assertEqual(t_running["wake"], 0)

        cls = handler(self.store)
        h = object.__new__(cls)
        h.path = "/api/pair"
        h.headers = Message()
        raw = json.dumps({"code": "retry-code"}).encode("utf-8")
        h.headers["Content-Type"] = "application/json"
        h.headers["Content-Length"] = str(len(raw))
        h.rfile = io.BytesIO(raw)
        captured = []
        h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
        h.safe(True)
        cookie = captured[0][3]["Set-Cookie"].split(";", 1)[0]

        h2 = object.__new__(cls)
        h2.path = "/api/state"
        h2.headers = Message()
        h2.headers["Cookie"] = cookie
        h2.rfile = io.BytesIO()
        cap2 = []
        h2.reply = lambda code, body, mime="application/json", headers=None: cap2.append((code, body, mime, headers or {}))
        h2.safe(False)
        snap_t = next(x for x in cap2[0][1]["tasks"] if x["id"] == tid)
        self.assertEqual(snap_t["tries"], 2)
        self.assertEqual(snap_t["reason"], "")

    def test_cua_driver_unlocks_deepseek_computer_use_tool_loop(self) -> None:
        import os
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from workbench import agents, cua
        from workbench.store import claim, confirm, create_candidate

        with tempfile.TemporaryDirectory() as tmpdir:
            fake_bin = Path(tmpdir) / "cua-driver"
            fake_bin.write_text("#!/bin/sh\necho cua-driver\n", encoding="utf-8")
            fake_bin.chmod(0o755)

            with patch.dict(
                os.environ,
                {
                    "APLIOT_EXEC_MODE": "full",
                    "APLIOT_CUA_DRIVER": str(fake_bin),
                    "APLIOT_ENABLE_DEEPSEEK_WORKER": "1",
                    "DEEPSEEK_API_KEY": "sk-dummy",
                },
                clear=False,
            ), patch.object(agents, "available", return_value={"deepseek", "local"}):
                caps = agents.computer_use_capabilities()
                self.assertTrue(caps["enabled"])
                self.assertTrue(caps["driver"]["available"])
                self.assertEqual(caps["driver"]["path"], str(fake_bin))
                self.assertIn("deepseek", caps["supported"])
                self.assertTrue(caps["engines"]["deepseek"]["supported"])
                self.assertEqual(caps["engines"]["deepseek"]["tier"], "cua-mcp")

                with self.store.tx() as db:
                    tid = create_candidate(db, {
                        "line": "personal", "title": "Cua DeepSeek 测试", "body": "检查桌面计算器",
                        "flow": "brief", "agent": "deepseek", "reviewer": "deepseek",
                    })
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + tid, "computer_use"))
                    confirm(db, [{"id": tid, "version": 1}])
                    job = claim(db, {"deepseek", "local"})
                self.assertIsNotNone(job)
                self.assertEqual(job["runner"], "deepseek")
                self.assertEqual(job["exec_mode"], "computer_use")

                class _FakeSess:
                    instructions = "Prefer AX element tokens."

                    def __init__(self):
                        self.calls = []

                    def __enter__(self):
                        return self

                    def __exit__(self, *a):
                        pass

                    def list_tools(self):
                        return [{
                            "name": "list_apps",
                            "description": "List running macOS apps",
                            "inputSchema": {"$schema": "http://json-schema.org/draft-07/schema#", "type": "object", "properties": {}},
                        }]

                    def call_tool(self, name, args):
                        self.calls.append((name, args))
                        return '[{"name":"Calculator","pid":42}]'

                fake_sess = _FakeSess()
                llm_turns = iter([
                    {
                        "choices": [{
                            "message": {
                                "content": "",
                                "tool_calls": [{
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "list_apps", "arguments": "{}"},
                                }],
                            }
                        }]
                    },
                    {
                        "choices": [{
                            "message": {
                                "content": "**核心结论**：已通过 Cua Driver 确认 Calculator 正在运行（pid 42）。",
                            }
                        }]
                    },
                ])
                seen_payloads = []

                def fake_chat(payload):
                    seen_payloads.append(payload)
                    return next(llm_turns)

                res = cua.run_deepseek_computer_use(
                    job,
                    agents._build_prompt(job, True, False, [], computer_use=True),
                    False,
                    lambda: True,
                    call_chat=fake_chat,
                    session_factory=lambda: fake_sess,
                )
                self.assertIn("Calculator 正在运行", res["output"])
                self.assertEqual(fake_sess.calls, [("list_apps", {})])
                self.assertNotIn("$schema", seen_payloads[0]["tools"][0]["function"]["parameters"])
                self.assertEqual(seen_payloads[1]["messages"][-1]["role"], "tool")

            with patch.dict(
                os.environ,
                {"APLIOT_EXEC_MODE": "sandbox", "APLIOT_CUA_DRIVER": str(fake_bin)},
                clear=False,
            ), patch.object(agents, "available", return_value={"codex", "deepseek", "local"}):
                sb_caps = agents.computer_use_capabilities()
                self.assertFalse(sb_caps["enabled"])
                self.assertFalse(sb_caps["engines"]["deepseek"]["supported"])

    def test_stage0_browser_captcha_fast_blocks_and_auto_resumes_on_clearance(self):
        from workbench import agents, browser_pool

        with self.store.tx() as db:
            cid = create_candidate(db, dict(
                line="personal",
                title="整理 Google 搜索产品",
                body="打开浏览器整理 Google video translator 前两页产品",
                flow="brief",
                agent="antigravity",
                reviewer="antigravity",
            ))
            confirm(db, [dict(id=cid, version=1)])
            db.execute("UPDATE tasks SET priority=9 WHERE id=?", (cid,))
            job0 = claim(db, {"antigravity"})
            self.assertEqual(job0["stage"], 0)
            with patch("workbench.browser_pool.get_slot_active_url", return_value="https://www.google.com/sorry/index"):
                finish(db, job0, {
                    "output": "**核心结论**：当前在专属隔离浏览器（antigravity）访问 Google 触发了 Google reCAPTCHA 人机验证（/sorry/index），按防绕过规则已立即停止，暂无法获取前两页产品；请在 Veeco「浏览器」完成验证。",
                })
            t_blocked = one(db, "SELECT status, stage FROM tasks WHERE id=?", (cid,))
            self.assertEqual(t_blocked["status"], "blocked")
            self.assertEqual(t_blocked["stage"], 0)
            tk_meta = db.execute("SELECT value FROM meta WHERE key=?", ("takeover:" + cid,)).fetchone()
            self.assertIsNotNone(tk_meta)
            self.assertEqual(json.loads(tk_meta["value"])["slot"], "antigravity")

            # Long completed draft merely discussing CAPTCHA must NOT false-trigger Stage-0 block
            cid_ok = create_candidate(db, dict(
                line="personal",
                title="正常交付讨论验证码机制",
                body="对比验证码防风控机制并完成报告",
                flow="brief",
                agent="antigravity",
                reviewer="antigravity",
            ))
            confirm(db, [dict(id=cid_ok, version=1)])
            db.execute("UPDATE tasks SET priority=9 WHERE id=?", (cid_ok,))
            j_ok = claim(db, {"antigravity"})
            long_draft = ("**核心结论**：已完成报告整理。\n" + ("分析详细数据与方案对比。\n" * 240) + "\n### 风险备注\n若后续遇到 Google /sorry/index reCAPTCHA，可提示需要人工在浏览器完成验证。")
            finish(db, j_ok, {"output": long_draft})
            t_ok = one(db, "SELECT status, stage FROM tasks WHERE id=?", (cid_ok,))
            self.assertEqual(t_ok["status"], "queued")
            self.assertEqual(t_ok["stage"], 1)

        agents._TAKEOVER_CLEAR_AT.clear()
        agents._TAKEOVER_FIRST_URL.clear()
        with patch.object(browser_pool, "get_slot_active_url", return_value="https://www.google.com/sorry/index"):
            self.assertEqual(agents.poll_browser_takeover_resumes(self.store, debounce_sec=0.0), [])
        with patch.object(browser_pool, "get_slot_active_url", return_value="https://www.google.com/search?q=video+translator"):
            resumed = agents.poll_browser_takeover_resumes(self.store, debounce_sec=0.0)
        self.assertEqual(resumed, [cid])
        with self.store.tx() as db:
            t_resumed = one(db, "SELECT status, stage, reason FROM tasks WHERE id=?", (cid,))
            self.assertEqual(t_resumed["status"], "queued")
            self.assertEqual(t_resumed["stage"], 0)
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", ("takeover:" + cid,)).fetchone())
            ev_kinds = [r["kind"] for r in rows(db, "SELECT kind FROM events WHERE task=? ORDER BY id", (cid,))]
            self.assertIn("takeover", ev_kinds)
            self.assertIn("material", ev_kinds)
            self.assertIn("resume", ev_kinds)

    def test_material_action_attaches_images_and_surfaces_on_task_detail(self):
        """Pasting images into an active/paused task supplement binds them and exposes them on material events."""
        import base64
        from workbench import uploads
        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mat-code"), now() + 300))
            cid = create_candidate(db, {
                "line": "personal", "title": "带图补充测试", "body": "请先检查初始配置",
                "flow": "brief", "criteria": "完整回应", "agent": "antigravity", "reviewer": "antigravity",
                "target": "", "request_id": "mat-att-req",
            })
            confirm(db, [{"id": cid, "version": 1}])
            up = uploads.save_upload_bytes(db, self.store.root, "personal", png_1px, "clip.png")

        cls = handler(self.store)

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(payload is not None)
            return captured[0]

        code, _, _, hdrs = invoke("/api/pair", {"code": "mat-code"})
        self.assertEqual(code, 200)
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]

        code, detail0, _, _ = invoke(f"/api/task/{cid}", cookie=cookie)
        self.assertEqual(code, 200)
        code, _, _, _ = invoke("/api/task/action", {
            "id": cid,
            "revision": detail0["revision"],
            "action": "material",
            "body": "",
            "attachment_ids": [up["id"]],
        }, cookie=cookie)
        self.assertEqual(code, 200)

        code, detail1, _, _ = invoke(f"/api/task/{cid}", cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual([a["id"] for a in detail1["attachments"]], [up["id"]])
        # Round-1 turn MUST NOT show images that were added later via a material supplement.
        self.assertEqual(detail1["turns"][0]["attachments"], [])
        mat_events = [e for e in detail1["events"] if e["kind"] == "material"]
        self.assertEqual(len(mat_events), 1)
        self.assertEqual(mat_events[0]["body"], "结合附带图片补充处理")
        self.assertEqual([a["id"] for a in mat_events[0].get("attachments", [])], [up["id"]])

    def test_material_action_interrupts_running_task_and_requeues_with_supplement(self):
        import base64
        from workbench import uploads
        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": "清理本地配置",
                "body": "帮我清理一下本地配置",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"codex"})
            self.assertIsNotNone(job)
            self.assertEqual(one(db, "SELECT status FROM tasks WHERE id=?", (cid,))["status"], "running")
            up = uploads.save_upload_bytes(db, self.store.root, "personal", png_1px, "shot.png")
            rev_before = one(db, "SELECT revision FROM tasks WHERE id=?", (cid,))["revision"]

            res = task_action(db, cid, "material", {
                "revision": rev_before,
                "body": "顺便带上这张截图一起修",
                "attachment_ids": [up["id"]],
            })
            self.assertIsInstance(res, dict)
            self.assertTrue(res.get("interrupted"))
            self.assertEqual(res.get("cancel_ids"), [cid])

            t_after = one(db, "SELECT status, lease, stage, revision FROM tasks WHERE id=?", (cid,))
            self.assertEqual(t_after["status"], "queued")
            self.assertEqual(t_after["lease"], "")
            self.assertEqual(t_after["stage"], 0)
            self.assertGreater(t_after["revision"], rev_before)

            reclaimed = claim(db, {"codex"})
            self.assertIsNotNone(reclaimed)
            self.assertEqual(reclaimed["id"], cid)
            self.assertTrue(any("顺便带上这张截图一起修" in m["body"] for m in reclaimed["materials"]))
            self.assertEqual([a["id"] for a in reclaimed["attachments"]], [up["id"]])

    def test_office_upload_general_file_and_line_files_endpoint(self):
        from pathlib import Path
        from workbench import line_context
        from workbench.server import handler

        cls = handler(self.store)

        def invoke(path, body=None, cookie=None):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if body is not None:
                raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []
            h.reply = lambda code, payload, mime="application/json", headers=None: captured.append((code, payload, mime, headers or {}))
            h.safe(body is not None)
            return captured[0]

        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("file-code"), now() + 300))
            proj_dir = self.store.root / "demo-repo"
            (proj_dir / "docs").mkdir(parents=True, exist_ok=True)
            (proj_dir / ".git").mkdir(parents=True, exist_ok=True)
            (proj_dir / "README.md").write_text("# Demo\n", encoding="utf-8")
            (proj_dir / "docs" / "spec.md").write_text("Spec\n", encoding="utf-8")
            (proj_dir / ".git" / "config").write_text("hidden\n", encoding="utf-8")
            line_context.save_line_context(db, {"line": "personal", "root_path": str(proj_dir)})

        code, _, _, hdrs = invoke("/api/pair", {"code": "file-code"})
        self.assertEqual(code, 200)
        cookie = hdrs["Set-Cookie"].split(";", 1)[0]

        # 1) General markdown file upload with kind='file'
        md_bytes = b"# Weekly Plan\n- Ship Add Context menu\n"
        code, up_md, _, _ = invoke("/api/office/upload", {
            "line": "personal",
            "filename": "plan.md",
            "kind": "file",
            "data_base64": base64.b64encode(md_bytes).decode("ascii"),
        }, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(up_md["kind"], "file")
        self.assertEqual(up_md["filename"], "plan.md")

        # 2) Served safely as attachment with sandbox CSP & nosniff
        code, raw_out, _, dl_hdrs = invoke(up_md["url"], cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(raw_out, md_bytes)
        self.assertEqual(dl_hdrs.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("attachment;", dl_hdrs.get("Content-Disposition", ""))
        self.assertEqual(dl_hdrs.get("Content-Security-Policy"), "sandbox")

        # 3) Unsupported executable/svg rejected even with kind='file'
        code, bad_exe, _, _ = invoke("/api/office/upload", {
            "line": "personal",
            "filename": "run.exe",
            "kind": "file",
            "data_base64": base64.b64encode(b"MZ90").decode("ascii"),
        }, cookie=cookie)
        self.assertEqual(code, 400)
        self.assertIn("PNG", bad_exe["error"])

        # 4) Image uploaded via unified kind='file' picker is still recognized as kind='image'
        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        code, up_img, _, _ = invoke("/api/office/upload", {
            "line": "personal",
            "filename": "shot.png",
            "kind": "file",
            "data_base64": base64.b64encode(png_1px).decode("ascii"),
        }, cookie=cookie)
        self.assertEqual(code, 200)
        self.assertEqual(up_img["kind"], "image")

        # 5) /api/line/files returns project files and ignores .git
        code, lf, _, _ = invoke("/api/line/files?line=personal&q=spec", cookie=cookie)
        self.assertEqual(code, 200)
        paths = [it["path"] for it in lf["items"]]
        self.assertIn("docs/spec.md", paths)
        self.assertFalse(any(".git" in p for p in paths))

    def test_attachment_limit_12_and_empty_prompt_followup(self):
        """Uploading up to 12 attachments succeeds (13 fails) and image-only followup succeeds."""
        from workbench import uploads

        self.assertEqual(uploads.MAX_ATTACHMENTS, 12)
        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with self.store.tx() as db:
            ids = [
                uploads.save_upload_bytes(db, self.store.root, "personal", png_1px, f"img_{i}.png")["id"]
                for i in range(13)
            ]
            # 12 attachments bind cleanly
            bound = uploads.bind_attachments(db, "task_limit_ok", "personal", ids[:12])
            self.assertEqual(len(bound), 12)
            # 13 attachments rejected
            with self.assertRaises(Problem) as ctx:
                uploads.bind_attachments(db, "task_limit_over", "personal", ids)
            self.assertIn("12", str(ctx.exception))

            # Image-only followup (empty prompt + attachment_ids) succeeds cleanly
            from workbench.store import continue_task

            tid = create_candidate(db, {
                "line": "personal",
                "title": "图片追问测试",
                "body": "首轮消息",
                "flow": "quick",
                "agent": "codex",
                "reviewer": "codex",
                "request_id": "req-att-limit-12",
            })
            confirm(db, [{"id": tid, "version": 1}])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (tid,))
            t_row = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()
            cont = continue_task(db, tid, {
                "prompt": "",
                "attachment_ids": ids[:6],
                "revision": t_row["revision"],
            })
            self.assertEqual(cont["round"], 2)


if __name__ == "__main__":
    unittest.main()
