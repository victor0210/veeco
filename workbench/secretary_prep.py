"""Veeco Secretary (Veeco Bot v4) — Pre-Digestion Engine & Workspace Projection.

Transforms raw multi-source signals (Feishu proxy items, local tasks/candidates,
work tracks, workflow gates, Team inquiries) into unified `bot_matters`:
- Deduplicated by `bot_matter_links` and `source_fingerprint` (e.g., 52 alerts -> 1 matter)
- Clean human-readable titles (strips raw URLs / Markdown links / bot noise)
- L0 zero-token filter gate via `bot_habits(kind='filter')` + Policy Slot
- Explicit `todo/verify` («待验收») isolated from `archived`
- Per-matter dedicated `agent_threads` seeded with conclusion-first briefing
- On-demand briefing without disruptive popups
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from . import agent_core, feishu_proxy, goals_plans, my_workflows, secretary_autonomy as sa, secretary_graph as sg, secretary_store as ss, team, work_tracks
from .secretary_store import maybe_one as one
from .task_titles import task_labels
from .store import Problem, confirm, create_candidate, meta_prefix_rows, now, pack, rows, uid

_URL_RE = re.compile(r"https?://\S+", re.I)
_MD_LINK_RE = re.compile(r"\[([^\]]{1,80})\]\(([^)]+)\)")
_BROKEN_LINK_PREFIX_RE = re.compile(r"\[(?:https?://\S*|链接|分享至会话|标记为垃圾邮件|执行记录|查看详情)[^\]]*\]?(?:\([^)]*\)?)?", re.I)
_QUERY_PARAM_RE = re.compile(r"(?:^|[\s,(:：])[a-zA-Z_][a-zA-Z0-9_]{1,24}=[^\s,)\]]*(?:&[a-zA-Z_][a-zA-Z0-9_]{1,24}=[^\s,)\]]*)*")
_ERR_CODE_RE = re.compile(
    r"((?<![0-9])(?:500|502|503|504|429|405|403|401)(?![0-9])|\btimeout\b|超时|报错|告警|异常|宕机)",
    re.I,
)
_ZERO_ERR_RE = re.compile(
    r"(?:(?:异常|报错|错误|失败|告警)\s*[:：]?\s*0(?:\s*(?:条|个|句|次))?(?=\s|$|[，。,；;｜|])|\b0\s*(?:条|个|句|次)?\s*(?:异常|报错|错误|失败|告警))",
    re.I,
)
_BOT_SENDER_RE = re.compile(
    r"(?:助手|通知|提醒|机器人|\bbot\b|production|正式环境|告警|监控|邮箱|邮件|github|gitlab|jira|sentry|ci/cd|流水线|构建|项目总管)",
    re.I,
)
_VAGUE_SIGNAL_RE = re.compile(r"^(?:帮我审批一下|审批一下|看一下|帮忙看下|这个怎么弄|看下这个)", re.I)


def _extract_real_err_code(text: str) -> re.Match | None:
    """Match genuine error codes/keywords while ignoring zero-error counters like `异常 0 句`."""
    cleaned = _ZERO_ERR_RE.sub(" ", str(text or ""))
    return _ERR_CODE_RE.search(cleaned)


def _dedup_repeated_headline(text: str) -> str:
    """Collapse Feishu card title+body duplication like `Foo Bar Foo Bar…` or `状态码500 接口异常，状态码500`."""
    s = text.strip()
    if len(s) < 8:
        return s
    # Strip redundant leading tag repeated later in the same title (e.g. `状态码500 接口异常，状态码500`)
    m_tag = re.match(r"^([^\s，,。：:]{3,16})\s+(.+)$", s)
    if m_tag and m_tag.group(1) in m_tag.group(2):
        s = m_tag.group(2).strip()
    if len(s) < 12:
        return s
    m = re.match(r"^(.{6,40}?)\s+\1", s)
    if m:
        head = m.group(1).strip()
        rest = s[len(head):].strip()
        if rest.startswith(head):
            return head
    # Also handle truncated second copy (`ABC DEF ABC DE…`)
    words = s.split(" ")
    if len(words) >= 4:
        for k in range(2, len(words) // 2 + 1):
            p1 = " ".join(words[:k])
            p2 = " ".join(words[k:])
            if len(p1) >= 8 and p2 and (p1.startswith(p2.rstrip("…")) or p2.startswith(p1)):
                return p1
    return s


def _strip_raw_noise(raw: str) -> str:
    """Strip URLs, bare query params, Feishu card action links, and markdown noise."""
    s = str(raw or "").strip()

    def _md_repl(m: re.Match) -> str:
        lbl = m.group(1).strip()
        if _URL_RE.match(lbl) or lbl in ("分享至会话", "标记为垃圾邮件", "执行记录", "查看详情", "链接"):
            return " "
        return lbl

    s = re.sub(r"^\s*(?:邮箱助手|系统通知|飞书机器人|告警助手|Vmeg\s*项目总管)[:：·]+\s*", "", s, flags=re.I)
    s = _MD_LINK_RE.sub(_md_repl, s)
    s = _BROKEN_LINK_PREFIX_RE.sub(" ", s)
    s = _URL_RE.sub(" ", s)
    s = _QUERY_PARAM_RE.sub(" ", s)
    s = re.sub(r"\s*---+\s*.*$", "", s)
    s = re.sub(r"\[(?:图片|文件|语音|视频|链接)\]", " ", s)
    s = re.sub(r"[#>*`\[\]]+", " ", s)
    s = re.sub(r"^\s*\d+[.、]\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" ·-—:：,，|｜)）")
    s = _dedup_repeated_headline(s)
    return s


def clean_human_title(
    raw: str,
    *,
    sender: str = "",
    chat_name: str = "",
    max_len: int = 44,
    fallback: str | None = None,
) -> str:
    """Rewrite noisy raw messages / URLs / Markdown links into crisp human titles."""
    s = _strip_raw_noise(raw)
    if not s or s in ("链接", "文档链接", "…"):
        if fallback is not None:
            return fallback
        if chat_name and _BOT_SENDER_RE.search(chat_name):
            s = f"{chat_name}通知汇总"
        else:
            s = f"{chat_name or sender or '飞书'}发来新消息"
    clean_sender = str(sender or "").strip()
    if clean_sender and clean_sender not in s and not _BOT_SENDER_RE.search(clean_sender) and len(clean_sender) <= 10:
        prefix = f"{clean_sender} · "
        avail = max(10, max_len - len(prefix))
        if len(s) > avail:
            s = s[: avail - 1].rstrip() + "…"
        return prefix + s
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


def _extract_feishu_sender(item: dict[str, Any], sr: dict[str, Any] | None = None) -> str:
    """Extract real sender name from feishu_proxy_items + self_review_json."""
    direct = str(item.get("sender_name") or "").strip()
    if direct:
        return direct
    if not isinstance(sr, dict):
        sr = ss.json_loads(item.get("self_review_json"), {})
    if isinstance(sr, dict):
        parts = sr.get("participants")
        if isinstance(parts, list):
            for p in parts:
                ps = str(p or "").strip()
                if ps and ps not in ("我", "自己", "me", "self"):
                    return ps
        cmsgs = sr.get("chat_messages")
        if isinstance(cmsgs, list):
            for cm in reversed(cmsgs):
                if isinstance(cm, dict) and not cm.get("is_self"):
                    snd = str(cm.get("sender") or "").strip()
                    if snd:
                        return snd
    chat_name = str(item.get("chat_name") or "").strip()
    if chat_name:
        return chat_name
    return ""


def _resolve_matter_preview_title(
    m: dict[str, Any],
    cand_map: dict[str, dict[str, Any]],
) -> str:
    """Expand 44-char truncated matter titles for hover preview cards without overriding manual renames."""
    short_title = str(m.get("title") or "").strip()
    if not short_title or not (short_title.endswith("…") or short_title.endswith("...")):
        return ""
    stem = short_title.rstrip("…. ").strip()
    if len(stem) < 8:
        return ""
    fp = str(m.get("source_fingerprint") or "")
    src_id = fp[5:].strip() if fp.startswith(("task:", "cand:")) else ""
    candidates: list[str] = []
    if src_id and src_id in cand_map:
        c = cand_map[src_id]
        goal_title = str(m.get("goal_title") or "").strip()
        if c.get("body"):
            candidates.append(str(c["body"]))
        if c.get("title"):
            raw_ct = str(c["title"])
            if goal_title:
                stripped_ct = goals_plans.strip_goal_title_prefix(raw_ct, goal_title)
                if stripped_ct and stripped_ct != raw_ct:
                    candidates.append(stripped_ct)
            candidates.append(raw_ct)
    digest = str(m.get("digest_md") or "").strip()
    if digest:
        digest_lead = re.sub(r"^(?:正在由\s+\S+\s+推进中|新任务草案待确认)[:：]\s*", "", digest)
        candidates.append(digest_lead)
    for raw_src in candidates:
        cleaned = clean_human_title(raw_src, max_len=180, fallback="")
        if len(cleaned) > len(short_title) and cleaned.startswith(stem):
            return cleaned
    return ""


def _fmt_short_age(ts: int, cur_ts: int) -> str:
    if not ts:
        return ""
    diff = max(0, cur_ts - int(ts))
    if diff < 60:
        return "刚刚"
    if diff < 3600:
        return f"{diff // 60}m"
    if diff < 86400:
        return f"{diff // 3600}h"
    return f"{diff // 86400}天"


def _is_alert_or_bot_item(item: dict[str, Any]) -> bool:
    sr = ss.json_loads(item.get("self_review_json"), {})
    if isinstance(sr, dict) and sr.get("is_bot_source"):
        return True
    hay = f"{item.get('chat_name') or ''} {item.get('sender_name') or ''} {item.get('summary') or ''} {item.get('source_excerpt') or ''}"
    return bool(_BOT_SENDER_RE.search(hay)) or str(item.get("item_kind") or "") == "muted_digest"


def _compute_feishu_fingerprint(item: dict[str, Any]) -> tuple[str, bool]:
    """Compute stable grouping fingerprint `(fp, is_alert_cluster)`.

    Groups:
    - Bot error alerts by `(chat_id, error_code)` so 50+ 500 alerts become 1 matter
    - Bot non-error feeds by `(chat_id, chat_name)`
    - Human P2P DMs by `chat_id` so multi-message bursts from the same colleague merge into 1 matter
    - Human group chats by `(chat_id, sender)` so same speaker's thread merges cleanly
    """
    sr = ss.json_loads(item.get("self_review_json"), {})
    chat_id = str(item.get("chat_id") or item.get("chat_name") or "feishu").strip()
    chat_type = str(item.get("chat_type") or "").strip().lower()
    chat_name = str(item.get("chat_name") or "").strip()
    sender = _extract_feishu_sender(item, sr)
    summary = str(item.get("summary") or item.get("source_excerpt") or "").strip()
    err_m = _extract_real_err_code(summary)
    is_bot = _is_alert_or_bot_item(item)
    if is_bot and err_m:
        code = err_m.group(1).lower()
        key = f"feishu_alert:{chat_id}:{code}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], True
    if is_bot:
        key = f"feishu_bot:{chat_id}:{chat_name or sender or 'bot'}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], False
    if chat_type == "p2p" and chat_id:
        key = f"feishu_p2p:{chat_id}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], False
    if sender:
        key = f"feishu_person:{chat_id}:{sender}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], False
    if chat_id and chat_id != "feishu":
        key = f"feishu_chat:{chat_id}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16], False
    return hashlib.sha256(f"feishu_item:{item.get('id')}".encode("utf-8")).hexdigest()[:16], False


def _match_filter_habits(
    habits: list[dict[str, Any]],
    *,
    line: str,
    source: str,
    sender_kind: str,
    text_hay: str,
) -> tuple[str, dict[str, Any] | None]:
    """Evaluate L0 zero-token filter habits. Returns `(action, matched_habit)`."""
    low = text_hay.lower()
    for h in habits:
        if not h.get("enabled", True) or h.get("kind") != "filter":
            continue
        h_line = str(h.get("line") or "").strip()
        if h_line and line and h_line != line:
            continue
        m = h.get("match") if isinstance(h.get("match"), dict) else {}
        if m.get("source") and m["source"] != source:
            continue
        if m.get("sender_kind") and m["sender_kind"] != sender_kind:
            continue
        kws = [str(k).strip().lower() for k in (m.get("keywords") or []) if str(k).strip()]
        if kws and not any(k in low for k in kws):
            continue
        if not kws and not m.get("sender_kind") and not m.get("source"):
            continue
        act = str(m.get("action") or "digest").strip().lower()
        return act, h
    return "", None


def _line_name_map(db) -> dict[str, str]:
    return {str(r["id"]): str(r["name"] or r["id"]) for r in rows(db, "SELECT id, name FROM lines")}


VERIFY_SOURCE_MANUAL = "manual"
VERIFY_SOURCE_MANUAL_DONE = "manual_done"
VERIFY_SOURCE_SECRETARY_AUTO = "secretary_auto"
VERIFY_SOURCE_IMPLICIT_PASS = "implicit_pass"
VERIFY_SOURCE_DIRECT_QA = "direct_qa"
VERIFY_SOURCE_IGNORED = "ignored"
VERIFY_SOURCE_LABELS = {
    VERIFY_SOURCE_MANUAL: "手动验收",
    VERIFY_SOURCE_MANUAL_DONE: "已完成",
    VERIFY_SOURCE_SECRETARY_AUTO: "智能验收",
    VERIFY_SOURCE_IMPLICIT_PASS: "默许通过",
    VERIFY_SOURCE_DIRECT_QA: "问答直出",
    VERIFY_SOURCE_IGNORED: "已忽略",
}

_EXPLICIT_VERIFY_RE = re.compile(
    r"(?:"
    r"(?:做完|改完|跑完|写完|完成后)(?:后)?(?:请)?(?:先)?(?:等我|留待我|留给我|停在|放进|放到|留着).{0,10}(?:验收|签收)"
    r"|(?:等我|需我|需要我|留待我|必须由我)(?:来)?(?:手动|亲自)?(?:验收|签收)"
    r"|(?:别|不要|勿|先别)自动归档"
    r"|停在待验收|显式验收|手动验收签收|需人工(?:验收|签收)"
    r"|\b(?:manual\s+verify|hold\s+for\s+verify|wait\s+for\s+(?:my\s+)?verify)\b"
    r")",
    re.I,
)

_PENDING_VERIFY_NEG_RE = re.compile(
    r"(?:(?:无|暂无|没有|不含|未发现|不存在)(?:额外|其他|剩余)?(?:待验证|待核验|待验收|待实测|未决)"
    r"|待(?:验证|核验|验收)事项[：:]\s*(?:无|暂无|没有|已全部|全部通过|已闭环)"
    r"|本轮仅(?:澄清|回答|说明|分析|查询)|未改代码|无需(?:人工|额外)(?:核验|验收|实测|操作))",
    re.I,
)

_PENDING_VERIFY_POS_RE = re.compile(
    r"(?:仍待(?:人工)?(?:验收|验证|核验|实测)"
    r"|(?:需|需要|尚待|有待|留待|待)(?:人工|用户|你|真机|真实环境|线上|生产)(?:去|自行|手动)?(?:验收|验证|核验|实测|确认|测试)"
    r"|(?:尚未|暂未|未能|未能在)(?:完成)?(?:真机|真实环境|线上|生产|端到端|实机)(?:验收|验证|核验|实测|测试)"
    r"|(?:待真机实测|待真实环境核验|待线上验证|待人工核验|待人工验收|需真机验证|需人工实测))",
    re.I,
)

_HIGH_RISK_ACTION_RE = re.compile(
    r"(?:执行|帮我|请|立即|开始|进行|完成|处理|修改|改|删|清|推|发|上线|部署|迁移|更换|重置|支付|扣费|充值|下单|购买|订阅|提交|补齐|修复|核对|检查|配置)",
    re.I,
)

_WORK_MUTATION_RE = re.compile(
    r"(?:修改|修复|改动|改一下|改下|改为|改成|换成|替换为|调整|优化|重构|实现|新增|加上|添加|补齐|补充|删除|删掉|移除|去掉|支持|升级|迁移|部署|搭建|创建|编写|写一个|生成|跑一下|执行|提交|合并|联调|排查并修|修一下)",
    re.I,
)

_PURE_QA_CUE_RE = re.compile(
    r"(?:[？?]$|^(?:如何|怎么|怎样|为啥|为什么|请问|帮我查|帮我看看|帮忙看看|看下|看一下|看看|查一下|查查|查询|解释|介绍一下|什么是|啥是|哪儿|哪里|在哪|是不是|能不能|有没有|区别|对比)|(?:怎么用|在哪汇总|在哪里|啥情况|什么情况|是什么意思|怎么做会比较好|怎么说|进展(?:到哪|如何|怎么样)|进度(?:如何|怎么样)|到哪里了))",
    re.I,
)


def normalize_verify_source(raw: str) -> str:
    val = str(raw or "").strip().lower()
    if val in ("secretary_auto", "auto", "smart", "ai", "secretary"):
        return VERIFY_SOURCE_SECRETARY_AUTO
    if val in ("implicit_pass", "implicit", "auto_archive"):
        return VERIFY_SOURCE_IMPLICIT_PASS
    if val in ("direct_qa", "qa", "quick_qa"):
        return VERIFY_SOURCE_DIRECT_QA
    if val in ("manual_done", "mark_done", "done", "complete", "completed"):
        return VERIFY_SOURCE_MANUAL_DONE
    if val in ("ignored", "ignore", "dismiss", "dismissed"):
        return VERIFY_SOURCE_IGNORED
    return VERIFY_SOURCE_MANUAL


def _verify_source_label(source: str) -> str:
    return VERIFY_SOURCE_LABELS.get(str(source or "").strip(), "")


def has_explicit_verify_request(text: str) -> bool:
    return bool(_EXPLICIT_VERIFY_RE.search(str(text or "")))


def _has_pending_manual_verify(delivery: str) -> bool:
    src = str(delivery or "").strip()
    if not src:
        return False
    in_fence = False
    for raw_ln in src.splitlines():
        s = raw_ln.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not s or s.startswith("#"):
            continue
        plain = re.sub(r"[*`_\[\]]+", "", s).strip()
        if not plain or _PENDING_VERIFY_NEG_RE.search(plain):
            continue
        if _PENDING_VERIFY_POS_RE.search(plain):
            return True
    return False


def _has_high_risk_signal(
    title: str,
    body: str,
    criteria: str,
    *,
    flow: str = "",
    target: str = "",
    dispatch_info: dict[str, Any] | None = None,
) -> bool:
    if str(target or "").strip():
        return True
    sigs = (dispatch_info or {}).get("signals") or []
    if isinstance(sigs, list) and any("外部交付目标" in str(x) for x in sigs):
        return True
    from . import turn_distill
    req_text = f"{title}\n{body}\n{criteria}".strip()
    if not req_text or not turn_distill._HIGH_RISK_RE.search(req_text):
        return False
    # Exclude purely conceptual Q&A about high-risk keywords (e.g. "git push --force 有什么风险？")
    if (
        str(flow or "").strip().lower() == "quick"
        and not _HIGH_RISK_ACTION_RE.search(req_text)
        and any(tok in str(title or "") for tok in ("?", "？", "怎么", "什么", "是否", "含义"))
    ):
        return False
    return True


def _is_direct_qa_task(
    title: str,
    body: str,
    *,
    flow: str = "",
    target: str = "",
    dispatch_info: dict[str, Any] | None = None,
    changed_files_count: int = 0,
) -> bool:
    clean_flow = str(flow or "").strip().lower()
    if clean_flow in ("build", "archive") or str(target or "").strip() or int(changed_files_count or 0) > 0:
        return False
    tier = str((dispatch_info or {}).get("tier") or "").strip().upper()
    if clean_flow == "quick" or tier == "L0":
        return True
    clean_title = str(title or "").strip()
    req_text = f"{clean_title}\n{str(body or '').strip()}".strip()
    if not req_text or _WORK_MUTATION_RE.search(req_text):
        return False
    if _PURE_QA_CUE_RE.search(clean_title):
        return True
    from . import smart_routing
    feat = smart_routing.classify_task_features(req_text, flow=clean_flow or "brief")
    return feat.get("domain") == "quick"


def classify_done_task_verification(
    *,
    title: str,
    body: str = "",
    criteria: str = "",
    flow: str = "",
    target: str = "",
    delivery: str = "",
    dispatch_info: dict[str, Any] | None = None,
    explicit_pinned: bool = False,
    policy_mode: str = "tier_a",
    changed_files_count: int = 0,
    external: str = "",
) -> tuple[str, str, str]:
    """Classify a completed task under Veeco Bot verification policy (default Tier A).

    Returns `(disposition, reason_code, reason_label)`:
    - `strict_verify`: high-risk (Tier A) / pending manual verification / explicit request -> `todo/verify`
    - `direct_qa`: pure Q&A / consultation / read-only progress lookup -> `todo/recent_done` buffer (`问答直出`), auto-archives on quota/timeout
    - `implicit_pass`: routine local task -> quiet `todo/recent_done` buffer (`默许通过`), consumes unread reminder on view without vanishing, auto-archives on quota/timeout
    """
    mode = str(policy_mode or "tier_a").strip().lower()
    ext = str(external or "").strip()
    if ext.startswith("goal:") and ext.endswith(":final_review"):
        return ("strict_verify", "goal_final_review", "目标终验")
    req_text = f"{title}\n{body}\n{criteria}"
    if explicit_pinned or has_explicit_verify_request(req_text):
        return ("strict_verify", "explicit", "要求验收")
    if str(flow or "").strip().lower() == "direct":
        return ("direct_qa", "direct_proxy", "直连回复")
    if mode == "all":
        return ("strict_verify", "policy_all", "待验收")
    if _has_pending_manual_verify(delivery):
        return ("strict_verify", "pending_verify", "待核验")
    if mode == "tier_a" and _has_high_risk_signal(
        title,
        body,
        criteria,
        flow=flow,
        target=target,
        dispatch_info=dispatch_info,
    ):
        return ("strict_verify", "high_risk", "高风险")
    if _is_direct_qa_task(
        title,
        body,
        flow=flow,
        target=target,
        dispatch_info=dispatch_info,
        changed_files_count=changed_files_count,
    ):
        return ("direct_qa", "direct_qa", "问答直出")
    return ("implicit_pass", "implicit_pass", "默许通过")


def record_matter_verification(
    db,
    matter_id: str,
    *,
    source: str = VERIFY_SOURCE_MANUAL,
    task_ids: list[str] | None = None,
    stamp: int | None = None,
) -> str:
    """Persist verification provenance (`manual` / `secretary_auto` / `implicit_pass` / `direct_qa`)."""
    clean_src = normalize_verify_source(source)
    ts = now() if stamp is None else int(stamp)
    mid = str(matter_id or "").strip()
    if mid:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:matter:{mid}", clean_src))
        db.execute("DELETE FROM meta WHERE key=?", (f"verify:explicit:matter:{mid}",))
    for raw_tid in (task_ids or []):
        tid = str(raw_tid or "").strip()
        if not tid:
            continue
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{tid}", str(ts)))
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"ack:task:{tid}", str(ts)))
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{tid}", clean_src))
        db.execute("DELETE FROM meta WHERE key=?", (f"verify:explicit:{tid}",))
    return clean_src


def _verify_source_maps(db) -> tuple[dict[str, str], dict[str, str]]:
    matter_sources: dict[str, str] = {}
    task_sources: dict[str, str] = {}
    for r in meta_prefix_rows(db, "verify:matter:"):
        mid = str(r["key"]).removeprefix("verify:matter:")
        val = str(r["value"] or "").strip()
        if mid and val in VERIFY_SOURCE_LABELS:
            matter_sources[mid] = val
    for r in meta_prefix_rows(db, "verify:source:"):
        tid = str(r["key"]).removeprefix("verify:source:")
        val = str(r["value"] or "").strip()
        if tid and val in VERIFY_SOURCE_LABELS:
            task_sources[tid] = val
    return matter_sources, task_sources


def _resolve_matter_verify_source(
    mat: dict[str, Any],
    matter_sources: dict[str, str],
    task_sources: dict[str, str],
) -> str:
    mid = str(mat.get("id") or "")
    if mid in matter_sources:
        return matter_sources[mid]
    fp = str(mat.get("source_fingerprint") or "")
    if fp.startswith("task:"):
        tid = fp[5:].strip()
        if tid in task_sources:
            return task_sources[tid]
    return ""


def _dismiss_note_map(db) -> dict[str, dict[str, Any]]:
    prefix = "matter:dismiss_note:"
    out: dict[str, dict[str, Any]] = {}
    for r in meta_prefix_rows(db, prefix):
        mid = str(r["key"]).removeprefix(prefix).strip()
        if not mid:
            continue
        raw = str(r["value"] or "").strip()
        if not raw:
            continue
        parsed = ss.json_loads(raw, {})
        if isinstance(parsed, dict):
            note = str(parsed.get("note") or "").strip()
            ts = int(parsed.get("ts") or 0)
        else:
            note = raw
            ts = 0
        if note:
            out[mid] = {"note": note, "ts": ts}
    return out


def _get_dismiss_note(db, matter_id: str) -> dict[str, Any]:
    mid = str(matter_id or "").strip()
    if not mid:
        return {"note": "", "ts": 0}
    row = one(db, "SELECT value FROM meta WHERE key=?", (f"matter:dismiss_note:{mid}",))
    if not row or not row.get("value"):
        return {"note": "", "ts": 0}
    raw = str(row["value"]).strip()
    parsed = ss.json_loads(raw, {})
    if isinstance(parsed, dict):
        return {"note": str(parsed.get("note") or "").strip(), "ts": int(parsed.get("ts") or 0)}
    return {"note": raw, "ts": 0}


def _archived_set(db, kind: str) -> set[str]:
    prefix = f"archive:{kind}:"
    return {
        str(r["key"]).removeprefix(prefix)
        for r in meta_prefix_rows(db, prefix)
    }


def _acked_done_set(db) -> set[str]:
    """Return task IDs verified/archived (manual, secretary_auto, implicit_pass, or direct_qa).

    Passive reads (`ack:task:` from opening a session or notch seen) only auto-archive
    routine `implicit_pass` tasks and NEVER clear strict `todo/verify` tasks.
    """
    prefix = "ack:done:"
    return {
        str(r["key"]).removeprefix(prefix)
        for r in meta_prefix_rows(db, prefix)
    }


def _seen_task_map(db) -> dict[str, int]:
    """Return `{task_id: seen_timestamp}` from passive reads (`ack:task:`)."""
    prefix = "ack:task:"
    out: dict[str, int] = {}
    for r in meta_prefix_rows(db, prefix):
        tid = str(r["key"]).removeprefix(prefix)
        if not tid:
            continue
        try:
            out[tid] = int(r["value"] or 0)
        except (TypeError, ValueError):
            out[tid] = 1
    return out


def _explicit_verify_sets(db) -> tuple[set[str], set[str]]:
    """Return `(explicit_task_ids, explicit_matter_ids)` pinned by user for strict verification."""
    t_ids: set[str] = set()
    m_ids: set[str] = set()
    for r in meta_prefix_rows(db, "verify:explicit:"):
        k = str(r["key"])
        if k.startswith("verify:explicit:matter:"):
            mid = k.removeprefix("verify:explicit:matter:")
            if mid:
                m_ids.add(mid)
        else:
            tid = k.removeprefix("verify:explicit:")
            if tid:
                t_ids.add(tid)
    return t_ids, m_ids


_ACTIVE_RESEARCH_TASK_STATUSES = frozenset({"queued", "running", "waiting", "blocked", "publishing", "remote"})
_ALERT_COVERAGE_META_PREFIX = "alert_research_covered:"


def _alert_coverage_key(line_id: str, fp: str) -> str:
    clean_fp = str(fp or "").strip()
    if not clean_fp:
        return ""
    return f"{_ALERT_COVERAGE_META_PREFIX}{str(line_id or '').strip()}:{clean_fp}"


def _write_alert_research_coverage(
    db,
    line_id: str,
    fp: str,
    *,
    task_id: str,
    matter_id: str = "",
    covered_until: int = 0,
) -> dict[str, Any]:
    key = _alert_coverage_key(line_id, fp)
    prev_row = one(db, "SELECT value FROM meta WHERE key=?", (key,)) if key else None
    prev = ss.json_loads(prev_row["value"], {}) if prev_row else {}
    if not isinstance(prev, dict):
        prev = {}
    next_ts = max(int(covered_until or 0), int(prev.get("covered_until") or 0))
    record = {
        "task_id": str(task_id or ""),
        "matter_id": str(matter_id or prev.get("matter_id") or ""),
        "covered_until": next_ts,
    }
    if key:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, pack(record)))
    return record


def _record_alert_research_coverage(
    db,
    mat: dict[str, Any],
    task_id: str,
    stamp: int,
) -> dict[str, Any] | None:
    line_id = str(mat.get("line") or "").strip()
    fp = str(mat.get("source_fingerprint") or "").strip()
    if not fp or fp.startswith(("task:", "cand:", "track:", "team:")):
        item = one(
            db,
            """SELECT i.* FROM bot_matter_links l
               JOIN feishu_proxy_items i ON i.id = l.source_id
               WHERE l.matter_id = ? AND l.source_kind = 'feishu_item'
               ORDER BY i.updated_at DESC LIMIT 1""",
            (mat["id"],),
        )
        if not item:
            return None
        fp_i, is_alert = _compute_feishu_fingerprint(dict(item))
        if not is_alert or not fp_i:
            return None
        fp = fp_i
        line_id = str(item.get("target_line_id") or line_id).strip()
    mx_row = one(
        db,
        """SELECT MAX(i.updated_at) AS mx FROM bot_matter_links l
           JOIN feishu_proxy_items i ON i.id = l.source_id
           WHERE l.matter_id = ? AND l.source_kind = 'feishu_item'""",
        (mat["id"],),
    )
    covered_until = max(int(stamp or 0), int((mx_row or {}).get("mx") or 0))
    return _write_alert_research_coverage(
        db,
        line_id,
        fp,
        task_id=task_id,
        matter_id=str(mat["id"]),
        covered_until=covered_until,
    )


def _load_alert_research_coverage_map(db) -> dict[tuple[str, str], dict[str, Any]]:
    cov_map: dict[tuple[str, str], dict[str, Any]] = {}
    for r in meta_prefix_rows(db, _ALERT_COVERAGE_META_PREFIX):
        key = str(r.get("key") or "")
        rest = key[len(_ALERT_COVERAGE_META_PREFIX):]
        line_id, sep, fp = rest.rpartition(":")
        if not sep or not fp:
            continue
        parsed = ss.json_loads(r.get("value"), {})
        if isinstance(parsed, dict) and parsed.get("task_id"):
            cov_map[(line_id, fp)] = parsed
    # Backfill legacy & unrecorded alert-research tasks (pre-fbc6d4e `task` links and `research_task` links).
    try:
        legacy_rows = rows(
            db,
            """SELECT l.matter_id, l.source_kind, t.id AS task_id, t.status, t.created, t.updated
               FROM bot_matter_links l
               JOIN tasks t ON t.id = l.source_id
               JOIN candidates c ON c.id = t.id
               WHERE l.source_kind = 'research_task'
                  OR (l.source_kind = 'task' AND c.source = 'veeco-secretary' AND c.external LIKE 'sec:%')
               ORDER BY t.created DESC""",
        )
    except Exception:
        legacy_rows = []
    for row in legacy_rows:
        item = one(
            db,
            """SELECT i.* FROM bot_matter_links lf
               JOIN feishu_proxy_items i ON i.id = lf.source_id
               WHERE lf.matter_id = ? AND lf.source_kind = 'feishu_item'
               ORDER BY i.updated_at DESC LIMIT 1""",
            (row["matter_id"],),
        )
        if not item:
            continue
        fp_i, is_alert_i = _compute_feishu_fingerprint(dict(item))
        if not is_alert_i or not fp_i:
            continue
        lid_i = str(item.get("target_line_id") or "").strip()
        if (lid_i, fp_i) in cov_map:
            continue
        cov_ts = max(int(row.get("updated") or 0), int(row.get("created") or 0), int(item.get("updated_at") or 0))
        cov_map[(lid_i, fp_i)] = _write_alert_research_coverage(
            db,
            lid_i,
            fp_i,
            task_id=str(row["task_id"]),
            matter_id=str(row["matter_id"]),
            covered_until=cov_ts,
        )
    return cov_map


def _sync_feishu_items(db, filter_habits: list[dict[str, Any]], cur_ts: int) -> None:
    try:
        human_rows = rows(
            db,
            "SELECT * FROM feishu_proxy_items WHERE status IN ('pending','researching') AND COALESCE(item_kind,'') != 'muted_digest' ORDER BY updated_at DESC LIMIT 200",
        )
        muted_rows = rows(
            db,
            "SELECT * FROM feishu_proxy_items WHERE status IN ('pending','researching') AND item_kind = 'muted_digest' ORDER BY updated_at DESC LIMIT 120",
        )
        fp_rows = human_rows + muted_rows
    except Exception:
        return
    if not fp_rows:
        return

    clusters: dict[tuple[str, str], list[dict[str, Any]]] = {}
    cluster_flags: dict[tuple[str, str], bool] = {}
    for item in fp_rows:
        line_id = str(item.get("target_line_id") or "").strip()
        fp, is_alert = _compute_feishu_fingerprint(item)
        key = (line_id, fp)
        clusters.setdefault(key, []).append(item)
        cluster_flags[key] = is_alert

    _QUESTION_REQ_RE = re.compile(r"[?？]|(?:请问|能不能|有没有|帮忙|有空|确认一下|帮我|合了没|合并了没|看一下|看下)", re.I)
    alert_cov_map = _load_alert_research_coverage_map(db)

    for (line_id, fp), group in clusters.items():
        is_alert = cluster_flags[(line_id, fp)]
        cov_cutoff = 0
        if is_alert:
            cov = alert_cov_map.get((line_id, fp))
            if cov and cov.get("task_id"):
                cov_tid = str(cov["task_id"])
                t_cov = one(db, "SELECT id, status, created, updated FROM tasks WHERE id=?", (cov_tid,))
                t_cov_st = str((t_cov or {}).get("status") or "")
                if t_cov and t_cov_st in _ACTIVE_RESEARCH_TASK_STATUSES:
                    newest_cov_ts = max(int(x.get("updated_at") or 0) for x in group)
                    _write_alert_research_coverage(
                        db,
                        line_id,
                        fp,
                        task_id=cov_tid,
                        matter_id=str(cov.get("matter_id") or ""),
                        covered_until=max(int(cov.get("covered_until") or 0), newest_cov_ts),
                    )
                    stale_alert = ss.find_matter_by_fingerprint(db, line_id, fp)
                    if stale_alert and stale_alert.get("bucket") != "archived":
                        db.execute(
                            "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', actions_json=?, revision=revision+1, updated_at=? WHERE id=?",
                            (pack([{"id": "open_task", "label": "查看排查任务", "style": "primary", "task_id": cov_tid}]), cur_ts, stale_alert["id"]),
                        )
                    continue
                cov_cutoff = max(
                    int(cov.get("covered_until") or 0),
                    int((t_cov or {}).get("updated") or 0),
                    int((t_cov or {}).get("created") or 0),
                )
                group = [x for x in group if int(x.get("updated_at") or 0) > cov_cutoff]
                if not group:
                    stale_alert = ss.find_matter_by_fingerprint(db, line_id, fp)
                    if stale_alert and stale_alert.get("bucket") != "archived":
                        db.execute(
                            "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
                            (cur_ts, stale_alert["id"]),
                        )
                    continue

        # Pick the richest lead item (prefer explicit reply draft / key points / direct question over casual side-comments)
        def _lead_rank(x: dict[str, Any]) -> tuple[int, int, int, int, int]:
            x_sr = ss.json_loads(x.get("self_review_json"), {})
            x_kind = str(x.get("item_kind") or "").strip().lower()
            x_sr_reply = str(x_sr.get("reply_draft") or "").strip() if isinstance(x_sr, dict) else ""
            has_draft = 1 if (x_sr_reply or (x_kind == "reply_draft" and str(x.get("draft_body") or "").strip())) else 0
            s_clean = _strip_raw_noise(str(x.get("summary") or ""))
            is_q = 1 if (len(s_clean) >= 4 and _QUESTION_REQ_RE.search(s_clean)) else 0
            has_text = 1 if len(s_clean) >= 4 else 0
            subst = 1 if len(s_clean) >= 10 else 0
            return (has_draft, is_q, subst, has_text, int(x.get("updated_at") or 0))

        lead = max(group, key=_lead_rank)
        newest_ts = max(int(x.get("updated_at") or cur_ts) for x in group)
        is_bot = _is_alert_or_bot_item(lead)
        sr = ss.json_loads(lead.get("self_review_json"), {})
        sender = _extract_feishu_sender(lead, sr)
        chat_name = str(lead.get("chat_name") or "").strip()
        raw_summary = str(lead.get("summary") or lead.get("source_excerpt") or "").strip()
        clean_summary = _strip_raw_noise(raw_summary) or clean_human_title(raw_summary, chat_name=chat_name, max_len=140)
        lead_kind = str(lead.get("item_kind") or "").strip().lower()
        sr_reply = str(sr.get("reply_draft") or "").strip() if isinstance(sr, dict) else ""
        raw_draft = str(lead.get("draft_body") or "").strip()
        # Never treat internal task_proposal / context_note / muted_digest bodies as outbound Feishu reply drafts
        if lead_kind == "task_proposal":
            draft_body = sr_reply
            task_brief = raw_draft
        elif lead_kind in ("context_note", "muted_digest"):
            draft_body = sr_reply
            task_brief = ""
        else:
            draft_body = raw_draft or sr_reply
            task_brief = ""
        pri_raw = str(sr.get("priority") or "").lower() if isinstance(sr, dict) else ""
        key_points = [str(k).strip() for k in (sr.get("key_points") or []) if str(k).strip()] if isinstance(sr, dict) else []
        cnt = len(group)

        # Build clean title & meta
        err_m = _extract_real_err_code(raw_summary)
        if is_alert and cnt >= 2 and err_m:
            title = clean_human_title(f"{chat_name or '监控'} {err_m.group(1)} 报错告警", max_len=42)
            meta = f"{cnt}条"
        elif cnt >= 2:
            headline_src = key_points[0] if (key_points and len(key_points[0]) >= 6 and not is_bot) else raw_summary
            title = clean_human_title(headline_src, sender=sender, chat_name=chat_name, max_len=42)
            meta = f"{cnt}条"
        else:
            title = clean_human_title(raw_summary, sender=sender, chat_name=chat_name, max_len=42)
            meta = _fmt_short_age(newest_ts, cur_ts)

        hay = " ".join([
            title, raw_summary, chat_name, sender,
            " ".join(str(x.get("summary") or "")[:60] for x in group[:4]),
        ])
        sender_kind = "app_bot" if is_bot else "human"
        hab_act, matched_hab = _match_filter_habits(
            filter_habits, line=line_id, source="feishu", sender_kind=sender_kind, text_hay=hay
        )

        # Determine bucket & sub_bucket
        if hab_act == "mute":
            bucket, sub_bucket, pri_score = "info", "muted", 15
        elif hab_act == "digest":
            bucket, sub_bucket, pri_score = "info", "digest", 35
        elif hab_act in ("urgent", "promote_action"):
            bucket, sub_bucket, pri_score = "todo", "urgent", 92
        elif is_bot and err_m and cnt >= 3 and re.search(r"500|502|503|宕机|故障|p0", hay, re.I):
            bucket, sub_bucket, pri_score = "todo", "urgent", 90
        elif is_bot or str(lead.get("item_kind") or "") == "muted_digest" or pri_raw == "fyi":
            bucket, sub_bucket, pri_score = "info", "digest", 35
        elif str(lead.get("status") or "") == "researching":
            bucket, sub_bucket, pri_score = "tracking", "running", 70
        elif pri_raw == "urgent":
            bucket, sub_bucket, pri_score = "todo", "urgent", 88
        else:
            bucket, sub_bucket, pri_score = "todo", "decision", 80

        if matched_hab:
            db.execute("UPDATE bot_habits SET hit_count=hit_count+1 WHERE id=?", (matched_hab["id"],))

        # Detect missing context / vague prompt -> never offer risky 1-click send!
        is_vague = bool(_VAGUE_SIGNAL_RE.search(raw_summary)) and not draft_body
        needs_gap_warning = is_vague or (isinstance(sr, dict) and bool(sr.get("missing_context")))

        if is_alert and cnt >= 2 and err_m and bucket == "todo":
            digest_md = (
                f"来自「{chat_name or sender or '告警源'}」的同类告警已自动归并（共 **{cnt} 条**）：{clean_summary[:140]}。\n\n"
                f"建议先派后端只读排查根因并回报，确认后再决定是否修复或回滚。"
            )
            actions = [
                {"id": "assign_research", "label": "派 Agent 只读排查", "style": "primary"},
                {"id": "mark_done", "label": "已完成", "style": "secondary"},
                {"id": "snooze", "label": "暂时挂起", "style": "ghost"},
                {"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True},
                {"id": "mute_similar", "label": "静默此类", "style": "ghost"},
            ]
        elif needs_gap_warning:
            digest_md = (
                f"**{sender or chat_name or '对方'}** 发来消息：{clean_summary[:160]}。\n\n"
                f"当前缺少明确指向的目标页面或背景依据，暂未生成外发按钮；请先在下方补充意图或让我只读查阅相关上下文。"
            )
            actions = [
                {"id": "assign_research", "label": "先只读查上下文", "style": "primary"},
                {"id": "mark_done", "label": "已完成", "style": "secondary"},
                {"id": "snooze", "label": "暂时挂起", "style": "ghost"},
                {"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True},
            ]
        elif bucket == "info":
            if cnt >= 2:
                digest_md = (
                    f"已归并 **{cnt} 条** 来自「{chat_name or sender or '飞书'}」的低优先通知：{clean_summary[:180]}。"
                )
            else:
                digest_md = (
                    f"来自「{chat_name or sender or '飞书'}」的低优先通知：{clean_summary[:180]}。"
                )
            actions = [
                {"id": "rescue", "label": "捞回待处理", "style": "secondary"},
                {"id": "mark_done", "label": "已完成", "style": "secondary"},
                {"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True},
            ]
        else:
            who = sender or chat_name or "飞书"
            brief_preview = f"\n\n**建议跟进要点：**\n{task_brief[:240]}" if task_brief else ""
            draft_preview = f"\n\n**已拟定回复草稿：**\n{draft_body[:260]}" if draft_body else ""
            if cnt >= 2:
                seen_snips: list[str] = []
                for x in sorted(group, key=lambda r: int(r.get("updated_at") or 0)):
                    sn = clean_human_title(
                        str(x.get("summary") or x.get("source_excerpt") or ""),
                        max_len=64,
                        fallback="",
                    )
                    if sn and sn not in seen_snips:
                        seen_snips.append(sn)
                if not seen_snips:
                    seen_snips.append(clean_summary[:64] or "发来新消息或附件")
                bullets = "\n".join(f"- {s}" for s in seen_snips[:5])
                digest_md = f"**{who}** 连续发来 **{cnt} 条** 相关消息，已合并为同一事项：\n\n{bullets}{brief_preview}{draft_preview}"
            else:
                digest_md = f"**{who}**：{clean_summary[:200]}{brief_preview}{draft_preview}"
            actions = []
            if draft_body:
                actions.append({"id": "send_feishu", "label": "发送回复", "style": "primary", "proxy_item_id": str(lead["id"]), "draft_body": draft_body})
            actions.append({"id": "assign_research", "label": "转任务跟进", "style": "primary" if (task_brief and not draft_body) else "secondary"})
            actions.append({"id": "mark_done", "label": "已完成", "style": "secondary"})
            actions.append({"id": "snooze", "label": "暂时挂起", "style": "ghost"})
            actions.append({"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True})

        if is_alert:
            for action in actions:
                if action["id"] == "assign_research":
                    action["research_project"] = True

        chronological_group = sorted(group, key=lambda r: int(r.get("updated_at") or 0))
        evidence = [
            {
                "label": f"{_extract_feishu_sender(x) or x.get('chat_name') or '飞书'} · {_fmt_short_age(int(x.get('updated_at') or cur_ts), cur_ts)}",
                "detail": str(x.get("source_excerpt") or x.get("summary") or "")[:240],
                "source_kind": "feishu_item",
                "source_id": str(x["id"]),
            }
            for x in chronological_group[-8:]
        ]

        # Find existing matter by fingerprint first (preferred unified cluster), else by link (only if same/empty fp)
        existing = ss.find_matter_by_fingerprint(db, line_id, fp)
        if not existing:
            for x in group:
                cand_ex = ss.find_matter_by_link(db, "feishu_item", str(x["id"]))
                if is_alert and cov_cutoff > 0 and cand_ex and cand_ex.get("bucket") == "archived":
                    continue
                if cand_ex and (not cand_ex.get("source_fingerprint") or cand_ex.get("source_fingerprint") == fp or not is_bot):
                    existing = cand_ex
                    break

        if existing and is_alert:
            # A workspace refresh must preserve the user's pending dispatch decision.
            pending = next((a for a in existing["actions"] if a["id"] == "confirm_task"), None)
            if pending and one(db, "SELECT id FROM candidates WHERE id=? AND status='pending'",
                               (pending.get("candidate_id"),)):
                actions = existing["actions"]
                bucket, sub_bucket, meta = "todo", "decision", existing["one_line_meta"]

        mat = ss.upsert_matter(
            db,
            matter_id=existing["id"] if existing else "",
            line=line_id,
            bucket=bucket,
            sub_bucket=sub_bucket,
            title=title,
            one_line_meta=meta,
            digest_md=digest_md,
            evidence=evidence,
            actions=actions,
            source_count=cnt,
            source_fingerprint=fp,
            priority_score=pri_score,
            updated_at=newest_ts,
            preserve_manual_bucket=True,
        )
        if is_alert and cov_cutoff > 0:
            db.execute(
                """DELETE FROM bot_matter_links
                   WHERE matter_id = ? AND source_kind = 'feishu_item'
                     AND source_id IN (SELECT id FROM feishu_proxy_items WHERE updated_at <= ?)""",
                (mat["id"], cov_cutoff),
            )
        # Consolidate any stale split matters previously linked to individual feishu_items in this cluster
        group_ids = [str(x["id"]) for x in group]
        if group_ids:
            ph = ",".join("?" for _ in group_ids)
            stale_mids = [
                str(r["matter_id"])
                for r in rows(
                    db,
                    f"SELECT DISTINCT matter_id FROM bot_matter_links WHERE source_kind='feishu_item' AND source_id IN ({ph}) AND matter_id != ?",
                    tuple(group_ids) + (mat["id"],),
                )
            ]
            if stale_mids:
                db.execute(
                    f"DELETE FROM bot_matter_links WHERE source_kind='feishu_item' AND source_id IN ({ph}) AND matter_id != ?",
                    tuple(group_ids) + (mat["id"],),
                )
                for smid in stale_mids:
                    rem = one(db, "SELECT COUNT(*) AS c FROM bot_matter_links WHERE matter_id=?", (smid,))
                    if not rem or int(rem["c"] or 0) == 0:
                        db.execute(
                            "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', updated_at=? WHERE id=? AND bucket!='archived'",
                            (cur_ts, smid),
                        )
        for idx, x in enumerate(group):
            ss.link_source_to_matter(db, mat["id"], "feishu_item", str(x["id"]), role="primary" if x["id"] == lead["id"] else "evidence")


def _sync_local_tasks_and_candidates(db, filter_habits: list[dict[str, Any]], cur_ts: int) -> None:
    archived_tasks = _archived_set(db, "task")
    archived_cands = _archived_set(db, "candidate")
    acked_done = _acked_done_set(db)
    goal_titles = {str(r["id"]): str(r["title"] or "").strip() for r in rows(db, "SELECT id, title FROM goals")}

    # 1. Pending candidates -> todo / decision
    for c in rows(db, "SELECT * FROM candidates WHERE status='pending' ORDER BY created DESC LIMIT 80"):
        cid = str(c["id"])
        if cid in archived_cands:
            continue
        research_owner = ss.find_matter_by_link(db, "research_candidate", cid)
        if research_owner and research_owner.get("bucket") != "archived":
            stale_cand_mat = ss.find_matter_by_link(db, "candidate", cid) or ss.find_matter_by_fingerprint(
                db, str(c.get("line") or ""), f"cand:{cid}"
            )
            if stale_cand_mat and stale_cand_mat["id"] != research_owner["id"] and stale_cand_mat.get("bucket") != "archived":
                db.execute(
                    "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
                    (cur_ts, stale_cand_mat["id"]),
                )
            continue
        existing = ss.find_matter_by_link(db, "candidate", cid)
        c_line = str(c.get("line") or "")
        raw_c_title = str(c.get("title") or "待确认任务")
        c_goal_title = goal_titles.get(str(c.get("goal") or "").strip(), "")
        if c_goal_title:
            raw_c_title = goals_plans.strip_goal_title_prefix(raw_c_title, c_goal_title)
        title = clean_human_title(raw_c_title, max_len=44)
        body = str(c.get("body") or c.get("criteria") or "等待你确认后启动执行").strip()
        draft_detail = (body[:4000].rstrip() + "…") if len(body) > 4000 else body
        criteria = str(c.get("criteria") or "").strip()
        ev_items = [{"label": "任务草案", "detail": draft_detail, "source_kind": "candidate", "source_id": cid}]
        if criteria and criteria != body and criteria not in body:
            crit_detail = (criteria[:1200].rstrip() + "…") if len(criteria) > 1200 else criteria
            ev_items.append({"label": "验收标准", "detail": crit_detail, "source_kind": "candidate", "source_id": cid})
        pri = 82 if str(c.get("priority") or "").lower() in ("urgent", "high") else 72
        sub = "urgent" if str(c.get("priority") or "").lower() == "urgent" else "decision"
        mat = ss.upsert_matter(
            db,
            matter_id=existing["id"] if existing else "",
            line=c_line,
            bucket="todo",
            sub_bucket=sub,
            title=title,
            one_line_meta=_fmt_short_age(int(c.get("created") or cur_ts), cur_ts),
            digest_md=f"新任务草案待确认：{draft_detail}",
            evidence=ev_items,
            actions=[
                {"id": "confirm_task", "label": "确认并启动", "style": "primary", "candidate_id": cid, "version": int(c.get("version") or 1)},
                {"id": "mark_done", "label": "已完成", "style": "secondary"},
                {"id": "snooze", "label": "暂时挂起", "style": "ghost"},
                {"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True},
            ],
            source_fingerprint=f"cand:{cid}",
            priority_score=pri,
            updated_at=int(c.get("created") or cur_ts),
            preserve_manual_bucket=True,
        )
        ss.link_source_to_matter(db, mat["id"], "candidate", cid)
        _sync_matter_seed_briefing_msg(db, mat)

    # Archive stale `cand:<cid>` matters whose candidates were ignored, archived, or removed without becoming a task
    stale_cand_rows = rows(
        db,
        """SELECT m.id
           FROM bot_matters m
           LEFT JOIN candidates c ON c.id = SUBSTR(m.source_fingerprint, 6)
           WHERE m.bucket != 'archived'
             AND m.source_fingerprint LIKE 'cand:%'
             AND (
                 c.id IS NULL
                 OR c.status = 'ignored'
                 OR (c.status != 'pending' AND NOT EXISTS (SELECT 1 FROM tasks t WHERE t.id = c.id))
                 OR EXISTS (SELECT 1 FROM meta mt WHERE mt.key = ('archive:candidate:' || c.id) AND mt.value != '')
             )""",
    )
    for scr in stale_cand_rows:
        db.execute(
            "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
            (cur_ts, scr["id"]),
        )

    # 2. Local tasks -> tracking / todo(urgent|decision|verify|recent_done) / archived
    # Ensure every workline gets up to its 60 most recent visible completed tasks (excluding pure chat threads)
    # while keeping all active (non-done) tasks in sync regardless of global volume.
    if archived_tasks:
        arch_fps = [f"task:{tid}" for tid in archived_tasks]
        for idx in range(0, len(arch_fps), 100):
            chunk = arch_fps[idx : idx + 100]
            ph_a = ",".join("?" for _ in chunk)
            db.execute(
                f"UPDATE bot_matters SET bucket='archived', sub_bucket='archived', updated_at=? "
                f"WHERE bucket != 'archived' AND source_fingerprint IN ({ph_a})",
                (cur_ts, *chunk),
            )
    t_rows = rows(
        db,
        """WITH ranked_tasks AS (
               SELECT t.id, t.line, c.goal, c.external, c.title, c.body, c.criteria, c.flow, c.target, t.status, t.reason, c.agent, t.revision,
                      d.body AS delivery, t.created, t.updated,
                      COALESCE((SELECT MAX(tc.files_count) FROM task_turn_changes tc WHERE tc.task=t.id), 0) AS changed_files_count,
                      CASE WHEN t.status = 'done'
                                AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key = 'archive:task:' || t.id AND m.value != '')
                           THEN ROW_NUMBER() OVER (
                               PARTITION BY t.line,
                                            CASE WHEN t.status = 'done'
                                                      AND NOT EXISTS (SELECT 1 FROM meta m WHERE m.key = 'archive:task:' || t.id AND m.value != '')
                                                 THEN 1 ELSE 0 END
                               ORDER BY t.updated DESC, t.id DESC
                           )
                           ELSE 0 END AS done_rn
               FROM tasks t JOIN candidates c ON c.id=t.id
               LEFT JOIN deliveries d ON d.task=t.id
           )
           SELECT id, line, goal, external, title, body, criteria, flow, target, status, reason, agent, revision,
                  delivery, created, updated, changed_files_count
           FROM ranked_tasks
           WHERE status != 'done'
              OR (done_rn > 0 AND done_rn <= 60)
           ORDER BY CASE WHEN status != 'done' THEN 0 ELSE 1 END ASC, done_rn ASC, updated DESC
           LIMIT 500""",
    )
    goal_statuses: dict[str, str] = {}
    goal_updated_at: dict[str, int] = {}
    try:
        from . import goals_plans as _gp_reconcile
        _gp_reconcile.reconcile_verified_review_goals(db, stamp=cur_ts)
    except Exception:
        pass
    try:
        for gr in rows(db, "SELECT goal, status, updated FROM goal_specs"):
            gid_k = str(gr["goal"])
            goal_statuses[gid_k] = str(gr.get("status") or "")
            goal_updated_at[gid_k] = int(gr.get("updated") or 0)
    except Exception:
        pass
    seen_tasks = _seen_task_map(db)
    explicit_tasks, explicit_matters = _explicit_verify_sets(db)
    # Auto-clean leftover verify / recent_done task matters belonging to already-done or archived goals
    # (even if older than the top-60 done_rn window), unless explicitly reopened after goal completion.
    try:
        stale_goal_mats = rows(
            db,
            """SELECT m.id, m.updated_at AS mat_updated, c.id AS task_id, gs.status AS goal_status, gs.updated AS goal_updated
               FROM bot_matters m
               JOIN candidates c ON m.source_fingerprint = ('task:' || c.id)
               JOIN goal_specs gs ON gs.goal = c.goal
               WHERE m.bucket != 'archived'
                 AND m.sub_bucket IN ('verify', 'recent_done')
                 AND gs.status IN ('done', 'archived')""",
        )
        for sm in stale_goal_mats:
            sm_id = str(sm["id"])
            sm_tid = str(sm["task_id"])
            reopened_after_goal = (
                (sm_tid in explicit_tasks or sm_id in explicit_matters)
                and int(sm.get("mat_updated") or 0) > int(sm.get("goal_updated") or 0)
            )
            if not reopened_after_goal and sm_tid not in running_daemon_tids:
                db.execute(
                    "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
                    (cur_ts, sm_id),
                )
                record_matter_verification(db, sm_id, source=VERIFY_SOURCE_MANUAL, task_ids=[sm_tid], stamp=cur_ts)
    except Exception:
        pass
    from . import bot_hub, daemons as _daemons_sync, smart_routing
    disp_map = smart_routing.task_dispatch_map(db)
    daemon_sum_map = _daemons_sync.summary_by_task(db)
    running_daemon_tids = {tid for tid, info in daemon_sum_map.items() if int(info.get("running_count") or 0) > 0}
    vp_cfg = (bot_hub.get_config(db).get("verify_policy") or {})
    vp_mode = str(vp_cfg.get("mode") or "tier_a").strip().lower()
    vp_hours = int(vp_cfg.get("auto_archive_hours") or 24)
    max_recent_items = max(1, min(50, int(vp_cfg.get("max_recent_items") or 20)))
    auto_archive_secs = max(3600, vp_hours * 3600)
    # Tasks already nested as child nodes inside another active multi-node DAG matter
    # OR explicitly attached via `task_collab_parent` to an active parent task should not duplicate as standalone rows.
    nested_task_ids: set[str] = {
        str(r["linked_task_id"])
        for r in rows(
            db,
            """SELECT DISTINCT n.linked_task_id
               FROM bot_task_nodes n
               JOIN bot_matters m ON m.id = n.matter_id
               WHERE n.linked_task_id != ''
                 AND m.bucket != 'archived'
                 AND COALESCE(m.source_fingerprint, '') != ('task:' || n.linked_task_id)""",
        )
        if r.get("linked_task_id")
    }
    nested_done_task_ids: set[str] = set(nested_task_ids) | {
        str(r["linked_task_id"])
        for r in rows(
            db,
            """SELECT DISTINCT n.linked_task_id
               FROM bot_task_nodes n
               JOIN bot_matters m ON m.id = n.matter_id
               WHERE n.linked_task_id != ''
                 AND COALESCE(m.source_fingerprint, '') != ('task:' || n.linked_task_id)""",
        )
        if r.get("linked_task_id")
    }
    active_task_ids_set = {str(r["id"]) for r in t_rows if str(r["id"]) not in archived_tasks}
    try:
        from . import collab
        parent_map = collab.collab_parent_map(db)
        for child_tid, pinfo in parent_map.items():
            pid = str(pinfo.get("parent_task_id") or "")
            if pid and pid not in archived_tasks:
                nested_done_task_ids.add(child_tid)
                if pid in active_task_ids_set:
                    pmat = ss.find_matter_by_link(db, "task", pid)
                    if not pmat or pmat.get("bucket") != "archived":
                        nested_task_ids.add(child_tid)
    except Exception:
        pass

    for t in t_rows:
        tid = str(t["id"])
        existing = ss.find_matter_by_link(db, "task", tid) or ss.find_matter_by_link(db, "candidate", tid)
        st = str(t.get("status") or "")
        if tid in nested_task_ids or (st == "done" and tid in nested_done_task_ids):
            if existing and existing.get("bucket") != "archived" and existing.get("source_fingerprint") == f"task:{tid}":
                db.execute("UPDATE bot_matters SET bucket='archived', sub_bucket='archived', updated_at=? WHERE id=?", (cur_ts, existing["id"]))
            continue
        if tid in archived_tasks:
            if existing and existing["bucket"] != "archived":
                db.execute("UPDATE bot_matters SET bucket='archived', sub_bucket='archived', updated_at=? WHERE id=?", (cur_ts, existing["id"]))
            continue

        t_line = str(t.get("line") or "")
        reason = str(t.get("reason") or "")
        raw_t_title = str(t.get("title") or "未命名任务")
        t_goal_title = goal_titles.get(str(t.get("goal") or "").strip(), "")
        if t_goal_title:
            raw_t_title = goals_plans.strip_goal_title_prefix(raw_t_title, t_goal_title)
        title = clean_human_title(raw_t_title, max_len=44)
        ts = int(t.get("updated") or t.get("created") or cur_ts)
        delivery = str(t.get("delivery") or "").strip()

        if st == "done":
            deliv_clean = re.sub(r"[#>*`\[\]]+", " ", delivery)
            deliv_clean = re.sub(r"\s+", " ", deliv_clean).strip()
            has_live_daemon = tid in running_daemon_tids
            if tid in acked_done and not has_live_daemon:
                if existing:
                    if existing["bucket"] != "archived" or (t_goal_title and existing.get("title") != title):
                        db.execute(
                            "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', title=?, one_line_meta='', updated_at=? WHERE id=?",
                            (title, ts, existing["id"]),
                        )
                else:
                    mat = ss.upsert_matter(
                        db,
                        matter_id="",
                        line=t_line,
                        bucket="archived",
                        sub_bucket="archived",
                        title=title,
                        one_line_meta="",
                        digest_md=deliv_clean[:260] or "历史任务已完成交付。",
                        evidence=[{"label": f"交付结果 · {t.get('agent') or 'Agent'}", "detail": deliv_clean[:280] or "已完成", "source_kind": "task", "source_id": tid}],
                        actions=[
                            {"id": "reject_rework", "label": "打回继续改", "style": "secondary", "task_id": tid},
                        ],
                        source_fingerprint=f"task:{tid}",
                        priority_score=35,
                        updated_at=ts,
                        preserve_manual_bucket=False,
                    )
                    ss.link_source_to_matter(db, mat["id"], "task", tid)
                continue
            # Preserve already-archived historical matters unless a newer delivery arrived after archiving
            if existing and existing["bucket"] == "archived" and int(existing.get("updated_at") or 0) >= ts:
                continue
            is_explicit_pinned = (tid in explicit_tasks) or bool(existing and str(existing.get("id") or "") in explicit_matters)
            t_goal_id = str(t.get("goal") or "").strip()
            if not is_explicit_pinned and not has_live_daemon and t_goal_id and goal_statuses.get(t_goal_id) in ("done", "archived"):
                if existing and existing["bucket"] != "archived":
                    db.execute(
                        "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', title=?, one_line_meta='', updated_at=? WHERE id=?",
                        (title, cur_ts, existing["id"]),
                    )
                    record_matter_verification(db, existing["id"], source=VERIFY_SOURCE_MANUAL, task_ids=[tid], stamp=cur_ts)
                continue
            disp_info = disp_map.get(tid) if isinstance(disp_map, dict) else None
            disposition, reason_code, reason_label = classify_done_task_verification(
                title=str(t.get("title") or ""),
                body=str(t.get("body") or ""),
                criteria=str(t.get("criteria") or ""),
                flow=str(t.get("flow") or ""),
                target=str(t.get("target") or ""),
                delivery=delivery,
                dispatch_info=disp_info,
                explicit_pinned=is_explicit_pinned,
                policy_mode=vp_mode,
                changed_files_count=int(t.get("changed_files_count") or 0),
                external=str(t.get("external") or ""),
            )

            # Class 1 & 2: Pure Q&A («问答直出») & Routine local delivery («默许通过»)
            # Both enter the unbadged «近期完成» (`todo/recent_done`) quota buffer (up to `max_recent_items` within `vp_hours`),
            # so consuming an unread notification on view dims the unread dot WITHOUT evicting the task from the right rail.
            if disposition in ("direct_qa", "implicit_pass"):
                is_qa = disposition == "direct_qa"
                v_src = VERIFY_SOURCE_DIRECT_QA if is_qa else VERIFY_SOURCE_IMPLICIT_PASS
                ev_prefix = "问答结果" if is_qa else "交付结果"
                is_expired = (cur_ts - ts) >= auto_archive_secs and not has_live_daemon
                if is_expired:
                    arch_fallback = "问答已直接回复。" if is_qa else "常规交付已默许通过并自动归档。"
                    mat = ss.upsert_matter(
                        db,
                        matter_id=existing["id"] if existing else "",
                        line=t_line,
                        bucket="archived",
                        sub_bucket="archived",
                        title=title,
                        one_line_meta="",
                        digest_md=deliv_clean[:260] or arch_fallback,
                        evidence=[{"label": f"{ev_prefix} · {t.get('agent') or 'Agent'}", "detail": deliv_clean[:280] or "已完成", "source_kind": "task", "source_id": tid}],
                        actions=[
                            {"id": "reject_rework", "label": "打回继续改", "style": "secondary", "task_id": tid},
                        ],
                        source_fingerprint=f"task:{tid}",
                        priority_score=30 if is_qa else 40,
                        updated_at=ts,
                        preserve_manual_bucket=False,
                    )
                    ss.link_source_to_matter(db, mat["id"], "task", tid)
                    verify_stamp = ts if (cur_ts - ts) > 24 * 3600 else cur_ts
                    record_matter_verification(db, mat["id"], source=v_src, task_ids=[tid], stamp=verify_stamp)
                    continue
                rd_tag = "问答直出" if is_qa else "默许通过"
                mat = ss.upsert_matter(
                    db,
                    matter_id=existing["id"] if existing else "",
                    line=t_line,
                    bucket="todo",
                    sub_bucket="recent_done",
                    title=title,
                    one_line_meta=_fmt_short_age(ts, cur_ts),
                    digest_md=f"已完成交付（{rd_tag} · 保留最近 {max_recent_items} 条 / {vp_hours}h 后自动归档）：\n\n{deliv_clean[:260] or '已完成交付，点击查看完整正文。'}",
                    evidence=[{"label": f"{ev_prefix} · {t.get('agent') or 'Agent'}", "detail": deliv_clean[:280] or "已完成", "source_kind": "task", "source_id": tid}],
                    actions=[
                        {"id": "archive", "label": "立即归档", "style": "secondary", "task_id": tid},
                        {"id": "reopen_verify", "label": "移入待验收", "style": "secondary", "task_id": tid},
                        {"id": "reject_rework", "label": "打回继续改", "style": "secondary", "task_id": tid},
                    ],
                    source_fingerprint=f"task:{tid}",
                    priority_score=35 if is_qa else 40,
                    updated_at=ts,
                    preserve_manual_bucket=False,
                )
                ss.link_source_to_matter(db, mat["id"], "task", tid)
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{tid}", v_src))
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:matter:{mat['id']}", v_src))
                continue

            # Class 3: Strict «待验收» (high_risk / pending_verify / explicit / policy_all)
            # Only surface recent 24h deliveries in 待验收 unless explicitly pinned; older ones archive into history
            if not is_explicit_pinned and not has_live_daemon and (cur_ts - ts) > 24 * 3600:
                if existing:
                    if existing["sub_bucket"] == "verify" and not existing.get("thread_id"):
                        db.execute("UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', updated_at=? WHERE id=?", (ts, existing["id"]))
                else:
                    mat = ss.upsert_matter(
                        db,
                        matter_id="",
                        line=t_line,
                        bucket="archived",
                        sub_bucket="archived",
                        title=title,
                        one_line_meta="",
                        digest_md=deliv_clean[:260] or "历史任务已完成交付。",
                        evidence=[{"label": f"交付结果 · {t.get('agent') or 'Agent'}", "detail": deliv_clean[:280] or "已完成", "source_kind": "task", "source_id": tid}],
                        actions=[
                            {"id": "reject_rework", "label": "打回继续改", "style": "secondary", "task_id": tid},
                        ],
                        source_fingerprint=f"task:{tid}",
                        priority_score=35,
                        updated_at=ts,
                        preserve_manual_bucket=False,
                    )
                    ss.link_source_to_matter(db, mat["id"], "task", tid)
                continue
            digest_prefix = {
                "high_risk": "【高风险】任务已完成交付，待你验收签字：",
                "pending_verify": "【留尾待核验】交付中仍含待人工核验项，待你验收签字：",
                "explicit": "【显式要求验收】任务已完成交付，待你验收签字：",
                "goal_final_review": "【目标终验】终验核对已完成，验收通过后将自动标记目标达成：",
            }.get(reason_code, "任务已完成交付，待你验收签字：")
            mat = ss.upsert_matter(
                db,
                matter_id=existing["id"] if existing else "",
                line=t_line,
                bucket="todo",
                sub_bucket="verify",
                title=title,
                one_line_meta=reason_label or "待验收",
                digest_md=f"{digest_prefix}\n\n{deliv_clean[:260] or '已完成交付，点击查看完整正文。'}",
                evidence=[{"label": f"交付结果 · {t.get('agent') or 'Agent'}", "detail": deliv_clean[:280] or "已完成", "source_kind": "task", "source_id": tid}],
                actions=[
                    {"id": "accept", "label": "验收通过并归档", "style": "primary", "task_id": tid},
                    {"id": "reject_rework", "label": "打回继续改", "style": "secondary", "task_id": tid},
                ],
                source_fingerprint=f"task:{tid}",
                priority_score=65,
                updated_at=ts,
                preserve_manual_bucket=False,
            )
            ss.link_source_to_matter(db, mat["id"], "task", tid)
            continue

        if st == "blocked":
            bucket, sub, meta, pri = "tracking", "blocked", "卡住", 91
            digest_md = f"任务执行受阻：{reason or '需要人工介入或补充权限'}。"
            from .store import requires_manual_acp_recovery
            actions = [
                {"id": "open_task" if requires_manual_acp_recovery(reason) else "retry_task",
                 "label": "进入原节点恢复" if requires_manual_acp_recovery(reason) else "重试执行",
                 "style": "primary", "task_id": tid},
                {"id": "snooze", "label": "暂时挂起", "style": "secondary"},
            ]
        elif st == "waiting" and db.execute("SELECT 1 FROM meta WHERE key=?", ("task_rework_intent:"+tid,)).fetchone():
            from . import task_queue
            has_rework = bool(task_queue.list_queue(db, tid))
            bucket, sub, meta, pri = ("tracking", "running", "返工待调度", 75) if has_rework else ("todo", "decision", "等待返工要求", 84)
            digest_md = "已保留原交付。本轮已有返工指令，等待调度。" if has_rework else "已保留原交付。请补充具体返工要求，收到后开始新一轮。"
            actions = [{"id": "open_task", "label": "查看任务" if has_rework else "补充返工要求", "style":"primary", "task_id":tid}]
        elif st == "waiting" and reason in ("plan_confirm", "agent_question"):
            bucket, sub, meta, pri = "todo", "decision", "待拍板", 84
            digest_md = "Agent 正在等待你确认执行方案或回答关键问题。"
            actions = [{"id": "open_task", "label": "进入处理", "style": "primary", "task_id": tid}]
        elif st in ("running", "queued", "publishing", "remote", "waiting"):
            bucket, sub, meta, pri = "tracking", "running", "单任务", 75
            # If matter already has multi-task DAG nodes, preserve its N/M meta and blocked state
            if existing:
                ncnt = one(db, "SELECT COUNT(*) AS tot, SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS dn, SUM(CASE WHEN status='blocked' THEN 1 ELSE 0 END) AS blk FROM bot_task_nodes WHERE matter_id=?", (existing["id"],))
                if ncnt and int(ncnt["tot"] or 0) >= 2:
                    meta = f"{int(ncnt['dn'] or 0)}/{int(ncnt['tot'] or 0)}"
                    if int(ncnt["blk"] or 0) > 0:
                        sub = "blocked"
                        pri = 91
            digest_md = f"正在由 {t.get('agent') or 'Agent'} 推进中：{reason or str(t.get('body') or '')[:180]}"
            actions = [
                {"id": "open_task", "label": "打开完整会话", "style": "secondary", "task_id": tid},
            ]
        elif st == "paused":
            if existing and existing.get("bucket") != "archived":
                db.execute(
                    "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
                    (ts, existing["id"]),
                )
            continue
        else:
            continue

        mat = ss.upsert_matter(
            db,
            matter_id=existing["id"] if existing else "",
            line=t_line,
            bucket=bucket,
            sub_bucket=sub,
            title=title,
            one_line_meta=meta,
            digest_md=digest_md,
            evidence=[{"label": f"执行引擎 · {t.get('agent') or 'Agent'}", "detail": str(t.get("body") or reason or "")[:240], "source_kind": "task", "source_id": tid}],
            actions=actions,
            source_fingerprint=f"task:{tid}",
            priority_score=pri,
            updated_at=ts,
            preserve_manual_bucket=False,
        )
        ss.link_source_to_matter(db, mat["id"], "task", tid)

    # Enforce «近期完成» (`todo/recent_done`) quota & window: keep up to `max_recent_items` (default 20)
    # unpinned items within `auto_archive_secs` (default 24h); overflow/expired items slide into `archived`.
    active_rd_rows = rows(
        db,
        """SELECT id, line, source_fingerprint, updated_at, created_at
           FROM bot_matters
           WHERE bucket='todo' AND sub_bucket='recent_done'
           ORDER BY updated_at DESC, created_at DESC, id DESC""",
    )
    if active_rd_rows:
        from . import store as _st_pins
        pins_map = _st_pins.pin_map(db)
        matter_vs, task_vs = _verify_source_maps(db)
        kept_unpinned = 0
        for om in active_rd_rows:
            om_ts = int(om.get("updated_at") or om.get("created_at") or cur_ts)
            is_pinned_rd = _resolve_matter_pinned_at(om, pins_map) > 0
            if is_pinned_rd:
                continue
            om_fp = str(om.get("source_fingerprint") or "")
            om_tid = om_fp[5:].strip() if om_fp.startswith("task:") else ""
            if om_tid and om_tid in running_daemon_tids:
                continue
            is_expired_rd = (cur_ts - om_ts) >= auto_archive_secs
            if not is_expired_rd and kept_unpinned < max_recent_items:
                kept_unpinned += 1
                continue
            om_id = str(om["id"])
            om_src = _resolve_matter_verify_source(om, matter_vs, task_vs) or VERIFY_SOURCE_IMPLICIT_PASS
            db.execute(
                "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
                (om_ts, om_id),
            )
            record_matter_verification(db, om_id, source=om_src, task_ids=[om_tid] if om_tid else [], stamp=om_ts)


def _archive_stale_track_matter(db, trk_id: str, cur_ts: int) -> None:
    """Archive any standalone `track:<id>` matter card once deduplicated, excluded, or closed."""
    tid = str(trk_id or "").strip()
    if not tid:
        return
    stale = one(
        db,
        "SELECT id, bucket FROM bot_matters WHERE source_fingerprint=? AND bucket != 'archived'",
        (f"track:{tid}",),
    )
    if stale:
        db.execute(
            """UPDATE bot_matters
               SET bucket='archived', sub_bucket='archived', one_line_meta='',
                   revision=revision+1, updated_at=?
               WHERE id=?""",
            (cur_ts, stale["id"]),
        )


def _find_matter_by_thread_id(db, thread_id: str) -> dict[str, Any] | None:
    """Find an existing non-track matter that already owns `thread_id`."""
    tid = str(thread_id or "").strip()
    if not tid:
        return None
    row = one(
        db,
        """SELECT * FROM bot_matters
           WHERE thread_id=? AND source_fingerprint NOT LIKE 'track:%'
           ORDER BY (CASE WHEN bucket='archived' THEN 1 ELSE 0 END), updated_at DESC
           LIMIT 1""",
        (tid,),
    )
    return ss.hydrate_matter(row) if row else None


def _close_leaked_auto_track(db, trk: dict[str, Any], cur_ts: int, reason: str) -> None:
    """Auto-close a leaked internal/duplicate auto work_track so radar & Bot stay consistent."""
    if str(trk.get("origin") or "manual") != "auto":
        return
    trk_id = str(trk.get("id") or "").strip()
    if not trk_id:
        return
    try:
        db.execute(
            """UPDATE work_tracks
               SET track_state='done', next_action='', auto_reason=?,
                   last_extracted_at=?, revision=revision+1, updated=?, closed_at=?
               WHERE id=? AND origin='auto' AND track_state NOT IN ('done','cancelled')""",
            (reason, cur_ts, cur_ts, cur_ts, trk_id),
        )
    except Exception:
        pass


def _sync_work_tracks_and_team(db, cur_ts: int) -> None:
    # 1. Work tracks (deduplicated against linked tasks & matter threads, excluding internal Bot chats)
    try:
        t_res = work_tracks.list_tracks(db, include_done=False)
        tracks = t_res.get("tracks") or []
    except Exception:
        tracks = []

    synced_track_ids: set[str] = set()
    for trk in tracks:
        trk_id = str(trk.get("id") or "")
        ekind = str(trk.get("entity_kind") or "")
        eid = str(trk.get("entity_id") or "")
        if ekind == "task" and eid:
            # Already represented by the task's matter -> link instead of creating duplicate card!
            task_mat = ss.find_matter_by_link(db, "task", eid)
            if not task_mat:
                raw_tm = one(db, "SELECT * FROM bot_matters WHERE source_fingerprint=? LIMIT 1", (f"task:{eid}",))
                task_mat = ss.hydrate_matter(raw_tm) if raw_tm else None
            if task_mat:
                ss.link_source_to_matter(db, task_mat["id"], "work_track", trk_id, role="evidence")
                _archive_stale_track_matter(db, trk_id, cur_ts)
                continue
        if ekind == "thread" and eid:
            # Deduplicate threads already owned by an existing task/feishu/team matter
            owner_mat = _find_matter_by_thread_id(db, eid)
            if owner_mat:
                ss.link_source_to_matter(db, owner_mat["id"], "work_track", trk_id, role="evidence")
                _close_leaked_auto_track(db, trk, cur_ts, "该会话已归属对应任务事项，已自动合并去重")
                _archive_stale_track_matter(db, trk_id, cur_ts)
                continue
            # Exclude internal Veeco Bot main thread & Bot Group member threads
            if work_tracks.is_internal_bot_or_matter_thread(db, eid):
                _close_leaked_auto_track(db, trk, cur_ts, "内部 Bot/群组主会话，已自动移出未竟追踪")
                _archive_stale_track_matter(db, trk_id, cur_ts)
                continue
        existing = ss.find_matter_by_link(db, "work_track", trk_id)
        if not existing and trk_id:
            raw_ex = one(db, "SELECT * FROM bot_matters WHERE source_fingerprint=? LIMIT 1", (f"track:{trk_id}",))
            existing = ss.hydrate_matter(raw_ex) if raw_ex else None
        t_state = str(trk.get("state") or "active")
        if t_state == "waiting_me":
            bucket, sub, meta, pri = "todo", "decision", "待拍板", 78
        elif t_state in ("waiting_ext", "waiting_other"):
            bucket, sub, meta, pri = "tracking", "waiting_ext", _fmt_short_age(int(trk.get("updated") or cur_ts), cur_ts), 66
        elif t_state == "hold":
            bucket, sub, meta, pri = "tracking", "followup", "暂缓", 62
        else:
            # Passive unfinished radar items have no live Agent running -> keep distinct from `running` ("Agent 执行中")
            bucket, sub, meta, pri = "tracking", "followup", "追踪中", 68
        title = clean_human_title(str(trk.get("title") or "未竟追踪"), max_len=44)
        summary = str(trk.get("next_action") or trk.get("progress_summary") or "持续盯办中").strip()
        mat = ss.upsert_matter(
            db,
            matter_id=existing["id"] if existing else "",
            line=str(trk.get("line") or ""),
            bucket=bucket,
            sub_bucket=sub,
            title=title,
            one_line_meta=meta,
            digest_md=summary[:240],
            evidence=[{"label": "未竟追踪", "detail": summary[:240], "source_kind": "work_track", "source_id": trk_id}],
            actions=[
                {"id": "accept", "label": "标记完结", "style": "secondary", "track_id": trk_id},
                {"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True},
            ],
            source_fingerprint=f"track:{trk_id}",
            priority_score=pri,
            updated_at=int(trk.get("last_activity_at") or trk.get("updated") or cur_ts),
            preserve_manual_bucket=True,
        )
        ss.link_source_to_matter(db, mat["id"], "work_track", trk_id)
        synced_track_ids.add(trk_id)

    # Retire any remaining standalone `track:*` matters whose underlying work_track is closed
    try:
        open_track_mats = rows(
            db,
            "SELECT id, source_fingerprint FROM bot_matters WHERE bucket != 'archived' AND source_fingerprint LIKE 'track:%'",
        )
        for tm in open_track_mats:
            fp_tid = str(tm["source_fingerprint"] or "")[6:].strip()
            if not fp_tid or fp_tid in synced_track_ids:
                continue
            tr_row = one(db, "SELECT track_state FROM work_tracks WHERE id=?", (fp_tid,))
            if tr_row and str(tr_row["track_state"] or "") in ("done", "cancelled"):
                db.execute(
                    """UPDATE bot_matters
                       SET bucket='archived', sub_bucket='archived', one_line_meta='',
                           revision=revision+1, updated_at=?
                       WHERE id=?""",
                    (cur_ts, tm["id"]),
                )
    except Exception:
        pass

    # 2. Team inquiries
    try:
        inqs = rows(
            db,
            "SELECT * FROM team_inquiries WHERE status IN ('pending','draft','sent','waiting','reply_received') ORDER BY updated_at DESC LIMIT 60",
        )
    except Exception:
        inqs = []
    for inq in inqs:
        iid = str(inq["id"])
        existing = ss.find_matter_by_link(db, "team_inquiry", iid)
        st = str(inq.get("status") or "")
        direction = str(inq.get("direction") or "")
        if st == "reply_received":
            bucket, sub, meta, pri = "todo", "verify", "收到答复", 79
        elif direction == "outbound" and st in ("sent", "waiting"):
            bucket, sub, meta, pri = "tracking", "waiting_ext", _fmt_short_age(int(inq.get("updated_at") or cur_ts), cur_ts), 67
        else:
            bucket, sub, meta, pri = "todo", "decision", "Team", 77
        title = clean_human_title(str(inq.get("subject") or inq.get("question") or "同事协同问询"), max_len=44)
        body = str(inq.get("question") or inq.get("answer") or "").strip()
        mat = ss.upsert_matter(
            db,
            matter_id=existing["id"] if existing else "",
            line=str(inq.get("line") or ""),
            bucket=bucket,
            sub_bucket=sub,
            title=title,
            one_line_meta=meta,
            digest_md=body[:240],
            evidence=[{"label": "Team 协同", "detail": body[:240], "source_kind": "team_inquiry", "source_id": iid}],
            actions=[
                {"id": "accept", "label": "确认闭环", "style": "primary", "inquiry_id": iid},
                {"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True},
            ],
            source_fingerprint=f"team:{iid}",
            priority_score=pri,
            updated_at=int(inq.get("updated_at") or cur_ts),
            preserve_manual_bucket=True,
        )
        ss.link_source_to_matter(db, mat["id"], "team_inquiry", iid)


import threading as _threading
import time as _time

_SYNC_STATE_LOCK = _threading.Lock()
_MATTERS_SYNC_STATE: dict[str, tuple[Any, float]] = {}
_MATTERS_SYNC_SAFETY_TTL = 15.0


def _store_sync_version(store) -> Any:
    fp_fn = getattr(store, "db_fingerprint", None)
    if callable(fp_fn):
        return fp_fn()
    return getattr(store, "write_version", 0)


def sync_matters_if_needed(store, *, store_root: Path | None = None, force: bool = False) -> bool:
    """Run ``sync_matters_from_sources`` in a short write transaction only when DB state changed
    since the last sync (or an active tracking SLA timeout has just elapsed).
    Avoids acquiring SQLite's global write lock on clean GET polls."""
    cache_key = str(getattr(store, "path", id(store)))
    root = store_root or getattr(store, "root", None)
    now_m = _time.monotonic()
    if not force:
        wv = _store_sync_version(store)
        with _SYNC_STATE_LOCK:
            prev = _MATTERS_SYNC_STATE.get(cache_key)
        if prev is not None and prev[0] == wv and (now_m - prev[1]) < _MATTERS_SYNC_SAFETY_TTL:
            with store.read() as db:
                has_overdue = db.execute(
                    "SELECT 1 FROM bot_matters WHERE bucket='tracking' AND sub_bucket='running' "
                    "AND sla_timeout_at > 0 AND sla_timeout_at < ? LIMIT 1",
                    (now(),),
                ).fetchone()
            if not has_overdue:
                return False
    with store.tx() as db:
        sync_matters_from_sources(db, store_root=root)
    wv_after = _store_sync_version(store)
    with _SYNC_STATE_LOCK:
        _MATTERS_SYNC_STATE[cache_key] = (wv_after, _time.monotonic())
    return True


