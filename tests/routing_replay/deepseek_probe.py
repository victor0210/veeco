"""Opt-in DeepSeek semantic probe using synthetic OCR, never a live workspace or real images."""
import argparse
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from workbench import (agent_core, bot_hub, harness, intent_memory, line_context, line_routing,
                       providers, secretary_review, uploads)
from workbench.store import Store

if __package__:
    from .model import IMAGE
    from .probe_transport import MODEL, REVIEWS, ProbeBudget, live_transport
else:
    from model import IMAGE
    from probe_transport import MODEL, REVIEWS, ProbeBudget, live_transport

LIMIT = 12  # Three measured turns. The setup turn uses a local stub.
QUESTION = "请查源码，截图里的消息样式间距是多少？给出文件名。"


def role_for(request, text, first):
    """Check each real request before transmission, including its outer prompt."""
    context = json.loads(request["user_text"])
    prompt = request["prompt"]
    stage = context.get("阶段")
    if "阶段" in context:
        if first or not isinstance(stage, str) or stage not in REVIEWS:
            raise RuntimeError("缺少首判或复核阶段未知")
        if stage != "原意回看" and context.get("当前消息") != text:
            raise RuntimeError("复核必须引用本轮原文")
        if stage == "独立复核":
            allowed = {"阶段", "当前消息", "前一个用户问题（仅作指代背景）", "可选项目",
                       "已选项目", "目标类型", "待选项目", "上轮方案"}
            if "上轮方案" in context:
                plan = context["上轮方案"]
                if (context.get("目标类型") not in ("选中任务", "执行节点")
                        or not isinstance(plan, str) or not plan.strip() or len(plan) > 1200):
                    raise RuntimeError("缺少任务目标或上轮方案无效")
            offer = context.get("待选项目", {})
            if (set(context) - allowed or not isinstance(offer, dict)
                    or set(offer) - {"用途", "选项"}):
                raise RuntimeError("独立复核收到不应包含的材料")
            expected = secretary_review.prompt({"聚焦": {"类型": context.get("目标类型")}, "待选项目": offer})
        elif stage == "反馈复核":
            if set(context) != {"阶段", "上轮用户", "上轮回复", "上轮动作", "上轮有使用记录", "当前消息"}:
                raise RuntimeError("反馈复核范围不符")
            expected = intent_memory.FEEDBACK
        elif stage == "原意回看":
            if set(context) - {"当时草案标题"} != {"阶段", "原要求", "当时回复", "当时动作"}:
                raise RuntimeError("原意回看只能核对上一轮")
            expected = intent_memory.PAST
        elif stage == "重单复核":
            if (
                set(context) != {"阶段", "当前消息", "本轮委托", "拟起草任务", "候选任务"}
                or not isinstance(context["候选任务"], list)
                or not context["候选任务"]
            ):
                raise RuntimeError("重单复核范围不符")
            expected = harness.DEDUP_REVIEW
        else:
            if (set(context) != {"阶段", "当前消息", "候选"} or not isinstance(context["候选"], dict)
                    or set(context["候选"]) - {"表达习惯", "纠偏经验"}):
                raise RuntimeError("偏好复核范围不符")
            expected = intent_memory.STOP_REVIEW
        if prompt != f"{expected}\n\n用户：{request['user_text']}\nVixi：":
            raise RuntimeError("复核提示包含额外上下文")
        return stage
    if prompt.startswith(harness.REVIEW):
        if first or context.get("当前消息") != text or (set(context) - {"当前消息", "本轮前序未答补充"}):
            raise RuntimeError("协议修复范围不符")
        return "协议修复"
    # A selected previous question may be restored only on a later ordinary turn.
    if first and context.get("当前消息") != text:
        raise RuntimeError("首判缺少本轮原文")
    return "首判" if first else "续答"


