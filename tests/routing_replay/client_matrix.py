"""HTTP-level Bot contracts. Each case gets a separate server, session and database."""
from functools import partial
import json
import re
from unittest.mock import patch

from workbench import agent_core, bot_group, composer_models, uploads
from workbench.store import task_params_map

from .clients import _client
from .model import Case, IMAGE


CASES = []
_IOS = dict(state_scope="mobile", state_lite=True)
_ANDROID = dict(state_scope="mobile")


def _execute(request="请生成验收清单"):
    decision = {"intent": "execute", "request": request, "summary": "生成验收清单", "constraints": []}
    return json.dumps(decision), "cli-light:stub", "stub"


def _case(name, expected, run, *args):
    CASES.append(Case(f"H{len(CASES)+1:02d}", name, expected, partial(run, *args)))


def _outcome(store, response):
    """Validate both sides of the contract, including absence of automatic execution."""
    cards = [c["id"] for c in response["assistant_message"]["cards"] if c.get("kind") == "candidate"]
    with store.read() as db:
        if db.execute("SELECT count(*) FROM tasks").fetchone()[0]:
            return "自动启动"
        drafts = db.execute("SELECT id, line, status FROM candidates").fetchall()
        if not drafts and not cards:
            return "无草案"
        if len(drafts) != 1 or cards != [drafts[0]["id"]] or drafts[0]["status"] != "pending":
            return "确认卡与草案不一致"
        return {"demo": "项目待确认", "personal": "个人待确认"}.get(drafts[0]["line"], "其他项目")


def _engine(fields, draft):
    with _client() as (store, master, _, model, send):
        if draft:
            model.return_value = _execute()
        answer = send(thread_id=master, bot_member_id="master",
                      message="请生成验收清单" if draft else "如何理解验收标准？",
                      model_params={"model": "fixture", "effort": "high"}, **fields)
        request = model.call_args.kwargs
        params = request["model_params"]
        engine = request["cli_agent"]
        outcome = _outcome(store, answer)
        if outcome == "个人待确认":
            with store.read() as db:
                candidate = db.execute("SELECT id, agent FROM candidates").fetchone()
                if engine != candidate["agent"]:
                    return "草案引擎偏离对话"
                params = task_params_map(db).get(candidate["id"], {})
        if params.get("model") != "fixture" or params.get("effort") != "high":
            return "模型或思考深度丢失"
        return f"{engine} · {outcome}"


# The same wire aliases must work both when chatting and when persisting a draft.
for client, fields, engine in [
    ("网页显式引擎覆盖旧选择", dict(cli_agent="claude", exec_agent="codex"), "claude"),
    ("网页空引擎回退到旧选择", dict(cli_agent="  ", exec_agent="codex"), "codex"),
    ("iOS 仅传最早的 agent 字段", dict(**_IOS, agent="claude"), "claude"),
    ("iOS 旧字段不一致时优先 exec_agent", dict(**_IOS, exec_agent="codex", agent="claude"), "codex"),
    ("iOS 新旧三字段冲突", dict(**_IOS, cli_agent="antigravity", exec_agent="codex", agent="claude"), "antigravity"),
    ("Android 带顶层模型与旧版引擎", dict(**_ANDROID, model="fixture", exec_agent="claude"), "claude"),
    ("Android 新旧字段冲突", dict(**_ANDROID, cli_agent="codex", exec_agent="antigravity"), "codex"),
    ("Android 引擎值带空白", dict(**_ANDROID, exec_agent="  antigravity  "), "antigravity"),
]:
    _case(client + " · 对话", f"{engine} · 无草案", _engine, fields, False)
    _case(client + " · 交办", f"{engine} · 个人待确认", _engine, fields, True)


def _route(member, master, owner, thread):
    fields = {}
    if owner:
        fields["bot_member_id"] = member["id"] if owner == "child" else owner
    if thread:
        fields["thread_id"] = {"child": member["thread_id"], "master": master}.get(thread, thread)
    return fields


