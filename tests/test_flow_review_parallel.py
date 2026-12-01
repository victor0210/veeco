"""Unit tests for Veeco's parallel human-like flow review framework."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.request
from pathlib import Path

from tests.flow_review.branches import BRANCHES, BRANCH_MAP, get_branches
from tests.flow_review.probes import evaluate_probe_findings
from tests.flow_review.report import build_summary, write_review_pack
from tests.flow_review.sandbox import IsolatedVeecoSandbox, build_env_overrides
from tests.flow_review_parallel import build_parser, main as cli_main


class FlowReviewFrameworkTests(unittest.TestCase):
    def test_branch_registry_has_six_distinct_branches(self) -> None:
        self.assertEqual(len(BRANCHES), 6)
        self.assertEqual(len(BRANCH_MAP), 6)
        self.assertEqual(len(get_branches("all")), 6)
        subset = get_branches("onboarding_blank,mobile_themes_responsive")
        self.assertEqual([b.id for b in subset], ["onboarding_blank", "mobile_themes_responsive"])
        with self.assertRaises(ValueError):
            get_branches("does_not_exist")
        for b in BRANCHES:
            self.assertTrue(b.title and b.persona and b.goal)
            self.assertGreaterEqual(len(b.review_focus), 2)

    def test_env_overrides_isolate_blank_vs_ready_profiles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blank_env = build_env_overrides(root / "blank", "blank")
            self.assertEqual(blank_env["DEEPSEEK_API_KEY"], "")
            self.assertFalse(Path(blank_env["APLIOT_CODEX_BIN"]).exists())
            self.assertIn("browser-pool", blank_env["APLIOT_BROWSER_POOL_DIR"])

            ready_env = build_env_overrides(root / "ready", "cli_ready")
            self.assertTrue(Path(ready_env["APLIOT_CODEX_BIN"]).exists())
            self.assertTrue(os.access(ready_env["APLIOT_CODEX_BIN"], os.X_OK))
            self.assertTrue(ready_env["DEEPSEEK_API_KEY"])

    def test_isolated_sandbox_boots_real_health_endpoint_without_touching_runtime(self) -> None:
        with IsolatedVeecoSandbox("unit_smoke", env_profile="standard", skills_count=2) as sb:
            with urllib.request.urlopen(sb.url + "/health", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                payload = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(payload.get("ok"))
            self.assertNotIn(".runtime", str(sb.folder))
            self.assertTrue((sb.folder / "workbench.sqlite3").exists())

    def test_probe_evaluator_flags_veeco_ui_and_csp_invariants(self) -> None:
        findings = evaluate_probe_findings(
            "mobile_themes_responsive",
            "step-check",
            {
                "viewport": {"width": 390, "height": 844},
                "overflow_px": 18,
                "bare_selects": ["rawSelect"],
                "dialog_close_autofocus": True,
                "clipped_overlays": [{"id": "apPopover", "left": 0, "top": 0, "right": 420, "bottom": 300, "vw": 390, "vh": 844}],
                "alignment_checks": [{"name": "session", "left_delta_px": 3.0, "right_delta_px": 0.5}],
                "broken_images": ["/missing.png"],
                "unlabeled_buttons": 2,
            },
            ["[mobile:console:error] Refused due to Content Security Policy"],
            ["[mobile] HTTP 500 http://127.0.0.1:9999/api/state"],
        )
        rules = {f.rule for f in findings}
        self.assertIn("VEECO-ENG-001", rules)
        self.assertIn("HTTP-ERROR", rules)
        self.assertIn("VEECO-UI-001", rules)
        self.assertIn("VEECO-UI-003", rules)
        self.assertIn("VEECO-UI-004", rules)
        self.assertIn("VEECO-UI-005", rules)
        self.assertIn("UX-OVERLAY-CLIP", rules)
        self.assertIn("UX-BROKEN-IMG", rules)
        self.assertIn("UX-A11Y-LABEL", rules)

    def test_report_pack_writer_and_speedup_calculation(self) -> None:
        branch_results = [
            {
                "id": "onboarding_blank",
                "title": "Blank Onboarding",
                "persona": "New user",
                "goal": "Complete onboarding",
                "env_profile": "blank",
                "review_focus": ["Clear CTA"],
                "status": "passed",
                "duration_ms": 6000,
                "steps": [
                    {
                        "index": 1,
                        "slug": "step1",
                        "label": "Open onboarding",
                        "viewport": "1440x900",
                        "status": "passed",
                        "duration_ms": 1200,
                        "screenshot": "/tmp/fake/01-step1.png",
                        "notes": ["Auto opened"],
                        "findings": [],
                        "error": "",
                    }
                ],
                "findings": [],
                "error": "",
            },
            {
                "id": "mobile_themes_responsive",
                "title": "Mobile & Themes",
                "persona": "Mobile user",
                "goal": "Zero overflow",
                "env_profile": "standard",
                "review_focus": ["No overflow"],
                "status": "warning",
                "duration_ms": 6000,
                "steps": [],
                "findings": [
                    {
                        "severity": "P2",
                        "rule": "UX-A11Y-LABEL",
                        "message": "1 button unlabeled",
                        "step_slug": "mob-home",
                        "branch_id": "mobile_themes_responsive",
                        "evidence": "/tmp/fake/mob.png",
                    }
                ],
                "error": "",
            },
        ]
        summary = build_summary(branch_results, wall_ms=4000, workers=2, out_dir="/tmp/out")
        self.assertEqual(summary["serial_sum_ms"], 12000)
        self.assertEqual(summary["parallel_speedup"], 3.0)
        self.assertEqual(summary["finding_counts"], {"P0": 0, "P1": 0, "P2": 1})

        with tempfile.TemporaryDirectory() as tmp:
            paths = write_review_pack(summary, Path(tmp))
            for p in paths.values():
                self.assertTrue(Path(p).exists())
            brief_text = Path(paths["ai_review_brief_md"]).read_text(encoding="utf-8")
            self.assertIn("onboarding_blank", brief_text)
            self.assertIn("/tmp/fake/01-step1.png", brief_text)

    def test_cli_list_and_parser(self) -> None:
        parser = build_parser()
        ns = parser.parse_args(["run", "--branches", "onboarding_blank", "--workers", "2", "--fail-on", "none"])
        self.assertEqual(ns.command, "run")
        self.assertEqual(ns.workers, 2)
        self.assertEqual(cli_main(["list"]), 0)


if __name__ == "__main__":
    unittest.main()
