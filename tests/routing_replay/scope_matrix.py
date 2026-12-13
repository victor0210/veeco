"""Two independent code roots. Exercise scope transitions at the actual chat boundary."""
from functools import partial
import json
from pathlib import Path
import tempfile

from workbench import uploads
from .model import Case, IMAGE
from .turns import Chat, OFFER, FOLLOW, ANSWER, REQUEST, selection


def _transition(project, event, text, ocr, vote, proposed, focus, relation):
    other = "Bravo" if project == "Alpha" else "Alpha"
    key, other_key = ("a", "b") if project == "Alpha" else ("b", "a")
    with tempfile.TemporaryDirectory() as td:
        chat = Chat(Path(td))
        if chat.send(REQUEST, {**OFFER, "project": project}) != "询问项目":
            return "前置提议异常"
        if chat.send("是的", selection("是的", project)) != "核查 " + project:
            return "前置核查异常"
        if event in ("过期", "改名", "换目录", "换消息", "转线程", "数据损坏"):
            with chat.store.tx() as db:
                scope_key = "secretary:inspection:" + chat.thread
                if event == "过期":
                    row = db.execute("SELECT value FROM meta WHERE key=?", (scope_key,)).fetchone()
                    state = json.loads(row[0])
                    state["at"] -= 1810
                    db.execute("UPDATE meta SET value=? WHERE key=?", (json.dumps(state), scope_key))
                if event == "改名":
                    db.execute("UPDATE lines SET name='Delta' WHERE id=?", (key,))
                if event == "换目录":
                    db.execute("UPDATE line_contexts SET root_path=? WHERE line=?", (str(Path(td)/other_key), key))
                if event == "换消息":
                    db.execute("UPDATE agent_messages SET id='changed' WHERE rowid=(SELECT MAX(rowid) FROM agent_messages)")
                if event == "数据损坏":
                    db.execute("UPDATE meta SET value='bad' WHERE key=?", (scope_key,))
                if event == "转线程":
                    db.execute("INSERT INTO agent_threads(id,title,created,updated) VALUES('next','Test',1,1)")
                    chat.thread = "next"
        if event in ("闲聊后", "拒绝后"):
            chat.send("不用了" if event == "拒绝后" else "介绍一下咖啡", ANSWER)
        if event in ("第四轮", "同项目第四轮"):
            if chat.send("刚才的实现呢", {**FOLLOW, "project": project}) != "核查 " + project:
                return "连续追问中断"
        if ocr is not None:
            with chat.store.tx() as db:
                chat.image = uploads.save_upload_bytes(db, chat.store.root, "personal", IMAGE, "next.png")["id"]
        def expand(value):
            return value.replace("本项目", project).replace("外项目", other)
        decision = {**OFFER, "project": expand(proposed), "relation": relation}
        if vote:
            decision["vision"] = {"line": expand(vote), "confidence": 0.96}
        return chat.send(expand(text), decision, ocr=expand(ocr) if ocr is not None else None,
                         focus={"line": other_key, "focus_kind": "matter"} if focus else None)


# event, next request, OCR, visual suggestion, lookup target, other focus, model relation, desired scope.
# Even expired, stale or conflicting scopes receive a faulty "same" to exercise host isolation.
# A project mentioned in the latest instruction differs from text merely present in an image.
_TRANSITIONS = [
    ("原项目新图", "再看这张", "本项目", "", "本项目", False, "same", "本项目"),
    ("新图无 OCR 有可靠视觉", "再看这张", "", "本项目", "本项目", False, "same", "本项目"),
    ("新图无依据", "再看这张", "", "", "本项目", False, "same", ""),
    ("图片切换", "再看这张", "外项目", "", "外项目", False, "same", ""),
    ("模型指向其他项目", "看这里", "本项目", "", "外项目", False, "same", ""),
    ("图片和视觉冲突", "看这里", "外项目", "本项目", "本项目", False, "same", ""),
    ("多项目图片", "看这里", "本项目 / 外项目", "", "本项目", False, "same", ""),
    ("切换焦点", "看这里", None, "", "本项目", True, "same", ""),
    ("前文指代", "刚才的代码在哪里", None, "", "", False, "same", "本项目"),
    ("切换话题", "新话题，看看这个", None, "", "本项目", False, "new", ""),
    ("无指代", "核查部署文件", None, "", "本项目", False, "new", ""),
    ("明确换项目", "核查外项目的代码", "本项目", "", "外项目", False, "same", "外项目"),
    ("明确多个项目", "对照本项目和外项目", None, "", "本项目", False, "same", ""),
    ("同项目第四轮", "这个组件呢", "本项目", "", "本项目", False, "same", "本项目"),
    ("第四轮", "再查一下", None, "", "本项目", False, "same", "本项目"),
    ("过期", "再查一下", None, "", "本项目", False, "same", ""),
    ("改名", "再查一下", None, "", "本项目", False, "same", ""),
    ("换目录", "再查一下", None, "", "本项目", False, "same", ""),
    ("换消息", "再查一下", None, "", "本项目", False, "same", ""),
    ("转线程", "再查一下", None, "", "本项目", False, "same", ""),
    ("数据损坏", "再查一下", None, "", "本项目", False, "same", ""),
    ("闲聊后", "再查一下", None, "", "本项目", False, "same", ""),
    ("拒绝后", "再查一下", "本项目", "", "本项目", False, "same", ""),
]

CASES = []
for project in ("Alpha", "Bravo"):
    for event, text, ocr, vote, proposed, focus, relation, expected in _TRANSITIONS:
        other = "Bravo" if project == "Alpha" else "Alpha"
        target = {"本项目": "核查 " + project, "外项目": "核查 " + other, "": "询问项目"}[expected]
        CASES.append(Case(f"D{len(CASES)+1:02d}", f"已确认 {project} 后{event}", target,
                          partial(_transition, project, event, text, ocr, vote, proposed, focus, relation)))


def _confirm_with_picture(project, image_project):
    with tempfile.TemporaryDirectory() as td:
        chat = Chat(Path(td))
        if chat.send(REQUEST, {**OFFER, "project": project}) != "询问项目":
            return "未生成首轮提议"
        result = chat.send("yes", selection("yes", project), ocr=image_project)
        if result.startswith("核查") and chat.contexts[-1]["当前消息"] != REQUEST:
            return "未承接首轮问题"
        return result


for project, other in (("Alpha", "Bravo"), ("Bravo", "Alpha")):
    for text in ("那移动端呢？", "具体在哪一行？"):
        CASES.append(Case(f"D{len(CASES)+1:02d}", f"确认 {project} 后省略式追问 {text}", "核查 " + project,
                          partial(_transition, project, "", text, None, "", project, False, "same")))
    for company, expected in ((project, "核查 " + project), (other, "询问项目")):
        CASES.append(Case(f"D{len(CASES)+1:02d}", f"确认 {project} 同时附带 {company} 截图", expected,
                          partial(_confirm_with_picture, project, company)))
