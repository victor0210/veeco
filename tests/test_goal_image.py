import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import goal_image as gi, goals_plans as gp, uploads
from workbench.store import Problem, Store


class WorkflowImageTests(unittest.TestCase):
    def setUp(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow needed for image turns")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        buf = io.BytesIO()
        Image.new("RGB", (80, 48), "white").save(buf, format="PNG")
        with self.store.tx() as db:
            goal = gp.launch_goal(db, dict(canvas=True, line="personal", mode="planning", title="Test",
                                          milestones=[{"id": "a", "title": "Original", "owner_type": "me"}]))["goal"]
            db.execute("INSERT INTO lines(id,name,share,learn) VALUES('other','Other',0,0)")
            self.ids = [uploads.save_upload_bytes(db, self.store.root, line, buf.getvalue(), "diagram.png")["id"]
                        for line in ("personal", "personal", "other")]
            self.data = dict(goal_id=goal["id"], revision=goal["revision"], request_id="req",
                             agent="model:test", attachment_ids=self.ids[:2])
        self.tasks = [
            dict(id="a", title="サイト", deps=[], owner_type="agent", task_id="other", status="done"),
            dict(id="b", title="Videos", deps=[], group="Videos"),
            dict(id="c", title="Verify", deps=["b"], group="Videos"),
            dict(id="d", title="Merge", deps=["a", "c"])]

    def compute(self, data, op="append_workflow"):
        engine = dict(kind="api", provider_cfg={"id": "example"}, supports_vision=True)
        text = "```json\n" + json.dumps(dict(operation=op, tasks=self.tasks, reply="Read image",
                                           warnings=["check direction"])) + "\n```"
        with self.store.read() as db, patch.object(gi.line_routing, "_resolve_routing_engine", return_value=engine):
            ctx = gp.read_goal_pm_chat_context(db, self.store.root, data)
        with patch("workbench.providers.call_provider_chat", return_value={
                "choices": [{"message": {"content": text}}]}) as provider:
            response = gp.compute_goal_pm_chat_turn(ctx)
        if ctx.get("replay"):
            provider.assert_not_called()
        else:
            self.assertEqual(1, provider.call_count)
            payload = provider.call_args.args[1]
            self.assertNotIn("tools", payload)
            parts = payload["messages"][1]["content"]
            self.assertEqual(data.get("text", ""), json.loads(parts[0]["text"])["用户消息"])
            self.assertEqual(3, len(parts))
            self.assertTrue(parts[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        return response

    def send(self, data, op="append_workflow"):
        result = self.compute(data, op)
        with self.store.tx() as db:
            return gp.apply_goal_pm_chat_turn(db, data, result)["goal"]

    def test_image_only_append_and_replay(self):
        goal = self.send(self.data)
        old, a, b, c, d = goal["milestones"]
        self.assertEqual("a", old["id"])
        self.assertNotEqual(old["id"], a["id"])
        self.assertEqual([], a["deps"])
        self.assertEqual([], b["deps"])
        self.assertEqual(b["phase_id"], c["phase_id"])
        self.assertEqual([b["id"]], c["deps"])
        self.assertEqual([a["id"], c["id"]], d["deps"])
        self.assertEqual("planning", goal["status"])
        self.assertFalse(goal["tasks"])
        for n in (a, b, c, d):
            self.assertEqual(("me", "pending", ""), (n["owner_type"], n["status"], n["task_id"]))
        again = self.send(self.data)
        self.assertEqual(5, len(again["milestones"]))
        self.assertIn("check direction", again["pm_feed"][-1]["body"])
        attachments = again["pm_feed"][-2]["attachments"]
        self.assertEqual(self.ids[:2], [a["id"] for a in attachments])
        self.assertFalse(any("path" in a or "rel" in a for a in attachments))

    def test_ordinary_question_stale_reply_and_after_start(self):
        turn = self.compute(self.data)
        data = dict(self.data, text="What is this?", request_id="question")
        goal = self.send(data, "discuss")
        self.assertEqual(1, len(goal["milestones"]))
        self.assertEqual("What is this?", goal["pm_feed"][-2]["body"])
        with self.assertRaises(Problem), self.store.tx() as db:
            gp.apply_goal_pm_chat_turn(db, self.data, turn)
        with self.store.tx() as db:
            active = gp.goal_action(db, dict(id=goal["id"], action="finalize", revision=goal["revision"]))["goal"]
        active = self.send(dict(data, revision=active["revision"], request_id="started"))
        self.assertEqual(1, len(active["milestones"]))
        self.assertFalse(active["tasks"])

    def test_reject_invalid_graphs(self):
        for tasks in ([], self.tasks*2, [dict(self.tasks[0], deps=["a"])],
                      [dict(self.tasks[0], deps=["missing"])], [dict(id="x", title="No deps")],
                      [dict(self.tasks[0], deps=["b"]), dict(self.tasks[1], deps=["a"])],
                      [dict(id=str(i), title="test", deps=[]) for i in range(gi.goal_canvas.MAX_TASKS)]):
            with self.assertRaises(Problem):
                gi._graph(dict(tasks=tasks), 1)

    def test_wrong_line_unsupported_engine_and_failure_cleanup(self):
        with patch.object(gi.secretary_pulse, "_light_transport") as transport:
            for ids in (self.ids, ["file:///test"]):
                with self.assertRaises(Problem):
                    self.compute(dict(self.data, attachment_ids=ids, line="other"))
            with self.store.read() as db, patch.object(gi.line_routing, "_resolve_routing_engine",
                    return_value=dict(kind="cli", cli_id="claude", supports_vision=True)):
                with self.assertRaises(Problem):
                    gp.read_goal_pm_chat_context(db, self.store.root, dict(self.data, agent="claude"))
            transport.assert_not_called()
            transport.side_effect = TimeoutError
            with self.assertRaises(Problem):
                self.compute(self.data)
            self.assertFalse(Path(transport.call_args.args[7][0]).exists())
