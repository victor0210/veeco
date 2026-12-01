"""Tests for open Pixel Office skin packs (apliot.skin-pack.v1), custom 16x16 elements, and Skin Market API."""
import copy
import json
import tempfile
import unittest

from workbench import office, office_skins
from workbench.server import mutate, snapshot
from workbench.store import Problem, Store


def _sample_element(el_id="el-coffee-cup", label="手冲咖啡杯", zone="floor"):
    return {
        "id": el_id,
        "label": label,
        "zone": zone,
        "grid": 16,
        "palette": {"O": "#1E293B", "W": "#FFFFFF", "C": "#78350F"},
        "rows": [
            "................",
            "................",
            "................",
            "......OOOO......",
            ".....OWWWWO.....",
            ".....OWCCWO.....",
            ".....OWCCWOO....",
            ".....OWWWWO.O...",
            ".....OWWWWO.O...",
            ".....OWWWWOO....",
            "......OOOO......",
            "....OOOOOOOO....",
            ".....OOOOOO.....",
            "................",
            "................",
            "................",
        ],
    }


class OfficeSkinsTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.store = Store(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def test_builtins_and_snapshot_include_thirty_curated_packs(self):
        builtins = office_skins.builtin_skins()
        self.assertEqual(len(builtins), 30)
        ids = {s["id"] for s in builtins}
        expected_ids = {
            "builtin-warm-oak",
            "builtin-midnight-lab",
            "builtin-sunlit-loft",
            "builtin-atc-deck",
            "builtin-kyoto-matcha",
            "builtin-retro-arcade",
            "builtin-ghibli-cabin",
            "builtin-roastery-cafe",
            "builtin-orbital-station",
            "builtin-trading-floor",
            "builtin-cyber-shinjuku",
            "builtin-deep-sea-sub",
            "builtin-wizard-library",
            "builtin-sakura-courtyard",
            "builtin-mars-greenhouse",
            "builtin-vaporwave-plaza",
            "builtin-nordic-aurora",
            "builtin-santorini-terrace",
            "builtin-steampunk-atelier",
            "builtin-desert-oasis",
            "builtin-bauhaus-gallery",
            "builtin-jazz-speakeasy",
            "builtin-bamboo-cloud",
            "builtin-candy-bakery",
            "builtin-obsidian-forge",
            "builtin-cloud-observatory",
            "builtin-botanical-glasshouse",
            "builtin-pixel-dungeon",
            "builtin-arctic-research",
            "builtin-emerald-cinema",
        }
        self.assertEqual(ids, expected_ids)
        for pack in builtins:
            self.assertNotEqual(pack["palette"].get("floorPattern"), "tech-grid", pack["id"])
            self.assertNotEqual(pack["preset_layout"].get("floor"), "tech-grid", pack["id"])
        for dark_id in ("builtin-midnight-lab", "builtin-atc-deck", "builtin-orbital-station", "builtin-trading-floor"):
            pack = next(s for s in builtins if s["id"] == dark_id)
            self.assertEqual(pack["palette"].get("floorPattern"), "checker", dark_id)
            self.assertEqual(pack["preset_layout"].get("floor"), "checker", dark_id)
        for pack in builtins:
            if pack["id"] in {"builtin-warm-oak", "builtin-midnight-lab", "builtin-sunlit-loft", "builtin-atc-deck"}:
                continue
            self.assertEqual(len(pack["custom_elements"]), 3, pack["id"])

        with self.store.tx() as db:
            snap = snapshot(db)
            self.assertEqual(len(snap["office_skins"]), 30)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)

    def test_strict_palette_and_element_validators_reject_unsafe_inputs(self):
        bad_palettes = [
            {"wallBg": "javascript:alert(1)"},
            {"wallBg": "#FFF"},
            {"plinthBg": "rgba(10, 20, 30, 0.5); background: url(evil)"},
            {"wallPattern": "scripted"},
            {"floorPattern": "tiles"},
            {"isDark": "yes"},
        ]
        for pal in bad_palettes:
            with self.assertRaises(Problem):
                office_skins.validate_skin_palette(pal)

        good_pal = office_skins.validate_skin_palette({
            "wallBg": "#f5efe4",
            "plinthBg": "rgba(255, 251, 245, 0.94)",
            "wallPattern": "wainscot",
            "floorPattern": "checker",
            "neonText": "ZEN <AI>",
            "isDark": False,
        })
        self.assertEqual(good_pal["wallBg"], "#F5EFE4")
        self.assertEqual(good_pal["neonText"], "ZEN AI")

        bad_grid = _sample_element()
        bad_grid["rows"] = bad_grid["rows"][:15]
        with self.assertRaises(Problem):
            office_skins.validate_custom_element(bad_grid)

        bad_row_len = _sample_element()
        bad_row_len["rows"][0] = "." * 15
        with self.assertRaises(Problem):
            office_skins.validate_custom_element(bad_row_len)

        bad_char = _sample_element()
        bad_char["rows"][0] = "Z" + "." * 15
        with self.assertRaises(Problem):
            office_skins.validate_custom_element(bad_char)

        too_many = [_sample_element(el_id=f"el-{i}") for i in range(25)]
        with self.assertRaises(Problem):
            office_skins.validate_custom_elements(too_many)

    def test_publish_import_delete_and_visual_vs_full_apply_flow(self):
        with self.store.tx() as db:
            # Customize 7 stations first on scope='all'
            lay = office.load_layout(db, "all")
            lay["stations"].append({"id": "ws-7", "label": "工位 C1", "gx": 6, "gy": 5})
            saved7 = office.save_layout(db, {"scope": "all", "previous_version": 0, "layout": lay})
            self.assertEqual(saved7["layout"]["version"], 1)

            # Publish a new community skin via mutate()
            cup_el = _sample_element("el-cup", "手冲咖啡杯", "floor")
            pub_res = mutate(db, "/api/office/skins/publish", {
                "name": "极光工作室",
                "summary": "冷调极光墙面加自定义像素咖啡杯",
                "category": "dark",
                "tags": ["极光", "研发"],
                "author": {"name": "Hu", "handle": "hu_dev"},
                "palette": {
                    "wallBg": "#0F172A",
                    "wallTrim": "#334155",
                    "floorBg": "#1E293B",
                    "floorPattern": "tech-grid",
                    "accentGlow": "#22D3EE",
                    "isDark": True,
                },
                "custom_elements": [cup_el],
                "preset_layout": {
                    "theme": "midnight-lab",
                    "floor": "tech-grid",
                    "wall": "slate",
                    "lighting": "night",
                    "decor": [
                        {"id": "d-cup", "kind": "custom:el-cup", "gx": 10, "gy": 2},
                    ],
                },
            })
            skin = pub_res["skin"]
            self.assertFalse(skin["builtin"])
            self.assertEqual(skin["source"], "local")
            self.assertEqual(skin["author"]["handle"], "@hu_dev")
            self.assertEqual(len(pub_res["office_skins"]), 31)

            # Stale previous_version must return 409 Conflict
            with self.assertRaises(Problem) as conflict:
                mutate(db, "/api/office/skins/apply", {
                    "scope": "all",
                    "previous_version": 0,
                    "skin_id": skin["id"],
                    "mode": "visual",
                })
            self.assertEqual(conflict.exception.status, 409)

            # Visual apply keeps user's 7 stations + adopts skin palette & custom elements
            app_vis = mutate(db, "/api/office/skins/apply", {
                "scope": "all",
                "previous_version": 1,
                "skin_id": skin["id"],
                "mode": "visual",
            })
            self.assertEqual(app_vis["layout"]["version"], 2)
            self.assertEqual(len(app_vis["layout"]["stations"]), 7)
            self.assertEqual(app_vis["layout"]["skin_id"], skin["id"])
            self.assertEqual(app_vis["layout"]["skin_palette"]["wallBg"], "#0F172A")
            self.assertTrue(any(d["kind"] == "custom:el-cup" for d in app_vis["layout"]["decor"]))
            updated_skin = next(s for s in app_vis["office_skins"] if s["id"] == skin["id"])
            self.assertEqual(updated_skin["applies"], 1)

            # Full apply switches stations & decor to skin's preset layout
            app_full = mutate(db, "/api/office/skins/apply", {
                "scope": "all",
                "previous_version": 2,
                "skin_id": "builtin-kyoto-matcha",
                "mode": "full",
            })
            self.assertEqual(len(app_full["layout"]["stations"]), 6)
            self.assertEqual(app_full["layout"]["skin_id"], "builtin-kyoto-matcha")
            self.assertEqual(len(app_full["layout"]["custom_elements"]), 3)

            # Import skin colliding with builtin-* must remap ID without touching builtin
            imp_res = mutate(db, "/api/office/skins/import", {
                "pack": {
                    "format": "apliot.skin-pack.v1",
                    "id": "builtin-warm-oak",
                    "name": "魔改暖木",
                    "category": "light",
                    "palette": {"wallBg": "#FFF8EB"},
                    "custom_elements": [],
                },
            })
            self.assertFalse(imp_res["skin"]["id"].startswith("builtin-"))
            self.assertEqual(imp_res["skin"]["source"], "imported")
            self.assertEqual(len(imp_res["office_skins"]), 32)

            # Deleting builtin must fail 400; deleting custom succeeds
            with self.assertRaises(Problem):
                mutate(db, "/api/office/skins/delete", {"id": "builtin-warm-oak"})
            del_res = mutate(db, "/api/office/skins/delete", {"id": imp_res["skin"]["id"]})
            self.assertEqual(len(del_res["office_skins"]), 31)

    def test_custom_decor_zone_and_element_reference_validation(self):
        with self.store.tx() as db:
            wall_el = _sample_element("el-banner", "和风旗帜", "wall")
            bad_missing = copy.deepcopy(office.DEFAULT_LAYOUT)
            bad_missing["decor"].append({"id": "dc1", "kind": "custom:missing", "gx": 10, "gy": 2})
            with self.assertRaises(Problem):
                office.validate_layout(bad_missing)

            bad_zone = copy.deepcopy(office.DEFAULT_LAYOUT)
            bad_zone["custom_elements"] = [wall_el]
            bad_zone["decor"].append({"id": "dw1", "kind": "custom:el-banner", "gx": 10, "gy": 5})
            with self.assertRaises(Problem):
                office.validate_layout(bad_zone)

            ok_lay = copy.deepcopy(office.DEFAULT_LAYOUT)
            ok_lay["custom_elements"] = [wall_el]
            ok_lay["decor"].append({"id": "dw1", "kind": "custom:el-banner", "gx": 9, "gy": 1})
            saved = office.save_layout(db, {"scope": "all", "previous_version": 0, "layout": ok_lay})
            self.assertTrue(any(d["kind"] == "custom:el-banner" for d in saved["layout"]["decor"]))
            loaded = json.loads(json.dumps(office.load_layout(db, "all")))
            self.assertEqual(len(loaded["custom_elements"]), 1)
