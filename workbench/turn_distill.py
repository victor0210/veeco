"""Zero-API deterministic turn distillation & central preflight decision triage.

Model-agnostic, zero external API provider dependency:
1. Strips and parses optional structured protocol blocks (`[VEECO_SUMMARY]`,
   `[VEECO_QUESTION]`) emitted by cooperating CLI agents.
2. Falls back to fast deterministic Markdown/NL heuristics when an underlying
   agent ignores formatting rules (extracts crisp headline, 2–4 key bullets,
   collapsible long-prose flag, and natural-language blocking decisions).
3. Runs a Central Preflight Gate (`evaluate_question_preflight`) across
   risk/reversibility, cost/impact, and preference-vs-implementation so low-risk
   reversible implementation questions with a clear recommended choice are
   auto-resolved without interrupting the user, while high-risk, missing-info,
   or personal-preference decisions surface clean interactive option cards.
"""
from __future__ import annotations

import json
import re
from typing import Any

SUMMARY_BLOCK_RE = re.compile(
    r"\[VEECO_SUMMARY\]([\s\S]*?)\[(?:/|\\)VEECO_SUMMARY\]",
    re.I,
)
QUESTION_BLOCK_RE = re.compile(
    r"\[VEECO_QUESTIONS?\]([\s\S]*?)\[(?:/|\\)VEECO_QUESTIONS?\]",
    re.I,
)
UNCLOSED_QUESTION_TAIL_RE = re.compile(
    r"(?:^|\n)[ \t]*\[VEECO_QUESTIONS?\][ \t]*(?:\r?\n([\s\S]+)|(\{[\s\S]+))\Z",
    re.I,
)
PEER_INQUIRY_BLOCK_RE = re.compile(
    r"\[VEECO_PEER_INQUIRY\]([\s\S]*?)\[(?:/|\\)VEECO_PEER_INQUIRY\]",
    re.I,
)
_FENCED_CODE_SPAN_RE = re.compile(
    r"(^|\n)([ \t]*(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:\n[ \t]*\3[ \t]*(?=\n|$)|$))",
)
_INLINE_CODE_SPAN_RE = re.compile(
    r"(`+)(?!`)([^`\n]+?(?:\n(?!\s*\n)[^`\n]+?)*)(?<!`)\1(?!`)",
)
_INNER_FENCE_UNWRAP_RE = re.compile(
    r"^\s*(?:`{3,}|~{3,})[a-z0-9_-]*[ \t]*\r?\n([\s\S]*?)\r?\n[ \t]*(?:`{3,}|~{3,})\s*$",
    re.I,
)

# Thresholds for collapsing long completed replies into conclusion-first summary cards
DISTILL_SCHEMA_VERSION = 5
COLLAPSE_MIN_PROSE_CHARS = 480
COLLAPSE_ALT_LINES = 14
COLLAPSE_ALT_MIN_CHARS = 320
COLLAPSE_TOTAL_CHARS = 1200
MAX_PREFLIGHT_AUTO_RESOLVES = 2

# Generous readability caps (never chop mid-word/mid-sentence abruptly)
HEADLINE_MAX_CHARS = 320
BULLET_MAX_CHARS = 280
STEP_TITLE_MAX_CHARS = 96
STEP_DETAIL_MAX_CHARS = 180
OPTION_LABEL_MAX_CHARS = 80
OPTION_DETAIL_MAX_CHARS = 140

_META_SECTION_RE = re.compile(
    r"^(?:#{1,4}\s*|\*{2}\s*)(?:查询参数(?:与来源)?|依据与待验证事项|依据与备注|依据与说明|"
    r"参考依据|核查依据|数据来源|数据源|待验证事项|待核实事项|执行说明|校验说明|验证过程|附录|References|Notes)"
    r"(?:\s*[：:*]*)$",
    re.I,
)

_EVIDENCE_SUBHEAD_RE = re.compile(
    r"^(?:#{1,5}\s*|\*{2}\s*)(?:核查依据|参考依据|依据|数据来源|数据源|查询参数|仓库确认|References|Sources?)(?:[（(][^）)]*[）)])?(?:\s*[：:*]*)$",
    re.I,
)

_TODO_SECTION_RE = re.compile(
    r"(?:下一步|接下来|待办|行动清单|行动项|待你(?:自测|确认|审批|拍板|处理|操作|提供)|"
    r"先修|先处理|前置(?:条件|检查|步骤)|操作步骤|执行步骤|后续(?:操作|步骤|切入点|推进)|"
    r"TODO|Next\s+Steps?|Action\s+Items?)",
    re.I,
)

_NON_TODO_HEADING_RE = re.compile(
    r"(?:怎么生效|如何生效|生效方式|生效机制|为什么|为何|是什么意思|啥意思|发生了什么|原理|原因|根因|背景|回顾)",
    re.I,
)

# High-precision filters to drop silly/housekeeping/meta-filler TODO items
_TRIVIAL_STEP_RE = re.compile(
    r"(?:"
    r"(?:按\s*[⌘cmdctrl]+\s*r|硬?刷新(?:页面|原会话|工作台|浏览器|当前页|查看)|重新加载页面)"
    r"|(?:验收(?:视觉|样式|效果|UI)|核对(?:顶栏|卡片|字号|样式|玻璃质感|原会话的新版))"
    r"|launchctl\s+kickstart\b[^\n]{0,60}local\.apliot\.server"
    r"|(?:重载|重启)(?:本地)?(?:服务|守护进程|后端)(?:以加载|启用|生效|让历史|使\s*[0-9a-f]{6,})"
    r"|^(?:查看|核对)(?:截图|产物|对比图|原文|效果)"
    r"|^(?:反馈(?:微调)?意见|反馈调整|告知微调|继续微调|如有(?:问题|需要).*?(?:告知|告诉我|联系))$"
    r"|(?:无需(?:任何|手动|手点|额外)?操作|什么都不用(?:操作|做|点)|不用做任何操作)"
    r"|(?:(?:若要|如需|如果想|若想)在?(?:真机|手机|iPhone|iPad|模拟器|桌面|浏览器)[^。\n]{0,40}(?:查看|预览|体验)[^。\n]{0,60}即可)"
    r"|(?:不跑真机包时[^。\n]{0,48}已自动生效)"
    r")",
    re.I,
)

_TRIVIAL_STEP_ACTION_RE = re.compile(
    r"(?:"
    r"^(?:反馈(?:微调)?意见|反馈调整|帮我(?:重载|重启)(?:服务)?)$"
    r"|(?:刷新看了|看过新版).{0,24}(?:微调|调整)"
    r")",
    re.I,
)

_TRIVIAL_OPTION_RE = re.compile(
    r"(?:"
    r"(?:保持当前|保持现状|维持现状|维持当前|满意(?:保持|即可)|无需(?:调整|修改)|就这样(?:吧|即可)?)"
    r"|^(?:字号或布局再微调|样式再微调|继续微调|反馈(?:微调)?意见|反馈调整|微调(?:样式|字号|布局))$"
    r")",
    re.I,
)

_PROSE_FRAG_STEP_RE = re.compile(
    r"^(?:如你说的|如果你说的|若你说的|如果你只是|如你只是|注[：:]|说明[：:])",
    re.I,
)

_STEP_HEADING_RE = re.compile(
    r"^#{2,5}\s*(?:第\s*[0-9一二三四五六七八九十]+\s*步|Step\s*\d+|阶段\s*\d+|步骤\s*\d+)\s*[：:.、\-—]?\s*(.+)$",
    re.I,
)

_CHECKBOX_LINE_RE = re.compile(r"^\s*[-*•]\s+\[(?P<mark>[ xX✓✔])\]\s+(?P<body>.+)$")

_INLINE_CHOICE_CUE_RE = re.compile(
    r"(?:二选一|三选一|两种方案|三种方案|可选方案|方案选择|方案对比|采用哪种|选哪种|二选一即可|以下两种|以下方案)",
    re.I,
)

_CONCLUSION_LINE_RE = re.compile(
    r"^[-*•\s#]*(?:\*{1,2})?(?:一句话结论|核心结论|最终结论|整体结论|结论|总结|摘要|TL;DR|Summary)(?:\*{1,2})?\s*[：:]\s*(?:\*{1,2})?(.+)$",
    re.I,
)

# Preflight triage patterns (risk / missing-info / personal-preference / implementation)
_COMMERCIAL_TOPIC_RE = re.compile(r"付费|账单|订阅|计费|billing", re.I)
_HIGH_RISK_RE = re.compile(
    r"(?:"
    r"删库|删表|清空数据|清空目录|不可逆|生产环境|生产配置|正式上线|上线发布|对外发布|群发|发邮件|外发|对外发送|"
    r"推送(?:远端|远程|到\s*master|生产)|强推|force\s*push|git\s+push|drop\s+table|truncate|rm\s+-rf|reset\s+--hard|"
    rf"{_COMMERCIAL_TOPIC_RE.pattern}|扣费|充值|付款|支付|下单|购买|产生费用|payment|purchase|"
    r"修改密码|改密码|更换\s*(?:token|密钥|api\s*key)|覆盖密钥|覆盖现有|删除文件|彻底删除|迁移生产|数据库迁移|改数据库"
    r")",
    re.I,
)

_MISSING_INFO_RE = re.compile(
    r"(?:"
    r"(?:请提供|发我|告诉我|请发).*?(?:密钥|key|token|密码|账号|路径|链接|地址|邮箱|手机号|参数|凭据|配置|域名|ip|端口|控制台|截图|供应商)|"
    r"缺[少失].*?(?:密钥|key|token|密码|账号|路径|参数|凭据|信息|权限|ip|端口|域名)|"
    r"需要你(?:登录|扫码|输入验证码|完成验证|授权|提供)|"
    r"(?:公网\s*ip|域名|端口|哪家供应商|控制台入口).*?(?:是什么|多少|哪家|哪个)|"
    r"扫码|验证码|2fa|二步验证|双因素|captcha|人机验证|"
    r"请补充.*?(?:背景|目标|要求|范围|账号|参数)|"
    r"missing\s+(?:api\s*key|token|credentials?|secret|password)"
    r")",
    re.I,
)

_PREFERENCE_RE = re.compile(
    r"(?:"
    r"风格|配色|色调|主题|皮肤|审美|视觉|版式|布局风格|动效风格|"
    r"文案语气|口吻|语气|人设|品牌调性|措辞|称呼|"
    r"导出格式|输出格式|报表格式|文件格式|选哪种格式|什么格式|"
    r"个人偏好|主观|你更喜欢|偏好|偏向哪种|喜欢哪种|产品方向|定位|命名偏好|起名|品牌名|"
    r"(?:选|导出|输出).{0,8}(?:csv|json|markdown|pdf|excel|xlsx|docx|html)|"
    r"\b(?:visual\s+style|color\s+palette|tone\s+of\s+voice|export\s+format|preference)\b"
    r")",
    re.I,
)