def sync_matters_from_sources(db, *, store_root: Path | None = None) -> None:
    """Synchronize all active sources into `bot_matters` with L0 filter habits & auto-projected DAGs."""
    cur_ts = now()
    filter_habits = ss.list_habits(db, kind="filter", enabled_only=True)
    _sync_feishu_items(db, filter_habits, cur_ts)
    _sync_local_tasks_and_candidates(db, filter_habits, cur_ts)
    _sync_work_tracks_and_team(db, cur_ts)
    # Check SLA timeouts on tracking matters
    db.execute(
        """UPDATE bot_matters
           SET sub_bucket='blocked', one_line_meta='已超时', priority_score=MAX(priority_score, 90)
           WHERE bucket='tracking' AND sub_bucket='running' AND sla_timeout_at > 0 AND sla_timeout_at < ?""",
        (cur_ts,),
    )
    # Eagerly project multi-node DAGs for active tracking & recently completed verify / recent_done matters
    try:
        active_tracking = ss.list_matters(db, bucket="tracking", include_archived=False, limit=40)
        verify_matters = ss.list_matters(db, bucket="todo", sub_bucket="verify", include_archived=False, limit=20)
        recent_done_matters = ss.list_matters(db, bucket="todo", sub_bucket="recent_done", include_archived=False, limit=20)
        sg.ensure_auto_projected_graphs(db, active_tracking + verify_matters + recent_done_matters)
    except Exception:
        pass


