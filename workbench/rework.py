"""Terminal-round rework. A delivered phase must not be queued with an invalid stage."""
from __future__ import annotations

import json

from . import task_queue
from .store import Problem, digest, event, now, one, pack, rows, task_phases, _parse_json_obj

INTENT = "task_rework_intent:"
WAIT_REASON = "已打回，等待补充本次返工要求"


def has_intent(db, tid):
    return bool(db.execute("SELECT 1 FROM meta WHERE key=?", (INTENT+tid,)).fetchone())
FAIL_REASON = "不能安全接续旧回合；已保留原交付及排队要求，请重新确认"


def _context(db, tid, *, statuses):
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
    phases = task_phases(db, tid, c["flow"])
    if (t["status"] not in statuses or not phases or int(t["stage"] or 0) != len(phases)
            or t["lease"] or c["target"] or c["flow"] == "archive"
            or db.execute("SELECT 1 FROM releases WHERE task=?", (tid,)).fetchone()):
        raise Problem("当前回合不能直接返工；原交付未变更", 409)
    if db.execute("SELECT 1 FROM meta WHERE key IN (?,?)", ("archive:task:"+tid, "turn_grant:"+tid)).fetchone():
        raise Problem("当前任务已归档或受单轮授权保护，请先核对", 409)
    mode = db.execute("SELECT value FROM meta WHERE key=?", ("task_mode:"+tid,)).fetchone()
    if mode and str(mode["value"]) == "computer_use":
        raise Problem("电脑操作任务需要重新确认本轮授权，请从任务详情显式接续", 409)
    if c["goal"]:
        g = db.execute("SELECT status,canvas FROM goal_specs WHERE goal=?", (c["goal"],)).fetchone()
        if not g or g["canvas"] or g["status"] != "active":
            raise Problem("请回到专项确认新的返工节点，原交付保留", 409)
    delivered = db.execute("SELECT * FROM deliveries WHERE task=?", (tid,)).fetchone()
    if not delivered or not delivered["body"] or digest(delivered["body"]) != delivered["hash"]:
        raise Problem("缺少可校验的原回合交付，不能自动返工", 409)
    d = db.execute("SELECT id,body,created FROM events WHERE task=? AND kind='delivered' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
    if not d or not str(d["body"]).endswith(str(delivered["hash"])):
        raise Problem("原交付事件与当前回执不一致", 409)
    u = db.execute("SELECT id FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
    a = db.execute("SELECT id,body FROM events WHERE task=? AND kind='turn_assistant' ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
    if (not a or (u and int(a["id"]) <= int(u["id"])) or int(a["id"]) >= int(d["id"])
            or _parse_json_obj(a["body"]).get("text") != delivered["body"]):
        raise Problem("原交付尚未完整写入回合历史，不能自动清除当前阶段", 409)
    return t, c, phases, dict(delivered), dict(d)


def _mark_waiting(db, tid, t, delivery, d):
    next_rev = int(t["revision"]) + 1
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (INTENT+tid, pack({"task_revision": next_rev, "delivery_hash":delivery["hash"],"delivery_event":d["id"]})),
    )
    db.execute("UPDATE tasks SET status='waiting',wake=0,lease='',expires=0,tries=0,reason=?,revision=?,updated=? WHERE id=?",
               (WAIT_REASON, next_rev, now(), tid))
    event(db, tid, "rework_requested", pack({"delivery": delivery["hash"],"revision":next_rev}))


def request(db, tid, *, line, note="", revision=None):
    """Reject one delivered task; wait for an actual instruction if none was supplied."""
    t, c, phases, delivery, d = _context(db, tid, statuses={"done"})
    if str(c["line"]) != str(line) or (revision is not None and int(revision) != int(t["revision"])):
        raise Problem("事项和任务已更新或不在当前工作线，请刷新", 409)
    if len(note) > 12000:
        raise Problem("返工要求长度须不超过 12000 字")
    _mark_waiting(db, tid, t, delivery, d)
    if note:
        task_queue.enqueue_message(db,tid,note,source="reject_rework",integration_mode="tail_followup")
    return {"waiting_for_instruction": not bool(task_queue.list_queue(db,tid)),
            "revision":one(db,"SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]}


def _snapshot(db, tid, c, phases, delivery, d, ids):
    steps=rows(db,"SELECT stage,agent,output,created FROM steps WHERE task=? ORDER BY stage",(tid,))
    art=rows(db,"SELECT id,rel_path,name,sha256,size,stage,round FROM task_artifacts WHERE task=? ORDER BY created,id",(tid,))
    event(db,tid,"rework_snapshot",pack({"delivery_hash":delivery["hash"],"delivery_event":d["id"],
        "criteria":c["criteria"],"phase_names":phases,"steps":steps,"artifacts":art,"queue_ids":ids}))


def _validate_intent(t, delivery, d, intent):
    # Enqueue/edit increments task revision, so newer revisions are expected.
    # The matching delivery event and hash and latest completed round are the authority.
    if (int(intent.get("task_revision") or 0)>int(t["revision"])
        or intent.get("delivery_hash")!=delivery["hash"] or intent.get("delivery_event")!=d["id"]):
        raise Problem("返工意图已过期，原要求保留",409)


def prepare_direct_followup(db, tid):
    """A plain reply to an explicitly rejected, awaiting task also starts a real round."""
    row=db.execute("SELECT value FROM meta WHERE key=?", (INTENT+tid,)).fetchone()
    if not row:
        return False
    qrow=db.execute("SELECT value FROM meta WHERE key=?",("task_queue:"+tid,)).fetchone()
    if qrow:
        try:
            queued=json.loads(qrow["value"])
        except (ValueError,TypeError):
            raise Problem("排队指令无法解析；原要求保留，请核对",409)
        if not isinstance(queued,list) or queued:
            raise Problem("已有待接续的返工要求；请用 /queue 补充，而不是重新提交同一回合",409)
    t,c,phases,delivery,d=_context(db,tid,statuses={"waiting","queued","blocked"})
    _validate_intent(t,delivery,d,_parse_json_obj(row["value"]))
    _snapshot(db,tid,c,phases,delivery,d,[])
    return True


def _payload(items):
    texts=[]; attachments=[]; ids=[]
    for q in items:
        qid=str(q.get("id") or "").strip()
        text=str(q.get("text") or "").strip()
        raw=q.get("attachment_ids") or []
        if not isinstance(raw,list) or not qid or qid in ids or (not text and not raw):
            raise Problem("排队指令不完整；原指令保留",409)
        ids.append(qid)
        if text: texts.append(text)
        for aid in raw:
            if not isinstance(aid,str) or not aid.strip():
                raise Problem("排队附件不完整；原指令保留",409)
            if aid not in attachments: attachments.append(aid)
    prompt="\n\n".join(texts) or "结合附带文件与图片继续处理"
    if len(prompt)>40000:
        raise Problem("排队指令过长；请拆分后接续",409)
    return prompt,attachments,ids


def promote(db, tid):
    """Promote an explicitly queued terminal-round amendment once at a dispatch poll.

    For older versions, queued + terminal stage + checked local delivery plus an
    actual queue_add after that delivery is the structural evidence, not localized
    reason text. Unknown states never run; the queue is retained on failure.
    """
    initial=one(db,"SELECT status,lease FROM tasks WHERE id=?", (tid,))
    if initial["status"] not in ("queued","waiting") or initial["lease"]:
        return False
    intent_row=db.execute("SELECT value FROM meta WHERE key=?",(INTENT+tid,)).fetchone()
    intent=_parse_json_obj(intent_row["value"]) if intent_row else {}
    queue_row=db.execute("SELECT value FROM meta WHERE key=?", ("task_queue:"+tid,)).fetchone()
    db.execute("SAVEPOINT terminal_rework")
    try:
        t,c,phases,delivery,d=_context(db,tid,statuses={"waiting","queued"})
        if intent_row:
            _validate_intent(t,delivery,d,intent)
        elif t["status"]!="queued":
            raise Problem("等待中的任务缺少明确返工授权",409)
        items=json.loads(queue_row["value"]) if queue_row else []
        if not isinstance(items,list) or any(not isinstance(q,dict) for q in items):
            raise Problem("旧排队指令格式不完整；原指令保留",409)
        if not items:
            # An older version could leave the terminal task queued even without a
            # new instruction. Repair the visible wait state, never invent work.
            _mark_waiting(db,tid,t,delivery,d)
            if queue_row:  # An explicitly empty list cannot carry a requirement.
                db.execute("DELETE FROM meta WHERE key=?",("task_queue:"+tid,))
            db.execute("RELEASE SAVEPOINT terminal_rework")
            return False
        qevent=db.execute("SELECT id FROM events WHERE task=? AND kind='queue_add' AND id>? LIMIT 1",(tid,d["id"])).fetchone()
        if not qevent or any(int(q.get("created") or 0)<int(d["created"]) for q in items):
            raise Problem("未确认本轮交付后的新排队要求",409)
        prompt,atts,ids=_payload(items)
        # Preserve the original stage evidence and artifact identity, in addition to
        # the immutable turn_assistant text/blocks. Current task_artifacts are not deleted.
        _snapshot(db,tid,c,phases,delivery,d,ids)
        # Use the normal follow-up transition: same task, fresh round, old turns
        # preserved. Do not let a concise reject note downgrade the original flow.
        from .store import continue_task
        payload={"prompt":prompt,"revision":t["revision"]}
        if atts: payload["attachment_ids"]=atts
        out=continue_task(db,tid,payload,preserve_flow=True)
        for qid in ids:
            task_queue.remove_queued_message_only(db,tid,qid)
        task_queue.mark_merged_items_by_queue_ids(db,tid,ids,"running",stage_idx=0,round_num=int(out["round"]))
        db.execute("DELETE FROM meta WHERE key=?",(INTENT+tid,))
        event(db,tid,"rework_promoted",pack({"queue_ids":ids,"round":out["round"],"delivery_hash":delivery["hash"]}))
    except (Problem, ValueError, TypeError, KeyError):
        db.execute("ROLLBACK TO SAVEPOINT terminal_rework")
        db.execute("RELEASE SAVEPOINT terminal_rework")
        # A terminal state must not spin invisibly. Never change an active lease,
        # a remote/publishing row or an unrelated task on recovery failure.
        db.execute("UPDATE tasks SET status='blocked',reason=?,revision=revision+1,updated=? WHERE id=? AND status IN ('queued','waiting') AND lease=''",
                   (FAIL_REASON,now(),tid))
        event(db,tid,"error",FAIL_REASON)
        from .store import _auto_sync_track
        _auto_sync_track(db, "task", tid)
        return False
    except Exception:
        # Unexpected persistence errors must preserve the complete original round.
        db.execute("ROLLBACK TO SAVEPOINT terminal_rework")
        db.execute("RELEASE SAVEPOINT terminal_rework")
        raise
    else:
        db.execute("RELEASE SAVEPOINT terminal_rework")
        return True