_IMPLEMENTATION_RE = re.compile(
    r"(?:"
    r"实现方式|实现方案|实现细节|技术方案|架构方案|落地范围|默认策略|方案选型|选型|"
    r"代码结构|模块拆分|组件拆分|文件拆分|目录结构|存储位置|存储方案|缓存策略|降级策略|兼容策略|"
    r"解析方式|正则表达式|重构方式|封装方式|接口字段|字段设计|状态机|轮询|单测策略|测试方案|"
    r"如何实现|怎么实现|采用哪种实现|是否采用|要不要同时|直接按推荐|按最佳实践|"
    r"\b(?:implementation|architecture|refactor|caching|fallback|schema|storage|module|strategy)\b"
    r")",
    re.I,
)

# Natural-language decision detection (high precision — only when agent pauses to ask user)
_NL_DECISION_CUE_RE = re.compile(
    r"(?:"
    r"请(?:快速)?(?:拍板|确认|选择|决定)|"
    r"需要你(?:快速)?(?:确认|拍板|决定|选择)|"
    r"待你(?:确认|拍板|决定)|"
    r"回复(?:编号|选项|字母|数字).{0,12}(?:即可|开干|继续|开始)|"
    r"请告诉我.{0,18}(?:选哪|哪个方案|哪种|偏好|如何处理)|"
    r"先确认一下.{0,12}(?:再|后)|"
    r"请你选择|由你拍板|等你(?:确认|拍板)"
    r")",
    re.I,
)

_COMPLETED_DELIVERY_RE = re.compile(
    r"(?:已完成(?:修改|实现|修复|开发|重构|迁移)|全部通过|测试通过|验证通过|已提交\s*commit|已生成|已修复并验证)",
    re.I,
)

_EXPLICIT_HOLD_RE = re.compile(
    r"(?:尚未修改|暂未修改|未修改代码|拍板后(?:开干|开始|执行)|确认后(?:再|开干|执行)|先暂停|等你(?:确认|拍板|回复)|方案对齐)",
    re.I,
)

_OPTION_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s+|\d+[.、)]\s+)"
    r"(?:\*{1,2})?"
    r"(?:(?P<tag>(?:方案|选项)\s*[A-F1-4一二三四]|[A-F1-4])(?![A-Za-z0-9_])"
    r"(?:\s*[（(]\s*(?P<rec1>推荐|默认|建议|recommended)\s*[)）]\s*[：:.、)）·—–\-\s]*|\s*[：:.、)）·—–\-]\s*|\s+))?"
    r"(?P<body>.+)$",
    re.I,
)

_REC_MARKER_RE = re.compile(r"(?:[（(\[]\s*(?:推荐|默认|建议|recommended)\s*[)）\]]|推荐选|默认推荐)", re.I)


def strip_md_inline(text: str) -> str:
    """Remove common inline Markdown syntax while keeping readable text."""
    s = str(text or "")
    s = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = s.replace("**", "")
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"~~([^~]+)~~", r"\1", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def _mask_markdown_code_spans(text: str) -> str:
    """Replace fenced code blocks and inline backtick spans with equal-length spaces (preserving `\\n`).

    Guarantees 1:1 character offsets with `text` so protocol tag regexes never match
    documentation examples inside `` `...` `` or ```` ```...``` ````, while inner
    backticks/fences inside a genuine `[VEECO_QUESTION]...[/VEECO_QUESTION]` remain
    recoverable by slicing `text[start:end]`.
    """
    if not text or ("`" not in text and "~" not in text):
        return text
    masked = _FENCED_CODE_SPAN_RE.sub(
        lambda m: m.group(1) + re.sub(r"[^\n]", " ", m.group(2)),
        text,
    )
    if "`" in masked:
        masked = _INLINE_CODE_SPAN_RE.sub(
            lambda m: re.sub(r"[^\n]", " ", m.group(0)),
            masked,
        )
    return masked


def _is_placeholder_protocol_body(inner: str) -> bool:
    s = str(inner or "").strip()
    if not s:
        return True
    if re.fullmatch(r"[.。…\s\-_*]+", s):
        return True
    if re.fullmatch(r"<[^>\n]{1,40}>", s):
        return True
    return False


def _looks_like_real_question_block(src: str, block_start: int, inner_raw: str) -> bool:
    s = str(inner_raw or "").strip()
    if _is_placeholder_protocol_body(s):
        return False
    unwrapped = _INNER_FENCE_UNWRAP_RE.sub(r"\1", s).strip()
    if unwrapped.startswith(("{", "[")):
        return True
    # Standalone multi-line or line-leading `[VEECO_QUESTION]` block
    at_line_start = block_start == 0 or src[block_start - 1] == "\n" or not src[:block_start].splitlines()[-1].strip()
    if ("\n" in inner_raw or at_line_start) and len(unwrapped) >= 4:
        return True
    # Inline non-JSON `[VEECO_QUESTION]...?[/VEECO_QUESTION]` must clearly ask a question (not e.g. "修复 [VEECO_QUESTION] 到 [/VEECO_QUESTION]")
    if len(unwrapped) >= 6 and re.search(r"[?？]|(?:请|哪|什么|是否|确认|选择|提供|补充|发我|告诉我)", unwrapped):
        return True
    return False


def find_protocol_block_spans(text: str, tag: str | None = None) -> list[tuple[str, int, int, int, int]]:
    """Find genuine protocol tag spans `(tag_name, block_start, block_end, inner_start, inner_end)` outside code spans."""
    src = str(text or "")
    if not src or "[veeco_" not in src.lower():
        return []
    masked = _mask_markdown_code_spans(src)
    if "[veeco_" not in masked.lower():
        return []
    want = str(tag or "").strip().upper()
    spans: list[tuple[str, int, int, int, int]] = []
    specs = (
        ("SUMMARY", SUMMARY_BLOCK_RE),
        ("QUESTION", QUESTION_BLOCK_RE),
        ("PEER_INQUIRY", PEER_INQUIRY_BLOCK_RE),
    )
    for name, pattern in specs:
        if want and want != name:
            continue
        for m in pattern.finditer(masked):
            b_start, b_end = m.start(), m.end()
            i_start, i_end = m.start(1), m.end(1)
            inner_orig = src[i_start:i_end]
            if name == "QUESTION":
                if not _looks_like_real_question_block(src, b_start, inner_orig):
                    continue
            else:
                if _is_placeholder_protocol_body(inner_orig):
                    continue
            spans.append((name, b_start, b_end, i_start, i_end))
    # Handle trailing unclosed line-start `[VEECO_QUESTION]` at end of output
    if (not want or want == "QUESTION") and not any(s[0] == "QUESTION" for s in spans):
        um = UNCLOSED_QUESTION_TAIL_RE.search(masked)
        if um:
            g_idx = 1 if um.group(1) is not None else 2
            i_start, i_end = um.start(g_idx), um.end(g_idx)
            b_start = um.start() + (1 if src[um.start():um.start() + 1] == "\n" else 0)
            b_end = um.end()
            inner_orig = src[i_start:i_end]
            if _looks_like_real_question_block(src, b_start, inner_orig):
                spans.append(("QUESTION", b_start, b_end, i_start, i_end))
    spans.sort(key=lambda item: item[1])
    return spans


def _escape_control_chars_in_json_strings(raw_json: str) -> str:
    out: list[str] = []
    in_str = False
    esc_next = False
    for ch in raw_json:
        if in_str:
            if esc_next:
                out.append(ch)
                esc_next = False
            elif ch == "\\":
                out.append(ch)
                esc_next = True
            elif ch == '"':
                out.append(ch)
                in_str = False
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\r":
                out.append("\\r")
            elif ch == "\t":
                out.append("\\t")
            else:
                out.append(ch)
        else:
            if ch == '"':
                in_str = True
            out.append(ch)
    return "".join(out)


def parse_loose_protocol_json(raw: str) -> Any:
    """Parse JSON object/array inside a protocol tag, tolerating inner code fences, trailing commas, and raw newlines."""
    s = str(raw or "").strip()
    if not s:
        return None
    s = _INNER_FENCE_UNWRAP_RE.sub(r"\1", s).strip()
    if not s.startswith(("{", "[")):
        return None
    try:
        return json.loads(s)
    except (ValueError, TypeError):
        pass
    repaired = _escape_control_chars_in_json_strings(s)
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
    try:
        return json.loads(repaired)
    except (ValueError, TypeError):
        return None