def apply_filter_habits_to_existing_matters(db) -> int:
    """Re-evaluate existing non-archived matters against current enabled filter habits."""
    habits = ss.list_habits(db, kind="filter", enabled_only=True)
    if not habits:
        return 0
    changed = 0
    for m in ss.list_matters(db, include_archived=False, limit=300):
        hay = f"{m['title']} {m['digest_md']} {m['one_line_meta']}"
        act, _ = _match_filter_habits(habits, line=m["line"], source="", sender_kind="", text_hay=hay)
        if not act:
            continue
        target_b, target_sub = m["bucket"], m["sub_bucket"]
        if act == "mute":
            target_b, target_sub = "info", "muted"
        elif act == "digest":
            target_b, target_sub = "info", "digest"
        elif act in ("urgent", "promote_action"):
            target_b, target_sub = "todo", "urgent"
        if (target_b, target_sub) != (m["bucket"], m["sub_bucket"]):
            db.execute(
                "UPDATE bot_matters SET bucket=?, sub_bucket=?, updated_at=? WHERE id=?",
                (target_b, target_sub, now(), m["id"]),
            )
            changed += 1
    return changed


# ── Workspace View & On-Demand Briefing ──────────────────────────────────────

def _attach_node_previews(db, matters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Attach stage-grouped relational tree & compact child-node previews for tracking matters."""
    if not matters:
        return matters
    mids = [m["id"] for m in matters]
    ph = ",".join("?" for _ in mids)
    all_nodes = rows(
        db,
        f"""SELECT id, matter_id, stage_idx, stage_label, slug, title, status, runner, error_summary, progress_text, linked_task_id, sort_order
            FROM bot_task_nodes WHERE matter_id IN ({ph})
            ORDER BY stage_idx ASC, sort_order ASC, id ASC""",
        tuple(mids),
    )
    by_mid: dict[str, list[dict[str, Any]]] = {}
    for nd in all_nodes:
        nd_clean = dict(nd)
        clean_slug = sg._sanitize_node_display_slug(
            str(nd_clean.get("slug") or ""),
            str(nd_clean.get("title") or ""),
            str(nd_clean.get("stage_label") or ""),
            str(nd_clean.get("id") or ""),
        )
        if clean_slug != nd_clean.get("slug"):
            nd_clean["slug"] = clean_slug
            if sg._TS_HASH_NAME_RE.search(str(nd_clean.get("title") or "")) or sg._UUID_ARTIFACT_NAME_RE.search(str(nd_clean.get("title") or "")):
                nd_clean["title"] = clean_slug
        if nd_clean.get("error_summary"):
            nd_clean["error_summary"] = sg._strip_md_plain(str(nd_clean["error_summary"]), first_line_only=True, max_len=160)
        cbadge = sg._derive_node_collab_badge(db, nd_clean)
        if cbadge:
            nd_clean["collab_badge"] = cbadge
        by_mid.setdefault(str(nd_clean["matter_id"]), []).append(nd_clean)

    def _status_prio(n: dict[str, Any]) -> tuple[int, int, int]:
        st = str(n.get("status") or "waiting")
        rank = {"blocked": 0, "failed": 0, "running": 1, "paused": 2, "waiting": 3, "done": 4}.get(st, 5)
        return (rank, int(n.get("stage_idx") or 0), int(n.get("sort_order") or 0))

    out: list[dict[str, Any]] = []
    for m in matters:
        item = dict(m)
        nodes = by_mid.get(m["id"], [])
        tot = len(nodes)
        if tot >= 2:
            done_n = sum(1 for n in nodes if n["status"] == "done")
            run_n = sum(1 for n in nodes if n["status"] == "running")
            blk_n = sum(1 for n in nodes if n["status"] in ("blocked", "failed"))
            wait_n = sum(1 for n in nodes if n["status"] in ("waiting", "paused"))

            # Build causal stage-ordered hierarchy (`tree_stages`) for left sidebar tree
            stages_map: dict[int, dict[str, Any]] = {}
            for nd in nodes:
                sidx = int(nd.get("stage_idx") or 0)
                slbl = str(nd.get("stage_label") or f"{sidx + 1:02d} 阶段 {sidx + 1}")
                clean_lbl = re.sub(r"^\d+\s*", "", slbl).strip() or slbl
                stg = stages_map.get(sidx)
                if stg is None:
                    stg = {
                        "stage_idx": sidx,
                        "stage_label": slbl,
                        "clean_label": clean_lbl,
                        "total": 0,
                        "done": 0,
                        "running": 0,
                        "blocked": 0,
                        "waiting": 0,
                        "nodes": [],
                    }
                    stages_map[sidx] = stg
                stg["total"] += 1
                nst = str(nd.get("status") or "waiting")
                if nst == "done":
                    stg["done"] += 1
                elif nst == "running":
                    stg["running"] += 1
                elif nst in ("blocked", "failed"):
                    stg["blocked"] += 1
                else:
                    stg["waiting"] += 1
                stg["nodes"].append(nd)

            tree_stages: list[dict[str, Any]] = []
            for sidx in sorted(stages_map.keys()):
                stg = stages_map[sidx]
                if stg["blocked"] > 0:
                    stg["status"] = "blocked"
                elif stg["running"] > 0:
                    stg["status"] = "running"
                elif stg["done"] == stg["total"] and stg["total"] > 0:
                    stg["status"] = "done"
                else:
                    stg["status"] = "waiting"
                tree_stages.append(stg)

            # Backward-compatible flat `preview_nodes` (priority-picked, then presented in causal stage order)
            prio_sorted = sorted(nodes, key=_status_prio)
            running_nodes = [n for n in prio_sorted if n["status"] == "running"]
            picked_ids: set[str] = set()
            if running_nodes:
                max_r_stg = max(int(n["stage_idx"]) for n in running_nodes)
                lead_running = next((n for n in running_nodes if int(n["stage_idx"]) == max_r_stg), running_nodes[0])
                picked_ids.add(lead_running["id"])
            for n in prio_sorted:
                if len(picked_ids) >= 4:
                    break
                picked_ids.add(n["id"])
            preview = [n for n in nodes if n["id"] in picked_ids]
            rest_nodes = [n for n in nodes if n["id"] not in picked_ids]
            rest_n = len(rest_nodes)
            r_done = sum(1 for n in rest_nodes if n["status"] == "done")
            r_run = sum(1 for n in rest_nodes if n["status"] == "running")
            r_blk = sum(1 for n in rest_nodes if n["status"] in ("blocked", "failed"))
            r_wait = sum(1 for n in rest_nodes if n["status"] in ("waiting", "paused"))
            summary_bits: list[str] = []
            if r_done:
                summary_bits.append(f"{r_done} 完成")
            if r_run:
                summary_bits.append(f"{r_run} 执行")
            if r_blk:
                summary_bits.append(f"{r_blk} 卡住")
            if r_wait:
                summary_bits.append(f"{r_wait} 等待")
            collab_nodes = [n for n in nodes if isinstance(n.get("collab_badge"), dict)]
            item["is_multi_task"] = True
            item["node_stats"] = {"total": tot, "done": done_n, "running": run_n, "blocked": blk_n, "waiting": wait_n}
            item["collab_count"] = len(collab_nodes)
            if collab_nodes:
                c_labels: list[str] = []
                for cn in collab_nodes:
                    fl = str(cn["collab_badge"].get("full_label") or cn["collab_badge"].get("label") or "")
                    if fl and fl not in c_labels:
                        c_labels.append(fl)
                item["collab_summary"] = f"含 {len(collab_nodes)} 项{'/'.join(c_labels[:2])}"
            else:
                item["collab_summary"] = ""
            item["tree_stages"] = tree_stages
            item["preview_nodes"] = preview
            item["folded_nodes_count"] = rest_n
            item["folded_summary"] = f"其余 {rest_n} 项 · {' / '.join(summary_bits)}" if rest_n > 0 else ""
            if item.get("bucket") == "tracking" or item.get("one_line_meta") in ("", "单任务", "执行中"):
                item["one_line_meta"] = f"{done_n}/{tot}"
        else:
            item["is_multi_task"] = False
            item["node_stats"] = {"total": tot, "done": 0, "running": 0, "blocked": 0, "waiting": 0}
            item["tree_stages"] = []
            item["preview_nodes"] = []
            item["folded_nodes_count"] = 0
            item["folded_summary"] = ""
        out.append(item)
    return out


def build_on_demand_briefing(db, *, line: str = "") -> dict[str, Any]:
    """Generate a crisp on-demand briefing directly from `bot_matters`."""
    matters = ss.list_matters(db, line=line, include_archived=False, limit=200)
    urgent = [m for m in matters if m["bucket"] == "todo" and m["sub_bucket"] == "urgent"]
    decision = [m for m in matters if m["bucket"] == "todo" and m["sub_bucket"] == "decision"]
    verify = [m for m in matters if m["bucket"] == "todo" and m["sub_bucket"] == "verify"]
    blocked = [m for m in matters if m["bucket"] == "tracking" and m["sub_bucket"] == "blocked"]
    running = [m for m in matters if m["bucket"] == "tracking" and m["sub_bucket"] == "running"]
    info = [m for m in matters if m["bucket"] == "info"]

    parts: list[str] = [
        f"当前共 **{len(urgent) + len(decision) + len(verify)}** 项待处理（急件 {len(urgent)} · 拍板 {len(decision)} · 待验收 {len(verify)}），**{len(blocked) + len(running)}** 项推进中（卡住 {len(blocked)}），已折叠 **{len(info)}** 组低优先信息。"
    ]
    if urgent or blocked:
        parts.append("\n**最需立刻关注：**")
        for m in (urgent + blocked)[:4]:
            parts.append(f"- {m['title']}（{m['one_line_meta'] or '需介入'}）")
    if running:
        parts.append("\n**推进中任务：**")
        for m in running[:3]:
            parts.append(f"- {m['title']}（{m['one_line_meta'] or '推进中'}）")
    if verify:
        parts.append("\n**已完成待你验收：**")
        for m in verify[:3]:
            parts.append(f"- {m['title']}")
    if not (urgent or decision or verify or blocked or running):
        parts.append("\n桌面清空，没有积压事项；直接发一句话交办即可。")

    return {
        "line": line,
        "summary_md": "\n".join(parts),
        "counts": {
            "urgent": len(urgent),
            "decision": len(decision),
            "verify": len(verify),
            "blocked": len(blocked),
            "running": len(running),
            "info": len(info),
        },
        "generated_at": now(),
    }


def _short_project_path(raw_path: str) -> str:
    """Format a workspace root path compactly for subtle UI display without exposing home usernames."""
    s = str(raw_path or "").strip()
    if not s:
        return ""
    try:
        home = str(Path.home())
        if home and s.startswith(home):
            s = "~" + s[len(home):]
    except Exception:
        pass
    parts = [p for p in s.split("/") if p]
    if len(parts) <= 2:
        return s
    prefix = "~" if s.startswith("~") else ""
    tail = "/".join(parts[-2:])
    return f"{prefix}/…/{tail}" if prefix else f"…/{tail}"


def _line_projects_map(db) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    try:
        for r in rows(db, "SELECT line, root_path FROM line_contexts"):
            lid = str(r.get("line") or "").strip()
            rp = str(r.get("root_path") or "").strip()
            if not lid or not rp:
                continue
            out[lid] = {
                "root_path": rp,
                "short_path": _short_project_path(rp),
            }
    except Exception:
        pass
    return out


_SEARCH_BOILERPLATE_RE = re.compile(
    r"^(?:"
    r"已完成交付（[^）]{0,60}）[：:]\s*"
    r"|任务已完成交付[：:]\s*"
    r"|新任务草案待确认[：:]\s*"
    r"|正在由\s+\S+\s+推进中[：:]\s*"
    r"|任务执行受阻[：:]\s*"
    r"|已打回修改[：:]\s*"
    r")",
    re.I,
)
_SEARCH_GENERIC_DIGESTS = {
    "已完成交付，点击查看完整正文。",
    "问答已直接回复。",
    "常规交付已默许通过并自动归档。",
    "Agent 正在等待你确认执行方案或回答关键问题。",
}


def _split_search_terms(query: str) -> list[str]:
    seen: set[str] = set()
    terms: list[str] = []
    for raw in str(query or "").strip().split():
        low = raw.lower()
        if low and low not in seen:
            seen.add(low)
            terms.append(raw)
        if len(terms) >= 8:
            break
    return terms


def _clean_search_prose(raw: str, *, strip_boilerplate: bool = True) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    s = _MD_LINK_RE.sub(lambda m: m.group(1), s)
    s = re.sub(r"```[\s\S]*?```", " ", s)
    s = re.sub(r"[`*_~]+", "", s)
    s = re.sub(r"(?m)^\s*(?:#{1,6}|>+|\-|\*|\+|•|\d+\.)\s+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if strip_boilerplate:
        s = _SEARCH_BOILERPLATE_RE.sub("", s).strip()
    return s


def _extract_match_snippet(text: str, terms: list[str], *, max_len: int = 88, lead: int = 24) -> str:
    s = str(text or "").strip()
    if not s:
        return ""
    low = s.lower()
    hit_idx = -1
    for t in terms:
        pos = low.find(t.lower())
        if pos >= 0 and (hit_idx < 0 or pos < hit_idx):
            hit_idx = pos
    if hit_idx < 0:
        return s if len(s) <= max_len else s[: max_len - 1].rstrip() + "…"
    start = max(0, hit_idx - lead)
    end = min(len(s), start + max_len)
    if end == len(s) and start > 0:
        start = max(0, end - max_len)
    chunk = s[start:end].strip()
    if start > 0:
        chunk = "…" + chunk
    if end < len(s):
        chunk = chunk + "…"
    return chunk


def _matter_search_status(m: dict[str, Any]) -> tuple[str, str]:
    bucket = str(m.get("bucket") or "").strip().lower()
    sub = str(m.get("sub_bucket") or "").strip().lower()
    if bucket == "archived":
        return ("已完成", "muted")
    if bucket == "todo":
        if sub == "urgent":
            return ("急件", "danger")
        if sub == "decision":
            return ("待拍板", "warn")
        if sub == "verify":
            return ("待验收", "ok")
        if sub == "recent_done":
            return ("近期完成", "ok")
        return ("待处理", "warn")
    if bucket == "tracking":
        if sub == "blocked":
            return ("卡住", "danger")
        if sub == "running":
            return ("进行中", "active")
        if sub == "followup":
            return ("未竟追踪", "muted")
        if sub == "waiting_ext":
            return ("等外部", "muted")
        return ("进行中", "active")
    if sub == "muted":
        return ("已静默", "muted")
    return ("信息", "muted")


def _matter_node_texts(m: dict[str, Any]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    active_step = str(m.get("active_step_title") or "").strip()
    if active_step:
        seen.add(active_step.lower())
        out.append(active_step)
    for stg in (m.get("tree_stages") or []):
        for nd in (stg.get("nodes") or []):
            for key in ("title", "slug"):
                txt = str(nd.get(key) or "").strip()
                if txt and txt.lower() not in seen:
                    seen.add(txt.lower())
                    out.append(txt)
    for nd in (m.get("preview_nodes") or []):
        for key in ("title", "slug"):
            txt = str(nd.get(key) or "").strip()
            if txt and txt.lower() not in seen:
                seen.add(txt.lower())
                out.append(txt)
    return out


def _evaluate_matter_search(
    m: dict[str, Any],
    clean_query: str,
    terms: list[str],
    cur_ts: int,
) -> tuple[int, dict[str, Any]] | None:
    title = str(m.get("title") or "").strip()
    digest_raw = str(m.get("digest_md") or "").strip()
    digest_clean = _clean_search_prose(digest_raw, strip_boilerplate=False)
    digest_body = _clean_search_prose(digest_raw, strip_boilerplate=True)
    line_name = str(m.get("line_name") or "").strip()
    goal_title = str(m.get("goal_title") or "").strip()
    verify_label = str(m.get("verify_label") or "").strip()
    dismiss_note = str(m.get("dismiss_note") or "").strip()
    node_texts = _matter_node_texts(m)

    title_l = title.lower()
    digest_l = digest_clean.lower()
    digest_body_l = digest_body.lower()
    line_l = line_name.lower()
    goal_l = goal_title.lower()
    verify_l = f"{verify_label} {dismiss_note}".strip().lower()
    nodes_l = [x.lower() for x in node_texts]

    qlow = clean_query.lower()
    t_lows = [t.lower() for t in terms]
    title_hits = 0
    digest_hits = 0
    node_hits = 0
    line_hits = 0
    goal_hits = 0
    verify_hits = 0
    matched_node = ""
    title_hit_index = -1

    for tl in t_lows:
        in_title = tl in title_l
        in_digest = tl in digest_l
        in_node = False
        for idx, nl in enumerate(nodes_l):
            if tl in nl:
                in_node = True
                if not matched_node:
                    matched_node = node_texts[idx]
                break
        in_line = tl in line_l
        in_goal = bool(goal_l) and (tl in goal_l)
        in_verify = tl in verify_l
        if not (in_title or in_digest or in_node or in_line or in_goal or in_verify):
            return None
        if in_title:
            title_hits += 1
            pos = title_l.find(tl)
            if pos >= 0 and (title_hit_index < 0 or pos < title_hit_index):
                title_hit_index = pos
        if in_digest:
            digest_hits += 1
        if in_node:
            node_hits += 1
        if in_line:
            line_hits += 1
        if in_goal:
            goal_hits += 1
        if in_verify:
            verify_hits += 1

    fields: list[str] = []
    if title_hits:
        fields.append("title")
    if digest_hits:
        fields.append("digest")
    if node_hits:
        fields.append("node")
    if goal_hits:
        fields.append("goal")
    if line_hits:
        fields.append("line")
    if verify_hits:
        fields.append("verify")

    score = 0
    if qlow in title_l:
        score += 120
    if title_hits == len(t_lows):
        score += 70
    elif title_hits > 0:
        score += 35
    if qlow in digest_body_l or qlow in digest_l:
        score += 25
    elif digest_hits > 0:
        score += 15
    if node_hits > 0:
        score += 18
    if goal_hits > 0:
        score += 14
    if line_hits > 0 or verify_hits > 0:
        score += 8
    bucket = str(m.get("bucket") or "").strip().lower()
    if bucket in ("tracking", "todo"):
        score += 6
    elif bucket == "info":
        score += 2

    snippet = ""
    snippet_source = ""
    if digest_hits > 0:
        src_text = digest_body if any(tl in digest_body_l for tl in t_lows) else digest_clean
        snippet = _extract_match_snippet(src_text, terms, max_len=92, lead=24)
        snippet_source = "digest"
    elif node_hits > 0 and matched_node:
        snippet = _extract_match_snippet(matched_node, terms, max_len=84, lead=20)
        snippet_source = "node"
    elif goal_hits > 0 and goal_title and title_hits == 0:
        snippet = goal_title
        snippet_source = "goal"
    elif title_hits > 0 and digest_body and digest_body not in _SEARCH_GENERIC_DIGESTS and digest_body != title:
        snippet = _extract_match_snippet(digest_body, [], max_len=78)
        snippet_source = "preview"
    elif goal_hits > 0 and goal_title:
        snippet = goal_title
        snippet_source = "goal"
    elif line_hits > 0 and line_name:
        snippet = f"工作线：{line_name}"
        snippet_source = "line"
    elif verify_hits > 0 and verify_label:
        snippet = f"验收方式：{verify_label}"
        snippet_source = "verify"

    status_label, status_tone = _matter_search_status(m)
    time_label = _fmt_short_age(int(m.get("updated_at") or m.get("created_at") or cur_ts), cur_ts)
    match_info = {
        "fields": fields,
        "title_matched": title_hits > 0,
        "title_hit_index": title_hit_index,
        "snippet": snippet,
        "snippet_source": snippet_source,
        "status_label": status_label,
        "status_tone": status_tone,
        "time_label": time_label,
    }
    return (score, match_info)


def _resolve_matter_pinned_at(m: dict[str, Any], pins: dict[tuple[str, str], int]) -> int:
    mid = str(m.get("id") or "").strip()
    p_ts = int(pins.get(("matter", mid), 0) or 0) if mid else 0
    fp = str(m.get("source_fingerprint") or "").strip()
    if fp.startswith(("task:", "cand:")):
        src_id = fp[5:].strip()
        if src_id:
            p_ts = max(
                p_ts,
                int(pins.get(("task", src_id), 0) or 0),
                int(pins.get(("candidate", src_id), 0) or 0),
            )
    return p_ts


def _apply_task_label(matter, entry):
    """Keep task and goal names consistent in the rail and detail breadcrumb."""
    if not entry:
        return
    label, gid, goal_title = entry
    if gid:
        matter["goal_id"] = gid
        matter["goal_title"] = goal_title
        matter["title"] = goals_plans.strip_goal_title_prefix(matter["title"], goal_title)
    if label and label != matter["title"]:
        matter["display_title"] = label


def build_workspace(
    db,
    *,
    store_root: Path | None = None,
    line: str = "",
    tab: str = "todo",
    sub: str = "",
    query: str = "",
    owner_bot: str = "",
    sync: bool = True,
    include_all_rules: bool = False,
) -> dict[str, Any]:
    """Build full Veeco Bot v4 left-rail + summary workspace payload."""
    if sync:
        sync_matters_from_sources(db, store_root=store_root)

    clean_line = str(line or "").strip()
    clean_owner_bot = str(owner_bot or "").strip()
    clean_tab = str(tab or "todo").strip().lower()
    if clean_tab not in ("all", "todo", "tracking", "info"):
        clean_tab = "todo"
    clean_sub = str(sub or "").strip().lower()
    clean_query = str(query or "").strip()

    cur_ts = now()
    all_active = ss.list_matters(db, line=clean_line, include_archived=False, limit=300)
    all_active = _attach_node_previews(db, all_active)
    line_names = _line_name_map(db)
    line_projects = _line_projects_map(db)
    matter_verify_sources, task_verify_sources = _verify_source_maps(db)
    seen_tasks = _seen_task_map(db)
    dismiss_notes = _dismiss_note_map(db)
    hidden_tasks = _archived_set(db, "task")
    hidden_cands = _archived_set(db, "candidate")
    from . import bot_group as _bg_ws, line_routing, smart_routing, store as _st, task_todolist
    ownership = _bg_ws.collect_bot_source_ownership(db)
    owner_member_names = ownership.get("member_names") or {}
    pins = _st.pin_map(db)
    disp_map = smart_routing.task_dispatch_map(db)
    todo_map = task_todolist.todolists_map(db)
    routing_map = line_routing.routing_decisions_map(db)
    active_task_ids = [
        str(m.get("source_fingerprint") or "")[5:].strip()
        for m in all_active
        if str(m.get("source_fingerprint") or "").startswith("task:")
    ]
    active_task_ids = [tid for tid in dict.fromkeys(active_task_ids) if tid]
    task_meta_map: dict[str, dict[str, Any]] = {}
    task_phases_map: dict[str, list[str]] = {}
    if active_task_ids:
        t_ph = ",".join("?" for _ in active_task_ids)
        for tr in rows(
            db,
            f"SELECT t.id, c.flow, t.stage, t.updated FROM tasks t LEFT JOIN candidates c ON c.id = t.id WHERE t.id IN ({t_ph})",
            tuple(active_task_ids),
        ):
            task_meta_map[str(tr["id"])] = dict(tr)
        phase_keys = [f"task_phases:{tid}" for tid in active_task_ids]
        pk_ph = ",".join("?" for _ in phase_keys)
        import json as _json
        for mr in rows(db, f"SELECT key, value FROM meta WHERE key IN ({pk_ph})", tuple(phase_keys)):
            k_str = str(mr.get("key") or "")
            if not k_str.startswith("task_phases:"):
                continue
            try:
                parsed = _json.loads(str(mr.get("value") or ""))
                if isinstance(parsed, list) and parsed:
                    task_phases_map[k_str[12:]] = [str(x).strip() for x in parsed if str(x).strip()]
            except (ValueError, TypeError):
                pass
    from . import daemons as _daemons_ov
    dm_ov_map = _daemons_ov.summary_by_task(db, line=clean_line)
    for m in all_active:
        lid = str(m.get("line") or "")
        m["pinned_at"] = _resolve_matter_pinned_at(m, pins)
        m["line_name"] = line_names.get(lid, lid or "全局")
        proj = line_projects.get(lid) or {}
        m["line_root_path"] = proj.get("root_path") or ""
        m["line_short_path"] = proj.get("short_path") or ""
        fp = str(m.get("source_fingerprint") or "")
        if fp.startswith("task:"):
            tid_fp = fp[5:].strip()
            dm_info = dm_ov_map.get(tid_fp)
            if dm_info and dm_info["line"] == lid:
                m["running_daemons_count"] = int(dm_info["running_count"])
                m["abnormal_daemons_count"] = int(dm_info["abnormal_count"])
                m["unhealthy_daemons_count"] = int(dm_info["unhealthy_count"])
                m["daemons"] = dm_info["daemons"]
            disp = disp_map.get(tid_fp)
            if disp:
                m["dispatch_tier"] = str(disp.get("tier") or "")
                m["dispatch_short_label"] = str(disp.get("short_label") or "")
            tinfo = task_meta_map.get(tid_fp)
            tflow = ""
            if tinfo:
                tflow = str(tinfo.get("flow") or "").strip().lower()
                tstage = int(tinfo.get("stage") or 0)
                if tflow:
                    m["task_flow"] = tflow
                phases_list = (
                    task_phases_map.get(tid_fp)
                    or (disp.get("phases") if isinstance(disp, dict) and isinstance(disp.get("phases"), list) and disp.get("phases") else None)
                    or list(_st.FLOWS.get(tflow, _st.FLOWS["brief"]))
                )
                if phases_list:
                    idx = max(0, min(tstage, len(phases_list) - 1))
                    m["current_phase"] = str(phases_list[idx]).strip()
            if tid_fp in routing_map:
                m["line_routing"] = routing_map[tid_fp]
            todo = todo_map.get(tid_fp)
            if tflow not in ("archive", "quick") and isinstance(todo, dict) and todo.get("items"):
                t_items = todo["items"]
                d_cnt = sum(1 for it in t_items if it.get("status") in ("done", "skipped"))
                t_cnt = len(t_items)
                m["shadow_progress"] = {"done": d_cnt, "total": t_cnt}
                active_it = next((it for it in t_items if it.get("status") == "in_progress" and str(it.get("title") or "").strip()), None)
                if active_it:
                    m["active_step_title"] = str(active_it.get("title") or "").strip()[:80]
                if not m.get("is_multi_task") and m.get("bucket") == "tracking" and m.get("one_line_meta") in ("单任务", "执行中", ""):
                    m["one_line_meta"] = f"{d_cnt}/{t_cnt}"
            elif not m.get("is_multi_task") and m.get("bucket") == "tracking" and m.get("one_line_meta") == "单任务":
                m["one_line_meta"] = ""
            if m.get("sub_bucket") == "recent_done":
                ref_ts = int((tinfo or {}).get("updated") or m.get("updated_at") or m.get("created_at") or 0)
                seen_ts = seen_tasks.get(tid_fp, 0)
                m["is_seen"] = bool(seen_ts > 0 and seen_ts >= ref_ts)
                v_src_rd = _resolve_matter_verify_source(m, matter_verify_sources, task_verify_sources) or VERIFY_SOURCE_IMPLICIT_PASS
                m["verify_source"] = v_src_rd
                m["verify_label"] = _verify_source_label(v_src_rd)
                m["one_line_meta"] = _fmt_short_age(int(m.get("updated_at") or m.get("created_at") or cur_ts), cur_ts)
        elif fp.startswith("cand:"):
            cid_fp = fp[5:].strip()
            if cid_fp in routing_map:
                m["line_routing"] = routing_map[cid_fp]

    raw_archived = ss.list_matters(
        db,
        line=clean_line,
        bucket="archived",
        include_archived=True,
        order_by_updated=True,
        limit=300 if clean_query else 120,
    )
    # Guarantee sub-bot-owned archived matters are never crowded out by master's 120 recent tasks
    subbot_src_fps = [
        f"task:{cid}"
        for cid, eff_b in (ownership.get("effective_task_owners") or {}).items()
        if eff_b and eff_b != "master" and (not clean_owner_bot or eff_b == clean_owner_bot)
    ]
    subbot_mat_ids = [
        mid_k
        for mid_k, eff_b in (ownership.get("effective_matter_owners") or {}).items()
        if eff_b and eff_b != "master" and (not clean_owner_bot or eff_b == clean_owner_bot)
    ]
    if subbot_src_fps or subbot_mat_ids:
        seen_raw_arch = {str(m["id"]) for m in raw_archived}
        sb_clauses: list[str] = []
        sb_params: list[Any] = []
        if subbot_mat_ids:
            sb_m_slice = subbot_mat_ids[:160]
            sb_clauses.append(f"id IN ({','.join('?' for _ in sb_m_slice)})")
            sb_params.extend(sb_m_slice)
        if subbot_src_fps:
            sb_fp_slice = subbot_src_fps[:240]
            sb_clauses.append(f"source_fingerprint IN ({','.join('?' for _ in sb_fp_slice)})")
            sb_params.extend(sb_fp_slice)
        if sb_clauses:
            sb_line_sql = " AND line=?" if clean_line else ""
            if clean_line:
                sb_params.append(clean_line)
            for er in rows(
                db,
                f"SELECT * FROM bot_matters WHERE bucket='archived' AND ({' OR '.join(sb_clauses)}){sb_line_sql} ORDER BY updated_at DESC LIMIT 80",
                tuple(sb_params),
            ):
                eid = str(er.get("id") or "")
                if eid and eid not in seen_raw_arch:
                    seen_raw_arch.add(eid)
                    hydrated_er = ss.hydrate_matter(er)
                    if hydrated_er:
                        raw_archived.append(hydrated_er)
    # A long-running background task can outlive the default archive window.
    continuing_mids, continuing_fps = set(), set()
    for dm_tid, dm_info in dm_ov_map.items():
        if int(dm_info.get("running_count") or 0) > 0:
            continuing_fps.add(f"task:{dm_tid}")
    if len(raw_archived) >= 80 and store_root:
        from . import task_background
        for tid, activity in task_background.activity_map(db, store_root).items():
            if not clean_line or activity["line"] == clean_line:
                continuing_fps.add(f"task:{tid}")
                continuing_mids.update(activity.get("matter_ids", ()))
    if pins or continuing_fps:
        seen_arch_ids = {str(m["id"]) for m in raw_archived}
        extra_mids = [pid for (pkind, pid), pts in pins.items() if pkind == "matter" and pts > 0 and pid not in seen_arch_ids]
        extra_fps = [
            f"{'task' if pkind == 'task' else 'cand'}:{pid}"
            for (pkind, pid), pts in pins.items()
            if pkind in ("task", "candidate") and pts > 0
        ]
        extra_mids.extend(continuing_mids - seen_arch_ids)
        extra_fps.extend(continuing_fps)
        extra_clauses: list[str] = []
        extra_params: list[Any] = []
        if extra_mids:
            extra_clauses.append(f"id IN ({','.join('?' for _ in extra_mids)})")
            extra_params.extend(extra_mids)
        if extra_fps:
            extra_clauses.append(f"source_fingerprint IN ({','.join('?' for _ in extra_fps)})")
            extra_params.extend(extra_fps)
        if extra_clauses:
            line_clause = " AND line=?" if clean_line else ""
            if clean_line:
                extra_params.append(clean_line)
            for er in rows(
                db,
                f"SELECT * FROM bot_matters WHERE bucket='archived' AND ({' OR '.join(extra_clauses)}){line_clause} ORDER BY updated_at DESC",
                tuple(extra_params),
            ):
                eid = str(er.get("id") or "")
                if eid and eid not in seen_arch_ids:
                    seen_arch_ids.add(eid)
                    hydrated_er = ss.hydrate_matter(er)
                    if hydrated_er:
                        raw_archived.append(hydrated_er)
    archived_all: list[dict[str, Any]] = []
    if raw_archived:
        arch_ids = [str(m["id"]) for m in raw_archived]
        ph = ",".join("?" for _ in arch_ids)
        linked_counts = {
            str(r["matter_id"]): int(r["c"] or 0)
            for r in rows(
                db,
                f"SELECT matter_id, COUNT(*) AS c FROM bot_matter_links WHERE matter_id IN ({ph}) GROUP BY matter_id",
                tuple(arch_ids),
            )
        }
        nested_archived_tasks = {
            str(r["linked_task_id"])
            for r in rows(
                db,
                """SELECT DISTINCT n.linked_task_id
                   FROM bot_task_nodes n
                   JOIN bot_matters m ON m.id = n.matter_id
                   WHERE n.linked_task_id != ''
                     AND COALESCE(m.source_fingerprint, '') != ('task:' || n.linked_task_id)""",
            )
            if r.get("linked_task_id")
        }
        handed_off_alert_ids = {
            str(r["matter_id"])
            for r in rows(
                db,
                f"SELECT DISTINCT matter_id FROM bot_matter_links WHERE matter_id IN ({ph}) AND source_kind = 'research_task'",
                tuple(arch_ids),
            )
        }
        for m in raw_archived:
            if str(m["id"]) in handed_off_alert_ids:
                continue
            fp = str(m.get("source_fingerprint") or "")
            if fp.startswith("task:"):
                fp_tid = fp[5:].strip()
                if fp_tid in hidden_tasks or fp_tid in nested_archived_tasks:
                    continue
            if fp.startswith("cand:") and fp[5:].strip() in hidden_cands:
                continue
            if fp.startswith("feishu:") and linked_counts.get(str(m["id"]), 0) == 0:
                continue
            lid = str(m.get("line") or "")
            m["pinned_at"] = _resolve_matter_pinned_at(m, pins)
            m["line_name"] = line_names.get(lid, lid or "全局")
            proj = line_projects.get(lid) or {}
            m["line_root_path"] = proj.get("root_path") or ""
            m["line_short_path"] = proj.get("short_path") or ""
            if fp.startswith("task:"):
                fp_tid_a = fp[5:].strip()
                disp_a = disp_map.get(fp_tid_a)
                if disp_a:
                    m["dispatch_tier"] = str(disp_a.get("tier") or "")
                    m["dispatch_short_label"] = str(disp_a.get("short_label") or "")
                dm_info_a = dm_ov_map.get(fp_tid_a)
                if dm_info_a and dm_info_a["line"] == lid:
                    m["running_daemons_count"] = int(dm_info_a["running_count"])
                    m["abnormal_daemons_count"] = int(dm_info_a["abnormal_count"])
                    m["unhealthy_daemons_count"] = int(dm_info_a["unhealthy_count"])
                    m["daemons"] = dm_info_a["daemons"]
            v_src = _resolve_matter_verify_source(m, matter_verify_sources, task_verify_sources)
            m["verify_source"] = v_src
            m["verify_label"] = _verify_source_label(v_src)
            dn = dismiss_notes.get(str(m["id"])) or {}
            m["dismiss_note"] = str(dn.get("note") or "")
            m["dismiss_at"] = int(dn.get("ts") or 0)
            m["one_line_meta"] = _fmt_short_age(int(m.get("updated_at") or m.get("created_at") or cur_ts), cur_ts)
            archived_all.append(m)
        if any(int(m.get("pinned_at") or 0) > 0 for m in archived_all):
            archived_all.sort(
                key=lambda m: (
                    0 if int(m.get("pinned_at") or 0) > 0 else 1,
                    -int(m.get("pinned_at") or 0) if int(m.get("pinned_at") or 0) > 0 else 0,
                    -int(m.get("updated_at") or m.get("created_at") or 0),
                )
            )

    # Attach goal_id & goal_title and strip redundant goal prefix from display titles
    all_src_ids = [
        str(m.get("source_fingerprint") or "")[5:].strip()
        for m in (*all_active, *archived_all)
        if str(m.get("source_fingerprint") or "").startswith(("task:", "cand:"))
    ]
    all_src_ids = [sid for sid in dict.fromkeys(all_src_ids) if sid]
    labels = task_labels(db, all_src_ids)
    for m in (*all_active, *archived_all):
        fp = str(m.get("source_fingerprint") or "")
        if not fp.startswith(("task:", "cand:")):
            continue
        _apply_task_label(m, labels.get((m.get("line"), fp[5:].strip())))

    # Hydrate richer preview_title (up to 180 chars) for truncated task/candidate matters in one batch
    trunc_src_ids = [
        str(m.get("source_fingerprint") or "")[5:].strip()
        for m in (*all_active, *archived_all)
        if str(m.get("source_fingerprint") or "").startswith(("task:", "cand:"))
        and (str(m.get("title") or "").rstrip().endswith("…") or str(m.get("title") or "").rstrip().endswith("..."))
    ]
    trunc_src_ids = [sid for sid in dict.fromkeys(trunc_src_ids) if sid]
    cand_preview_map: dict[str, dict[str, Any]] = {}
    if trunc_src_ids:
        c_ph = ",".join("?" for _ in trunc_src_ids)
        for cr in rows(db, f"SELECT id, title, body FROM candidates WHERE id IN ({c_ph})", tuple(trunc_src_ids)):
            cand_preview_map[str(cr["id"])] = dict(cr)
    for m in (*all_active, *archived_all):
        pt = _resolve_matter_preview_title(m, cand_preview_map)
        if pt:
            m["preview_title"] = pt

    # Batch-hydrate per-Bot single-track ownership (`owner_bot_id`, `effective_owner_bot_id`, `owner_bot_name`)
    all_mat_ids_for_owner = [str(m.get("id") or "") for m in (*all_active, *archived_all) if m.get("id")]
    owner_links_map: dict[str, list[tuple[str, str]]] = {}
    for idx in range(0, len(all_mat_ids_for_owner), 400):
        chunk = all_mat_ids_for_owner[idx : idx + 400]
        o_ph = ",".join("?" for _ in chunk)
        for lr in rows(
            db,
            f"SELECT matter_id, source_kind, source_id FROM bot_matter_links WHERE source_kind IN ('task','candidate','research_task','research_candidate') AND matter_id IN ({o_ph})",
            tuple(chunk),
        ):
            owner_links_map.setdefault(str(lr["matter_id"] or ""), []).append(
                (str(lr["source_kind"] or ""), str(lr["source_id"] or ""))
            )
    for m in (*all_active, *archived_all):
        raw_ob, eff_ob = _bg_ws.resolve_matter_owner_from_ownership(
            m,
            owner_links_map.get(str(m.get("id") or "")),
            ownership,
        )
        m["owner_bot_id"] = raw_ob
        m["effective_owner_bot_id"] = eff_ob
        m["owner_bot_name"] = owner_member_names.get(eff_ob, "")

    if clean_owner_bot:
        all_active = [m for m in all_active if m.get("effective_owner_bot_id") == clean_owner_bot]
        archived_all = [m for m in archived_all if m.get("effective_owner_bot_id") == clean_owner_bot]

    todo_all = [m for m in all_active if m["bucket"] == "todo"]
    todo_actionable = [m for m in todo_all if m["sub_bucket"] != "recent_done"]
    todo_recent_done = [m for m in todo_all if m["sub_bucket"] == "recent_done"]
    tracking_all = [m for m in all_active if m["bucket"] == "tracking"]
    info_all = [m for m in all_active if m["bucket"] == "info"]

    tracking_blocked_count = sum(
        1 for m in tracking_all if m["sub_bucket"] == "blocked" or (m.get("node_stats") or {}).get("blocked", 0) > 0
    )

    archived_pool = archived_all
    search_terms = _split_search_terms(clean_query) if clean_query else []
    search_payload: dict[str, Any] | None = None
    if clean_query and search_terms:
        def _rank_bucket(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            scored: list[tuple[int, int, str, dict[str, Any]]] = []
            for m in items:
                ev = _evaluate_matter_search(m, clean_query, search_terms, cur_ts)
                if ev is None:
                    continue
                score, match_info = ev
                enriched = {**m, "search_match": match_info}
                ts_sort = int(m.get("updated_at") or m.get("created_at") or 0)
                scored.append((score, ts_sort, str(m.get("id") or ""), enriched))
            scored.sort(key=lambda row: (-row[0], -row[1], row[2]))
            return [row[3] for row in scored]

        todo_hits = _rank_bucket(todo_all)
        tracking_hits = _rank_bucket(tracking_all)
        info_hits = _rank_bucket(info_all)
        archived_hits = _rank_bucket(archived_all)
        archived_pool = archived_hits
        unified_hits = tracking_hits[:40] + todo_hits[:40] + info_hits[:30] + archived_hits[:60]
        total_hits = len(tracking_hits) + len(todo_hits) + len(info_hits) + len(archived_hits)
        search_payload = {
            "query": clean_query,
            "terms": search_terms,
            "total": total_hits,
            "counts": {
                "all": total_hits,
                "tracking": len(tracking_hits),
                "todo": len(todo_hits),
                "info": len(info_hits),
                "archived": len(archived_hits),
            },
            "items": unified_hits,
        }

    counts = {
        "all": len(todo_actionable) + len(tracking_all),
        "todo": len(todo_actionable),
        "todo_urgent": sum(1 for m in todo_all if m["sub_bucket"] == "urgent"),
        "todo_decision": sum(1 for m in todo_all if m["sub_bucket"] == "decision"),
        "todo_verify": sum(1 for m in todo_all if m["sub_bucket"] == "verify"),
        "todo_recent_done": len(todo_recent_done),
        "todo_recent_done_unread": sum(1 for m in todo_recent_done if not m.get("is_seen")),
        "tracking": len(tracking_all),
        "tracking_blocked": tracking_blocked_count,
        "tracking_running": sum(1 for m in tracking_all if m["sub_bucket"] == "running"),
        "tracking_followup": sum(1 for m in tracking_all if m["sub_bucket"] == "followup"),
        "tracking_waiting_ext": sum(1 for m in tracking_all if m["sub_bucket"] == "waiting_ext"),
        "info": len(info_all),
        "info_digest": sum(1 for m in info_all if m["sub_bucket"] == "digest"),
        "info_muted": sum(1 for m in info_all if m["sub_bucket"] == "muted"),
        "archived": len(archived_all),
        "archived_matched": len(archived_pool),
        "pinned": sum(1 for m in (*todo_all, *tracking_all, *archived_all) if int(m.get("pinned_at") or 0) > 0),
    }

    # Filter for active tab + optional sub filter + search query
    tab_pool = {
        "all": todo_all + tracking_all,
        "todo": todo_all,
        "tracking": tracking_all,
        "info": info_all,
    }[clean_tab]
    if clean_sub and clean_sub != "all":
        tab_pool = [m for m in tab_pool if m["sub_bucket"] == clean_sub]
    if clean_query and search_terms:
        matched_tab: list[dict[str, Any]] = []
        for m in tab_pool:
            ev = _evaluate_matter_search(m, clean_query, search_terms, cur_ts)
            if ev is not None:
                matched_tab.append({**m, "search_match": ev[1]})
        tab_pool = matched_tab

    if clean_tab == "all":
        urgent_items = [m for m in tab_pool if m["bucket"] == "todo" and m["sub_bucket"] == "urgent"]
        blocked_items = sorted(
            [m for m in tab_pool if m["bucket"] == "tracking" and m["sub_bucket"] == "blocked"],
            key=lambda m: (-int(m.get("priority_score") or 0), -int(m.get("created_at") or 0), str(m.get("id") or "")),
        )
        decision_items = [m for m in tab_pool if m["bucket"] == "todo" and m["sub_bucket"] == "decision"]
        verify_items = [m for m in tab_pool if m["bucket"] == "todo" and m["sub_bucket"] == "verify"]
        running_items = sorted(
            [m for m in tab_pool if m["bucket"] == "tracking" and m["sub_bucket"] == "running"],
            key=lambda m: (0 if m.get("is_multi_task") else 1, -int(m.get("created_at") or 0), str(m.get("id") or "")),
        )
        followup_items = sorted(
            [m for m in tab_pool if m["bucket"] == "tracking" and m["sub_bucket"] == "followup"],
            key=lambda m: (-int(m.get("priority_score") or 0), -int(m.get("updated_at") or m.get("created_at") or 0), str(m.get("id") or "")),
        )
        waiting_items = sorted(
            [m for m in tab_pool if m["bucket"] == "tracking" and m["sub_bucket"] == "waiting_ext"],
            key=lambda m: (-int(m.get("created_at") or 0), str(m.get("id") or "")),
        )
        recent_done_items = sorted(
            [m for m in tab_pool if m["bucket"] == "todo" and m["sub_bucket"] == "recent_done"],
            key=lambda m: (-int(m.get("updated_at") or m.get("created_at") or 0), str(m.get("id") or "")),
        )
        tab_pool = (
            urgent_items
            + blocked_items
            + decision_items
            + verify_items
            + running_items
            + followup_items
            + waiting_items
            + recent_done_items
        )
        groups_out = [
            {"id": "urgent", "label": "急件", "tone": "danger", "items": urgent_items},
            {"id": "blocked", "label": "卡住 / 超时", "tone": "danger", "items": blocked_items},
            {"id": "decision", "label": "待拍板", "tone": "warn", "items": decision_items},
            {"id": "verify", "label": "待验收", "tone": "done", "items": verify_items},
            {"id": "running", "label": "执行中", "tone": "active", "items": running_items},
            {"id": "followup", "label": "未竟追踪", "tone": "neutral", "items": followup_items},
            {"id": "waiting_ext", "label": "等外部回复", "tone": "muted", "items": waiting_items},
            {"id": "recent_done", "label": "近期完成", "tone": "muted", "items": recent_done_items},
        ]
    elif clean_tab == "todo":
        recent_done_todo = sorted(
            [m for m in tab_pool if m["sub_bucket"] == "recent_done"],
            key=lambda m: (-int(m.get("updated_at") or m.get("created_at") or 0), str(m.get("id") or "")),
        )
        groups_out = [
            {"id": "urgent", "label": "急件", "tone": "danger", "items": [m for m in tab_pool if m["sub_bucket"] == "urgent"]},
            {"id": "decision", "label": "待拍板", "tone": "warn", "items": [m for m in tab_pool if m["sub_bucket"] == "decision"]},
            {"id": "verify", "label": "待验收", "tone": "done", "items": [m for m in tab_pool if m["sub_bucket"] == "verify"]},
            {"id": "recent_done", "label": "近期完成", "tone": "muted", "items": recent_done_todo},
        ]
    elif clean_tab == "tracking":
        blocked_items = sorted(
            [m for m in tab_pool if m["sub_bucket"] == "blocked"],
            key=lambda m: (-int(m.get("priority_score") or 0), -int(m.get("created_at") or 0), str(m.get("id") or "")),
        )
        running_items = sorted(
            [m for m in tab_pool if m["sub_bucket"] == "running"],
            key=lambda m: (0 if m.get("is_multi_task") else 1, -int(m.get("created_at") or 0), str(m.get("id") or "")),
        )
        followup_items = sorted(
            [m for m in tab_pool if m["sub_bucket"] == "followup"],
            key=lambda m: (-int(m.get("priority_score") or 0), -int(m.get("updated_at") or m.get("created_at") or 0), str(m.get("id") or "")),
        )
        waiting_items = sorted(
            [m for m in tab_pool if m["sub_bucket"] == "waiting_ext"],
            key=lambda m: (-int(m.get("created_at") or 0), str(m.get("id") or "")),
        )
        tab_pool = blocked_items + running_items + followup_items + waiting_items
        groups_out = [
            {"id": "blocked", "label": "卡住 / 超时", "tone": "danger", "items": blocked_items},
            {"id": "running", "label": "执行中", "tone": "active", "items": running_items},
            {"id": "followup", "label": "未竟追踪", "tone": "neutral", "items": followup_items},
            {"id": "waiting_ext", "label": "等外部回复", "tone": "muted", "items": waiting_items},
        ]
    else:
        groups_out = [
            {"id": "digest", "label": "信息摘要", "tone": "neutral", "items": [m for m in tab_pool if m["sub_bucket"] == "digest"]},
            {"id": "muted", "label": "已静默过滤", "tone": "muted", "items": [m for m in tab_pool if m["sub_bucket"] == "muted"]},
        ]

    # Line dropdown summary (counts across ALL active matters regardless of current line filter; scoped to `owner_bot` when set)
    all_lines = rows(db, "SELECT id, name FROM lines ORDER BY id='personal' DESC, name ASC")
    if clean_owner_bot:
        todo_rows_all = rows(
            db,
            "SELECT id, line, thread_id, source_fingerprint FROM bot_matters WHERE bucket='todo' AND sub_bucket!='recent_done'",
        )
        todo_mids = [str(r["id"] or "") for r in todo_rows_all if r.get("id")]
        todo_links_map: dict[str, list[tuple[str, str]]] = {}
        for idx in range(0, len(todo_mids), 400):
            chunk = todo_mids[idx : idx + 400]
            t_ph = ",".join("?" for _ in chunk)
            for lr in rows(
                db,
                f"SELECT matter_id, source_kind, source_id FROM bot_matter_links WHERE source_kind IN ('task','candidate','research_task','research_candidate') AND matter_id IN ({t_ph})",
                tuple(chunk),
            ):
                todo_links_map.setdefault(str(lr["matter_id"] or ""), []).append(
                    (str(lr["source_kind"] or ""), str(lr["source_id"] or ""))
                )
        per_line_todo = {}
        for tr_m in todo_rows_all:
            _ro, eo = _bg_ws.resolve_matter_owner_from_ownership(
                tr_m,
                todo_links_map.get(str(tr_m.get("id") or "")),
                ownership,
            )
            if eo == clean_owner_bot:
                lid_m = str(tr_m["line"] or "")
                per_line_todo[lid_m] = per_line_todo.get(lid_m, 0) + 1
    else:
        per_line_todo = {
            str(r["line"]): int(r["c"])
            for r in rows(db, "SELECT line, COUNT(*) AS c FROM bot_matters WHERE bucket='todo' AND sub_bucket!='recent_done' GROUP BY line")
        }
    lines_out = [
        {
            "id": str(r["id"]),
            "name": str(r["name"] or r["id"]),
            "todo_count": per_line_todo.get(str(r["id"]), 0),
            "root_path": (line_projects.get(str(r["id"])) or {}).get("root_path", ""),
            "short_path": (line_projects.get(str(r["id"])) or {}).get("short_path", ""),
        }
        for r in all_lines
    ]

    cooldown = sa.list_cooldown(db, line=clean_line)
    rules_line = "" if include_all_rules else clean_line
    proposals = ss.list_proposals(db, line=rules_line)
    habits = ss.list_habits(db, line=rules_line, with_revisions=True)
    habit_lessons = ss.list_habit_lessons(db, line=rules_line, limit=50, include_intent_scopes=True)
    pending_proposals_count = sum(1 for p in proposals if p["status"] == "pending")
    approved_proposals_count = sum(1 for p in proposals if p["status"] == "approved")
    active_lessons_count = sum(1 for l in habit_lessons if l.get("lesson_enabled"))

    from . import bot_group, bot_hub, line_routing
    cfg = bot_hub.get_config(db)
    group_data = bot_group.build_group_payload(
        db, line=clean_line, store_root=store_root, ensure_master=sync or _st.Store.is_write_connection(db),
    )
    routing_corrections = line_routing.list_routing_corrections(
        db, line=rules_line, limit=60 if include_all_rules else 20,
    )
    task_tips: list[dict[str, Any]] = []
    try:
        line_name_map = {it["id"]: it["name"] for it in lines_out}
        tip_where = ["state IN ('active', 'trial')"]
        tip_params: list[Any] = []
        if rules_line:
            tip_where.append("line=?")
            tip_params.append(rules_line)
        tip_rows = rows(
            db,
            "SELECT id, line, flow, advice, state, created FROM tips WHERE "
            + " AND ".join(tip_where)
            + " ORDER BY CASE state WHEN 'active' THEN 0 ELSE 1 END, created DESC, id"
            + ("" if include_all_rules else " LIMIT 20"),
            tuple(tip_params),
        )
        for tr in tip_rows:
            lid = str(tr["line"] or "")
            task_tips.append({
                "id": str(tr["id"] or ""),
                "line": lid,
                "line_name": line_name_map.get(lid, lid or "全部工作线"),
                "flow": str(tr["flow"] or ""),
                "advice": str(tr["advice"] or ""),
                "state": str(tr["state"] or "trial"),
                "created": int(tr["created"] or 0),
            })
    except Exception:
        task_tips = []

    return {
        "line": clean_line,
        "tab": clean_tab,
        "sub": clean_sub,
        "query": clean_query,
        "lines": lines_out,
        "counts": counts,
        "groups": groups_out,
        "matters": tab_pool,
        "archived_matters": archived_pool[:80] + [
            m for m in archived_pool[80:]
            if m["id"] in continuing_mids or m.get("source_fingerprint") in continuing_fps
        ],
        "search": search_payload,
        "task_progress": {
            m["source_fingerprint"]: {
                "done": m["node_stats"]["done"],
                "total": m["node_stats"]["total"],
            }
            for m in all_active
            if m["source_fingerprint"].startswith("task:") and m["is_multi_task"]
        },
        "cooldown": cooldown,
        "pending_proposals_count": pending_proposals_count,
        "approved_proposals_count": approved_proposals_count,
        "proposals": proposals,
        "habits": habits,
        "habit_lessons": habit_lessons,
        "active_lessons_count": active_lessons_count,
        "routing_corrections": routing_corrections,
        "task_tips": task_tips,
        "config": cfg,
        "bot_group": group_data,
        "generated_at": now(),
    }


def _sync_matter_seed_briefing_msg(db, matter: dict[str, Any]) -> None:
    """Keep the initial `secretary_briefing` message aligned with refreshed `bot_matters` digest/evidence."""
    tid = str(matter.get("thread_id") or "").strip()
    if not tid:
        return
    new_digest = str(matter.get("digest_md") or "").strip()
    new_ev = matter.get("evidence")
    row = one(
        db,
        """SELECT id, content, cards FROM agent_messages
           WHERE thread=? AND role='assistant' AND runtime='veeco-secretary'
           ORDER BY created ASC, rowid ASC LIMIT 1""",
        (tid,),
    )
    if not row:
        return
    cards = ss.json_loads(row.get("cards"), [])
    if not isinstance(cards, list):
        return
    brief_idx = next(
        (i for i, c in enumerate(cards) if isinstance(c, dict) and c.get("kind") == "secretary_briefing"),
        -1,
    )
    if brief_idx < 0:
        return
    card = dict(cards[brief_idx])
    cur_content = str(row.get("content") or "")
    target_content = new_digest or cur_content
    target_ev = list(new_ev) if isinstance(new_ev, list) else card.get("evidence", [])
    if target_content == cur_content and card.get("evidence") == target_ev:
        return
    card["evidence"] = target_ev
    next_cards = list(cards)
    next_cards[brief_idx] = card
    db.execute(
        "UPDATE agent_messages SET content=?, cards=? WHERE id=?",
        (target_content, pack(next_cards), row["id"]),
    )


def ensure_matter_thread(db, matter: dict[str, Any], *, store_root: Path | None = None) -> dict[str, Any]:
    """Ensure a matter has its own persistent `agent_threads` row seeded with secretary digest."""
    tid = str(matter.get("thread_id") or "").strip()
    if tid and one(db, "SELECT id FROM agent_threads WHERE id=?", (tid,)):
        db.execute(
            "INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)",
            (agent_core.BOT_THREAD_META_PREFIX + tid, "1"),
        )
        _sync_matter_seed_briefing_msg(db, matter)
        return agent_core.get_thread(db, tid)

    th = agent_core.create_thread(
        db,
        line=str(matter.get("line") or ""),
        title=str(matter.get("title") or "Veeco Bot")[:48],
        store_root=store_root,
        include_briefing=False,
    )
    tid = str(th["id"])
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (agent_core.BOT_THREAD_META_PREFIX + tid, "1"),
    )
    stamp = now()
    if matter.get("digest_md"):
        db.execute(
            """INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                uid(),
                tid,
                "assistant",
                str(matter["digest_md"]),
                "veeco-secretary",
                "",
                "[]",
                pack([{"kind": "secretary_briefing", "matter_id": matter["id"], "evidence": matter.get("evidence") or [], "actions": matter.get("actions") or []}]),
                stamp,
            ),
        )
        db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, tid))
    db.execute("UPDATE bot_matters SET thread_id=? WHERE id=?", (tid, matter["id"]))
    return agent_core.get_thread(db, tid)


