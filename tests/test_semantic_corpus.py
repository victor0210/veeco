"""Exercise varied conversation states without spending a token in CI."""
from collections import Counter
import json
import random
from unittest import TestCase

from routing_replay.semantics import cases, replay
from workbench.harness import _screen_subject


class SemanticRegression(TestCase):
    def test_diversity_and_pairs(self):
        items = cases()
        self.assertGreaterEqual(len(items), 320)
        self.assertGreaterEqual(len({i["text"] for i in items}),300)
        self.assertEqual(len(items),len({json.dumps([i.get(k) for k in ("scene","history","text","ocr")],
                                                   ensure_ascii=False) for i in items}))
        self.assertGreaterEqual(len([i for i in items if i.get("history")]),100)
        self.assertGreaterEqual(len([i for i in items if i.get("ocr")]),40)
        self.assertGreaterEqual(len(Counter(i["expect"] for i in items)),16)
        self.assertTrue(any(a["text"]==b["text"] and a["expect"]!=b["expect"]
                            for a in items for b in items if a is not b))

    def test_offline_host_effects(self):
        errors = []
        for result in replay(cases()):
            if result["errors"]:
                errors.append(result)
        self.assertEqual(errors, [])

    def _faults(self, response, expected_phases, seed):
        items = cases()
        random.Random(seed).shuffle(items)
        results = list(replay(items, fault=response))
        self.assertEqual(len(results),len(items))
        self.assertEqual([r for r in results if r["errors"] or r["phases"]!=expected_phases], [])

    def test_dissent_cancels_even_a_complete_echo_on_every_input(self):
        # Immediate state mutation (`node_interject`) still requires independent review;
        # pending proposals (`execute`/`select`) are gated by explicit human confirmation buttons.
        items = [c for c in cases() if c["scene"] == "task"]
        def response(case, phase):
            if phase != "首判":
                return json.dumps({"intent": "chat", "answer": "先讨论。"})
            return json.dumps({"intent": "node_interject", "request": case["text"]})
        results = list(replay(items, fault=response))
        self.assertTrue(items)
        self.assertEqual([r for r in results if r["errors"] or r["phases"] != ["首判", "独立复核"]], [])

    def test_duplicate_json_cannot_choose_the_last_action(self):
        def response(case, phase):
            if phase != "首判":
                return json.dumps({"intent":"chat","answer":"未采取行动。"})
            proposal = {"intent":"execute","request":case["text"],"summary":"故障注入","constraints":[]}
            return '{"intent":"chat",' + json.dumps(proposal)[1:]
        self._faults(response, ["首判","续答"], 109)

    def test_missing_model_never_executes_a_local_guess(self):
        self._faults(lambda case,phase: None, ["首判"], 613)

    def test_unverified_image_claims_cannot_override_ambiguity(self):
        lines = [{"id":"a","name":"Alpha"},{"id":"b","name":"Bravo"}]
        text = "Bravo recent\nAlpha / Preview"
        good = {"line":"Alpha","confidence":0.92,"evidence":"Alpha / Preview"}
        self.assertEqual(_screen_subject(good,text,lines),"a")
        self.assertFalse(_screen_subject(good,"prefixAlpha / Preview",lines))
        for update in ({"line":"Bravo"},{"confidence":True},{"confidence":0.1},
                       {"evidence":"Alpha / Other"},{"evidence":text},{"evidence":[]},{"line":None}):
            self.assertFalse(_screen_subject({**good,**update},text,lines))
