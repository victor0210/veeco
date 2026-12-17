"""Goal status is transient, isolated from other readers, retries and the saved feed."""
from unittest import TestCase
from unittest.mock import patch

from workbench.goal_chat_progress import LiveTurns, report


class ProgressTest(TestCase):
    def test_retry_isolation_cleanup_and_expiry(self):
        registry = LiveTurns()
        req = dict(goal_id="g", request_id="r", watch_id="a")
        ctx = dict(goal_detail=dict(line="l"), goal_id="g", request_id="r", text="private")
        other = ctx.copy()
        with registry.track("s", ctx, "a"):
            report(ctx, "draft", phases=2, count=5)
            snap1 = registry.read("s", "l", req)
            self.assertEqual(snap1["phase"], "draft")
            self.assertEqual([x["phase"] for x in snap1["steps"]], ["prepare", "draft"])
            self.assertEqual(snap1["steps"][0]["status"], "done")
            self.assertEqual(snap1["steps"][1]["status"], "running")
            report(ctx, "verify_angles", count=5, done=2, total=3)
            snap2 = registry.read("s", "l", req)
            self.assertEqual([x["phase"] for x in snap2["steps"]], ["prepare", "draft", "verify_angles"])
            self.assertEqual(snap2["steps"][1]["status"], "done")
            self.assertEqual(snap2["done"], 2)
            self.assertEqual(snap2["total"], 3)
            self.assertNotIn("private", str(snap2))
            report(ctx, "review", count=2, reused=3)
            snap = registry.read("s", "l", req)
            self.assertEqual((snap["phase"], snap["count"], snap["reused"], snap["attempt"]), ("review", 2, 3, 0))
            for session, line, data in [("s", "other", req), ("other", "l", req),
                                        *[("s", "l", dict(req, **{k: "other"})) for k in req]]:
                self.assertEqual(registry.read(session, line, data), {})
            retry = dict(req, watch_id="b")
            with self.assertRaises(RuntimeError), registry.track("s", other, "b"):
                report(other, "save")
                self.assertEqual(registry.read("s", "l", retry)["phase"], "save")
                raise RuntimeError("save failed")
            self.assertEqual(registry.read("s", "l", retry), {})
            self.assertEqual(registry.read("s", "l", req)["phase"], "review")
            with patch("workbench.goal_chat_progress.time.monotonic", return_value=float("inf")):
                self.assertEqual(registry.read("s", "l", req), {})
        self.assertEqual(registry.read("s","l",req), {})
        self.assertNotIn("_progress", ctx)
        with registry.track("s", dict(ctx,replay=True), "a"):
            self.assertEqual(registry.read("s","l",req), {})