def matter_detail_needs_write(db, matter_id: str) -> bool:
    """Read-only check: return True only if get_matter_detail must persist thread/ack/graph updates."""
    mat = ss.get_matter(db, matter_id)
    if not mat:
        raise Problem("未找到对应事项", 404)
    tid = str(mat.get("thread_id") or "").strip()
    if not tid or not one(db, "SELECT id FROM agent_threads WHERE id=?", (tid,)):
        return True
    if not one(db, "SELECT 1 FROM meta WHERE key=?", (agent_core.BOT_THREAD_META_PREFIX + tid,)):
        return True
    if mat.get("sub_bucket") == "recent_done":
        fp = str(mat.get("source_fingerprint") or "")
        primary_tid = fp[5:].strip() if fp.startswith("task:") else ""
        if not primary_tid:
            non_feishu = ss.list_matter_links(db, mat["id"], exclude_kinds=("feishu_item",))
            primary_tid = next(
                (str(lk["source_id"]) for lk in non_feishu if lk.get("source_kind") == "task" and lk.get("source_id")),
                "",
            )
        if primary_tid and not one(db, "SELECT 1 FROM meta WHERE key=?", (f"ack:task:{primary_tid}",)):
            return True
    if sg.graph_needs_external_sync(db, mat):
        return True
    return False