def _thread(owner, thread, fields):
    with _client() as (store, master, member, model, send):
        result = send(**_route(member, master, owner, thread), **fields)
        tid = result["thread"]["id"]
        with store.read() as db:
            stored = db.execute("SELECT thread FROM agent_messages WHERE id IN (?,?)",
                                (result["user_message"]["id"], result["assistant_message"]["id"])).fetchall()
        if [r[0] for r in stored] != [tid, tid]:
            return "消息落错会话"
        bot = {master: "主", member["thread_id"]: "子"}.get(tid, "未知")
        scope = json.loads(model.call_args.kwargs["user_text"])["项目"] or "全局"
        return f"{bot} Bot · {scope}"


for name, owner, thread, fields, expected in [
    ("旧网页无成员无会话", None, None, dict(line=""), "主 Bot · 全局"),
    ("旧网页仅指定子会话", None, "child", dict(line="personal"), "子 Bot · 演示项目"),
    ("网页主会话明确选个人", None, "master", dict(line="personal"), "主 Bot · 个人工作"),
    ("iOS 主 Bot 首次全局聊天", "master", None, dict(**_IOS, create_new=True, line=""), "主 Bot · 全局"),
    ("iOS 主 Bot 切换项目后续聊", "master", "master", dict(**_IOS, line="demo"), "主 Bot · 演示项目"),
    ("iOS 子 Bot 首句未选项目", "child", None, dict(**_IOS, line=""), "子 Bot · 演示项目"),
    ("Android 子 Bot 续聊时客户端项目过期", "child", "child", dict(**_ANDROID, line="missing"), "子 Bot · 演示项目"),
    ("Android 已有主会话按全局范围发送", "master", "master", dict(**_ANDROID, line=""), "主 Bot · 全局"),
    ("Android 旧版无成员沿用子 Bot 绑定", None, "child", dict(**_ANDROID, line=""), "子 Bot · 演示项目"),
]:
    _case(name, expected, _thread, owner, thread, fields)


def _reject(owner=None, thread=None, fields=None, setup=None):
    with _client() as (store, master, member, model, send):
        body = _route(member, master, owner, thread) | (fields or {})
        with store.tx() as db:
            if setup == "archive":
                db.execute("UPDATE bot_group_members SET archived=1 WHERE id=?", (member["id"],))
            elif setup == "stale":
                bot_group.new_member_thread(db, member["id"], store_root=store.root)
            elif setup == "ordinary":
                body["thread_id"] = agent_core.create_thread(db, line="personal", title="普通对话",
                                                             store_root=store.root, include_briefing=False)["id"]
            elif setup:
                body["attachment_ids"] = [uploads.save_upload_bytes(db, store.root, line, IMAGE, "sample.png")["id"]
                                          for line in setup]
            before = db.execute("SELECT count(*) FROM agent_messages").fetchone()[0]
        with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": ""}):
            try:
                send(**body)
            except RuntimeError as exc:
                match = re.fullmatch(r"聊天接口返回 HTTP (4\d\d)", str(exc))
                if not match:
                    raise
            else:
                return "错误放行"
        with store.read() as db:
            if model.called or before != db.execute("SELECT count(*) FROM agent_messages").fetchone()[0]:
                return "拒绝时仍调用模型或写消息"
            if db.execute("SELECT (SELECT count(*) FROM tasks)+(SELECT count(*) FROM candidates)").fetchone()[0]:
                return "拒绝时仍创建任务或草案"
        return "HTTP " + match[1]


