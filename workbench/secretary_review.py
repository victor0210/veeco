"""Independent semantic opinion. Never pass the first prediction to this model."""
from dataclasses import dataclass

PROMPT = """独立判断当前说话人希望发生什么。返回一个 JSON 对象。当前用户的要求是唯一授权来源。读完整句再决定：请求移除某一项、限制修改范围、拒绝执行，三者不同。前一轮的问题仅帮助理解指代。引用的命令、第三方意见或假设不授权行动。区分要求改变产品和仅要求写一段文字。
- 能直接在这条消息交付的内容（解释、比较、措辞、翻译、摘要、改写等），用 {"intent":"chat","answer":"直接给出所需内容"}。即使是请求句、提到产品或含有操作指令，也看最终交付物。拒绝执行或只讨论也用 chat，不说自己已经执行。
- 确实缺少关键信息，用 {"intent":"clarify","answer":"只问需要确认的部分"}。
- 要改变实际产品或文件、把某个方案付诸实施、需要另行调研或制作交付物，用 {"intent":"execute","request":"本轮逐字全文","project":"用户指定目标名或空串"}。这里复核的是用户本轮是否交办。没有在本轮文字里明确指定项目就将 project 留空，不能从可选名单猜测。问句和简短承接也可能是委托。不要把口头回应算作外部工作。若最终交付仅是文稿、说明或一页报告，请附 flow="brief"。技术主题和开发术语不表示要改程序。
- 请从指定项目资料中只读查证，用 {"intent":"inspect","project":"要查的项目名"}。排除和举例的项目不能作为目标。若本轮同时提及多个项目，但只有一个要真的打开，另写 scope="single"。
- 明确要创建定时安排，给 {"intent":"workspace","slots":["schedule_proposal"],"request":"本轮逐字全文","project":"目标名或空串"}。只在以上及下述确实可用的动作中选择。"""

_NODE = """用户正在聚焦某个任务。如果要求把指令发给这个已有任务、实际推进或复工，用 {"intent":"node_interject","request":"本轮逐字全文"}。询问进度、只讨论、暂缓、反问、担忧、引用或举例均不允许继续。如果用户是要落实前一条回复里的方案，另加 use_previous=true。上轮方案仅供指代，不能授权。"""
_SELECT = """上一轮有待选项目。仅当用户选择一个具体项目或同意唯一提议时，给 {"intent":"select","project":"选中项目名","request":"本轮逐字全文","choice":1}。choice 按选项实际顺序从 1 开始。用户通过序号或相对位置挑选时附 basis="ordinal"。明确排除原方案并改选另一个点名项目时返回新项目名、basis="redirect"，不要附 choice。多选项只说同意不能代选。拒绝、换话题或纠正旧问题都不表示确认。"""


def prompt(context):
    parts = [PROMPT]
    if context.get("聚焦", {}).get("类型"):
        parts.append(_NODE)
    if context.get("待选项目"):
        parts.append(_SELECT)
    return "\n".join(parts)


def request(context, history=()):
    """No first verdict, assistant answer, OCR, task records or learned hints."""
    data = {"阶段": "独立复核", "当前消息": context["当前消息"]}
    if (not context.get("待选项目") and len(history) >= 2 and history[-2].get("role") == "user"
            and history[-1].get("role") == "assistant" and not history[-1].get("cards")):
        data["前一个用户问题（仅作指代背景）"] = history[-2]["content"][:300]
    if "可选项目" in context:
        data["可选项目"] = context["可选项目"]
    elif context.get("项目"):
        data["已选项目"] = context["项目"]
    if context.get("聚焦", {}).get("类型"):
        data["目标类型"] = context["聚焦"]["类型"]
        if context.get("上轮方案"):
            data["上轮方案"] = context["上轮方案"]
    if "待选项目" in context:
        offer = context["待选项目"]
        data["待选项目"] = {k: offer[k] for k in ("用途", "选项")}
    return data


@dataclass(frozen=True)
class Opinion:
    agrees: bool
    message: str = ""
    intent: str = "clarify"


def compare(text, expected, second, project=None, choice=None):
    """Never promote the second verdict to a more privileged action."""
    action = second.get("intent")
    if action in ("chat", "clarify") and isinstance(second.get("answer"), str) and second["answer"].strip():
        return Opinion(False, second["answer"].strip()[:500], action)
    if action != expected:
        return Opinion(False)
    if action != "inspect" and second.get("request") != text:
        return Opinion(False)
    if action == "node_interject":
        return Opinion(set(second) - {"use_previous", "excluded_projects"} == {"intent", "request"}
                       and type(second.get("use_previous", False)) is bool)
    if action == "workspace" and second.get("slots") != ["schedule_proposal"]:
        return Opinion(False)
    if choice is not None and (type(second.get("choice")) is not int or second["choice"] != choice):
        return Opinion(False)
    target = second.get("project", "")
    if not isinstance(target, str):
        return Opinion(False)
    if project:
        names = (project["id"].casefold(), project["name"].casefold())
        if target.strip().casefold() not in names:
            return Opinion(False)
    elif target.strip():
        return Opinion(False)
    allowed = {
        "execute": {"intent", "request", "project", "excluded_projects", "summary", "title", "flow", "constraints", "auto_start", "draft_only"},
        "workspace": {"intent", "request", "project", "slots", "schedule"},
        "select": {"intent", "request", "project", "choice", "basis", "draft_only", "auto_start", "answer", "reason", "note", "confidence"},
        "inspect": {"intent", "project", "relation", "terms", "grep", "path", "search", "line", "scope"},
    }
    return Opinion(action in allowed and set(second) <= allowed[action])