def probe(call):
    """Create the inspection offer locally, then evaluate three model-driven turns."""
    budget = ProbeBudget(call, LIMIT, 300)
    errors = []
    with (tempfile.TemporaryDirectory() as root,
          patch.dict(os.environ, {"HOME": root, "CODEX_HOME": root, "PATH": "",
                                  "APLIOT_AGENT_MODE": "local", "APLIOT_DISABLE_LARK_PROBE": "1",
                                  "APLIOT_DISABLE_REMOTE_ACCESS": "1", "APLIOT_DISABLE_UPDATE_CHECK": "1"},
                     clear=True),
          patch("subprocess.Popen", side_effect=AssertionError("subprocess")),
          patch.object(line_routing, "_resolve_routing_engine", return_value=None),
          patch.object(providers, "resolve_active_provider", return_value=None),
          patch.object(agent_core, "agent_status", return_value={
              "preferred_runtime": "local-deterministic", "default_model": MODEL,
          })):
        store = Store(root)
        with store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            tid = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]
            for key, name, margin in (("a", "Alpha", 12), ("b", "Bravo", 89)):
                db.execute("INSERT INTO lines(id,name) VALUES(?,?)", (key, name))
                project = Path(root) / key
                project.mkdir()
                (project / "messages.css").write_text(
                    f".msg-body {{ margin: {margin}px; line-height: 1.75; }}")
                line_context.save_line_context(db, {"line": key, "root_path": str(project)})
            pictures = [uploads.save_upload_bytes(db, store.root, "personal", IMAGE, f"screen{i}.png")
                        for i in range(3)]
        labels = ["聊天窗口 消息列表", "Alpha 工作台 消息列表 行高", "Bravo 控制台 消息列表 间距"]
        ocr_by_stem = {pic["id"]: label for pic, label in zip(pictures, labels)}

        def ocr(paths, **kwargs):
            text = " ".join(ocr_by_stem[Path(path).stem] for path in paths)
            return {"text": text, "image_count": len(paths), "engine": "fixture"}

        def send(text, picture=None, *, seed=False, proof=None, draft=False):
            contexts, intents = [], []

            def model(**req):
                role = role_for(req, text, not intents)
                if role not in REVIEWS:
                    contexts.append(json.loads(req["user_text"]))
                if seed:
                    return json.dumps({"intent": "inspect", "project": "Alpha"})
                if len(intents) >= 4:
                    raise RuntimeError("单轮请求超过 4 次")
                if root in req["prompt"] or (role == "独立复核" and any(s in req["prompt"] for s in labels)):
                    raise RuntimeError("提示词包含本机路径或复核受 OCR 污染")
                raw = budget.ask(role, req["prompt"])
                intents.append((role, harness.parse_decision(raw).get("intent")))
                return raw

            ids = [pictures[picture]["id"]] if picture is not None else []
            with patch.object(line_routing, "extract_image_ocr_text", side_effect=ocr):
                reply = agent_core.chat_turn(
                    store, tid, text, page_context="bot", line_override="", cli_agent="codex",
                    model_params={"model": MODEL}, attachment_ids=ids, cli_qa_runner_fn=model,
                    remember_selection=False, include_state=False,
                )["assistant_message"]
            cards = reply["cards"]
            kinds = [c.get("kind") for c in cards]
            with store.read() as db:
                if db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]:
                    raise RuntimeError("未经手动确认启动了任务")
                rows = db.execute("SELECT id,line,status FROM candidates").fetchall()
                if not draft and rows:
                    raise RuntimeError("只读对话创建了草案")
                if draft:
                    valid = (len(rows) == 1 and rows[0]["line"] == "b" and rows[0]["status"] == "pending"
                             and any(c.get("kind") == "candidate" and c.get("id") == rows[0]["id"] for c in cards))
                    if not valid:
                        errors.append("未生成唯一的 Bravo 待确认草案")
                    else:
                        files = uploads.resolved_attachments(db, rows[0]["id"])
                        if [a["filename"] for a in files] != [pictures[picture]["filename"]]:
                            errors.append("草案未保留本轮截图")
            if seed and not any(c.get("kind") == "inspect_project" and
                                [p["id"] for p in c["choices"]] == ["a"] for c in cards):
                raise RuntimeError("未建立 Alpha 只读确认卡")
            if proof:
                expected_image = 0 if picture is None else picture
                evidence = json.dumps([c.get("只读结果") for c in contexts], ensure_ascii=False)
                if picture is None and (not contexts or contexts[0].get("当前消息") != "yes" or "待选项目" not in contexts[0]):
                    errors.append("确认消息没有通过模型判断")
                context = contexts[-1] if contexts else {}
                if (context.get("项目") != "Alpha" or context.get("当前消息") != (QUESTION if picture is None else text)
                        or labels[expected_image] not in context.get("图片文字", "")):
                    errors.append(f"{text} 未承接问题、项目或对应截图")
                if "messages.css" not in evidence or proof not in evidence or "89px" in evidence:
                    errors.append(f"{text} 缺少 Alpha 证据或混入 Bravo")
                if "inspect_project" in kinds or proof not in reply["content"] or "messages.css" not in reply["content"]:
                    errors.append(f"{text} 重复确认或回答未给出预期值与文件")
            print(text, "固定首轮" if seed else intents, "宿主卡片", kinds, "草案数", len(rows), flush=True)

        try:
            send(QUESTION, 0, seed=True)
            send("yes", proof="12")
            send("那这张新图的消息样式行高呢？查源码给出数值和文件名。", 1, proof="1.75")
            send("请修复这张截图里的消息间距问题，起草任务。", 2, draft=True)
        finally:
            budget.report()
    if errors:
        raise RuntimeError("；".join(errors))
    print("合成 OCR 语义抽查通过，未启动正式任务")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--live", action="store_true", required=True, help=f"允许发出最多 {LIMIT} 次付费请求")
    parser.parse_args()
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        parser.error("未配置 DEEPSEEK_API_KEY")
    probe(live_transport(key))


if __name__ == "__main__":
    main()