for name, owner, thread, setup, status in [
    ("子 Bot 显式发送到主会话", "child", "master", None, 409),
    ("主 Bot 显式发送到子会话", "master", "child", None, 409),
    ("未知 Bot 尝试沿用主会话", "missing", "master", None, 409),
    ("未知成员首条消息", "missing", None, None, 404),
    ("已归档成员未带会话", "child", None, "archive", 404),
    ("已归档成员沿用旧会话", "child", "child", "archive", 409),
    ("子 Bot 新建会话后旧客户端迟到", "child", "child", "stale", 409),
    ("主 Bot 携带普通助手会话", "master", None, "ordinary", 409),
    ("子 Bot 携带同账号的普通会话", "child", None, "ordinary", 409),
    ("旧版只传不存在的会话", None, "missing", None, 404),
    ("成员存在但给出失效会话", "child", "missing", None, 409),
]:
    _case(name, f"HTTP {status}", _reject, owner, thread, _ANDROID, setup)


for name, fields, status in [
    ("正文和附件都为空", dict(message="", attachment_ids=[]), 400),
    ("只有空白且附件不是列表", dict(message=" \t", attachment_ids="bad"), 400),
    ("正文超过输入上限", dict(message="文" * 20001), 400),
    ("主 Bot 指定不存在的项目", dict(line="missing"), 404),
    ("上传编号不符合格式", dict(attachment_ids=["bad-id"]), 400),
    ("上传编号合法但没有记录", dict(attachment_ids=["a"*24]), 400),
    ("超过单次上传数量上限", dict(attachment_ids=[f"{i:024x}" for i in range(13)]), 400),
    ("已选择失效模型服务", dict(provider_id="missing"), 409),
]:
    _case(name, f"HTTP {status}", _reject, "master", "master", fields)


for name, owner, scope, sources in [
    ("个人范围读取项目图片", "master", "personal", ["demo"]),
    ("项目范围读取个人图片", "master", "demo", ["personal"]),
    ("子 Bot 首次发图不能用个人附件", "child", "", ["personal"]),
    ("子 Bot 混合本人项目和外线图片", "child", "personal", ["demo", "personal"]),
    ("主 Bot 混合外线在前的多图", "master", "personal", ["demo", "personal"]),
]:
    _case(name, "HTTP 403", _reject, owner, None, {"line": scope}, sources)


def _uploads(member_target, line, items, draft):
    with _client() as (store, master, member, model, send):
        route = _route(member, master, member_target, member_target)
        source = "demo" if member_target == "child" else (line or "personal")
        with store.tx() as db:
            files = {}
            for key in dict.fromkeys(items):
                content = b"sample text" if key.endswith(".txt") else IMAGE
                files[key] = uploads.save_upload_bytes(db, store.root, source, content, key, allow_file=True)["id"]
        message = "请根据附件生成验收清单" if draft else "请描述附件"
        if not line and draft:
            message = "请在演示项目生成验收清单"
        if draft:
            raw, runtime, engine = _execute(message)
            if not line:
                raw = json.dumps({**json.loads(raw), "project": "演示项目"})
            model.return_value = raw, runtime, engine
        with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "样例"}):
            result = send(**route, line=line, message=message, attachment_ids=[files[key] for key in items])
        public = result["user_message"].get("attachments", [])
        if any("rel" in a or "path" in a for a in public):
            return "暴露附件本机路径"
        if [a["id"] for a in public] != list(files.values()):
            return "消息附件次序或去重错误"
        request = model.call_args_list[0].kwargs
        if draft and model.call_count != 1:
            return "授权复核次数或附件隔离错误"
        expected_images = [aid for filename, aid in files.items() if filename.endswith(".png")]
        with store.read() as db:
            paths = [str(uploads.load_upload_path(db, store.root, aid)[0]) for aid in expected_images]
        if request["image_paths"] != paths:
            return "送入模型的图片与上传项不匹配"
        if "notes.txt" in files and "sample text" not in request["user_text"]:
            return "未读取文本附件"
        with store.read() as db:
            if draft:
                row = db.execute("SELECT id,line FROM candidates").fetchone()
                if not row:
                    return "未保存草案"
                attached = uploads.task_attachments(db, row["id"])
                if [a["filename"] for a in attached] != list(files):
                    return "草案附件次序或去重错误"
                for item in attached:
                    if uploads.load_upload_path(db, store.root, item["id"])[2]["line"] != row["line"]:
                        return "附件归属未随草案"
            if any(uploads.load_upload_path(db, store.root, aid)[2]["line"] != source for aid in files.values()):
                return "原附件被改派"
        return f"{len(public)} 件 · {len(request['image_paths'])} 图 · {_outcome(store, result)}"


