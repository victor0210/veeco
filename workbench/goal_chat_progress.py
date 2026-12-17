"""Ephemeral status for an authenticated Goal conversation. Never store messages or model output."""
import copy
import threading
import time
from contextlib import contextmanager


def report(
    ctx,
    phase,
    *,
    count=0,
    reused=0,
    attempt=0,
    phases=0,
    done=0,
    total=0,
    active_phase="",
    active_nodes=None,
    node_results=None,
):
    publish = ctx.get("_progress") if isinstance(ctx, dict) else None
    if publish:
        payload = dict(phase=str(phase or ""), count=int(count or 0), reused=int(reused or 0), attempt=int(attempt or 0))
        if phases:
            payload["phases"] = int(phases)
        if done:
            payload["done"] = int(done)
        if total:
            payload["total"] = int(total)
        if active_phase:
            payload["active_phase"] = str(active_phase)[:80]
        if isinstance(active_nodes, (list, tuple)):
            payload["active_nodes"] = [str(x)[:80] for x in active_nodes[:64] if x]
        if isinstance(node_results, dict):
            allowed = {"ok", "revise", "held", "unknown"}
            payload["node_results"] = {
                str(k)[:80]: str(v)
                for k, v in list(node_results.items())[:220]
                if k and str(v) in allowed
            }
        publish(payload)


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
            if not entry or entry[0] <= time.monotonic():
                return {}
            snap = copy.deepcopy(entry[1])
            started = entry[2]
            snap["elapsed_ms"] = int(max(0.0, (time.monotonic() - started) * 1000))
            return snap

    @contextmanager
    def track(self, session, ctx, watch_id):
        if ctx.get("replay") or not isinstance(watch_id, str) or not 0 < len(watch_id) <= 120 or not ctx.get("request_id"):
            yield
            return
        key = self._key(session, ctx["goal_detail"]["line"], dict(ctx, watch_id=watch_id))
        now_m = time.monotonic()
        state = {"steps": []}
        with self._lock:
            self._live = {k: v for k, v in self._live.items() if v[0] > now_m}
            if len(self._live) < 256:
                self._live[key] = [now_m + 420, state, now_m]

        def publish(snapshot):
            cur_m = time.monotonic()
            rel_ms = int(max(0.0, (cur_m - now_m) * 1000))
            phase = str(snapshot.get("phase") or "")
            step_meta = {
                "phase": phase,
                "count": int(snapshot.get("count") or 0),
                "reused": int(snapshot.get("reused") or 0),
                "attempt": int(snapshot.get("attempt") or 0),
                "phases": int(snapshot.get("phases") or 0),
                "done": int(snapshot.get("done") or 0),
                "total": int(snapshot.get("total") or 0),
            }
            if "active_phase" in snapshot:
                step_meta["active_phase"] = str(snapshot.get("active_phase") or "")[:80]
            if isinstance(snapshot.get("active_nodes"), list):
                step_meta["active_nodes"] = list(snapshot["active_nodes"])[:64]
            if isinstance(snapshot.get("node_results"), dict):
                step_meta["node_results"] = dict(snapshot["node_results"])
            with self._lock:
                steps = state.setdefault("steps", [])
                if steps and steps[-1].get("phase") == phase:
                    steps[-1].update(step_meta)
                    steps[-1]["status"] = "running"
                else:
                    if steps:
                        steps[-1]["status"] = "done"
                        steps[-1]["duration_ms"] = max(0, rel_ms - int(steps[-1].get("started_ms") or 0))
                    steps.append({**step_meta, "status": "running", "started_ms": rel_ms, "duration_ms": 0})
                state.update(step_meta)
                entry = self._live.get(key)
                if entry is not None:
                    entry[0] = cur_m + 420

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
