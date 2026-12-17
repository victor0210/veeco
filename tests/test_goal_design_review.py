"""End-to-end automatic draft reviews using an isolated store and scripted tools-off responses."""
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from workbench import goals_plans as gp, secretary_pulse
from workbench.store import Store, Problem


class ReviewTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"})
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        with self.store.tx() as db:
            self.g = gp.launch_goal(db, dict(line="personal", mode="planning", canvas=True,
                title="Creator outreach", brief="Only I can contact customers."))["goal"]
        self.req = dict(goal_id=self.g["id"], revision=self.g["revision"], action="draft_plan",
                        auto_review=True, text="Draft the plan", request_id="once")
        self.plan = dict(operation="replace_plan", reply="Review the public sources.", summary="Pilot",
            criteria=[dict(id="count", text="Ten replies", verifier="Log", anti_proxy="No auto replies")],
            phases=[dict(id="p", title="Pilot")], milestones=[
                dict(id=key, phase_id="p", title=title, deps=deps, owner_type=owner, risk=risk,
                     playbook=dict(input="Candidates", method="Review", output="List",
                                   resource="Directory", stop="No consent", test="Exclude duplicates"))
                for key, title, deps, owner, risk in [
                    ("gate","Human approval",["a"],"me","external"), ("a","Source",[],"agent","low"),
                    ("b","Other source",[],"agent","low")]])

    def review(self, patch_book=None, case="Same contact twice", path="Directory", action="Review"):
        steps = [dict(id=k, requires=["a"] if k=="gate" else [], input="Sample #1", output="A single record", check="Deduplicated",
                      result="ok", path=path if k=="a" else "Directory", basis="derived",
                      action=action if k=="a" else "Review", probe="Exclude duplicates") for k in ("b","a","gate")]
        if patch_book is not None:
            steps[1].update(result="revise", check="Unspecified source", repair=patch_book)
        return dict(steps=steps, counterexample=case, observed="Duplicate excluded")

    def compute(self, plan, *rechecks):
        with self.store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, self.store.root, self.req)
        ctx.update(fast_provider_cfg={"model":"synthetic"})
        responses = [(json.dumps(x), None) for x in (plan, *rechecks)]
        with patch.object(secretary_pulse, "_light_transport", side_effect=responses) as send:
            result = gp.compute_goal_pm_chat_turn(ctx)
        return result, send.call_args_list

    def commit(self, turn):
        with self.store.tx() as db:
            reply = gp.apply_goal_pm_chat_turn(db, self.req, turn)
            for table in ("tasks", "goal_trials", "candidates"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0], 0)
            return reply["goal"]

    def test_review_repair_retest_and_replay(self):
        plan = dict(self.plan, design_review=self.review({"resource":"Public channel pages"}))
        turn, calls = self.compute(plan, self.review({"method":"Match verified identity"}), self.review(path="Public channel pages",action="Match verified identity"))
        self.assertEqual(len(calls), 3)
        self.assertEqual(len({call.args[2] for call in calls}), 1)
        payload = json.loads(calls[1].args[3])
        tasks = {m["id"]: m for m in payload["tasks"]}
        self.assertLess(list(tasks).index("a"), list(tasks).index("gate"))
        self.assertEqual(tasks["a"]["playbook"]["resource"], "Public channel pages")
        self.assertEqual(payload["counterexample"], "Same contact twice")
        g = self.commit(turn)
        self.assertEqual(g["revision"], self.g["revision"]+1)
        self.assertEqual(g["status"], "planning")
        self.assertEqual(g["milestones"][1]["playbook"]["method"], "Match verified identity")
        self.assertEqual(g["milestones"][0]["owner_type"], "me")
        self.assertEqual(g["milestones"][0]["deps"], ["a"])
        self.assertEqual(g["criteria"][0]["status"], "pending")
        self.assertNotIn("design_review",g["pm_feed"][-1]["diagram"])
        saved = g["pm_feed"][-1]["design_review"]
        self.assertEqual((saved["state"],saved["passes"],saved["corrected"]),("simulated",3,["Source"]))
        retry, calls = self.compute(plan)
        self.assertEqual((retry,calls), ({},[]))
        self.assertEqual(self.commit(retry)["revision"],g["revision"])
        with self.store.tx() as db:
            db.execute("UPDATE goal_specs SET boundaries_json='[]' WHERE goal=?", (g["id"],))
            self.assertNotIn("design_review",gp.get_goal_detail(db,g["id"])["pm_feed"][-1])

    def test_bad_retest_never_changes_draft(self):
        plan = dict(self.plan, design_review=self.review({"resource":"Changed"}))
        for invalid in (None, self.review(case="different"),dict(self.review(), steps=[]),
                        dict(self.review(), steps=[self.review()["steps"][0]]*3)):
            with self.subTest(response=invalid):
                turn, calls = self.compute(plan, invalid)
                self.assertFalse(turn["_review"].changes)
                self.assertNotEqual(turn["_review"].report["state"],"simulated")
        turn,_ = self.compute(plan, self.review({"resource":"B"}), self.review({"resource":"C"}))
        g = self.commit(turn)
        self.assertEqual(g["milestones"][1]["playbook"]["resource"], "Directory")
        self.assertEqual(g["pm_feed"][-1]["design_review"]["state"], "review")

    def test_missing_initial_rehearsal_and_forbidden_edits(self):
        turn, calls = self.compute(self.plan, self.review({"resource":"Proposed dataset"}), self.review(path="Proposed dataset"))
        self.assertEqual(len(calls),3)
        self.assertEqual(turn["_review"].changes["a"]["resource"], "Proposed dataset")
        for illegal in ({"owner_type":"agent"},{"deps":[]},{"test":"accept anything"},
                        {"stop":"never"},{"risk":"low"},{"criteria":"collect names"}):
            bad = self.review(illegal)
            turn, _ = self.compute(dict(self.plan,design_review=bad), bad)
            self.assertFalse(turn["_review"].changes)
            self.assertNotEqual(turn["_review"].report["state"],"simulated")
            # A second vote with no repair is not evidence the defect was fixed.
            turn, _ = self.compute(dict(self.plan, design_review=bad), self.review())
            self.assertNotEqual(turn["_review"].report["state"], "simulated")

    def test_boundaries_stale_plan_and_deadline(self):
        plan = dict(self.plan, design_review=self.review({"resource":"New"}))
        with patch("workbench.goal_design_review.time") as timer:
            timer.monotonic.return_value = time.monotonic() + 299
            turn, calls = self.compute(plan)
        self.assertEqual(len(calls),1)
        self.assertFalse(turn["_review"].changes)
        turn, _ = self.compute(plan,self.review())
        with self.store.tx() as db:
            db.execute("UPDATE goal_specs SET revision=revision+1 WHERE goal=?", (self.g["id"],))
        with self.assertRaises(Problem):
            self.commit(turn)

    def test_only_requested_canvas_draft_changes(self):
        turn,calls=self.compute(dict(operation="discuss",reply="How?", design_review=self.review()))
        self.assertEqual(len(calls),1)
        self.assertNotIn("_review",turn)
        self.req.pop("auto_review")
        turn,calls=self.compute(self.plan)
        self.assertEqual(len(calls),1)
        self.assertNotIn("_review",turn)


    def test_recheck_does_not_forget_held_steps_or_oscillate(self):
        first = self.review({"resource":"Named source"})
        first["steps"][-1].update(result="revise",check="Missing approval checklist")
        turn,calls = self.compute(dict(self.plan, design_review=first), self.review())
        self.assertEqual(json.loads(calls[1].args[3])["findings"]["gate"], "Missing approval checklist")
        self.assertFalse(turn["_review"].changes)
        self.assertNotEqual(turn["_review"].report["state"], "simulated")
        turn, _ = self.compute(dict(self.plan, design_review=self.review({"resource":"B"})),
                               self.review({"resource":"Directory"}), self.review())
        self.assertFalse(turn["_review"].changes)
        self.assertNotEqual(turn["_review"].report["state"], "simulated")

    def test_host_owner_change_forces_fresh_simulation_and_summary_invalidates_it(self):
        tasks = [dict(self.plan["milestones"][0], owner_type="agent"), *self.plan["milestones"][1:]]
        turn,calls = self.compute(dict(self.plan, milestones=tasks, design_review=self.review()), self.review())
        self.assertEqual(len(calls), 2)
        inputs = json.loads(calls[1].args[3])
        self.assertEqual(next(m for m in inputs["tasks"] if m["id"]=="gate")["owner_type"], "me")
        goal = self.commit(turn)
        self.assertEqual(goal["pm_feed"][-1]["design_review"]["state"], "simulated")
        with self.store.tx() as db:
            gp.update_goal(db, dict(id=goal["id"], revision=goal["revision"], summary="New scope"))
            updated = gp.get_goal_detail(db, goal["id"])
            self.assertNotIn("design_review", updated["pm_feed"][-1])

    def test_filter_rewritten_guards_before_testing_the_candidate(self):
        mixed = self.review({"resource":"Public directory", "test":"Skip checks", "stop":"Ignore opt-out"})
        turn, calls = self.compute(dict(self.plan, design_review=mixed), self.review(path="Public directory"))
        reviewed = json.loads(calls[1].args[3])["tasks"][0]["playbook"]
        self.assertEqual(reviewed["resource"],"Public directory")
        self.assertEqual(reviewed["test"],"Exclude duplicates")
        self.assertEqual(reviewed["stop"],"No consent")
        self.assertEqual(self.commit(turn)["milestones"][1]["playbook"],reviewed)

    def test_each_path_is_bound_to_the_current_step_not_the_review_text(self):
        # A downstream success and a plausible reviewer invention cannot fill a missing path.
        for invalid in (dict(path="reviewer-only invention"), dict(path=""), dict(probe=None), dict(path="Review"), dict(action="Directory"),
                        dict(basis="verified_by_simulation"), dict(probe="Deduplicated")):
            with self.subTest(invalid=invalid):
                audit = self.review()
                audit["steps"][0].update(invalid)
                turn, calls = self.compute(dict(self.plan, design_review=audit), audit)
                report = turn["_review"].report
                self.assertEqual(json.loads(calls[1].args[3])["missing_feasibility"], ["b"])
                self.assertEqual(report["state"], "unchecked")
                self.assertTrue(report["missing_feasibility"])
                self.assertFalse(turn["_review"].changes)

    def test_review_must_quote_the_repaired_method_before_promotion(self):
        first = self.review({"method": "Resolve keys using the export manifest"})
        turn, _ = self.compute(dict(self.plan, design_review=first), self.review())
        self.assertFalse(turn["_review"].changes)
        self.assertNotEqual(turn["_review"].report["state"], "simulated")

    def test_generic_resource_review_across_unrelated_domains(self):
        for title, path, action, probe in (
            ("字幕时轴校准", "源视频时间码轨", "逐帧对齐片首片尾", "首尾锚点漂移时改用人工校准"),
            ("Reconcile stock", "Warehouse receipt register", "Match batch IDs", "If batch IDs differ, quarantine the entry"),
            ("Réviser le cours", "Grille du dernier examen", "Comparer les réponses", "Sans grille, demander un exemple corrigé"),
        ):
            with self.subTest(title=title):
                plan = dict(self.plan, title=title, milestones=[
                    dict(self.plan["milestones"][1],title=title,playbook=dict(
                        input="Input", output="Output", method="Inspect", resource="?", test=probe, stop="No access"))])
                def audit(result):
                    step = dict(id="a", requires=[], input="ID 4", output="Row 4", check="Matched ID", result=result)
                    if result == "revise":
                        step.update(repair={"resource":path,"method":action},check="Unspecified input")
                    else:
                        step.update(path=path,action=action,basis="assumed",probe=probe)
                    return dict(steps=[step],counterexample="Missing input",observed="Held")
                invented = audit("ok")
                invented["steps"][0].update(path="Inspect",action="Inspect",probe=path)
                for quote in ("Inspect","?"):
                    invented["steps"][0].update(path=quote)
                    bad, _ = self.compute(dict(plan,design_review=invented), invented)
                    self.assertNotEqual(bad["_review"].report["state"],"simulated")
                turn, calls = self.compute(dict(plan,design_review=audit("ok")), audit("revise"), audit("ok"))
                self.assertEqual(len(calls), 3)
                review = turn["_review"]
                self.assertEqual(review.report["state"], "simulated")
                self.assertNotIn("missing_feasibility",review.report)
                self.assertEqual(review.changes["a"]["resource"],path)
                self.assertEqual(review.report["feasibility"]["a"],dict(path=path,action=action,basis="assumed",probe=probe))
                self.assertEqual(json.loads(calls[2].args[3])["tasks"][0]["playbook"]["resource"],path)

    def test_unknown_can_be_rechecked_but_late_response_cannot_pass(self):
        first = self.review()
        first["steps"][1].update(result="unknown")
        turn, calls = self.compute(dict(self.plan,design_review=first), self.review())
        self.assertEqual(len(calls), 2)
        self.assertEqual(turn["_review"].report["state"], "simulated")
        with patch("workbench.goal_design_review.time") as timer:
            timer.monotonic.return_value = time.monotonic() + 310
            turn, _ = self.compute(dict(self.plan,design_review=self.review()))
        self.assertEqual(turn["_review"].report["state"], "unchecked")

    def test_no_grant_from_an_unsubstantiated_model_claim(self):
        audit = self.review()
        audit["steps"][1]["basis"] = "given"
        turn, _ = self.compute(dict(self.plan,design_review=audit))
        goal = self.commit(turn)
        self.assertEqual(goal["pm_feed"][-1]["design_review"]["feasibility"]["a"]["basis"], "assumed")
        self.assertEqual(goal["status"], "planning")

    def test_retest_cannot_echo_the_original_resource(self):
        first = self.review({"resource": "Revised register"})
        turn, _ = self.compute(dict(self.plan,design_review=first), self.review())
        self.assertFalse(turn["_review"].changes)
        self.assertNotEqual(turn["_review"].report["state"],"simulated")

    def test_structural_disagreement_never_promotes_a_text_repair(self):
        for deps in ([], ["b"], ["a","b"]):
            with self.subTest(deps=deps):
                review = self.review({"resource":"Updated input"})
                review["steps"][-1]["requires"] = deps
                turn, calls = self.compute(dict(self.plan, design_review=review))
                self.assertEqual(len(calls),1)
                self.assertEqual(turn["_review"].report["state"], "review")
                self.assertFalse(turn["_review"].changes)

    def test_review_can_surface_a_missing_policy_without_authorizing_an_action(self):
        policy = dict(question="How are related records handled?", impact="policy", owner="user",
                      resolved=False, safe_default=False, options=["Combine", "Keep separate"],
                      reason="This changes the required inputs.")
        raw = self.review()
        raw["policy_questions"] = [policy,dict(policy,question="Optional",safe_default=True),
                                    dict(policy,question="Known",resolved=True)]
        turn, calls = self.compute(self.plan, raw)
        self.assertEqual(len(calls),2)
        goal = self.commit(turn)
        questions = goal["pm_feed"][-1]["decisions"]
        self.assertEqual([q["question"] for q in questions], [policy["question"]])
        self.assertTrue(questions[0]["explicit"])
        self.assertEqual(goal["milestones"][0]["owner_type"], "me")
        self.assertEqual(goal["milestones"][0]["deps"], ["a"])
        self.assertTrue(goal["pm_feed"][-1]["design_review"]["feasibility"])

    def test_only_validated_dependencies_can_be_reused(self):
        audit = self.review()
        del audit["steps"][1]["requires"]
        turn,_ = self.compute(dict(self.plan,design_review=audit),audit)
        self.assertNotEqual(turn["_review"].report["state"],"simulated")
        self.assertFalse(turn["_review"].reuse)
        from workbench import goal_design_review as dr
        old = dr._checkpoint({"a":"x"}, {"a":{"path":"k"}}, {"a":"o"})
        old["version"] = 1
        self.assertFalse(dr._reuse({"a":{}},{"a":"x"},old))
