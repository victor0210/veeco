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
            report(ctx, "review", count=2, reused=3)
            expected = dict(phase="review", count=2, reused=3, attempt=0)
            self.assertEqual(registry.read("s","l",req), expected)
            for session,line,data in [("s","other",req), ("other","l",req),
                                      *[("s","l",dict(req, **{k:"other"})) for k in req]]:
                self.assertEqual(registry.read(session,line,data), {})
            retry = dict(req, watch_id="b")
            with self.assertRaises(RuntimeError), registry.track("s", other, "b"):
                report(other, "save")
                self.assertEqual(registry.read("s","l",retry)["phase"], "save")
                raise RuntimeError("save failed")
            self.assertEqual(registry.read("s","l",retry), {})
            self.assertEqual(registry.read("s","l",req), expected)
            with patch("workbench.goal_chat_progress.time.monotonic", return_value=float("inf")):
                self.assertEqual(registry.read("s","l",req), {})
        self.assertEqual(registry.read("s","l",req), {})
        self.assertNotIn("_progress", ctx)
        with registry.track("s", dict(ctx,replay=True), "a"):
            self.assertEqual(registry.read("s","l",req), {})