def get_matter_detail(
    db,
    matter_id: str,
    *,
    store_root: Path | None = None,
    focus_node_id: str = "",
    read_only: bool = False,
) -> dict[str, Any]:
    mat = ss.get_matter(db, matter_id)
    if not mat:
        raise Problem("未找到对应事项", 404)
    line_names = _line_name_map(db)
    line_projects = _line_projects_map(db)
    mat_lid = str(mat.get("line") or "")
    mat["line_name"] = line_names.get(mat_lid, mat_lid or "全局")
    proj = line_projects.get(mat_lid) or {}
    mat["line_root_path"] = proj.get("root_path") or ""
    mat["line_short_path"] = proj.get("short_path") or ""
    matter_verify_sources, task_verify_sources = _verify_source_maps(db)
    v_src = _resolve_matter_verify_source(mat, matter_verify_sources, task_verify_sources)
    mat["verify_source"] = v_src
    mat["verify_label"] = _verify_source_label(v_src)
    dn = _get_dismiss_note(db, mat["id"])
    mat["dismiss_note"] = dn["note"]
    mat["dismiss_at"] = dn["ts"]
    from . import store as _st_pin
    mat["pinned_at"] = _resolve_matter_pinned_at(mat, _st_pin.pin_map(db))
    fp = str(mat.get("source_fingerprint") or "")
    src_id_g = fp[5:].strip() if fp.startswith(("task:", "cand:")) else ""
    if src_id_g:
        _apply_task_label(mat, task_labels(db, [src_id_g]).get((mat_lid, src_id_g)))
    if read_only:
        existing_tid = str(mat.get("thread_id") or "").strip()
        thread = agent_core.get_thread(db, existing_tid) if existing_tid else None
        if not thread:
            thread = ensure_matter_thread(db, mat, store_root=store_root)
    else:
        thread = ensure_matter_thread(db, mat, store_root=store_root)
    mat["thread_id"] = str(thread["id"])
    graph = sg.get_graph(db, mat["id"], sync_external=not read_only, focus_node_id=focus_node_id)
    active_nid = focus_node_id or graph.get("default_focus_node_id") or ""
    focused_live = sg.get_node_live_snapshot(db, mat["id"], active_nid, store_root=store_root) if active_nid else None
    links = ss.list_matter_links(db, mat["id"], limit_feishu=50)
    links_total = ss.count_matter_links(db, mat["id"]) if len(links) >= 50 else len(links)
    try:
        from . import bot_group as _bg_det
        det_own = _bg_det.collect_bot_source_ownership(db)
        det_link_pairs = [
            (str(l.get("source_kind") or ""), str(l.get("source_id") or ""))
            for l in links
            if str(l.get("source_kind") or "") in ("task", "candidate", "research_task", "research_candidate")
        ]
        raw_ob, eff_ob = _bg_det.resolve_matter_owner_from_ownership(mat, det_link_pairs, det_own)
        mat["owner_bot_id"] = raw_ob
        mat["effective_owner_bot_id"] = eff_ob
        mat["owner_bot_name"] = (det_own.get("member_names") or {}).get(eff_ob, "")
    except Exception:
        mat["owner_bot_id"] = ""
        mat["effective_owner_bot_id"] = "master"
        mat["owner_bot_name"] = ""
    primary_tid = ""
    fp = str(mat.get("source_fingerprint") or "")
    if fp.startswith("task:"):
        primary_tid = fp[5:].strip()
    if not primary_tid:
        primary_tid = next((str(lk["source_id"]) for lk in links if lk.get("source_kind") == "task" and lk.get("source_id")), "")
    if primary_tid and mat.get("sub_bucket") == "recent_done":
        # Viewing a «近期完成» matter consumes its unread reminder (`ack:task:`) while keeping it in the recent buffer
        if not read_only and not one(db, "SELECT 1 FROM meta WHERE key=?", (f"ack:task:{primary_tid}",)):
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:task:{primary_tid}", str(now())))
        mat["is_seen"] = True
        m_vs, t_vs = _verify_source_maps(db)
        v_src_det = _resolve_matter_verify_source(mat, m_vs, t_vs) or VERIFY_SOURCE_IMPLICIT_PASS
        mat["verify_source"] = v_src_det
        mat["verify_label"] = _verify_source_label(v_src_det)
    task_live = sg.get_task_live_snapshot(db, mat["id"], primary_tid, store_root=store_root) if primary_tid else None
    if task_live and task_live.get("dispatch"):
        mat["dispatch"] = task_live["dispatch"]
    if primary_tid:
        from . import daemons as _daemons_det
        dm_det_map = _daemons_det.summary_by_task(db, line=mat_lid)
        dm_det = dm_det_map.get(primary_tid)
        if dm_det and dm_det["line"] == mat_lid:
            mat["running_daemons_count"] = int(dm_det["running_count"])
            mat["abnormal_daemons_count"] = int(dm_det["abnormal_count"])
            mat["unhealthy_daemons_count"] = int(dm_det["unhealthy_count"])
            mat["daemons"] = dm_det["daemons"]
            if isinstance(task_live, dict):
                task_live["running_daemons_count"] = int(dm_det["running_count"])
                task_live["abnormal_daemons_count"] = int(dm_det["abnormal_count"])
                task_live["unhealthy_daemons_count"] = int(dm_det["unhealthy_count"])
                task_live["daemons"] = dm_det["daemons"]

    # Compute "next matter" shortcut in same bucket for quick triage
    siblings = ss.list_matters(db, line=mat["line"], bucket=mat["bucket"], limit=30)
    next_matter = None
    for idx, s in enumerate(siblings):
        if s["id"] == mat["id"] and idx + 1 < len(siblings):
            next_matter = {"id": siblings[idx + 1]["id"], "title": siblings[idx + 1]["title"]}
            break
    if not next_matter and siblings and siblings[0]["id"] != mat["id"]:
        next_matter = {"id": siblings[0]["id"], "title": siblings[0]["title"]}

    out: dict[str, Any] = {
        "matter": mat,
        "thread": thread,
        "graph": graph,
        "focused_node_live": focused_live,
        "task_live": task_live,
        "links": links,
        "next_matter": next_matter,
    }
    if links_total > len(links):
        out["links_total"] = links_total
    return out


