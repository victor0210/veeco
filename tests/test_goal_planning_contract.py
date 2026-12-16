"""Cross-engine goal planning contracts. No external calls unless explicitly opted in."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import goal_image, goal_journey, goals_plans as gp, secretary_pulse
from workbench.store import Problem, Store


class PlanningContractTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        mode = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"})
        mode.start()
        self.addCleanup(mode.stop)
        self.intent = "Count distinct people who replied, across all channels."
        self.limit = "Only the owner may contact a person."
        self.criteria = dict(id="people", text="100,000 unique respondents",
                             verifier="Reply log by person", anti_proxy="Auto replies count zero")
        self.tasks = [
            dict(id="a", phase_id="p", title="Find candidates", deps=[], owner_type="agent"),
            dict(id="b", phase_id="p", title="Contact", deps=["a"], owner_type="me", risk="external",
                 playbook={"input": "Approved subset", "resource": "Mailbox", "stop": "Missing consent",
                           "test": "A duplicate must never be queued twice"}),
        ]

    def launch(self, canvas=True, **kw):
        with self.store.tx() as db:
            data = dict(mode="planning", line="personal", canvas=canvas,
                        title="Outreach", brief=self.intent, boundaries=[self.limit])
            return gp.launch_goal(db, {**data, **kw})["goal"]

    def apply(self, g, result, **kw):
        req = {"goal_id": g["id"], "revision": g["revision"], "text": "Adjust the draft", **kw}
        with self.store.tx() as db:
            reply = gp.apply_goal_pm_chat_turn(db, req, result)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)
            self.assertEqual(reply["goal"]["status"], "planning")
            return reply["goal"]

    def test_proposal_and_pm_use_one_schema_and_single_call(self):
        fixture = dict(operation="replace_plan", summary="Estimate volume with observed reply rates",
                       milestones=[dict(self.tasks[0], status="done", progress=100, task_id="foreign"),
                                   self.tasks[1]], phases=[dict(id="p", title="Pilot")],
                       criteria=[dict(self.criteria, status="passed", verified_by="model", evidence="made up")])
        raw = json.dumps(fixture)
        for engine in ["codex", "claude", "gemini", "antigravity", "cli:local", "api"]:
            with self.subTest(engine=engine):
                ctx = dict(intent=self.intent, line="personal", line_name="Personal",
                           due="2030-01-01", auto_schedule_review=False, store_root=str(self.store.root))
                if engine == "api":
                    ctx["fast_provider_cfg"] = {"model": "test"}
                else:
                    ctx["cli_routing_spec"] = {"kind": "cli", "cli_id": engine}
                with patch.object(secretary_pulse, "_light_transport", return_value=(raw, None)) as cli, \
                     patch.object(gp.providers, "call_provider_chat", return_value={
                         "choices": [{"message": {"content": raw}}]}) as api:
                    plan = gp.build_goal_proposal(ctx)
                    self.assertEqual(api.call_count + cli.call_count, 1)
                    first = api.call_args.args[1]["messages"][0]["content"] if api.called else cli.call_args.args[4]
                    self.assertIn(ctx["due"], first)
                    self.assertEqual(plan["criteria"][0]["status"], "pending")
                    self.assertEqual(plan["milestones"][0]["task_id"], "")
                    self.assertNotIn("progress", plan["milestones"][0])
                    self.assertEqual(plan["milestones"][0]["status"], "pending")
                    g = self.launch()
                    turn = gp.compute_goal_pm_chat_turn(dict(ctx, goal_detail=g, read_revision=g["revision"],
                                                             text=self.intent, action="draft_plan"))
                    self.assertEqual(api.call_count + cli.call_count, 2)
                    for prompt in (first, cli.call_args.args[4]):
                        self.assertEqual(prompt.count(goal_journey.RULES), 1)
                        self.assertIn(goal_journey.PLAN_FIELDS, prompt)
                    g = self.apply(g, turn, action="draft_plan")
                    self.assertEqual(g["criteria"][0]["status"], "pending")
                    self.assertEqual(g["criteria"][0]["evidence"], "")
                    self.assertEqual(g["milestones"][1]["playbook"]["stop"], "Missing consent")
        self.assertNotIn(goal_journey.PLAN_FIELDS, goal_image._PROMPT)
        self.assertNotIn(goal_journey.RULES, goal_image._PROMPT)

    def test_handoff_preserves_constraints_and_detects_only_absent_fields(self):
        g = self.launch()
        plan = dict(operation="replace_plan", reply="Draft", milestones=self.tasks,
                    summary="Pilot before scaling", criteria=[self.criteria])
        q = dict(question="Which cohort?", options=["Asia", "Europe"])
        g = self.apply(g, dict(plan, decisions=[q]))
        edited = [self.tasks[0], dict(id="b", title="Contact", phase_id="p", playbook={"method": "Review"})]
        g = self.apply(g, dict(operation="replace_plan", milestones=edited), action="answer_plan",
                       message_id=g["pm_feed"][-1]["id"], selections=[1], request_id="selection")
        task = g["milestones"][1]
        self.assertEqual(task["owner_type"], "me")
        self.assertEqual(task["risk"], "external")
        self.assertEqual(task["deps"], ["a"])
        self.assertEqual(task["playbook"]["resource"], "Mailbox")
        self.assertEqual(task["playbook"]["method"], "Review")
        self.assertEqual(g["summary"], plan["summary"])
        for _ in range(7):
            g = self.apply(g, dict(operation="discuss", reply="D'accord."))
        with self.store.read() as db:
            g = gp.get_goal_detail(db, g["id"])
        with patch.object(gp, "_goal_model_text", return_value='{"operation":"discuss","reply":"OK"}') as call:
            turn = gp.compute_goal_pm_chat_turn(dict(goal_detail=g, text="¿Qué falta?",
                                                     fast_provider_cfg={"model": "another"}))
        self.assertEqual(turn["operation"], "discuss")
        payload = json.loads(call.call_args.args[-1])
        saved = payload["当前专项"]
        self.assertEqual(saved["boundaries"], [self.limit])
        self.assertEqual(saved["criteria"][0]["anti_proxy"], self.criteria["anti_proxy"])
        self.assertEqual(saved["criteria"][0]["verifier"], self.criteria["verifier"])
        gaps = payload["待检查的缺项（按需补充，不代表未通过）"]
        self.assertEqual(gaps["playbook"]["b"], ["output"])
        self.assertNotIn("anti_proxy", gaps)
        self.assertIn("Which cohort? · Europe", str(payload))
        self.assertNotIn("Europe", str(payload["近期讨论"]))

    def test_legacy_plan_never_credits_a_model_or_reuses_evidence_for_a_new_test(self):
        for delta in (dict(text="200,000 unique respondents"), dict(verifier="Different evidence"),
                      dict(anti_proxy="Only signed responses"), dict(kind="human")):
            with self.subTest(change=delta):
                old = dict(self.criteria, status="passed", verified_by="human", evidence="actual")
                g = self.launch(canvas=False, criteria=[old], milestones=self.tasks)
                g = self.apply(g, dict(operation="replace_plan", milestones=self.tasks,
                                        criteria=[dict(id="people", text=old["text"])]))
                self.assertEqual(g["criteria"][0]["evidence"], "actual")
                self.assertEqual(g["criteria"][0]["anti_proxy"], old["anti_proxy"])
                with self.store.tx() as db:
                    db.execute("UPDATE goal_specs SET outcome_eval_json=? WHERE goal=?",
                               ('{"verdict":"passed"}',g["id"]))
                forged = dict(old, **delta, evidence="fake", evidence_refs=[{"path": "fake"}])
                g = self.apply(g, dict(operation="replace_plan", milestones=self.tasks, criteria=[forged]))
                self.assertNotEqual(g["criteria"][0]["status"], "passed")
                self.assertFalse(g["criteria"][0]["evidence"])
                self.assertFalse(g["criteria"][0]["evidence_refs"])
                self.assertFalse(g["outcome_eval"])


    def test_model_switch_renumbering_and_manual_review(self):
        for canvas in (True, False):
            g = self.launch(canvas, milestones=self.tasks, criteria=[
                self.criteria, dict(id="approval", kind="human", text="Check the final sample")])
            renamed = [dict(id="new" + t["id"], title=t["title"], phase_id="p") for t in self.tasks]
            g = self.apply(g, dict(operation="replace_plan", milestones=renamed))
            self.assertEqual([(t["id"], t["deps"], t["owner_type"], t["risk"]) for t in g["milestones"]],
                             [("a", [], "agent", "low"), ("b", ["a"], "me", "external")])
            for updates in (dict(milestones=renamed[:1]), dict(criteria=[self.criteria]),
                            dict(milestones=[renamed[0], dict(renamed[1], owner_type="agent", risk="low")])):
                change = dict(operation="replace_plan", milestones=renamed)
                change.update(updates)
                with self.assertRaises(Problem):
                    self.apply(g, change)
            with self.store.read() as db:
                self.assertEqual(gp.get_goal_detail(db, g["id"])["revision"], g["revision"])

    def test_member_and_long_instructions_survive_round_trip(self):
        n = dict(self.tasks[0], owner_type="external", owner_member_id="m001",
                 body="A"*290 + " Full context", criteria="B"*190 + " Private signoff")
        g = self.launch(False, milestones=[n], questions=[dict(
            question="Region?", options=["Worldwide", "Japan only"], answer="Japan only")])
        with patch.object(gp, "_goal_model_text", return_value='{"operation":"discuss","reply":"OK"}') as call:
            gp.compute_goal_pm_chat_turn(dict(goal_detail=g, text="Inspect", fast_provider_cfg={"model": "m"}))
        plan = json.loads(call.call_args.args[-1])["当前专项"]
        self.assertEqual(plan["design_preferences"][0]["answer"], "Japan only")
        self.assertEqual(plan["milestones"][0]["owner_member_id"], "m001")
        for key in ("criteria", "body"):
            self.assertEqual(plan["milestones"][0][key], n[key])
        for key in ("body", "owner_member_id"):
            del plan["milestones"][0][key]
        updated = self.apply(g, dict(plan, operation="replace_plan"))["milestones"][0]
        self.assertEqual(updated["body"], n["body"])
        self.assertEqual(updated["owner_member_id"], "m001")

    def test_rewrite_cannot_silently_redirect_a_delegation(self):
        n = dict(self.tasks[0], owner_type="external", owner_label="A",
                 owner_member_id="m001", owner_capability="sales")
        g = self.launch(False, milestones=[n])
        for changes in (dict(owner_member_id="m002"), dict(owner_label="B"), dict(owner_capability="ops")):
            with self.subTest(changes=changes), self.assertRaises(Problem):
                self.apply(g, dict(operation="replace_plan", milestones=[dict(n, **changes)]))
        with self.store.read() as db:
            saved = gp.get_goal_detail(db, g["id"])
            self.assertEqual(saved["revision"], g["revision"])
            self.assertEqual(saved["milestones"][0]["owner_member_id"], "m001")

    def test_invalid_proposal_never_becomes_a_plan(self):
        ctx = dict(intent=self.intent, line="personal", line_name="Personal", due="", auto_schedule_review=False)
        for bad in ("collect", {"a": "x"}, [self.tasks[1], "task"], self.tasks):
            with self.subTest(tasks=bad), patch.object(gp, "_fast_ai_goal_proposal", return_value=dict(
                    milestones=bad, phases=[dict(id="wrong", title="Wrong phase")])):
                with self.assertRaises(Problem):
                    gp.build_goal_proposal(ctx)

    def test_insert_between_human_gate_and_successor_preserves_transitive_review(self):
        tasks = self.tasks + [dict(id="c", title="Report", deps=["b"], phase_id="p")]
        g = self.launch(milestones=tasks)
        with self.assertRaises(Problem):
            self.apply(g, dict(operation="replace_plan", milestones=tasks[:2]+[dict(tasks[2], deps=["a"])]))
        next_tasks = tasks[:2] + [dict(id="x", title="Count", deps=["b"], phase_id="p"),
                                  dict(tasks[2], deps=["x"])]
        updated = self.apply(g, dict(operation="replace_plan", milestones=next_tasks))
        self.assertEqual(updated["milestones"][-1]["deps"], ["x"])

    @unittest.skipUnless(os.getenv("VEECO_LIVE_EVAL") == "1" and os.getenv("VEECO_GOAL_CLI"),
                         "Opt in with VEECO_LIVE_EVAL=1 and select VEECO_GOAL_CLI")
    def test_live_planner_with_synthetic_outreach(self):
        """Compare returned criteria across engines. No customer data, execution or approvals."""
        from workbench import providers

        engine = os.environ["VEECO_GOAL_CLI"]
        with self.store.tx() as db:
            providers.save_cli_settings(db, self.store.root, {"agent": engine, "enabled": True})
        g = self.launch(brief="用 Lookalike 建连 10 万个独立潜客，按有效回复人数验收。"
                        "邮件和 YouTube 分开推进，我本人负责所有真实外联。没有实际转化率。")
        req = dict(action="draft_plan", agent=engine, goal_id=g["id"], revision=g["revision"],
                   text="只设计草稿，最多六个任务。说明规模是否可行和先验证什么。")
        with self.store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, self.store.root, req)
        self.assertEqual((ctx["cli_routing_spec"] or {}).get("cli_id"), engine)
        self.assertFalse(ctx.get("fast_provider_cfg"))
        with patch.object(secretary_pulse, "_light_transport", wraps=secretary_pulse._light_transport) as call:
            turn = gp.compute_goal_pm_chat_turn(ctx)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(turn["operation"], "replace_plan")
        draft = self.apply(g, turn, action="draft_plan", text=req["text"])
        self.assertTrue(draft["criteria"])
        self.assertTrue(all(c["verifier"] and c["anti_proxy"] for c in draft["criteria"]))
        self.assertTrue(any(m["owner_type"] == "me" for m in draft["milestones"]))
        self.assertTrue(all(m.get("playbook", {}).get("test") for m in draft["milestones"]))
        print(engine, draft["summary"], [(c["text"], c["anti_proxy"]) for c in draft["criteria"]])
