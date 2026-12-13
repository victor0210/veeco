"""Independent project-routing cases using isolated databases, synthetic files and model votes."""
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from workbench import line_routing, uploads
from workbench.store import Store, now

from .model import Case, IMAGE

A, B, C = "la0", "lb0", "lc0"
_NAMES = {A: "Alpha", B: "Bravo", C: "星桥", "personal": "个人工作"}
_TOPIC = "星空巡航模式切换亮度"
_ASK = "待澄清"


def _seed(db, root, extra, history, learned):
    db.executemany("INSERT INTO lines(id,name) VALUES(?,?)",
                   [(k, v) for k, v in _NAMES.items() if k != "personal"])
    if extra:
        db.execute("INSERT INTO lines(id,name) VALUES('extra',?)", (extra,))
    for lid, directory, files, instructions in (
        (A, "sundial", ("src/dial.py", "src/sidebar.ts", "main.py"), "磨砂玻璃 明暗主题"),
        (B, "marble", ("ui/sidebar.ts", "ui/color.ts", "main.py"), "流水账簿 汇率结算"),
    ):
        folder = root / directory
        for path in files:
            file = folder / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        db.execute("INSERT INTO line_contexts(line,root_path,instructions) VALUES(?,?,?)",
                   (lid, str(folder), instructions))
    db.execute("INSERT INTO goals(id,line,title) VALUES('g',?,'极地观测 气象预警')", (C,))
    if history:
        stamp = now()
        db.execute("INSERT INTO agent_threads(id,title,created,updated) VALUES('chat','示例',?,?)",
                   (stamp, stamp))
        for index, (line, age) in enumerate(history):
            card = {"kind": "task", "line": line}
            db.execute("""INSERT INTO agent_messages(id,thread,role,content,cards,created)
                          VALUES(?,'chat','assistant','示例',?,?)""",
                       (str(index), json.dumps([card]), stamp - age))
    if learned:
        line_routing.record_routing_correction(db, _TOPIC, A, B)
        correction = line_routing.list_routing_corrections(db)[0]
        if learned == "delete":
            line_routing.delete_routing_correction(db, correction["id"])
        elif learned == "edit":
            line_routing.update_routing_correction(db, correction["id"], to_line=C,
                                                  terms=correction["editable_terms"], revision=correction["revision"])


def _route(text="这里怎么处理？", *, title="", lock="", focus="", paths=(), extra="", history=(),
           thread="chat", learned="", ocr=None, vote=None, image="screen.png"):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = Store(root)
        with store.tx() as db:
            _seed(db, root, extra, history, learned)
            ids = []
            if image == "missing":
                ids = ["a" * 24]
            elif image == "text":
                ids = [uploads.save_upload_bytes(db, root, "personal", b"test", "fixture.txt", allow_file=True)["id"]]
            elif image and (ocr is not None or vote is not None or image != "screen.png"):
                ids = [uploads.save_upload_bytes(db, root, "personal", IMAGE, image)["id"]]

        signal = {"line": vote[0], "confidence": vote[1]} if vote is not None else None
        with (patch.object(line_routing, "_run_llm_line_routing") as model,
              patch.object(line_routing, "extract_image_ocr_text") as recognize):
            result = line_routing.analyze_line_routing_outside_tx(
                store, text, title=title, explicit_line=lock, line_locked=bool(lock),
                focused_line=focus, thread_id=thread, ctx_paths=[str(root / name) for name in paths],
                attachment_ids=ids, ocr_text=ocr or "", vision_signal=signal, allow_llm=False,
            )
            if model.called or recognize.called:
                return "重复请求模型或 OCR"
        if result["needs_confirmation"]:
            hint = result["default_line"]
            return _ASK if hint == "personal" else f"待澄清 / 建议 {_NAMES.get(hint, extra)}"
        label = "锁定" if result["level"] == "explicit" else "归属"
        return f"{label} {result['line_name']}"


CASES = []


def _add(name, expected, **options):
    CASES.append(Case(f"P{len(CASES) + 1:02d}", name, expected, partial(_route, **options)))


# Locked scopes must survive contradictory evidence, including the personal scope.
for name, lock, expected, options in [
    ("锁定中文项目遇同名英文前缀", C, "锁定 星桥", dict(text="Alpha-ops", extra="Alpha-ops")),
    ("锁定个人工作遇明确项目名", "personal", "锁定 个人工作", dict(text="修复 Bravo")),
    ("锁定工作线遇其他仓库目录", A, "锁定 Alpha", dict(paths=("marble",))),
    ("锁定工作线遇多项目截图", B, "锁定 Bravo", dict(ocr="Alpha 星桥")),
    ("锁定工作线遇同名项目视觉建议", C, "锁定 星桥", dict(extra="ALPHA", vote=("Alpha", 0.9))),
    ("锁定项目与聚焦卡片不一致", B, "锁定 Bravo", dict(focus=C)),
    ("锁定项目覆盖最近派单", A, "锁定 Alpha", dict(history=((B, 15),))),
    ("锁定项目覆盖匹配的改派规则", A, "锁定 Alpha", dict(text=_TOPIC, learned="save")),
    ("锁定项目遇其他工作线专用文件", B, "锁定 Bravo", dict(text="检查 src/dial.py")),
    ("锁定项目遇相反标题和附件名", C, "锁定 星桥", dict(title="Bravo", image="Alpha.png")),
    ("锁定项目排除图文双重歧义", A, "锁定 Alpha", dict(ocr="星桥", vote=(B, 0.99))),
    ("锁定项目仅有无内容的空请求", B, "锁定 Bravo", dict(text="")),
]:
    _add(name, expected, lock=lock, **options)