def execute_matter_action(
    db,
    matter_id: str,
    payload: dict[str, Any],
    *,
    store_root: Path | None = None,
) -> dict[str, Any]:
    """Execute explicit user decision on a matter (optimistic revision lock)."""
    mat = ss.get_matter(db, matter_id)
    if not mat:
        raise Problem("未找到对应事项", 404)
    op = str(payload.get("action") or payload.get("op") or "").strip().lower()
    exp_rev = payload.get("revision")
    if exp_rev is not None:
        exp_rev = int(exp_rev)
    stamp = now()
    links = ss.list_matter_links(db, mat["id"])
    learned_habit = None
    proposal_info = None

    if op in ("accept", "archive", "mark_read"):
        raw_src = str(payload.get("verify_source") or "").strip()
        if not raw_src and op == "archive" and mat.get("sub_bucket") == "recent_done":
            m_vs, t_vs = _verify_source_maps(db)
            raw_src = _resolve_matter_verify_source(mat, m_vs, t_vs) or VERIFY_SOURCE_IMPLICIT_PASS
        verify_source = normalize_verify_source(raw_src or VERIFY_SOURCE_MANUAL)
        linked_task_ids: list[str] = []
        linked_track_ids: list[str] = []
        fp = str(mat.get("source_fingerprint") or "")
        if fp.startswith("task:") and fp[5:].strip():
            linked_task_ids.append(fp[5:].strip())
        elif fp.startswith("track:") and fp[6:].strip():
            linked_track_ids.append(fp[6:].strip())
        for lk in links:
            if lk["source_kind"] == "task":
                if lk["source_id"] not in linked_task_ids:
                    linked_task_ids.append(str(lk["source_id"]))
            elif lk["source_kind"] == "feishu_item":
                try:
                    feishu_proxy.dismiss_item(db, lk["source_id"])
                except Exception:
                    pass
            elif lk["source_kind"] == "work_track":
                if str(lk["source_id"]) not in linked_track_ids:
                    linked_track_ids.append(str(lk["source_id"]))
        force_archive = bool(payload.get("force") or payload.get("confirm_daemons"))
        active_dm: list[dict[str, Any]] = []
        if linked_task_ids and not force_archive:
            from . import daemons as _daemons_act
            active_dm = _daemons_act.running_for_tasks(db, linked_task_ids, mark_exited=True)
        if active_dm and op in ("archive", "mark_read"):
            raise Problem(
                f"该任务仍有 {len(active_dm)} 个常驻进程运行中，归档不会停止它们。确认继续归档？",
                409,
                extra={
                    "code": "active_daemons",
                    "requires_confirmation": True,
                    "running_daemons": active_dm,
                },
            )
        keep_in_recent = bool(active_dm and op == "accept")
        for trk_id in linked_track_ids:
            try:
                db.execute(
                    """UPDATE work_tracks
                       SET track_state='done', next_action='', user_override=1,
                           closed_at=?, revision=revision+1, updated=?
                       WHERE id=?""",
                    (stamp, stamp, trk_id),
                )
            except Exception:
                pass
        record_matter_verification(db, mat["id"], source=verify_source, task_ids=linked_task_ids, stamp=stamp)
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="todo" if keep_in_recent else "archived",
            sub_bucket="recent_done" if keep_in_recent else "archived",
            one_line_meta="常驻运行中" if keep_in_recent else "",
        )
        goal_sync_ids: list[str] = []
        if linked_task_ids and (op == "accept" or mat.get("sub_bucket") in ("verify", "recent_done")):
            try:
                from . import goals_plans
                for ltid in linked_task_ids:
                    gsync = goals_plans.on_goal_task_verified(db, ltid, verify_source=verify_source)
                    if gsync.get("updated") and gsync.get("goal_id"):
                        goal_sync_ids.append(str(gsync["goal_id"]))
            except Exception:
                pass
        updated["verify_source"] = verify_source
        updated["verify_label"] = _verify_source_label(verify_source)
        out_res: dict[str, Any] = {"ok": True, "action": op, "matter": updated, "verify_source": verify_source, "goal_sync_ids": goal_sync_ids}
        if keep_in_recent:
            updated["running_daemons_count"] = len(active_dm)
            updated["daemons"] = active_dm
            out_res["kept_in_recent_done"] = True
            out_res["running_daemons"] = active_dm
        return out_res

    if op in ("mark_done", "complete", "done"):
        note = str(payload.get("note") or "").strip()[:300]
        linked_task_ids: list[str] = []
        linked_track_ids: list[str] = []
        linked_cand_ids: list[str] = []
        linked_inq_ids: list[str] = []
        fp = str(mat.get("source_fingerprint") or "")
        if fp.startswith("task:") and fp[5:].strip():
            linked_task_ids.append(fp[5:].strip())
        elif fp.startswith("track:") and fp[6:].strip():
            linked_track_ids.append(fp[6:].strip())
        elif fp.startswith("cand:") and fp[5:].strip():
            linked_cand_ids.append(fp[5:].strip())
        elif fp.startswith("team:") and fp[5:].strip():
            linked_inq_ids.append(fp[5:].strip())
        for lk in links:
            sk = str(lk.get("source_kind") or "")
            sid = str(lk.get("source_id") or "").strip()
            if not sid:
                continue
            if sk == "feishu_item":
                try:
                    feishu_proxy.resolve_item(db, sid)
                except Exception:
                    pass
            elif sk in ("candidate", "research_candidate") and sid not in linked_cand_ids:
                linked_cand_ids.append(sid)
            elif sk == "work_track" and sid not in linked_track_ids:
                linked_track_ids.append(sid)
            elif sk == "task" and sid not in linked_task_ids:
                linked_task_ids.append(sid)
            elif sk == "team_inquiry" and sid not in linked_inq_ids:
                linked_inq_ids.append(sid)
        for cid in linked_cand_ids:
            try:
                db.execute("UPDATE candidates SET status='done' WHERE id=? AND status='pending'", (cid,))
            except Exception:
                pass
        for tid_done in linked_task_ids:
            try:
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=? AND status='blocked'", (stamp, tid_done))
            except Exception:
                pass
        for trk_id in linked_track_ids:
            try:
                reason_txt = f"已完成：{note}" if note else "用户已标记完成"
                db.execute(
                    """UPDATE work_tracks
                       SET track_state='done', next_action='', auto_reason=?, user_override=1,
                           closed_at=?, revision=revision+1, updated=?
                       WHERE id=?""",
                    (reason_txt[:240], stamp, stamp, trk_id),
                )
            except Exception:
                pass
        for iid in linked_inq_ids:
            try:
                db.execute(
                    "UPDATE team_inquiries SET status='closed', updated_at=? WHERE id=? AND status NOT IN ('closed','archived')",
                    (stamp, iid),
                )
            except Exception:
                pass
        record_matter_verification(db, mat["id"], source=VERIFY_SOURCE_MANUAL_DONE, task_ids=linked_task_ids, stamp=stamp)
        if note:
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (f"matter:dismiss_note:{mat['id']}", pack({"note": note, "ts": stamp})),
            )
        else:
            db.execute("DELETE FROM meta WHERE key=?", (f"matter:dismiss_note:{mat['id']}",))
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="archived",
            sub_bucket="archived",
            one_line_meta="",
        )
        if linked_task_ids:
            try:
                from . import goals_plans
                for ltid in linked_task_ids:
                    goals_plans.on_goal_task_verified(db, ltid, verify_source=VERIFY_SOURCE_MANUAL_DONE)
            except Exception:
                pass
        updated["verify_source"] = VERIFY_SOURCE_MANUAL_DONE
        updated["verify_label"] = _verify_source_label(VERIFY_SOURCE_MANUAL_DONE)
        updated["dismiss_note"] = note
        updated["dismiss_at"] = stamp if note else 0
        return {
            "ok": True,
            "action": "mark_done",
            "matter": updated,
            "verify_source": VERIFY_SOURCE_MANUAL_DONE,
            "dismiss_note": note,
        }

    if op in ("ignore", "dismiss"):
        note = str(payload.get("note") or "").strip()[:300]
        linked_task_ids: list[str] = []
        linked_track_ids: list[str] = []
        linked_cand_ids: list[str] = []
        linked_inq_ids: list[str] = []
        fp = str(mat.get("source_fingerprint") or "")
        if fp.startswith("task:") and fp[5:].strip():
            linked_task_ids.append(fp[5:].strip())
        elif fp.startswith("track:") and fp[6:].strip():
            linked_track_ids.append(fp[6:].strip())
        elif fp.startswith("cand:") and fp[5:].strip():
            linked_cand_ids.append(fp[5:].strip())
        elif fp.startswith("team:") and fp[5:].strip():
            linked_inq_ids.append(fp[5:].strip())
        for lk in links:
            sk = str(lk.get("source_kind") or "")
            sid = str(lk.get("source_id") or "").strip()
            if not sid:
                continue
            if sk == "feishu_item":
                try:
                    feishu_proxy.dismiss_item(db, sid)
                except Exception:
                    pass
            elif sk in ("candidate", "research_candidate") and sid not in linked_cand_ids:
                linked_cand_ids.append(sid)
            elif sk == "work_track" and sid not in linked_track_ids:
                linked_track_ids.append(sid)
            elif sk == "task" and sid not in linked_task_ids:
                linked_task_ids.append(sid)
            elif sk == "team_inquiry" and sid not in linked_inq_ids:
                linked_inq_ids.append(sid)
        for cid in linked_cand_ids:
            try:
                db.execute("UPDATE candidates SET status='ignored' WHERE id=? AND status='pending'", (cid,))
            except Exception:
                pass
        for trk_id in linked_track_ids:
            try:
                reason_txt = f"已忽略：{note}" if note else "用户已忽略"
                db.execute(
                    """UPDATE work_tracks
                       SET track_state='cancelled', next_action='', auto_reason=?, user_override=1,
                           closed_at=?, revision=revision+1, updated=?
                       WHERE id=?""",
                    (reason_txt[:240], stamp, stamp, trk_id),
                )
            except Exception:
                pass
        for iid in linked_inq_ids:
            try:
                db.execute(
                    "UPDATE team_inquiries SET status='closed', updated_at=? WHERE id=? AND status NOT IN ('closed','archived')",
                    (stamp, iid),
                )
            except Exception:
                pass
        record_matter_verification(db, mat["id"], source=VERIFY_SOURCE_IGNORED, task_ids=linked_task_ids, stamp=stamp)
        if note:
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (f"matter:dismiss_note:{mat['id']}", pack({"note": note, "ts": stamp})),
            )
            # Persist user note in the matter's dedicated conversation thread so Bot context remembers external handling
            try:
                th = ensure_matter_thread(db, mat, store_root=store_root)
                tid = str(th["id"])
                db.execute(
                    """INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        uid(),
                        tid,
                        "user",
                        f"已忽略此事项（备注：{note}）",
                        "user",
                        "",
                        "[]",
                        "[]",
                        stamp,
                    ),
                )
                db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, tid))
            except Exception:
                pass
        else:
            db.execute("DELETE FROM meta WHERE key=?", (f"matter:dismiss_note:{mat['id']}",))
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="archived",
            sub_bucket="archived",
            one_line_meta="",
        )
        updated["verify_source"] = VERIFY_SOURCE_IGNORED
        updated["verify_label"] = _verify_source_label(VERIFY_SOURCE_IGNORED)
        updated["dismiss_note"] = note
        updated["dismiss_at"] = stamp if note else 0
        return {
            "ok": True,
            "action": "ignore",
            "matter": updated,
            "verify_source": VERIFY_SOURCE_IGNORED,
            "dismiss_note": note,
        }

    if op == "restore_matter":
        db.execute("DELETE FROM meta WHERE key=?", (f"verify:matter:{mat['id']}",))
        db.execute("DELETE FROM meta WHERE key=?", (f"matter:dismiss_note:{mat['id']}",))
        fp = str(mat.get("source_fingerprint") or "")
        cand_ids: list[str] = [fp[5:].strip()] if fp.startswith("cand:") and fp[5:].strip() else []
        track_ids: list[str] = [fp[6:].strip()] if fp.startswith("track:") and fp[6:].strip() else []
        for lk in links:
            sk = str(lk.get("source_kind") or "")
            sid = str(lk.get("source_id") or "").strip()
            if not sid:
                continue
            if sk == "feishu_item":
                try:
                    feishu_proxy.restore_item(db, sid)
                except Exception:
                    pass
            elif sk in ("candidate", "research_candidate") and sid not in cand_ids:
                cand_ids.append(sid)
            elif sk == "work_track" and sid not in track_ids:
                track_ids.append(sid)
        for cid in cand_ids:
            try:
                db.execute("DELETE FROM meta WHERE key=?", (f"archive:candidate:{cid}",))
                db.execute("UPDATE candidates SET status='pending' WHERE id=? AND status IN ('ignored','done')", (cid,))
            except Exception:
                pass
        for trk_id in track_ids:
            try:
                db.execute(
                    """UPDATE work_tracks
                       SET track_state='waiting_me', user_override=0, closed_at=0, revision=revision+1, updated=?
                       WHERE id=? AND track_state IN ('cancelled','done')""",
                    (stamp, trk_id),
                )
            except Exception:
                pass
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="todo",
            sub_bucket="decision",
            one_line_meta="已恢复",
        )
        updated["verify_source"] = ""
        updated["verify_label"] = ""
        updated["dismiss_note"] = ""
        updated["dismiss_at"] = 0
        return {"ok": True, "action": "restore_matter", "matter": updated}

    if op == "reopen_verify":
        db.execute("DELETE FROM meta WHERE key=?", (f"verify:matter:{mat['id']}",))
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:explicit:matter:{mat['id']}", str(stamp)))
        fp = str(mat.get("source_fingerprint") or "")
        tids_to_clear: list[str] = [fp[5:].strip()] if fp.startswith("task:") and fp[5:].strip() else []
        for lk in links:
            if lk["source_kind"] == "task" and str(lk["source_id"]) not in tids_to_clear:
                tids_to_clear.append(str(lk["source_id"]))
        for tid_c in tids_to_clear:
            db.execute("DELETE FROM meta WHERE key IN (?,?)", (f"ack:done:{tid_c}", f"verify:source:{tid_c}"))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:explicit:{tid_c}", str(stamp)))
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="todo",
            sub_bucket="verify",
            one_line_meta="要求验收",
            actions=[
                {"id": "accept", "label": "验收通过并归档", "style": "primary", "task_id": tids_to_clear[0] if tids_to_clear else ""},
                {"id": "reject_rework", "label": "打回继续改", "style": "secondary", "task_id": tids_to_clear[0] if tids_to_clear else ""},
            ],
        )
        updated["verify_source"] = ""
        updated["verify_label"] = ""
        return {"ok": True, "action": op, "matter": updated}

    if op == "reject_rework":
        # One explicitly rejected task, not every task associated with a matter.
        if exp_rev is not None and exp_rev != int(mat["revision"]):
            raise Problem("事项状态已更新，请刷新后重试", 409)
        if mat.get("sub_bucket") not in ("verify", "recent_done"):
            raise Problem("当前事项不是待验收交付，请刷新后重试", 409)
        linked = {str(lk["source_id"]) for lk in links if lk["source_kind"] in ("task", "research_task")}
        fp = str(mat.get("source_fingerprint") or "")
        if fp.startswith("task:"):
            linked.add(fp[5:])
        tid = str(payload.get("task_id") or "").strip() or (fp[5:] if fp.startswith("task:") else "")
        if not tid and len(linked) == 1:
            tid = next(iter(linked))
        if not tid or tid not in linked:
            raise Problem("请明确需要返工的任务，避免误启动其它事项", 409)
        from . import rework
        note = str(payload.get("note") or "").strip()
        state = rework.request(db, tid, line=mat["line"], note=note, revision=payload.get("task_revision"))
        db.execute("DELETE FROM meta WHERE key=?", (f"verify:matter:{mat['id']}",))
        db.execute("DELETE FROM meta WHERE key IN (?,?)", (f"ack:done:{tid}", f"verify:source:{tid}"))
        awaiting = state["waiting_for_instruction"]
        updated = ss.bump_matter_state(
            db, mat["id"], expected_revision=exp_rev,
            bucket="todo" if awaiting else "tracking",
            sub_bucket="decision" if awaiting else "running",
            one_line_meta="等待返工要求" if awaiting else "返工待调度",
            digest_md=("已打回，原交付保留。请补充具体修改要求，确认后继续。"
                       if awaiting else f"已打回修改，待调度：{note}"),
            actions=[{"id":"open_task","label":"补充返工要求" if awaiting else "查看任务","style":"primary","task_id":tid}],
        )
        return {"ok": True, "action": op, "matter": updated, **state}

    if op == "confirm_task":
        cand_id = str(payload.get("candidate_id") or "").strip()
        if not cand_id:
            cand_id = next((lk["source_id"] for lk in links if lk["source_kind"] in ("candidate", "research_candidate")), "")
        if not cand_id:
            raise Problem("缺少待确认任务 ID")
        if not any(lk["source_id"] == cand_id and lk["source_kind"] in ("candidate", "research_candidate") for lk in links):
            raise Problem("待确认任务与当前事项不匹配", 409)
        crow = one(db, "SELECT version, status FROM candidates WHERE id=?", (cand_id,))
        ver = int(payload.get("version") or (crow["version"] if crow else 1))
        confirm(db, [{"id": cand_id, "version": ver}])
        if crow["status"] == "confirmed" and any(lk["source_id"] == cand_id and lk["source_kind"] in ("task", "research_task") for lk in links):
            return {"ok": True, "action": op, "matter": mat, "task_id": cand_id}
        is_research = any(lk["source_kind"] == "research_candidate" and lk["source_id"] == cand_id for lk in links)
        ss.link_source_to_matter(db, mat["id"], "research_task" if is_research else "task", cand_id, role="primary")
        if is_research:
            _record_alert_research_coverage(db, mat, cand_id, stamp)
            updated = ss.bump_matter_state(
                db,
                mat["id"],
                expected_revision=exp_rev,
                bucket="archived",
                sub_bucket="archived",
                one_line_meta="",
                actions=[{"id": "open_task", "label": "查看排查任务", "style": "primary", "task_id": cand_id}],
            )
            return {"ok": True, "action": op, "matter": updated, "task_id": cand_id}
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="tracking",
            sub_bucket="running",
            one_line_meta="执行中",
        )
        return {"ok": True, "action": op, "matter": updated, "task_id": cand_id}

    if op == "snooze":
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="info",
            sub_bucket="digest",
            one_line_meta="已挂起",
        )
        return {"ok": True, "action": op, "matter": updated}

    if op == "rescue":
        kw = str(payload.get("keyword") or mat["title"].split("·")[0].strip())[:24]
        learned_habit = sa.learn_filter_habit(
            db,
            line=mat["line"],
            keywords=[kw] if kw else [],
            action="promote_action",
            title=f"捞回规则：含「{kw}」→ 升格待处理",
            origin="rescue_feedback",
        )
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="todo",
            sub_bucket="decision",
            one_line_meta="已捞回",
            priority_score=80,
        )
        return {"ok": True, "action": op, "matter": updated, "learned_habit": learned_habit}

    if op in ("mute_similar", "digest_similar"):
        kw = str(payload.get("keyword") or mat["title"].split("·")[0].strip())[:24]
        act = "mute" if op == "mute_similar" else "digest"
        learned_habit = sa.learn_filter_habit(
            db,
            line=mat["line"],
            keywords=[kw] if kw else [],
            action=act,
            origin="user_explicit",
        )
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="info",
            sub_bucket="muted" if act == "mute" else "digest",
            one_line_meta="已静默" if act == "mute" else "已折叠",
        )
        apply_filter_habits_to_existing_matters(db)
        return {"ok": True, "action": op, "matter": updated, "learned_habit": learned_habit}

    if op == "assign_research":
        # Respect VEECO-PROD-001: creates pending candidate for explicit confirmation (or links existing)
        body = str(payload.get("body") or f"围绕事项「{mat['title']}」执行只读预研并回报结论：\n{mat['digest_md']}").strip()
        source_line = mat["line"] or "personal"
        task_line = source_line
        project_name = ""
        evidence_only = False
        research_options = {}
        linked_items = rows(db, """SELECT i.* FROM feishu_proxy_items i JOIN bot_matter_links l
            ON l.source_kind='feishu_item' AND l.source_id=i.id
            WHERE l.matter_id=? AND i.target_line_id=? ORDER BY i.updated_at DESC""",
            (mat["id"], source_line))
        alerts = [i for i in linked_items if _compute_feishu_fingerprint(i)[1]]
        if alerts:
            projects = _line_projects_map(db)
            requested_line = str(payload.get("research_line") or "").strip()
            evidence_only = not requested_line and source_line not in projects
            task_line = requested_line or source_line
            if task_line != source_line and source_line in projects:
                raise Problem("该告警已绑定项目，请在所属项目排查", 409)
            pending = one(db, """SELECT c.id,c.line FROM bot_matter_links l JOIN candidates c ON c.id=l.source_id
                WHERE l.matter_id=? AND l.source_kind='research_candidate' AND c.status='pending'
                ORDER BY c.created DESC LIMIT 1""", (mat["id"],))
            if pending:
                if pending["line"] != task_line:
                    raise Problem("该事项已有待确认的排查任务，请刷新后查看", 409)
                return {"ok": True, "action": op, "matter": mat, "candidate_id": pending["id"]}
            project = projects.get(task_line)
            if not evidence_only and (not project or not Path(project["root_path"]).is_dir()):
                raise Problem("请选择已绑定本机代码目录的排查项目，或先在工作线设置中绑定目录", 409)
            if evidence_only:
                scope = "仅根据本事项的告警证据分析。项目尚未指定，禁止查找本机仓库；需要代码或日志时指出缺失材料。"
            else:
                project_name = one(db, "SELECT name FROM lines WHERE id=?", (task_line,))["name"]
                scope = f"只读排查项目「{project_name}」的告警。仅在本项目核对接口和日志，回报依据及待核实项。"
            routes = dict.fromkeys(route for item in alerts for route in re.findall(
                r"\b(?:GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) +/[A-Za-z0-9_./~-]*",
                str(item.get("source_excerpt") or "")))
            evidence = "、".join(list(routes)[:8])
            body = (f"{scope}\n{body[:1200]}"
                    + (f"\n告警原文中的请求：{evidence[:800]}" if evidence else ""))
            research_options = {"flow": "quick", "criteria": "回报故障证据、影响和待核实项，仅做只读排查"}
        elif payload.get("research_line"):
            raise Problem("只有告警排查支持指定项目")
        mat_eff_owner = ""
        try:
            from . import bot_group as _bg_act
            act_own = _bg_act.collect_bot_source_ownership(db)
            act_links = [
                (str(lr["source_kind"] or ""), str(lr["source_id"] or ""))
                for lr in rows(
                    db,
                    "SELECT source_kind, source_id FROM bot_matter_links WHERE matter_id=? AND source_kind IN ('task','candidate','research_task','research_candidate')",
                    (mat["id"],),
                )
            ]
            raw_mo, eff_mo = _bg_act.resolve_matter_owner_from_ownership(mat, act_links, act_own)
            mat_eff_owner = eff_mo if raw_mo else str(payload.get("owner_bot_id") or "").strip()
        except Exception:
            mat_eff_owner = str(payload.get("owner_bot_id") or "").strip()
        cid = create_candidate(
            db,
            {
                **research_options,
                "line": task_line,
                "title": f"排查：{mat['title']}"[:80],
                "body": body[:2400] if alerts else body[:1200],
                "priority": "high" if mat["sub_bucket"] == "urgent" else "normal",
                **({"owner_bot_id": mat_eff_owner} if mat_eff_owner else {}),
            },
            "veeco-secretary",
            f"sec:{mat['id']}:{stamp}",
        )
        if evidence_only:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_mode:" + cid, "sandbox"))
        link_kind = "research_candidate" if alerts else "candidate"
        ss.link_source_to_matter(db, mat["id"], link_kind, cid, role="child")
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="todo",
            sub_bucket="decision",
            one_line_meta=f"待确认 · {project_name}" if project_name else "待确认启动",
            actions=[
                {"id": "confirm_task", "label": f"确认排查 {project_name}" if project_name else "确认启动排查", "style": "primary", "candidate_id": cid, "version": 1},
                {"id": "mark_done", "label": "已完成", "style": "secondary"},
                {"id": "snooze", "label": "暂时挂起", "style": "ghost"},
                {"id": "ignore", "label": "忽略", "style": "ghost", "supports_note": True},
            ],
        )
        return {"ok": True, "action": op, "matter": updated, "candidate_id": cid}

    if op == "send_feishu":
        draft_body = str(payload.get("draft_body") or "").strip()
        sent_body = str(payload.get("reply_text") or draft_body).strip()
        if not sent_body:
            raise Problem("回复内容不能为空")
        was_zero_edit = bool(draft_body and sent_body == draft_body)
        if not was_zero_edit and draft_body:
            sa.learn_tone_from_edit(db, line=mat["line"], draft_body=draft_body, sent_body=sent_body)
        fp = mat.get("source_fingerprint") or mat["id"]
        proposal_info = sa.record_zero_edit_approval(
            db,
            line=mat["line"],
            action_kind="feishu_reply",
            scope_fingerprint=fp,
            title=f"同类飞书回复（{mat['title'][:20]}）→ 自动回复",
            scope_desc=f"飞书私聊/群 · 零改稿直发",
            was_zero_edit=was_zero_edit,
        )
        for lk in links:
            if lk["source_kind"] == "feishu_item":
                db.execute("UPDATE feishu_proxy_items SET status='sent', draft_body=?, updated_at=? WHERE id=?", (sent_body, stamp, lk["source_id"]))
        updated = ss.bump_matter_state(db, mat["id"], expected_revision=exp_rev, bucket="archived", sub_bucket="archived")
        return {"ok": True, "action": op, "matter": updated, "proposal_info": proposal_info}

    if op == "retry_task":
        from . import store as _st
        tid = str(payload.get("task_id") or "").strip() or next((lk["source_id"] for lk in links if lk["source_kind"] == "task"), "")
        if not tid:
            raise Problem("未找到可重试的关联任务")
        task_now = one(db, "SELECT status,reason FROM tasks WHERE id=?", (tid,))
        if task_now["status"] == "blocked" and _st.requires_manual_acp_recovery(task_now["reason"]):
            raise Problem("ACP 受阻节点必须使用带阶段及版本核验的恢复入口", 409)
        req_runner = str(payload.get("runner") or "").strip()
        if req_runner or bool(payload.get("review_only")):
            t_cur = one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))
            _st.task_action(db, tid, "retry_review", {"revision": int(t_cur["revision"]), "runner": req_runner})
        else:
            db.execute("UPDATE tasks SET status='queued', tries=0, lease='', expires=0, reason='', wake=0, updated=? WHERE id=?", (stamp, tid))
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
            bucket="tracking",
            sub_bucket="running",
            one_line_meta="重试中",
        )
        try:
            from . import agents as _ag
            _ag.wake_workers()
        except Exception:
            pass
        return {"ok": True, "action": op, "matter": updated, "task_id": tid}

    if op == "upgrade_l2_verify":
        tid = str(payload.get("task_id") or "").strip()
        if not tid:
            fp = str(mat.get("source_fingerprint") or "")
            tid = fp[5:].strip() if fp.startswith("task:") else next((lk["source_id"] for lk in links if lk["source_kind"] == "task"), "")
        if not tid:
            raise Problem("未找到关联任务")
        from . import smart_routing, store as _st, task_todolist
        crow = one(db, "SELECT title, body, flow, agent FROM candidates WHERE id=?", (tid,))
        if not crow:
            raise Problem("未找到对应任务记录", 404)
        cur_phases = _st.task_phases(db, tid, str(crow.get("flow") or "brief"))
        if len(cur_phases) <= 1 or cur_phases[-1] not in _st.REVIEW_PHASES:
            base_phase = cur_phases[0] if cur_phases else "执行交付"
            if base_phase == "直接回复":
                base_phase = "研发与实现" if crow.get("flow") == "build" else "执行交付"
            new_phases = [base_phase, "独立验收"]
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_phases:" + tid, pack(new_phases)))
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:" + tid,))
            cur_disp = smart_routing.get_task_dispatch(db, tid) or {}
            cur_disp.update({
                "tier": "L2",
                "label": "双步闭环",
                "short_label": "L2 双步",
                "cross_review": True,
                "reason": "已手动升档 · 收尾追加独立交叉验收",
                "updated_at": stamp,
            })
            smart_routing.save_task_dispatch(db, tid, cur_disp)
            # Append verification item to todolist if present
            cur_todo = task_todolist.get_todolist(db, tid)
            if cur_todo and isinstance(cur_todo.get("items"), list):
                if not any(int(it.get("stage") or 0) == 1 for it in cur_todo["items"]):
                    cur_todo["items"].append({
                        "id": "t_l2_verify",
                        "title": "独立交叉验收并核对改动依据",
                        "status": "pending",
                        "stage": 1,
                        "agent": "",
                        "note": "",
                    })
                    cur_todo["mode"] = "routing"
                    task_todolist.save_todolist(db, tid, cur_todo, bump_version=True)
            _st.event(db, tid, "config", "已追加「独立验收」阶段，收尾将自动交叉复核")
        updated = ss.bump_matter_state(
            db,
            mat["id"],
            expected_revision=exp_rev,
        )
        return {"ok": True, "action": op, "matter": updated, "task_id": tid}

    raise Problem(f"不支持的事项操作：{op}")


def ack_all_verify_matters(
    db,
    *,
    line: str = "",
    verify_source: str = VERIFY_SOURCE_MANUAL,
    scope: str = "verify",
    revisions: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Batch-accept all active «待验收» (or sweep «近期交付») matters (optionally scoped to a line)."""
    clean_line = str(line or "").strip()
    clean_scope = str(scope or "verify").strip().lower()
    if clean_scope not in ("verify", "recent_done"):
        clean_scope = "verify"
    if revisions is not None and (not isinstance(revisions, dict) or any(type(v) is not int for v in revisions.values())):
        raise Problem("事项版本无效，请刷新后重试")
    eff_src = verify_source
    if clean_scope == "recent_done" and verify_source == VERIFY_SOURCE_MANUAL:
        eff_src = VERIFY_SOURCE_IMPLICIT_PASS
    clean_src = normalize_verify_source(eff_src)
    stamp = now()
    if clean_line:
        verify_rows = rows(
            db,
            "SELECT id, revision, source_fingerprint FROM bot_matters WHERE bucket='todo' AND sub_bucket=? AND line=?",
            (clean_scope, clean_line),
        )
    else:
        verify_rows = rows(
            db,
            "SELECT id, revision, source_fingerprint FROM bot_matters WHERE bucket='todo' AND sub_bucket=?",
            (clean_scope,),
        )
    acked_ids = []
    matter_vs, task_vs = _verify_source_maps(db) if clean_scope == "recent_done" else ({}, {})
    for vr in verify_rows:
        mid = str(vr["id"])
        if revisions is not None and revisions.get(mid) != vr["revision"]:
            continue
        fp = str(vr.get("source_fingerprint") or "")
        item_src = (
            _resolve_matter_verify_source(vr, matter_vs, task_vs) or clean_src
            if clean_scope == "recent_done"
            else clean_src
        )
        tids: list[str] = [fp[5:].strip()] if fp.startswith("task:") and fp[5:].strip() else []
        for lk in ss.list_matter_links(db, mid):
            if lk["source_kind"] == "task":
                if str(lk["source_id"]) not in tids:
                    tids.append(str(lk["source_id"]))
            elif lk["source_kind"] == "work_track":
                try:
                    db.execute(
                        """UPDATE work_tracks
                           SET track_state='done', next_action='', user_override=1,
                               closed_at=?, revision=revision+1, updated=?
                           WHERE id=?""",
                        (stamp, stamp, lk["source_id"]),
                    )
                except Exception:
                    pass
        record_matter_verification(db, mid, source=item_src, task_ids=tids, stamp=stamp)
        db.execute(
            "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
            (stamp, mid),
        )
        if tids and clean_scope in ("verify", "recent_done"):
            try:
                from . import goals_plans
                for ltid in tids:
                    goals_plans.on_goal_task_verified(db, ltid, verify_source=item_src)
            except Exception:
                pass
        acked_ids.append(mid)
    return {"ok": True, "acked": len(acked_ids), "acked_ids": acked_ids, "line": clean_line, "scope": clean_scope, "verify_source": clean_src}


def auto_verify_matter(
    db,
    matter_id: str,
    *,
    expected_revision: int | None = None,
    store_root: Path | None = None,
) -> dict[str, Any]:
    """Entry point for future secretary smart-verification (`verify_source='secretary_auto'`)."""
    payload: dict[str, Any] = {
        "action": "accept",
        "verify_source": VERIFY_SOURCE_SECRETARY_AUTO,
    }
    if expected_revision is not None:
        payload["revision"] = expected_revision
    return execute_matter_action(db, matter_id, payload, store_root=store_root)