def parse_veeco_question_payload(inner_raw: str) -> dict[str, Any] | None:
    """Parse `[VEECO_QUESTION]...[/VEECO_QUESTION]` body from structured JSON OR plain-text/Markdown fallback."""
    s = str(inner_raw or "").strip()
    if _is_placeholder_protocol_body(s):
        return None
    clean_body = _INNER_FENCE_UNWRAP_RE.sub(r"\1", s).strip()
    parsed = parse_loose_protocol_json(clean_body)
    # Some single-question responses open the batch wrapper but only close the inner object.
    if parsed is None:
        wrapper = re.match(r'^\{\s*"questions"\s*:\s*\[\s*(?=\{)', clean_body)
        if wrapper:
            parsed = parse_loose_protocol_json(clean_body[wrapper.end():])
    if isinstance(parsed, list) and parsed:
        return {"questions": parsed}
    if isinstance(parsed, dict):
        obj = dict(parsed)
        if not obj.get("questions") and not (obj.get("question") or obj.get("prompt")):
            for alt_k in ("text", "ask", "message", "title", "body"):
                if isinstance(obj.get(alt_k), str) and obj[alt_k].strip():
                    obj["question"] = obj[alt_k].strip()
                    break
        if obj.get("questions") or obj.get("question") or obj.get("prompt"):
            return obj

    # Plain-text / Markdown fallback (e.g. open-ended missing-info questions or Markdown bullet options)
    if re.match(r'^\{\s*"|^\[\s*\{', clean_body):
        return {"question": "提问数据不完整，请补充答复或让助手重新列出选项。", "options": [], "category": "missing_info"}
    clean_body = clean_body.replace("\r", "")
    if _is_placeholder_protocol_body(clean_body):
        return None
    raw_lines = [ln for ln in clean_body.split("\n") if ln.strip()]
    if not raw_lines:
        return None

    # 1. Multiple numbered distinct questions (`1. 问题一？\n2. 问题二？`) without bullet options
    num_items: list[str] = []
    lead_lines: list[str] = []
    has_bullet_opt = False
    for ln in raw_lines:
        t = ln.strip()
        if re.match(r"^[-*•]\s+", t):
            has_bullet_opt = True
        nm = re.match(r"^\d+[.、)]\s+(.+)$", t)
        if nm:
            num_items.append(strip_md_inline(nm.group(1)))
        elif not num_items:
            lead_lines.append(strip_md_inline(re.sub(r"^#{1,6}\s+", "", t)))
    question_like_nums = sum(
        1 for it in num_items
        if it.endswith(("?", "？")) or bool(re.search(r"(?:什么|哪|是否|多少|如何|怎么|吗|请提供|发我)", it))
    )
    if not has_bullet_opt and len(num_items) >= 2 and question_like_nums >= 2:
        lead_ctx = " ".join(x for x in lead_lines if x).strip()[:400]
        q_list = [
            {
                "id": f"q{idx + 1}",
                "question": q_txt[:1500],
                "context": lead_ctx if idx == 0 else "",
                "options": [],
                "allow_freeform": True,
            }
            for idx, q_txt in enumerate(num_items[:8])
            if q_txt
        ]
        if q_list:
            cat = "high_risk" if _HIGH_RISK_RE.search(clean_body) else ("preference" if _PREFERENCE_RE.search(clean_body) else "missing_info")
            return {
                "questions": q_list,
                "context": lead_ctx,
                "allow_freeform": True,
                "category": cat,
            }

    # 2. Question + Markdown bullet/letter/numbered options
    q_line, nl_options = _parse_nl_options_from_tail(raw_lines)
    if len(nl_options) >= 2:
        non_opt_lines = [
            strip_md_inline(re.sub(r"^(?:#{1,6}\s+|>\s+)", "", ln.strip()))
            for ln in raw_lines
            if not _OPTION_LINE_RE.match(ln)
        ]
        non_opt_lines = [x for x in non_opt_lines if x]
        chosen_q = q_line
        if not chosen_q and non_opt_lines:
            chosen_q = next((x for x in reversed(non_opt_lines) if x.endswith(("?", "？", ":", "："))), non_opt_lines[-1])
        chosen_q = chosen_q or "请确认以下选项："
        rem_ctx = " ".join(x for x in non_opt_lines if x != chosen_q).strip()[:400]
        return {
            "question": chosen_q[:1500],
            "context": rem_ctx,
            "options": nl_options,
            "allow_freeform": True,
        }

    # 3. Open-ended freeform question (single or multi-paragraph plain text / Markdown)
    paras = [
        strip_md_inline(re.sub(r"^(?:#{1,6}\s+|>\s+)", "", p.strip()))
        for p in re.split(r"\n\s*\n", clean_body)
        if p.strip()
    ]
    paras = [p for p in paras if p]
    if not paras:
        return None
    if len(paras) == 1:
        q_txt = paras[0]
        ctx_txt = ""
    elif len(" ".join(paras)) <= 180 and any(k in paras[0] for k in ("?", "？")):
        q_txt = " ".join(paras)
        ctx_txt = ""
    else:
        q_idx = next(
            (i for i in range(len(paras) - 1, -1, -1) if ("?" in paras[i] or "？" in paras[i] or re.search(r"(?:请|发我|提供|补充|确认|告诉)", paras[i]))),
            len(paras) - 1,
        )
        q_txt = paras[q_idx]
        ctx_txt = " ".join(p for i, p in enumerate(paras) if i != q_idx).strip()[:400]
    cat = "high_risk" if _HIGH_RISK_RE.search(clean_body) else ("preference" if _PREFERENCE_RE.search(clean_body) else "missing_info")
    return {
        "question": q_txt[:1500],
        "context": ctx_txt,
        "options": [],
        "allow_freeform": True,
        "category": cat,
    }


def extract_question_block(text: str) -> tuple[dict[str, Any], int, int] | None:
    """Locate and parse the last valid `[VEECO_QUESTION]...[/VEECO_QUESTION]` block outside code spans."""
    src = str(text or "")
    spans = find_protocol_block_spans(src, "QUESTION")
    if not spans:
        return None
    for _, b_start, b_end, i_start, i_end in reversed(spans):
        parsed = parse_veeco_question_payload(src[i_start:i_end])
        if parsed:
            return parsed, b_start, b_end
    return None


def strip_protocol_blocks(text: str) -> str:
    """Strip internal `[VEECO_SUMMARY]`, `[VEECO_QUESTION]`, and `[VEECO_PEER_INQUIRY]` protocol tags from prose.

    Preserves text byte-for-byte when no genuine protocol tags exist outside code spans
    (critical for verbatim archive / release SHA-256 integrity and inline/fenced code examples).
    """
    src = str(text or "")
    if not src:
        return ""
    spans = find_protocol_block_spans(src)
    if not spans:
        return src
    cleaned = src
    for _, b_start, b_end, _, _ in reversed(spans):
        cleaned = cleaned[:b_start] + cleaned[b_end:]
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


_OPEN_TO_CLOSE = {"（": "）", "(": ")", "「": "」", "【": "】", "[": "]"}
_CLOSE_TO_OPEN = {v: k for k, v in _OPEN_TO_CLOSE.items()}


def _find_top_level_sep(text: str, sep: str, *, min_pos: int = 0, max_pos: int | None = None) -> int:
    """Find first occurrence of sep outside paired brackets/quotes."""
    limit = len(text) if max_pos is None else min(len(text), max_pos + 1)
    stack: list[str] = []
    n = len(sep)
    i = 0
    while i < limit:
        ch = text[i]
        if ch in _OPEN_TO_CLOSE:
            stack.append(_OPEN_TO_CLOSE[ch])
        elif ch in _CLOSE_TO_OPEN and stack and stack[-1] == ch:
            stack.pop()
        if not stack and i >= min_pos and text.startswith(sep, i):
            return i
        i += 1
    return -1


def _strip_unclosed_tail_brackets(text: str, *, min_keep: int = 16) -> str:
    """Trim trailing unclosed parenthetical fragment like '产品链接（如' before ellipsis."""
    stack: list[tuple[str, int]] = []
    for idx, ch in enumerate(text):
        if ch in _OPEN_TO_CLOSE:
            stack.append((_OPEN_TO_CLOSE[ch], idx))
        elif ch in _CLOSE_TO_OPEN and stack and stack[-1][0] == ch:
            stack.pop()
    if stack:
        first_unclosed_pos = stack[0][1]
        if first_unclosed_pos >= min_keep:
            return text[:first_unclosed_pos]
    return text


def _smart_trim(text: str, max_len: int) -> str:
    """Trim text cleanly without ever chopping mid-word or mid-sentence abruptly."""
    s = str(text or "").strip()
    if max_len <= 0 or len(s) <= max_len:
        return s
    window = s[:max_len]
    # 1. Prefer ending on a complete sentence boundary inside the second half of the window
    min_sent = max(24, int(max_len * 0.45))
    best_sent = -1
    for end_ch in ("。", "！", "？", "!", "?"):
        pos = window.rfind(end_ch)
        if pos >= min_sent and pos > best_sent:
            best_sent = pos
    if best_sent >= min_sent:
        return window[: best_sent + 1].strip()
    # 2. Fall back to a clause boundary (semicolon / comma / closing paren / whitespace)
    min_clause = max(24, int(max_len * 0.4))
    best_clause = -1
    for sep in ("；", ";", "，", ",", "）", ")", "」", " ", "、"):
        pos = window.rfind(sep)
        if pos >= min_clause and pos > best_clause:
            best_clause = pos
    cut = window[:best_clause] if best_clause >= min_clause else window
    cut = _strip_unclosed_tail_brackets(cut, min_keep=min_clause)
    # Strip dangling opening brackets/punctuation before adding ellipsis
    cut = cut.rstrip("，,；;：:、 （(「【\"'—–-")
    return (cut or window).strip() + "…"


def _norm_key(text: str) -> str:
    return re.sub(r"[\s，,。.!！?？：:；;（）()「」【】\[\]—–\-·•*`]+", "", str(text or "").lower())[:48]


def _content_tokens(text: str) -> set[str]:
    """Extract lightweight alphanumeric tokens and CJK bigrams for zero-API dedup."""
    s = str(text or "").lower()
    if not s:
        return set()
    en = set(re.findall(r"[a-z0-9._-]{3,}", s))
    bg: set[str] = set()
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", s):
        for i in range(len(seg) - 1):
            bg.add(seg[i : i + 2])
    return en | bg


def _dedupe_bullets_against_context(
    bullets: list[str],
    headline: str,
    todo: dict[str, Any] | None = None,
) -> list[str]:
    """Drop summary bullets that largely repeat the headline, TODO steps/options, or earlier bullets."""
    raw = [str(b or "").strip() for b in (bullets or []) if str(b or "").strip()]
    if not raw:
        return []
    todo_obj = todo if isinstance(todo, dict) else {}
    steps = todo_obj.get("steps") if isinstance(todo_obj.get("steps"), list) else []
    opts = todo_obj.get("options") if isinstance(todo_obj.get("options"), list) else []
    has_todo = bool(todo_obj.get("mode") not in (None, "", "none") and (steps or opts))

    ref_head = _content_tokens(headline)
    todo_parts: list[str] = []
    for st in steps:
        if isinstance(st, dict):
            todo_parts.append(f"{st.get('title') or ''} {st.get('detail') or ''}")
    for op in opts:
        if isinstance(op, dict):
            todo_parts.append(f"{op.get('label') or ''} {op.get('detail') or ''}")
    ref_todo = _content_tokens(" ".join(todo_parts)) if todo_parts else set()
    ref_all = ref_head | ref_todo

    cap = 3 if has_todo else 4
    kept: list[str] = []
    kept_tokens: list[set[str]] = []
    for b in raw:
        bt = _content_tokens(b)
        if bt:
            if ref_head and (len(bt & ref_head) / len(bt)) >= 0.46:
                continue
            if has_todo and ref_todo:
                ov_todo = len(bt & ref_todo) / len(bt)
                ov_all = len(bt & ref_all) / len(bt)
                if ov_todo >= 0.35 or ov_all >= 0.35:
                    continue
            if any((len(bt & kt) / len(bt)) >= 0.55 for kt in kept_tokens if kt):
                continue
        kept.append(b)
        kept_tokens.append(bt)
        if len(kept) >= cap:
            break
    return kept


