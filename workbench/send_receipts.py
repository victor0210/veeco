"""Device-local receipts. Call reserve/complete inside Store.tx, never around provider I/O."""
import hashlib
import json

from .store import Problem, field, now, pack

PATHS = {"/api/task/followup", "/api/task/queue/add", "/api/task/queue/steer",
         "/api/task/acceptance", "/api/agent/chat", "/api/candidate/run", "/api/candidate"}


def tracked(path, data):
    return bool(data.get("request_id")) and (
        path in PATHS or (path == "/api/task/action" and data.get("action") in ("material", "resume")))


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def key(data, session):
    s = session or {}
    owner = [s.get("id"), s.get("peer_device_id"), s.get("access_scope"),
             sorted(s.get("allowed_lines") or []), s.get("allow_host_exec")]
    return "send_receipt:" + _digest([owner, field(data, "request_id", 120)])


def read(db, k):
    row = db.execute("SELECT value FROM meta WHERE key=?", (k,)).fetchone()
    return json.loads(row[0]) if row else {}


def reserve(db, path, data, session):
    k = key(data, session)
    fingerprint = _digest([path, data])
    record = read(db, k)
    if record:
        if record["fingerprint"] != fingerprint:
            raise Problem("请求编号已用于不同内容", 409)
        if record["status"] != "accepted":
            raise Problem("送达状态待核对，请勿重复发送", 409, {"pending_receipt": True})
        return k, record["result"]
    db.execute("INSERT INTO meta(key,value) VALUES(?,?)",
               (k, pack(dict(fingerprint=fingerprint, status="pending", created=now()))))
    return k, None


def complete(db, k, result):
    record = read(db, k)
    # Never replay cancellation instructions, full chat history or stale snapshots.
    receipt = {name:result[name] for name in (
        "id", "round", "stage", "msg_id", "interrupted", "finalized", "status", "version",
        "merged", "task_id", "followup", "mode", "queued", "action") if name in result}
    if result.get("thread"):
        receipt["thread_id"] = result["thread"].get("id")
    if result.get("queued_messages"):
        receipt.setdefault("msg_id", result["queued_messages"][-1]["id"])
    record.update(status="accepted", result=receipt)
    db.execute("UPDATE meta SET value=? WHERE key=?", (pack(record), k))
    return receipt


def lookup(db, data, session):
    record = read(db, key(data, session))
    return {"status": record.get("status", "missing"), "result": record.get("result")}
