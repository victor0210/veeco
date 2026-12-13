"""Project scoring with precomputed image evidence, without OCR or live model calls."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import line_routing, uploads
from workbench.store import Store

from routing_replay.model import IMAGE


class RoutingConflictTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        with self.store.tx() as db:
            db.executemany("INSERT INTO lines(id,name) VALUES(?,?)", [("a", "Alpha"), ("b", "Bravo")])
            self.image = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "screen.png")["id"]

    def route(self, *, target="a", confidence=0.95, ocr="", text="修复这里的问题", image=True, **options):
        with (patch.object(line_routing, "_resolve_routing_engine") as resolve,
              patch.object(line_routing, "_run_llm_line_routing") as infer,
              patch.object(line_routing, "extract_image_ocr_text") as recognize):
            result = line_routing.analyze_line_routing_outside_tx(
                self.store, text, attachment_ids=[self.image] if image else [], ocr_text=ocr,
                vision_signal={"line": target, "confidence": confidence, "flow": "build", "tier": "L3"},
                **options,
            )
        resolve.assert_not_called()
        infer.assert_not_called()
        recognize.assert_not_called()
        return result

    def test_reuse_requires_image_and_accepts_only_project_evidence(self):
        answer = self.route(target="BRAVO", confidence=0.75, allow_llm=False)
        self.assertTrue(answer["vision_used"])
        self.assertEqual(answer["line"], "b")
        self.assertFalse(answer["needs_confirmation"])
        self.assertFalse(answer["suggested_flow"] or answer["suggested_tier"])
        self.assertTrue(self.route(image=False)["needs_confirmation"])
        self.assertTrue(self.route(target="unknown")["needs_confirmation"])

    def test_weak_or_invalid_vote_cannot_auto_assign(self):
        for value in (0.55, 0.749, True, None, "NaN", float("inf"), 42):
            with self.subTest(confidence=value):
                result = self.route(confidence=value)
                self.assertTrue(result["needs_confirmation"])
                self.assertFalse(result["auto_assigned"])
        self.assertEqual(self.route(confidence=0.55, ocr="Bravo 控制台")["line"], "b")

    def test_conflict_in_either_direction_requires_choice(self):
        for target, other in (("a", "Bravo"), ("b", "Alpha")):
            with self.subTest(target=target):
                result = self.route(target=target, ocr=other, focused_line=target)
                self.assertTrue(result["ocr_used"] and result["vision_used"])
                self.assertTrue(result["needs_confirmation"])
                self.assertFalse(result["auto_assigned"])
                self.assertEqual(result["level"], "low")
                self.assertTrue({"a", "b"} <= {item["line"] for item in result["candidates"]})

    def test_agreement_can_resolve_a_screenshot_with_multiple_project_names(self):
        result = self.route(ocr="Alpha / Bravo", target="b")
        self.assertEqual(result["line"], "b")
        self.assertFalse(result["needs_confirmation"])

    def test_lock_explicit_text_and_correction_precede_weak_visual_guess(self):
        topic = "星空巡航模式切换亮度"
        with self.store.tx() as db:
            line_routing.record_routing_correction(db, topic, "a", "b")
        learned = self.route(confidence=0.64, text=topic)
        self.assertEqual(learned["line"], "b")
        self.assertFalse(learned["needs_confirmation"])
        explicit = self.route(text="Alpha " + topic, ocr="Bravo", target="b")
        self.assertEqual(explicit["line"], "a")
        self.assertFalse(explicit["needs_confirmation"])
        locked = self.route(text="Alpha", explicit_line="b", line_locked=True)
        self.assertEqual((locked["line"], locked["level"]), ("b", "explicit"))