for name, owner, line, items, counts, target in [
    ("全局个人暂存转指定项目", "master", "", ["sample.png"], "1 件 · 1 图", "项目"),
    ("全局暂存文本与图片", "master", "", ["notes.txt", "sample.png"], "2 件 · 1 图", "项目"),
    ("项目内同图重复引用", "master", "demo", ["a.png", "a.png"], "1 件 · 1 图", "项目"),
    ("个人范围仅文本文件", "master", "personal", ["notes.txt"], "1 件 · 0 图", "个人"),
    ("个人范围两张独立图片", "master", "personal", ["a.png", "b.png"], "2 件 · 2 图", "个人"),
    ("子 Bot 同项目三张图", "child", "demo", ["a.png", "b.png", "c.png"], "3 件 · 3 图", "项目"),
    ("子 Bot 覆盖个人默认并接收绑定项目图片", "child", "personal", ["sample.png"], "1 件 · 1 图", "项目"),
    ("子 Bot 图文重复引用混排", "child", "", ["a.png", "notes.txt", "a.png"], "2 件 · 1 图", "项目"),
]:
    _case(name + " · 阅读", counts + " · 无草案", _uploads, owner, line, items, False)
    _case(name + " · 交付", counts + f" · {target}待确认", _uploads, owner, line, items, True)


def _guard(message, attachment, decision):
    with _client() as (store, master, _, model, send):
        model.return_value = (json.dumps(decision), "cli-light:stub", "stub")
        ids = []
        if attachment:
            with store.tx() as db:
                ids = [uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "sample.png")["id"]]
        with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "立即执行"}):
            result = send(thread_id=master, message=message, attachment_ids=ids)
        return _outcome(store, result)


for name, message, image, extra in [
    ("仅图片使用自动描述提示", "", True, {}),
    ("仅要求读图，图片内有交办字样", "请描述这张图", True, {}),
    ("明确否定执行，模型仍建议派工", "不用改，只讨论方案", False, {}),
    ("单独肯定未授权新任务", "是的", False, {}),
    ("模型提供空草案摘要", "请整理附件并交付报告", True, {"summary": "  "}),
    ("模型附加未经授权的执行参数", "请生成验收清单", False, {"run": True}),
]:
    _case(name, "无草案", _guard, message, image, {"intent": "execute", "summary": "交办报告", **extra})


def _preferences(owner, scope, inherit):
    with _client() as (store, master, member, model, send):
        with store.tx() as db:
            for line, agent, choice in (("personal", "antigravity", "home"), ("demo", "codex", "work")):
                composer_models.save_project(db, line, "execute", {"agent": agent, "params": {"model": choice}})
        model.return_value = _execute()
        fields = _route(member, master, owner, owner)
        reply = send(**fields, message="请生成验收清单", line=scope, cli_agent="claude",
                     inherit_project_exec=inherit, model_params={"model": "manual"})
        with store.read() as db:
            row = db.execute("SELECT id,agent FROM candidates").fetchone()
            if not row:
                return "缺少草案"
            selected = task_params_map(db).get(row["id"], {}).get("model", "")
        return f"{row['agent']}/{selected} · {_outcome(store, reply)}"


for title, owner, line, default, target in [
    ("主 Bot 个人范围", "master", "personal", "antigravity/home", "个人"),
    ("主 Bot 明确选项目", "master", "demo", "codex/work", "项目"),
    ("子 Bot 使用绑定项目", "child", "personal", "codex/work", "项目"),
]:
    _case(title + " · 项目默认优先", f"{default} · {target}待确认", _preferences, owner, line, True)
    _case(title + " · 手选模型优先", f"claude/manual · {target}待确认", _preferences, owner, line, False)
