import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import goals_plans as gp
from workbench.server import mutate
from workbench.store import Store, Problem, claim, finish, rows, task_action


def task(name, *deps, phase=None, **options):
    return dict(id=name, title=name, deps=list(deps), phase_id=phase or name,
                phase_title=phase or name, flow="brief", **options)


class CanvasTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"})
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(tmp.name)

    def plan(self, nodes, **extra):
        with self.store.tx() as db:
            self.gid = mutate(db, "/api/goal/launch", dict(
                line="personal", title="Review sources", canvas=True, mode="planning",
                milestones=nodes, criteria=["compare inputs"], **extra))["id"]
            detail = gp.get_goal_detail(db, self.gid)
            self.assertTrue(detail["canvas"])
            self.assertFalse(detail["tasks"])
            return detail

    def operate(self, op, **kwargs):
        with self.store.tx() as db:
            rev = gp.get_goal_detail(db, self.gid)["revision"]
            return mutate(db, "/api/goal/action", dict(id=self.gid, action=op, revision=rev, **kwargs))["goal"]

    def run_next(self):
        with self.store.tx() as db:
            job = claim(db, {"codex", "claude", "antigravity", "deepseek", "local"})
            self.assertIsNotNone(job)
            before = job["id"]
            finish(db, job, {"output": "source-" + before, "pass": True})
            return before

    def test_fan_out_scope_hold_fan_in_and_idempotence(self):
        self.plan([task("A"), task("B"), task("C", "A", phase="merge"),
                   task("D", "A", "B", phase="merge")])
        launched = self.operate("finalize")
        self.assertEqual(2, len(launched["tasks"]))
        self.assertEqual(2, len(self.operate("finalize")["tasks"]))
        a, b = [m["task_id"] for m in launched["milestones"][:2]]
        self.operate("hold_phase", phase_id="B")
        self.operate("pause")
        resumed = self.operate("resume")
        self.assertEqual(["B"], resumed["canvas_holds"])
        self.assertEqual("paused", next(t["status"] for t in resumed["tasks"] if t["id"] == b))
        for _ in range(4):
            self.assertEqual(a, self.run_next())
            with self.store.tx() as db:
                if gp.get_goal_detail(db, self.gid)["milestones"][0]["status"] == "done":
                    break
        with self.store.tx() as db:
            gp.on_goal_task_finished(db, a)
            det = gp.get_goal_detail(db, self.gid)
            c = det["milestones"][2]["task_id"]
            self.assertTrue(c)
            self.assertFalse(det["milestones"][3]["task_id"])
            self.assertEqual([a], [r["dst_task"] for r in rows(db, "SELECT dst_task FROM task_links WHERE src_task=? AND kind='context_ref'", (c,))])
        self.operate("resume_phase", phase_id="B")
        for _ in range(12):
            self.run_next()
            with self.store.read() as db:
                det = gp.get_goal_detail(db, self.gid)
                if det["status"] == "review":
                    break
        self.assertEqual("review", det["status"])
        self.assertEqual(4, len(det["tasks"]))
        d = det["milestones"][3]["task_id"]
        with self.store.read() as db:
            self.assertEqual({a,b}, {r["dst_task"] for r in rows(db, "SELECT dst_task FROM task_links WHERE src_task=? AND kind='context_ref'", (d,))})
        self.assertEqual("done", self.operate("complete")["status"])

    def test_human_and_external_risk_never_dispatch_on_resume(self):
        self.plan([task("later", "me"), task("me", owner_type="me"),
                   task("mail", risk="external", status="done", task_id="other-line")])
        self.assertFalse(self.operate("finalize")["tasks"])
        self.operate("pause")
        self.assertFalse(self.operate("resume")["tasks"])
        with self.assertRaises(Problem):
            self.operate("complete")
        with self.store.tx() as db:
            detail = gp.update_goal_node(db, dict(goal_id=self.gid, node_id="me", status="done"))["goal"]
            self.assertEqual(["later"], [t["title"] for t in detail["tasks"]])

    def test_proposal_needs_confirmation_and_holds_existing_tasks(self):
        g = self.plan([task("A")])
        active = self.operate("finalize")
        with self.store.tx() as db:
            req = dict(goal_id=self.gid, revision=g["revision"], text="add")
            result = dict(operation="replace_plan", milestones=[task("B", task_id="alien", status="done")])
            with self.assertRaises(Problem):
                gp.apply_goal_pm_chat_turn(db, req, result)
            req["revision"] = active["revision"]
            after = gp.apply_goal_pm_chat_turn(db, req, result)["goal"]
            self.assertEqual(1,len(after["tasks"]))
            self.assertTrue(after["canvas_proposal"])
        accepted = self.operate("apply_plan")
        self.assertEqual({"A","B"}, {t["title"] for t in accepted["tasks"]})
        self.assertFalse(accepted["canvas_proposal"])
        with self.assertRaises(Problem):
            self.operate("apply_plan")

    def test_invalid_graph_and_local_pause(self):
        for nodes in ([task("a","b")], [task("a","b"),task("b","a")], [task("a"),task("a")]):
            with self.assertRaises(Problem):
                self.plan(nodes)
        self.plan([task("A"),task("B")])
        first = self.operate("finalize")["nodes"][0]["execution"]
        with self.store.tx() as db:
            task_action(db, first["id"], "pause", first)
        self.operate("pause")
        det = self.operate("resume")
        self.assertEqual("paused",det["nodes"][0]["execution"]["status"])

    def test_pending_branch_hold_survives_prerequisite_completion(self):
        self.plan([task("sign", owner_type="me"), task("later", "sign", phase="batch"),
                   task("manual", "sign", phase="batch", owner_type="me")])
        self.operate("finalize")
        self.operate("hold_phase", phase_id="batch")
        with self.store.tx() as db:
            det = gp.update_goal_node(db, dict(goal_id=self.gid, node_id="sign", status="done"))["goal"]
            self.assertFalse(det["tasks"])
            with self.assertRaises(Problem):
                gp.update_goal_node(db, dict(goal_id=self.gid, node_id="manual", status="done"))
        self.assertEqual(["later"], [t["title"] for t in self.operate("resume_phase",phase_id="batch")["tasks"]])

    def test_plan_cannot_be_activated_indirectly_or_delegate(self):
        self.plan([task("contact", owner_type="external",owner_member_id="untrusted")])
        for action in ("pause","resume","archive","unarchive","reactivate","reopen"):
            with self.assertRaises(Problem):
                self.operate(action)
        active = self.operate("finalize")
        self.assertFalse(active["tasks"])
        self.assertEqual("me",active["nodes"][0]["owner_type"])
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                gp.update_goal_node(db,dict(goal_id=self.gid,node_id="contact",delegate_now=True))
            reply = gp.apply_goal_pm_chat_turn(db,dict(goal_id=self.gid,text="ping"),
                dict(operation="draft_nudge",nudge={"node_id":"contact"}))
            self.assertFalse(reply["goal"]["pending_approvals"])

    def test_evaluation_does_not_skip_open_manual_gate_or_resume_paused_goal(self):
        from workbench import goal_evaluator
        self.plan([task("human", owner_type="me")])
        for action in ("finalize","pause"):
            current = self.operate(action)
            with self.store.tx() as db:
                for decision in ("pass","reject"):
                    with self.assertRaises(Problem):
                        goal_evaluator.update_criterion_verdict(
                            db, self.gid, current["criteria"][0]["id"], action=decision)
                self.assertEqual(current["status"],gp.get_goal_detail(db,self.gid)["status"])
                self.assertFalse(gp.get_goal_detail(db,self.gid)["tasks"])

    def test_delivered_task_cannot_requeue_under_accepted_goal(self):
        from workbench.store import continue_task
        self.plan([task("review")])
        det = self.operate("finalize")
        tid = det["tasks"][0]["id"]
        for _ in range(4):
            self.run_next()
            with self.store.read() as db:
                if gp.get_goal_detail(db,self.gid)["status"] == "review":
                    break
        for state in ("review","done"):
            if state == "done":
                self.operate("complete")
            with self.store.tx() as db:
                with self.assertRaises(Problem):
                    continue_task(db,tid,dict(prompt="another round"))
                self.assertEqual("done",gp.get_goal_detail(db,self.gid)["tasks"][0]["status"])

    def test_pm_surfaces_persist_without_action_or_user_injection(self):
        g = self.plan([task("audit")])
        with self.store.tx() as db:
            payload = dict(goal_id=self.gid, text="**literal**",revision=g["revision"])
            gp.apply_goal_pm_chat_turn(db,payload,dict(operation="discuss",reply="**Answer**",
                surfaces=[{"component":"veeco.callout","props":{"body":"<em>note</em>"}},
                          {"component":"veeco.task_status","props":{"id":"alien"}},
                          {"component":"veeco.metric_grid","props":{"items":[{"label":"Rows","value":0}]}}]))
        with self.store.read() as db:
            items = gp.get_goal_detail(db,self.gid)["pm_feed"]
            self.assertEqual("**literal**",items[-2]["body"])
            self.assertNotIn("surfaces",items[-2])
            self.assertEqual(["veeco.callout","veeco.metric_grid"],[c["component"] for c in items[-1]["surfaces"]])

    def test_atomic_draft_links_preserve_other_inputs_and_never_dispatch(self):
        g = self.plan([task("a"),task("b"),task("c","a","b")])
        with self.assertRaises(Problem):
            self.operate("canvas_link",operation="add",source="c",target="a")
        with self.assertRaises(Problem):
            self.operate("canvas_link",operation="remove",source="foreign",target="c")
        self.assertEqual(1,g["revision"])
        inserted=self.operate("canvas_link",operation="insert",source="a",target="c",title="Check evidence")
        new=inserted["milestones"][-1]
        self.assertFalse(inserted["tasks"])
        self.assertEqual(["a"],new["deps"])
        self.assertEqual({"b",new["id"]},set(inserted["milestones"][2]["deps"]))
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                gp.goal_action(db,dict(id=self.gid,action="canvas_link",operation="create",
                                       revision=g["revision"],title="stale"))
        self.operate("canvas_link",operation="remove",source="b",target="c")
        self.operate("canvas_link",operation="add",source="b",target="c")
        self.operate("finalize")
        with self.assertRaises(Problem):
            self.operate("canvas_link",operation="remove",source="b",target="c")

    def test_old_tree_draft_in_canvas_preserves_latest_link_and_chat_focus(self):
        with self.store.tx() as db:
            detail = gp.launch_goal(db,dict(line="personal", title="Old plan",mode="planning",
                                           milestones=[task("a"),task("b")]))["goal"]
            request = dict(goal_id=detail["id"],focus_id="b",focus_kind="task",text="what next?")
            ctx = gp.read_goal_pm_chat_context(db,self.store.root,request)
            self.assertEqual(["b"],ctx["focus"])
            with patch.object(gp,"_compute_goal_pm_chat_turn",return_value={
                    "operation":"replace_plan","milestones":[task("a"),task("b")]}):
                reply=gp.compute_goal_pm_chat_turn(ctx)
            gp.goal_action(db,dict(id=detail["id"],action="canvas_link",operation="add",
                                   source="a",target="b",revision=detail["revision"]))
            with self.assertRaises(Problem):
                gp.apply_goal_pm_chat_turn(db,request,reply)
            self.assertEqual(["a"],gp.get_goal_detail(db,detail["id"])["nodes"][1]["deps"])
