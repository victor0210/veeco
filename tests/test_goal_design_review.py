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

    def review(self, patch_book=None, case="Same contact twice"):
        steps = [dict(id=k, input="Sample #1", output="A single record", check="Deduplicated",
                      result="ok") for k in ("b","a","gate")]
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
        turn, calls = self.compute(plan, self.review({"method":"Match verified identity"}), self.review())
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
        turn, calls = self.compute(self.plan, self.review({"resource":"Proposed dataset"}), self.review())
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
            timer.monotonic.return_value = time.monotonic() + 89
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
        turn, calls = self.compute(dict(self.plan, design_review=mixed), self.review())
        reviewed = json.loads(calls[1].args[3])["tasks"][0]["playbook"]
        self.assertEqual(reviewed["resource"],"Public directory")
        self.assertEqual(reviewed["test"],"Exclude duplicates")
        self.assertEqual(reviewed["stop"],"No consent")
        self.assertEqual(self.commit(turn)["milestones"][1]["playbook"],reviewed)
