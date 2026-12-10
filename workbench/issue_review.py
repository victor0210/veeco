"""Source-independent, conservative matching of statements to individual requests."""
from __future__ import annotations

import datetime as dt
import re

_REQUEST = re.compile(r"[?？]|是否|需要|请帮|麻烦|请问|能否|帮忙|能不能|要重新|怎么|打不开|仍然|还是.{0,6}(?:失败|不行|报错)")
_BOUNDARY = re.compile(r"(?<=[？?。；;！!])\s*|\n+|[，,、]\s*(?=(?:另外|还有|其次|以及))")
_RESULT = re.compile(r"已(?:经)?(?:排查并修复|测过|测试通过|修复|完成|发出|交付|提交|上线|处理完)|测过了|测试通过|恢复正常|结果正常|验证通过|已解决|\b(?:fixed|resolved|delivered)\b", re.I)
_UNCERTAIN = re.compile(r"[?？]|还没|尚未|没有|未完成|没(?:有)?测|不确定|还需|仍然|可能|如果|是否|但是|不过|失败|不通过|不正常|异常|还在|据说|应该|尚待|并非|并未|未通过|不代表|并不|不等于|不能|不算|未能|没有|没能|别以为|一旦|待会|打算|计划|准备|预计|待验证|还要|但|尚有|有误|有问题|还要|假设|以为|未解决|没解决|未修复|not |never |not yet", re.I)
_ACK = re.compile(r"^(收到|好的?|嗯+|行|知道了|了解|稍等|我看[看下]|我看一下|稍后回复|晚点回|我去核实|ok|got it|thanks|[，,。.!！\s])+$", re.I)
_WHEN = re.compile(r"今天|明天|后天|(?:下周|本周|周|星期)[一二三四五六日天]|稍后|晚点|回头|稍晚|下次")
_PROMISE = re.compile(r"我会|我将|我来|届时|再给|给你|发你|提供|提交|发方案|交付|回复|处理|确认|安排|跟进|修复|完成|给出")
_GENERIC = re.compile(r"请问|麻烦|帮忙|需要|是否|一下|怎么|可以|确认|收到|测试|结果|正常|方案|完成|问题|看看|还是|处理|已经|帮我|今天|明天")


def is_request(text):
    return bool(_REQUEST.search(text))


def is_actionable_short(text):
    return is_request(text) and len(terms(text)) > 0 and text.strip() not in ("收到吗？", "还在吗？")


def split_requests(text):
    chunks = [part.strip() for part in _BOUNDARY.split(text) if part.strip()]
    clauses = []
    for chunk in chunks:
        # Split at a comma only when another named subject introduces its own
        # request. Keep qualifications such as “如果失败，需要重新设计” intact.
        start = 0
        for comma in re.finditer(r"[，,]", chunk):
            left = chunk[start:comma.start()]
            right = re.split(r"[，,]", chunk[comma.end():], maxsplit=1)[0].strip()
            marker = _REQUEST.search(right)
            subject = right[:marker.start()].strip() if marker else ""
            left_marker = _REQUEST.search(left)
            if (left_marker and terms(left[:left_marker.start()])
                    and marker and marker.group() not in ("?", "？")
                    and terms(subject) and not terms(subject) & terms(left)
                    and not re.search(r"如果|假如|要是|取决于|前提是|(?:的话|时)$", left.strip())
                    and not re.match(r"如果|假如|要是|否则|这样|然后|那就|届时|失败|通过后|完成后", subject)):
                clauses.append(left.strip())
                start = comma.end()
        clauses.append(chunk[start:].strip())
    chunks = clauses
    if sum(bool(_REQUEST.search(part)) for part in chunks) < 2:
        return [text]
    parts = []
    for chunk in chunks:
        if parts and (not _REQUEST.search(chunk) or not _REQUEST.search(parts[-1])):
            parts[-1] += " " + chunk
        else:
            parts.append(chunk)
    return parts


def terms(text):
    text = _GENERIC.sub(" ", text.lower())
    words = set(re.findall(r"[a-z][a-z0-9_.-]{1,}", text))
    for fragment in re.findall(r"[\u3400-\u9fff]{2,}", text):
        words.update(fragment[i:i + 2] for i in range(len(fragment) - 1))
    return words


def match_issue(candidates, text, parent="", thread=""):
    """Return a unique grounded target, or candidates requiring clarification."""
    if parent:
        pool = [it for it in candidates if parent in it["source_msg_ids"] or
                any(e.get("id") == parent and e.get("source") != "local_context"
                    for e in it["self_review"].get("evidence", []))]
        if len(pool) <= 1:
            return (pool[0] if pool else None), []
    elif thread:
        pool = [it for it in candidates if it["thread_key"] == thread or thread in it["source_msg_ids"]]
        if len(pool) == 1:
            return pool[0], []
    else:
        pool = candidates
    query_terms = terms(text)
    matches = [it for it in pool if query_terms & terms(it["source_excerpt"])]
    if len(matches) == 1:
        return matches[0], []
    return None, matches or pool


