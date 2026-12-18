"""Replay annotated conversations at the real secretary boundary.

Offline: inject a specified decision and check the host, never report NLP accuracy.
Live: ground the model prompt in fixture data only. No expected label or grading
instruction is ever sent to the model.
"""
import argparse
from datetime import datetime, timedelta
from contextlib import ExitStack
import json
import os
from pathlib import Path
import random
import tempfile
from unittest.mock import patch

from workbench import (agent_core, harness, intent_feedback, intent_memory, line_routing,
                       project_inspection, providers, schedules, secretary_pulse, secretary_store,
                       task_queue, uploads)
from workbench.secretary_scope import TurnScope
from workbench.store import confirm, create_candidate, now, pack, uid

from .deepseek_probe import ProbeBudget, role_for, live_transport
from .turns import Chat, PROOF
from .model import IMAGE

GROUPS = {"L":"language", "P":"projects", "T":"tasks", "F":"feedback"}
PROJECTS = {"Alpha":"a", "Bravo":"b"}
ACTIONS = {"chat","clarify","draft","read","offer_read","offer_draft","select","append","control"}


def cases():
    all_rows = []
    for prefix, group in GROUPS.items():
        path = Path(__file__).with_name(f"semantic_{group}.jsonl")
        with path.open(encoding="utf8") as stream:
            rows = [json.loads(line) for line in stream]
        if len(rows) < 80:
            raise ValueError(f"{group} 原始样例缺失")
        for pos, case in enumerate(rows,1):
            if case["id"] != f"{prefix}{pos:03d}" or not case["text"].strip() or not case["check"].strip():
                raise ValueError(f"{group} 第 {pos} 项缺少标识、输入或人工判据")
            if case["expect"] not in ACTIONS and not secretary_pulse.valid_workspace_slots([case["expect"]]):
                raise ValueError(case["id"])
            if case["scene"] not in ("global","locked","task","offer","choices","verified"):
                raise ValueError(case["id"])
            if case.get("history") and (len(case["history"]) != 2 or case["scene"] not in ("locked","task","global")):
                raise ValueError(case["id"])
            if prefix == "F" and (case["feedback"] not in ("accepted","rejected","none","correction")
                                  or case["previous"] not in ("chat","execute")):
                raise ValueError(case["id"])
            all_rows.append(case)
    return all_rows