def _split_title_detail(raw_body: str, *, title_max: int = STEP_TITLE_MAX_CHARS, detail_max: int = STEP_DETAIL_MAX_CHARS) -> tuple[str, str]:
    """Split a Markdown bullet/item like '**Title**：Detail...' into (title, detail)."""
    s = strip_md_inline(raw_body).strip(" -*•·")
    if not s:
        return "", ""
    for sep in ("：", ":", " — ", " - "):
        pos = _find_top_level_sep(s, sep, min_pos=2, max_pos=68)
        if pos >= 2:
            left_c = s[:pos].strip(" *·")
            right_c = s[pos + len(sep):].strip()
            if 2 <= len(left_c) <= 68 and len(right_c) >= 4:
                return _smart_trim(left_c, title_max), _smart_trim(right_c, detail_max)
    if len(s) <= title_max:
        return s, ""
    # Split first top-level sentence/clause into title and remainder into detail
    for sep in ("。", "；", ";", "，"):
        pos = _find_top_level_sep(s, sep, min_pos=8, max_pos=title_max)
        if 8 <= pos <= title_max:
            return s[:pos].strip(), _smart_trim(s[pos + 1:].strip(), detail_max)
    return _smart_trim(s, title_max), ""


def _is_trivial_todo_step(title: str, detail: str = "", action_label: str = "", action_prompt: str = "", *, from_heuristic: bool = False) -> bool:
    """Return True when a TODO step is trivial housekeeping, browser-refresh trivia, or meta-feedback filler."""
    t = str(title or "").strip()
    d = str(detail or "").strip()
    lbl = str(action_label or "").strip()
    prm = str(action_prompt or "").strip()
    if not t:
        return True
    if from_heuristic and _PROSE_FRAG_STEP_RE.match(t):
        return True
    if _TRIVIAL_STEP_RE.search(t) or (d and _TRIVIAL_STEP_RE.search(d)):
        return True
    if (lbl and _TRIVIAL_STEP_ACTION_RE.search(lbl)) or (prm and _TRIVIAL_STEP_ACTION_RE.search(prm)):
        return True
    return False


def _is_trivial_todo_option(label: str, detail: str = "", prompt: str = "") -> bool:
    """Return True when a TODO option is a no-op / meta-feedback filler like '保持现状' or '再微调'."""
    lbl = str(label or "").strip()
    prm = str(prompt or "").strip()
    if not lbl:
        return True
    if _TRIVIAL_OPTION_RE.search(lbl):
        return True
    if prm and re.search(r"(?:保持现状即可|满意，?保持|继续微调.{0,20}[：:]$)", prm):
        return True
    return False