# Naming boundaries, project identities and collisions.
_add("正文直接点名中文项目", "归属 星桥", text="星桥的修复方案")
_add("纯标题携带项目名", "归属 Bravo", title="Bravo 更新", text="")
_add("独立 ID 指定项目", "归属 Alpha", text="处理 la0 这一项")
_add("英文项目大小写混写紧邻中文", "归属 Bravo", text="这次请查bRaVo项目")
_add("较长英文单词包含短项目名", _ASK, text="检查 alphabet 这一栏")
_add("短项目名后有数字后缀", _ASK, text="alpha7 控件不可见")
_add("连字符子项目胜过父项目前缀", "归属 Alpha-ops", text="Alpha-ops", extra="Alpha-ops")
_add("子项目仅出现独有后缀", "归属 Alpha-ops", text="看一下 ops", extra="Alpha-ops")
_add("两个正文项目名权重相同", _ASK, text="对比 Alpha 和 Bravo")
_add("仅大小写有别的项目名需消歧", _ASK, text="检查 alpha", extra="ALPHA")
_add("正文点名压过视觉和 OCR 共识", "归属 星桥", text="在星桥检查", vote=(B, 0.94), ocr="Bravo")
_add("正文点名与历史聚焦指向不同项目", "归属 Alpha", text="检查 Alpha", history=((B, 4),), focus=C)

# Paths, file ownership and metadata.
_add("工作区根目录引用", "归属 Bravo", paths=("marble",))
_add("工作区嵌套文件引用", "归属 Alpha", paths=("sundial/src/dial.py",))
_add("仓库名相似的相邻目录无归属", _ASK, paths=("sundial-archive",))
_add("路径先回退再进入另一仓库", "归属 Bravo", paths=("sundial/../marble/ui",))
_add("不同项目路径同时被引用", _ASK, paths=("sundial", "marble"))
_add("正文只含仓库目录别名", "归属 Alpha", text="检查 sundial")
_add("不同目录下同名文件仅提供文件名", _ASK, text="修改 sidebar.ts")
_add("同名文件补充相对目录", "归属 Bravo", text="检查 ui/sidebar.ts")
_add("通用入口文件不代表项目", _ASK, text="看一下 main.py")
_add("唯一源码文件使用大小写变体", "归属 Alpha", text="更新 DIAL.PY")
_add("附件名含明确项目标识", "归属 Bravo", image="Bravo.png")
_add("附件使用通用截图名", _ASK, image="screenshot.png")

# Numeric edges and non-numeric confidence shapes from structured output.
for description, confidence, expected in [
    ("零概率", 0, _ASK), ("刚低于旧入口", 0.549, _ASK),
    ("刚高于旧入口", 0.551, _ASK), ("阈值下方不可四舍五入", 0.7499, _ASK),
    ("恰好达到强证据阈值", 0.75, "归属 星桥"), ("数值字符串", "0.80", "归属 星桥"),
    ("合法上界", 1, "归属 星桥"), ("非法负数", -0.1, _ASK),
    ("非法百分比", 96, _ASK), ("缺失置信度", None, _ASK),
    ("布尔值不能等同满分", True, _ASK), ("非法非数", "NaN", _ASK),
]:
    _add("视觉置信度" + description, expected, vote=(C, confidence))

# Invalid or ungrounded vision, plus OCR-only fallback.
_add("视觉项目仅提供可辨识的名称", "归属 Bravo", vote=(" BRAVO ", 0.88))
_add("视觉明确选择个人事务", "归属 个人工作", vote=("个人工作", 0.90))
_add("视觉返回已删除的项目 ID", _ASK, vote=("gone", 0.95))
_add("视觉项目名有多个大小写等价项", _ASK, vote=("Alpha", 0.99), extra="ALPHA")
_add("无图附件不能声称已识图", _ASK, vote=(A, 0.99), image="text")
_add("不存在的上传记录不能提供视觉依据", _ASK, vote=(A, 0.99), image="missing")
_add("纯文本请求伪造视觉建议", _ASK, vote=(B, 0.99), image="")
_add("图片只有通用导航和营销词", _ASK, ocr="Contact Login Help Products Pricing Free Trial")
_add("OCR 中有中日韩文本和明确英文项目", "归属 Bravo", ocr="翻訳 설정\nBravo · 首页")
_add("OCR 命中项目专有相对路径", "归属 Alpha", ocr="Error src/dial.py:218")
_add("OCR 公共有歧义的源码文件名", _ASK, ocr="sidebar.ts")
_add("视觉返回未知名称但 OCR 明确", "归属 星桥", vote=("不存在", 0.99), ocr="星桥")

