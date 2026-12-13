"""Offline replay of the project scorer, independent of secretary intent parsing."""
from functools import partial
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from workbench import line_routing, uploads
from workbench.store import Store, now

from .model import Case, IMAGE


_TOPIC = "星空巡航模式切换亮度"
_NAMES = {"a": "Alpha", "b": "Bravo", "personal": "个人工作"}


def _replay(text="这里怎么改？", *, vision=None, ocr="", lock="", history=False, learned=False):
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp))
        with store.tx() as db:
            db.executemany("INSERT INTO lines(id,name) VALUES(?,?)", [("a", "Alpha"), ("b", "Bravo")])
            if history:
                stamp = now()
                db.execute("INSERT INTO agent_threads(id,title,created,updated) VALUES('demo','测试',?,?)",
                           (stamp, stamp))
                db.execute("""INSERT INTO agent_messages(id,thread,role,content,cards,created)
                              VALUES('m','demo','assistant','已选项目',?,?)""",
                           (json.dumps([{"kind": "task", "line": "a"}]), stamp))
            if learned:
                line_routing.record_routing_correction(db, _TOPIC, "a", "b")
            ids = []
            if vision or ocr:
                ids.append(uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "screen.png")["id"])

        # Only simulate the external model. The scorer resolves the stored upload and
        # combines its OCR, visual vote, history and correction weights itself.
        calls = []

        def model(request):
            calls.append(request)
            line, confidence = vision
            return {"line": line, "confidence": confidence}

        engine = {"kind": "cli", "cli_id": "codex", "agent": "codex",
                  "model": "demo", "supports_vision": True}
        with patch.object(line_routing, "_resolve_routing_engine", return_value=engine), store.read() as db:
            result = line_routing.analyze_line_routing(
                db, text, thread_id="demo", explicit_line=lock, line_locked=bool(lock),
                attachment_ids=ids, store_root=store.root, ocr_text=ocr, allow_ocr=False,
                allow_llm=bool(vision), cli_runner_fn=model if vision else None,
            )
        if lock and calls:
            return "锁定项目仍调用模型"
        if vision and not lock and (not calls or not calls[0]["image_paths"]):
            return "视觉请求缺失"
        if history and not ids and result["default_line"] != "a":
            return "未建议上轮项目"
        if result["needs_confirmation"]:
            return "待澄清"
        return "归属 " + _NAMES[result["line"]]


CASES = [
    Case("S01", "仅凭视觉识别 Alpha", "归属 Alpha", partial(_replay, vision=("a", 0.94))),
    Case("S02", "相同问法视觉指向 Bravo", "归属 Bravo", partial(_replay, vision=("b", 0.94))),
    Case("S03", "仅 OCR 命中唯一项目", "归属 Alpha", partial(_replay, ocr="Alpha 工作台")),
    Case("S04", "截图无有效线索", "待澄清", partial(_replay, vision=("uncertain", 0.2))),
    Case("S05", "单一视觉弱判断不应自动归属", "待澄清", partial(_replay, vision=("a", 0.55))),
    Case("S06", "OCR 与强视觉判断冲突", "待澄清", partial(_replay, ocr="Bravo", vision=("a", 0.96))),
    Case("S07", "项目锁定优先于相反图文", "归属 Alpha",
         partial(_replay, "检查 Bravo", lock="a", ocr="Bravo", vision=("b", 0.96))),
    Case("S08", "仅有同线程历史不足以派单", "待澄清", partial(_replay, history=True)),
    Case("S09", "新截图项目覆盖旧项目线索", "归属 Bravo", partial(_replay, history=True, ocr="Bravo")),
    Case("S10", "相同主题沿用人工改派结果", "归属 Bravo", partial(_replay, _TOPIC, learned=True)),
    Case("S11", "用户点名优先于改派学习", "归属 Alpha", partial(_replay, "Alpha " + _TOPIC, learned=True)),
    Case("S12", "截图同时出现两个项目名", "待澄清", partial(_replay, ocr="Alpha / Bravo")),
]