def _normalize_todo_payload(
    raw_todo: Any = None,
    *,
    fallback_options: list[dict[str, Any]] | None = None,
    fallback_steps: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalize flexible TODO payload supporting options+input, step actions, or hybrid."""
    obj = raw_todo if isinstance(raw_todo, dict) else {}
    raw_opts = obj.get("options") if isinstance(obj.get("options"), list) else (fallback_options or [])
    raw_steps = obj.get("steps") if isinstance(obj.get("steps"), list) else (fallback_steps or [])

    options: list[dict[str, Any]] = []
    seen_opt: set[str] = set()
    for idx, item in enumerate(raw_opts[:4]):
        if isinstance(item, str) and item.strip():
            lbl = _smart_trim(strip_md_inline(item), OPTION_LABEL_MAX_CHARS)
            det = ""
            prm = lbl
            rec = False
            kind = "option"
        elif isinstance(item, dict):
            lbl = _smart_trim(strip_md_inline(str(item.get("label") or item.get("title") or "")), OPTION_LABEL_MAX_CHARS)
            det = _smart_trim(strip_md_inline(str(item.get("detail") or item.get("desc") or item.get("description") or "")), OPTION_DETAIL_MAX_CHARS)
            prm = strip_md_inline(str(item.get("prompt") or item.get("action") or lbl))[:280]
            rec = bool(item.get("recommended")) or bool(_REC_MARKER_RE.search(lbl))
            kind = str(item.get("kind") or "option").strip().lower() or "option"
            if kind not in ("option", "switch", "action"):
                kind = "option"
        else:
            continue
        if kind != "switch" and _is_trivial_todo_option(lbl, det, prm):
            continue
        nk = _norm_key(lbl)
        if not lbl or not nk or nk in seen_opt:
            continue
        seen_opt.add(nk)
        options.append({
            "id": str(item.get("id") if isinstance(item, dict) and item.get("id") else f"opt-{len(options) + 1}")[:32],
            "label": lbl,
            "detail": det,
            "prompt": prm or lbl,
            "recommended": rec,
            "kind": kind,
        })

    steps: list[dict[str, Any]] = []
    seen_step: set[str] = set()
    for item in raw_steps[:6]:
        if isinstance(item, str) and item.strip():
            title, detail = _split_title_detail(item)
            done = False
            kind = "step"
            act_lbl = "推进"
            act_prm = ""
        elif isinstance(item, dict):
            title = _smart_trim(strip_md_inline(str(item.get("title") or item.get("label") or item.get("text") or "")), STEP_TITLE_MAX_CHARS)
            detail = _smart_trim(strip_md_inline(str(item.get("detail") or item.get("desc") or item.get("note") or "")), STEP_DETAIL_MAX_CHARS)
            done = bool(item.get("done") or item.get("checked"))
            kind = str(item.get("kind") or "step").strip().lower() or "step"
            if kind not in ("step", "human", "agent", "check"):
                kind = "step"
            act_lbl = strip_md_inline(str(item.get("action_label") or item.get("cta") or "推进"))[:20] or "推进"
            act_prm = strip_md_inline(str(item.get("action_prompt") or item.get("prompt") or ""))[:280]
        else:
            continue
        if _is_trivial_todo_step(title, detail, act_lbl, act_prm):
            continue
        nk = _norm_key(title)
        if not title or not nk or nk in seen_step:
            continue
        seen_step.add(nk)
        step_no = len(steps) + 1
        if not act_prm:
            act_prm = f"请协助推进第 {step_no} 步：{title}" + (f"（{detail}）" if detail else "")
        steps.append({
            "id": str(item.get("id") if isinstance(item, dict) and item.get("id") else f"step-{step_no}")[:32],
            "index": step_no,
            "title": title,
            "detail": detail,
            "action_label": act_lbl,
            "action_prompt": act_prm[:280],
            "done": done,
            "kind": kind,
        })

    if options and steps:
        mode = "hybrid"
    elif options:
        mode = "options"
    elif steps:
        mode = "steps"
    else:
        mode = "none"

    default_title = "待办与选择" if mode == "hybrid" else ("下一步选择" if mode == "options" else "下一步 TODO")
    title = strip_md_inline(str(obj.get("title") or ""))[:40] or default_title
    prompt_hint = _smart_trim(strip_md_inline(str(obj.get("prompt") or obj.get("hint") or "")), 140)
    # Inline input is valuable alongside selectable options (options/hybrid),
    # whereas pure step-action checklists sit right above the main chat composer.
    need_input = bool(obj.get("need_input"))
    if mode in ("options", "hybrid"):
        allow_input = bool(obj.get("allow_input", True))
    elif mode == "steps":
        allow_input = need_input
    else:
        allow_input = False
    default_ph = (
        "点选上方选项、勾选步骤，或直接输入补充说明/下一步指令…"
        if mode == "hybrid"
        else ("点选上方选项，或输入自定义答复并回车发送…" if mode == "options" else "补充已完成进度、提供信息或输入下一步指令…")
    )
    input_ph = strip_md_inline(str(obj.get("input_placeholder") or obj.get("placeholder") or ""))[:80] or default_ph

    return {
        "mode": mode,
        "title": title,
        "prompt": prompt_hint,
        "options": options,
        "steps": steps,
        "allow_input": allow_input,
        "need_input": need_input,
        "input_placeholder": input_ph,
    }


def extract_summary_block(text: str) -> dict[str, Any] | None:
    """Parse optional structured `[VEECO_SUMMARY]{...}[/VEECO_SUMMARY]` emitted by an agent."""
    src = str(text or "")
    if not src:
        return None
    spans = find_protocol_block_spans(src, "SUMMARY")
    if not spans:
        return None
    obj = None
    for _, _, _, i_start, i_end in reversed(spans):
        cand = parse_loose_protocol_json(src[i_start:i_end])
        if isinstance(cand, dict):
            obj = cand
            break
    if not isinstance(obj, dict):
        return None
    headline = _smart_trim(strip_md_inline(str(obj.get("headline") or obj.get("conclusion") or obj.get("summary") or "")), HEADLINE_MAX_CHARS)
    raw_bullets = obj.get("bullets") or obj.get("points") or []
    bullets: list[str] = []
    if isinstance(raw_bullets, list):
        for item in raw_bullets[:5]:
            b = _smart_trim(strip_md_inline(str(item or "")), BULLET_MAX_CHARS)
            if b and b != headline and b not in bullets:
                bullets.append(b)
    raw_qopts = obj.get("quick_options") or obj.get("options") or []
    quick_options: list[dict[str, Any]] = []
    if isinstance(raw_qopts, list):
        for item in raw_qopts[:4]:
            if isinstance(item, str) and item.strip():
                lbl = _smart_trim(strip_md_inline(item), OPTION_LABEL_MAX_CHARS)
                quick_options.append({"label": lbl, "detail": "", "prompt": lbl, "recommended": False, "kind": "option"})
            elif isinstance(item, dict):
                lbl = _smart_trim(strip_md_inline(str(item.get("label") or item.get("title") or "")), OPTION_LABEL_MAX_CHARS)
                det = _smart_trim(strip_md_inline(str(item.get("detail") or item.get("desc") or "")), OPTION_DETAIL_MAX_CHARS)
                prm = strip_md_inline(str(item.get("prompt") or item.get("action") or lbl))[:280]
                if lbl and not _is_trivial_todo_option(lbl, det, prm):
                    quick_options.append({
                        "label": lbl,
                        "detail": det,
                        "prompt": prm or lbl,
                        "recommended": bool(item.get("recommended")),
                        "kind": str(item.get("kind") or "option"),
                    })
    raw_todo = obj.get("todo")
    raw_steps = obj.get("steps") or obj.get("todos") or obj.get("next_steps") or []
    todo_norm = _normalize_todo_payload(
        raw_todo,
        fallback_options=quick_options if (not isinstance(raw_todo, dict) or not raw_todo.get("options")) else None,
        fallback_steps=raw_steps if isinstance(raw_steps, list) else None,
    )
    status = str(obj.get("status") or "completed").strip().lower()
    if status not in ("completed", "need_decision", "need_action"):
        status = "completed"
    if not headline and not bullets:
        return None
    return {
        "status": status,
        "headline": headline or (bullets[0] if bullets else ""),
        "bullets": bullets,
        "quick_options": quick_options,
        "todo": todo_norm,
        "source": "structured",
    }


def _extract_prose_summary_parts(clean_text: str) -> tuple[str, list[str], str]:
    """Deterministically extract complete (headline, bullets, main_body) from clean Markdown."""
    src = str(clean_text or "").replace("\r", "").strip()
    if not src:
        return "", [], ""
    lines = src.split("\n")
    if lines and re.match(r"^#*\s*(?:交付草稿|阶段产物)[：:]", lines[0].strip()):
        lines[0] = re.sub(r"^(#*\s*)(?:交付草稿|阶段产物)[：:]\s*", r"\1", lines[0])

    # Split out trailing meta sections ("依据与备注", "待验证事项", etc.)
    main_lines: list[str] = []
    in_meta = False
    in_fence = False
    for raw in lines:
        t = raw.strip()
        if t.startswith("```"):
            in_fence = not in_fence
            if not in_meta:
                main_lines.append(raw)
            continue
        if in_fence:
            if not in_meta:
                main_lines.append(raw)
            continue
        if _META_SECTION_RE.match(t):
            in_meta = True
            continue
        if in_meta and re.match(r"^#{1,4}\s+", t):
            in_meta = False
        if not in_meta:
            main_lines.append(raw)

    # 1. Extract headline (preserve complete sentence up to HEADLINE_MAX_CHARS)
    headline = ""
    headline_idx = -1
    in_fence = False
    for idx, raw in enumerate(main_lines):
        t = raw.strip()
        if t.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not t:
            continue
        cm = _CONCLUSION_LINE_RE.match(t)
        if cm and cm.group(1):
            cand = strip_md_inline(cm.group(1))
            if len(cand) >= 4:
                headline = _smart_trim(cand, HEADLINE_MAX_CHARS)
                headline_idx = idx
                break

    if not headline:
        in_fence = False
        for idx, raw in enumerate(main_lines):
            t = raw.strip()
            if t.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence or not t:
                continue
            if re.match(r"^(?:#{1,6}\s|[-*|:\s]+$|>\s*说明[：:]|!\[|\|)", t):
                continue
            cand = strip_md_inline(re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", t))
            if len(cand) >= 6:
                headline = _smart_trim(cand, HEADLINE_MAX_CHARS)
                headline_idx = idx
                break

    if not headline:
        for idx, raw in enumerate(main_lines):
            t = raw.strip()
            hm = re.match(r"^#{1,4}\s+(.+)$", t)
            if hm:
                cand = strip_md_inline(hm.group(1))
                if len(cand) >= 3:
                    headline = _smart_trim(cand, HEADLINE_MAX_CHARS)
                    headline_idx = idx
                    break

    # 2. Extract complete, scannable summary bullets (never truncate mid-meaning!)
    bullets: list[str] = []
    seen_norm: set[str] = set()
    if headline:
        seen_norm.add(_norm_key(headline))

    def _try_add_bullet(raw_item: str) -> None:
        if len(bullets) >= 4:
            return
        cand = _smart_trim(strip_md_inline(raw_item).strip(" -*•·"), BULLET_MAX_CHARS)
        if len(cand) < 6:
            return
        norm = _norm_key(cand)
        if not norm or norm in seen_norm:
            return
        seen_norm.add(norm)
        bullets.append(cand)

    # Priority A: Executive lead bullets right under headline (before first --- or ##/### heading)
    lead_bullets: list[str] = []
    if headline_idx >= 0:
        in_fence = False
        for idx in range(headline_idx + 1, len(main_lines)):
            raw = main_lines[idx]
            t = raw.strip()
            if t.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence or not t:
                continue
            if re.match(r"^(?:---+|===+|#{1,4}\s)", t):
                break
            indent = len(raw) - len(raw.lstrip(" "))
            if indent < 2 and re.match(r"^(?:[-*•]|\d+[.、)])\s+", t):
                lead_bullets.append(re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", t))
        if len(lead_bullets) >= 2:
            for item in lead_bullets[:4]:
                _try_add_bullet(item)

    # Priority B: Top-level bullets from non-TODO sections when no dedicated executive lead block exists
    if len(bullets) < 2:
        in_fence = False
        in_todo_sec = False
        for idx, raw in enumerate(main_lines):
            t = raw.strip()
            if t.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence or not t or idx == headline_idx:
                continue
            hm = re.match(r"^#{1,4}\s+(.+)$", t)
            if hm:
                sec_title = strip_md_inline(hm.group(1))
                in_todo_sec = bool(
                    (_TODO_SECTION_RE.search(sec_title) and not _NON_TODO_HEADING_RE.search(sec_title))
                    or _STEP_HEADING_RE.match(t)
                )
                continue
            if in_todo_sec:
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if indent < 2 and re.match(r"^(?:[-*•]|\d+[.、)])\s+", t):
                body_item = re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", t)
                _try_add_bullet(body_item)
                if len(bullets) >= 4:
                    break

    # Priority C: Fallback to section headings or distinct summary paragraphs
    if len(bullets) < 2:
        in_fence = False
        for idx, raw in enumerate(main_lines):
            t = raw.strip()
            if t.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence or not t or idx == headline_idx:
                continue
            hm = re.match(r"^#{2,4}\s+(.+)$", t)
            if hm:
                sec_t = strip_md_inline(hm.group(1))
                if not _TODO_SECTION_RE.search(sec_t) and not _STEP_HEADING_RE.match(t):
                    _try_add_bullet(sec_t)
            elif not t.startswith(("|", ">", "![", "#", "---")) and len(t) >= 14:
                _try_add_bullet(t)
            if len(bullets) >= 3:
                break

    return headline, bullets, "\n".join(main_lines).strip()


def _extract_todo_from_prose(clean_text: str) -> dict[str, Any]:
    """Deterministically extract flexible TODO items (step actions + options) from Markdown."""
    src = str(clean_text or "").replace("\r", "").strip()
    if not src:
        return _normalize_todo_payload()

    lines = src.split("\n")
    steps: list[dict[str, Any]] = []
    options: list[dict[str, Any]] = []
    seen_steps: set[str] = set()
    seen_opts: set[str] = set()

    def _next_detail_after(start_idx: int, base_indent: int = -1, *, stop_on_heading: bool = True) -> str:
        """Peek at the first concise explanatory line immediately under a step heading or numbered item."""
        in_f = False
        for j in range(start_idx + 1, min(len(lines), start_idx + 12)):
            r = lines[j]
            st = r.strip()
            if st.startswith("```"):
                in_f = not in_f
                continue
            if in_f or not st:
                continue
            if re.match(r"^(?:---+|===+)$", st):
                break
            if stop_on_heading and re.match(r"^#{1,5}\s+", st):
                break
            ind = len(r) - len(r.lstrip(" "))
            if base_indent >= 0 and ind <= base_indent and re.match(r"^(?:[-*•]|\d+[.、)])\s+", st):
                break
            if st.startswith(("|", "![")):
                continue
            cleaned = strip_md_inline(re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", st)).strip(" -*•·")
            # Skip pure boilerplate lead-ins like "点左侧 Personal Information："
            if len(cleaned) >= 10 and not cleaned.endswith(("：", ":")):
                return _smart_trim(cleaned, STEP_DETAIL_MAX_CHARS)
        return ""

    def _add_step(target: list[dict[str, Any]], title: str, detail: str = "", *, done: bool = False, kind: str = "step") -> None:
        t_clean = _smart_trim(strip_md_inline(title).strip(" -*•·：:"), STEP_TITLE_MAX_CHARS)
        if len(t_clean) < 4:
            return
        d_clean = _smart_trim(strip_md_inline(detail), STEP_DETAIL_MAX_CHARS) if detail else ""
        if _is_trivial_todo_step(t_clean, d_clean, from_heuristic=True):
            return
        nk = _norm_key(t_clean)
        if not nk or nk in seen_steps:
            return
        seen_steps.add(nk)
        target.append({
            "title": t_clean,
            "detail": d_clean,
            "done": done,
            "kind": kind,
        })

    def _add_option(label: str, detail: str = "", *, recommended: bool = False) -> None:
        if len(options) >= 4:
            return
        lbl_raw = strip_md_inline(label).strip(" -*•·")
        if len(lbl_raw) < 2:
            return
        is_rec = recommended or bool(_REC_MARKER_RE.search(lbl_raw)) or ("最稳推荐" in lbl_raw or "首选" in lbl_raw)
        lbl = re.sub(r"[（(\[]\s*(?:推荐|默认|建议|recommended)\s*[)）\]]", "", lbl_raw, flags=re.I).strip()
        lbl = _smart_trim(lbl or lbl_raw, OPTION_LABEL_MAX_CHARS)
        det = _smart_trim(strip_md_inline(detail), OPTION_DETAIL_MAX_CHARS)
        nk = _norm_key(lbl)
        if not nk or nk in seen_opts:
            return
        seen_opts.add(nk)
        prm = f"采用「{lbl}」方案继续推进" + (f"：{det}" if det else "")
        options.append({
            "label": lbl,
            "detail": det,
            "prompt": prm[:280],
            "recommended": is_rec,
            "kind": "option",
        })

    in_fence = False
    sec_mode = ""  # "", "todo", "verify", "evidence"
    sec_level = 0
    in_step_body = False
    for idx, raw in enumerate(lines):
        t = raw.strip()
        if t.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not t:
            continue

        # 1. Explicit Markdown checkbox items anywhere -> checkable steps
        cb = _CHECKBOX_LINE_RE.match(raw)
        if cb:
            is_done = cb.group("mark").strip().lower() in ("x", "✓", "✔")
            title, detail = _split_title_detail(cb.group("body"))
            _add_step(steps, title, detail, done=is_done, kind="check")
            continue

        # 2. Inline choice blocks (e.g. "二选一即可：" followed by 2-4 sibling options)
        if _INLINE_CHOICE_CUE_RE.search(t) and len(options) < 2:
            cue_indent = len(raw) - len(raw.lstrip(" "))
            cand_opts: list[tuple[str, str, bool]] = []
            opt_indent = -1
            in_f2 = False
            for j in range(idx + 1, min(len(lines), idx + 14)):
                r2 = lines[j]
                t2 = r2.strip()
                if t2.startswith("```"):
                    in_f2 = not in_f2
                    continue
                if in_f2 or not t2:
                    continue
                if re.match(r"^(?:#{1,5}\s|---+|===+)", t2):
                    break
                ind2 = len(r2) - len(r2.lstrip(" "))
                if ind2 <= cue_indent and opt_indent >= 0:
                    break
                if re.match(r"^(?:[-*•]|\d+[.、)])\s+", t2):
                    if opt_indent < 0:
                        opt_indent = ind2
                    elif ind2 != opt_indent:
                        if ind2 < opt_indent:
                            break
                        continue
                    body2 = re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", t2)
                    lbl2, det2 = _split_title_detail(body2, title_max=OPTION_LABEL_MAX_CHARS, detail_max=OPTION_DETAIL_MAX_CHARS)
                    if lbl2:
                        rec2 = bool(_REC_MARKER_RE.search(body2)) or ("最稳推荐" in body2) or ("推荐" in lbl2)
                        cand_opts.append((lbl2, det2, rec2))
                        if len(cand_opts) >= 4:
                            break
                elif cand_opts:
                    break
            if len(cand_opts) >= 2:
                for lbl2, det2, rec2 in cand_opts:
                    _add_option(lbl2, det2, recommended=rec2)

        # 3. Explicit step headings ("#### 第 1 步：...", "### Step 1: ...")
        sm = _STEP_HEADING_RE.match(t)
        if sm:
            step_title = strip_md_inline(sm.group(1))
            step_detail = _next_detail_after(idx, stop_on_heading=True)
            _add_step(steps, step_title, step_detail, kind="step")
            in_step_body = True
            continue

        # 4. Track section headings & bold subheaders (like "**待验证事项**", "**核查依据**")
        hm = re.match(r"^(#{1,5})\s+(.+)$", t)
        if hm:
            lvl = len(hm.group(1))
            h_txt = strip_md_inline(hm.group(2))
            if _EVIDENCE_SUBHEAD_RE.match(t):
                sec_mode = "evidence"
                sec_level = lvl
                in_step_body = False
            elif re.search(r"待验证|待核实", h_txt) and not re.search(r"依据", h_txt):
                sec_mode = "verify"
                sec_level = lvl
                in_step_body = False
            elif re.search(r"依据与待验证", h_txt):
                sec_mode = "evidence"
                sec_level = lvl
                in_step_body = False
            elif _TODO_SECTION_RE.search(h_txt) and not _NON_TODO_HEADING_RE.search(h_txt):
                sec_mode = "todo"
                sec_level = lvl
                in_step_body = False
            elif sec_mode == "todo" and lvl > sec_level:
                # Sub-heading under an actionable section (e.g. "#### 1. 优先试水：...") becomes a step!
                sub_t = re.sub(r"^\d+[.、)]\s*", "", h_txt).strip()
                title_s, det_s = _split_title_detail(sub_t)
                if not det_s:
                    det_s = _next_detail_after(idx, stop_on_heading=True)
                _add_step(steps, title_s, det_s, kind="step")
                in_step_body = True
            elif lvl <= sec_level or not sec_mode:
                sec_mode = ""
                sec_level = lvl
                in_step_body = False
            continue

        if re.match(r"^\*{2}[^*]{2,24}\*{2}[：:]?$", t):
            b_txt = strip_md_inline(t)
            in_step_body = False
            if _EVIDENCE_SUBHEAD_RE.match(t):
                sec_mode = "evidence"
            elif re.search(r"待验证|待核实", b_txt):
                sec_mode = "verify"
            elif _TODO_SECTION_RE.search(b_txt) and not _NON_TODO_HEADING_RE.search(b_txt):
                sec_mode = "todo"
            continue

        # 5. Inline action bullets like "- **待你自测**：..." even inside meta sections
        if sec_mode == "evidence":
            bm_inline = re.match(r"^(?:[-*•]|\d+[.、)])\s+(?:\*{1,2})?(待你(?:自测|确认|审批|拍板|处理|操作)|下一步|待办)(?:\*{1,2})?\s*[：:]\s*(.+)$", t)
            if bm_inline:
                _add_step(steps, f"{bm_inline.group(1)}：{bm_inline.group(2)}", "", kind="human")
            continue

        # 6. Top-level numbered or bulleted items inside a primary TODO section (skip passive verify footnotes)
        if in_step_body:
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if sec_mode == "todo" and indent < 2 and re.match(r"^(?:[-*•]|\d+[.、)])\s+", t):
            body_item = re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", t)
            title_s, det_s = _split_title_detail(body_item)
            if not det_s:
                det_s = _next_detail_after(idx, base_indent=indent, stop_on_heading=True)
            _add_step(steps, title_s, det_s, kind="step")

    return _normalize_todo_payload(fallback_options=options, fallback_steps=steps[:6])


def _find_recommended_option(options: list[dict[str, Any]]) -> tuple[int, dict[str, Any]] | tuple[None, None]:
    for idx, opt in enumerate(options):
        if isinstance(opt, dict) and opt.get("recommended"):
            return idx, opt
    for idx, opt in enumerate(options):
        if isinstance(opt, dict) and _REC_MARKER_RE.search(str(opt.get("label") or "") + " " + str(opt.get("detail") or "")):
            return idx, opt
    return None, None


def evaluate_question_preflight(
    question_obj: dict[str, Any],
    *,
    task_text: str = "",
    prior_auto_count: int = 0,
) -> dict[str, Any]:
    """Central Preflight Decision Gate: review risk, cost, and preference vs implementation.

    Returns:
      {
        "action": "auto_resolve" | "ask_user",
        "category": "high_risk" | "missing_info" | "preference" | "implementation" | "decision",
        "risk": "low" | "medium" | "high",
        "cost": "low" | "medium" | "high",
        "reversible": bool,
        "badge": str,
        "reason": str,
        "chosen": str,         # populated when action == "auto_resolve"
        "alternatives": list[str],
      }
    """
    q = question_obj if isinstance(question_obj, dict) else {}
    kind = str(q.get("kind") or "question").strip().lower()
    explicit_cat = str(q.get("category") or "").strip().lower()
    explicit_risk = str(q.get("risk") or "").strip().lower()
    explicit_cost = str(q.get("cost") or "").strip().lower()
    explicit_rev = q.get("reversible")
    q_text = str(q.get("question") or "").strip()
    ctx_text = str(q.get("context") or "").strip()
    options = [o for o in (q.get("options") or []) if isinstance(o, dict) and str(o.get("label") or "").strip()]
    opts_text = " ".join(f"{o.get('label', '')} {o.get('detail', '')}" for o in options)
    combined = f"{q_text}\n{ctx_text}\n{opts_text}"

    rec_idx, rec_opt = _find_recommended_option(options)
    rec_label = str(rec_opt.get("label") or "").strip() if rec_opt else ""
    alternatives = [
        str(o.get("label") or "").strip()
        for i, o in enumerate(options)
        if i != rec_idx and str(o.get("label") or "").strip()
    ]

    # 1. Explicit workflow guardrail block or personal browser auth grant -> always ask user
    if kind == "guard_block":
        return {
            "action": "ask_user",
            "category": "high_risk",
            "risk": "high",
            "cost": "high",
            "reversible": False,
            "badge": "安全护栏确认",
            "reason": "触发工作流安全护栏，须经人工明确放行",
            "chosen": "",
            "alternatives": alternatives,
        }
    if kind == "browser_auth":
        return {
            "action": "ask_user",
            "category": "missing_info",
            "risk": "medium",
            "cost": "low",
            "reversible": True,
            "badge": "浏览器登录态授权",
            "reason": "访问个人已登录浏览器会话须经本人手动授权",
            "chosen": "",
            "alternatives": alternatives,
        }

    # 2. High-risk / irreversible / high-cost -> always ask user
    if (
        explicit_cat in ("high_risk", "risk", "guard")
        or explicit_risk in ("high", "critical")
        or explicit_cost in ("high", "critical")
        or explicit_rev is False
        or bool(_HIGH_RISK_RE.search(combined))
    ):
        return {
            "action": "ask_user",
            "category": "high_risk",
            "risk": "high",
            "cost": "high" if explicit_cost in ("high", "critical") else "medium",
            "reversible": False,
            "badge": "高风险确认",
            "reason": "涉及高成本、外部影响或不可逆操作，需你最终拍板",
            "chosen": "",
            "alternatives": alternatives,
        }

    # 3. Missing private information / human login / credentials -> always ask user
    if explicit_cat in ("missing_info", "credentials", "auth") or bool(_MISSING_INFO_RE.search(combined)):
        return {
            "action": "ask_user",
            "category": "missing_info",
            "risk": "low",
            "cost": "low",
            "reversible": True,
            "badge": "需补充信息",
            "reason": "缺少仅你掌握的私有前提或需要人工认证",
            "chosen": "",
            "alternatives": alternatives,
        }

    # 3b. Explicit fix confirmation after root-cause diagnosis -> always ask user
    if explicit_cat in ("fix_confirmation", "fix_decision", "repair_confirm"):
        return {
            "action": "ask_user",
            "category": "fix_confirmation",
            "risk": explicit_risk if explicit_risk in ("low", "medium", "high") else "medium",
            "cost": explicit_cost if explicit_cost in ("low", "medium", "high") else "low",
            "reversible": True,
            "badge": "修复方案待拍板",
            "reason": "已定位问题根因与修复范围，需你确认立即修复或仅保留排查结论",
            "chosen": "",
            "alternatives": alternatives,
        }

    # 4. Personal preference / subjective style / output format -> ask user
    if explicit_cat in ("preference", "taste", "direction", "style") or bool(_PREFERENCE_RE.search(combined)):
        return {
            "action": "ask_user",
            "category": "preference",
            "risk": "low",
            "cost": "low",
            "reversible": True,
            "badge": "偏好与方向确认",
            "reason": "属于主观偏好或产出形式取舍，留给你一键决定",
            "chosen": "",
            "alternatives": alternatives,
        }

    # 5. Low-risk reversible implementation choice with a clear recommended option -> AUTO-RESOLVE!
    is_impl = (
        explicit_cat in ("implementation", "engineering", "technical", "default")
        or (explicit_rev is True and explicit_risk in ("", "low"))
        or bool(_IMPLEMENTATION_RE.search(combined))
    )
    if (
        is_impl
        and rec_label
        and int(prior_auto_count or 0) < MAX_PREFLIGHT_AUTO_RESOLVES
        and explicit_risk not in ("medium", "high", "critical")
        and explicit_cost not in ("medium", "high", "critical")
    ):
        return {
            "action": "auto_resolve",
            "category": "implementation",
            "risk": "low",
            "cost": "low",
            "reversible": True,
            "badge": "已按最优方案推进",
            "reason": "中枢预检判定为低风险可逆实现细节，已按最优推荐项直接推进，免打断确认",
            "chosen": rec_label,
            "alternatives": alternatives[:3],
        }

    # 6. Ambiguous or cap reached -> ask user safely
    return {
        "action": "ask_user",
        "category": "implementation" if is_impl else "decision",
        "risk": explicit_risk if explicit_risk in ("low", "medium", "high") else "low",
        "cost": explicit_cost if explicit_cost in ("low", "medium", "high") else "low",
        "reversible": True,
        "badge": "需要你拍板",
        "reason": "存在多个可选路径且无自动放行条件，请快速点选确认",
        "chosen": "",
        "alternatives": alternatives,
    }


def _parse_nl_options_from_tail(tail_lines: list[str]) -> tuple[str, list[dict[str, Any]]]:
    """Extract question line and structured option items from tail Markdown lines."""
    question_line = ""
    options: list[dict[str, Any]] = []
    in_fence = False
    for idx, raw in enumerate(tail_lines):
        t = raw.strip()
        if t.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not t:
            continue
        if _NL_DECISION_CUE_RE.search(t) or (t.endswith(("？", "?")) and len(t) <= 120):
            cand_q = strip_md_inline(re.sub(r"^#{1,6}\s+", "", t))
            if cand_q and len(cand_q) >= 4:
                question_line = cand_q
        m = _OPTION_LINE_RE.match(raw)
        if m:
            tag = (m.group("tag") or "").strip()
            rec1 = bool(m.group("rec1"))
            body = strip_md_inline(m.group("body") or "")
            if not body:
                continue
            is_rec = rec1 or bool(_REC_MARKER_RE.search(body))
            # Split "Short Title：Detail explanation"
            label = body
            detail = ""
            for sep in ("：", ":", " — ", " - "):
                if sep in body:
                    left, right = body.split(sep, 1)
                    if 2 <= len(left.strip()) <= 44 and len(right.strip()) >= 4:
                        label = left.strip()
                        detail = right.strip()[:120]
                        break
            label = re.sub(r"[（(\[]\s*(?:推荐|默认|建议|recommended)\s*[)）\]]", "", label, flags=re.I).strip()
            if tag and not label.startswith(tag):
                full_label = f"{tag} · {label}" if len(tag) <= 3 else f"{tag}：{label}"
            else:
                full_label = label
            full_label = full_label[:90].strip()
            if full_label and not any(o["label"] == full_label for o in options):
                options.append({
                    "label": full_label,
                    "detail": detail,
                    "recommended": is_rec,
                })
                if len(options) >= 6:
                    break
    return question_line, options


def detect_natural_language_question(
    output: str,
    *,
    asked_by: str = "",
    stage: int = 0,
) -> dict[str, Any] | None:
    """High-precision zero-API detector for natural-language decision questions with options.

    Triggers only when the reply explicitly pauses/asks the user to pick between
    concrete options, avoiding false positives on completed deliveries.
    """
    clean = strip_protocol_blocks(output)
    if len(clean) < 20:
        return None

    # Ignore completed deliverables unless there is an explicit hold/alignment cue
    if _COMPLETED_DELIVERY_RE.search(clean) and not _EXPLICIT_HOLD_RE.search(clean):
        return None

    tail = clean[-1200:]
    if not _NL_DECISION_CUE_RE.search(tail):
        return None

    lines = clean.split("\n")
    # Locate the last decision cue line and inspect lines around/after it
    cue_idx = -1
    for i in range(len(lines) - 1, -1, -1):
        if _NL_DECISION_CUE_RE.search(lines[i]):
            cue_idx = i
            break
    if cue_idx < 0:
        return None

    # Never trigger heuristic question extraction from inside trailing meta/verification sections
    for j in range(cue_idx, -1, -1):
        h_line = lines[j].strip()
        if not h_line:
            continue
        if h_line.startswith("#"):
            if _META_SECTION_RE.match(h_line):
                return None
            break

    # Gather lines from slightly before cue_idx through end (skipping trailing meta)
    window_lines: list[str] = []
    for raw in lines[max(0, cue_idx - 1):]:
        if _META_SECTION_RE.match(raw.strip()):
            break
        window_lines.append(raw)

    q_line, options = _parse_nl_options_from_tail(window_lines)
    if len(options) < 2:
        return None

    # Extract concise context from prose before the decision cue
    before_text = "\n".join(lines[:cue_idx]).strip()
    ctx_head, ctx_bullets, _ = _extract_prose_summary_parts(before_text)
    question_final = q_line or "请确认以下方案选择："

    return {
        "kind": "question",
        "question": question_final[:400],
        "context": ctx_head[:240],
        "bullets": ctx_bullets[:3],
        "detail_body": before_text[:12000] if len(before_text) > 160 else "",
        "options": options,
        "allow_freeform": True,
        "asked_by": str(asked_by or "")[:60],
        "stage": int(stage or 0),
        "source": "heuristic",
    }


def distill_turn_output(
    raw_text: str,
    *,
    status: str = "completed",
    flow: str = "brief",
    auto_decisions: list[dict[str, Any]] | None = None,
    has_changes: bool = False,
    artifacts_count: int = 0,
) -> dict[str, Any]:
    """Produce a zero-API conclusion-first distillation payload for an assistant reply."""
    src = str(raw_text or "")
    structured = extract_summary_block(src)
    clean_text = strip_protocol_blocks(src)
    char_count = len(clean_text.strip())
    non_empty_lines = [ln for ln in clean_text.splitlines() if ln.strip()]
    line_count = len(non_empty_lines)
    read_sec = max(5, round(char_count / 320 * 60)) if char_count else 0

    clean_auto: list[dict[str, Any]] = []
    for item in (auto_decisions or [])[:4]:
        if not isinstance(item, dict):
            continue
        chosen = strip_md_inline(str(item.get("chosen") or ""))[:100]
        if not chosen:
            continue
        alts = [strip_md_inline(str(a))[:80] for a in (item.get("alternatives") or []) if str(a or "").strip()][:2]
        clean_auto.append({
            "kind": str(item.get("kind") or "preflight"),
            "question": strip_md_inline(str(item.get("question") or ""))[:120],
            "chosen": chosen,
            "alternatives": alts,
            "reason": strip_md_inline(str(item.get("reason") or ""))[:140],
        })

    if structured:
        headline = structured["headline"]
        bullets = structured["bullets"]
        quick_options = list(structured.get("quick_options") or [])
        todo_payload = structured.get("todo") or _normalize_todo_payload(fallback_options=quick_options)
        distill_source = "structured"
        out_status = structured["status"]
    else:
        headline, bullets, _ = _extract_prose_summary_parts(clean_text)
        quick_options = []
        todo_payload = _extract_todo_from_prose(clean_text)
        distill_source = "heuristic"
        out_status = status if status in ("completed", "need_decision", "need_action") else "completed"

    bullets = _dedupe_bullets_against_context(bullets, headline, todo_payload)

    # Surface reversible switch chips from preflight auto-decisions
    for dec in clean_auto:
        for alt in dec.get("alternatives") or []:
            if len(quick_options) >= 3:
                break
            lbl = f"改用「{alt}」"
            if not any(q.get("label") == lbl for q in quick_options):
                quick_options.append({
                    "label": lbl[:60],
                    "prompt": f"把刚才自动选择的「{dec['chosen']}」改为「{alt}」重新实现",
                    "recommended": False,
                    "kind": "switch",
                })

    # Measure readable prose length excluding fenced code blocks & Markdown link URLs
    prose_only = re.sub(r"```[\s\S]*?```", "", clean_text)
    prose_visible = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", prose_only)
    prose_chars = len(re.sub(r"\s+", " ", prose_visible).strip())
    prose_lines = len([ln for ln in prose_only.splitlines() if ln.strip()])

    # Determine whether to collapse full prose behind the conclusion card
    is_archive = str(flow or "").strip().lower() == "archive"
    has_todo_items = bool(
        isinstance(todo_payload, dict)
        and todo_payload.get("mode") not in (None, "", "none")
        and (todo_payload.get("steps") or todo_payload.get("options"))
    )
    has_summary_substance = bool(headline and (len(bullets) >= 1 or has_todo_items or prose_chars >= 520))
    long_enough = (
        prose_chars >= COLLAPSE_MIN_PROSE_CHARS
        or (prose_lines >= COLLAPSE_ALT_LINES and prose_chars >= COLLAPSE_ALT_MIN_CHARS)
        or (char_count >= COLLAPSE_TOTAL_CHARS and prose_chars >= 260)
    )
    should_collapse = (not is_archive) and has_summary_substance and long_enough

    return {
        "schema_version": DISTILL_SCHEMA_VERSION,
        "status": out_status,
        "headline": headline,
        "bullets": bullets,
        "todo": todo_payload,
        "should_collapse": should_collapse,
        "char_count": char_count,
        "prose_chars": prose_chars,
        "line_count": line_count,
        "read_sec": read_sec,
        "source": distill_source,
        "auto_decisions": clean_auto,
        "quick_options": quick_options[:3],
        "has_changes": bool(has_changes),
        "artifacts_count": int(artifacts_count or 0),
    }


def ensure_fresh_distill(
    stored: dict[str, Any] | None,
    raw_text: str,
    *,
    flow: str = "brief",
    auto_decisions: list[dict[str, Any]] | None = None,
    has_changes: bool = False,
    artifacts_count: int = 0,
) -> dict[str, Any]:
    """Upgrade legacy v1 heuristic distill blobs on read while preserving structured/auto metadata."""
    if isinstance(stored, dict) and stored.get("headline") is not None:
        ver = int(stored.get("schema_version") or 1)
        src_kind = str(stored.get("source") or "heuristic")
        if ver >= DISTILL_SCHEMA_VERSION:
            return {
                **stored,
                "has_changes": bool(has_changes or stored.get("has_changes")),
                "artifacts_count": int(artifacts_count if artifacts_count else (stored.get("artifacts_count") or 0)),
            }
        if src_kind == "structured":
            raw_qopts = stored.get("quick_options") if isinstance(stored.get("quick_options"), list) else []
            clean_qopts = [
                q for q in raw_qopts
                if isinstance(q, dict) and (
                    str(q.get("kind") or "") == "switch"
                    or not _is_trivial_todo_option(str(q.get("label") or ""), str(q.get("detail") or ""), str(q.get("prompt") or ""))
                )
            ]
            todo_norm = _normalize_todo_payload(
                stored.get("todo") if isinstance(stored.get("todo"), dict) else None,
                fallback_options=clean_qopts if clean_qopts else None,
            )
            deduped_bullets = _dedupe_bullets_against_context(
                stored.get("bullets") if isinstance(stored.get("bullets"), list) else [],
                str(stored.get("headline") or ""),
                todo_norm,
            )
            return {
                **stored,
                "schema_version": DISTILL_SCHEMA_VERSION,
                "bullets": deduped_bullets,
                "quick_options": clean_qopts[:3],
                "todo": todo_norm,
                "has_changes": bool(has_changes or stored.get("has_changes")),
                "artifacts_count": int(artifacts_count if artifacts_count else (stored.get("artifacts_count") or 0)),
            }
        preserved_auto = auto_decisions if auto_decisions is not None else stored.get("auto_decisions")
        return distill_turn_output(
            raw_text,
            status=str(stored.get("status") or "completed"),
            flow=flow,
            auto_decisions=preserved_auto if isinstance(preserved_auto, list) else None,
            has_changes=bool(has_changes or stored.get("has_changes")),
            artifacts_count=int(artifacts_count if artifacts_count else (stored.get("artifacts_count") or 0)),
        )
    return distill_turn_output(
        raw_text,
        flow=flow,
        auto_decisions=auto_decisions,
        has_changes=has_changes,
        artifacts_count=artifacts_count,
    )


_REVIEW_REJECT_SECTION_RE = re.compile(
    r"(?:未满足|返工|缺项|缺失项|待补齐|待修复|待验收|待验证|待确认|待处理|需补齐|需补充|核心问题|阻塞项|重跑.{0,8}补齐|Unmet|Blocking|Action\s+Required)",
    re.I,
)
_REVIEW_PASS_BULLET_RE = re.compile(
    r"^(?:构建与远端已核验|其余改动有证据|已核验|已核实|本机核验事实|本地构建通过|已验证|独立核验依据)",
    re.I,
)
_REVIEW_PENDING_CLAUSE_RE = re.compile(
    r"([^。！？\n]{4,140}?(?:仍待验收|仍待验证|待验收|待实测|尚未迁入|待迁入|待接入|待人工(?:确认|核验|处理)))",
    re.I,
)
_REVIEW_GAP_CLAUSE_RE = re.compile(
    r"(?:验收缺项(?:是|为)[：:]?\s*([^。！？\n]{4,160})|未满足(?:项)?[：:]\s*([^。！？\n]{4,160})|缺少([^。！？\n]{3,140}))",
    re.I,
)
_REVIEW_SYSTEM_ERR_RE = re.compile(
    r"^(?:自动阻断未放行|Grok\s+Bot\s+回执|已手动停止|验收结果格式错误|缺少验收结论|独立验收引擎|执行引擎（[^）]+）返回|交付回读失败|任务已暂停或领取失效|领取已失效|.*阶段超时|.*进程意外退出|.*连接意外断开|.*通信异常|.*无输出或进展|.*单阶段持续超过)",
    re.I,
)


def _review_item_options(title: str, detail: str, *, kind: str = "defect", need_input: bool = False) -> list[dict[str, Any]]:
    combined = f"{title} {detail}"
    is_missing = need_input or bool(_MISSING_INFO_RE.search(combined)) or bool(re.search(r"缺少(?:参数|凭据|账号|配置|权限|目标)", combined))
    is_verify_defer = kind == "pending_verify" or bool(re.search(r"仍待验收|待实测|真实供应商|人工验收|跨段音色|尚未迁入|待迁入", combined))
    if is_verify_defer and not is_missing:
        return [
            {"label": "先按当前可测范围收口，这些项留待后续人工验收", "detail": "不阻塞本次交付，记录为待人工核验项", "recommended": True},
            {"label": "现在补充环境/条件并继续补齐", "detail": "在下方输入框补充说明后继续执行", "recommended": False},
        ]
    if is_missing:
        return [
            {"label": "按我下方补充的参数/说明继续执行", "detail": "在输入框填入具体参数或要求后提交", "recommended": True},
            {"label": "按默认/当前可核验口径先推进", "detail": "跳过缺省项，用现有信息继续完成", "recommended": False},
        ]
    return [
        {"label": "按验收缺项继续修复并重验", "detail": "自动返工补齐该缺项并重新运行验收", "recommended": True},
        {"label": "保留当前结果，暂不继续修改", "detail": "接受现状或稍后再处理该缺项", "recommended": False},
    ]


def extract_review_block_question(
    output: str,
    *,
    asked_by: str = "",
    stage: int = 0,
    need_input: bool = False,
) -> dict[str, Any] | None:
    """Model-agnostic zero-API extractor that turns a blocked review verdict into an interactive Q&A/approve checklist."""
    clean = strip_protocol_blocks(output).strip()
    if not clean or _REVIEW_SYSTEM_ERR_RE.match(clean):
        return None

    items: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _push_item(title: str, detail: str = "", *, item_kind: str = "defect") -> None:
        t_clean = strip_md_inline(title).strip(" ：:。;；-—•")
        t_clean = re.sub(r"^(?:验收结论[：:]?\s*)?(?:未通过|不通过|整体交付未通过)[。：:，,\s]*", "", t_clean).strip()
        if not t_clean or len(t_clean) < 4:
            return
        d_clean = strip_md_inline(detail).strip()
        if d_clean == t_clean:
            d_clean = ""
        dedup_k = re.sub(r"[\s，,。：:；;、\-—`\"'（）()]+", "", t_clean).lower()[:36]
        if not dedup_k or dedup_k in seen_keys:
            return
        seen_keys.add(dedup_k)
        q_suffix = " — 如何安排？" if item_kind == "pending_verify" else " — 如何处理？"
        q_text = t_clean if t_clean.endswith(("？", "?")) else f"{t_clean[:160]}{q_suffix}"
        items.append({
            "id": f"rb{len(items) + 1}",
            "question": q_text,
            "context": d_clean[:320],
            "options": _review_item_options(t_clean, d_clean, kind=item_kind, need_input=need_input),
            "allow_freeform": True,
        })

    # 1. Explicit numbered / bulleted items under unmet / rework / missing headings
    lines = clean.splitlines()
    in_reject_sec = False
    sec_level = 0
    in_fence = False
    for idx, raw in enumerate(lines):
        t = raw.strip()
        if t.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not t:
            continue
        hm = re.match(r"^(#{1,5})\s+(.+)$", t)
        if hm:
            lvl = len(hm.group(1))
            ht = strip_md_inline(hm.group(2))
            if _REVIEW_REJECT_SECTION_RE.search(ht):
                in_reject_sec = True
                sec_level = lvl
            elif lvl <= sec_level:
                in_reject_sec = False
            continue
        if re.match(r"^\*{2}[^*]{2,28}\*{2}[：:]?$", t):
            bt = strip_md_inline(t)
            in_reject_sec = bool(_REVIEW_REJECT_SECTION_RE.search(bt))
            continue
        if in_reject_sec:
            indent = len(raw) - len(raw.lstrip(" "))
            if indent < 2 and re.match(r"^(?:[-*•]|\d+[.、)])\s+", t):
                body = re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", t)
                title_s, det_s = _split_title_detail(body, title_max=120, detail_max=240)
                if title_s and not _REVIEW_PASS_BULLET_RE.match(title_s):
                    _push_item(title_s, det_s, item_kind="defect")
                    if len(items) >= 4:
                        break

    # 2. If no explicit rework section list, inspect top-level bold failure headline + explicit gap/pending clauses
    if not items:
        first_para = next((p.strip() for p in re.split(r"\n\s*\n", clean) if p.strip()), "")
        if first_para:
            # Strip leading markdown heading prefix if any
            fp_plain = strip_md_inline(re.sub(r"^#{1,5}\s+", "", first_para))
            # Check for bold opening sentence (e.g. "**未通过。MAI 弱网重连能补传音频，但会漏掉句末提交。**")
            bm = re.match(r"^\*{2}([^*]{6,180})\*{2}", first_para.strip())
            lead_title = strip_md_inline(bm.group(1)) if bm else fp_plain.split("。", 1)[0]
            gap_m = _REVIEW_GAP_CLAUSE_RE.search(fp_plain)
            gap_detail = next((g.strip() for g in (gap_m.groups() if gap_m else ()) if g and g.strip()), "")
            if lead_title and not _REVIEW_PASS_BULLET_RE.match(lead_title):
                _push_item(lead_title, gap_detail or fp_plain[:240], item_kind="defect")

        # Also check bullet lines that explicitly mention unmet/missing items (e.g. "- **未满足**。...")
        for raw in lines:
            t = raw.strip()
            if not re.match(r"^(?:[-*•]|\d+[.、)])\s+", t):
                continue
            body = re.sub(r"^(?:[-*•]|\d+[.、)])\s+", "", t)
            plain_b = strip_md_inline(body)
            if _REVIEW_PASS_BULLET_RE.match(plain_b):
                # Still check if it ends with a concrete pending-verification clause!
                pm = _REVIEW_PENDING_CLAUSE_RE.search(plain_b)
                if pm and len(items) < 4:
                    _push_item(pm.group(1), "属于需真实环境或人工核验的遗留项", item_kind="pending_verify")
                continue
            if re.match(r"^(?:\*{1,2})?(?:未满足|缺失|缺项|未通过|待补齐|需补充|问题|核心问题)", body):
                title_s, det_s = _split_title_detail(body, title_max=120, detail_max=240)
                if title_s and len(items) < 4:
                    _push_item(title_s, det_s, item_kind="defect")
            elif re.search(r"^\d+[.、)]\s*", t) and re.search(r"缺少|缺失|未通过|请补充|待确认|返工|补齐", plain_b):
                title_s, det_s = _split_title_detail(body, title_max=120, detail_max=240)
                if title_s and len(items) < 4:
                    _push_item(title_s, det_s, item_kind="defect")
            else:
                pm = _REVIEW_PENDING_CLAUSE_RE.search(plain_b)
                if pm and len(items) < 4:
                    _push_item(pm.group(1), "属于需真实环境或人工核验的遗留项", item_kind="pending_verify")

    # 3. Fallback: even a terse rejection like "仍不达标" gets a clean 1-item decision card
    if not items:
        headline, _, _ = _extract_prose_summary_parts(clean)
        fallback_title = headline or strip_md_inline(clean)[:120]
        if not fallback_title:
            return None
        _push_item(fallback_title, strip_md_inline(clean)[:240], item_kind="defect")
        if not items:
            items.append({
                "id": "rb1",
                "question": f"验收未通过：{strip_md_inline(clean)[:120]} — 如何处理？",
                "context": "",
                "options": _review_item_options(clean, "", kind="defect", need_input=need_input),
                "allow_freeform": True,
            })

    first_item = items[0]
    return {
        "kind": "review_block",
        "question": first_item["question"],
        "context": first_item.get("context") or "",
        "options": first_item.get("options") or [],
        "questions": items[:4],
        "allow_freeform": True,
        "asked_by": str(asked_by or "")[:60],
        "stage": int(stage or 0),
        "source": "heuristic",
        "category": "missing_info" if need_input else "decision",
    }