_OPEN_SIGNAL = re.compile(
    r"[?？]|(?:吗|么|对吧|是吧)[。！!\s]*$|不对|不行|打不开|进不去|有错|"
    r"待|尚需|还剩|还差|未(?:测|验|交付|上线)|先别|(?:等|待).{0,12}(?:后|再)|"
    r"已确认(?:要|需要|将)|只(?:是|完成)|只测了"
)


def requires_more_context(text):
    """Explicit uncertainty or unfinished work blocks automatic completion."""
    return bool(_OPEN_SIGNAL.search(text) or _UNCERTAIN.search(text) or retracts_result(text))


def retracts_result(text):
    """A later, explicitly negative correction can invalidate a recorded answer."""
    if re.search(r"[？?]|(?:吗|么)[。！!\s]*$", text):
        return False
    return bool(re.search(r"更正|纠正|说错了|搞错了|看错了|收回刚才", text)
                and re.search(r"还没|尚未|其实没|并未|没有(?:测|做|修|完成)|未通过|不通过|"
                              r"不对|有误|失败|仍然|还是(?:没|不|打不开)", text))


def review_statement(text, request=""):
    text = text.strip()
    receipt = re.fullmatch(r"[^，。；？！!?]{0,40}(?:已确认收到|已收到|收到了)[。！!\s]*", text)
    if not requires_more_context(text) and (_ACK.fullmatch(text) or receipt):
        return "acknowledged"
    when = _WHEN.search(text)
    if when and _PROMISE.search(text[when.end():]) and not requires_more_context(text) and not _RESULT.search(text[when.end():]):
        return "promised"
    if requires_more_context(text):
        return "needs_context"
    # Open questions about a value, cause or choice need a semantic answer.
    # A progress phrase alone does not supply the requested fact.
    if re.search(r"几点|哪天|何时|什么时候|多久|多少|为什么|什么原因|哪[个种]|怎么选", request):
        return "needs_context"
    # A test result does not deliver a requested report or design. Keep
    # intermediate milestones open for semantic review against the request.
    if re.search(r"(?:提供|提交|给我|发我|交付|输出|重新设计|重做)", request) and not re.search(
            r"已(?:经)?(?:发[给出你]|交付|提交|完成|重做|重新设计)|(?:发给你|做好|改好)了", text):
        return "needs_context"
    if _RESULT.search(text) and not re.search(r"明天|后天|下周|我会|我将|等到", text):
        return "resolved"
    return "needs_context"


def followup_time(text, timestamp):
    """First review on the promised local calendar day, or zero if unspecified."""
    match = _WHEN.search(text)
    if not match:
        return 0
    word = match.group()
    day = dt.datetime.fromtimestamp(timestamp).date()
    if word in ("今天", "明天", "后天"):
        delta = ("今天", "明天", "后天").index(word)
    elif word[-1] in "一二三四五六日天":
        weekday = min(6, "一二三四五六日天".index(word[-1]))
        delta = weekday - day.weekday()
        delta = delta + 7 if word.startswith("下周") else delta % 7
    else:
        return 0
    due = dt.datetime.combine(day + dt.timedelta(days=delta), dt.time(18))
    return max(int(due.timestamp()), timestamp)


def snapshot(source, message_id, text, timestamp, collected):
    return {"source": source, "id": message_id, "text": text[:2000], "ts": timestamp, "collected_at": collected}


def is_continuation(text):
    """Only join a new unquoted request when it explicitly refers back."""
    return bool(re.search(r"还是(?:没|不|会|报错|打不开|进不去)|仍然|依然|又出现|仍旧|补充一句|刚才说的", text))


def reply_decision(candidates, text, *, parent="", thread="", direct=False, timestamp=0):
    """Return state and its targets. Ambiguity is never a completion signal."""
    state = review_statement(text)
    target, others = match_issue(candidates, text, parent, thread)
    if target:
        return review_statement(text, target["source_excerpt"]), [target]
    if not others or (not parent and not thread and not direct):
        return "", []
    if not parent and not thread and not any(terms(text) & terms(i["source_excerpt"]) for i in others):
        subjectless_result = re.fullmatch(
            r"(?:已(?:经)?(?:排查并)?(?:修复|完成|解决|处理完)(?:发版)?(?:[，,]现在恢复正常了)?|测过了|测试通过)[。.!！ ]*", text)
        subjectless_promise = re.fullmatch(
            r"(?:我)?(?:今天|明天|后天|(?:下周|本周|周|星期)[一二三四五六日天])(?:再)?(?:给你|发你)(?:答复|方案|结果)[。.!！ ]*", text)
        if state != "acknowledged" and not (subjectless_result or subjectless_promise):
            return "", []
        recent = []
        for item in others:
            evidence = item["self_review"].get("evidence") or []
            last_time = max((e.get("ts", 0) for e in evidence if e.get("source") == "peer"), default=0)
            if last_time and 0 <= timestamp - last_time <= 180:
                recent.append(item)
        if not recent:
            return "", []
        # Recency can connect a subjectless answer to a single request. It
        # cannot distinguish a new request from an older, still-open one.
        recent_ids = {item["id"] for item in recent}
        possible = [item for item in others if item.get("status", "pending") == "pending" or item["id"] in recent_ids]
        if len(possible) == 1:
            return review_statement(text, possible[0]["source_excerpt"]), possible
        if state == "acknowledged":
            return "", []
        others = possible
    return "ambiguous", others


