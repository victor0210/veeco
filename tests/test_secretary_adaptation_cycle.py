"""Lifecycle checks use real turns, disclosures, manual edits and SQLite receipts."""
import json
import tempfile
from unittest import TestCase
from unittest.mock import patch

from workbench import agent_core, bot_hub, intent_feedback, intent_memory, line_routing
from workbench import secretary_store as habits, secretary_prep
from workbench.store import Store, now


def chat(**fields):
    return {"intent":"chat", "answer":"只给出当前回复。", **fields}


def assign(text, **fields):
    return {"intent":"execute", "request":text, "summary":"准备说明材料",
            "constraints":[], "flow":"brief", **fields}


class AdaptationCycle(TestCase):
    def setUp(self):
        self.path = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(self.path)
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime":"local-deterministic", "default_model":"fixture"}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('other','另一个项目')")
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]

    def send(self, text, decision, *, feedback=None, line="personal", past=None, stop_vote=None):
        self.steps = []
        def respond(**req):
            ctx = json.loads(req["user_text"])
            self.steps.append(ctx)
            with self.store.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES('probe-writer','1')")
            if ctx.get("阶段") == "偏好复核":
                self.assertNotIn("近期任务",ctx)
                self.assertNotIn("前一个用户问题（仅作指代背景）",ctx)
                vote = stop_vote() if callable(stop_vote) else stop_vote
                return json.dumps(vote if vote is not None else decision)
            if ctx.get("阶段") == "原意回看":
                self.assertNotIn("当前消息",ctx)
                return json.dumps(past or {"verdict":"mismatch","evidence":ctx["原要求"]})
            if ctx.get("阶段") == "反馈复核":
                self.assertIsNotNone(feedback)
                if isinstance(feedback, Exception):
                    raise feedback
                return json.dumps(feedback)
            if ctx.get("阶段") == "独立复核":
                return json.dumps({"intent":"execute", "request":text})
            return json.dumps(decision)
        return agent_core.chat_turn(
            self.store, self.thread, text, line_override=line, page_context="bot", cli_agent="codex",
            cli_qa_runner_fn=respond, remember_selection=False, include_state=False)["assistant_message"]

    def seed(self):
        original = "我们要交付什么？"
        self.send(original, assign(original))
        text = "你把询问当成交办了。我只想讨论展示方案。"
        self.send(text, chat(feedback="correction"), feedback={
            "retention":"eligible","verdict":"explicit_correction", "quote":text, "cause":"discussion", "cue":"inline"})
        self.assertEqual(len(self.steps), 3)
        row = self.lesson()
        self.assertEqual(row["learning"]["phase"], "trial")
        self.assertNotIn("展示方案", json.dumps(row,ensure_ascii=False))
        return row["id"]

    def lesson(self):
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
            return habits.list_habit_lessons(db, line="personal")[0]

    def feedback(self, verdict):
        text = "这次你正确理解了我只想讨论。" if verdict == "accepted" else "你这次还是理解错了我的要求。"
        self.send(text, chat(feedback=verdict), feedback={"retention":"eligible","verdict":verdict,"quote":text})

    def test_two_explicit_acceptances_required_and_one_rejection_stops_trial(self):
        self.seed()
        self.feedback("accepted")
        self.assertEqual(self.lesson()["learning"]["accepted"],0)  # nothing applied yet
        for index in (1,2):
            msg = self.send("再说说展示的利弊", chat(used_lesson=1))
            self.assertTrue(self.steps[0]["仅供参考的经验"]["纠偏经验"])
            self.assertEqual(self.lesson()["learning"]["applied"],index)
            self.feedback("accepted")
            status = self.lesson()["learning"]
            self.assertEqual(status["phase"], "trial" if index==1 else "stable")
            self.assertEqual(status["accepted"],index)
            with self.store.tx() as db:
                self.assertFalse(intent_feedback.assess(db, msg["id"], "master","personal","accepted"))
        self.store = Store(self.path)
        self.send("再比较两种方案", chat(used_lesson=1))
        self.feedback("rejected")
        record = self.lesson()
        self.assertFalse(record["lesson_enabled"])
        self.assertEqual(record["learning"]["phase"],"conflict")
        self.assertEqual(record["learning"]["rejected"],1)
        self.send("比较一下",chat())
        self.assertNotIn("纠偏经验",self.steps[0].get("仅供参考的经验",{}))

    def test_observations_are_not_positive_feedback(self):
        self.seed()
        self.seed()
        status = self.lesson()["learning"]
        self.assertEqual(status["observations"],2)
        self.assertEqual((status["applied"],status["accepted"],status["rejected"]),(0,0,0))

    def test_same_action_can_be_corrected_without_storing_instructions(self):
        first = "整理详情和目录的改版。"
        self.send(first,assign(first))
        second = "你弄错了，只改目录，详情保持原样。"
        self.send(second,assign(second,feedback="correction"),feedback={
            "retention":"eligible","verdict":"explicit_correction","quote":second,"cause":"scope","cue":"exclusion"})
        self.assertEqual(len(self.steps), 3)
        record = self.lesson()
        self.assertEqual(record["before"],record["after"])
        self.assertNotIn("目录",record["lesson_text"])
        self.assertIn("保留",record["lesson_text"])
        self.assertNotIn("仅供参考的经验", self.steps[1])

    def test_reverse_direction_suspends_and_does_not_overwrite_manual_wording(self):
        rid = self.seed()
        text = "你理解反了，我要求你确实交付。"
        vote = {"retention":"eligible","verdict":"explicit_correction","quote":text,"cause":"discussion","cue":"inline"}
        self.send(text,assign(text,feedback="correction"),feedback=vote)
        self.assertEqual(self.lesson()["learning"]["phase"],"conflict")
        with self.store.tx() as db:
            updated = habits.update_habit_lesson(db,rid,{"lesson_text":"先核对对象","lesson_enabled":True})
            self.assertEqual(updated["learning"]["phase"],"manual")
        self.send("继续说说",chat(used_lesson=1))
        self.feedback("rejected")
        self.assertEqual(self.lesson()["lesson_text"],"先核对对象")
        self.assertTrue(self.lesson()["lesson_enabled"])

    def test_new_request_does_not_rewrite_history_even_if_both_first_opinions_are_wrong(self):
        for past in ({"verdict":"aligned"}, {"verdict":"unknown"},
                     {"verdict":"mismatch","evidence":"不在原文里的要求"}):
            first = "请两种封面都做一份。"
            self.send(first,assign(first))
            current = "先前理解正确，我现在决定只做浅色版。"
            self.send(current,assign(current,feedback="correction"),feedback={
                "retention":"eligible","verdict":"explicit_correction","quote":current,"cause":"scope","cue":"exclusion"}, past=past)
            self.assertNotIn(current,json.dumps(self.steps[-1],ensure_ascii=False))
            with self.store.read() as db:
                self.assertFalse(habits.list_habit_lessons(db))

    def test_user_edit_and_revoke_clear_old_credit(self):
        rid = self.seed()
        self.send("直接给我两个例子",chat(used_lesson=1))
        with self.store.tx() as db:
            habits.update_habit_lesson(db,rid,{"lesson_text":"只在这条明确给出范围时考虑。"})
        self.feedback("accepted")
        self.assertEqual(self.lesson()["learning"]["accepted"],0)
        with self.store.tx() as db:
            habits.delete_habit_lesson(db,rid)
            for table in ("secretary_applications","secretary_adaptations"):
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0],0)

    def test_feedback_timeout_leaves_main_answer_and_recall_intact(self):
        self.seed()
        self.send("请解释这个点",chat(used_lesson=1))
        answer = self.send("对，这次你理解到位了。",chat(feedback="accepted"),feedback=TimeoutError())
        self.assertEqual(answer["content"], chat()["answer"])
        self.assertEqual(self.lesson()["learning"]["accepted"],0)
        self.send("再补充一些",chat())
        self.assertIn("纠偏经验",self.steps[0]["仅供参考的经验"])

    def test_no_cross_line_or_invalid_index_credit(self):
        self.seed()
        self.send("说明取舍",chat(used_lesson=1),line="other")
        self.assertNotIn("纠偏经验",self.steps[0].get("仅供参考的经验",{}))
        for value in (True,0,-1,2,"1",[],{}):
            self.send("说明取舍",chat(used_lesson=value))
        self.assertEqual(self.lesson()["learning"]["applied"],0)

    def test_expired_rows_cannot_hide_live_entries_or_revive_on_edit(self):
        rid = self.seed()
        with self.store.tx() as db:
            for index in range(65):
                item = habits.record_habit_revision(db, habit_id="", bot_id="master", target_kind="intent",
                                                    line="personal", lesson_text="过期建议"+str(index))
                intent_feedback.start(db,item["id"],"personal","inline")
            db.execute("UPDATE secretary_adaptations SET expires=? WHERE lesson<>?", (now()-1,rid))
            active = habits.list_habit_lessons(db, enabled_only=True, limit=1)
            self.assertEqual([r["id"] for r in active],[rid])
            self.assertEqual(intent_memory.load(db,self.thread,"personal",[])["纠偏经验"],[active[0]["lesson_text"]])
            edited = habits.update_habit_lesson(db,item["id"],{"lesson_text":"已修改"})
            self.assertFalse(edited["lesson_enabled"])
            self.assertEqual(edited["learning"]["phase"],"paused")
            for index in range(60):
                habits.record_habit_revision(db, habit_id="", bot_id="another",
                                             target_kind="intent", line="other", lesson_text="他处")
            ws = secretary_prep.build_workspace(db, store_root=self.store.root, sync=False)
            self.assertIn(rid,[r["id"] for r in ws["habit_lessons"]])

    def test_learning_permission_cycle_clears_credit_for_previous_reply(self):
        self.seed()
        self.send("讲一下优缺点", chat(used_lesson=1))
        with self.store.tx() as db:
            db.execute("UPDATE lines SET learn=0 WHERE id='personal'")
            db.execute("UPDATE lines SET learn=1 WHERE id='personal'")
        self.feedback("accepted")
        self.assertEqual(self.lesson()["learning"]["accepted"],0)

    def test_stop_specific_tone_is_reversible_and_scoped(self):
        with self.store.tx() as db:
            habitual = habits.create_habit(db, {"kind":"tone", "bot_id":"master", "line":"personal",
                                               "instruction_text":"开头用概括句"})
            retained = habits.create_habit(db, {"kind":"tone", "bot_id":"master", "line":"personal",
                                               "instruction_text":"使用礼貌称呼"})
        text = "我不想再用开场概括了。请把这条偏好关掉。"
        stop = {"intent":"disable_habit","kind":"tone","index":2,"request":text}
        msg = self.send(text,stop)
        self.assertEqual(len(self.steps),2)
        self.assertIn("已停用",msg["content"])
        with self.store.tx() as db:
            self.assertFalse(habits.get_habit(db,habitual["id"])["enabled"])
            self.assertTrue(habits.get_habit(db,retained["id"])["enabled"])
            self.assertEqual(intent_memory.load(db,self.thread,"personal",[])["表达习惯"], ["使用礼貌称呼"])
            habits.update_habit(db,habitual["id"],{"enabled":True})
            self.assertIn("开头用概括句", intent_memory.load(db,self.thread,"personal",[])["表达习惯"])

    def test_stop_rejected_if_changed_in_flight_or_not_owned(self):
        with self.store.tx() as db:
            item = habits.create_habit(db, {"kind":"tone","bot_id":"master","line":"personal",
                                           "instruction_text":"简洁表达"})
            shared = habits.create_habit(db, {"kind":"tone","instruction_text":"全组通用"})
        text = "别再用这条。"
        stop = {"intent":"disable_habit","kind":"tone","index":1,"request":text}
        def revise():
            with self.store.tx() as db:
                habits.update_habit(db,item["id"],{"enabled":False})
                habits.update_habit(db,item["id"],{"enabled":True})
            return stop
        for second in ({"intent":"chat"}, dict(stop,index=True), dict(stop,index=2), revise):
            self.send(text,stop,stop_vote=second)
        self.send(text,dict(stop,index=2))
        with self.store.read() as db:
            for rid in (item["id"], shared["id"]):
                self.assertTrue(habits.get_habit(db,rid)["enabled"])

    def test_conversation_can_only_disable_one_current_lesson(self):
        self.seed()
        text = "刚才那条纠偏经验以后别用了。"
        stop = {"intent":"disable_habit","kind":"lesson","index":1,"request":text}
        self.send(text,stop)
        self.assertEqual(self.lesson()["learning"]["phase"], "paused")
        self.send(text,stop)
        self.assertEqual(len(self.steps),1)
        self.assertFalse(self.lesson()["lesson_enabled"])

    def test_opt_out_wins_even_when_a_reviewer_extracts_only_the_correction(self):
        for retention in ("declined", "eligible", None):
            self.send("先看看原因", chat())
            correction = "你误会我的意图了。"
            full = correction+"这次不要记住。"
            vote = {"verdict":"explicit_correction","quote":correction,"cue":"scope","cause":"scope"}
            if retention:
                vote["retention"] = retention
            self.send(full, chat(feedback="correction"),feedback=vote)
            self.assertEqual(len(self.steps),2)
            with self.store.read() as db:
                self.assertFalse(habits.list_habit_lessons(db))
        self.send("解释一下",chat())
        self.send("只纠正本次，别记。",chat(feedback="correction", private=True))
        self.assertEqual(len(self.steps),1)

    def test_first_turn_can_opt_out_and_missing_privacy_field_never_syncs(self):
        from workbench import bot_group
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
        for n, verdict in enumerate((chat(private=True), chat(), chat(private="false"))):
            text = f"此事不进入长期记忆，代号 PRIVATE_{n}。"
            def model(**req):
                self.assertIn("private",req["prompt"])
                return json.dumps(verdict)
            agent_core.chat_turn(self.store,self.thread,text,line_override="",page_context="bot",cli_agent="codex",
                                 cli_qa_runner_fn=model,remember_selection=False,include_state=False)
            with self.store.read() as db:
                self.assertFalse(db.execute("SELECT 1 FROM bot_shared_memories WHERE summary LIKE '%PRIVATE_%'").fetchone())
                self.assertFalse(db.execute("SELECT 1 FROM bot_group_members WHERE private_context_json LIKE '%PRIVATE_%'").fetchone())

    def test_complete_end_of_edited_hint_kept(self):
        rid = self.seed()
        lesson = "解释"*95+"，仅在本人本轮同意时。"
        with self.store.tx() as db:
            habits.update_habit_lesson(db,rid,{"lesson_text":lesson})
        self.send("讨论一下",chat())
        self.assertEqual(self.steps[0]["仅供参考的经验"]["纠偏经验"],[lesson])
