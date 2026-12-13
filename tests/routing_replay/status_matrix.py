"""Verify scoped status cards against actual task rows, including historical and waiting states."""
from functools import partial
from tempfile import TemporaryDirectory

from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, secretary_pulse
from workbench.store import Store, create_candidate

from .model import Case


def _status(scope, status, reason, archived):
    with TemporaryDirectory() as td:
        store = Store(td)
        with store.tx() as db:
            db.executemany("INSERT INTO lines(id,name) VALUES(?,?)", [("a", "Alpha"), ("b", "Bravo")])
            def add(line, state, why):
                cid = create_candidate(db, dict(line=line, title="样例", flow="quick"))
                db.execute("UPDATE candidates SET status='confirmed' WHERE id=?", (cid,))
                db.execute("INSERT INTO tasks(id,line,status,reason,updated) VALUES(?,?,?,?,1)", (cid, line, state, why))
                return cid
            target = add("a", status, reason)
            control = add("b", "running", "")
            if archived:
                db.execute("INSERT INTO meta VALUES(?, '1')", ("archive:task:" + target,))
            thread = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]
            if scope == "bound":
                member = bot_group.create_member(db, {"name": "Agent", "line": "a"}, store_root=store.root)
                thread = bot_group.ensure_member_thread(db, member["id"], store_root=store.root)["id"]
        query = {"global": "现在有什么任务在进行中", "selected": "Alpha 现在有什么任务在进行中",
                 "bound": "Bravo 现在有什么任务在进行中"}[scope]
        with (patch.object(agent_core, "agent_status", return_value={
                "preferred_runtime": "local-deterministic", "default_model": "demo"}),
              patch.object(agent_core.providers, "resolve_active_provider", return_value=None),
              patch.object(secretary_pulse, "classify_workspace_pulse_intent", side_effect=AssertionError),
              patch.object(secretary_pulse, "run_cli_light_qa_turn",
                           return_value=('{"intent":"workspace","slots":["running"]}', "cli-light:stub", "demo")) as model):
            result = agent_core.chat_turn(store, thread, query, page_context="bot", cli_agent="codex",
                                          line_override="", remember_selection=False, include_state=False)["assistant_message"]
            if model.call_count != 1 or "截至" not in result["content"]:
                return "未通过模型实时查询"
            if ("全部工作线" if scope == "global" else "Alpha") not in result["content"]:
                return "范围错误"
        cards = [card["props"] for card in result["cards"]]
        if any(c["id"] not in (target, control) for c in cards) or len({c["id"] for c in cards}) != len(cards):
            return "任务错误或重复"
        counts = {c["note"]: sum(t["note"] == c["note"] for t in cards) for c in cards}
        if any(f"{n} 项{label}" not in result["content"] for label, n in counts.items()):
            return "正文与卡片计数不符"
        if not cards and "暂无进行中的任务" not in result["content"]:
            return "无任务时提示错误"
        return " / ".join(sorted(("Alpha " if c["id"] == target else "Bravo ") + c["note"]
                                 for c in cards)) or "无进行中任务"


CASES = []
for scope, title in (("global", "全部工作线"), ("selected", "主 Bot 点名 Alpha"), ("bound", "Alpha 子 Bot 被问 Bravo")):
    for status, reason, archived, label in (
        ("running", "", False, "正在执行"), ("queued", "", False, "排队中"),
        ("publishing", "", False, "正在交付"), ("remote", "", False, "远端执行"),
        ("waiting", "source:data", False, "等待中"), ("waiting", "plan_confirm", False, ""),
        ("waiting", "agent_question", False, ""), ("paused", "", False, ""),
        ("blocked", "", False, ""), ("done", "", False, ""),
        ("running", "", True, ""), ("queued", "", True, ""),
    ):
        expected = ["Alpha " + label] if label else []
        if scope == "global":
            expected.append("Bravo 正在执行")
        name = f"{title} · {'已归档 ' if archived else ''}{status} {reason}".strip()
        CASES.append(Case(f"Q{len(CASES)+1:02d}", name, " / ".join(expected) or "无进行中任务",
                          partial(_status, scope, status, reason, archived)))