def review_message(candidates, text, *, selected=None, **scope):
    """Evaluate independently grounded clauses, retaining qualifiers with their subject."""
    parent, thread = scope.get("parent", ""), scope.get("thread", "")
    anchor = selected
    if anchor is None and (parent or thread):
        anchor, _ = match_issue(candidates, "", parent, thread)
    clauses = [part.strip() for part in re.split(r"[；;，,\n]+|(?<=[。！？!?])\s*", text) if part.strip()]
    if len(clauses) > 1:
        # Keep subordinate clauses (e.g. “结果正常”) with the closest preceding
        # explicit subject. The original punctuation remains available as evidence.
        segments = []
        start = 0
        for clause in clauses:
            offset = text.index(clause, start)
            start = offset + len(clause)
            if scope.get("direct"):
                target, _ = match_issue(candidates, clause)
            else:
                target, _ = match_issue(candidates, clause, parent, thread)
            if target and terms(clause) & terms(target["source_excerpt"]):
                if not segments or segments[-1][1]["id"] != target["id"]:
                    segments.append((offset, target))
        if anchor and segments and segments[0][0] and segments[0][1]["id"] != anchor["id"]:
            prefix = text[:segments[0][0]].strip("；;，,。.!！\n ")
            _, implicit = reply_decision([anchor], prefix, direct=True, timestamp=scope.get("timestamp", 0))
            if implicit:
                segments.insert(0, (0, anchor))
        if len(segments) > 1 and not text[:segments[0][0]].strip():
            targets = {it["id"]: it for _, it in segments}
            if anchor and anchor["id"] not in targets:
                return [("ambiguous", [anchor], text)]
            if not anchor and (parent or thread) and not all(
                    match_issue([it], "", parent, thread)[0] for it in targets.values()):
                return []
            decisions = []
            for index, (offset, target) in enumerate(segments):
                end = segments[index + 1][0] if index + 1 < len(segments) else len(text)
                statement = text[offset:end].rstrip("；;，,\n ")
                state = review_statement(statement, target["source_excerpt"])
                decisions.append((state, [target], statement))
            if len(targets) == len(segments):
                return decisions
            return [("ambiguous", list(targets.values()), text)]
    if anchor and scope.get("direct"):
        topic, _ = match_issue(candidates, text)
        if topic and topic["id"] != anchor["id"]:
            return [("ambiguous", [anchor, topic], text)]
    if selected:
        return [(review_statement(text, selected["source_excerpt"]), [selected], text)]
    state, targets = reply_decision(candidates, text, **scope)
    return [(state, targets, text)]


def apply_statement(review, text, *, state, timestamp):
    """A transition shared by native messages and explicitly selected issues."""
    labels = {
        "resolved": "这件事已有明确处理结果",
        "acknowledged": "已回应，仍待处理结果",
        "promised": "已承诺，等待到期核对进展",
        "needs_context": "还缺什么事实或决定，才能处理这件事？",
        "ambiguous": "这条回复对应哪件事，已经处理到哪一步？",
    }
    # A courtesy message after a deadline was agreed does not cancel the deadline.
    if state == "acknowledged" and review.get("issue_state") in ("promised", "due"):
        return
    review.update(issue_state=state, why_care=labels[state],
                  priority="fyi" if state in ("promised", "acknowledged", "resolved") else "action",
                  priority_score=35 if state in ("promised", "acknowledged", "resolved") else 72)
    if state == "promised":
        review["due_at"] = followup_time(text, timestamp) or timestamp + 86400
    elif state not in ("ambiguous", "needs_context"):
        review.pop("due_at", None)


def review_local_context(review, text, timestamp):
    """Private facts can inform a draft. Closing requires an explicit disposition."""
    if not review.get("legacy_group") and re.fullmatch(
        r"(?:这(?:件事|项)|本事项)?(?:已经|已)?(?:处理完毕|处理好了|办结|可以结案|标记为已处理)[。.!！ ]*", text
    ):
        apply_statement(review, text, state="resolved", timestamp=timestamp)
        review["why_care"] = "本人已确认这件事办结"
        return "resolved"
    if review.get("issue_state") not in ("promised", "due"):
        review.update(issue_state="context_added", why_care="已补充背景，请确认拟稿或后续动作",
                      priority="action", priority_score=72)
    return "pending"