# Strong disagreement must not be silently broken by score, recency or focus.
_add("视觉强信号与中文 OCR 相反", _ASK, vote=(A, 0.99), ocr="星桥")
_add("冲突时焦点卡支持 OCR", _ASK, vote=(A, 0.99), ocr="Bravo", focus=B)
_add("冲突时焦点卡支持视觉", _ASK, vote=(A, 0.99), ocr="Bravo", focus=A)
_add("冲突时会话历史支持视觉", _ASK, vote=(A, 0.99), ocr="Bravo", history=((A, 9),))
_add("冲突时项目专用文件支持 OCR", _ASK, vote=(B, 0.88), ocr="src/dial.py")
_add("冲突时仓库别名支持 OCR", _ASK, vote=(C, 0.81), ocr="marble")
_add("多项目 OCR 与第三项目视觉冲突", _ASK, vote=(C, 0.94), ocr="Alpha Bravo")
_add("视觉在两个 OCR 项目间消歧", "归属 Alpha", vote=(A, 0.83), ocr="Alpha Bravo")
_add("OCR 和视觉同时命中同一中文项目", "归属 星桥", vote=(C, 0.92), ocr="星桥")
_add("弱视觉与独立 OCR 同向", "归属 Alpha", vote=(A, 0.48), ocr="Alpha")
_add("弱视觉不能覆盖独立 OCR", "归属 Bravo", vote=(C, 0.60), ocr="Bravo")
_add("强视觉覆盖无硬依据的聚焦卡", "归属 星桥", vote=(C, 0.91), focus=A)

# Only a relevant, unexpired same-thread suggestion can be surfaced.
_add("同会话最近项目只作建议", "待澄清 / 建议 Bravo", history=((B, 3),))
_add("不同会话的历史不参与建议", _ASK, history=((A, 20),), thread="other")
_add("过期会话历史不参与建议", _ASK, history=((C, 3700),))
_add("连续两次派单优先最近一条", "待澄清 / 建议 星桥", history=((C, 6), (A, 76)))
_add("失效项目历史不产生建议", _ASK, history=(("gone", 3),))
_add("个人工作历史不等于已选工作线", _ASK, history=(("personal", 5),))
_add("非指代的普通问题不沿用会话", _ASK, history=((B, 6),), text="周末去哪里旅行")
_add("新截图视觉与历史不同", "归属 星桥", history=((B, 6),), vote=(C, 0.9))
_add("空白截图和最近项目只作建议", "待澄清 / 建议 Alpha", history=((A, 5),), ocr="", text="")
_add("低置信视觉不覆盖最近项目建议", "待澄清 / 建议 Bravo", history=((B, 6),), vote=(C, 0.6))
_add("正文文件名比会话历史优先", "归属 Bravo", history=((A, 7),), text="更新 ui/color.ts")
_add("新截图多项目歧义不由旧历史打破", _ASK, history=((B, 4),), ocr="Alpha 星桥")

# Reassignment learning, deletion, editing and independent project profiles.
_add("保留部分关键词召回改派", "归属 Bravo", text="星空巡航模式", learned="save")
_add("删除改派后同一主题不再召回", _ASK, text=_TOPIC, learned="delete")
_add("纠偏目标改到第三工作线", "归属 星桥", text=_TOPIC, learned="edit")
_add("改派依据只在图片里出现", "归属 Bravo", ocr=_TOPIC, learned="save")
_add("纠偏规则不污染陌生话题", _ASK, text="开学报到材料", learned="save")
_add("弱视觉不覆盖已学主题", "归属 Bravo", text=_TOPIC, vote=(A, 0.56), learned="save")
_add("改派记录与历史指代冲突", "归属 Bravo", text="这里的" + _TOPIC, history=((A, 4),), learned="save")
_add("已编辑纠偏不覆盖用户点名", "归属 Alpha", text="Alpha " + _TOPIC, learned="edit")
_add("项目说明命中多个领域词", "归属 Alpha", text="磨砂玻璃 明暗主题")
_add("截图识别另一个项目的领域词", "归属 Bravo", ocr="流水账簿 汇率结算")
_add("目标描述提供独立领域线索", "归属 星桥", text="极地观测 气象预警")
_add("目标线索不覆盖明确项目名", "归属 Bravo", text="按照 Bravo 检查极地观测 气象预警")

# Case-insensitive names need explicit disambiguation even with a recent or focused project.
_add("同名 OCR 与当前聚焦不能替用户做决定", _ASK, ocr="ALPHA", extra="ALPHA", focus=A)
_add("同名项目可以通过唯一 ID 指定", "归属 Alpha", text="检查 alpha 项目 la0", extra="ALPHA")
_add("手选区分同名项目而历史指向其他工作线", "锁定 ALPHA", lock="extra", extra="ALPHA", history=((A, 7),))
