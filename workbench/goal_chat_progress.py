"""Ephemeral status for an authenticated Goal conversation. Never store messages or model output."""
import threading
import time
from contextlib import contextmanager


def report(ctx, phase, *, count=0, reused=0, attempt=0):
    publish = ctx.get("_progress")
    if publish:
        publish(dict(phase=phase, count=count, reused=reused, attempt=attempt))


class LiveTurns:
    """One registry per HTTP handler/store. A retry keeps request_id but gets a fresh watch_id."""

    def __init__(self):
        self._lock = threading.Lock()
        self._live = {}

    @staticmethod
    def _key(session, line, data):
        return (session, line, data.get("goal_id"), data.get("request_id"), data.get("watch_id"))

    def read(self, session, line, data):
        key = self._key(session, line, data)
        if not all(isinstance(x, str) and x for x in key):
            return {}
        with self._lock:
            entry = self._live.get(key)
            return dict(entry[1]) if entry and entry[0] > time.monotonic() else {}

    @contextmanager
    def track(self, session, ctx, watch_id):
        if ctx.get("replay") or not isinstance(watch_id, str) or not 0 < len(watch_id) <= 120 or not ctx.get("request_id"):
            yield
            return
        key = self._key(session, ctx["goal_detail"]["line"], dict(ctx, watch_id=watch_id))
        now = time.monotonic()
        state = {}
        with self._lock:
            self._live = {k:v for k,v in self._live.items() if v[0] > now}
            if len(self._live) < 256:
                self._live[key] = (now + 120, state)

        def publish(snapshot):
            with self._lock:
                state.update(snapshot)

        ctx["_progress"] = publish
        try:
            report(ctx, "prepare")
            yield
        finally:
            ctx.pop("_progress", None)
            with self._lock:
                current = self._live.get(key)
                if current and current[1] is state:
                    del self._live[key]