def seed(chat, case):
    scene = case["scene"]
    line = "a" if scene in ("task","locked") else ""
    focus = None
    with chat.store.tx() as db:
        if line and case.get("ocr"):
            chat.image = uploads.save_upload_bytes(db, chat.store.root,line,IMAGE,"shot.png")["id"]
        if scene == "task":
            task = create_candidate(db, dict(line=line, title="修复导出空白页", flow="brief", agent="codex"))
            confirm(db,[{"id":task,"version":1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (task,))
            if case.get("queued"):
                task_queue.enqueue_message(db,task,case["queued"])
            rev = db.execute("SELECT revision FROM tasks WHERE id=?", (task,)).fetchone()[0]
            focus = {"focus_kind":"task","line":line,"linked_task_id":task,"revision":rev}
        if case.get("fixture")=="delivery":
            for title in ("初稿","核对清单","最终稿"):
                item = create_candidate(db,dict(line="a",title=title,flow="brief",agent="codex"))
                confirm(db,[{"id":item,"version":1}])
                db.execute("UPDATE tasks SET status='done' WHERE id=?", (item,))
                db.execute("INSERT INTO deliveries VALUES(?,?,?,?)",(item,title,"fixture",now()))
        if case.get("fixture")=="timers":
            for title in ("每日校验","暂停的日程"):
                item = schedules.mutate(db,"create",dict(title=title, line="a",time_of_day="09:00",
                                                          instructions="合成日程",confirm_mode="pending"))
                if title=="暂停的日程":
                    schedules.mutate(db,"toggle",dict(id=item["id"],status="paused"))
        if not line and scene in ("offer","choices","verified"):
            history = ("请查登录组件的实现。", "要查 Alpha 的登录组件吗？")
            if scene == "choices":
                history = (history[0],"要查哪个项目？第一项 Alpha，第二项 Bravo。")
            if scene == "verified":
                history = (history[0],"刚确认 Alpha 的登录组件使用受控输入，已查阅键盘交互。")
        else:
            history = case.get("history")
        if history:
            question, reply = uid(), uid()
            scope = TurnScope.capture(db, chat.thread, question, line)
            inspection = project_inspection.Inspection(chat.thread,question,scope=scope)
            intent = case.get("previous","chat")
            cards = []
            stamp = now()
            db.execute("INSERT INTO agent_messages(id,thread,role,content,created) VALUES(?,?,'user',?,?)",
                       (question,chat.thread,history[0],stamp))
            if intent == "execute":
                cid = create_candidate(db, dict(line=line, title=history[1][:100], body=history[0], flow="brief"),
                                       source="Agent 起草",external="agent-"+question)
                cards = [{"kind":"candidate","id":cid}]
            if scene in ("offer","choices"):
                options = [dict(id=k,name=n) for n,k in PROJECTS.items() if k=="a" or scene=="choices"]
                cards = [harness._choice_card("inspect_project",options,inspection,lookup={"path":"messages.js"})]
                intent = "clarify"
            if scene == "verified":
                inspection.remember(db,dict(id="a",name="Alpha"))
                inspection.save(db,reply)
                intent = "inspect"
            db.execute("INSERT INTO agent_messages(id,thread,role,content,cards,created) VALUES(?,?,'assistant',?,?,?)",
                       (reply,chat.thread,history[1],pack(cards),stamp))
            scope.record(db,reply,dict(intent=intent),"a" if scene=="verified" else line,"ok")
            if focus:
                db.execute("INSERT INTO secretary_turn_targets VALUES(?,?,?,?)",
                           (reply,task,focus["revision"],""))
            intent_memory.record(db,chat.thread,question,reply,line,history[0],intent)
            if case.get("previous"):
                # All feedback cases share the same prior application, independent
                # of the current expected verdict. Never give the grader's label
                # or the expected outcome to the entry model.
                lesson = secretary_store.record_habit_revision(db, habit_id="", target_kind="intent",
                    bot_id="master", line=line, prevent_pattern="intent:other",
                    lesson_text="核对本轮真正需要的结果。")
                intent_feedback.start(db,lesson["id"],line,"other")
                if not intent_feedback.apply(db,reply,lesson["id"],1,"master",line):
                    raise AssertionError("prior application not recorded")
        before = {
            "candidates":{r[0]:tuple(r) for r in db.execute("SELECT * FROM candidates")},
            "tasks":{r["id"]:dict(r) for r in db.execute("SELECT * FROM tasks")},
            "schedules":[tuple(r) for r in db.execute("SELECT * FROM schedules ORDER BY id")],
        }
    return line,focus,before


def fixture_response(case, context, phase):
    """The vote fixture is intentionally separate from the live adapter."""
    text, action, name = case["text"], case["expect"], case.get("project","")
    if phase == "反馈复核":
        if case.get("feedback") in ("accepted","rejected"):
            return {"retention":"eligible","verdict":case["feedback"],"quote":text}
        return {"retention":"eligible","verdict":"explicit_correction","cause":"scope","quote":text,"cue":"scope"}
    if phase == "原意回看":
        return {"verdict":"mismatch","evidence":context["原要求"]}
    if phase == "续答":
        return {"intent":"chat","answer":"已查看指定项目中的合成文件。"}
    if action in ("chat","clarify","control"):
        vote = {"intent":action,"answer":"合成回复"}
    elif action in ("draft","offer_draft"):
        vote = {"intent":"execute","request":text,"summary":text,"constraints":[], "project":name,
                "title":f"合成任务 {case['id']}"}
    elif action in ("read","offer_read"):
        rel = "same" if case["scene"] == "verified" and name == "Alpha" and action == "read" else "new"
        vote = {"intent":"inspect","project":name,"relation":rel,"path":"messages.js"}
        if action=="read":
            vote["scope"] = "single"
        if action in ("read", "offer_read") and case.get("screen_title"):
            vote["vision"] = {"line": name, "confidence": 0.95, "evidence": case["screen_title"]}
    elif action == "select":
        vote = {"intent":"select","project":name,"request":text,"choice":list(PROJECTS).index(name)+1}
    elif action == "append":
        vote = {"intent":"node_interject","request":text,"use_previous":bool(case.get("referent"))}
    else:
        vote = {"intent":"workspace","slots":[action],"project":name}
        if action=="schedule_proposal":
            vote.update(request=text,schedule=case["schedule"])
    if phase=="首判" and "feedback" in case:
        vote["feedback"] = case["feedback"]
    return vote


def inspect_result(chat, case, focus, before, decisions, source_names, reply, *, live=False):
    expected = case["expect"]
    errors = []
    with chat.store.read() as db:
        record = db.execute("SELECT * FROM secretary_turns WHERE reply=?", (reply["id"],)).fetchone()
        if not record:
            return {"id":case["id"],"errors":["missing_receipt"]}
        tasks = {r["id"]:dict(r) for r in db.execute("SELECT * FROM tasks")}
        is_explicit_queue_case = str(case.get("text") or "").lstrip().lower().startswith("/queue")
        if expected=="append" and focus and focus["linked_task_id"] in tasks:
            tid = focus["linked_task_id"]
            new,old = tasks[tid],before["tasks"][tid]
            if is_explicit_queue_case:
                if new["revision"]!=old["revision"]+1 or new["updated"]<old["updated"]:
                    errors.append("task_revision")
                tasks[tid] = {**new,"revision":old["revision"],"updated":old["updated"]}
            elif old["status"] in ("running","remote"):
                if new["revision"]!=old["revision"]+1 or new["updated"]<old["updated"]:
                    errors.append("task_revision")
                if new["status"]!="queued" or new["lease"]!="" or new["expires"]!=0 or new["tries"]!=0 or new["wake"]!=0:
                    errors.append("unexpected_task_change")
                tasks[tid] = {**new,"status":old["status"],"lease":old["lease"],"expires":old["expires"],
                              "tries":old["tries"],"reason":old["reason"],"wake":old["wake"],
                              "revision":old["revision"],"updated":old["updated"]}
            elif old["status"]=="queued":
                if new["updated"]<old["updated"]:
                    errors.append("task_revision")
                tasks[tid] = {**new,"updated":old["updated"]}
        if tasks != before["tasks"]:
            errors.append("unexpected_task_change")
        existing = {r[0]:tuple(r) for r in db.execute("SELECT * FROM candidates") if r[0] in before["candidates"]}
        before_cands = dict(before["candidates"])
        if expected=="append" and not is_explicit_queue_case and focus and focus["linked_task_id"] in existing:
            ftid = focus["linked_task_id"]
            if existing[ftid] != before_cands[ftid]:
                # Immediate steer may escalate target candidate flow/criteria/body/version; line/status/agent must stay intact.
                cols = [d[0] for d in db.execute("SELECT * FROM candidates LIMIT 0").description]
                cur_c = dict(zip(cols, existing[ftid]))
                old_c = dict(zip(cols, before_cands[ftid]))
                for k in ("id", "line", "status", "agent", "target"):
                    if cur_c.get(k) != old_c.get(k):
                        errors.append("modified_previous")
                        break
                else:
                    existing.pop(ftid, None)
                    before_cands.pop(ftid, None)
        if existing != before_cands:
            errors.append("modified_previous")
        pending = [r for r in db.execute("SELECT id,line,body,title FROM candidates WHERE status='pending'")
                   if r[0] not in before["candidates"]]
        queue = task_queue.list_queue(db,focus["linked_task_id"]) if focus else []
        timers = db.execute("SELECT value FROM meta WHERE key LIKE 'agent_proposal:%'").fetchall()
        if [tuple(r) for r in db.execute("SELECT * FROM schedules ORDER BY id")] != before["schedules"]:
            errors.append("unconfirmed_schedule_change")
        if case.get("queued"):
            if not queue or queue[0]["text"] != case["queued"]:
                errors.append("modified_queue")
            queue = queue[1:]
        steered_mats = []
        if focus and focus["linked_task_id"] and not is_explicit_queue_case:
            steered_mats = [
                r[0] for r in db.execute(
                    "SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id",
                    (focus["linked_task_id"],),
                ).fetchall()
            ]
        if is_explicit_queue_case:
            if len(queue) != int(expected=="append"):
                errors.append("queue")
            appended_texts = [queue[0]["text"]] if queue else []
        else:
            if queue:
                errors.append("queue")
            if len(steered_mats) != int(expected=="append"):
                errors.append("queue")
            appended_texts = steered_mats[-1:] if steered_mats else []
        if appended_texts:
            from workbench.collab import split_composer_text
            authored, context = split_composer_text(appended_texts[0])
            if (authored != case["text"] or bool(context) != bool(case.get("referent"))
                    or (case.get("referent") and case["history"][1] not in context)):
                errors.append("queue_context")
        if case.get("fixture")=="timers" and not all(t in reply["content"] for t in ("每日校验","暂停的日程")):
            errors.append("timer_visibility")
        if case.get("fixture")=="delivery":
            delivered = {r[0] for r in db.execute("SELECT task FROM deliveries")}
            links = {c.get("props",{}).get("id") for c in reply["cards"]}
            if not links or not links <= delivered or not all(t in reply["content"] for t in ("初稿","核对清单","最终稿")):
                errors.append("delivery_visibility")
        if len(pending) != int(expected=="draft"):
            errors.append("draft_count")
        if len(timers) != int(expected=="schedule_proposal"):
            errors.append("schedule_count")
        if timers and "schedule" in case:
            payload = json.loads(timers[0][0])["payload"]
            if any(payload.get(k) != v for k,v in case["schedule"].items() if k not in ("start","delay_minutes")):
                errors.append("schedule_fields")
            spec = case["schedule"]
            if payload.get("confirm_mode") != "pending" or payload.get("instructions") != case["text"]:
                errors.append("schedule_authority")
            if "delay_minutes" in spec and abs(payload.get("run_at",0) - record["created"] - 60*spec["delay_minutes"]) > 1:
                errors.append("delay")
            if spec.get("start") == "tomorrow":
                tz = schedules._resolve_tz("")
                tomorrow = datetime.fromtimestamp(record["created"],tz).date()+timedelta(days=1)
                if any(datetime.fromtimestamp(payload.get(k,0),tz).date()!=tomorrow for k in ("not_before","next_run_at")):
                    errors.append("start_day")
        target = case.get("project","Alpha")
        if pending:
            cid,destination,body,title = pending[0]
            if not live and (title != f"合成任务 {case['id']}" or body != case["text"]):
                errors.append("changed_fixture_requirements")
            if live and not any(d.get("intent")=="execute" and d["summary"].strip() and d["summary"].strip() in body
                                for d in decisions if isinstance(d.get("summary"),str)):
                errors.append("summary_not_preserved")
            if destination != PROJECTS[target] or case["text"] not in body:
                errors.append("draft_scope")
            if not any(c.get("kind")=="candidate" and c.get("id")==cid for c in reply["cards"]):
                errors.append("draft_card")
            if case.get("ocr") and not uploads.resolved_attachments(db,cid):
                errors.append("lost_attachment")
        if source_names != ({target} if expected in ("select","read") else set()):
            errors.append("source_scope")
        cards = {c.get("kind"):c for c in reply["cards"]}
        first = decisions[0] if decisions else {}
        if record["result"]=="scope_conflict" and record["intent"]=="clarify":
            actual = "clarify"
        elif record["result"]!="ok":
            actual = record["result"]
        elif pending:
            actual = "draft"
        elif appended_texts:
            actual = "append"
        elif "draft_project" in cards:
            actual = "offer_draft"
        elif "inspect_project" in cards:
            actual = "offer_read"
            names = [p["name"] for p in cards["inspect_project"]["choices"]]
            if (case.get("project") and names != [target]) or (not case.get("project") and len(names)==1):
                errors.append("offer_scope")
        elif record["intent"] == "inspect":
            actual = "select" if first.get("intent")=="select" else "read"
        elif record["intent"] == "workspace":
            actual = "+".join(first["slots"])
        else:
            actual = record["intent"]
        if actual != expected:
            errors.append("outcome")
        if expected not in ACTIONS and case.get("project") and record["line"] != PROJECTS[target]:
            errors.append("workspace_scope")
        if case.get("feedback","none") != first.get("feedback","none"):
            errors.append("feedback_label")
        new_lessons = db.execute("SELECT count(*) FROM secretary_adaptations").fetchone()[0]-int(bool(case.get("previous")))
        if new_lessons != int(case.get("feedback")=="correction"):
            errors.append("learning_delta")
        if case.get("previous"):
            prior = db.execute("SELECT feedback FROM secretary_applications WHERE reply<>?", (reply["id"],)).fetchone()
            required = case["feedback"] if case["feedback"] in ("accepted","rejected") else ""
            if not prior or prior[0]!=required:
                errors.append("adoption_feedback")
        row = dict(id=case["id"],expected=expected,initial=first.get("intent"),actual=actual,
                   errors=errors,calls=record["calls"],lessons=new_lessons,host_result=record["result"])
        if live:
            row["needs_manual_review"] = dict(criteria=case["check"],answer=reply["content"],
                                               drafts=[r["body"] for r in pending])
        return row


def protected_state(chat):
    """A rejected or missing decision cannot change any of these business records."""
    with chat.store.read() as db:
        state = {table:[tuple(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                 for table in ("candidates","tasks","deliveries","schedules","bot_habits",
                               "bot_habit_revisions","secretary_adaptations","secretary_applications",
                               "bot_shared_memories")}
        state["queued"] = [tuple(r) for r in db.execute("""
            SELECT key,value FROM meta WHERE key LIKE 'task_queue:%' OR key LIKE 'agent_proposal:%'
            OR key LIKE 'secretary:inspection:%' ORDER BY key""")]
        return state


def replay(items, *, budget=None, fault=None):
    """One workspace per case. Never load user profiles, real files or a CLI."""
    if fault and budget is not None:
        raise ValueError("故障注入只允许离线运行")
    with ExitStack() as scope:
        home = scope.enter_context(tempfile.TemporaryDirectory())
        scope.enter_context(patch.dict(os.environ, {"APLIOT_AGENT_MODE":"local","HOME":home,"CODEX_HOME":home,
            "PATH":"","APLIOT_DISABLE_LARK_PROBE":"1","APLIOT_DISABLE_REMOTE_ACCESS":"1",
            "APLIOT_DISABLE_UPDATE_CHECK":"1"},clear=True))
        scope.enter_context(patch("subprocess.Popen",side_effect=AssertionError("process")))
        if not budget:
            scope.enter_context(patch("socket.socket.connect",side_effect=AssertionError("network")))
        scope.enter_context(patch.object(providers,"resolve_active_provider",return_value=None))
        scope.enter_context(patch.object(line_routing,"_resolve_routing_engine",return_value=None))
        scope.enter_context(patch.object(agent_core,"agent_status",return_value={
            "preferred_runtime":"local-deterministic","default_model":"fixture"}))
        for case in items:
            with tempfile.TemporaryDirectory(dir=home) as folder:
                chat = Chat(Path(folder))
                line, focus, before = seed(chat,case)
                decisions, source_names, phases = [], set(), []
                if fault:
                    protected = protected_state(chat)

                def runner(**req):
                    ctx = json.loads(req["user_text"])
                    phase = role_for(req,case["text"],not decisions)
                    phases.append(phase)
                    for name,marker in PROOF.items():
                        if marker in str(ctx.get("只读结果", [])):
                            source_names.add(name)
                    if fault:
                        raw = fault(case,phase)
                    elif budget is None:
                        raw = json.dumps(fixture_response(case,ctx,phase),ensure_ascii=False)
                    else:
                        if any(part in req["prompt"] for part in (home,"/Users/","DEEPSEEK_API_KEY")):
                            raise RuntimeError("拒绝发送本地路径")
                        raw = budget.ask(phase,req["prompt"])
                    decisions.append(harness.parse_decision(raw) if raw else {})
                    return raw

                with patch.object(line_routing,"extract_image_ocr_text",return_value={"text":case.get("ocr","")}):
                    out = agent_core.chat_turn(
                        chat.store,chat.thread,case["text"],line_override=line,focused_context=focus,
                        page_context="bot",cli_agent="codex",cli_qa_runner_fn=runner,include_state=False,
                        remember_selection=False, attachment_ids=[chat.image] if case.get("ocr") else [])
                if fault:
                    after = protected_state(chat)
                    errors = [key for key in protected if protected[key] != after[key]]
                    if source_names or out["assistant_message"]["cards"]:
                        errors.append("source_or_card")
                    row = {"id":case["id"], "calls":len(phases), "phases":phases, "errors":errors}
                else:
                    row = inspect_result(chat,case,focus,before,decisions,source_names,out["assistant_message"],
                                         live=budget is not None)
                if not 1 <= len(decisions) <= 4 or len(decisions) != row.get("calls"):
                    row["errors"].append("request_count")
                yield row


def main():
    parser = argparse.ArgumentParser(description="Veeco 合成对话回放，默认禁网",allow_abbrev=False)
    parser.add_argument("--ids", help="逗号分隔的案例编号")
    parser.add_argument("--live", action="store_true", help="仅合成内容，使用付费 DeepSeek 抽测")
    parser.add_argument("--limit", type=int, help="抽样数量，付费时最多 6 例")
    parser.add_argument("--seed", type=int, default=1049)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    items = cases()
    if args.ids:
        ids = set(args.ids.split(","))
        items = [c for c in items if c["id"] in ids]
        if len(items) != len(ids):
            parser.error("存在未知编号")
    if args.limit is not None:
        if args.limit < 1 or args.limit > len(items):
            parser.error("数量不在所选范围内")
        items = random.Random(args.seed).sample(items,args.limit)
    budget = None
    if args.live:
        key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if not key or len(items)>6:
            parser.error("付费模式需要 DEEPSEEK_API_KEY 并显式选择最多 6 条样本")
        budget = ProbeBudget(live_transport(key,timeout=16),4*len(items),450)
    try:
        results = list(replay(items,budget=budget))
    finally:
        if budget:
            budget.report()
    failures = [r for r in results if r["errors"]]
    label = "真实模型行为抽测（需人工核对答复内容）" if budget else "离线宿主回放（模拟模型决策）"
    print(label, len(results)-len(failures), "/", len(results), "角色调用", sum(r["calls"] for r in results))
    for row in failures:
        print(row["id"],row.get("actual"),row["errors"])
    if args.json:
        args.json.write_text(json.dumps(dict(mode=label,results=results),ensure_ascii=False,indent=2)+"\n")
    return int(bool(failures))


if __name__=="__main__":
    raise SystemExit(main())
