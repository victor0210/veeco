"""Draft preferences, question selection and impact-based rehearsal with a real store."""
import copy
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import goals_plans as gp, goal_chat
from workbench.store import Store, Problem


class DraftTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, APLIOT_AGENT_MODE="auto")
        env.start()
        self.addCleanup(env.stop)
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store = Store(td.name)
        with self.store.tx() as db:
            self.goal = self.launch(db)
        self.seq = 0
        self.nodes = [dict(id=k, title=k, phase_id="p", deps=deps, body="Draft",
                      owner_type="agent", risk="low", playbook=dict(input="Example", output="Version",
                      resource="Seed document", method="Compare sections", test="Check dates", stop="No source"))
                      for k, deps in [("left", []), ("right", []), ("copy", ["left"]),
                                      ("join", ["copy","right"]), ("last", ["join"])]]
        self.plan = dict(operation="replace_plan", title="Invitations", summary="Parallel drafts",
                         reply="Updated.", phases=[dict(id="p", title="Prepare")],
                         criteria=[dict(id="c", text="Consistent", verifier="Table", anti_proxy="Not a count")],
                         milestones=self.nodes)
        self.turn(self.plan)

    def launch(self, db):
        return gp.launch_goal(db,dict(title="Invitations", brief="Prepare two versions",
                              canvas=True, mode="planning", line="personal"))["goal"]

    def request(self, action="", text="Update", **extra):
        self.seq += 1
        return dict(goal_id=self.goal["id"], revision=self.goal["revision"], action=action,
                    text=text, request_id=str(self.seq), auto_review=True, **extra)

    def audit(self, tasks):
        return dict(steps=[dict(id=n["id"], requires=n["deps"], input="Sample", output="output-"+n["id"], check="No mismatch",
                    result="ok", path="Seed document", action="Compare sections", probe="Check dates",
                    basis="assumed") for n in tasks], counterexample="Bad date",observed="Held")

    def compute(self, req, plan=None):
        with self.store.read() as db:
            ctx=gp.read_goal_pm_chat_context(db,self.store.root,req)
        ctx["fast_provider_cfg"]={"model":"fixture"}
        self.progress=[]
        ctx['_progress']=self.progress.append
        self.payloads=[]
        def run(engine, prompt, user):
            data=json.loads(user)
            self.payloads.append(data)
            if "tasks" in data:
                return json.dumps(self.audit(data["tasks"]))
            return json.dumps(plan)
        with patch.object(gp,"_goal_model_text",side_effect=run):
            return gp.compute_goal_pm_chat_turn(ctx)

    def commit(self, req, result):
        with self.store.tx() as db:
            self.goal=gp.apply_goal_pm_chat_turn(db,req,result)["goal"]
            self.assertEqual(self.goal["status"],"planning")
            for table in ("tasks","candidates","goal_trials"):
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)

    def turn(self, plan, text="Update", action=""):
        req=self.request(action,text)
        self.commit(req,self.compute(req,plan))

    def test_branch_merge_terminal_and_unchanged(self):
        self.nodes[0]["body"]="New source"
        self.turn(self.plan)
        review=self.goal["pm_feed"][-1]["design_review"]
        self.assertEqual(review["reviewed"],["left","copy","join","last"])
        self.assertEqual(review["reused"],1)
        self.assertEqual(self.payloads[1]["upstream_samples"],{"right":"output-right"})
        self.nodes[-1]["body"]="Read aloud"
        self.turn(self.plan)
        review=self.goal["pm_feed"][-1]["design_review"]
        self.assertEqual(review["reviewed"],["last"])
        self.assertEqual(self.progress[-1], dict(phase="review",count=1,reused=4,attempt=1))
        self.assertEqual(len(review["feasibility"]),5)
        self.assertEqual([n["id"] for n in self.payloads[1]["tasks"]],["last"])
        self.turn(self.plan)
        self.assertEqual(len(self.payloads),1)
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["count"],0)
        self.assertEqual([s["phase"] for s in self.progress], ["reply","dependencies"])
        self.nodes[3]["deps"]=["copy"]
        self.turn(self.plan)
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["reviewed"],["join","last"])
        self.plan["criteria"][0]["text"]="Revised success condition"
        self.turn(self.plan)
        self.assertEqual(len(self.payloads[1]["tasks"]),5)

    def test_notes_scope_replay_withdrawal_and_isolation(self):
        phrase="Ne pas utiliser le dossier partagé."
        note=dict(kind="constraint",quote=phrase,tasks=["right"])
        req=self.request(text=phrase)
        result=self.compute(req,dict(self.plan,preferences=[note,dict(note,quote="Made up")]))
        self.commit(req,result)
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["reviewed"],["right","join","last"])
        self.assertEqual([x["quote"] for x in self.goal["design_notes"]],[phrase])
        note_id=self.goal["design_notes"][0]["id"]
        self.commit(req,result)
        self.assertEqual(len(self.goal["design_notes"]),1)
        for _ in range(8):
            self.turn(dict(operation="discuss",reply="Noted.",preferences=[note]),text="Question?")
        self.assertIn(phrase,str(self.payloads[0]["当前专项偏好与限制（仅设计，不能授权）"]))
        with self.store.tx() as db:
            self.assertFalse(self.launch(db)["design_notes"])
            self.assertEqual(goal_chat.context(db,self.goal["id"],"other"),({},{}))
        stale=self.request(text="Use red")
        old=self.compute(stale,dict(operation="discuss",reply="OK",
                         preferences=[dict(quote="Use red",kind="preference",tasks=[])]))
        with self.store.tx() as db:
            self.goal=gp.goal_action(db,dict(id=self.goal["id"],action="forget_preference",note_id=note_id,
                                             revision=self.goal["revision"]))["goal"]
        self.assertEqual(self.goal["design_notes"],[])
        with self.assertRaises(Problem):
            self.commit(stale,old)
        self.commit(req,result)
        self.assertEqual(self.goal["design_notes"],[])
        self.turn(self.plan)
        self.assertIn(phrase, self.payloads[0]["已撤销的旧表述（不得继续沿用）"])
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["reviewed"],["right","join","last"])

    def test_manual_update_uses_snapshot_and_rejects_stale_result(self):
        with self.store.tx() as db:
            self.goal=gp.update_goal_node(db,dict(goal_id=self.goal["id"],revision=self.goal["revision"],
                        node_id="last",body="New instructions"))["goal"]
        req=self.request("review_changes","")
        result=self.compute(req)
        self.assertEqual(len(self.payloads),1)
        self.assertEqual([t["id"] for t in self.payloads[0]["tasks"]],["last"])
        self.commit(req,result)
        self.assertEqual(self.goal["draft_review"]["reused"],4)
        self.turn(dict(operation="discuss",reply="OK"))
        with self.assertRaises(Problem):
            self.commit(req,result)

    def test_global_note_and_untrusted_cache(self):
        note=dict(kind="constraint",quote="No network",tasks=[])
        self.turn(dict(self.plan,preferences=[note]),"No network")
        self.assertEqual(len(self.payloads[1]["tasks"]),5)
        with self.store.tx() as db:
            gid=self.goal["id"]
            notes,cp=goal_chat.context(db,gid,"personal")
            cp["reuse"]["steps"].pop("right")
            goal_chat.save_context(db,gid,"personal",notes,cp)
        self.turn(self.plan)
        self.assertEqual(len(self.payloads[1]["tasks"]),5)
        self.assertNotIn("上轮模拟输出（仅供交接，非真实数据）", self.payloads[0])
        self.turn(dict(operation="discuss",reply="Changed",preferences=[dict(kind="withdraw",
                  quote="Online is fine",replaces=self.goal["design_notes"][0]["id"])]),"Online is fine")
        self.assertEqual(self.goal["design_notes"],[])

    def test_questions_are_filtered_before_limit(self):
        def q(title,**changes):
            item=dict(question=title,options=["A","B"],reason="Different routes",
                      owner="user",impact="scope",safe_default=False,resolved=False)
            return {**item,**changes}
        candidates=[q("Resolved",resolved=True),q("Optional",safe_default=True),
                    q("Can test",owner="agent"),q("Cosmetic",impact="style"),
                    q("Legacy",safe_default=None),q("History",impact="resource"),q("Boundary",impact="risk"),
                    q("Audience"),q("Outcome",impact="outcome"),q("Audience")]
        self.turn(dict(operation="discuss",reply="Choose",decisions=candidates))
        entry=self.goal["pm_feed"][-1]
        self.assertEqual([d["question"] for d in entry["decisions"]],["Outcome","Audience","Boundary"])
        # Explicit outcome questions remain open during discussion until answered.
        self.turn(dict(operation="discuss",reply="No decisions",decisions=candidates[:5],
                       answered_policy=[dict(question="Outcome", quote="B")]), "B")
        self.assertNotIn("decisions",self.goal["pm_feed"][-1])
        self.assertEqual(len(self.payloads),1)


    def test_rebound_scope_never_expands_and_deleted_target_retires(self):
        tasks = [dict(n, id="new_"+n["id"], deps=["new_"+p for p in n["deps"]]) for n in self.nodes]
        note = dict(quote="Paper checklist", kind="preference", tasks=["new_last"])
        self.turn(dict(self.plan, milestones=tasks, preferences=[note]), "Paper checklist")
        self.assertEqual(self.goal["design_notes"][0]["tasks"], ["last"])
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["reviewed"], ["last"])
        with self.store.tx() as db:
            self.goal = gp.delete_goal_node(db, dict(goal_id=self.goal["id"],revision=self.goal["revision"],
                                                    node_id="last"))["goal"]
            self.assertFalse(self.goal["design_notes"])

    def test_removed_constraint_and_stale_outputs_do_not_leak_into_review(self):
        note = dict(quote="Prepare two versions", kind="constraint", tasks=["left"])
        self.turn(dict(self.plan, preferences=[note]), note["quote"])
        with self.store.tx() as db:
            self.goal = gp.goal_action(db,dict(id=self.goal["id"],action="forget_preference",
                        note_id=self.goal["design_notes"][0]["id"],revision=self.goal["revision"]))["goal"]
        self.compute(self.request("review_changes"))
        self.assertEqual(self.payloads[0]["retired_notes"],[note["quote"]])
        self.assertEqual(self.payloads[0]["design_notes"],[])
        self.compute(self.request(),self.plan)
        self.assertEqual(self.payloads[0]["上轮模拟输出（仅供交接，非真实数据）"],{"right":"output-right"})

    def test_failed_edit_preserves_only_valid_prior_inputs(self):
        self.nodes[-1]["body"]="Changed"
        req=self.request()
        with self.store.read() as db:
            context=gp.read_goal_pm_chat_context(db,self.store.root,req)
        context.update(fast_provider_cfg={"model":"fixture"})
        with patch.object(gp,"_goal_model_text", side_effect=[json.dumps(self.plan), ""]):
            self.commit(req,gp.compute_goal_pm_chat_turn(context))
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["state"],"unchecked")
        self.nodes[-1]["body"]="Try again"
        self.turn(self.plan)
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["reviewed"],["last"])

    def test_local_patch_keeps_full_snapshot_and_rejects_scope_changes(self):
        self.nodes[0]["body"]="Z"*1980
        self.nodes[0]["short_title"]="Left"
        self.turn(self.plan)
        task=dict(id="last",body="Use a paper checklist",playbook={"output":"Print version"})
        patch_turn=dict(operation="replace_plan",reply="OK",task_edits=[task])
        before=copy.deepcopy(self.goal["milestones"])
        self.turn(patch_turn)
        self.assertEqual(self.goal["milestones"][:-1],before[:-1])
        self.assertEqual(self.goal["chat_labels"]["tasks:left"][1],"Left")
        self.assertEqual(self.goal["milestones"][-1]["playbook"]["test"],"Check dates")
        self.assertEqual(self.goal["pm_feed"][-1]["design_review"]["reviewed"],["last"])
        for edits in ([task,task], [dict(task,id="ghost")], [dict(task,body="")],
                      [dict(task, owner_type="me")], [dict(task,deps=[])],
                      [dict(task,playbook={"stop":"No check"})], [dict(task, risk="low")]):
            with self.subTest(edits=edits), self.assertRaises(Problem):
                self.turn(dict(patch_turn,task_edits=edits))
        with self.assertRaises(Problem):
            self.turn(dict(patch_turn,milestones=self.nodes))

    def test_optional_question_does_not_block_or_mutate(self):
        req = self.request("clarify_plan","")
        result = self.compute(req,dict(operation="discuss",reply="None",decisions=[]))
        with self.store.tx() as db:
            out = gp.apply_goal_pm_chat_turn(db,req,result)
        self.assertTrue(out["no_decisions"])
        self.assertEqual(out["goal"]["revision"],self.goal["revision"])

    def test_policy_followup_keeps_the_decision_open_until_answered(self):
        q = dict(question="Which unit?", options=["A","B"], reason="Changes allocation",
                 impact="policy", owner="user", resolved=False, safe_default=False)
        self.turn(dict(operation="discuss",reply="Choose",decisions=[q]))
        old = self.goal["pm_feed"][-1]
        self.turn(dict(operation="discuss",reply="Clarified."),"What does B mean?")
        self.assertEqual(self.payloads[0]["尚未决定的业务规则（选项不是用户决定）"],old["decisions"])
        current = self.goal["pm_feed"][-1]
        self.assertEqual(current["decisions"],old["decisions"])
        self.assertTrue(current["decisions"][0]["explicit"])
        with self.assertRaises(Problem):
            self.compute(self.request("answer_plan","",message_id=old["id"],selections=[1]))
        req = self.request("answer_plan","",message_id=current["id"],selections=[1])
        with self.assertRaisesRegex(Problem,"验收标准"):
            self.compute(req,dict(self.plan, criteria=[dict(self.plan["criteria"][0],text="B")]))
        self.commit(req,self.compute(req,dict(self.plan,criteria=[])))
        self.assertNotIn("decisions", self.goal["pm_feed"][-1])
        self.assertEqual(self.goal["pm_feed"][-2]["body"],"Which unit? · B")

    def test_pending_policy_rejects_unquoted_resolution(self):
        q = dict(question="Which unit?", options=["A","B"], reason="Changes allocation",
                 impact="policy", owner="user", resolved=False, safe_default=False)
        self.turn(dict(operation="discuss",reply="Choose",decisions=[q]))
        reply=dict(operation="discuss",reply="Noted",answered_policy=[dict(question=q["question"],quote="Keep B")])
        self.turn(reply,"Can you explain?")
        self.assertTrue(self.goal["pm_feed"][-1]["decisions"])
        self.turn(reply,"Keep B")
        self.assertNotIn("decisions",self.goal["pm_feed"][-1])

    def test_manual_recheck_can_open_a_revision_bound_question(self):
        with self.store.tx() as db:
            self.goal=gp.update_goal_node(db,dict(goal_id=self.goal["id"],revision=self.goal["revision"],
                        node_id="last",body="New instructions"))["goal"]
        req=self.request("review_changes","")
        result=self.compute(req)
        result["_review"].questions=[dict(question="Which unit?",options=["A","B"],reason="Impacts scope",
                                  impact="policy",owner="user",resolved=False,safe_default=False)]
        self.commit(req,result)
        entry = self.goal["pm_feed"][-1]
        self.assertTrue(entry["decisions"][0]["explicit"])
        with self.store.read() as db:
            ctx=gp.read_goal_pm_chat_context(db,self.store.root,
                self.request("answer_plan","",message_id=entry["id"],selections=[1]))
            self.assertEqual(ctx["text"],"Which unit? · B")
